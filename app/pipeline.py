"""決まった作業を、続けて1回で行う（切り出し・ハイライト → 参考リンクの確認 → Issue のコメント）。

    uv run python pipeline.py --plan ../output/pdf/<書名>/articles.json --issue 19

前提: 重要箇所 `highlights/<ID>.json` と参考文献 `references/<ID>.json` を、先に書いておく（本文を読んで選ぶ部分）。
ここでは、機械的にできる部分だけを順に行う。

1. `build_issue.py`: 対象の記事を切り出して、マーカーを付ける
2. `check_links.py`: `references/*.json` のリンクを取得して確認する
3. `post_summaries.py --sync`: 読み方で日本語の要約を選んだとき、`summaries/*.json` を章ごとに投稿する
   読み方の「仕上がり」が「サマリーIssueのみ」「両方」なら、投稿先は別のサマリー Issue（`digest.py`。なければ作る。
   別のリポジトリ（DOPAGAKI_DIGEST_REPO）に作れる。作ったら、読み方の Issue に URL をコメントする）。
   「サマリーIssueのみ」では 1 の PDF も作らない
4. `post_references.py --refs-dir --sync`: 確認できたリンクだけを、全章をまとめて、重複を除いて、Issue の最後に
   1つのコメントとして投稿する（すでにあれば、最後に置き直す）
5. （`--close` で Issue を閉じたとき）その本・号の一時フォルダ `work-reading/<名前>/` を消す
6. `records_table.py`: 実績の表（`docs/records.md`）を、`output/` の JSON から作り直す（コンテナでは行わない）

どこかで失敗しても、あとの手順は続ける。最後に、人が見るべきこと（マーカーの未適用、載せられなかったリンク）をまとめて表示する。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import build_issue
import check_links
import continuation
import digest
import post_references
import post_summaries
import records_table
import reference_domains
import split_pdf
import start
import translation
from core import layout, live, repo_guard


def summary_wanted(plan_path: Path) -> list[str]:
    """読み方で日本語の要約が選ばれているとき、要約が要る（対象の）記事の ID。選ばれていなければ空。"""
    reading = plan_path.parent / "reading.json"
    if not reading.is_file() or not json.loads(reading.read_text(encoding="utf-8")).get("summary"):
        return []
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    return [a["id"] for a in plan["articles"] if a.get("target")]


def delete_pdfs(folder: Path) -> int:
    """作業フォルダの PDF（元の PDF と、切り出した PDF）を消す。消した件数を返す。

    「サマリーIssueのみ」は、成果がサマリー Issue なので、処理が終わったら PDF は要らない。
    """
    gone = 0
    for pdf in sorted(folder.rglob("*.pdf")):
        pdf.unlink()
        gone += 1
    return gone


def missing_highlights(plan_path: Path) -> list[tuple[str, str]]:
    """重要箇所がまだ無い、対象の記事の (ID, ファイル)。articles.json が無ければ空（ほかの手順がエラーにする）。"""
    if not plan_path.is_file():
        return []
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    found = [
        (a["id"], a.get("highlights") or f"highlights/{a['id']}.json") for a in plan["articles"] if a.get("target")
    ]
    return [(i, name) for i, name in found if not (plan_path.parent / name).is_file()]


def output_kind(plan_path: Path) -> str:
    """読み方の「仕上がり」。pdf（既定）・issue（サマリー Issue のみ）・both。"""
    reading = plan_path.parent / "reading.json"
    if not reading.is_file():
        return "pdf"
    kind = json.loads(reading.read_text(encoding="utf-8")).get("output", "pdf")
    return kind if kind in ("pdf", "issue", "both") else "pdf"


def main(argv: list[str] | None = None) -> int:  # noqa: C901
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="切り出し・ハイライト・リンク確認・コメント投稿を、続けて行う")
    p.add_argument("--plan", type=Path, required=True, help="articles.json")
    p.add_argument("--issue", type=int, help="参考文献を投稿する Issue の番号（省略時は投稿しない）")
    p.add_argument(
        "--title",
        help="サマリー Issue の題に使う書名・号（省略時は、回答で付けたタイトル、無ければ作業フォルダの名前）",
    )
    p.add_argument(
        "--label",
        action="append",
        default=[],
        help="サマリー Issue に付けるラベル（何度でも指定できる。サマリー Issue を作る仕上がりでは必須）",
    )
    p.add_argument("--close", action="store_true", help="マーカーも投稿も問題なく終わったら、--issue の Issue を閉じる")
    p.add_argument("--allow-public", action="store_true", help="書き込み先が公開リポジトリでも止めない（既定は止める）")
    args = p.parse_args(argv)
    if args.issue is not None:
        try:
            repo_guard.require_private(args.allow_public)
        except repo_guard.PublicRepoError as e:
            print(f"エラー: {e}", file=sys.stderr)
            return 1

    try:  # 「サマリーIssueのみ」は build_issue を呼ばず、未承認でも投稿まで進むので、最初に確かめる
        if args.plan.is_file():  # 無いときは、このあとの処理がエラーにする
            split_pdf.require_approval(json.loads(args.plan.read_text(encoding="utf-8")))
    except (ValueError, OSError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    kind = output_kind(args.plan)
    post_issue = args.issue  # 参考文献・要約の投稿先。サマリー Issue があれば、そちら
    post_repo: str | None = None  # サマリー Issue のリポジトリ（owner/name）。読み方の Issue と同じ場所なら None
    todo: list[str] = []
    failed = False  # Issue を閉じてよいか（マーカーの未適用・投稿の失敗があれば閉じない）
    if kind == "issue":
        print("== 1. 切り出し・ハイライト: 仕上がりが「サマリーIssueのみ」なので、PDFは作りません")
    else:
        print("== 1. 切り出し・ハイライト")
        if build_issue.main(["--plan", str(args.plan)]) != 0:
            todo.append("ハイライトの未適用か、エラーがあります（上の表示を見てください）")
            failed = True
        for article_id, name in missing_highlights(args.plan):  # build_issue は、未選定を失敗にしない
            todo.append(f"{article_id}: 重要箇所（{name}）がまだありません")
            failed = True
    if kind != "pdf" and args.issue is not None:
        try:
            made = digest.ensure(
                args.plan,
                args.title or digest.saved_title(args.plan.parent) or args.plan.resolve().parent.name,
                question_issue=args.issue,
                allow_public=args.allow_public,
                labels=args.label,
            )
            post_issue, post_repo = made.number, made.repo
            print(f"サマリー Issue: {digest.issue_url(made.repo, made.number) if made.repo else f'#{made.number}'}")
            if not digest.saved_keywords(args.plan.parent):
                todo.append("サマリー Issue のキーワードがまだありません（keywords.json に2〜3個書いてください）")
                failed = True
            if not digest.saved_essentials(args.plan.parent):
                todo.append("サマリー Issue の「これだけは」がまだありません（keywords.json の essentials に1〜3個）")
                failed = True
            if not args.label:
                todo.append("サマリー Issue のラベルが決まっていません（--label で付けてください）")
                failed = True
            if made.missing_labels:
                todo.append(f"リポジトリに無いラベルは付けていません: {', '.join(made.missing_labels)}")
                failed = True
            if not made.link_posted:
                todo.append(f"読み方の Issue #{args.issue} に、サマリー Issue の URL を書けませんでした")
            continuation.attach_question(args.plan.parent, args.issue)  # 前回、親につなげなかったときのやり直し
        except (OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError) as e:
            todo.append(f"サマリー Issue を作れませんでした（またはラベルを付けられませんでした）: {e}")
            failed = True
            post_issue = None

    for left in continuation.pending(args.plan.parent):  # 続きの資料: 親のサブ Issue にできなかったもの（止めない）
        todo.append(f"{left}を、続きの元のサブ Issue にできませんでした（GitHub で、親を付けてください）")
    refs = sorted((args.plan.parent / "references").glob("*.json"))
    print(f"\n== 2. 参考リンクの確認（{len(refs)}ファイル）")
    for path in refs:
        print(f"-- {path.name}")
        if check_links.main(["--refs", str(path)]) != 0:
            todo.append(f"{path.name}: 載せられないリンクがあります（not_found・login・blocked など）")
    try:  # 載せたサイトのドメイン別の集計（失敗しても、仕上げは止めない）
        reference_domains.run()
    except OSError as e:
        print(f"ドメイン別の集計を書けませんでした: {e}")

    sums = layout.in_article_order(args.plan.parent, "summaries")
    wanted = summary_wanted(args.plan)
    if wanted:
        print(f"\n== 3. 日本語の要約の投稿（{len(sums)}ファイル）")
        for a in wanted:
            if not (args.plan.parent / "summaries" / f"{a}.json").exists():
                todo.append(f"{a}: 日本語の要約（summaries/{a}.json）がまだありません")
                failed = True
        for path in sums:
            if post_issue is None:
                print("--issue が無い（または投稿先を用意できない）ので、投稿しません")
                break
            extra = ["--repo", post_repo] if post_repo else []
            if post_summaries.main(["--summary", str(path), "--issue", str(post_issue), "--sync", *extra]) != 0:
                todo.append(f"{path.name}: 要約を投稿できませんでした")
                failed = True

    for problem in translation.problems(args.plan):  # 全文の和訳（「よむ」だけに出す。Issue には載せない）
        todo.append(problem)
        failed = True

    # 参考文献は、要約のあと、最後に1つのコメントにする（全章をまとめて、重複を除く）
    print("\n== 4. 参考文献の投稿（全章をまとめて、重複を除き、Issue の最後に置く）")
    if post_issue is None:
        print("--issue が無い（または投稿先を用意できない）ので、投稿しません")
    elif refs:
        repo_args = ["--repo", post_repo] if post_repo else []
        refs_dir = str(args.plan.parent / "references")
        if post_references.main(["--refs-dir", refs_dir, "--issue", str(post_issue), "--sync", *repo_args]) != 0:
            todo.append("参考文献を投稿できませんでした")
            failed = True

    if kind == "issue" and not failed and post_issue is not None and refs:  # 消すと戻せないので、そろってから
        gone = delete_pdfs(args.plan.parent)
        if gone:
            print(f"\n仕上がりが「サマリーIssueのみ」なので、PDF {gone} 件を消しました")

    if args.close and args.issue is not None:
        if failed or not refs:
            why = "参考文献がまだありません" if not refs else "マーカーか投稿に問題があります"
            print(f"\n#{args.issue} は閉じません（{why}）")
        else:
            subprocess.run(["gh", "issue", "close", str(args.issue)], check=True, stdout=subprocess.DEVNULL)
            print(f"\n#{args.issue} を閉じました（マーカーと参考文献の作業が終わったため）")
            name = args.plan.resolve().parent.name
            if start.clean_scratch(name):
                print(f"一時フォルダ work-reading/{name}/ を消しました")

    if not repo_guard.is_remote():  # コンテナには git の作業コピーが無いので、実績の表は更新しない
        try:
            records_table.main([])
        except OSError as e:
            todo.append(f"実績の表（docs/records.md）を更新できませんでした: {e}")

    print("\n== 人が見ること")
    for line in todo or ["なし"]:
        print(f"- {line}")
    return 1 if todo else 0


if __name__ == "__main__":
    code = main()
    live.ping()  # 開いている画面へ、変わったことをすぐ知らせる（ローカルだけ）
    sys.exit(code)
