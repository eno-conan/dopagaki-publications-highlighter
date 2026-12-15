"""リモート（Cloud Run）用の分岐のテスト: run_state、repo_guard、watch のプロンプト、Monitor.once など。

gh も Claude も起動しない。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

import monitor
import read_answers as ra
import watch
from core import repo_guard, run_state
from monitor import Monitor, mark_stopped


class Proc:
    """poll() が、決まった回数だけ None（実行中）を返してから、終了コードを返す Claude の代役。"""

    def __init__(self, running_polls: int = 0, code: int = 0) -> None:
        self.left, self.code, self.killed = running_polls, code, False

    def poll(self):
        if self.killed:
            return 1
        if self.left > 0:
            self.left -= 1
            return None
        return self.code


def make_plan(output: Path, name: str, approved: list[str]) -> Path:
    plan = output / "pdf" / name / "articles.json"
    plan.parent.mkdir(parents=True)
    plan.write_text(
        json.dumps(
            {"pdf": f"{name}.pdf", "split": {"approved": approved}, "articles": [{"id": "p1-9", "target": True}]}
        ),
        encoding="utf-8",
    )
    return plan


def make_monitor(tmp_path, issues, status="ready", proc=None, **kw):
    calls = []
    mon = Monitor(
        interval=1,
        open_issues=lambda: issues,
        evaluate=lambda plan, n: ra.Result(status),
        apply=lambda path, plan, result, n: calls.append(("apply", path.parent.name, n)),
        launch=lambda path, n: calls.append(("launch", path.parent.name, n)) or (proc or Proc()),
        launch_change=lambda path, n: calls.append(("change", path.parent.name, n)) or (proc or Proc()),
        fetch=lambda n: ("本文", "コメント"),
        output=tmp_path,
        **{"remote": True, **kw},
    )
    return mon, calls


@pytest.fixture(autouse=True)
def _no_real_kill(monkeypatch):
    def fake_kill(proc):
        proc.killed = True

    monkeypatch.setattr(monitor, "kill_tree", fake_kill)


# ---- run_state ----


def test_running_state_goes_stale_when_the_heartbeat_stops(tmp_path):
    assert run_state.running_kind(tmp_path) == ""
    run_state.write_running(tmp_path, "work", now=1000)
    assert run_state.running_kind(tmp_path, now=1000 + run_state.STALE_SECONDS - 1) == "work"
    assert run_state.running_kind(tmp_path, now=1000 + run_state.STALE_SECONDS + 1) == ""
    run_state.clear_running(tmp_path)
    assert run_state.running_kind(tmp_path) == ""


def test_broken_running_file_is_treated_as_not_running(tmp_path):
    (tmp_path / run_state.RUNNING_MARK).write_text("not json", encoding="utf-8")
    assert run_state.running_kind(tmp_path) == ""


def test_attempts_are_counted_and_reset(tmp_path):
    assert run_state.attempts(tmp_path) == 0
    assert run_state.bump_attempts(tmp_path) == 1
    assert run_state.bump_attempts(tmp_path) == 2
    run_state.reset_attempts(tmp_path)
    assert run_state.attempts(tmp_path) == 0


def test_tick_lock_allows_only_one_holder_and_takes_over_a_stale_one(tmp_path):
    a, b = run_state.TickLock(tmp_path), run_state.TickLock(tmp_path)
    assert a.acquire() and not b.acquire()
    a.release()
    assert b.acquire()
    old = time.time() - 7200
    os.utime(b.path, (old, old))  # 落ちた見張りが残した、古い印
    assert run_state.TickLock(tmp_path, stale=3600).acquire()


def test_tick_lock_gives_up_when_close_fails_with_estale(tmp_path, monkeypatch):
    """GCS FUSE では、同時に作った負けた側が、閉じるときに ESTALE になる。例外で落ちずに、取れなかったとする。"""
    real = os.fdopen

    class Loser:
        def __init__(self, fd, *a, **k):
            self.f = real(fd, *a, **k)

        def __enter__(self):
            return self.f

        def __exit__(self, *exc):
            self.f.close()
            raise OSError(116, "Stale file handle")

    monkeypatch.setattr(run_state.os, "fdopen", Loser)
    assert run_state.TickLock(tmp_path).acquire() is False


# ---- repo_guard ----


def test_remote_requires_gh_repo(monkeypatch):
    monkeypatch.setenv(repo_guard.ENV_REMOTE, "1")
    monkeypatch.delenv("GH_REPO", raising=False)
    with pytest.raises(repo_guard.PublicRepoError, match="GH_REPO"):
        repo_guard.require_private()


def test_remote_refuses_when_visibility_is_unknown(monkeypatch):
    monkeypatch.setenv(repo_guard.ENV_REMOTE, "1")
    monkeypatch.setenv("GH_REPO", "me/x")
    monkeypatch.setattr(repo_guard, "repo_info", lambda: None)
    with pytest.raises(repo_guard.PublicRepoError, match="調べられません"):
        repo_guard.require_private()


def test_remote_passes_for_a_private_repo(monkeypatch):
    monkeypatch.setenv(repo_guard.ENV_REMOTE, "1")
    monkeypatch.setenv("GH_REPO", "me/x")
    repo_guard.require_private()  # conftest: PRIVATE


# ---- watch（Claude への指示） ----


def test_unattended_prompt_and_tools_have_no_git_writes(monkeypatch, tmp_path):
    root = Path(__file__).resolve().parents[2]
    plan = root / "output" / "本" / "articles.json"
    for remote in (False, True):
        if remote:
            monkeypatch.setenv(repo_guard.ENV_REMOTE, "1")
        else:
            monkeypatch.delenv(repo_guard.ENV_REMOTE, raising=False)
        expected = "git の作業コピーが無い" if remote else "コミットとプッシュはしない"
        for prompt in (watch.build_prompt(plan, 1, 1, root), watch.build_change_prompt(plan, 1, 1, root)):
            assert expected in prompt
        tools = watch.claude_command("x")
        assert not any(t.startswith(("Bash(git add", "Bash(git commit", "Bash(git push")) for t in tools)
        assert "Bash(git status*)" in tools  # 読むだけの git は残す


# ---- Monitor.once（Job） ----


def test_once_applies_runs_and_finishes_claude(tmp_path):
    plan = make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20}, proc=Proc(running_polls=2))
    assert mon.once(max_seconds=60, beat=0) == ["本"]
    assert calls == [("apply", "本", 20), ("launch", "本", 20)]
    folder = plan.parent
    assert run_state.running_kind(folder) == ""  # 終わったので、印は消える
    assert run_state.finished(folder)  # 正常に終わった印
    assert run_state.attempts(folder) == 1
    assert not (tmp_path / run_state.LOCK_NAME).exists()  # ロックも外れる


def test_once_does_nothing_when_another_tick_holds_the_lock(tmp_path):
    make_plan(tmp_path, "本", [])
    assert run_state.TickLock(tmp_path).acquire()
    mon, calls = make_monitor(tmp_path, {"本": 20})
    assert mon.once(beat=0) == [] and calls == []


def test_once_does_not_wait_when_answers_are_not_ready(tmp_path):
    make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20}, status="incomplete")
    started = time.time()
    assert mon.once(beat=30) == [] and calls == []
    assert time.time() - started < 5  # 待たずに終わる


def test_once_kills_claude_at_the_deadline_and_leaves_it_unfinished(tmp_path):
    plan = make_plan(tmp_path, "本", [])
    proc = Proc(running_polls=10**6)
    mon, _ = make_monitor(tmp_path, {"本": 20}, proc=proc)
    mon.once(max_seconds=0, beat=0)
    assert proc.killed
    assert not run_state.finished(plan.parent) and run_state.running_kind(plan.parent) == ""


def test_once_stops_claude_when_the_stop_mark_appears(tmp_path):
    plan = make_plan(tmp_path, "本", [])

    class StopsAfterLaunch(Proc):
        def poll(self):
            if not (plan.parent / monitor.STOP_MARK).exists():
                mark_stopped(plan.parent, "work")  # 起動したあとに、人が画面で「中断」を押した
                return None
            return super().poll()

    proc = StopsAfterLaunch(running_polls=10**6)
    mon, _ = make_monitor(tmp_path, {"本": 20}, proc=proc)
    mon.once(max_seconds=600, beat=0)
    assert proc.killed
    assert not run_state.finished(plan.parent)


def test_a_change_review_is_not_marked_finished(tmp_path):
    plan = make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20}, status="change")
    mon.once(beat=0)
    assert ("change", "本", 20) in calls
    assert not run_state.finished(plan.parent)


def test_another_container_running_makes_this_book_wait(tmp_path):
    make_plan(tmp_path, "動いている本", ["p1-9"])
    make_plan(tmp_path, "待つ本", [])
    run_state.write_running(tmp_path / "pdf" / "動いている本", "work")
    mon, calls = make_monitor(tmp_path, {"待つ本": 21})
    assert mon.tick() == [] and calls == []  # 同時に動かすのは1本だけ


# ---- 止まった作業の起動し直し ----


def test_an_unfinished_book_is_restarted_but_only_up_to_the_limit(tmp_path):
    plan = make_plan(tmp_path, "本", ["p1-9"])
    mon, calls = make_monitor(tmp_path, {"本": 20})
    assert mon.tick() == ["本"] and calls == [("launch", "本", 20)]
    run_state.clear_running(plan.parent)  # 止まった（時間切れ）。正常終了の印は無い
    mon2, calls2 = make_monitor(tmp_path, {"本": 20})
    assert mon2.tick() == ["本"]  # 2回目（上限は MAX_ATTEMPTS = 2）
    run_state.clear_running(plan.parent)
    mon3, calls3 = make_monitor(tmp_path, {"本": 20})
    assert mon3.tick() == [] and calls3 == []  # 上限。あとは人が「再開」する
    run_state.reset_attempts(plan.parent)
    mon4, _ = make_monitor(tmp_path, {"本": 20})
    assert mon4.tick() == ["本"]


@pytest.mark.parametrize("state", ["finished", "stopped", "running"])
def test_finished_stopped_or_running_books_are_not_restarted(tmp_path, state):
    plan = make_plan(tmp_path, "本", ["p1-9"])
    if state == "finished":
        run_state.mark_finished(plan.parent)
    elif state == "stopped":
        mark_stopped(plan.parent, "work")
    else:
        run_state.write_running(plan.parent, "work")
    mon, calls = make_monitor(tmp_path, {"本": 20})
    assert mon.tick() == [] and calls == []


def test_local_mode_never_restarts_on_its_own(tmp_path):
    make_plan(tmp_path, "本", ["p1-9"])
    mon, calls = make_monitor(tmp_path, {"本": 20}, remote=False)
    assert mon.tick() == [] and calls == []


# ---- リモートの画面（サービス） ----


def test_the_service_only_checks_and_asks_for_a_tick(tmp_path):
    make_plan(tmp_path, "本", [])
    requested = []
    mon, calls = make_monitor(tmp_path, {"本": 20}, can_launch=False, trigger_tick=lambda: requested.append(1))
    result = mon.answer("本")
    assert result["ok"] and "まもなく" in result["message"]
    assert calls == [] and requested == [1]  # 反映も起動もしない。見張り（Job）に頼むだけ


def test_the_service_reports_a_running_job_and_incomplete_answers(tmp_path):
    plan = make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20}, status="incomplete", can_launch=False)
    result = mon.answer("本")
    assert not result["ok"] and calls == []
    run_state.write_running(plan.parent, "work")
    assert "すでに作業を始めています" in mon.answer("本")["message"]
    run_state.write_running(plan.parent, "change")
    assert "確かめて" in mon.answer("本")["message"]


def test_a_failed_trigger_does_not_fail_the_answer(tmp_path):
    make_plan(tmp_path, "本", [])

    def boom():
        raise RuntimeError("API が使えません")

    mon, _ = make_monitor(tmp_path, {"本": 20}, can_launch=False, trigger_tick=boom)
    assert mon.answer("本")["ok"] and "もう一度「回答を確定」を押してください" in mon.error


def test_info_and_interrupt_see_a_job_in_another_container(tmp_path):
    plan = make_plan(tmp_path, "本", ["p1-9"])
    run_state.write_running(plan.parent, "work")
    mon, _ = make_monitor(tmp_path, {"本": 20}, can_launch=False)
    assert mon.info()["working"] == ["本"] and mon.info()["kinds"] == {"本": "work"}
    assert mon.interrupt(plan) == "work"
    assert monitor.stopped_stage(plan.parent) == "work"  # 印を置けば、Job が自分で止まる


def test_resume_from_the_service_clears_the_stop_mark_and_asks_for_a_tick(tmp_path):
    plan = make_plan(tmp_path, "本", ["p1-9"])
    mark_stopped(plan.parent, "work")
    run_state.bump_attempts(plan.parent)
    requested = []
    mon, calls = make_monitor(tmp_path, {"本": 20}, can_launch=False, trigger_tick=lambda: requested.append(1))
    assert mon.resume(plan, 20)["ok"]
    assert monitor.stopped_stage(plan.parent) == "" and run_state.attempts(plan.parent) == 0
    assert calls == [] and requested == [1]


def test_a_requested_resume_is_remembered_until_the_job_starts(tmp_path):
    """依頼してから Job が起動するまでを覚えて、画面が「再開」を出し直さないようにする。"""
    plan = make_plan(tmp_path, "本", ["p1-9"])
    run_state.mark_finished(plan.parent)  # 前の回が終わった印が残っていても、再開できる
    requested = []
    web_side, _ = make_monitor(tmp_path, {"本": 20}, can_launch=False, trigger_tick=lambda: requested.append(1))
    assert web_side.resume(plan, 20)["ok"]
    assert run_state.resume_requested(plan.parent) and not run_state.finished(plan.parent)
    assert "依頼しています" in web_side.resume(plan, 20)["message"] and requested == [1]  # 二重に頼まない
    job, calls = make_monitor(tmp_path, {"本": 20})
    job.tick()
    assert calls == [("launch", "本", 20)] and not run_state.resume_requested(plan.parent)


def test_a_requested_resume_expires_and_a_failed_request_is_reported(tmp_path):
    plan = make_plan(tmp_path, "本", ["p1-9"])
    run_state.mark_resume_requested(plan.parent, now=1000)
    assert run_state.resume_requested(plan.parent, now=1000 + run_state.RESUME_SECONDS - 1)
    assert not run_state.resume_requested(plan.parent, now=1000 + run_state.RESUME_SECONDS + 1)
    run_state.clear_resume_requested(plan.parent)

    def boom():
        raise RuntimeError("API が使えません")

    mon, _ = make_monitor(tmp_path, {"本": 20}, can_launch=False, trigger_tick=boom)
    result = mon.resume(plan, 20)
    assert not result["ok"] and "もう一度「再開」" in result["problems"][0]
    assert not run_state.resume_requested(plan.parent)  # 頼めなかったので、「再開」を押せる表示に戻る


def test_main_requires_once_and_runs_a_single_check(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        monitor.main([])
    monkeypatch.setenv(repo_guard.ENV_REMOTE, "1")
    monkeypatch.delenv("GH_REPO", raising=False)
    assert monitor.main(["--once"]) == 1  # GH_REPO が無いので、止まる
    assert "GH_REPO" in capsys.readouterr().err


def test_repo_info_passes_gh_repo_to_gh_repo_view(monkeypatch):
    """コンテナには .git が無い。`gh repo view` は、引数が無いと git を探して失敗するので、GH_REPO を引数で渡す。"""
    import subprocess

    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(
            cmd, 0, stdout=json.dumps({"nameWithOwner": "me/x", "visibility": "PRIVATE"})
        )

    monkeypatch.undo()  # conftest が差し替えた repo_info を、本物に戻す
    monkeypatch.setattr(repo_guard.subprocess, "run", fake_run)
    monkeypatch.setenv("GH_REPO", "me/x")
    assert repo_guard.repo_info() == ("me/x", "PRIVATE")
    assert seen[0][:4] == ["gh", "repo", "view", "me/x"]
    monkeypatch.delenv("GH_REPO")
    repo_guard.repo_info()
    assert seen[1][:3] == ["gh", "repo", "view"] and seen[1][3] == "--json"
