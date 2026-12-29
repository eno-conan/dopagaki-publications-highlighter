"""画面の状態の表示と、操作の可否（web.py が core/book_state.py を使うところ）。gh も Claude も起動しない。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time

import pytest

import web
from core.book_state import LABEL, Op, State, allowed
from ui import web_pages

NAME = "本"


@pytest.fixture
def env(tmp_path, monkeypatch):
    output, inbox = tmp_path / "output", tmp_path / "inbox"
    folder = output / "pdf" / NAME
    folder.mkdir(parents=True)
    inbox.mkdir()
    (folder / f"{NAME}.pdf").write_bytes(b"%PDF-")
    info = {"working": [], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    imports: list[bool] = []
    issues = {NAME: 7}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    monkeypatch.setattr(web, "issues_info", lambda: (issues, "https://example.test/r"))
    monkeypatch.setattr(web.start, "open_issues", lambda: issues)
    monkeypatch.setattr(web, "import_running", lambda: bool(imports))
    monkeypatch.setattr(web, "start_import", lambda: imports.append(True) or "取り込みを始めました")
    monkeypatch.setattr(web, "require_private", lambda: None)
    monkeypatch.setattr(web.issue_io, "close_issue", lambda *a, **k: None)
    monkeypatch.setattr(web.start, "INBOX", inbox)
    monkeypatch.setattr(web.start, "OUTPUT", output)
    monkeypatch.setattr(web, "REPLACED", tmp_path / "replaced")
    monkeypatch.setattr(web, "CANCELLED", tmp_path / "cancelled")
    monkeypatch.delenv("DOPAGAKI_REMOTE", raising=False)

    class Env:
        def plan(self, approved: bool, target: bool = True) -> None:
            data = {"split": {"approved": ["p1"] if approved else []}, "articles": [{"id": "p1", "target": target}]}
            (folder / "articles.json").write_text(json.dumps(data), "utf-8")

        def age(self, seconds: float) -> None:
            then = time.time() - seconds
            os.utime(folder, (then, then))

        def book(self) -> dict:
            [b] = web.status_payload(output, inbox)["books"]
            return b

    e = Env()
    e.output, e.inbox, e.folder, e.info, e.imports, e.issues = output, inbox, folder, info, imports, issues
    return e


def test_applied_change_review_shows_as_working(env):
    """補足だけと読み取り、反映して、そのまま作業を続けている。"""
    env.plan(approved=True)
    env.info.update(working=[NAME], kinds={NAME: "change"})
    book = env.book()
    assert book["label"] == "作業中" and "0/1件" in book["detail"] and book["stoppable"]


def test_a_review_before_the_answers_are_applied_shows_as_reviewing(env):
    env.plan(approved=False)
    env.info.update(working=[NAME], kinds={NAME: "change"})
    assert env.book()["label"] == "分け方を確認中"


@pytest.mark.parametrize("another_import", [False, True])
def test_dead_import_shows_as_stopped(env, another_import):
    """案づくりが途中で落ちた。ほかの資料の取り込みが動いていても、この資料は止まっている。"""
    env.issues.clear()
    env.imports.extend([True] * another_import)
    env.age(web.STALL_GRACE + 1)
    book = env.book()
    assert (book["label"], book["detail"]) == ("中断", web.STOPPED_TEXT["plan"])
    assert book["cancelable"] and not book["stoppable"] and "Issue" not in book["cancel_note"]


def test_planning_in_progress_is_not_stopped(env):
    env.issues.clear()
    env.imports.append(True)
    (env.folder / web.PLANNING_MARK).touch()
    env.age(web.STALL_GRACE + 1)
    book = env.book()
    assert book["label"] == "分け方の案を作成中" and book["stoppable"]


def test_just_moved_folder_is_not_stopped(env):
    env.issues.clear()
    assert env.book()["label"] == "分け方の案を作成中"


def test_remote_import_unknown_is_not_stopped(env, monkeypatch):
    monkeypatch.setattr(web.repo_guard, "is_remote", lambda: True)
    env.issues.clear()
    env.age(web.STALL_GRACE + 1)
    assert env.book()["label"] == "分け方の案を作成中"


def test_every_label_is_known_to_the_page():
    groups = re.search(r"const GROUPS=\{(.*?)\};", web_pages.__loader__.get_source(web_pages.__name__), re.S)[1]
    assert {*LABEL.values(), "仕上げ中"} <= set(re.findall(r"'([^']+)'", groups))


def test_resume_restarts_a_dead_import_without_a_mark(env):
    env.issues.clear()
    env.age(web.STALL_GRACE + 1)
    assert web.resume_book(NAME, env.output)["ok"]
    assert (env.inbox / f"{NAME}.pdf").is_file() and not env.folder.exists() and env.imports == [True]


def test_cancel_a_dead_import(env, monkeypatch):
    env.issues.clear()
    env.age(web.STALL_GRACE + 1)

    def none(name):
        raise web.IssueGone(name)

    monkeypatch.setattr(web, "issue_number", none)
    assert web.cancel_book(NAME, env.output, env.inbox)["ok"]
    assert not env.folder.exists()


def _arrange(env, state: State) -> None:
    env.plan(approved=state in (State.WORKING, State.FINISHING, State.STOPPED, State.DONE))
    if state in (State.FINISHING, State.DONE):
        for name in ("highlights/p1.json", "マーカー付き/p1.pdf"):
            (env.folder / name).parent.mkdir()
            (env.folder / name).write_text("{}", "utf-8")
    if state in (State.WORKING, State.FINISHING, State.REVIEWING):
        env.info.update(working=[NAME], kinds={NAME: "change" if state is State.REVIEWING else "work"})
    if state is State.QUEUED:
        env.info["queued"] = [NAME]
    if state is State.QUESTION:
        env.info["waiting"] = [NAME]
    if state is State.PLANNING:
        (env.folder / "articles.json").unlink()
        (env.folder / web.PLANNING_MARK).touch()
        env.imports.append(True)
        env.issues.clear()
    if state is State.UNSTARTED:
        env.plan(approved=True, target=False)


@pytest.mark.parametrize("state", list(State))
def test_buttons_and_the_server_follow_the_table(env, monkeypatch, state):
    """画面が出すボタンと、サーバーが受けるかどうかが、同じ表のとおり。"""
    _arrange(env, state)
    book = env.book()
    assert book["label"] == LABEL[state]
    assert bool(book["stoppable"]) is allowed(state, Op.STOP)
    assert bool(book.get("cancelable")) is allowed(state, Op.CANCEL)
    stopped: list = []
    monkeypatch.setattr(web.MONITOR, "interrupt", stopped.append)
    monkeypatch.setattr(web, "issue_number", lambda name: 7)
    for op, call in (
        (Op.STOP, lambda: web.stop_book(NAME, env.output)),
        (Op.CANCEL, lambda: web.cancel_book(NAME, env.output, env.inbox)),
    ):
        if not allowed(state, op):
            with pytest.raises(ValueError):
                call()
        elif op is Op.CANCEL or state is not State.PLANNING:
            assert call()["ok"]


@pytest.mark.parametrize("state", [State.DONE, State.ASKING, State.QUESTION, State.UNSTARTED])
def test_a_late_resume_does_not_start_claude(env, monkeypatch, state):
    """古い画面から「再開」が届いても、止まっていない資料の作業は始めない（完了した資料を、もう一度作り直さない）。"""
    _arrange(env, state)
    monkeypatch.setattr(web, "issue_number", lambda name: 7)
    monkeypatch.setattr(web.MONITOR, "_launch", lambda *a: pytest.fail("起動した"))
    with pytest.raises(ValueError, match="中断していません"):
        web.resume_book(NAME, env.output)


def _plan_written_but_no_issue(env, running: bool) -> None:
    """分け方の案はできたが、質問の Issue はまだ。running は、案づくりが動いているか。"""
    env.issues.clear()
    env.plan(approved=False, target=None)
    (env.folder / "claude-plan-pending").touch()  # start.py が置き、Issue を作った ask_issue.py が消す印
    if running:
        (env.folder / web.PLANNING_MARK).touch()
        env.imports.append(True)


def test_planning_goes_on_until_the_issue_is_made(env):
    _plan_written_but_no_issue(env, running=True)
    book = env.book()
    assert (book["label"], book["stoppable"]) == ("分け方の案を作成中", True)
    assert book["detail"] == web.PLANNING_DETAIL
    assert web.stop_book(NAME, env.output)["ok"]
    assert env.book()["label"] == "中断"


@pytest.mark.parametrize("another_import", [False, True])
def test_planning_that_died_after_the_plan_is_not_hidden(env, another_import):
    _plan_written_but_no_issue(env, running=False)
    env.imports.extend([True] * another_import)
    book = env.book()
    assert (book["label"], book["detail"]) == ("中断", web.STOPPED_TEXT["plan"])
    assert book["cancelable"] and "Issue" not in book["cancel_note"]


def test_planning_that_died_after_the_plan_can_be_resumed(env):
    _plan_written_but_no_issue(env, running=False)
    assert web.resume_book(NAME, env.output)["ok"]
    assert (env.inbox / f"{NAME}.pdf").is_file() and not env.folder.exists() and env.imports == [True]


def test_planning_that_died_after_the_plan_can_be_cancelled(env, monkeypatch):
    _plan_written_but_no_issue(env, running=False)

    def none(name):
        raise web.IssueGone(name)

    monkeypatch.setattr(web, "issue_number", none)
    assert web.cancel_book(NAME, env.output, env.inbox)["ok"]
    assert not env.folder.exists()


def test_resume_does_not_rebuild_when_the_issue_is_already_there(env, monkeypatch):
    """印が残っていても、質問の Issue があれば、回答待ち。古い画面の「再開」で、作り直さない。"""
    _plan_written_but_no_issue(env, running=False)
    env.issues[NAME] = 7
    monkeypatch.setattr(web, "issue_number", lambda name: 7)
    assert env.book()["label"] == "回答待ち"
    with pytest.raises(ValueError, match="中断していません"):
        web.resume_book(NAME, env.output)
    assert env.folder.exists()


def test_an_old_unstarted_book_stays_hidden(env):
    """前からある、取り扱わないと決めた資料（印が無い）は、「中断」として出さない。"""
    env.issues.clear()
    env.plan(approved=False, target=None)
    assert web.status_payload(env.output, env.inbox)["books"] == []


@pytest.mark.parametrize("kind", ["pdf", "url", "video", "text"])
def test_resuming_a_plan_keeps_what_the_person_sent(env, monkeypatch, kind):
    """「再開」で案づくりをやり直しても、出どころと、添えた情報は、そのまま。"""
    env.issues.clear()
    folder = env.output / kind / NAME
    if folder != env.folder:
        folder.parent.mkdir()
        env.folder.rename(folder)
    sent = {
        "supplements.json": {"urls": ["https://example.test/s"]},
        "link.json": {"items": [{"url": "https://example.test/i/1"}]},
        "parent.json": {"digest_url": "https://example.test/i/2", "question_url": "https://example.test/i/3"},
    }
    if kind != "pdf":
        sent["source.json"] = {"url": "https://example.test/a", "kind": kind}
    for name, data in sent.items():
        (folder / name).write_text(json.dumps(data), "utf-8")
    (folder / "claude-plan-pending").touch()

    assert web.resume_book(NAME, env.output)["ok"]
    dest = web.start.move_to_output(env.inbox / f"{NAME}.pdf", env.output)  # 取り込みが拾う

    assert dest.parent == folder
    assert {p.name: json.loads(p.read_text("utf-8")) for p in folder.glob("*.json")} == sent


def test_resuming_a_continuation_moves_the_parent_link_to_the_new_question(env, monkeypatch):
    """閉じる質問の Issue は親から外し、作り直す質問を、あらためて親につなぐ。"""
    detached: list[int] = []
    monkeypatch.setattr(web.continuation, "detach", detached.append)
    parent = {"digest_url": "https://example.test/i/2", "question_url": "https://example.test/i/3"}
    (env.folder / "parent.json").write_text(json.dumps({**parent, "attached": {"question": True}}), "utf-8")
    (env.folder / "claude-stopped.json").write_text('{"stage": "plan"}', "utf-8")
    env.age(web.STALL_GRACE + 1)

    assert web.resume_book(NAME, env.output)["ok"]

    assert detached == [7]
    assert json.loads((env.inbox / f"{NAME}{web.start.PARENT}").read_text("utf-8")) == parent


@pytest.mark.parametrize("fails_at", ["list", "close"])
def test_a_resume_that_fails_leaves_the_book_on_the_screen(env, monkeypatch, fails_at):
    """「再開」の途中で gh が失敗しても、PDF は作業フォルダに戻り、「中断」のままもう一度押せる。"""
    env.plan(approved=False, target=None)
    (env.folder / "claude-stopped.json").write_text('{"stage": "plan"}', "utf-8")  # 止める直前に、Issue ができていた

    def fail(*a, **k):
        raise subprocess.CalledProcessError(1, ["gh"])

    if fails_at == "list":
        monkeypatch.setattr(web.start, "open_issues", fail)
    else:
        monkeypatch.setattr(web.issue_io, "close_issue", fail)
    with pytest.raises(subprocess.CalledProcessError):
        web.resume_book(NAME, env.output)

    assert (env.folder / f"{NAME}.pdf").is_file() and env.imports == []
    assert env.book()["label"] == "中断"
    env.issues.clear()  # Issue を閉じるところまでは成功していた場合も、一覧から消えない
    assert env.book()["label"] == "中断"
