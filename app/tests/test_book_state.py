"""資料の状態の判定（core/book_state.py）と、許す操作・遷移の表。"""

from __future__ import annotations

import itertools

import pytest

from core.book_state import LABEL, TRANSITIONS, Facts, Op, State, allowed, classify, stop_stage

READY = {"has_plan": True, "approved": True, "has_targets": True}


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({**READY, "running": "work", "complete": True}, State.FINISHING),
        ({**READY, "running": "work"}, State.WORKING),
        ({**READY, "running": "change"}, State.WORKING),  # 補足だけと読み取り、反映して、そのまま続けている
        ({"has_plan": True, "running": "work", "has_issue": True}, State.WORKING),  # 反映している数秒
        ({"has_plan": True, "running": "change", "has_issue": True}, State.REVIEWING),
        ({"has_plan": True, "running": "change", "has_issue": True, "stopped": "change"}, State.REVIEWING),
        ({**READY, "stopped": "work"}, State.STOPPED),
        ({"stopped": "plan", "importing": True}, State.STOPPED),  # ほかの資料の取り込みは動いている
        ({"has_plan": True, "has_issue": True, "queued": True}, State.QUEUED),
        ({"has_plan": True, "has_issue": True, "waiting": True}, State.QUESTION),
        ({"importing": True}, State.PLANNING),
        ({}, State.STOPPED),
        ({"has_plan": True, "has_issue": True}, State.ASKING),
        ({"has_plan": True}, State.UNSTARTED),
        ({**READY, "complete": True}, State.DONE),
        ({**READY, "resume_requested": True}, State.WORKING),
        (READY, State.STOPPED),
        # 案はできたが、質問の Issue がまだ（作っている途中か、途中で落ちた）
        ({"has_plan": True, "unfinished_plan": True, "importing": True}, State.PLANNING),
        ({"has_plan": True, "unfinished_plan": True}, State.STOPPED),
        ({"has_plan": True, "unfinished_plan": True, "has_issue": True}, State.ASKING),
    ],
)
def test_rule_order(facts, expected):
    assert classify(Facts(**facts)) is expected


@pytest.mark.parametrize(
    ("facts", "stage"),
    [
        ({}, "plan"),
        (READY, "halted"),
        ({**READY, "stopped": "queued"}, "queued"),
        ({"stopped": "plan"}, "plan"),
        ({"has_plan": True, "unfinished_plan": True}, "plan"),
    ],
)
def test_the_stage_is_known_even_without_a_mark(facts, stage):
    assert classify(Facts(**facts)) is State.STOPPED
    assert stop_stage(Facts(**facts)) == stage


BUSY = {State.PLANNING, State.QUEUED, State.REVIEWING, State.WORKING, State.FINISHING}
ALLOWED = {
    Op.STOP: BUSY,
    Op.RESUME: {State.STOPPED},
    Op.REOPEN: {State.STOPPED, State.WORKING, State.FINISHING, State.QUEUED},
    Op.CANCEL: {State.ASKING, State.QUESTION, State.STOPPED},
    Op.REPLACE: set(State) - BUSY,
}


@pytest.mark.parametrize(("state", "op"), list(itertools.product(State, Op)))
def test_allowed_operations(state, op):
    assert allowed(state, op) is (state in ALLOWED[op])


def test_every_state_has_a_label_and_known_next_states():
    assert set(LABEL) == set(TRANSITIONS) == set(State)
    assert all(after <= set(State) for after in TRANSITIONS.values())
    ends = {s for s in State if not TRANSITIONS[s]}
    assert ends <= {State.DONE, State.UNSTARTED}  # 行き止まりは、終わったものだけ
