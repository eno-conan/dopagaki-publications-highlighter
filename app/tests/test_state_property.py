"""Issue のチェックの付け替え（core/issue_io.py）と、ピン止め（pins.py）の性質のテスト（Hypothesis が入力を作る）。

画面で人が答えたことは、Issue の本文に書き戻される。「付け替えたチェックだけが変わる」「もう一度読むと答えのとおり」を、
どんな本文・どんな順番の操作でも確かめる。ピン止めは、操作の列を、付けた順と上限の決まりで確かめる。
"""

from __future__ import annotations

import tempfile
from datetime import datetime
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import pins
from core import issue_io

SETTINGS = settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])

LINES = st.one_of(
    st.builds("- [{}] {}".format, st.sampled_from([" ", "x"]), st.text("abc 日本`()-.", min_size=1, max_size=12)),
    st.sampled_from(["## 1. 分け方", "### 目的（1つ）", "", "  - 含まれる章", "ふつうの文", "- 箇条書き"]),
)
BODIES = st.builds(
    lambda lines, eol, tail: eol.join(lines) + (eol if tail else ""),
    st.lists(LINES, max_size=14),
    st.sampled_from(["\n", "\r\n"]),
    st.booleans(),
)


def checks(body: str) -> list[dict]:
    return [it for it in issue_io.form(body) if it["kind"] == "check"]


@SETTINGS
@given(BODIES, st.data())
def test_only_the_toggled_checkboxes_change(body, data):
    items = checks(body)
    changes = [
        {"line": it["line"], "text": it["text"], "checked": data.draw(st.booleans())}
        for it in items
        if data.draw(st.booleans())
    ]
    new = issue_io.toggle(body, changes)
    want = {c["line"]: c["checked"] for c in changes}
    # 往復: もう一度読むと、付け替えたとおり。付け替えなかったチェックは、そのまま
    assert [it["checked"] for it in checks(new)] == [want.get(it["line"], it["checked"]) for it in items]
    # チェックの形（行の数・文字・改行）以外は、1文字も変わらない
    old_lines, new_lines = body.splitlines(keepends=True), new.splitlines(keepends=True)
    assert len(old_lines) == len(new_lines)
    for i, (a, b) in enumerate(zip(old_lines, new_lines, strict=True)):
        if i in want:
            assert a[6:] == b[6:]  # 「- [ ] 」より後ろ（文字と改行）
        else:
            assert a == b


@SETTINGS
@given(BODIES)
def test_setting_each_checkbox_to_its_current_state_changes_nothing(body):
    same = [{"line": it["line"], "text": it["text"], "checked": it["checked"]} for it in checks(body)]
    assert issue_io.toggle(body, same) == body
    assert issue_io.toggle(body, []) == body


@SETTINGS
@given(BODIES, st.data())
def test_a_changed_body_is_refused_instead_of_overwritten(body, data):
    items = checks(body)
    if not items:
        return
    it = data.draw(st.sampled_from(items))
    other = {"line": it["line"], "text": it["text"] + "（変わった）", "checked": not it["checked"]}
    with pytest.raises(issue_io.Conflict):
        issue_io.toggle(body, [other])
    with pytest.raises(issue_io.Conflict):
        issue_io.toggle(body, [{"line": len(body.splitlines()) + 5, "text": it["text"], "checked": True}])


NAMES = st.sampled_from(list("ABCDEFGH"))
OPS = st.lists(st.tuples(NAMES, st.booleans()), max_size=40)


@SETTINGS
@given(OPS)
def test_pins_keep_their_order_and_limit_whatever_the_operations(ops):
    """付けた順を守り、5件を超えず、重複せず、保存して読み直しても同じ。"""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        now = datetime(2026, 1, 1).astimezone()
        for name, pinned in ops:
            before = pins.names(out)
            try:
                after = pins.set_pinned(out, name, pinned, now=now)
            except pins.PinLimit:
                assert pinned and name not in before and len(before) == pins.MAX_PINS  # 満杯で、新しく付けるときだけ
                assert pins.names(out) == before  # 断ったときは、何も変えない
                continue
            if pinned:
                assert after == (before if name in before else [*before, name])  # 付け直しは順番を変えない。新規は末尾
            else:
                assert after == [n for n in before if n != name]
            assert len(after) <= pins.MAX_PINS and len(set(after)) == len(after)
            assert pins.names(out) == after  # 読み直しても同じ
