"""貼り付けたテキスト・テキストファイル（.txt / .md）を PDF にして、`inbox/` に置く（取り込み `start.py` の最初の工程）。

- Web ページ（`web_to_pdf.py`）・動画（`video_to_pdf.py`）と並ぶ入口。画面（`web.py`）は、変換待ちの印
  （`inbox/<名前>.url.json`、`kind: text`。本文もこの中）を置くだけ。変換は `web_to_pdf.convert_pending` が、
  印の種類を見て、ここの `convert` に回す
- 変換できたら `inbox/<名前>.pdf` ができ、印は消える。入口（貼り付け / ファイル）は `output/text/<名前>/source.json` に残す
- 上限は、貼り付けが 10,000 字、ファイルが 200,000 字（1MB まで。大きさは画面が確かめる）。超えたら、切り詰めずに断る
- PDF にするのは、分け方・重要箇所の手順を同じにするため。仕上がりは「サマリーIssueのみ」だけで（`ask_issue.py`）、
  読み終えたら PDF は消える
- Markdown の見出し（`#` `##` `###`）は、しおりになる（章に分ける手がかり）。ほかの記法は、文字のまま載せる
"""

# ruff: noqa: E501  （日本語の説明は、行が長くなる）
from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path, PurePosixPath

import video_to_pdf
import web_to_pdf
from web_to_pdf import ConvertError, clean_name

MAX_PASTE = 10_000  # 貼り付けの上限（字）
MAX_FILE_CHARS = 200_000  # ファイルの上限（字）。PDF にしたとき、ページの上限（web_to_pdf.MAX_PAGES）に収まる量
MAX_FILE_BYTES = 1024 * 1024  # ファイルの大きさの上限（画面が、読む前に確かめる）
SOURCES = ("paste", "file")
NAME_FROM_TEXT = 40  # 名前を本文の1行目から作るときの、長さ
HEADING = re.compile(r"^(#{1,3})\s+(.+?)(?:\s+#+)?\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")


def check_text(text: str, source: str) -> str:
    """送られた本文を確かめて、整えて返す（改行は LF、先頭の BOM と前後の空行は除く）。取り込めなければ ValueError。"""
    if source not in SOURCES:
        raise ValueError("テキストの送り方が正しくありません")
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿").strip("\n").rstrip()
    if not text.strip():
        raise ValueError("本文が空です")
    if "\x00" in text:
        raise ValueError("テキストではないファイルのようです")
    limit = MAX_PASTE if source == "paste" else MAX_FILE_CHARS
    if len(text) > limit:
        hint = "テキストファイル（.txt / .md）にして送ってください" if source == "paste" else "分けて送ってください"
        raise ValueError(f"本文が長すぎます（{len(text):,}字。上限は {limit:,}字）。{hint}")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as e:  # 対になっていないサロゲート
        raise ValueError("読めない文字が含まれています") from e
    return text


def default_name(text: str, filename: str = "", now: datetime | None = None) -> str:
    """資料の名前を、指定が無いときに作る。ファイル名（拡張子なし）→ 本文の1行目 → 日時。"""
    if filename and (stem := clean_name(PurePosixPath(filename.replace("\\", "/")).stem)):
        return stem
    first = next((line for line in text.split("\n") if line.strip()), "")
    first = re.sub(r"^[#>*\-\s]+", "", first)
    return clean_name(first[:NAME_FROM_TEXT]) or f"text-{now or datetime.now():%Y%m%d-%H%M%S}"


def origin_label(source: str, filename: str) -> str:
    return f"テキストファイル（{filename}）" if source == "file" and filename else "貼り付けたテキスト"


def build_html(title: str, text: str, source: str, filename: str = "") -> str:
    """PDF にする HTML。外から来た文字は、すべてエスケープする。"""
    e = html.escape
    body: list[str] = []
    block: list[str] = []
    fenced = False

    def flush() -> None:
        if block:
            joined = "\n".join(block)
            body.append(f"<p>{e(joined)}</p>")
            block.clear()

    for line in text.split("\n"):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and (m := HEADING.match(line)):
            flush()
            level = len(m.group(1)) + 1  # h1 は資料の名前
            body.append(f"<h{level}>{e(m.group(2))}</h{level}>")
            continue
        if not line.strip() and not fenced:
            flush()
        else:
            block.append(line)
    flush()
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8"><title>{e(title)}</title><style>
body{{font-family:'Noto Sans CJK JP','Yu Gothic','Meiryo',sans-serif;font-size:10.5pt;line-height:1.7;color:#111}}
h1{{font-size:16pt;margin:0 0 .6em}} h2{{font-size:14pt}} h3{{font-size:12pt}} h4{{font-size:11pt}}
p{{white-space:pre-wrap;overflow-wrap:anywhere}} .meta{{color:#555;font-size:9pt}}
</style></head><body><h1>{e(title)}</h1><p class="meta">出どころ: {e(origin_label(source, filename))}</p>
{"".join(body)}</body></html>"""


def convert(request: dict, name: str, inbox: Path, output: Path) -> Path:
    """変換待ちの印の本文を `inbox/<名前>.pdf` にして、出どころを `output/text/<名前>/source.json` に残す。"""
    source, filename = str(request.get("from", "")), str(request.get("filename", ""))
    text = check_text(str(request["text"]), source)
    dest = inbox / f"{name}.pdf"
    tmp = inbox / f"{name}.pdf.tmp"
    inbox.mkdir(exist_ok=True)
    try:
        video_to_pdf.render_pdf(build_html(name, text, source, filename), tmp)
        pages = web_to_pdf.page_count(tmp)
        if pages > web_to_pdf.MAX_PAGES:
            raise ConvertError(
                f"ページ数が多すぎます（{pages}ページ。上限 {web_to_pdf.MAX_PAGES}）。分けて送ってください"
            )
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    folder = output / "text" / name
    folder.mkdir(parents=True, exist_ok=True)
    info = {
        "kind": "text",
        "from": source,
        "filename": filename,
        "chars": len(text),
        "fetched": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    (folder / "source.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return dest
