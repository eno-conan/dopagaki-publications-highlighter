"""PDF処理のメタモルフィックテスト・不変条件（Issue #228）。

正解のPDFを用意せず、「結果どうしの関係」で確かめる（テストオラクル問題への対応）。
入力の作り方は乱数だが、シードを固定して毎回同じ入力にする。
"""

from __future__ import annotations

import random
from pathlib import Path

import pymupdf
import pytest

import apply_highlights as ah
import plan_issue
import split_pdf

SEEDS = range(20)


# --------------------------------------------------------------------------- plan_issue


def random_articles(rng: random.Random) -> list[plan_issue.Article]:
    """ページを隙間なく覆う、本編の章（と、ときどき部の扉・索引）の並び。"""
    articles: list[plan_issue.Article] = []
    page = 1
    for i in range(rng.randint(1, 15)):
        pages = rng.choice([1, 3, 8, 12, 20, 29, 30, 45])
        kind = rng.random()
        if kind < 0.1:
            chars, title = 0, f"部の扉{i}"  # 文字がほとんど無い
        elif kind < 0.15:
            chars, title = 5000, f"索引{i}"  # 本編ではない
        else:
            chars, title = 5000, f"第{i}章"
        first, last = page, page + pages - 1
        articles.append(
            plan_issue.Article(
                id=plan_issue.article_id(first, last),
                title=title,
                section="",
                first=first,
                last=last,
                chars=chars,
                readable="ok",
            )
        )
        page = last + 1
    return articles


def lengths(group: list[plan_issue.Article]) -> int:
    return group[-1].last - group[0].first + 1


@pytest.mark.parametrize("seed", SEEDS)
def test_auto_merge_groups_are_disjoint_and_contiguous(seed):
    articles = random_articles(random.Random(seed))
    pos = {a.id: i for i, a in enumerate(articles)}
    used: list[str] = []
    for ids in plan_issue.plan_auto_merge(articles):
        assert len(ids) >= 2
        idx = [pos[i] for i in ids]
        assert idx == list(range(idx[0], idx[0] + len(idx)))  # 隣どうしだけ（すき間なし）
        used.extend(ids)
    assert len(used) == len(set(used))  # 重ならない


@pytest.mark.parametrize("seed", SEEDS)
def test_auto_merge_covers_pages_without_gap_or_overlap(seed):
    """合体したあとも、記事のページ範囲は重ならず、すき間なく元と同じページを覆う。"""
    articles = random_articles(random.Random(seed))
    total = articles[-1].last
    merged = list(articles)
    for ids in plan_issue.plan_auto_merge(articles):
        group = [a for a in articles if a.id in ids]
        merged = [a for a in merged if a.id not in ids[1:]]
        for a in merged:
            if a.id == ids[0]:
                a.last = group[-1].last
    assert merged[0].first == 1 and merged[-1].last == total
    for prev, nxt in zip(merged, merged[1:], strict=False):
        assert nxt.first == prev.last + 1


@pytest.mark.parametrize("seed", SEEDS)
def test_auto_merge_makes_all_but_last_unit_long_enough(seed):
    """合体した単位は、最後の1つ以外30ページ以上。（合体しなかった章は対象外）"""
    articles = random_articles(random.Random(seed))
    pos = {a.id: i for i, a in enumerate(articles)}
    groups = plan_issue.plan_auto_merge(articles)
    for ids in groups[:-1]:
        group = articles[pos[ids[0]] : pos[ids[-1]] + 1]
        assert lengths(group) >= plan_issue.MIN_PAGES


def test_auto_merge_is_idempotent_when_every_chapter_is_long():
    articles = [
        plan_issue.Article(f"p{i * 40 + 1}-{i * 40 + 40}", f"第{i}章", "", i * 40 + 1, i * 40 + 40, 5000, "ok")
        for i in range(5)
    ]
    assert plan_issue.plan_auto_merge(articles) == []


# --------------------------------------------------------------------------- split_pdf


def make_pdf(path: Path, pages: int, toc: list[list] | None = None) -> Path:
    doc = pymupdf.open()
    for n in range(1, pages + 1):
        page = doc.new_page()
        page.insert_text((50, 100), f"PAGE-{n:03d} unique body text", fontsize=12)
    if toc:
        doc.set_toc(toc)
    doc.save(path)
    doc.close()
    return path


def page_texts(path: Path) -> list[str]:
    with pymupdf.open(path) as doc:
        return [p.get_text().strip() for p in doc]


@pytest.mark.parametrize("a,m,b", [(1, 1, 2), (2, 5, 9), (3, 3, 10), (1, 9, 10)])
def test_extract_ranges_splitting_a_range_keeps_page_count_and_text(tmp_path, a, m, b):
    src = make_pdf(tmp_path / "src.pdf", 10)
    whole = tmp_path / "whole.pdf"
    left = tmp_path / "left.pdf"
    right = tmp_path / "right.pdf"
    n_whole = split_pdf.extract_ranges(src, [(a, b)], whole)
    n_left = split_pdf.extract_ranges(src, [(a, m)], left)
    n_right = split_pdf.extract_ranges(src, [(m + 1, b)], right) if m < b else 0
    assert n_whole == n_left + n_right == b - a + 1
    joined = page_texts(left) + (page_texts(right) if m < b else [])
    assert joined == page_texts(whole)


def test_extract_ranges_concatenation_equals_multi_range(tmp_path):
    src = make_pdf(tmp_path / "src.pdf", 10)
    multi = tmp_path / "multi.pdf"
    split_pdf.extract_ranges(src, [(2, 3), (7, 9)], multi)
    assert page_texts(multi) == page_texts(src)[1:3] + page_texts(src)[6:9]


@pytest.mark.parametrize("seed", SEEDS)
def test_shift_toc_keeps_only_entries_in_range_and_round_trips(seed):
    rng = random.Random(seed)
    toc = [[1, "章", 1]]
    for i in range(rng.randint(3, 12)):
        toc.append([rng.randint(1, min(3, toc[-1][0] + 1)), f"項{i}", rng.randint(1, 40)])
    toc.sort(key=lambda e: e[2])
    toc[0][0] = 1
    first = rng.randint(1, 20)
    last = rng.randint(first, 40)
    shifted = split_pdf.shift_toc(toc, first, last)
    inside = [e for e in toc if first <= e[2] <= last]
    assert [e[1] for e in shifted] == [e[1] for e in inside]  # 範囲内の項目だけが、順に残る
    assert all(1 <= e[2] <= last - first + 1 for e in shifted)
    # ページ番号のずらしを戻すと、元に戻る
    assert [e[2] + first - 1 for e in shifted] == [e[2] for e in inside]


def test_shift_toc_hierarchy_is_valid_for_set_toc():
    toc = [[1, "A", 1], [2, "A1", 2], [3, "A1a", 3], [2, "A2", 4], [1, "B", 6]]
    shifted = split_pdf.shift_toc(toc, 3, 6)
    assert shifted[0][0] == 1  # 先頭は階層1
    assert all(b[0] <= a[0] + 1 for a, b in zip(shifted, shifted[1:], strict=False))  # 階層は1ずつしか深くならない


# --------------------------------------------------------------------------- apply_highlights


MESSY = "  Ａｐｐｌｅ\u3000 pie\t\n 100 ％  "


@pytest.mark.parametrize("text", [MESSY, "", "abc", "日本語 の 文章\n改行"])
def test_normalize_is_idempotent_and_has_no_whitespace(text):
    once = ah.normalize(text)
    assert ah.normalize(once) == once
    assert not any(ch.isspace() for ch in once)


BODY_LINES = [
    "The quick brown fox jumps over the lazy dog.",
    "Pack my box with five dozen liquor jugs.",
    "How vexingly quick daft zebras jump today.",
]


def make_text_pdf(path: Path) -> pymupdf.Document:
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(BODY_LINES):
        page.insert_text((50, 100 + i * 20), line, fontsize=11)
    return doc


def rects_of(doc: pymupdf.Document, text: str) -> list[tuple[float, ...]]:
    chars = ah.page_chars(doc[0])
    return [tuple(round(v, 2) for v in r) for group in ah.find_rects(chars, text) for r in group]


@pytest.mark.parametrize(
    "variant",
    ["quick brown fox", "quick  brown\nfox", " quick\tbrown fox ", "quickbrownfox", "ｑｕｉｃｋ ｂｒｏｗｎ ｆｏｘ"],
)
def test_find_rects_is_insensitive_to_whitespace_in_the_quote(tmp_path, variant):
    doc = make_text_pdf(tmp_path / "t.pdf")
    base = rects_of(doc, "quick brown fox")
    assert base
    assert rects_of(doc, variant) == base


def test_apply_highlights_is_order_independent(tmp_path):
    texts = ["quick brown fox", "five dozen liquor", "daft zebras"]

    def run(order: list[str]) -> dict[str, list[tuple[float, ...]]]:
        doc = make_text_pdf(tmp_path / "t.pdf")
        hs = [ah.Highlight(page=1, text=t, category="x", reason="r") for t in order]
        results = ah.apply_highlights(doc, hs, dry_run=True)
        return {r.highlight.text: [tuple(round(v, 2) for v in rc) for rc in r.rects] for r in results}

    assert run(texts) == run(list(reversed(texts)))


def test_adding_a_highlight_does_not_move_the_others(tmp_path):
    def run(texts: list[str]) -> dict[str, list[tuple[float, ...]]]:
        doc = make_text_pdf(tmp_path / "t.pdf")
        hs = [ah.Highlight(page=1, text=t, category="x", reason="r") for t in texts]
        results = ah.apply_highlights(doc, hs, dry_run=True)
        return {r.highlight.text: [tuple(round(v, 2) for v in rc) for rc in r.rects] for r in results}

    before = run(["quick brown fox", "daft zebras"])
    after = run(["quick brown fox", "five dozen liquor", "daft zebras"])
    assert {k: after[k] for k in before} == before
