"""質問の Issue の往復テスト（性質ベース。Hypothesis が入力を作る）。

`ask_issue.render_body`（本文を作る）→ 人がチェックを付け替える（画面と同じ `issue_io.form`・`toggle`）
→ `read_answers.evaluate_body`（読む）で、人が選んだとおりの答えに戻ることを、いろいろな分割案で確かめる。
個別の例は `test_answers.py`。ここでは「どんな分割案・どんな選び方でも崩れない性質」を見る。

確かめる性質:
1. 往復: 人が選んだ対象・目的・重点・仕上がり・要約・色が、そのまま読み取れる
2. ラジオの動き: 「（1つ）」の設問は、推奨を外さずに別のものへチェックを足すだけでも、同じ答えになる
3. 明示的な承認: 「作業開始OK」にチェックが無ければ、ほかをどう付け替えても、揃った扱い（ready）にならない
4. 推奨の無い設問は埋めない: 作ったばかりの本文では、「作業開始OK」「分け方を変えたい」「重点」が未チェック
"""

from __future__ import annotations

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import ask_issue as ask
import read_answers as ra
from core import issue_io

# 章の名前に使う文字。目次（ブックマーク）から来るので、記号・全角空白・括弧も混ぜる
# ID の形（`p5`）や「← 推奨」が章の名前に入っていても、読み違えないことも確かめる
TITLE_CHARS = st.sampled_from(list("第章基礎応用データ設計AIの入門 　（）()・-:+?!、。1234567890abcXYZ"))
TRICKY = st.sampled_from(["`p5`", "`p1-4`", " ← 推奨", "[x]"])
TITLE_PARTS = st.one_of(st.text(TITLE_CHARS, min_size=1, max_size=8), TRICKY)
TITLE = st.lists(TITLE_PARTS, min_size=1, max_size=4).map("".join).map(str.strip).filter(bool)
SETTINGS = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@st.composite
def plans(draw):
    """辻褄の合う分割案: ページ範囲が重ならず、ID が一意。合体した記事も混ぜる。"""
    n = draw(st.integers(1, 7))
    page = 1
    articles = []
    for _ in range(n):
        length = draw(st.integers(1, 40))
        first, last = page, page + length - 1
        page = last + 1 + draw(st.integers(0, 3))  # 間に飛ばすページがあってもよい
        a = {
            "id": f"p{first}" if first == last else f"p{first}-{last}",
            "title": draw(TITLE),
            "first": first,
            "last": last,
            "readable": draw(st.sampled_from(["ok", "ok", "ok", "image"])),
            "target": None,
        }
        if draw(st.booleans()) and "+" not in a["title"]:  # 隣の章をまとめた記事
            a["merged"] = True
            a["name"] = a["title"]
            a["title"] = " + ".join([a["title"], draw(TITLE).replace("+", "")])
        articles.append(a)
    return {"pdf": "b.pdf", "split": {"unit": "book"}, "articles": articles}


@st.composite
def cases(draw):
    """分割案と、Claude の提案（本文を作る引数）と、人の選択。"""
    plan = draw(plans())
    ids = [a["id"] for a in plan["articles"]]
    kind = draw(st.sampled_from(["pdf", "pdf", "video", "pasted"]))
    shown_outputs = list(ask.OUTPUT_CHOICES) if kind == "pdf" else ["サマリーIssueのみ"]
    proposal = {
        "purpose": draw(st.sampled_from(list(ask.PURPOSES))),
        "output": draw(st.sampled_from(shown_outputs)),
        "summary": draw(st.sampled_from(list(ask.SUMMARY_SHOWN))),
        "video": kind == "video",
        "pasted": kind == "pasted",
    }
    recommend = ask.recommended_ids(plan["articles"])
    output = draw(st.sampled_from(shown_outputs))
    human = {
        "targets": draw(st.lists(st.sampled_from(ids), min_size=1, unique=True)),
        "purpose": draw(st.sampled_from(list(ask.PURPOSES))),
        # 重点の章は、本文に出る（★の付いた）章からだけ選べる
        "emphasis": draw(st.lists(st.sampled_from(recommend), unique=True)) if recommend else [],
        "output": output,
        "summary": draw(st.sampled_from(list(ask.SUMMARY_SHOWN))),
        "color": draw(st.sampled_from(list(ask.COLOR_CHOICES))),
    }
    return plan, proposal, recommend, human


def render(plan, proposal, recommend):
    return ask.render_body(plan, "テスト本", recommend=recommend, emphasis=[], **proposal)


def questions(body: str):
    """チェックボックスの行を、設問（大見出し・小見出し）と組にして返す。画面の回答フォームと同じ読み方。"""
    h2 = h3 = ""
    for it in issue_io.form(body):
        if it["kind"] == "h2":
            h2, h3 = it["text"], ""
        elif it["kind"] == "h3":
            h3 = it["text"]
        elif it["kind"] == "check":
            yield h2, h3, it


def key(text: str) -> str:
    """選択肢の名前（説明の「（」と「← 推奨」を除く）。色は「（」を含むので、そのまま。"""
    return text.removesuffix(ask.RECOMMENDED)


def wanted(h2: str, h3: str, text: str, human: dict, *, radio: bool) -> bool | None:
    """人がその行をどうしたいか。None は触らない。radio=True は、推奨を外さずにチェックを足すだけの答え方。"""
    ids = ra.ID_IN_TEXT.findall(text)[-1:]  # 行の記事の ID（章の名前の中の ID の形は除く）
    name = key(text)
    if h2.startswith("1."):
        if name == ask.CHANGE:
            return False
        return ids[0] in human["targets"] if ids else None
    if h2.startswith("4."):
        return True if name == ask.START else None
    if h3.startswith("重点"):
        if name == ask.NO_EMPHASIS:
            return not human["emphasis"]
        return ids[0] in human["emphasis"]
    for head, field, pick in (
        ("目的", "purpose", name.split("（")[0]),
        ("仕上がり", "output", name.split("（")[0]),
        ("日本語の要約", "summary", name.split("（")[0]),
        ("使う色", "color", name),
    ):
        if h3.startswith(head):
            hit = pick == human[field]
            if field == "color" and ask.OUTPUT_CHOICES[human["output"]][1] == "issue":
                hit = False  # PDF を作らないので、色は選ばない
            return True if hit else (None if radio else False)
    return None


def answer(body: str, human: dict, *, radio: bool = False) -> str:
    """画面の回答フォームと同じ部品（form・toggle）で、人の選択をチェックに写す。"""
    changes = []
    for h2, h3, it in questions(body):
        want = wanted(h2, h3, it["text"], human, radio=radio)
        if want is not None and want != it["checked"]:
            changes.append({"line": it["line"], "text": it["text"], "checked": want})
    return issue_io.toggle(body, changes)


def expected_reading(plan: dict, human: dict) -> dict:
    titles = {a["id"]: a["title"].replace("　", " ") for a in plan["articles"]}
    out = ask.OUTPUT_CHOICES[human["output"]][1]
    reading = {
        "purpose": human["purpose"],
        "emphasis": [titles[a["id"]] for a in plan["articles"] if a["id"] in human["emphasis"]],
        "summary": ask.SUMMARY_CHOICES[human["summary"]][1],
    }
    if out != "issue":
        colors, warning = ask.COLOR_CHOICES[human["color"]]
        reading["colors"] = colors
        if warning:
            reading["warning"] = warning
    if out != "pdf":
        reading["output"] = out
    return reading


@SETTINGS
@given(cases())
def test_what_the_human_checked_is_what_is_read_back(case):
    """性質1: 往復。人が選んだとおりの対象と読み方が、そのまま読み取れる。"""
    plan, proposal, recommend, human = case
    body = answer(render(plan, proposal, recommend), human)
    r = ra.evaluate_body(plan, body)
    assert r.status == "ready", r.problems
    assert r.targets == [a["id"] for a in plan["articles"] if a["id"] in human["targets"]]
    got = {k: v for k, v in r.reading.items() if k != "answered"}
    assert got == expected_reading(plan, human)


@SETTINGS
@given(cases())
def test_adding_a_check_without_removing_the_recommendation_gives_the_same_answer(case):
    """性質2: ラジオの動き。スマホで、推奨のチェックを外さずに別のものへ付けても、同じ答えになる。"""
    plan, proposal, recommend, human = case
    body = render(plan, proposal, recommend)
    clean = ra.evaluate_body(plan, answer(body, human))
    radio = ra.evaluate_body(plan, answer(body, human, radio=True))
    assert radio.status == "ready", radio.problems
    assert (radio.targets, radio.reading) == (clean.targets, clean.reading)


@SETTINGS
@given(cases(), st.data())
def test_never_ready_without_the_start_check(case, data):
    """性質3: 明示的な承認。「作業開始OK」が無ければ、ほかのチェックをどう付け替えても進まない。"""
    plan, proposal, recommend, _ = case
    body = render(plan, proposal, recommend)
    items = [it for _, _, it in questions(body)]
    changes = [
        {"line": it["line"], "text": it["text"], "checked": data.draw(st.booleans())}
        for it in items
        if key(it["text"]) != ask.START
    ]
    r = ra.evaluate_body(plan, issue_io.toggle(body, changes))
    assert r.status != "ready"
    assert ra.parse_body(issue_io.toggle(body, changes)).start is False


@SETTINGS
@given(cases())
def test_a_fresh_issue_leaves_questions_without_a_recommendation_unchecked(case):
    """性質4: 推奨の無い設問（作業開始OK・分け方を変えたい・重点）は、Claude が埋めない。"""
    plan, proposal, recommend, _ = case
    for h2, h3, it in questions(render(plan, proposal, recommend)):
        name = key(it["text"])
        if name in (ask.START, ask.CHANGE) or h3.startswith("重点"):
            assert not it["checked"], it["text"]
        if it["checked"]:  # 最初からのチェックは、★（対象）か「← 推奨」だけ
            assert h2.startswith("1.") and "★" in it["text"] or it["text"].endswith(ask.RECOMMENDED), it["text"]
