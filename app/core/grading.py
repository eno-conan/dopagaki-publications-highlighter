"""評価ケースの、コードで分かる採点（docs/eval.md）。

見つけたものは `{"level", "kind", "value", "where"}` の並びで返す。
level は `error`（許さない誤り。本文に無い数値・固有名詞、本文と違う引用）と、`form`（書き方の決まりから外れたもの）。
数値と英字の語は、本文との突き合わせだけなので、言い換え（英単語の数など）は拾い損ねることがある。人が中身を見て決める。
"""

from __future__ import annotations

import re
import unicodedata

from apply_highlights import CATEGORIES, DANGLING_START, DEFINITION_MAX_CHARS, normalize  # noqa: TID251  定義の置き場所は1つ

GIST_MAX = 80
PARAGRAPH_MAX = 200
POINTS = (3, 5)
KEYWORDS = (2, 3)
ESSENTIALS = (1, 3)
EXTRA_MARK = "原文にない"  # この断り書きがある要約は、囲みと表を「原文にない自分の提案」として突き合わせない

UNITS = {"千": 10**3, "万": 10**4, "億": 10**8, "兆": 10**12, "k": 10**3, "K": 10**3}
UNITS |= {"thousand": 10**3, "million": 10**6, "billion": 10**9, "trillion": 10**12}
NUMBER = re.compile(r"(\d+(?:\.\d+)?)\s*(千|万|億|兆|thousand|million|billion|trillion|[kK](?![A-Za-z]))?")
FOLD_TAG = re.compile(r"</?(?:details|summary)>", re.IGNORECASE)  # 折り畳みの記法（core/markdown_lite.py）
WORD = re.compile(r"[A-Za-z][A-Za-z0-9.+_-]{2,}")
ONES = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen"
ONES = (ONES + " seventeen eighteen nineteen twenty").split()  # noqa: SIM905
MONTHS = "january february march april may june july august september october november december".split()  # noqa: SIM905


def finding(level: str, kind: str, value: str, where: str = "") -> dict:
    return {"level": level, "kind": kind, "value": value, "where": where}


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"(?<=\d),(?=\d{3})", "", text)


def numbers(text: str) -> list[tuple[str, float]]:
    """文の中の数値を、(書かれた数字, 値) の並びで。単位（万・k・million など）は掛ける。"""
    return [(m[1], float(m[1]) * UNITS.get(m[2] or "", 1)) for m in NUMBER.finditer(_plain(text))]


def source_values(source: str) -> set[float]:
    found = {v for _, v in numbers(source)} | {float(d) for d, _ in numbers(source)}
    words = set(re.findall(r"[a-z]+", source.lower()))
    found |= {float(i) for i, w in enumerate(ONES, 1) if w in words}
    found |= {float(i) for i, w in enumerate(MONTHS, 1) if w in words}
    return found


def check_text(text: str, source: str, where: str) -> list[dict]:
    """本文に無い数値（1桁は数え方なので見ない）と、本文に無い英字の語。"""
    values = source_values(source)
    lowered = normalize(source).lower()
    out = [
        finding("error", "number", digits, where)
        for digits, value in numbers(re.sub(r"https?://\S+", " ", text))
        if value >= 10 and not any(abs(value - v) <= abs(value) * 0.005 for v in values)
    ]
    words = WORD.findall(
        unicodedata.normalize("NFKC", re.sub(r"https?://\S+|\[![A-Z]+\]", " ", FOLD_TAG.sub(" ", text)))
    )
    out += [finding("error", "word", w.rstrip("."), where) for w in words if w.rstrip(".").lower() not in lowered]
    return out


def _own_text(summary: str) -> str:
    """自分の提案だと断っている要約は、囲み（`>`）と表を除いた本文だけを返す。"""
    if EXTRA_MARK not in summary:
        return summary
    return "\n".join(line for line in summary.splitlines() if not line.lstrip().startswith((">", "|")))


def paragraphs(markdown: str) -> list[str]:
    """ふつうの段落だけ（囲み・表・箇条書き・見出しは数えない）。"""
    blocks = (b.strip() for b in re.split(r"\n\s*\n", markdown))
    return [b for b in blocks if b and not re.match(r"[>|#]|[-*] |\d+\. ", b)]


def _count(kind: str, items: list, low_high: tuple[int, int], where: str) -> list[dict]:
    low, high = low_high
    return [] if low <= len(items) <= high else [finding("form", kind, str(len(items)), where)]


def check_summary(data: dict, source: str, where: str = "") -> list[dict]:
    """章1つぶんの要約（summaries/<ID>.json の中身）。"""
    gist = str(data.get("gist", "")).strip()
    body = str(data.get("summary", ""))
    points = [str(p) for p in data.get("points") or []]
    out = check_text("\n".join([gist, _own_text(body), *points]), source, where)
    if len(gist) > GIST_MAX:
        out.append(finding("form", "gist_length", str(len(gist)), where))
    out += _count("points_count", points, POINTS, where)
    out += [finding("form", "paragraph_length", str(len(p)), where) for p in paragraphs(body) if len(p) > PARAGRAPH_MAX]
    return out


def check_highlights(rows: list[dict], source: str, where: str = "") -> list[dict]:
    text = normalize(source)
    out = []
    for row in rows:
        quote = str(row.get("text", ""))
        if normalize(quote) not in text:
            out.append(finding("error", "quote", quote, where))
        if row.get("category") == "definition" and len(normalize(quote)) > DEFINITION_MAX_CHARS:
            out.append(finding("form", "definition_length", quote, where))
        category = CATEGORIES.get(str(row.get("category")))
        if category and category.group != "know" and DANGLING_START.match(quote.strip()):
            out.append(finding("form", "dangling_start", quote, where))
    return out


def check_keywords(data: dict, source: str) -> list[dict]:
    keywords = [str(x) for x in data.get("keywords") or []]
    essentials = [str(x) for x in data.get("essentials") or []]
    out = check_text("\n".join(keywords + essentials), source, "keywords")
    out += _count("keywords_count", keywords, KEYWORDS, "keywords")
    return out + _count("essentials_count", essentials, ESSENTIALS, "keywords")
