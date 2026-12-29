"""分割案（articles.json）まわりの往復・性質のテスト（Hypothesis が入力を作る）。個別の例は test_plan_issue.py。

1. 保存 → 読み込みで、記事が元に戻る（`plan_issue.save_plan` / `load_plan` / `load_split` / `Article.from_dict`）
2. 同じ形式を書く2つの書き手（`plan_issue.save_plan` と `read_answers.write_plan`）が、同じ文字列を書く（差分テスト）
3. `plan_auto_merge` の案は、いつも `merge_articles` で実行でき、実行しても、ページも記事の順番も失われない
4. 合体した記事は、元の記事（`parts`）に戻せる
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pymupdf
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import plan_issue as pi
import read_answers as ra

SETTINGS = settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
TITLES = st.sampled_from(
    ["第1章　基礎", "第2章 応用", "Rule1 命名", "設計", "前書き", "索引", "付録A", "はじめに", "部の扉", "Chapter 3"]
)


@st.composite
def articles(draw, max_pages: int = 60, max_count: int = 8, gaps: bool = True):
    """ページ範囲が重ならない記事一覧。文字がほとんど無い記事（部の扉）や、前書き・索引も混ぜる。

    gaps=False は、目次から作った案と同じ、間に空きページが無い並び（合体は、間のページも含めて1つにするため）。
    """
    page = 1
    out = []
    for _ in range(draw(st.integers(1, max_count))):
        first = page + (draw(st.integers(0, 2)) if gaps else 0)
        last = first + draw(st.integers(0, max_pages - 1))
        page = last + 1
        out.append(
            pi.Article(
                id=pi.article_id(first, last),
                title=draw(TITLES),
                section="章",
                first=first,
                last=last,
                chars=draw(st.sampled_from([0, 50, 199, 200, 5000])),
                readable=draw(st.sampled_from(["ok", "partial", "garbled", "none"])),
                target=draw(st.sampled_from([None, True, False])),
                name=draw(st.text(min_size=0, max_size=8)),
                note=draw(st.text(min_size=0, max_size=8)),
                highlights=f"highlights/{pi.article_id(first, last)}.json",
                figures=draw(st.sampled_from([{}, {"figure": 2, "table": 1}])),
                figures_estimated=draw(st.sampled_from([[], ["table"]])),
                images=draw(st.sampled_from([None, 0, 3])),
            )
        )
    return out


def blank_doc(pages: int) -> pymupdf.Document:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page()
    return doc


def save(articles, split=None) -> tuple[str, list[dict], dict | None, Path]:
    """一時フォルダに保存して、(ファイルの文字列, 読み込んだ記事, 読み込んだ split, パス) を返す。"""
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "articles.json"
        pi.save_plan(path, Path(d) / "original.pdf", articles, split)
        return path.read_text(encoding="utf-8"), pi.load_plan(path), pi.load_split(path), path


@SETTINGS
@given(articles(), st.sampled_from([None, {"unit": "book", "approved": []}, {"unit": "book", "approved": ["p1-4"]}]))
def test_saved_plan_loads_back_to_the_same_articles(arts, split):
    """性質1: 往復。保存した記事と split が、そのまま読み込める。"""
    _, loaded, loaded_split, _ = save(arts, split)
    assert loaded_split == split
    assert [pi.Article.from_dict(d) for d in loaded] == arts


@SETTINGS
@given(articles(), st.sampled_from([None, {"unit": "book", "approved": ["p1-4"]}]))
def test_both_plan_writers_write_the_same_text(arts, split):
    """性質2: 差分テスト。回答を写す側（read_answers.write_plan）が、保存する側と同じ形で書く。"""
    text, loaded, loaded_split, _ = save(arts, split)
    plan = {"pdf": "original.pdf", "articles": loaded, **({"split": loaded_split} if loaded_split is not None else {})}
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "articles.json"
        ra.write_plan(out, plan)
        assert out.read_text(encoding="utf-8") == text


@SETTINGS
@given(articles(max_pages=80, max_count=12, gaps=False))
def test_auto_merge_plan_is_always_executable_and_loses_nothing(arts):
    """性質3: 自動の合体案は、隣どうし・重ならない・本編だけで、実行しても、ページと順番が失われない。"""
    plan = pi.plan_auto_merge(arts)
    pos = {a.id: i for i, a in enumerate(arts)}
    used: set[str] = set()
    last_end = -1
    for ids in plan:
        assert len(ids) >= 2
        idx = [pos[i] for i in ids]
        assert idx == list(range(idx[0], idx[0] + len(ids)))  # 一覧の並びで連続している
        assert idx[0] > last_end and not used & set(ids)  # 前の組と重ならず、順番どおり
        last_end = idx[-1]
        used |= set(ids)
        members = [arts[i] for i in idx]
        assert not pi.is_blank(members[0]) and not pi.is_blank(members[-1])  # 扉で始まらず、扉で終わらない
        assert all(pi.is_blank(m) or not pi.is_matter(m) for m in members)  # 索引・付録などを巻き込まない
    doc = blank_doc(max(a.last for a in arts))
    merged = arts
    for ids in plan:
        merged = pi.merge_articles(doc, merged, ids)  # 例外にならない
    expanded = [p["id"] for a in merged for p in (a.parts or [{"id": a.id}])]
    assert expanded == [a.id for a in arts]  # 合体を元に戻すと、同じ順番の同じ記事
    assert sum(a.pages for a in merged) == sum(a.pages for a in arts)  # ページが増えも減りもしない


@SETTINGS
@given(articles(max_pages=8, max_count=6, gaps=False), st.data())
def test_merged_article_can_be_expanded_back_to_its_parts(arts, data):
    """性質4: 隣り合う記事を合体すると、parts から元の記事（id・title・first・last）に戻せる。"""
    if len(arts) < 2:
        return
    start = data.draw(st.integers(0, len(arts) - 2))
    count = data.draw(st.integers(2, len(arts) - start))
    ids = [a.id for a in arts[start : start + count]]
    doc = blank_doc(max(a.last for a in arts))
    out = pi.merge_articles(doc, arts, ids)
    merged = out[start]
    assert len(out) == len(arts) - count + 1
    assert merged.parts == [
        {"id": a.id, "title": a.title, "first": a.first, "last": a.last} for a in arts[start : start + count]
    ]
    assert merged.merged == ids
    assert (merged.first, merged.last) == (arts[start].first, arts[start + count - 1].last)
    assert out[:start] == arts[:start] and out[start + 1 :] == arts[start + count :]  # ほかの記事は、そのまま
