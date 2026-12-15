"""記事（章）ごとの図・表・コード例の数と見出しを、本文から数える。図そのものは切り出さない。

    uv run python figure_index.py --plan ../output/pdf/<書名>/articles.json          # 記事ごとの数を表示する
    uv run python figure_index.py --plan ../output/pdf/<書名>/articles.json --weak   # 題が弱い（推定の）ものを表示する

普通は `plan_issue.py` が分割案を作るときに呼ぶ。結果は、数を `articles.json`（`figures`）、見出しを
`figures.json`（JSON が正。人が題を直せる）に残す。

取り方は、上から順に使う3段。

1. 見出し（`caption`）: 行頭の「図N 題」「表N 題」「リストN 題」（`▼`・`■` つきや `Figure`・`Table`・`Listing` も）。
   「図3 のように」のような本文中の言及は、題にしない
2. 言及した文（`mention`）: 見出しが無い種類は、本文中の言及（「…を比較します（表1）。」）から番号を取り、
   その番号を最初に言及した文の前後を題にする（番号は記事ごとに1から数える）
3. AI が整える（`ai`）: 2 で題が弱いものだけ、Claude が `figures.json` の `title` を10文字程度に書き換え、
   `source` を `ai` にする。正確な文言でなくてよい（コードは、このコマンドの `--weak` で一覧を出すだけ）

同じ種類の見出しが記事に1つでもあれば、その種類の言及は数えない（書籍の「第2章の図2-1を参照」のような、
ほかの章への参照を、この章の図に数えないため）。見出しが無い雑誌では、言及の数が「言及された図表の数」になる。
言及があっても、ページに本体があるとは限らない。
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import unicodedata
from pathlib import Path

import pymupdf

FIGURES_NAME = "figures.json"
KINDS = ("figure", "table", "code")  # 図（非定型）/ 表（定型）/ コード例
KIND_LABEL = {"figure": "図", "table": "表", "code": "コード例"}
KIND_PREFIX = {"figure": "図", "table": "表", "code": "リスト"}  # 見出しで使う語
CAPTION_SOURCES = ("caption",)  # 確かなもの。これ以外は推定（一覧に「（推定）」と付ける）
SHOWN_TITLES = 30  # 一覧の折りたたみに載せる題の数（種類ごと・記事ごと）。Issue の本文を長くしすぎない
MENTION_CHARS = 40  # 言及した文の題の長さの上限

_KIND_WORDS = {
    "図": "figure",
    "fig": "figure",
    "figure": "figure",
    "表": "table",
    "table": "table",
    "リスト": "code",
    "listing": "code",
}
_NUM = r"[0-9０-９]+(?:\s*[-－ー.．]\s*[0-9０-９]+)*"
_WORD = r"図|表|リスト|Figure|Fig\.?|Table|Listing"
CAPTION_RE = re.compile(rf"^\s*[▼■●◆□▲▶]?\s*({_WORD})\s*({_NUM})\s*(?:[:：.．、]|\s)\s*(\S.*)$", re.IGNORECASE)
# 「代表1」「発表1」「地図1」のような熟語・「ブラックリスト1」を、言及に数えない
MENTION_RE = re.compile(
    rf"(?:(?<![一-龥ァ-ヶーA-Za-z])(図|表|リスト)\s?({_NUM})|\b(Figure|Fig\.?|Table|Listing)\s*({_NUM}))",
    re.IGNORECASE,
)
# 題が「のように…」のような文の続きに見えるときは、見出しではない
SENTENCE_START = re.compile(r"^(の|を|は|が|で|に|と|も|や|から|より|など|について|では|には|として|という|です|ます)")
TITLE_MAX = 60


def normalize_number(raw: str) -> str:
    """全角を半角にして、区切りを `-` か `.` にそろえる（例: `３－１` → `3-1`）。"""
    s = unicodedata.normalize("NFKC", raw)
    s = re.sub(r"\s+", "", s)
    return s.replace("ー", "-")


def kind_of(word: str) -> str:
    return _KIND_WORDS[word.lower().rstrip(".")]


def is_caption_title(title: str) -> bool:
    """見出しの題らしいか。文の続き（「のように…」）や長い文は、見出しではない。"""
    title = title.strip()
    if not title or len(title) > TITLE_MAX or "。" in title:
        return False
    return not (SENTENCE_START.match(title) or re.match(r"[a-z]", title))


def find_captions(text: str, page: int) -> list[dict]:
    """ページの本文から、行頭の見出し（図・表・リスト）を探す。"""
    found = []
    for line in text.splitlines():
        m = CAPTION_RE.match(line)
        if not m or not is_caption_title(m[3]):
            continue
        found.append(
            {
                "kind": kind_of(m[1]),
                "number": normalize_number(m[2]),
                "title": re.sub(r"\s+", " ", m[3]).strip(),
                "page": page,
                "source": "caption",
            }
        )
    return found


def flatten(text: str) -> str:
    """ページの本文を、文として読める形にする（日本語の行末の改行は詰め、それ以外は空白にする）。"""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"(?<=[^\x00-\x7f])\n", "", text)
    return re.sub(r"\s*\n\s*", " ", text)


def mention_title(flat: str, start: int, end: int) -> str:
    """言及を含む文の前後を、短い題にする（推定。あとで AI が整えてよい）。"""
    s = flat.rfind("。", 0, start) + 1
    e = flat.find("。", end)
    e = len(flat) if e < 0 else e + 1
    if e - s > MENTION_CHARS:
        s, e = max(s, start - 15), min(e, end + 25)
    return re.sub(r"\s+", " ", flat[s:e]).strip(" 、,")


def find_mentions(text: str, page: int) -> list[dict]:
    flat = flatten(text)
    found = []
    for m in MENTION_RE.finditer(flat):
        word, number = (m[1], m[2]) if m[1] else (m[3], m[4])
        found.append(
            {
                "kind": kind_of(word),
                "number": normalize_number(number),
                "title": mention_title(flat, m.start(), m.end()),
                "page": page,
                "source": "mention",
            }
        )
    return found


def scan_pages(doc: pymupdf.Document, ranges: list[list[int]]) -> list[dict]:
    """ページ範囲（記事のもの）から、図・表・コード例の見出しを集める。3段の1と2。"""
    captions: list[dict] = []
    mentions: list[dict] = []
    for first, last in ranges:
        for n in range(first, last + 1):
            text = doc[n - 1].get_text("text")
            captions += find_captions(text, n)
            mentions += find_mentions(text, n)
    items: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for item in captions:  # 見出しは、種類と番号ごとに最初の1つ
        key = (item["kind"], item["number"])
        if key not in seen:
            seen.add(key)
            items.append(item)
    captioned = {i["kind"] for i in items}
    for item in mentions:  # 見出しがある種類の言及は、ほかの章への参照かもしれないので数えない
        key = (item["kind"], item["number"])
        if item["kind"] not in captioned and key not in seen:
            seen.add(key)
            items.append(item)
    return items


MIN_IMAGE_PX = 64  # これより小さい画像（罫線・アイコン・飾り）は、数えない


def count_images(doc: pymupdf.Document, ranges: list[list[int]]) -> int:
    """ページ範囲に埋め込まれた画像の数。同じ画像（ロゴなど）が何ページにあっても1枚と数える。"""
    seen: set[int] = set()
    for first, last in ranges:
        for n in range(first, last + 1):
            for img in doc[n - 1].get_images(full=True):
                if img[2] >= MIN_IMAGE_PX and img[3] >= MIN_IMAGE_PX:
                    seen.add(img[0])
    return len(seen)


def counts_of(items: list[dict]) -> dict[str, int]:
    return {k: sum(1 for i in items if i["kind"] == k) for k in KINDS}


def estimated_kinds(items: list[dict]) -> list[str]:
    """数や題が推定（見出しではない）の種類。"""
    return [k for k in KINDS if any(i["kind"] == k and i.get("source") not in CAPTION_SOURCES for i in items)]


def ranges_of(article) -> list[list[int]]:
    return [list(r) for r in (article.ranges or [[article.first, article.last]])]


def build_index(doc: pymupdf.Document, articles: list, old: dict | None = None, *, rescan: bool = False) -> dict:
    """記事ごとの図・表・コード例を `figures.json` の形にして返し、数を各記事（`figures`・`figures_estimated`）に書く。

    読めない記事（文字なし・文字化け）は、数えない。ページ範囲が前回と同じ記事は、前回の結果をそのまま使う
    （人や AI が直した題を消さない）。`rescan=True` のときは、すべて数え直す。
    """
    previous = (old or {}).get("articles", {})
    out: dict = {}
    for a in articles:
        a.figures, a.figures_estimated = {}, []
        ranges = ranges_of(a)
        prev = previous.get(a.id)
        same = bool(prev) and prev.get("pages") == ranges and not rescan
        images = prev["images"] if same and "images" in prev else count_images(doc, ranges)
        a.images = images  # 文字が読めない記事（広告・画像だけ）でも、画像の数は数える
        if a.readable in ("none", "garbled"):
            continue
        items = prev.get("items", []) if same else scan_pages(doc, ranges)
        out[a.id] = {"pages": ranges, "images": images, "items": items}
        a.figures = counts_of(items)
        a.figures_estimated = estimated_kinds(items)
    return {"articles": out}


def load_index(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def save_index(path: Path, index: dict) -> None:
    """記事ごとに、ページ範囲と、見出し1つを1行で書く（人が読んで直しやすいように）。"""
    entries = []
    for aid, e in index["articles"].items():
        items = ",\n".join("      " + json.dumps(i, ensure_ascii=False) for i in e["items"])
        body = (
            f'    {json.dumps(aid)}: {{\n      "pages": {json.dumps(e["pages"])},\n'
            f'      "images": {json.dumps(e.get("images", 0))},\n      "items": ['
        )
        body += f"\n{items}\n      ]\n    }}" if e["items"] else "]\n    }"
        entries.append(body)
    text = '{\n  "articles": {\n' + ",\n".join(entries) + "\n  }\n}\n"
    assert json.loads(text) == index
    path.write_text(text, encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------- 質問の Issue に添える


def count_line(figures: dict[str, int], estimated: list[str], images: int | None = None) -> str:
    """一覧に添える1行。例: `図12 / 表5 / コード例3（推定） / 画像8枚`。数が0の種類は出さない。
    図表が全部0なら「図表の言及なし」。画像は、数えていて1枚以上あるときだけ添える。"""
    parts = [f"{KIND_LABEL[k]}{figures[k]}" for k in KINDS if figures.get(k)]
    line = " / ".join(parts) + ("（推定）" if parts and estimated else "") if parts else "図表の言及なし"
    return f"{line} / 画像{images}枚" if images else line


def summary_line(article: dict) -> str:
    """記事1つの、図・表・コード例・画像の数の1行。数えていなければ空。
    本文が読めず図表を数えていない記事（広告・画像だけ）は、画像の数だけ。"""
    figures, images = article.get("figures"), article.get("images")
    if figures:
        return count_line(figures, article.get("figures_estimated") or [], images)
    return f"画像{images}枚" if images else ""


def display_label(item: dict) -> str:
    return f"{KIND_PREFIX[item['kind']]}{item['number']}"


def detail_html(items: list[dict]) -> str:
    """題の一覧。折りたたみ（`<details>`）の1行。題が多いときは、種類ごとに先頭だけ出す。"""
    rows = []
    for k in KINDS:
        of_kind = [i for i in items if i["kind"] == k]
        if not of_kind:
            continue
        titles = [html.escape(f"{display_label(i)} {i['title']}".strip()) for i in of_kind[:SHOWN_TITLES]]
        more = f"、ほか{len(of_kind) - SHOWN_TITLES}件" if len(of_kind) > SHOWN_TITLES else ""
        guess = "（推定）" if any(i.get("source") not in CAPTION_SOURCES for i in of_kind) else ""
        rows.append(f"{KIND_LABEL[k]}{guess}: " + "、".join(titles) + more)
    return "<details><summary>題を見る</summary>" + "<br>".join(rows) + "</details>" if rows else ""


def issue_lines(article: dict, index: dict | None) -> list[str]:
    """質問の Issue の章の一覧に添える行（チェックボックスの下の、インデントした行）。数が無い記事は添えない。"""
    summary = summary_line(article)
    if not summary:
        return []
    lines = [f"  {summary}"]
    items = ((index or {}).get("articles", {}).get(article["id"]) or {}).get("items") or []
    detail = detail_html(items)
    if detail:
        lines.append(f"  {detail}")
    return lines


# --------------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(
        description="記事（章）ごとの図・表・コード例の数と見出しを表示する（figures.json を読む）"
    )
    p.add_argument("--plan", type=Path, required=True, help="articles.json")
    p.add_argument("--weak", action="store_true", help="題が推定（言及した文）のものを出す。AI が題を整える対象")
    args = p.parse_args(argv)
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    index = load_index(args.plan.with_name(FIGURES_NAME))
    if index is None:
        print(f"{FIGURES_NAME} がありません。plan_issue.py で分割案を作ると作られます", file=sys.stderr)
        return 1
    for a in plan["articles"]:
        e = index["articles"].get(a["id"])
        if e is None:
            continue
        items = [i for i in e["items"] if not args.weak or i["source"] == "mention"]
        if args.weak and not items:
            continue
        print(f"{a['id']} {a['title']}: {summary_line(a) or '数えていません'}")
        if args.weak:
            for i in items:
                print(f"  p.{i['page']} {display_label(i)}: {i['title']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
