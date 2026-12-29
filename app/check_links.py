"""参考文献・関連リンクの JSON（`references/<ID>.json`）を取得して、載せてよいリンクだけを選ぶ。

    uv run python check_links.py --refs ../output/pdf/<書名>/references/p11-64.json

各リンクを実際に取得し、結果を `status` に書き戻す。

| status | 意味 | 投稿 |
|---|---|---|
| `ok` | 200 で本文が取れた（リダイレクト先は `final_url` に残す） | する |
| `not_found` | 404・410、接続できない、または 200 でもエラーのページ（転送先のパスか題で分かるもの） | しない |
| `login` | ログインや会員登録が要るページ（401、ログイン画面へのリダイレクト、会員限定の文言） | しない |
| `blocked` | 403・429・503 など。ボット扱いの可能性 | しない（実ブラウザで確認できたら `ok` に） |
| `error` | 上のどれでもない失敗（タイムアウトなど） | しない |

ボット対策（CAPTCHA・チャレンジ）を回避する処理は入れない。ふつうのブラウザ相当の User-Agent で取りに行き、
それでも断られたものは `blocked` のまま載せない。
`verified_by` が `browser` の `ok` は、人（または実ブラウザ）が確認済みなので、`--force` を付けない限り再取得しない。
"""

from __future__ import annotations

import argparse
import html
import http.client
import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlparse

STATUSES = ("ok", "not_found", "login", "blocked", "error")
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TIMEOUT = 20
MAX_BODY = 512 * 1024

# ログイン画面らしい URL（パスの区切りで見る。`blog` や `catalog` には反応しない）
LOGIN_PATH = re.compile(r"(?:^|[/_.-])(?:log[-_]?in|sign[-_]?in|sign[-_]?up|register|sso|auth)(?:$|[/_.?-])", re.I)
# 会員限定の文言（本文にあれば、ログインが要るページとみなす）
LOGIN_WORDS = (
    "ログインしてください",
    "ログインが必要",
    "会員登録が必要",
    "会員限定",
    "有料会員",
    "続きを読むには",
    "sign in to continue",
    "log in to continue",
    "login required",
    "members only",
    "subscribe to read",
)
PASSWORD_INPUT = re.compile(r"<input[^>]+type=[\"']?password", re.I)
TAG = re.compile(r"<[^>]+>")
# 画面に出ないところ（スクリプトの中の文言集などに、ログインを促す言葉がある）。閉じていないものは、末尾まで
HIDDEN = re.compile(r"<!--.*?(?:-->|\Z)|<(script|style|template|noscript)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.I | re.S)

# 消えたページが 200 で返るサイトがある（ソフト 404）。パスの区切りと、題の区切りが、まるごと当てはまるときだけ落とす
ERROR_PATH = re.compile(r"/(?:error)?(?:404|(?:page[-_])?not[-_]?found)(?:\.\w+)?(?=/|$)", re.I)
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
TITLE_SEPARATOR = re.compile(r"[|｜:：]|\s[-–—]\s")
ERROR_TITLE = re.compile(
    r"(?:error )?404(?: (?:error|(?:page )?not found))?|page not found"
    r"|(?:お探しの|指定された)?ページ(?:は|が)見つかりません(?:でした)?[。.]?",
    re.I,
)

YEAR_MONTH = re.compile(r"(?:19|20)\d\d-(?:0[1-9]|1[0-2])")  # `published`・`updated` の形（YYYY-MM）
OLDEST_YEAR = 1990  # これより前は、ページの作りの都合の値とみなして捨てる
DATE_VALUE = r"((?:19|20)\d\d)[-/](\d{1,2})"
# ページの公開日・更新日を表すメタ情報の名前。`<time>` は、何の日付か分からないので使わない
PUBLISHED_NAMES = (
    r"(?:article:published_time|datePublished|citation_publication_date"
    r"|citation_online_date|citation_date|DC\.date\.issued)"
)
UPDATED_NAMES = r"(?:article:modified_time|dateModified|og:updated_time)"
ARXIV = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d\d)(\d\d)\.\d")
URL_DATE = re.compile(r"/(20\d\d)/(0[1-9]|1[0-2])/")


@dataclass
class LinkResult:
    status: str
    http: int | None = None
    final_url: str = ""
    note: str = ""
    published: str = ""
    updated: str = ""


def to_year_month(year: str, month: str) -> str:
    """`YYYY-MM` にそろえる。無い月・古すぎる年・未来は、空文字。"""
    value = f"{year}-{int(month):02d}"
    if not YEAR_MONTH.fullmatch(value) or int(year) < OLDEST_YEAR or value > date.today().isoformat()[:7]:
        return ""
    return value


def meta_date(names: str, body: str) -> str:
    """名前が names のメタ情報（`<meta>` の属性の順はどちらでも・JSON-LD）から、年月を取る。"""
    patterns = (
        rf"""["']{names}["'][^<>]{{0,60}}?{DATE_VALUE}""",  # 名前が先
        rf"""content=["']{DATE_VALUE}[^"'<>]*["'][^<>]{{0,60}}?["']{names}["']""",  # content が先
    )
    for pattern in patterns:
        for found in re.finditer(pattern, body, re.I):
            if value := to_year_month(*found.groups()):
                return value
    return ""


def page_dates(url: str, body: str) -> tuple[str, str]:
    """ページの公開年月と更新年月（分からなければ空文字）。公開は、メタ情報・arXiv の番号・URL の `/YYYY/MM/` の順。"""
    published = meta_date(PUBLISHED_NAMES, body)
    if not published and (found := ARXIV.search(url)):
        published = to_year_month(f"20{found[1]}", found[2])
    if not published and (found := URL_DATE.search(url)):
        published = to_year_month(*found.groups())
    return published, meta_date(UPDATED_NAMES, body)


def looks_like_login(final_url: str, body: str) -> str:
    """ログインが要るページらしければ、その根拠を返す。違えば空文字。"""
    path = urlparse(final_url).path
    if LOGIN_PATH.search(path):
        return f"ログイン画面のURL（{path}）"
    shown = HIDDEN.sub(" ", body)
    text = TAG.sub("", shown)
    lowered = html.unescape(text).lower()
    for word in LOGIN_WORDS:
        if word.lower() in lowered:
            return f"会員限定の文言（{word}）"
    # パスワード欄があり、本文の文字がほとんど無いページはログインフォーム
    if PASSWORD_INPUT.search(shown) and len(text.strip()) < 2000:
        return "パスワード入力欄だけのページ"
    return ""


def looks_like_missing(url: str, final_url: str, body: str) -> str:
    """200 で返ったエラーのページらしければ、その根拠を返す。違えば空文字。
    指定した URL 自体に 404 などがあれば、404 の解説記事かもしれないので、調べない。"""
    if ERROR_PATH.search(urlparse(url).path):
        return ""
    path = urlparse(final_url).path
    if ERROR_PATH.search(path):
        return f"エラーのページへの転送（{path}）"
    if found := TITLE.search(body):
        title = " ".join(html.unescape(found[1]).split())
        if any(ERROR_TITLE.fullmatch(part.strip()) for part in TITLE_SEPARATOR.split(title)):
            return f"エラーのページの題（{title[:80]}）"
    return ""


def classify(http: int | None, final_url: str, body: str, url: str = "") -> LinkResult:
    """HTTP の結果から status を決める（通信しない部分。テストしやすいように分けてある）。"""
    if http in (401, 407):
        return LinkResult("login", http, final_url, "認証が必要（401）")
    if http in (404, 410):
        return LinkResult("not_found", http, final_url, f"{http}")
    if http in (403, 429, 503):
        return LinkResult("blocked", http, final_url, f"{http}（ボット扱いで断られた可能性。ブラウザで確認する）")
    if http is None or not 200 <= http < 300:
        return LinkResult("error", http, final_url, f"HTTP {http}")
    if reason := looks_like_missing(url, final_url, body):
        return LinkResult("not_found", http, final_url, reason)
    reason = looks_like_login(final_url, body)
    if reason:
        return LinkResult("login", http, final_url, reason)
    return LinkResult("ok", http, final_url)


def ascii_url(url: str) -> str:
    """日本語などを含む URL を、パーセントエンコードする（取得時に 'ascii' codec で止まらないように）。"""
    return quote(url, safe=":/?#[]@!$&'()*+,;=%~")


def fetch(url: str) -> LinkResult:
    req = urllib.request.Request(
        ascii_url(url),
        headers={
            "User-Agent": BROWSER_UA,
            "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
            "Accept-Language": "ja,en;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            ctype = res.headers.get("Content-Type", "")
            body = ""
            if "html" in ctype or not ctype:
                raw = res.read(MAX_BODY)
                try:
                    body = raw.decode(res.headers.get_content_charset() or "utf-8", errors="replace")
                except LookupError:  # 知らない文字コード名（`utf8mb4` など）を名乗るページ
                    body = raw.decode("utf-8", errors="replace")
            result = classify(res.status, res.url, body, url)
            result.published, result.updated = page_dates(res.url, body)
            return result
    except urllib.error.HTTPError as e:
        return classify(e.code, e.geturl() or url, "")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", e)
        # 名前解決の失敗・接続拒否は、存在しないURLとして扱う。タイムアウトは一時的かもしれないので error
        if isinstance(reason, TimeoutError) or "timed out" in str(reason):
            return LinkResult("error", None, url, f"タイムアウト（{TIMEOUT}秒）")
        return LinkResult("not_found", None, url, f"接続できない（{reason}）")
    except http.client.HTTPException as e:  # 応答が途中で切れた・壊れている（1本のために、全体は止めない）
        return LinkResult("error", None, url, f"応答が読めない（{type(e).__name__}）")


def load_refs(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    refs = data.get("references")
    if not isinstance(refs, list):
        raise ValueError(f"{path.name}: `references` が配列ではありません")
    for i, r in enumerate(refs, 1):
        if not r.get("url") or not r.get("title"):
            raise ValueError(f"{path.name}: {i}件目に `url` と `title` が要ります")
        if not urlparse(r["url"]).scheme.startswith("http"):
            raise ValueError(f"{path.name}: {i}件目の url が http(s) ではありません: {r['url']}")
        if "status" in r and r["status"] not in STATUSES:
            raise ValueError(f"{path.name}: {i}件目の status が不正です: {r['status']}（{', '.join(STATUSES)}）")
        for key in ("published", "updated"):
            if key in r and not (isinstance(r[key], str) and YEAR_MONTH.fullmatch(r[key])):
                raise ValueError(f"{path.name}: {i}件目の {key} は YYYY-MM で書きます: {r[key]}")
    urls = [r["url"] for r in refs]
    dup = sorted({u for u in urls if urls.count(u) > 1})
    if dup:
        raise ValueError(f"{path.name}: url が重複しています: {', '.join(dup)}")
    return data


def check_all(data: dict, *, force: bool = False, fetcher=fetch) -> list[tuple[dict, LinkResult | None]]:
    """各リンクを確認して、`status` などを書き込む。再取得しなかったものの結果は None。"""
    today = date.today().isoformat()
    out: list[tuple[dict, LinkResult | None]] = []
    for r in data["references"]:
        if not force and r.get("status") == "ok" and r.get("verified_by") == "browser":
            out.append((r, None))
            continue
        res = fetcher(r["url"])
        r["status"], r["http"], r["final_url"], r["note_check"], r["checked"] = (
            res.status,
            res.http,
            res.final_url,
            res.note,
            today,
        )
        # 年月は、どちらも無いときだけ書く（AI や人が書いた値を上書きしない）
        if "published" not in r and "updated" not in r:
            r.update({k: v for k, v in (("published", res.published), ("updated", res.updated)) if v})
        out.append((r, res))
    return out


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="参考文献JSONのリンクを取得して、status を書き戻す")
    p.add_argument("--refs", type=Path, required=True, help="references/<ID>.json")
    p.add_argument("--force", action="store_true", help="ブラウザで確認済みのものも取得し直す")
    args = p.parse_args(argv)
    try:
        data = load_refs(args.refs)
        results = check_all(data, force=args.force)
    except (ValueError, OSError, json.JSONDecodeError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    args.refs.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    for r, res in results:
        note = f"  {res.note}" if res and res.note else ("  （ブラウザで確認済み）" if res is None else "")
        print(f"{r['status']:<10} {r['title']}  {r['url']}{note}")
    bad = [r for r, _ in results if r["status"] != "ok"]
    print(f"{len(results) - len(bad)}/{len(results)}件が投稿できます")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
