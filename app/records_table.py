"""作業の実績の表（docs/records.md）を、output/ の JSON から作り直す。

    uv run python records_table.py            # docs/records.md を書き直す
    uv run python records_table.py --check    # 今の records.md と同じか確かめる（違えば 1）

表の数字は、手で書かず、`highlights/*.json`・`references/*.json`・`reading.json` から数える。
`pipeline.py` が仕上げたあとに、自動で呼ばれる。判断メモは、本・号ごとの `notes.json` に書く
（`{"notes": [{"kind": "偏り|例外|判断|注意", "text": "...", "articles": ["p1-6"]}]}`）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUTPUT = REPO / "output"
RECORDS = REPO / "docs" / "records.md"
KINDS = {"pdf": "PDF", "url": "URL", "video": "動画", "text": "テキスト"}
CATEGORIES = ("definition", "evidence", "principle", "practice", "warning")
HEADER = """# 作業の実績（私的な記録）

選定基準（[highlight-criteria.md](highlight-criteria.md)）の根拠にした、号・書籍ごとの結果。
**この表は `app/records_table.py` が `output/` の JSON から作る。手で書き足さない**
（`pipeline.py` が仕上げたとき、自動で更新される）。
判断メモは、本・号ごとの `notes.json` に書く。

このファイルは私的な読書記録なので、公開リポジトリには、書式だけの例を置いている。

「ページあたり」は、ハイライトのあるページあたりの件数。照合は `verified` / `partial` の件数。
"""
COLUMNS = "| ID | 記事 | ページ数 | 件数 | ページあたり | " + " | ".join(CATEGORIES) + " | 照合 | 参考リンク |"


def _load(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def article_row(work: Path, art: dict) -> dict | None:
    """対象の記事1本の集計。ハイライトが無ければ None。"""
    if not art.get("target"):
        return None
    items = _load(work / "highlights" / f"{art['id']}.json").get("highlights") or []
    if not items:
        return None
    refs = _load(work / "references" / f"{art['id']}.json").get("references") or []
    count = {c: sum(1 for h in items if h.get("category") == c) for c in CATEGORIES}
    pages = {h.get("page") for h in items}
    verified = sum(1 for h in items if h.get("verification") == "verified")
    partial = sum(1 for h in items if h.get("verification") == "partial")
    return {
        "id": art["id"],
        "name": art.get("name") or art.get("title") or art["id"],
        "pages": art["last"] - art["first"] + 1,
        "total": len(items),
        "per_page": len(items) / len(pages),
        "count": count,
        "verified": verified,
        "partial": partial,
        "refs": sum(1 for r in refs if r.get("status") == "ok"),
    }


def work_section(work: Path, kind: str) -> str | None:
    """本・号1つ分の節。対象の記事にハイライトが1本も無ければ None。"""
    plan = _load(work / "articles.json")
    rows = [r for a in plan.get("articles") or [] if (r := article_row(work, a))]
    if not rows:
        return None
    total = sum(r["total"] for r in rows)
    lines = [f"### {work.name}（{KINDS[kind]}）", ""]
    reading = _load(work / "reading.json")
    if reading:
        colors = len(reading.get("colors") or [])
        lines += [
            f"読み方: 目的「{reading.get('purpose', '')}」、色は{colors}色、注意は「{reading.get('warning', '')}」"
            f"（{reading.get('answered', '')}）",
            "",
        ]
    lines += [COLUMNS, "|" + "---|" * (len(CATEGORIES) + 7)]
    for r in rows:
        cells = [
            r["id"], r["name"], r["pages"], r["total"], f"{r['per_page']:.1f}",
            *(r["count"][c] for c in CATEGORIES), f"{r['verified']} / {r['partial']}", r["refs"],
        ]  # fmt: skip
        lines.append("| " + " | ".join(str(c) for c in cells) + " |")
    sums = [sum(r["count"][c] for r in rows) for c in CATEGORIES]
    verified = sum(r["verified"] for r in rows)
    partial = sum(r["partial"] for r in rows)
    refs = sum(r["refs"] for r in rows)
    lines.append(f"| 合計 | | | {total} | | " + " | ".join(map(str, sums)) + f" | {verified} / {partial} | {refs} |")
    notes = _load(work / "notes.json").get("notes") or []
    if notes:
        lines.append("")
        for n in notes:
            where = f"（{', '.join(n['articles'])}）" if n.get("articles") else ""
            lines.append(f"- 【{n.get('kind', '')}】{n.get('text', '')}{where}")
    return "\n".join(lines)


def build(output: Path = OUTPUT) -> str:
    sections = []
    for kind in KINDS:
        for work in sorted((output / kind).glob("*/")) if (output / kind).is_dir() else []:
            if section := work_section(work, kind):
                sections.append(section)
    return HEADER + "\n" + "\n\n".join(sections) + "\n"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description="docs/records.md の表を、output/ の JSON から作り直す")
    p.add_argument("--check", action="store_true", help="書き換えず、今の records.md と同じかだけ確かめる")
    args = p.parse_args(argv)
    text = build()
    if args.check:
        same = RECORDS.is_file() and RECORDS.read_text(encoding="utf-8") == text
        print("同じです" if same else "records.md が、output/ の JSON と違います")
        return 0 if same else 1
    RECORDS.write_text(text, encoding="utf-8", newline="\n")
    print(f"{RECORDS} を書き直しました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
