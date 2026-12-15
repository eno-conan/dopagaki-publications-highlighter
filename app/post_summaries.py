"""章・記事ごとの日本語の要約JSON（`summaries/<ID>.json`）を、Issue のコメントとして投稿する。

    uv run python post_summaries.py --summary ../output/pdf/<書名>/summaries/p11-64.json            # 本文を表示するだけ
    uv run python post_summaries.py --summary ../output/pdf/<書名>/summaries/p11-64.json --issue 19 --sync

英語の本・記事を、全文を訳さずに読むための要約。ハイライトは原文のまま付け、日本語は要約と、重要箇所の `reason` に書く。
1つの章（記事）につきコメント1つ。あれば書き換え、無ければ投稿する（`--sync`）。JSON が正で、Issue は表示先。

JSON の形式:
    {"title": "章の題", "gist": "この章を一言で言うと（1〜2文）",
     "summary": "要約（日本語の Markdown。段落は空行で分ける）", "points": ["要点1", "要点2"]}

原文が英語の章だけ、末尾に「原文は英語です」の注記が付く（`highlights/<ID>.json` の文字から判定する）。

`gist` は、コメントの冒頭に `> [!IMPORTANT]` の囲みとして出る。章ごとに必ず書く。
そのため `summary` には `[!IMPORTANT]` を使わない（冒頭の1つを目立たせるため）。

`summary` と `points` は Markdown。Issue では GitHub が描き、
画面（「よむ」）では `markdown_lite.py` が同じ見た目にする。
`> [!TIP]` などのアラートも使える（書き方と使いどころは docs/workflow.md の「日本語の要約を付ける」）。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import post_references
from core import repo_guard
from core.summary_md import with_gist


def marker(sum_id: str) -> str:
    return f"<!-- summary:{sum_id} -->"


def load_summary(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("summary"), str) or not data["summary"].strip():
        raise ValueError(f"{path.name}: summary（要約の文章）がありません")
    if not isinstance(data.get("gist"), str) or not data["gist"].strip():
        raise ValueError(f"{path.name}: gist（冒頭に出す結論の1〜2文）がありません")
    if "[!IMPORTANT]" in data["summary"]:
        raise ValueError(f"{path.name}: summary に [!IMPORTANT] は使えません（冒頭の gist だけ）")
    points = data.get("points", [])
    if not isinstance(points, list) or not all(isinstance(x, str) and x.strip() for x in points):
        raise ValueError(f"{path.name}: points は、文字列の配列にしてください")
    return data


def english_source(summary_path: Path) -> bool:
    """原文が英語か。同じ章の重要箇所（highlights/<ID>.json。原文のまま）に、かながほとんど無ければ英語とみなす。
    重要箇所が無い・読めないときは、分からないので False。"""
    path = summary_path.parent.parent / "highlights" / summary_path.name
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["highlights"]
        text = "".join(str(h["text"]) for h in rows)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    latin = len(re.findall(r"[A-Za-z]", text))
    kana = len(re.findall(r"[ぁ-ヿ]", text))
    return latin > 0 and kana / (kana + latin) < 0.05


def render_comment(sum_id: str, data: dict, english: bool = False) -> str:
    lines = [marker(sum_id), f"## {data.get('title') or sum_id}", "", with_gist(data), ""]
    if data.get("points"):
        lines += ["### 要点", "", *[f"- {p.strip()}" for p in data["points"]], ""]
    if english:
        lines.append("_原文は英語です。マーカーは原文のまま付けてあります（メモは日本語）。_")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="日本語の要約JSONを Issue のコメントにする（既定は表示だけ）")
    p.add_argument("--summary", type=Path, required=True, help="summaries/<ID>.json")
    p.add_argument("--issue", type=int, help="投稿先の Issue 番号（読み方の Issue）")
    p.add_argument("--sync", action="store_true", help="コメントがあれば書き換え、無ければ投稿する（--issue が要る）")
    p.add_argument("--repo", help="Issue のあるリポジトリ（owner/name）。省略時は、質問の Issue と同じ場所")
    p.add_argument("--allow-public", action="store_true", help="書き込み先が公開リポジトリでも止めない（既定は止める）")
    args = p.parse_args(argv)
    try:
        body = render_comment(args.summary.stem, load_summary(args.summary), english_source(args.summary))
        if not args.sync:
            print(body)
            return 0
        if not args.issue:
            raise ValueError("--sync には --issue が要ります")
        repo_guard.require_private(args.allow_public, args.repo)
        cid = post_references.find_comment_id(args.issue, args.summary.stem, marker, args.repo)
        if cid is not None:
            api = post_references.api_repo(args.repo)
            subprocess.run(
                ["gh", "api", "-X", "PATCH", f"repos/{api}/issues/comments/{cid}", "--input", "-"],
                input=json.dumps({"body": body}),
                text=True,
                encoding="utf-8",
                check=True,
                stdout=subprocess.DEVNULL,
            )
            print(f"#{args.issue} の {args.summary.stem} の要約を更新しました")
        else:
            subprocess.run(
                ["gh", "issue", "comment", str(args.issue), *post_references.repo_flag(args.repo), "--body-file", "-"],
                input=body,
                text=True,
                encoding="utf-8",
                check=True,
            )
            print(f"#{args.issue} に {args.summary.stem} の要約を投稿しました")
    except (ValueError, OSError, json.JSONDecodeError, subprocess.CalledProcessError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
