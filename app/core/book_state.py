"""資料（1冊・1号・1記事）が、いまどの状態か。判定の順番・画面での呼び名・許す操作・次に移る先を、ここだけで決める。

ファイルも gh も読まない。材料（Facts）は、呼ぶ側が集めて渡す。
状態は、どこにも保存しない。いまあるファイル（articles.json・claude-stopped.json など）から、毎回導く。
保存すると、ファイルと状態のどちらが正しいか分からなくなるため。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class State(StrEnum):
    PLANNING = "planning"  # 分け方の案を作っている
    ASKING = "asking"  # 人の回答を待っている
    QUEUED = "queued"  # 回答は届いた。ほかの資料が終わるのを待っている
    REVIEWING = "reviewing"  # 「分け方を変えたい」の意図を、Claude が確かめている
    QUESTION = "question"  # Claude が聞き返した。人の返事を待っている
    WORKING = "working"  # 重要箇所の選定〜仕上げ
    FINISHING = "finishing"  # 仕上がりは揃った。参考文献の確認・投稿が残っている
    STOPPED = "stopped"  # 止まっている（人が中断した、または途中で落ちた）。人の「再開」を待つ
    DONE = "done"
    UNSTARTED = "unstarted"  # 対象が決まっていない


class Op(StrEnum):
    STOP = "stop"  # 作業を中断
    RESUME = "resume"  # 再開
    REOPEN = "reopen"  # 回答を選び直す（回答を反映済みのときだけ）
    CANCEL = "cancel"  # 取りやめる
    REPLACE = "replace"  # 取り込み直す


# 画面の状態名。画面の JS と通知が、この文字で分岐する。WORKING は、進み具合で「仕上げ中」にもなる（web.py）
LABEL = {
    State.PLANNING: "分け方の案を作成中",
    State.ASKING: "回答待ち",
    State.QUEUED: "順番待ち",
    State.REVIEWING: "分け方を確認中",
    State.QUESTION: "質問あり",
    State.WORKING: "作業中",
    State.FINISHING: "参考文献を確認中",
    State.STOPPED: "中断",
    State.DONE: "完了",
    State.UNSTARTED: "未着手",
}


@dataclass(frozen=True)
class Facts:
    """判定の材料。"""

    has_plan: bool = False  # 分け方の案（articles.json）がある
    approved: bool = False  # 回答を反映済み（split.approved）
    has_issue: bool = False  # 質問の Issue が開いている
    unfinished_plan: bool = False  # 案づくりが、質問の Issue を作るところまで終わっていない（途中で落ちたときも）
    has_targets: bool = False
    complete: bool = False  # 仕上がりが揃った
    # 動いている Claude の種類: "work" / "change"（意図の確認。終わったあとの Issue の読み直し待ちも含む）/ 無ければ空
    running: str = ""
    stopped: str = ""  # 中断の印に書いてある段階
    queued: bool = False
    waiting: bool = False  # Claude が聞き返して、返事を待っている
    importing: bool = False  # 取り込みが動いている（動き出すのを待つ間・分からないときも含む）
    resume_requested: bool = False  # 「再開」を頼んで、起動を待っている（リモートだけ）


def classify(f: Facts) -> State:  # noqa: C901  （上から順に、最初に当てはまったもの。順番そのものが決まりなので、分けない）
    if f.running:
        if f.running == "change" and not f.approved:
            return State.REVIEWING
        return State.FINISHING if f.approved and f.complete else State.WORKING
    if f.stopped:
        return State.STOPPED
    if f.queued:
        return State.QUEUED
    if f.waiting:
        return State.QUESTION
    if not f.has_plan or (f.unfinished_plan and not f.has_issue):
        return State.PLANNING if f.importing else State.STOPPED
    if not f.approved and f.has_issue:
        return State.ASKING
    if not f.has_targets:
        return State.UNSTARTED
    if f.complete:
        return State.DONE
    return State.WORKING if f.resume_requested else State.STOPPED


def stop_stage(f: Facts) -> str:
    """どの段階で止まっているか。印が無い（途中で落ちた）ときは、案づくりが終わっているかで決める。"""
    return f.stopped or ("halted" if f.has_plan and not f.unfinished_plan else "plan")


BUSY = frozenset({State.PLANNING, State.QUEUED, State.REVIEWING, State.WORKING, State.FINISHING})

_ALLOWED = {
    Op.STOP: BUSY,
    Op.RESUME: frozenset({State.STOPPED}),
    Op.REOPEN: frozenset({State.STOPPED, State.QUEUED, State.WORKING, State.FINISHING}),
    Op.CANCEL: frozenset({State.ASKING, State.QUESTION, State.STOPPED}),
    Op.REPLACE: frozenset(State) - BUSY,
}


def allowed(state: State, op: Op) -> bool:
    return state in _ALLOWED[op]


# 次に移りうる先。資料が無くなる操作（取りやめる・取り込み直す）は、状態ではないので書かない。
# 見張りが1回の確認の中で通り過ぎる状態（回答が揃う → 順番待ち → 作業中）は、飛ばして見えることがある
TRANSITIONS = {
    State.PLANNING: frozenset({State.ASKING, State.STOPPED}),
    # 返事待ちと、途中で止まった確認は、サーバーを立て直した直後の最初の確認までは、回答待ちに見える
    State.ASKING: frozenset({State.WORKING, State.QUEUED, State.REVIEWING, State.QUESTION, State.STOPPED}),
    State.QUEUED: frozenset({State.WORKING, State.REVIEWING, State.ASKING, State.STOPPED}),
    State.REVIEWING: frozenset({State.WORKING, State.QUEUED, State.QUESTION, State.ASKING, State.STOPPED}),
    State.QUESTION: frozenset({State.REVIEWING, State.QUEUED, State.WORKING, State.ASKING}),
    # 確認から作業に進んだ Claude が分け方を聞いて終わると、読み直すまでの数秒は「分け方を確認中」になる
    State.WORKING: frozenset(
        {State.FINISHING, State.DONE, State.QUESTION, State.STOPPED, State.ASKING, State.REVIEWING}
    ),
    State.FINISHING: frozenset({State.DONE, State.STOPPED, State.ASKING}),
    State.STOPPED: frozenset(
        {State.PLANNING, State.ASKING, State.QUEUED, State.REVIEWING, State.QUESTION, State.WORKING, State.FINISHING}
    ),
    State.DONE: frozenset(),
    State.UNSTARTED: frozenset(),
}
