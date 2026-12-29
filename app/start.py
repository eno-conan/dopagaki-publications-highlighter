"""ダブルクリックで始める入口（`web.py` から呼ばれる）。

    uv run python start.py              # 実行する
    uv run python start.py --dry-run    # 何をするかだけ表示する

やること:
1. `inbox/` の PDF を、`output/pdf/<PDF名>/` に移す（中身は書き換えない）
2. 移した PDF ごとに、許可を絞った Claude（`claude -p`）で、分割案・本文の把握・質問の Issue の作成まで進める（並行は `core.proc.parallel_limit` まで）
3. 回答待ち（質問の Issue が開いていて、まだ反映していない）の本・号ごとに、見張り（`watch.py`）を別ウィンドウで起動する
   - 「作業開始OK」が付くと、反映して、続き（重要箇所の選定〜参考文献〜 Issue を閉じる）まで自動で進む

PC が起動していて、見張りのウィンドウが開いている間だけ働く。ウィンドウを閉じると止まる（もう一度ダブルクリックすれば再開）。
"""

# ruff: noqa: E501  （Claude に渡す日本語のプロンプトは、行が長くなる）
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import web_to_pdf
from core import layout, live, repo_guard, usage
from core.proc import PENDING_PLAN_MARK, PLANNING_MARK, STOP_MARK, kill_tree, parallel_limit, tie_to_me

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "inbox"
OUTPUT = ROOT / "output"
WORK = ROOT / "work-reading"  # 読み物（取り込み〜Issue 作成）の一時ファイルの置き場所。コミットしない（開発の作業は work-dev/）


def scratch_dir(name: str) -> Path:
    """本・号ごとの一時フォルダ（本文の抜き出し・下書き・使い捨てのスクリプト）。作業が終わったら clean_scratch で消す。"""
    return WORK / name


def clean_scratch(name: str) -> bool:
    """本・号の一時フォルダを消す。消したら True。work-reading/ の外や、work-reading/ そのものは消さない。"""
    folder = scratch_dir(name).resolve()
    if not name or folder.parent != WORK.resolve() or not folder.is_dir():
        return False
    shutil.rmtree(folder)
    return True


ISSUE_TITLE = "取り込み確認: "
POLL_SECONDS = 1.0  # 案づくりの Claude が終わったか・中断されたかを、確かめる間隔
PARENT = ".parent.json"  # inbox で、続きの元（親のよみもの）。本の作業フォルダでは parent.json
LINK = ".link.json"  # inbox で、つなぎ先（既存のサマリー Issue）。本の作業フォルダでは link.json
SUPPLEMENTS = (
    ".supplements.json"  # inbox で、PDF（<名前>.pdf）に添えた参考資料の URL。本の作業フォルダでは supplements.json
)

# 分割案・質問の Issue まで進める Claude に許す操作
PLAN_TOOLS = (
    "Read",
    "Write",
    "Edit",
    "Glob",
    "Grep",
    "Bash(uv run python *)",
    "Bash(uv run --directory app python *)",
    "Bash(gh issue *)",
)

PLAN_PROMPT = """\
`inbox/` に置かれた PDF を `output/{kind}/{stem}/{stem}.pdf` に移してあります（中身は書き換えていません）。
AGENTS.md と docs/workflow.md の「自動で進める」の手順に従い、質問の Issue を作るところまで進めてください。

1. `uv run --directory app python plan_issue.py --pdf ../output/{kind}/{stem}/{stem}.pdf` で分割案を作る
   - 書籍（章に分かれた本）は `--unit book --auto-merge` を付ける。雑誌は付けない
   - 目次（しおり）が無くても、`plan_issue.py` が本文から章の見出しを探して案を作る（見つからなければ全体を1記事にする）。案には「目次が無かったため、本文から推定」と記録され、Issue にも出る。人に聞き返さず、そのまま Issue まで進める
   - Web ページ（`output/url/`）は、`plan_issue.py` が基準どおりに分ける（URL が複数なら境目で必ず区切る。本文でない部分・付録は別の記事にして対象外を提案。本文が10ページ以下は分けない。超えるときは、見出しで5ページ以上ごと）。`--ranges` で分け直さない（区切りのページは変えずに、章名を直すのはよい）
   - それ以外は、本文を読んで、推定が明らかにおかしいとき（章が見落とされているなど）だけ、`--ranges FIRST-LAST:章名` で作り直してよい。あとは人が Issue の「分け方を変えたい」で直す
2. 対象の本文を読んで把握し、読み方の推奨（目的、重点にする章）を決める。目的の推奨は、docs/workflow.md の「目的の推奨（ベースの振り分け）」に従う
3. `uv run --directory app python ask_issue.py --plan ../output/{kind}/{stem}/articles.json --title "{stem}" --purpose <目的> --emphasis <重点のID> --create` で、質問の Issue を作る
   - Issue のタイトルは、必ず「取り込み確認: {stem}」になる（`--title` は `{stem}` のままにする）
4. 作った Issue の番号とリンク、分割案の件数を、日本語で短く報告する

`output/{kind}/{stem}/link.json` があれば、これは、すでにサマリー Issue になっている資料（`items`: `url`・`title`・`created`。作成日の古い順）をまとめる取り込み。本文は、新しい情報か、それらの Issue の中身をつなげた文書。`gh issue view <url>` で元の要約を読み、共通点・違い・食い違いを見る。作成日が離れているものは、新旧の食い違いを、時系列で（古い順に）書く。読み方の推奨は、この見方で決める。元の Issue は書き換えない。
`output/{kind}/{stem}/supplements.json` があれば、人が PDF に添えた参考資料の URL（`urls`）。本文と同じく読んで、読み方の推奨を決める助けにする。参考資料は、分け方の対象にも、マーカーの対象にもしない。開けない URL は、飛ばして先へ進み、最後の報告に書く。
重要箇所の選定は、まだ始めない（人が回答してから、見張りが続きを進める）。人の判断（分け方の承認・対象・読み方）は決めない。
作業中に作る一時ファイル（本文の抜き出し・下書き・使い捨てのスクリプト）は、`work-reading/{stem}/` に作る（作業が終わると自動で消える）。
Issue にコメントを書くときは、本文の1行目を必ず `<!-- claude -->` だけにする（人のコメントと見分けるため）。
Bash は、1回に1つのコマンドだけを実行する（`cd` や `&&`・`|` でつながない。許可されず、作業がそこで止まる）。ファイルの中身は Read で読む。
"""


def inbox_pdfs(inbox: Path = INBOX) -> list[Path]:
    return sorted(p for p in inbox.glob("*.pdf") if p.is_file())


def has_inbox_work() -> bool:
    """取り込むものがあるか（PDF、または PDF にする前の Web ページの URL・動画・テキスト）。"""
    return bool(inbox_pdfs()) or bool(web_to_pdf.pending_requests(INBOX))


def convert_web_pages(inbox: Path = INBOX, output: Path = OUTPUT) -> None:
    """変換待ちの Web ページを PDF にする。失敗したものは、理由を画面に出して、ほかの取り込みは続ける。"""
    for name, error in web_to_pdf.convert_pending(inbox, output):
        print(f"{name}: " + ("PDF にしました" if error is None else f"変換できませんでした: {error}"))


def move_file(src: Path, dst: Path) -> None:
    """ファイルを移す。同じ場所なら rename、別のマウントをまたぐなら、中身だけコピーして元を消す。

    shutil.move は、またぐときに、更新日時や権限（copystat）も写そうとする。GCS をマウントした場所
    （Cloud Run）では、それができず `Operation not permitted` で失敗するので、使わない。
    """
    try:
        os.rename(src, dst)
    except OSError:
        shutil.copyfile(src, dst)
        os.unlink(src)


def move_to_output(pdf: Path, output: Path = OUTPUT) -> Path:
    """PDF 名（拡張子なし）のフォルダへ移す。すでに同名のPDFがあるときは、上書きせずエラーにする。"""
    # Web ページ・動画・テキスト由来は、変換のときに url/・video/・text/ の下に出どころを置いてある
    kind = next((k for k in ("url", "video", "text") if (output / k / pdf.stem).exists()), "pdf")
    dest = output / kind / pdf.stem / pdf.name
    if dest.exists():
        raise ValueError(f"{dest} がすでにあります（上書きしません）。inbox の PDF は移していません")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        move_file(pdf, dest)
    except OSError:
        if not any(dest.parent.iterdir()):
            dest.parent.rmdir()  # 空のフォルダが残ると、同じ名前で送り直せない
        raise
    for suffix, kept in ((SUPPLEMENTS, "supplements.json"), (LINK, "link.json"), (PARENT, "parent.json")):
        extra = pdf.with_name(pdf.stem + suffix)
        if extra.is_file():
            move_file(extra, dest.parent / kept)
    return dest


def plan_command(stem: str, kind: str = "pdf") -> list[str]:
    prompt = PLAN_PROMPT.format(stem=stem, kind=kind)
    # stream-json: 使用量（トークン）が最後の result 行に入る（usage.py が読む）。--verbose が要る
    return [
        "claude", "-p", prompt, "--output-format", "stream-json", "--verbose",
        "--permission-mode", "acceptEdits", "--allowedTools", *PLAN_TOOLS,
    ]  # fmt: skip


def open_issues() -> dict[str, int]:
    """開いている「取り込み確認: <名前>」の Issue を、{名前: 番号} で返す。"""
    out = subprocess.run(
        ["gh", "issue", "list", "--state", "open", "--limit", "100", "--json", "number,title"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=60,  # gh が固まっても、見張りが止まらないように
    )
    return {
        i["title"][len(ISSUE_TITLE) :]: i["number"]
        for i in json.loads(out.stdout)
        if i["title"].startswith(ISSUE_TITLE)
    }


def pending_books(issues: dict[str, int], output: Path = OUTPUT) -> list[tuple[Path, int]]:
    """回答待ちの本・号。質問の Issue が開いていて、articles.json があり、まだ反映していない（split.approved が空）もの。"""
    found = []
    for name, number in sorted(issues.items()):
        plan = layout.find_book(output, name) / "articles.json"
        if not plan.is_file():
            continue
        approved = layout.read_plan(plan).get("split", {}).get("approved")
        if not approved:
            found.append((plan, number))
    return found


def watch_command(plan: Path, issue: int) -> str:
    """別ウィンドウで動かす見張りのコマンド（終わっても、結果を読めるように pause する）。"""
    return f'cd /d "{ROOT / "app"}" && uv run python watch.py --plan "{plan}" --issue {issue} & pause'


@dataclass
class Planning:
    """分割案を作っている途中の1件。"""

    proc: subprocess.Popen
    pdf: Path  # 移した先
    log: Path
    began: float


def start_planning(moved: Path) -> Planning:
    """1件の分割案づくりを、裏で始める。"""
    print(f"\n== {moved.stem}: 分割案と質問の Issue を作ります（数分かかります）")
    log = moved.parent / "claude-plan.log"
    began = time.time()
    with log.open("w", encoding="utf-8") as f:
        proc = subprocess.Popen(
            plan_command(moved.stem, layout.book_kind(moved.parent)),
            cwd=ROOT,
            stdout=f,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
        )
    tie_to_me(proc)
    (moved.parent / PLANNING_MARK).touch()
    (moved.parent / PENDING_PLAN_MARK).touch()
    return Planning(proc, moved, log, began)


def finish_planning(job: Planning, code: int) -> None:
    (job.pdf.parent / PLANNING_MARK).unlink(missing_ok=True)
    usage.record(job.pdf.parent, "import", job.log, job.began, time.time(), code)  # 使用量を記録する
    print(f"   {job.pdf.stem} の結果: {usage.result_text(job.log)[-600:] or '(出力なし)'}")
    if code != 0:
        print(f"   Claude が異常終了しました（終了コード {code}）。経過: {job.log}")


def plan_inbox() -> bool:  # noqa: C901
    """inbox が空になるまで、分割案づくりを並行して進める。移せなかった PDF があれば False。

    空いた枠ができるたびに inbox を見直すので、動いている間に届いた PDF・URL も取りこぼさない。
    画面の「中断」は、作業フォルダに印を置くだけ。印があるもの（と、「再開」で PDF が戻されたもの）は、ここで止める。
    """
    limit = parallel_limit(repo_guard.is_remote())
    running: list[Planning] = []
    skipped: set[str] = set()  # 移せなかったもの（何度も試さない）
    for stale in layout.book_folders(OUTPUT):  # 前の回が途中で止まって残った印（動く取り込みは、いつも1つ）
        (stale / PLANNING_MARK).unlink(missing_ok=True)
    try:
        while True:
            convert_web_pages()
            waiting = [p for p in inbox_pdfs() if p.name not in skipped]
            for pdf in waiting[: max(limit - len(running), 0)]:
                try:
                    running.append(start_planning(move_to_output(pdf)))
                except (ValueError, OSError) as e:
                    if not pdf.is_file():
                        continue  # 画面で取りやめた
                    skipped.add(pdf.name)
                    print(f"エラー: {e}", file=sys.stderr)
            if not running and all(p.name in skipped for p in inbox_pdfs()):
                return not skipped
            time.sleep(POLL_SECONDS)
            for job in list(running):
                if job.proc.poll() is None and ((job.pdf.parent / STOP_MARK).exists() or not job.pdf.is_file()):
                    kill_tree(job.proc)
                code = job.proc.poll()
                if code is not None:
                    running.remove(job)
                    finish_planning(job, code)
    finally:
        for job in running:  # 想定外の失敗で抜けるときも、Claude を残さない
            kill_tree(job.proc)
            (job.pdf.parent / PLANNING_MARK).unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:  # noqa: C901
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="inbox の PDF を取り込み、回答待ちの見張りを起動する")
    p.add_argument("--dry-run", action="store_true", help="何をするかだけ表示する")
    p.add_argument(
        "--no-watch", action="store_true", help="回答待ちの見張り（別ウィンドウ）を起動しない（web.py が見張る）"
    )
    p.add_argument("--allow-public", action="store_true", help="書き込み先が公開リポジトリでも止めない（既定は止める）")
    args = p.parse_args(argv)

    try:
        if not args.dry_run:
            repo_guard.require_private(args.allow_public)  # PDF を動かす前に、書き込み先を確かめる
        failed = False
        if args.dry_run:
            pdfs = inbox_pdfs()
            print(f"inbox の PDF: {len(pdfs)}件")
            for pdf in pdfs:
                print(f"[dry-run] {pdf.name} を output/ の下に移し、分割案と質問の Issue を作る")
        else:
            failed = not plan_inbox()

        if args.no_watch:
            return int(failed)
        books = pending_books(open_issues())
        if not books:
            print("\n回答待ちの本・号はありません。")
            return int(failed)
        print(f"\n回答待ち: {len(books)}件")
        for plan, number in books:
            print(f"  - {plan.parent.name}（Issue #{number}）→ 見張りを別ウィンドウで起動します")
            if not args.dry_run:
                flags = subprocess.CREATE_NEW_CONSOLE if sys.platform == "win32" else 0
                subprocess.Popen(["cmd", "/c", watch_command(plan, number)], creationflags=flags, cwd=ROOT / "app")
        if not args.dry_run:
            print("\nIssue にチェックを付けて、最後の「作業開始OK」を付けると、自動で進みます。")
    except (ValueError, OSError, subprocess.CalledProcessError, json.JSONDecodeError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    return int(failed)


if __name__ == "__main__":
    code = main()
    live.ping()  # 開いている画面へ、変わったことをすぐ知らせる（ローカルだけ）
    sys.exit(code)
