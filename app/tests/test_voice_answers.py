"""音声（文字起こし）から、チェックを決める部分のテスト。Claude は起動しない。"""

from __future__ import annotations

import json

import pytest

from ui import voice_answers

FORM = [
    {"kind": "h2", "text": "2. 読み方"},
    {"kind": "h3", "text": "目的"},
    {"kind": "check", "line": 5, "text": "実務に使う", "checked": False},
    {"kind": "check", "line": 6, "text": "試験対策", "checked": True},
    {"kind": "child", "text": "第1章"},
]


def reply(**kw) -> str:
    return "説明です\n" + json.dumps({"changes": [], "unclear": [], **kw}, ensure_ascii=False)


def test_choices_number_only_checkboxes_with_their_headings():
    items = voice_answers.choices(FORM)
    assert [(c["no"], c["group"], c["sub"], c["line"]) for c in items] == [
        (1, "2. 読み方", "目的", 5),
        (2, "2. 読み方", "目的", 6),
    ]


def test_parse_reply_keeps_only_real_changes():
    items = voice_answers.choices(FORM)
    out = voice_answers.parse_reply(
        reply(
            changes=[
                {"no": 1, "checked": True},  # 変わる
                {"no": 2, "checked": True},  # すでにチェック済み
                {"no": 9, "checked": True},  # フォームに無い
                {"no": 1, "checked": False},  # 重複
                {"no": "1", "checked": True},  # 番号が文字列
                {"no": True, "checked": True},  # bool は番号ではない
                {"no": 2, "checked": "yes"},  # 値が bool でない
            ],
            unclear=["色は聞き取れませんでした", ""],
        ),
        items,
    )
    assert out["changes"] == [{"line": 5, "text": "実務に使う", "checked": True, "group": "2. 読み方"}]
    assert out["unclear"] == ["色は聞き取れませんでした"]


@pytest.mark.parametrize("bad", ["", "できません", "{壊れた", "[1, 2]"])
def test_parse_reply_rejects_unreadable_answers(bad):
    with pytest.raises(ValueError, match="読み取れません"):
        voice_answers.parse_reply(bad, voice_answers.choices(FORM))


def test_prompt_has_the_choices_and_the_text_but_no_line_numbers():
    prompt = voice_answers.build_prompt(voice_answers.choices(FORM), "実務に使います")
    assert "実務に使う" in prompt and "実務に使います" in prompt and '"line"' not in prompt


def test_interpret_uses_the_runner_and_validates_input():
    seen = []

    def runner(prompt):
        seen.append(prompt)
        return reply(changes=[{"no": 1, "checked": True}])

    out = voice_answers.interpret(FORM, " 実務に使う ", runner)
    assert out["changes"][0]["line"] == 5 and len(seen) == 1
    with pytest.raises(ValueError, match="空"):
        voice_answers.interpret(FORM, "  ", runner)
    with pytest.raises(ValueError, match="長すぎ"):
        voice_answers.interpret(FORM, "あ" * (voice_answers.MAX_TEXT + 1), runner)
    with pytest.raises(ValueError, match="見つかりません"):
        voice_answers.interpret([{"kind": "h2", "text": "x"}], "a", runner)
    assert len(seen) == 1  # 不正な入力では、Claude を呼ばない
