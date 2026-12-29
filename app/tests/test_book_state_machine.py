"""画面の操作と Claude の終わり方を、好きな順で起こして、状態が食い違わないかを確かめる（Hypothesis のステートマシン）。

本物の Monitor と web.py・start.py の関数を使う。偽物は、Issue（回答の内容）と Claude（プロセス）だけ。
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, precondition, rule

import monitor
import read_answers as ra
import start
import web
from core.book_state import LABEL, TRANSITIONS, Op, State, allowed
from core.proc import PLANNING_MARK

NAMES = ("本A", "本B")  # 少ないほど、同じ資料に操作が続き、食い違いを見つけやすい
BOOK = st.sampled_from(NAMES)
LIMIT = 1


class Claude:
    def __init__(self, name: str, kind: str) -> None:
        self.name, self.kind, self.code = name, kind, None

    def poll(self):
        return self.code


class Books(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.tmp = tempfile.TemporaryDirectory()
        self.mp = pytest.MonkeyPatch()
        root = Path(self.tmp.name)
        self.output, self.inbox = root / "output", root / "inbox"
        self.inbox.mkdir()
        self.issues = {n: 10 + i for i, n in enumerate(NAMES)}
        self.answer = dict.fromkeys(NAMES, "incomplete")  # Issue のチェックの状態
        self.comments = dict.fromkeys(NAMES, 0)
        self.asked: set[str] = set()  # Claude が、本当に質問を届けた資料
        self.claudes: list[Claude] = []
        self.planners: dict[str, start.Planning] = {}  # 動いている案づくり（あれば、取り込みは動いている）
        self.numbers = 100  # 案づくりが作る Issue の番号
        self.seen: dict[str, State] = {}
        self.kill_code = 1  # 中断で止めた Claude の終了コード。0 は、止める直前に正常終了していた
        self.rechecking: set[str] = set()  # Claude の確認が正常終了して、Issue の読み直しを待っている資料
        self.violations: list[str] = []  # 見張りの中で見つけた食い違い（例外にすると、握りつぶされかねない）
        for n in NAMES:
            self.folder(n).mkdir(parents=True)
            (self.folder(n) / f"{n}.pdf").write_bytes(b"%PDF-")
            plan = {"pdf": f"{n}.pdf", "split": {"approved": []}, "articles": [{"id": "p1", "target": True}]}
            ra.write_plan(self.plan(n), plan)
        for target, name, value in (
            (web, "issues_info", lambda: (self.issues, "https://example.test/r")),
            (web, "issue_number", self.number),
            (web, "require_private", lambda: None),
            (web, "import_running", lambda: bool(self.planners)),
            (web, "start_import", lambda: "取り込みを始めました"),
            (web, "REPLACED", root / "replaced"),
            (web.start, "INBOX", self.inbox),
            (web.start, "OUTPUT", self.output),
            (web.start, "open_issues", lambda: dict(self.issues)),
            (start, "subprocess", SimpleNamespace(Popen=lambda *a, **k: Claude("", "plan"), STDOUT=-2)),
            (start, "tie_to_me", lambda p: None),
            (start.usage, "result_text", lambda log: ""),
            (web, "drop_issue_cache", lambda: None),
            (web, "digest_issues", lambda: ([], False)),
            (web, "CANCELLED", root / "cancelled"),
            (web.issue_io, "close_issue", lambda n, *a, **k: self.close(n)),
            (web.issue_io, "view", lambda n: {"body": "- [x] 作業開始OK\n"}),
            (web.issue_io, "edit_body", lambda n, body: self.uncheck(n)),
            (web.live, "ping", lambda: None),
            (monitor.usage, "record", lambda *a: None),
            (monitor, "kill_tree", lambda p: self.end(p, self.kill_code)),
        ):
            self.mp.setattr(target, name, value)
        self.mp.delenv("DOPAGAKI_REMOTE", raising=False)
        self.boot()

    def teardown(self) -> None:
        self.mp.undo()
        self.tmp.cleanup()

    # ---- 偽の Issue と Claude ----

    def folder(self, name: str) -> Path:
        return self.output / "pdf" / name

    def plan(self, name: str) -> Path:
        return self.folder(name) / "articles.json"

    def number(self, name: str) -> int:
        if name not in self.issues:
            raise web.IssueGone(name)
        return self.issues[name]

    def name_of(self, number: int) -> str:
        return next(n for n, i in self.issues.items() if i == number)

    def close(self, number: int) -> None:
        del self.issues[self.name_of(number)]

    def uncheck(self, number: int) -> None:
        self.answer[self.name_of(number)] = "incomplete"

    def fetch(self, number: int) -> tuple[str, str]:
        name = self.name_of(number)
        return f"{number}:{self.answer[name]}", "x" * self.comments[name]

    def judge(self, plan: dict, number: int) -> ra.Result:
        """見張りが読む回答。"""
        name = self.name_of(number)
        status = self.answer[name]
        if status == "incomplete" or (status == "ready" and ra.split_question(self.folder(name)) != number):
            self.rechecking.discard(name)  # Issue の内容までは読まずに、状態が決まる
        return ra.Result(status, [], ["p1"], {"answered": "2026-01-01"})

    def reread(self, number: int) -> tuple[str, str]:
        """見張りが Issue の内容を読む。読み直している最中の画面も確かめる。"""
        name = self.name_of(number)
        if name in self.rechecking:
            try:
                card = self.cards().get(name)
            except Exception as e:  # noqa: BLE001
                self.violations.append(f"{name}: 画面の状況を取れない {e!r}")
            else:
                if card and card["label"] == LABEL[State.ASKING]:
                    self.violations.append(f"{name}: 読み直し中に「回答待ち」")
        content = self.fetch(number)
        self.rechecking.discard(name)
        return content

    def launch(self, kind: str):
        def go(plan_path: Path, number: int) -> Claude:
            name = plan_path.parent.name
            (plan_path.parent / f"claude-{'change' if kind == 'change' else 'run'}.log").write_text("{}\n", "utf-8")
            self.asked.discard(name)
            self.claudes.append(Claude(name, kind))
            return self.claudes[-1]

        return go

    def boot(self) -> None:
        self.monitor = monitor.Monitor(
            open_issues=lambda: dict(self.issues),
            evaluate=self.judge,
            apply=lambda path, plan, result, n: ra.apply_answers(path, plan, result),
            launch=self.launch("work"),
            launch_change=self.launch("change"),
            fetch=self.reread,
            output=self.output,
            remote=False,
            max_running=LIMIT,
        )
        self.mp.setattr(web, "MONITOR", self.monitor)

    def alive(self, name: str | None = None) -> list[Claude]:
        return [c for c in self.claudes if c.code is None and name in (None, c.name)]

    def end(self, claude: Claude, code: int) -> None:
        if code == 0 and claude.kind == "change":
            log = self.folder(claude.name) / "claude-change.log"
            log.write_text('{"type": "result", "result": ""}\n', "utf-8")
            if not web.approved_of(self.folder(claude.name)):
                self.rechecking.add(claude.name)
        claude.code = code

    def cards(self) -> dict[str, dict]:
        return {b["name"]: b for b in web.status_payload(self.output, self.inbox)["books"]}

    # ---- 取り込み（分け方の案づくり） ----

    @initialize(fresh=st.sets(BOOK))
    def some_books_are_just_uploaded(self, fresh):
        for n in sorted(fresh):
            self.inbox.joinpath(f"{n}.pdf").write_bytes(b"%PDF-")
            (self.folder(n) / f"{n}.pdf").unlink()
            self.plan(n).unlink()
            self.folder(n).rmdir()
            del self.issues[n]

    def gone(self) -> list[str]:
        return [n for n in NAMES if not self.folder(n).exists() and not (self.inbox / f"{n}.pdf").exists()]

    def waiting(self) -> list[str]:
        return [n for n in NAMES if (self.inbox / f"{n}.pdf").exists()]

    @precondition(lambda self: self.gone())
    @rule(data=st.data())
    def upload_again(self, data):
        (self.inbox / f"{data.draw(st.sampled_from(self.gone()))}.pdf").write_bytes(b"%PDF-")

    @precondition(lambda self: self.waiting())
    @rule(data=st.data())
    def import_picks_up(self, data):
        name = data.draw(st.sampled_from(self.waiting()))
        if name in self.planners:  # PDF が inbox に戻った資料の、古い案づくりは止める（plan_inbox と同じ）
            start.finish_planning(self.planners.pop(name), 1)
        if not self.planners:  # 新しい取り込みは、残った印を片づけてから始める（plan_inbox と同じ）
            for folder in (self.output / "pdf").glob("*"):
                (folder / PLANNING_MARK).unlink(missing_ok=True)
        self.answer[name] = "incomplete"
        self.asked.discard(name)
        self.planners[name] = start.start_planning(start.move_to_output(self.inbox / f"{name}.pdf", self.output))

    def unwritten(self) -> list[str]:
        return [n for n, job in self.planners.items() if job.pdf.is_file() and not self.plan(n).is_file()]

    @precondition(lambda self: self.unwritten())
    @rule(data=st.data())
    def plan_is_written(self, data):
        name = data.draw(st.sampled_from(self.unwritten()))
        plan = {"pdf": f"{name}.pdf", "split": {"approved": []}, "articles": [{"id": "p1", "target": None}]}
        ra.write_plan(self.plan(name), plan)

    def unasked(self) -> list[str]:
        return [n for n, job in self.planners.items() if job.pdf.is_file() and self.plan(n).is_file()]

    @precondition(lambda self: any(n not in self.issues for n in self.unasked()))
    @rule(data=st.data())
    def question_is_made(self, data):
        """案づくりの Claude が、ask_issue.py で質問の Issue を作る（止める直前に作れることもある）。"""
        name = data.draw(st.sampled_from([n for n in self.unasked() if n not in self.issues]))
        self.numbers += 1
        self.issues[name] = self.numbers
        self.answer[name] = "incomplete"
        (self.folder(name) / "claude-plan-pending").unlink(missing_ok=True)

    @precondition(lambda self: self.planners)
    @rule(data=st.data())
    def planning_ends(self, data):
        """案づくりが終わる。質問を作る前なら、落ちたのと同じ。"""
        name = data.draw(st.sampled_from(sorted(self.planners)))
        start.finish_planning(self.planners.pop(name), 0)

    # ---- 人の操作 ----

    @rule(name=BOOK, status=st.sampled_from(["ready", "change", "change", "incomplete"]))
    def confirm(self, name, status):
        """回答を書いて、確定する。"""
        self.answer[name] = status
        if name in self.issues:
            self.monitor.answer(name)

    @rule(name=BOOK)
    def reply(self, name):
        """Claude の質問に返事をする（GitHub で書いたので、画面はまだ知らない）。"""
        self.comments[name] += 1

    @rule(name=BOOK, op=st.sampled_from([Op.STOP, Op.RESUME, Op.REOPEN, Op.CANCEL]), kill_code=st.sampled_from([1, 0]))
    def press(self, name, op, kill_code):
        """画面に出ているボタンは必ず受け付け、出ていない操作は断る。"""
        self.kill_code = kill_code
        # 退避先の名前は秒まで。テストは1秒の間に同じ資料を何度も取りやめるので、毎回、別の場所にする
        self.numbers += 1
        for place in ("CANCELLED", "REPLACED"):
            self.mp.setattr(web, place, self.output.parent / f"{place}{self.numbers}")
        card = self.cards().get(name)
        if card is None or card["label"] == web.IMPORTING:
            return
        offered = {
            Op.STOP: card["stoppable"],
            Op.RESUME: card["label"] == "中断",
            Op.REOPEN: card.get("reopenable", False) and card["label"] == "中断",
            Op.CANCEL: card.get("cancelable", False),
        }[op]
        if op is Op.REOPEN and not offered:
            return
        if (
            op is Op.RESUME and not offered
        ):  # 古い画面から届いた。断っても受けてもよいが、二重に起動しない（下の invariant）
            with contextlib.suppress(ValueError):
                web.resume_book(name, self.output)
            return
        call = {
            Op.STOP: lambda: web.stop_book(name, self.output),
            Op.RESUME: lambda: web.resume_book(name, self.output),
            Op.REOPEN: lambda: web.reopen_answers(name, self.output),
            Op.CANCEL: lambda: web.cancel_book(name, self.output, self.inbox),
        }[op]
        if not offered:
            with pytest.raises(ValueError):
                call()
            return
        try:
            assert call()["ok"]
        except ValueError as e:  # 再開だけは、空きが無いと断る
            assert op is Op.RESUME and len(self.alive()) >= LIMIT, e
        else:
            self.rechecking.discard(name)  # 人が操作したので、読み直し待ちは終わり
        if op is Op.CANCEL:
            assert not self.folder(name).exists()
            self.seen.pop(name, None)

    # ---- Claude と、サーバー ----

    @rule()
    def check_issues(self):
        self.monitor.tick()
        assert self.monitor.error == ""

    @precondition(lambda self: self.alive())
    @rule(data=st.data(), how=st.sampled_from(["done", "half", "crash", "ask"]))
    def claude_ends(self, data, how):
        c = data.draw(st.sampled_from(self.alive()))
        approved = web.approved_of(self.folder(c.name))
        if how == "crash":
            self.end(c, 1)
        elif c.kind == "change" and not approved:
            self.asked.add(c.name)  # 意図があいまいなので、Issue に質問を書いて終わる
            self.end(c, 0)
        elif how == "ask":
            ra.await_split(self.plan(c.name), self.issues[c.name], fetch=self.fetch)
            self.asked.add(c.name)
            self.end(c, 0)
        else:
            if how == "done":
                for f in ("highlights/p1.json", "マーカー付き/p1.pdf"):
                    (self.folder(c.name) / f).parent.mkdir(exist_ok=True)
                    (self.folder(c.name) / f).write_text("{}", "utf-8")
            self.end(c, 0)

    @precondition(lambda self: any(c.kind == "change" for c in self.alive()))
    @rule(data=st.data(), recreate=st.booleans())
    def review_goes_on(self, data, recreate):
        """意図の読み取りが、分け方を変えずに反映して作業を続ける。または、質問の Issue を作り直して終わる。"""
        c = data.draw(st.sampled_from([c for c in self.alive() if c.kind == "change"]))
        if web.approved_of(self.folder(c.name)):
            return
        if recreate:
            self.issues[c.name] += 100
            self.answer[c.name] = "incomplete"
            self.end(c, 0)
        else:
            plan = json.loads(self.plan(c.name).read_text("utf-8"))
            ra.apply_answers(self.plan(c.name), plan, ra.Result("ready", [], ["p1"], {}))

    @rule()
    def server_restarts(self):
        """サーバーが落ちて、立て直される。Claude は一緒に止まる（tie_to_me）。"""
        for c in self.alive():
            c.code = 1
        self.planners.clear()  # 案づくりも止まる。印は残る
        self.rechecking.clear()  # 立て直した直後は、読み直すまで「回答待ち」に見えてよい
        self.boot()

    # ---- いつでも成り立つこと ----

    @invariant()
    def never_two_claudes_for_one_book_nor_over_the_limit(self):
        assert all(len(self.alive(n)) <= 1 for n in NAMES) and len(self.alive()) <= LIMIT

    @invariant()
    def rereading_never_looks_like_asking(self):
        assert not self.violations, self.violations

    @invariant()
    def the_screen_tells_the_truth(self):
        names = {label: state for state, label in LABEL.items()} | {"仕上げ中": State.WORKING}
        cards = self.cards()
        here = {n for n in NAMES if (self.folder(n) / f"{n}.pdf").exists() or (self.inbox / f"{n}.pdf").exists()}
        assert here <= set(cards), f"一覧から消えた: {here - set(cards)}"
        for name, card in cards.items():
            if card["label"] == web.IMPORTING:  # 取り込み直し。状態の移り方は、最初から見直す
                self.seen.pop(name, None)
                continue
            state = names[card["label"]]
            if self.alive(name):
                assert state in (State.WORKING, State.REVIEWING, State.FINISHING), card
                assert state is not State.REVIEWING or not web.approved_of(self.folder(name)), "もう作業に進んでいる"
            else:
                assert state not in (State.WORKING, State.FINISHING), card
                if monitor.stopped_stage(self.folder(name)):
                    assert state is State.STOPPED, f"中断したのに、そう見えない: {card}"
            if state is State.QUESTION:
                assert name in self.asked, "質問は届いていない"
            # 行き止まりが無い: 終わったもののほかは、自動で進むか、人が押せるものがある
            forward = card["working"] or card["stoppable"] or card.get("cancelable") or state is State.STOPPED
            assert forward or state in (State.DONE, State.UNSTARTED), card
            assert not card["stoppable"] or allowed(state, Op.STOP)
            before = self.seen.get(name, state)
            assert state is before or state in TRANSITIONS[before], f"{before} → {state}"
            self.seen[name] = state


Books.TestCase.settings = settings(
    max_examples=int(os.environ.get("DOPAGAKI_STATE_EXAMPLES", "75")),
    stateful_step_count=25,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
TestBooks = Books.TestCase
