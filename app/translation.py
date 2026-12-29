"""英語の記事の全文和訳（`translations/<ID>.md`）。回答で「全文の和訳も作る」を選んだ資料にだけ付ける。

訳すのは Claude（書き方は docs/workflow.md の「全文の和訳を付ける」）。ここでは、次を受け持つ。

- offered: 質問の Issue で、和訳を選べるようにするか（原文が英語の章がある。動画の字幕は対象外）
- wanted / problems: 仕上げのとき、和訳が要る章と、抜け・途中までの和訳（あれば、完了にしない）
- load: 「よむ」の詳細に出す中身。Issue には載せない（全文なので、置くのはこのアプリの中だけ）
"""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path

import pymupdf

from core import layout, markdown_lite

FOLDER = "translations"
MIN_RATIO = 0.2  # 訳文の字数 ÷ 原文の字数。日本語訳は、ふつう原文の4〜6割。これより短ければ、途中で終わっている
MIN_CHARS = 400  # これより短いものは、訳す本文が無い（表紙・部の扉）
MAX_KANA = 0.12  # 英語の記事に混ざってよい、かなの割合（Web ページの、日本語の広告や案内）
_TITLE = re.compile(r"\A\s*#\s+(.+?)\s*#*\s*(?:\n|\Z)")


def _size(text: str) -> int:
    return len("".join(text.split()))


def is_english(text: str) -> bool:
    """原文が英語か（かなが少なく、文字の半分以上が英字）。文字のほとんど無い表紙・扉は、訳す本文が無いので False。"""
    if _size(text) < MIN_CHARS:
        return False
    latin, kana = len(re.findall(r"[A-Za-z]", text)), len(re.findall(r"[ぁ-ヿ]", text))
    return latin > 0 and latin * 2 >= _size(text) and kana < (kana + latin) * MAX_KANA


def _sources(plan_path: Path) -> dict[str, str]:
    """記事の ID ごとの、原文の本文。PDF が無い（「サマリーIssueのみ」の仕上げのあと）・開けないときは、空。"""
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    pdf = plan_path.parent / str(plan.get("pdf") or "")
    if not pdf.is_file():
        return {}
    found = {}
    with contextlib.suppress(pymupdf.FileDataError, ValueError, IndexError), pymupdf.open(pdf) as doc:
        for a in plan["articles"]:
            ranges = a.get("ranges") or [[a["first"], a["last"]]]
            found[a["id"]] = "\n".join(doc[n - 1].get_text() for first, last in ranges for n in range(first, last + 1))
    return found


def offered(plan_path: Path) -> bool:
    """和訳を選べるようにするか。"""
    if layout.source_of(plan_path.parent).get("kind") == "video":
        return False
    return any(is_english(text) for text in _sources(plan_path).values())


def _wanted(plan_path: Path) -> dict[str, str]:
    reading = plan_path.parent / "reading.json"
    if not reading.is_file() or json.loads(reading.read_text(encoding="utf-8")).get("translation") is not True:
        return {}
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    targets = {a["id"] for a in plan["articles"] if a.get("target")}
    return {i: text for i, text in _sources(plan_path).items() if i in targets and is_english(text)}


def wanted(plan_path: Path) -> list[str]:
    """和訳が要る（頼まれていて、対象で、原文が英語の）記事の ID。"""
    return list(_wanted(plan_path))


def problems(plan_path: Path) -> list[str]:
    """和訳の抜けと、途中で終わっていそうなもの。"""
    found = []
    for i, source in _wanted(plan_path).items():
        path = plan_path.parent / FOLDER / f"{i}.md"
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        if not text.strip():
            found.append(f"{i}: 全文の和訳（{FOLDER}/{i}.md）がまだありません")
        elif _size(text) < _size(source) * MIN_RATIO:
            found.append(
                f"{i}: 全文の和訳が短すぎます（原文 {_size(source)}字に対して {_size(text)}字。最後まで訳してください）"
            )
    return found


def load(folder: Path) -> list[dict]:
    """「よむ」の詳細に出す、章ごとの和訳。先頭の `# 題` は、章の見出しに使う（本文では、くり返さない）。"""
    if not (folder / FOLDER).is_dir():
        return []
    titles: dict[str, str] = {}
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
        plan = json.loads((folder / "articles.json").read_text(encoding="utf-8"))
        titles = {a["id"]: a["title"] for a in plan["articles"]}
    files = {p.stem: p for p in (folder / FOLDER).glob("*.md")}
    found = []
    for i in [*(i for i in titles if i in files), *sorted(files.keys() - titles.keys())]:
        try:
            text = files[i].read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        m = _TITLE.match(text)
        body = text[m.end() :] if m else text
        if body.strip():
            title = m.group(1) if m else titles.get(i, i)
            found.append({"id": i, "title": title, "html": markdown_lite.render(body)})
    return found
