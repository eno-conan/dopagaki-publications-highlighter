"""過去の Issue を探す機能（related.py）の安定性（Issue #228 の3）。

1回の出力の正誤ではなく、「入力を意味を変えずに変えても、結果が変わらないか」を n 回試して、
成り立った割合で見る。AI は呼ばず、候補の中身で決まる判定役に差し替える。
本物の AI の割合を測るときは、同じ `stability_rate` に、本物の runner を渡す。
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Callable

import pytest

from tests.test_related import DOCS, doc
from ui import related

TRIALS = 30


def stability_rate(trial: Callable[[random.Random], bool], n: int = TRIALS) -> float:
    """n 回（シード固定）試して、関係が成り立った割合を返す。"""
    return sum(trial(random.Random(seed)) for seed in range(n)) / n


def content_judge(keywords: tuple[str, ...]):
    """候補の excerpt に keywords のどれかがあるものを選ぶ、決まった判定役（AI の代わり）。"""

    def runner(prompt: str) -> str:
        rows = json.loads(prompt.split("候補:\n", 1)[1])
        hits = [r["no"] for r in rows if any(k in r["excerpt"] + r["title"] for k in keywords)]
        results = [{"no": n, "relevance": "high", "reason": "一致"} for n in hits]
        return json.dumps({"results": results}, ensure_ascii=False)

    return runner


def picked(topic: str, docs: list[dict], runner, expand: bool = False) -> set[int]:
    out = related.find(topic, docs=docs, runner=runner, expand=expand)
    assert out["judged"] is True
    return {r["number"] for r in out["results"]}


# 費用の話が分かれて並ぶ、少し大きめの資料集（上位の入れ替わりが起きる程度の数）
MANY = [*DOCS, *[doc(100 + i, f"費用の整理 {i}", f"固定資産の費用 {i} を、期間に分ける。") for i in range(12)]]


def test_stability_rate_counts_the_share_of_trials_that_hold():
    assert stability_rate(lambda rng: True) == 1.0
    assert stability_rate(lambda rng: False) == 0.0
    assert stability_rate(lambda rng: rng.random() < 2, n=5) == 1.0


def test_candidate_set_does_not_depend_on_document_order():
    weights = related.query_terms("減価償却の費用", MANY)
    base = {d["number"] for d in related.candidates(MANY, weights)}

    def trial(rng):
        shuffled = MANY[:]
        rng.shuffle(shuffled)
        return {d["number"] for d in related.candidates(shuffled, weights)} == base

    assert stability_rate(trial) == 1.0


def test_picked_set_does_not_depend_on_document_order():
    runner = content_judge(("減価償却",))
    base = picked("減価償却", MANY, runner)
    assert base  # 空どうしの比較で通らないように

    def trial(rng):
        shuffled = MANY[:]
        rng.shuffle(shuffled)
        return picked("減価償却", shuffled, runner) == base

    assert stability_rate(trial) == 1.0


def test_adding_an_unrelated_document_does_not_change_the_picked_set():
    runner = content_judge(("減価償却",))
    base = picked("減価償却", DOCS, runner)
    noisy = [*DOCS, doc(900, "ラーメンの店一覧", "東京の醤油ラーメンの店を並べた。")]
    assert picked("減価償却", noisy, runner) == base


@pytest.mark.parametrize("phrasing", ["減価償却", "減価償却について", "  減価償却  "])
def test_whitespace_and_particles_around_the_query_keep_the_top_result(phrasing):
    out = related.find(phrasing, docs=DOCS, runner=content_judge(("減価償却",)))
    assert out["results"][0]["number"] == 1


def test_rephrased_query_with_synonyms_overlaps_the_original():
    """言い換えた検索語（言い換えの語は AI が挙げる）でも、上位の結果が重なる。"""
    base = [d["number"] for d in related.candidates(DOCS, related.search_weights("減価償却", DOCS, []))]
    words = related.expand_words("設備の費用配分", lambda prompt: '{"words":["減価償却","固定資産"]}')
    rephrased = [d["number"] for d in related.candidates(DOCS, related.search_weights("設備の費用配分", DOCS, words))]
    assert base[0] in rephrased[:3]


def test_reply_order_does_not_change_the_picked_set():
    """AI が同じものを別の順で返しても、選ばれる集合は同じ（parse_reply は番号で見る）。"""
    found = DOCS[:3]
    items = [{"no": n, "relevance": "high", "reason": "r"} for n in (1, 2, 3)]

    def trial(rng):
        rng.shuffle(items)
        out = related.parse_reply(json.dumps({"results": items}), found)
        return {p["doc"]["number"] for p in out} == {1, 2, 3}

    assert stability_rate(trial) == 1.0


def test_prompt_lists_the_same_candidates_in_any_input_order():
    weights = related.query_terms("減価償却の費用", MANY)

    def titles(docs):
        prompt = related.build_prompt("減価償却の費用", related.candidates(docs, weights), weights)
        return sorted(re.findall(r'"title": "([^"]+)"', prompt))

    base = titles(MANY)

    def trial(rng):
        shuffled = MANY[:]
        rng.shuffle(shuffled)
        return titles(shuffled) == base

    assert stability_rate(trial) == 1.0
