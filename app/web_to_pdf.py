"""Web ページの URL を PDF にして、`inbox/` に置く（取り込み `start.py` の最初の工程）。

    uv run python web_to_pdf.py                       # inbox の変換待ち（*.url.json）を、すべて PDF にする
    uv run python web_to_pdf.py --url https://... [--name 名前]   # 1件だけ、その場で変換する

- 画面（`web.py`）は、変換待ちの印（`inbox/<名前>.url.json`）を置くだけ。Chromium を動かすのは、メモリのある取り込み側
- 変換できたら `inbox/<名前>.pdf` ができ、印は消える。元の URL と取得日時は `output/url/<名前>/source.json` に残す
- 変換できなかったら、印を `inbox/.failed/` に移し、理由を書き足す（画面に出る。同じ名前で送り直すと、印は消える）
- 見出しはしおり（PDF のアウトライン）になるので、そのまま `plan_issue.py --unit book` で章に分けられる
- ログインが要るページ・ボット対策のあるページは、対象外（回避はしない）。内部ネットワークへの要求は、すべて断る
- 例外: 環境変数 `DOPAGAKI_CHROME_CDP`（例 `http://127.0.0.1:9333`）を指定すると、
  人がログイン済みの Chrome につないで開く（ローカルだけ）。
  Chrome は、人が `chrome.exe --user-data-dir=<専用フォルダ> --remote-debugging-port=9333` で
  起動してログインする。パスワードは、このプログラムも Claude も扱わない。
  Cookie が専用フォルダに残るので、コミットしない
"""

from __future__ import annotations

import argparse
import contextlib
import ipaddress
import json
import os
import re
import shutil
import socket
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlparse

from core import layout, repo_guard

SUFFIX = ".url.json"
FAILED = ".failed"  # inbox の下。変換できなかった印を置く（取り込みは *.pdf と *.url.json だけを見る）
# 変換できなかった印を、画面に出しておく期間（過ぎたら消す。送り直せば、いつでも消える）
FAILED_KEEP = timedelta(days=3)
MAX_URL = 2000
MAX_PAGES = 200  # これを超える PDF は、取り込まずに断る（誤って巨大なページを送ったとき）
TIMEOUT_MS = 60_000
SCROLL_TRIES = 3  # 読み込みの途中でページが差し替わったときに、試す回数
SELF_RELOADS = 1  # ページが自分で読み込み直すのを許す回数（Cookie を付けて読み直すサイトのため）
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class ConvertError(ValueError):
    """変換できない理由（画面に、そのまま出す）。"""


# --------------------------------------------------------------------------- URL と名前


TRACKING_PARAM = re.compile(
    r"(utm_.*|gclid|gbraid|wbraid|fbclid|msclkid|yclid|mc_cid|mc_eid|igshid|_ga|_gl)", re.IGNORECASE
)


def normalize_url(url: str) -> str:
    """同じページの URL を、同じ文字列にそろえる。
    除くのは、広告・計測用のパラメータ・末尾の /・# 以降。ホスト名は小文字にする。
    ほかのパラメータは、内容の違いになることがあるので、そのまま残す。"""
    u = urlparse(url)
    path = (u.path.rstrip("/") or "/") if len(u.path) > 1 else u.path
    query = "&".join(kv for kv in u.query.split("&") if kv and not TRACKING_PARAM.fullmatch(kv.split("=", 1)[0]))
    return u._replace(scheme=u.scheme.lower(), netloc=u.netloc.lower(), path=path, query=query, fragment="").geturl()


def parse_url(url: str) -> str:
    """送られた URL を確かめて、整えて返す。http/https だけ。ユーザー名・パスワード入りは断る。
    同じページは、同じ文字列にする（normalize_url）。"""
    url = url.strip()
    if not url or len(url) > MAX_URL:
        raise ValueError("URL が空か、長すぎます")
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("http:// または https:// で始まる URL を入れてください")
    if u.username or u.password:
        raise ValueError("ユーザー名・パスワード入りの URL は使えません")
    return normalize_url(url)


def name_from_url(url: str) -> str:
    """URL から、フォルダ名にできる名前を作る（パスの最後の部分。無ければホスト名）。"""
    u = urlparse(url)
    segments = [unquote(s) for s in u.path.split("/") if s]
    base = re.sub(r"\.(html?|php|aspx?)$", "", segments[-1], flags=re.I) if segments else (u.hostname or "")
    return clean_name(base) or clean_name(u.hostname or "") or "web"


def clean_name(name: str) -> str:
    name = re.sub(r'[\\/<>:"|?*\x00-\x1f]', "-", name).strip(" .-_")
    name = re.sub(r"\s+", "-", name)
    return name[:80].rstrip(" .-_")


def is_public_host(host: str) -> bool:
    """ホストの名前を引いて、行き先がすべて公開 IP のときだけ True（内部・ループバック・メタデータ用の IP は断る）。"""
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    if not infos:
        return False
    return all(ipaddress.ip_address(info[4][0].split("%")[0]).is_global for info in infos)


# --------------------------------------------------------------------------- 変換待ちの印


def request_path(inbox: Path, name: str) -> Path:
    return inbox / f"{name}{SUFFIX}"


def write_request(
    inbox: Path, name: str, url: str, urls: list[str] | None = None, kind: str = "web", extra: dict | None = None
) -> Path:
    """変換待ちの印を置く。同じ名前で失敗した印があれば、消す（送り直し）。
    urls があるとき（2つ以上）は、まとめて1つの PDF にする（url は先頭のもの）。
    kind は、web（Web ページ）・video（YouTube の動画。`video_to_pdf.py` が字幕を PDF にする）・
    text（テキスト。`text_to_pdf.py`。URL は空で、本文は extra に入れる）。"""
    inbox.mkdir(exist_ok=True)
    (inbox / FAILED / f"{name}{SUFFIX}").unlink(missing_ok=True)
    path = request_path(inbox, name)
    data: dict = {"url": url, **(extra or {})}
    if kind != "web":
        data["kind"] = kind
    if urls and len(urls) > 1:
        data["urls"] = urls
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def pending_requests(inbox: Path) -> list[Path]:
    return sorted(p for p in inbox.glob(f"*{SUFFIX}") if p.is_file())


def failed_requests(inbox: Path, now: datetime | None = None) -> list[tuple[str, str, str]]:
    """変換できなかったものの（名前, 理由, 試みた日時）。FAILED_KEEP を過ぎた印は、ここで消す。"""
    now = now or datetime.now().astimezone()
    found = []
    for p in sorted((inbox / FAILED).glob(f"*{SUFFIX}")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        try:
            at = datetime.fromisoformat(data["failed_at"])
        except (KeyError, ValueError, TypeError):
            at = datetime.fromtimestamp(p.stat().st_mtime).astimezone()  # 日時の無い古い印は、ファイルの更新日時
        if now - at > FAILED_KEEP:
            p.unlink(missing_ok=True)
            continue
        found.append(
            (p.name.removesuffix(SUFFIX), data.get("error") or "理由は分かりません", at.isoformat(timespec="seconds"))
        )
    return found


def request_name(path: Path) -> str:
    return path.name.removesuffix(SUFFIX)


def request_kind(path: Path) -> str:
    """印の種類。web（Web ページ。既定）・video（YouTube の動画）・text（テキスト）。読めない印は web。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "web"
    kind = data.get("kind") if isinstance(data, dict) else None
    return kind if kind in ("video", "text") else "web"


# --------------------------------------------------------------------------- 変換


def chrome_endpoint() -> str | None:
    """人がログイン済みの Chrome の接続先（環境変数 DOPAGAKI_CHROME_CDP）。未設定・リモートでは None。

    会員限定の記事（Medium など）を、人がログインした Chrome で開くための設定。この Chrome は、人が普通に起動し
    （`chrome.exe --user-data-dir=<専用フォルダ> --remote-debugging-port=9333`）、ログインも人が行う。パスワードは、
    このプログラムも Claude も扱わない。Playwright が起動したブラウザは、Medium のログインが進まなかった（#67）。
    """
    value = os.environ.get("DOPAGAKI_CHROME_CDP", "").strip()
    if not value or repo_guard.is_remote():
        return None
    if urlparse(value).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ConvertError("DOPAGAKI_CHROME_CDP は、この PC の接続先（127.0.0.1）だけ指定できます")
    return value


def render(url: str, dest: Path) -> None:  # noqa: C901
    """Chromium で開いて、PDF にする。見出しは、しおりになる。"""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    from playwright.sync_api import sync_playwright

    reloads = 0

    def guard(route) -> None:  # ページ本体・画像・リダイレクト先のどれも、行き先を確かめる
        nonlocal reloads
        # 広告のスクリプトなどが、同じページを読み込み直し続けることがある（Minitab のブログ）。
        # 超えた分は「中身なし（204）」で返すと、表示中のページがそのまま残る
        request = route.request
        if request.is_navigation_request() and request.frame == page.main_frame and request.url == page.url:
            reloads += 1
            if reloads > SELF_RELOADS:
                route.fulfill(status=204)
                return
        host = urlparse(route.request.url).hostname or ""
        if urlparse(route.request.url).scheme in ("http", "https") and not is_public_host(host):
            route.abort("blockedbyclient")
        else:
            route.continue_()

    try:
        with sync_playwright() as p:
            # DOPAGAKI_CHROMIUM: ブラウザの場所を決め打ちするとき用（未設定なら、playwright が入れたもの）
            exe = os.environ.get("DOPAGAKI_CHROMIUM") or None
            endpoint = chrome_endpoint()  # 会員限定ページ用: 人がログインした、起動済みの Chrome（ローカルだけ）
            if endpoint:
                browser = p.chromium.connect_over_cdp(endpoint)
                page = browser.contexts[0].new_page()
            else:
                browser = p.chromium.launch(executable_path=exe)
            try:
                if not endpoint:
                    page = browser.new_context(user_agent=BROWSER_UA, locale="ja-JP").new_page()
                page.route("**/*", guard)
                response = page.goto(url, wait_until="load", timeout=TIMEOUT_MS)
                if response is None or response.status >= 400:
                    status = response.status if response else "応答なし"
                    raise ConvertError(f"ページを開けませんでした（HTTP {status}）")
                # 読み込み直後の読み込み直しで中身が差し替わると失敗する。落ち着くのを待って、やり直す
                for left in reversed(range(SCROLL_TRIES)):
                    try:
                        if page.locator("input[type=password]").count():
                            raise ConvertError("ログインが必要なページのようです（対象外です）")
                        page.evaluate(
                            """async()=>{for(let y=0;y<document.body.scrollHeight;y+=800){window.scrollTo(0,y);
                            await new Promise(r=>setTimeout(r,100));}window.scrollTo(0,0);}"""
                        )  # あとから読み込まれる画像も出す
                        break
                    except PlaywrightError:
                        if not left:
                            raise
                        page.wait_for_timeout(1000)
                        # 読み込み直しを止めたあとは「読み込み完了」が来ないことがあるので、10秒で打ち切って進む
                        with contextlib.suppress(PlaywrightTimeout):
                            page.wait_for_load_state("load", timeout=10_000)
                # 解析・動画などで通信が止まないページ（Google のブログなど）は、10秒待って、そのまま PDF にする
                with contextlib.suppress(PlaywrightTimeout):
                    page.wait_for_load_state("networkidle", timeout=10_000)
                page.pdf(path=str(dest), format="A4", print_background=True, outline=True, tagged=True)
            finally:
                if endpoint:
                    page.close()  # 人の Chrome は閉じない（開いた自分のタブだけ閉じる）
                else:
                    browser.close()
    except PlaywrightError as e:
        print(
            f"ページを開けませんでした（{url}）: {str(e).splitlines()[0][:300]}", file=sys.stderr
        )  # 例外の文字は、画面でなくログへ
        raise ConvertError(f"ページを開けませんでした（{explain_browser_error(str(e))}）") from e


def explain_browser_error(message: str) -> str:
    """ブラウザ（Chromium）の例外の文字を、使う人に分かる理由にする。分からないものは、例外の文字を出さずに丸める。"""
    low = message.lower()
    reasons = [
        (
            ("download is starting",),
            "PDF ファイルそのものの URL です。PDF をダウンロードして、「PDF」から送ってください",
        ),
        (
            ("err_http2",),
            "このサイトは、自動での読み込みを受け付けていないようです。ブラウザでページを開き、本文を「テキスト」から送ってください",
        ),
        (("err_name_not_resolved",), "アドレスが見つかりません。URL の綴りを確かめてください"),
        (("timeout", "err_timed_out"), "読み込みに時間がかかりすぎました。時間をおいて、もう一度試してください"),
        (("err_connection", "err_internet", "err_network", "err_address"), "ページにつながりませんでした"),
        (("err_cert", "ssl"), "安全な接続（証明書）を確かめられませんでした"),
        (
            ("executable doesn't exist", "browsertype.launch"),
            "PDF にするためのブラウザが使えません。管理者に伝えてください",
        ),
    ]
    return next(
        (say for words, say in reasons if any(w in low for w in words)),
        "原因は分かりません。時間をおいて、もう一度試してください",
    )


def friendly_error(e: Exception) -> str:
    """失敗の表示に出す理由。日本語で書いた例外はそのまま、それ以外は内部の文字を出さない。"""
    if isinstance(e, (ConvertError, ValueError)):
        return str(e)
    if isinstance(e, KeyError):
        return "取り込みの依頼の記録が壊れています。もう一度送ってください"
    return "ファイルの読み書きに失敗しました。空き容量などを確かめてから、もう一度送ってください"


def page_count(pdf: Path) -> int:
    import pymupdf

    with pymupdf.open(pdf) as doc:
        return doc.page_count


def convert(url: str, name: str, inbox: Path, output: Path, urls: list[str] | None = None) -> Path:
    """URL を `inbox/<名前>.pdf` にして、出どころを `output/url/<名前>/source.json` に残す。
    urls が2つ以上のときは、順に PDF にして、1つにつなぐ（ページごとに見出しのしおりを付ける）。"""
    targets = [parse_url(u) for u in (urls if urls and len(urls) > 1 else [url])]
    for u in targets:
        if not is_public_host(urlparse(u).hostname or ""):
            raise ConvertError("このアドレスは開けません（公開されているページだけ対象です）")
    dest = inbox / f"{name}.pdf"
    tmp = inbox / f"{name}.pdf.tmp"
    parts = [inbox / f"{name}.part{i}.pdf.tmp" for i in range(len(targets))]
    inbox.mkdir(exist_ok=True)
    starts: list[int] = []  # 2つ以上のとき、各 URL の最初のページ（分け方の区切りに使う）
    try:
        if len(targets) == 1:
            render(targets[0], tmp)
        else:
            import pymupdf

            for u, part in zip(targets, parts, strict=True):
                render(u, part)
            with pymupdf.open() as merged:
                toc: list = []
                for part in parts:
                    with pymupdf.open(part) as doc:
                        offset = merged.page_count
                        starts.append(offset + 1)
                        merged.insert_pdf(doc)
                        toc += [[lvl, title, page + offset] for lvl, title, page, *_ in doc.get_toc()]
                merged.set_toc(toc)
                merged.save(tmp)
        pages = page_count(tmp)
        if pages > MAX_PAGES:
            raise ConvertError(f"ページ数が多すぎます（{pages}ページ。上限 {MAX_PAGES}）")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
        for part in parts:
            part.unlink(missing_ok=True)
    folder = output / "url" / name
    folder.mkdir(parents=True, exist_ok=True)
    fetched = datetime.now().astimezone().isoformat(timespec="seconds")
    info: dict = {"url": targets[0], "fetched": fetched}
    if len(targets) > 1:
        info["urls"] = targets
        info["starts"] = starts
    (folder / "source.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return dest


def read_mark(path: Path) -> bytes | None:
    """印の中身。無ければ（画面で取りやめた）None。"""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def discard(inbox: Path, output: Path, name: str) -> None:
    """変換している間に取りやめ（または送り直し）された結果を、捨てる。"""
    (inbox / f"{name}.pdf").unlink(missing_ok=True)
    for kind in layout.KINDS:
        folder = output / kind / name
        if folder.is_dir() and not (folder / "articles.json").is_file():
            shutil.rmtree(folder, ignore_errors=True)


def convert_pending(inbox: Path, output: Path, converter=convert) -> list[tuple[str, str | None]]:  # noqa: C901
    """変換待ちを、すべて PDF にする。（名前, 失敗の理由 / 成功なら None）の一覧を返す。

    画面の「取りやめる」は、取り込みが動いていても印を消すので、印が無くなった・変わったものは、結果を捨てる。
    """
    results: list[tuple[str, str | None]] = []
    for path in pending_requests(inbox):
        name = request_name(path)
        mark: bytes | None = None
        try:
            mark = read_mark(path)
            if mark is None:
                continue
            req = json.loads(mark.decode("utf-8"))
            url, urls = req["url"], req.get("urls")  # テキストの印の url は、空
            if (inbox / f"{name}.pdf").exists() or layout.book_exists(output, name):
                raise ConvertError("同じ名前の PDF が、すでにあります")
            if req.get("kind") == "video":
                import video_to_pdf  # 動画の字幕を PDF にする（YouTube だけ）

                video_to_pdf.convert(url, name, inbox, output)
            elif req.get("kind") == "text":
                from ingest import text_to_pdf

                text_to_pdf.convert(req, name, inbox, output)
            elif urls:
                converter(url, name, inbox, output, urls=urls)
            else:
                converter(url, name, inbox, output)
            if read_mark(path) != mark:
                discard(inbox, output, name)
                continue
            path.unlink(missing_ok=True)
            results.append((name, None))
        except (ConvertError, ValueError, KeyError, OSError) as e:
            reason = friendly_error(e)
            if reason != str(e):
                print(f"{name}: {e!r}", file=sys.stderr)  # 画面に出さない内部の文字は、ログに残す
            if mark is not None and read_mark(path) != mark:
                continue  # 取りやめたものの失敗は、画面に出さない
            fail(inbox, path, reason)
            results.append((name, reason))
    return results


def fail(inbox: Path, path: Path, error: str) -> None:
    """印を .failed/ に移して、理由を書き足す。"""
    folder = inbox / FAILED
    folder.mkdir(exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data["error"] = error
    data["failed_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    (folder / path.name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    import start

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="Web ページを PDF にして、inbox に置く")
    p.add_argument("--url", help="この URL を、いま変換する（省くと、inbox の変換待ちをすべて処理する）")
    p.add_argument("--name", help="--url のときの名前（省くと URL から作る）")
    args = p.parse_args(argv)
    if args.url:
        try:
            url = parse_url(args.url)
            write_request(start.INBOX, clean_name(args.name or "") or name_from_url(url), url)
        except ValueError as e:
            print(f"エラー: {e}", file=sys.stderr)
            return 1
    failures = 0
    for name, error in convert_pending(start.INBOX, start.OUTPUT):
        print(f"{name}: " + ("PDF にしました" if error is None else f"変換できませんでした: {error}"))
        failures += error is not None
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
