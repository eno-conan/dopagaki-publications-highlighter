"""評価ケースの、コードでの採点（core/grading）のテスト。ネットワークは使わない。"""

from __future__ import annotations

from core import grading

SOURCE = """The team tested 18 models, including GPT-4.1.
Focused inputs averaged ~300 tokens and full inputs ~113k tokens.
It costs 1,200 yen. Revenue reached 2 million dollars in July 2025.
"""


def summary(**kw):
    data = {"gist": "短い一言。", "summary": "本文です。", "points": ["一つ", "二つ", "三つ"]}
    return {**data, **kw}


def kinds(findings):
    return [(f["kind"], f["value"]) for f in findings]


def test_numbers_written_differently_are_the_same_number():
    text = "18モデルで、約11.3万トークン、300トークン、1200円、200万ドル、2025年7月。"
    assert grading.check_summary(summary(summary=text), SOURCE) == []


def test_number_that_is_not_in_the_source_is_an_error():
    found = grading.check_summary(summary(summary="24モデルを調べました。"), SOURCE)
    assert kinds(found) == [("number", "24")]
    assert found[0]["level"] == "error"


def test_single_digits_are_ignored():
    """「3つ」「第2章」のような数え方は、本文の数値の写し間違いではない。"""
    assert grading.check_summary(summary(summary="3つの理由と2番目の章。"), SOURCE) == []


def test_latin_word_that_is_not_in_the_source_is_reported():
    found = grading.check_summary(summary(summary="GPT-4.1 と Gemini を比べます。"), SOURCE)
    assert kinds(found) == [("word", "Gemini")]


def test_gist_points_and_paragraph_are_checked_for_shape():
    data = summary(gist="長" * 81, points=["一つ"], summary="あ" * 201)
    found = grading.check_summary(data, SOURCE)
    assert {f["kind"] for f in found} == {"gist_length", "points_count", "paragraph_length"}
    assert {f["level"] for f in found} == {"form"}


def test_own_suggestions_declared_as_not_in_the_source_are_not_checked():
    text = (
        "本文です。\n\n> [!TIP]\n> Foobar には 99 件の確認がおすすめです。\n\n"
        "| 対象 | やること |\n| --- | --- |\n| Bazqux | 77件 |\n\n> [!NOTE]\n> 表と当てはめは原文にない私の提案です。"
    )
    assert grading.check_summary(summary(summary=text), SOURCE) == []


def test_alerts_are_checked_when_nothing_declares_them_as_extra():
    text = "本文です。\n\n> [!WARNING]\n> 99件に注意。"
    assert kinds(grading.check_summary(summary(summary=text), SOURCE)) == [("number", "99")]


def test_folding_tags_are_not_words_but_their_contents_are_checked():
    """折り畳みのタグは書式。中に書いたことは、ふつうの文と同じに確かめる。"""
    fold = "本文です。\n\n<details>\n<summary>{}</summary>\n\n{}\n\n</details>"
    assert grading.check_summary(summary(summary=fold.format("補足", "細部です。")), SOURCE) == []
    found = grading.check_summary(summary(summary=fold.format("Zebra", "99件ある。")), SOURCE)
    assert set(kinds(found)) == {("word", "Zebra"), ("number", "99")}


def test_highlight_quotes_must_be_in_the_source():
    rows = [
        {"text": "tested 18\nmodels", "category": "evidence"},
        {"text": "tested 19 models", "category": "evidence"},
        {"text": "Focused inputs averaged ~300 tokens", "category": "definition"},
    ]
    assert kinds(grading.check_highlights(rows, SOURCE)) == [
        ("quote", "tested 19 models"),
        ("definition_length", "Focused inputs averaged ~300 tokens"),
    ]


def test_highlight_that_starts_with_a_pointer_word_is_a_form_finding():
    source = "この設定は要る。設定は要る。"
    rows = [{"text": "この設定は要る", "category": "warning"}, {"text": "設定は要る", "category": "warning"}]
    assert kinds(grading.check_highlights(rows, source)) == [("dangling_start", "この設定は要る")]


def test_keywords_and_essentials_counts():
    assert grading.check_keywords({"keywords": ["GPT-4.1", "tokens"], "essentials": ["一つ"]}, SOURCE) == []
    found = grading.check_keywords({"keywords": ["tokens"], "essentials": []}, SOURCE)
    assert {f["kind"] for f in found} == {"keywords_count", "essentials_count"}
