"""画面（`web.py`）を Playwright で一通り操作し、各画面のスクリーンショットを1つの PDF にまとめる（見た目の確認用）。

    uv run python ui_tour.py           # ../app-captures/ui-tour.pdf を作る
    uv run python ui_tour.py --open    # 作ったあと、PDF を開く

- GitHub にも Claude にもつながない。一時フォルダ（work-dev/ui-tour/sandbox/）の中で、Issue の読み書きと
  Claude の起動を、手元の偽物に置き換えて動かす。分割案だけは、本物の `plan_issue.py` で作る
- PDF は `examples/sample-book/sample-book.pdf`（架空の内容）を使う
- 流れ: アップロード → 分け方の案を作成中 → 回答待ち（コメント・チェック）→ 質問あり → 作業中 → 中断 → 再開 → 完了
  → 同じ名前の再アップロード（警告）。最後に、ダークモードと、スマホの幅（ナビは3つのアイコン）も撮る
- 初回だけ、ブラウザを入れる: `uv run playwright install chromium`
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pymupdf

import ask_issue
import monitor
import plan_issue
import read_answers
import start
import video_to_pdf
import web
import web_to_pdf
from core import issue_io, usage
from ui import memo

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "sample-book" / "sample-book.pdf"
OUT_DIR = ROOT / "app-captures"  # いまの画面のキャプチャ集（コミットする）
TMP_DIR = ROOT / "work-dev" / "ui-tour"  # 撮る間の作業場所とスクリーンショット（終わったら消す）
REPO_URL = "https://github.com/example/sample"  # 画面のリンクに出るだけ（開かない）
# ナビの「こたえる」に件数（数字）が出るまで待つ（読み込み中の回る印が見えているだけでは、撮らない）
ASK_COUNTED = r"/\d/.test(document.querySelector('#nav-ask-n')?.textContent || '')"
# ページ全体を撮ると、上に固定したヘッダーが途中に写り込むので、撮るときだけ固定をやめる
STATIC_HEADER = (
    "document.addEventListener('DOMContentLoaded',()=>{const s=document.createElement('style');"
    "s.textContent='.top{position:static!important}';document.head.appendChild(s);});"
)
# PDF の見出しに使う日本語フォント（無ければ PyMuPDF 内蔵のもの）
JP_FONTS = [Path("C:/Windows/Fonts/YuGothM.ttc"), Path("C:/Windows/Fonts/meiryo.ttc")]


class FakeGitHub:
    """質問の Issue の偽物（本文とコメントを、手元に持つだけ）。"""

    def __init__(self) -> None:
        self.open: dict[str, int] = {}
        self.body: dict[int, str] = {}
        self.comments: dict[int, list[dict]] = {}
        self.next = 101

    def create(self, name: str, body: str) -> int:
        number, self.next = self.next, self.next + 1
        self.open[name], self.body[number], self.comments[number] = number, body, []
        return number

    def comment(self, number: int, text: str) -> None:
        self.comments[number].append({"body": text, "createdAt": "2026-01-01T10:00:00Z"})

    def close(self, number: int, comment: str = "") -> None:
        self.open = {k: v for k, v in self.open.items() if v != number}

    def view(self, number: int) -> dict:
        return {"body": self.body[number], "comments": self.comments[number], "url": f"{REPO_URL}/issues/{number}"}

    def fetch(self, number: int) -> tuple[str, str]:
        notes = [c["body"] for c in self.comments[number] if issue_io.who(c["body"]) == "human"]
        return self.body[number], "\n\n".join(notes)


class FakeMemoGitHub:
    """「メモ」（ui/memo.py）の偽の gh。"""

    def __init__(self):
        self.created = 0
        self.comments: list[dict] = []

    def comment(self, body: str) -> None:
        number = len(self.comments)
        self.comments.append(
            {"id": f"IC_{number}", "body": body, "createdAt": f"2026-01-01T00:{number:02}:00Z", "isMinimized": False}
        )

    def __call__(self, args: list[str], stdin: str | None = None) -> str:
        if args[:2] == ["issue", "list"]:
            return json.dumps([{"number": 1}] if self.created else [])
        if args[:2] == ["issue", "create"]:
            self.created += 1
            return f"{REPO_URL}/issues/1\n"
        if args[:2] == ["issue", "view"]:
            return json.dumps({"comments": self.comments})
        if args[:2] == ["issue", "comment"]:
            self.comment(stdin)
        if args[:2] == ["api", "graphql"]:
            target = args[-1].removeprefix("id=")
            next(c for c in self.comments if c["id"] == target)["isMinimized"] = "unminimize" not in args[3]
        return ""


class FakeClaude:
    """Claude の偽物。止めるまで「動いている」。"""

    pid = 0

    def __init__(self) -> None:
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def stop(self) -> None:
        self.alive = False


def setup_sandbox(sandbox: Path, patch=setattr) -> FakeGitHub:
    """画面が読み書きする場所と、外につながる部分を、すべて手元の偽物に置き換える。

    patch: 置き換えに使う関数。テストでは pytest の monkeypatch.setattr を渡し、終わったら元に戻す。
    """
    shutil.rmtree(sandbox, ignore_errors=True)
    (sandbox / "inbox").mkdir(parents=True)
    (sandbox / "output").mkdir()
    gh = FakeGitHub()
    patch(start, "INBOX", sandbox / "inbox")
    patch(start, "OUTPUT", sandbox / "output")
    patch(start, "open_issues", lambda: dict(gh.open))
    patch(web, "REPLACED", sandbox / "replaced")
    patch(web, "issues_info", lambda: (dict(gh.open), REPO_URL))
    patch(web, "_guard_ok", True)  # 公開リポジトリの確認（gh）をしない
    patch(web, "retention_days", lambda: 7)  # 成果物のカードに、ダウンロード期限を出す（Cloud Run と同じ見え方）
    # 作業データが消えた資料（サマリー Issue への入口だけのカード）。古い日付なので、一覧のいちばん下に出る
    gone = {"number": 90, "title": "サマリー: 保存期間を過ぎた資料", "url": f"{REPO_URL}/issues/90", "body": ""}
    patch(web, "digest_issues", lambda: ([{**gone, "createdAt": "2000-01-01T00:00:00Z"}], False))

    # サマリー Issue の状態（「よむ」の、閉じる・再オープン）。保存期間を過ぎた資料は、閉じた見え方にする
    class States(dict):
        def get(self, url, default=None):
            return "closed" if url == gone["url"] else "open"

    patch(web, "issue_states", lambda: (States(), False))
    patch(web, "set_issue_state", lambda names, state: {"ok": True, "done": list(names), "failed": []})
    patch(web, "start_import", lambda: fake_import() or "取り込みを始めました")
    patch(memo, "gh", FakeMemoGitHub())
    patch(issue_io, "view", gh.view)
    patch(issue_io, "post_comment", gh.comment)
    patch(issue_io, "edit_body", lambda number, body: gh.body.__setitem__(number, body))
    patch(issue_io, "close_issue", gh.close)
    patch(read_answers, "fetch_issue", gh.fetch)
    stop = lambda proc: proc.stop()  # noqa: E731  実プロセスを止める taskkill は呼ばない
    patch(monitor, "kill_tree", stop)
    patch(web, "kill_tree", stop)
    m = web.MONITOR
    patch(m, "_open_issues", lambda: dict(gh.open))
    patch(m, "_output", start.OUTPUT)
    patch(m, "_fetch", gh.fetch)
    # Issue へのコメントはしない
    patch(m, "_apply", lambda path, plan, result, n: read_answers.apply_answers(path, plan, result))
    patch(m, "_launch", lambda path, n: FakeClaude())
    patch(m, "_launch_change", lambda path, n: FakeClaude())
    return gh


def fake_import() -> None:
    """取り込み（start.py）の代わり: inbox の PDF を作業フォルダに移すだけ（分割案は finish_plan で作る）。"""
    for pdf in start.inbox_pdfs(start.INBOX):
        start.move_to_output(pdf, start.OUTPUT)


def finish_plan(gh: FakeGitHub, name: str) -> Path:
    """分割案（本物の plan_issue.py）と、質問の Issue（偽物）を作る。"""
    pdf = start.OUTPUT / "pdf" / name / f"{name}.pdf"
    plan_issue.main(["--pdf", str(pdf), "--unit", "book"])
    plan_path = pdf.parent / "articles.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    rec = ask_issue.recommended_ids(plan["articles"])
    gh.create(name, ask_issue.render_body(plan, name, purpose="実務に使う", recommend=rec, emphasis=rec[:1]))
    return plan_path


# マーカーを付ける見本の重要箇所。種類（色）をひととおり、日本語と英語の両方を入れる（画面確認用のダミー）
SAMPLE_HIGHLIGHTS = {
    "meta": {"title": "見本", "page_offset": 0},
    "highlights": [
        {"page": page, "text": text, "category": category, "reason": reason}
        for page, category, text, reason in (
            (1, "definition", "ハーネス", "用語。AI エージェントの動きを縛り、制御する仕組み"),
            (2, "evidence", "導入後、手戻りの件数は月 40 件から 12 件に減りました", "効果を示す数値"),
            (
                2,
                "principle",
                "The bottleneck, now, is all of the developer infrastructure built for human scale.",
                "英語の原文はそのまま。理由は日本語で添える",
            ),
            (3, "practice", "まず CI で、テストと静的解析を必ず通すようにします", "最初にやること"),
            (4, "warning", "権限を広げすぎると、意図しない変更が本番に入るおそれがあります", "やってはいけないこと"),
        )
    ],
}


SAMPLE_SUMMARY = {  # 日本語の要約（Markdown。GitHub のアラートも、Issue と同じ見た目で出る）
    "gist": (
        "AI エージェントの導入は、開発の基盤（ハーネス）を整えることから始まる。先にテストと静的解析を CI で必ず通す。"
    ),
    "summary": (
        "人の規模で作られた仕組みが、いまのボトルネックになっています。\n\n"
        "導入後は、手戻りの件数が月 40 件から 12 件に減りました。\n\n"
        "| 指標 | 導入前 | 導入後 |\n| --- | --- | --- |\n"
        "| 手戻り（月） | 40 件 | 12 件 |\n| レビュー待ち | 2.5 日 | 0.8 日 |\n\n"
        "> [!TIP]\n> 実務では、まず小さなリポジトリで試すとよい。\n\n"
        "> [!WARNING]\n> 権限を広げすぎると、意図しない変更が本番に入るおそれがある。"
    ),
    "points": [
        "**ハーネス**: AI の動きを縛り、制御する仕組み",
        "**CI**: テストと静的解析を必ず通す",
        "**権限**: 最小から始める",
    ],
}


def place_pdfs(plan_path: Path) -> None:
    """重要箇所・マーカー付きPDF・参考文献（リンクの確認が途中）を置く。Claude は止めない（参考文献の工程の見本）。"""
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    folder = plan_path.parent
    for sub in ("highlights", "マーカー付き", "references"):
        (folder / sub).mkdir(exist_ok=True)
    for a in plan["articles"]:
        if a.get("target"):
            (folder / "highlights" / f"{a['id']}.json").write_text(
                json.dumps(SAMPLE_HIGHLIGHTS, ensure_ascii=False), encoding="utf-8"
            )
            (folder / "マーカー付き" / f"{a['id']}.pdf").write_bytes(b"%PDF-1.7\n")
            refs = {
                "title": a["title"],
                "references": [
                    {
                        "url": "https://example.com/a",
                        "title": "公式ドキュメント",
                        "kind": "official",
                        "summary": "設定の一覧と既定値",
                        "status": "ok",
                    },
                    {"url": "https://example.com/b"},
                ],
            }
            (folder / "references" / f"{a['id']}.json").write_text(json.dumps(refs), encoding="utf-8")
            (folder / "summaries").mkdir(exist_ok=True)
            (folder / "summaries" / f"{a['id']}.json").write_text(
                json.dumps({"title": a["title"], **SAMPLE_SUMMARY}, ensure_ascii=False), encoding="utf-8"
            )


def finish_work(gh: FakeGitHub, plan_path: Path) -> None:
    """作業の終わりの代わり: 対象の重要箇所とマーカー付きPDFを置き、Claude を止め、Issue を閉じる。"""
    for proc in web.MONITOR.running.values():
        proc.stop()
    folder = plan_path.parent
    place_pdfs(plan_path)
    for n in (7, 8):  # ファイルが多いときは、一覧を閉じて見せる（4件を超えると、はじめは閉じる）
        (folder / "マーカー付き" / f"p{n}-{n}.pdf").write_bytes(b"%PDF-1.7\n")
    # 完了のカードに出る「Claude の使用量」の見本（画面確認用のダミー。実際の値ではない）
    sample = folder / "claude-usage-sample.log"
    sample.write_text(
        json.dumps({"type": "system", "subtype": "init", "model": "sample-model"})
        + "\n"
        + json.dumps(
            {
                "type": "result",
                "num_turns": 12,
                "total_cost_usd": 0.5,
                "usage": {
                    "input_tokens": 120,
                    "output_tokens": 20000,
                    "cache_read_input_tokens": 900000,
                    "cache_creation_input_tokens": 50000,
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    t0 = 1_700_000_000
    usage.record(folder, "import", sample, t0, t0 + 30, 0)
    usage.record(folder, "work", sample, t0 + 600, t0 + 1040, 0)
    gh.close(gh.open[folder.name])


def serve(patch=setattr) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    patch(web, "ALLOWED_HOSTS", {f"127.0.0.1:{srv.server_port}", f"localhost:{srv.server_port}"})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def run_tour(base: str, gh: FakeGitHub, shots_dir: Path) -> list[tuple[str, Path]]:
    from playwright.sync_api import sync_playwright

    shots: list[tuple[str, Path]] = []
    name = SAMPLE.stem

    def shot(page, title: str, full: bool = True) -> None:
        path = shots_dir / f"{len(shots) + 1:02d}.png"
        page.wait_for_timeout(300)  # 描き直し・パネルの読み込みを待つ
        page.screenshot(path=str(path), full_page=full)
        shots.append((title, path))

    def card(page):
        return page.locator("article.book", has_text=name)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("DOPAGAKI_CHROMIUM") or None)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900}, color_scheme="light", locale="ja-JP")
        ctx.add_init_script(STATIC_HEADER)
        page = ctx.new_page()

        page.goto(base + "/")
        shot(page, "メニュー（まだ何もない）")

        # 空の状態（理由と、次にやること）と、一覧を読み込めなかったとき
        # （「読み込み中…」を残さず、理由とやり直しを出す）
        page.goto(base + "/progress")
        page.wait_for_selector("#list .empty")
        shot(page, "こたえる: 空（次にやることへの案内）", full=False)
        page.goto(base + "/library")
        page.wait_for_selector("#list .empty")
        shot(page, "よむ: 空（次にやることへの案内）", full=False)
        page.route("**/api/status", lambda route: route.abort())
        page.goto(base + "/progress")
        page.wait_for_selector("text=一覧を読み込めませんでした")
        shot(page, "こたえる: 一覧を読み込めなかった（理由と、自動でやり直すこと）", full=False)
        page.unroute("**/api/status")
        page.wait_for_selector("#list .empty", timeout=15000)  # 自動のやり直しで、回復する

        page.goto(base + "/memo")
        page.wait_for_selector("#memolist .empty")
        shot(page, "メモ: 空（次にやることの案内）", full=False)
        memo.add("https://example.com/article ちょっと気になる")
        reply = "### https://example.com/article\n\n**サマリーにする価値**: 中\n実例が多い。\n"
        memo.gh.comment("<!-- claude -->\n\n" + reply)
        page.get_by_role("button", name="更新").click()
        page.wait_for_selector("#memolist li")
        shot(page, "メモ: 下見の返信が付いたメモ", full=False)

        page.goto(base + "/new")
        # Web ページの URL を送る（PDF にするのは取り込み側。ここでは、受け付けた印と、変換に失敗した印を見せる）
        web_to_pdf.is_public_host = lambda host: True  # ダミー: 名前は引かない
        shot(page, "わたす: 取り込み方（取り込み中のものが無いときは、この欄だけ出る）", full=False)
        page.get_by_role("radio", name="Web ページの URL").check()
        shot(page, "わたす: 取り込み方の切り替え（Web ページの URL）", full=False)
        page.get_by_role("button", name="URLを1つ追加").click()
        page.fill("#url", "https://example.com/posts/sample-article")
        page.fill("#url2", "https://example.com/posts/another-article")
        shot(page, "わたす: URL は3つまで並べて、まとめて送れる（2つ目を追加したところ。「この URL を消す」で戻せる）")
        page.get_by_role("button", name="この URL を消す（2つ目）").click()  # 以降は、1つだけ送る流れ
        page.fill("#url", "https://example.com/posts/sample-article")
        page.get_by_role("button", name="URL を送る").click()
        page.wait_for_selector("text=を受け付けました", state="attached")
        web_to_pdf.fail(
            start.INBOX,
            web_to_pdf.write_request(start.INBOX, "login-page", "https://example.com/members"),
            "ログインが必要なページのようです（対象外です）",
        )
        page.reload()
        page.locator("article.book", has_text="sample-article").wait_for()
        shot(page, "わたす: URL を送った（PDF にする前）と、変換できなかったもの。取り込み中は、取り込み方を隠す")
        # 取り込みが止まったまま（サーバーの立て直しなど）時間がたったもの: 回る印を止めて、再開できる
        old = time.time() - web.STALL_GRACE - 10
        os.utime(web_to_pdf.request_path(start.INBOX, "sample-article"), (old, old))
        page.reload()
        page.get_by_role("button", name="取り込みを再開").wait_for()
        shot(page, "わたす: 取り込みが止まっている（回る印とバーを止め、「取り込みを再開」を出す）")
        web_to_pdf.request_path(start.INBOX, "sample-article").unlink()
        (start.INBOX / web_to_pdf.FAILED / "login-page.url.json").unlink()
        # YouTube の動画: URL の欄は1つだけ。長さと字幕は、送るときにサーバーが確かめる（ダミーの動画で、つながない）
        page.goto(base + "/new")
        video_to_pdf.fetch_info = lambda video_id: {
            "title": "Sample talk",
            "duration": 964,
            "language": "en",
            "automatic_captions": {"en-orig": [{"ext": "vtt", "url": "https://example.com/en"}]},
        }
        page.get_by_role("radio", name="YouTube の動画").check()
        shot(
            page,
            "わたす: 取り込み方の切り替え（YouTube の動画。URL は1つ。長さと字幕は、送るときに確かめる）",
            full=False,
        )
        page.fill("#url", "https://www.youtube.com/watch?v=K5_ST-kMrvY")
        page.get_by_role("button", name="動画を送る").click()
        page.wait_for_selector("text=を受け付けました", state="attached")
        web_to_pdf.fail(
            start.INBOX,
            web_to_pdf.write_request(
                start.INBOX, "no-captions-talk", "https://www.youtube.com/watch?v=aaaaaaaaaaa", kind="video"
            ),
            "この動画には字幕がないので、取り込めません",
        )
        page.reload()
        page.locator("article.book", has_text="Sample-talk").wait_for()
        shot(page, "わたす: 動画を送った（字幕を取り出す前）と、取り込めなかった動画")
        web_to_pdf.request_path(start.INBOX, "Sample-talk").unlink()
        (start.INBOX / web_to_pdf.FAILED / "no-captions-talk.url.json").unlink()
        # テキスト: 貼り付けるか、まとめたファイルを選ぶ。上限を超えたら、切り詰めずに知らせる
        page.goto(base + "/new")
        page.get_by_role("radio", name="テキスト", exact=True).check()
        shot(page, "わたす: 取り込み方の切り替え（テキスト。貼り付けるか、ファイルを選ぶ）")
        wide = page.viewport_size
        page.set_viewport_size({"width": 390, "height": 844})
        shot(page, "わたす: テキスト（狭い幅。取り込み方は縦に並ぶ）")
        page.set_viewport_size(wide)
        page.fill("#textbody", "打ち合わせのまとめ。" * 1001)
        shot(page, "わたす: 貼り付けが上限を超えたところ（字数と、次にすることを出す）")
        page.fill("#textbody", "")
        page.set_input_files(
            "#textfile",
            {"name": "sample-memo.md", "mimeType": "text/markdown", "buffer": "## まとめ\n本文".encode()},
        )
        page.locator("#textstaged").wait_for()
        shot(page, "わたす: テキストファイルを選んだところ（貼り付ける欄は使えない）")
        page.get_by_role("button", name="テキストを送る").click()
        page.wait_for_selector("text=を受け付けました", state="attached")
        page.reload()
        page.locator("article.book", has_text="sample-memo").wait_for()
        shot(page, "わたす: テキストを送った（分け方の案づくりの前）")
        web_to_pdf.request_path(start.INBOX, "sample-memo").unlink()
        page.goto(base + "/new")
        page.set_input_files("#file", str(SAMPLE))
        page.locator("#staged").wait_for()
        shot(page, "わたす: PDF を選んだところ（送る前に確かめる。URL と同じ手順）", full=False)
        page.get_by_role("button", name="PDF を送る").click()
        page.locator("#msg.ok").wait_for()
        shot(page, "わたす: 送り終えたところ（完了の文。開き直すと消える）", full=False)
        page.reload()
        card(page).wait_for()
        shot(page, "わたす: アップロード直後（分け方の案を作成中）")

        plan_path = finish_plan(gh, name)
        page.goto(base + "/progress")
        card(page).locator(".fchk").first.wait_for()
        shot(page, "こたえる: 回答待ち（説明 → 回答 → 補足 → 確定）")
        early = browser.new_context(
            viewport={"width": 390, "height": 844},
            color_scheme="light",
            locale="ja-JP",
            device_scale_factor=2,
            has_touch=True,
            is_mobile=True,
        )
        mp = early.new_page()
        mp.goto(base + "/progress")
        card(mp).locator(".fchk").first.wait_for()
        shot(mp, "スマホの幅: こたえる（回答待ち）")
        mp.goto(base + "/new")
        mp.wait_for_function(ASK_COUNTED)
        shot(mp, "スマホの幅: わたす（ナビは3つのアイコン。「こたえる」に件数）", full=False)
        early.close()

        page.goto(base + "/")
        page.wait_for_function(ASK_COUNTED)
        shot(page, "メニュー: 答えを待っている本がある（件数だけ。答えるのは「こたえる」）")

        page.goto(base + "/new")
        page.wait_for_function(ASK_COUNTED)
        shot(page, "わたす: 章の分け方の案ができた本がある（ナビの「こたえる」に、答えを待つ件数）", full=False)

        # ここから先は、推奨の無い質問（推奨を最初から選ばない）で、足りない項目の表示を見せる
        gh.body[gh.open[name]] = re.sub(r"- \[x\] (.*) ← 推奨", r"- [ ] \1", gh.body[gh.open[name]])
        page.goto(base + "/progress")
        c = card(page)
        c.locator(".fchk").first.wait_for()
        change = c.locator(".fchk", has_text="分け方を変えたい").locator("input")
        change.check()
        shot(page, "こたえる: 「分け方を変えたい」を選ぶと、ボタンの名前が変わる（未回答は問わない）", full=False)
        change.uncheck()
        c.locator("textarea.note").fill("2章の設定例は読み飛ばす")
        c.locator(".fchk", has_text="実務に使う").locator("input").check()
        c.locator(".remain").wait_for()
        shot(page, "足りない項目（使う色）を、ボタンの上に出す: そろうまで、確定ボタンは押せない")

        number = gh.open[name]
        gh.comment(
            number,
            "<!-- claude -->\n補足を読みました。2章の設定例は、重要箇所から外します。\n"
            "1. それでよい\n2. 設定例も拾う\nどちらにしますか？",
        )
        web.MONITOR._waiting.add(plan_path)
        page.reload()
        card(page).locator(".ask:not([hidden])").wait_for()
        shot(page, "質問あり: Claude からの質問（パネルの上に出る）")
        c = card(page)
        c.locator("textarea.ans").fill("1で")
        c.get_by_role("button", name="返事を送る（Claude が読み直します）").click()
        page.locator(".toast").wait_for()
        shot(page, "返事を送ったところ（右下のお知らせは、しばらくして消える）")
        web.MONITOR._waiting.discard(plan_path)

        page.reload()
        c = card(page)
        c.locator(".fchk").first.wait_for()
        c.locator(".fchk", has_text="実務に使う").locator("input").check()
        c.locator(".fchk", has_text="3色（注意を積極的に）").locator("input").check()
        c.get_by_role("button", name="回答を確定して作業を始める").click()
        page.wait_for_selector("article.book[data-label='作業中']")
        page.reload()
        page.get_by_role("region", name="作業中", exact=True).wait_for()
        shot(page, "作業中: 進みのバーと作業を中断ボタン")

        stop = card(page).get_by_role("button", name="作業を中断")
        stop.click()
        shot(page, "中断: 1回目（確認に変わる）", full=False)
        card(page).get_by_role("button", name="もう一度押すと作成を中断します").click()
        page.wait_for_selector("article.book[data-label='中断']")
        shot(page, "中断したところ（再開と、取りやめる。取りやめは2回押して確かめる）")

        card(page).get_by_role("button", name="再開").click()
        page.wait_for_selector("article.book[data-label='作業中']")
        place_pdfs(plan_path)  # PDF はできたが、参考文献の工程が終わっていない（Claude は動いている）
        page.goto(base + "/progress")
        page.wait_for_selector("article.book[data-label='参考文献を確認中']")
        shot(page, "こたえる: PDF はできて、参考文献を確認中（まだ完了にしない）")
        finish_work(gh, plan_path)
        page.evaluate("refresh()")  # 開いたまま更新する。完了しても、カードは消えず、次の行き先（よむ）が出る
        page.locator("article.book[data-label='完了']").wait_for()
        shot(page, "こたえる: 完了したところ（「よむ →」は、わたすの「こたえる →」と同じ位置・同じ見た目）")
        page.goto(base + "/library")
        card(page).wait_for()
        shot(page, "よむ: 完了（タイトルと出どころだけ。サマリー Issue があれば、タイトルがそのリンク）")
        card(page).locator(".ctoggle").click()
        shot(page, "よむ: 「＞」で開いたところ（いちばん新しいものは、ファイル一覧も開いている）")
        card(page).locator("summary", has_text="ファイル一覧").click()
        shot(page, "よむ: ファイル一覧を閉じたところ")
        card(page).locator("summary", has_text="参考文献").click()
        shot(page, "よむ: 参考文献を開いたところ（確認できたリンクだけ。章ごと）")
        card(page).locator("summary", has_text="参考文献").click()
        card(page).locator("summary", has_text="要約").click()
        shot(page, "よむ: 要約を開いたところ（Issue と同じ Markdown。重要・ヒント・警告のアラート付き）")
        card(page).locator("summary", has_text="要約").click()
        card(page).locator("summary", has_text="利用費の目安").click()
        shot(page, "よむ: Claude の利用費の目安を開いたところ（所要時間・費用は中だけに出す）")
        card(page).locator("summary", has_text="利用費の目安").click()
        # 仕上がりが「サマリーIssueのみ」のとき: PDF は無く、成果は別のサマリー Issue（見本に、同じ本を差し替える）
        reading_path = plan_path.parent / "reading.json"
        reading = json.loads(reading_path.read_text(encoding="utf-8")) if reading_path.is_file() else {}
        reading_path.write_text(json.dumps({**reading, "output": "issue"}), encoding="utf-8")
        (plan_path.parent / "digest.json").write_text(json.dumps({"issue": 99}), encoding="utf-8")
        shutil.rmtree(plan_path.parent / "マーカー付き")
        page.goto(base + "/library")
        card(page).wait_for()
        shot(page, "よむ: 仕上がりが「サマリーIssueのみ」のとき（タイトルが、サマリー Issue へのリンク）")
        # 10件を超えると、ページ送りが出る（見本の本を写して増やし、撮ったら消す）
        copies = [plan_path.parent.with_name(f"{plan_path.parent.name}-{i:02d}") for i in range(1, 12)]
        for c in copies:
            shutil.copytree(plan_path.parent, c)
        page.goto(base + "/library")
        page.locator("#pager").wait_for()
        shot(page, "よむ: 10件を超えたとき（下にページ送り。1ページ目では「最初へ」「前へ」が押せない）")
        for c in copies:
            shutil.rmtree(c)

        page.goto(base + "/")
        page.wait_for_function("ASKN!==null")  # ホームは数を並べないので、最初の状況が届いたことを待つ
        shot(page, "メニュー: 件数")
        page.locator("#gear").click()
        shot(page, "設定: 歯車の下のパネル（ダークモードと通知）", full=False)
        page.get_by_role("switch", name="ダークモード").click()
        shot(page, "設定: ライト／ダークの切り替え（スイッチを押した後）", full=False)
        page.evaluate("localStorage.clear()")

        page.goto(base + "/new")
        page.set_input_files("#file", str(SAMPLE))
        page.get_by_role("button", name="PDF を送る").click()
        page.locator("#replacedlg").wait_for()
        shot(page, "同じ名前の PDF を再アップロード: 警告", full=False)
        page.get_by_role("button", name="キャンセル").click()

        dark = browser.new_context(viewport={"width": 1280, "height": 900}, color_scheme="dark", locale="ja-JP")
        dark.add_init_script(STATIC_HEADER)
        page = dark.new_page()
        for path, title in (
            ("/", "ダークモード: メニュー（ランディング）"),
            ("/library", "ダークモード: よむ"),
            ("/new", "ダークモード: わたす"),
        ):
            page.goto(base + path)
            page.wait_for_timeout(500)
            shot(page, title)

        phone = browser.new_context(
            viewport={"width": 390, "height": 844},
            color_scheme="light",
            locale="ja-JP",
            device_scale_factor=2,
            has_touch=True,
            is_mobile=True,
        )
        page = phone.new_page()
        page.goto(base + "/")
        page.wait_for_function("ASKN!==null")  # ホームは数を並べないので、最初の状況が届いたことを待つ
        shot(page, "スマホの幅: メニュー")
        page.goto(base + "/library")
        card(page).wait_for()
        shot(page, "スマホの幅: よむ（使用量のカード）")
        page.goto(base + "/new")
        page.wait_for_timeout(300)
        shot(page, "スマホの幅: わたす")
        # フロントエンドのチェック表（.claude/skills/frontend-checklist/）: スマホの幅で横スクロールが出ないこと
        for path in ("/", "/new", "/progress", "/library"):
            page.goto(base + path)
            page.wait_for_timeout(300)
            over = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            if over > 0:
                print(f"注意: スマホの幅で {path} が横に {over}px はみ出しています")
        browser.close()
    return shots


def make_pdf(shots: list[tuple[str, Path]], out: Path) -> None:
    """スクリーンショットを、1枚1ページの PDF にまとめる（見出しと、しおり付き）。"""
    doc = pymupdf.open()
    width, head = 820.0, 44.0
    toc = []
    font = next((f for f in JP_FONTS if f.is_file()), None)
    text_font = {"fontname": "jp", "fontfile": str(font)} if font else {"fontname": "japan"}
    for i, (title, png) in enumerate(shots, 1):
        pix = pymupdf.Pixmap(str(png))
        scale = width / pix.width
        page = doc.new_page(width=width + 40, height=pix.height * scale + head + 20)
        page.insert_text((20, 30), f"{i:02d}  {title}", fontsize=15, **text_font)
        page.insert_image(pymupdf.Rect(20, head, 20 + width, head + pix.height * scale), filename=str(png))
        toc.append([1, f"{i:02d} {title}", i])
    doc.set_toc(toc)
    doc.save(str(out), garbage=3, deflate=True)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="画面を Playwright で一通り操作し、スクリーンショットを PDF にまとめる")
    p.add_argument("--out", type=Path, default=OUT_DIR / "ui-tour.pdf", help="作る PDF")
    p.add_argument("--open", action="store_true", help="作ったあと、PDF を開く")
    args = p.parse_args(argv)
    gh = setup_sandbox(TMP_DIR / "sandbox")
    shots_dir = TMP_DIR / "shots"
    shutil.rmtree(shots_dir, ignore_errors=True)
    shots_dir.mkdir(parents=True)
    srv = serve()
    try:
        shots = run_tour(f"http://127.0.0.1:{srv.server_port}", gh, shots_dir)
    finally:
        srv.shutdown()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    make_pdf(shots, args.out)
    shutil.rmtree(TMP_DIR / "sandbox", ignore_errors=True)  # 残すのは PDF だけ（作業場所とスクリーンショットは消す）
    shutil.rmtree(shots_dir, ignore_errors=True)
    print(f"{len(shots)}枚の画面を、{args.out} にまとめました")
    if args.open and sys.platform == "win32":
        os.startfile(args.out)  # noqa: S606
    return 0


if __name__ == "__main__":
    sys.exit(main())
