"""monitor（開いている質問の Issue の見張り）のテスト。gh も Claude も起動しない。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import read_answers as ra
from monitor import Monitor


class FakeProc:
    def __init__(self, alive: bool = True) -> None:
        self.alive = alive

    def poll(self):
        return None if self.alive else 0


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


def make_monitor(tmp_path, issues, status="ready", calls=None, **options):
    calls = calls if calls is not None else []
    return Monitor(
        interval=1,
        open_issues=lambda: issues,
        evaluate=lambda plan, n: ra.Result(status),
        apply=lambda path, plan, result, n: calls.append(("apply", path.parent.name, n)),
        launch=lambda path, n: calls.append(("launch", path.parent.name, n)) or FakeProc(),
        launch_change=lambda path, n: calls.append(("change", path.parent.name, n)) or FakeProc(),
        fetch=lambda n: ("本文", "コメント"),
        output=tmp_path,
        **options,
    ), calls


def test_ready_answers_are_applied_and_claude_is_started(tmp_path):
    make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20})
    assert mon.tick() == ["本"]
    assert calls == [("apply", "本", 20), ("launch", "本", 20)]  # 反映してから、Claude を起動する
    assert mon.last_check is not None and mon.info()["working"] == ["本"]


def test_the_book_counts_as_working_while_it_is_being_applied_and_started(tmp_path):
    """反映（Issue へのコメントで数秒）から起動までの間も「作業中」。「中断」と「再開」を出さない。"""
    make_plan(tmp_path, "本", [])
    mon, _ = make_monitor(tmp_path, {"本": 20})
    seen = []
    mon._apply = lambda *a: seen.append(mon.info()["working"])
    mon._launch = lambda *a: seen.append(mon.info()["working"]) or FakeProc()
    mon.tick()
    assert seen == [["本"], ["本"]] and mon.info()["working"] == ["本"]


def test_a_failed_apply_does_not_leave_the_book_working(tmp_path):
    make_plan(tmp_path, "本", [])
    mon, _ = make_monitor(tmp_path, {"本": 20})

    def broken(*a):
        raise OSError("コメントを投稿できません")

    mon._apply = broken
    mon.tick()
    assert mon.info()["working"] == []


def test_nothing_happens_until_the_answers_are_ready(tmp_path):
    make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20}, "incomplete")
    assert mon.tick() == [] and calls == []


def test_already_applied_books_and_books_without_an_open_issue_are_skipped(tmp_path):
    make_plan(tmp_path, "反映済み", ["p1-9"])
    make_plan(tmp_path, "Issueなし", [])
    mon, calls = make_monitor(tmp_path, {"反映済み": 21})
    assert mon.tick() == [] and calls == []


def test_a_running_claude_is_not_started_twice(tmp_path):
    plan = make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20})
    mon.running[plan] = FakeProc(alive=True)
    assert mon.tick() == [] and calls == []


def test_the_plan_is_read_again_every_time(tmp_path):
    """分け方を変えたあとでも、古い状態のまま止まらない（毎回 articles.json を読み直す）。"""
    plan = make_plan(tmp_path, "本", [])
    seen = []
    mon = Monitor(
        open_issues=lambda: {"本": 20},
        evaluate=lambda p, n: seen.append(len(p["articles"])) or ra.Result("incomplete"),
        output=tmp_path,
    )
    mon.tick()
    data = json.loads(plan.read_text(encoding="utf-8"))
    data["articles"].append({"id": "p10-19", "target": True})
    plan.write_text(json.dumps(data), encoding="utf-8")
    mon.tick()
    assert seen == [1, 2]


def test_a_failure_is_recorded_and_the_next_round_tries_again(tmp_path):
    make_plan(tmp_path, "本", [])

    def broken():
        raise OSError("ネットワークに繋がりません")

    mon = Monitor(open_issues=broken, output=tmp_path)
    assert mon.tick() == [] and "ネットワーク" in mon.info()["error"] and mon.last_check is not None
    mon._open_issues = lambda: {}
    mon.tick()
    assert mon.info()["error"] == ""


def test_answer_button_reports_missing_items(tmp_path):
    make_plan(tmp_path, "本", [])
    mon = Monitor(
        open_issues=lambda: {"本": 20},
        evaluate=lambda p, n: ra.Result("incomplete", ["2. 使う色は1つだけ選んでください（いま 0 個）"]),
        output=tmp_path,
    )
    r = mon.answer("本")
    assert r["ok"] is False and "使う色" in r["problems"][0]


def test_answer_button_starts_work_without_waiting(tmp_path):
    make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20})
    assert mon.answer("本")["ok"] is True
    assert calls == [("apply", "本", 20), ("launch", "本", 20)]
    assert mon.answer("本")["ok"] is True and len(calls) == 2  # 2回押しても、二重に起動しない


def test_answer_button_unknown_book(tmp_path):
    mon, _ = make_monitor(tmp_path, {})
    assert mon.answer("無い本")["ok"] is False


def test_change_request_is_handed_to_claude_once_per_content(tmp_path):
    plan = make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20}, "change")
    assert mon.tick() == [] and calls == [("change", "本", 20)]
    mon.running[plan] = FakeProc(alive=False)  # Claude が終わったあと
    assert mon.tick() == [] and len(calls) == 1  # Issue が変わらなければ、もう渡さない
    mon._fetch = lambda n: ("本文", "新しいコメント")
    mon.tick()
    assert len(calls) == 2  # 人が書き足したら、もう一度渡す
    assert mon.answer("本")["ok"] is True and len(calls) == 2


def test_locally_two_claudes_run_at_a_time_and_the_third_waits(tmp_path, monkeypatch):
    monkeypatch.delenv("DOPAGAKI_PARALLEL", raising=False)
    for name in ("本A", "本B", "本C"):
        make_plan(tmp_path, name, [])
    mon, calls = make_monitor(tmp_path, {"本A": 20, "本B": 21, "本C": 22}, remote=False)
    assert mon.tick() == ["本A", "本B"]
    assert mon.info()["queued"] == ["本C"] and ("apply", "本C", 22) not in calls


@pytest.mark.parametrize(
    ("value", "remote", "expected"),
    [
        ("", False, 2),
        ("", True, 1),
        ("3", False, 3),
        ("1", False, 1),
        ("0", False, 2),
        ("abc", True, 1),
    ],
)
def test_the_number_of_parallel_claudes(monkeypatch, value, remote, expected):
    monkeypatch.setenv("DOPAGAKI_PARALLEL", value)
    assert Monitor(remote=remote).max_running == expected


def test_a_waiting_book_starts_when_a_slot_is_free(tmp_path):
    a = make_plan(tmp_path, "本A", [])
    make_plan(tmp_path, "本B", [])
    mon, calls = make_monitor(tmp_path, {"本A": 20, "本B": 21}, max_running=1)
    assert mon.tick() == ["本A"]  # 先の1本だけ起動する。本B は順番待ち（反映もまだしない）
    assert calls == [("apply", "本A", 20), ("launch", "本A", 20)]
    assert mon.info()["queued"] == ["本B"]
    assert mon.answer("本B")["ok"] is True and len(calls) == 2
    a.write_text(
        a.read_text(encoding="utf-8").replace('"approved": []', '"approved": ["p1-9"]'), encoding="utf-8"
    )  # 本物の apply が書く
    mon.running[a] = FakeProc(alive=False)  # 本A が終わったら、次の確認で本B が始まる
    assert mon.tick() == ["本B"] and ("launch", "本B", 21) in calls
    assert mon.info()["queued"] == []


def test_same_issue_content_is_not_handed_again_after_restart(tmp_path):
    """画面を閉じて起動し直しても、同じ内容の Issue を、もう一度 Claude に渡さない（質問ありとして表示する）。"""
    make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20}, "change")
    mon.tick()
    assert calls == [("change", "本", 20)] and mon.info()["waiting"] == []
    restarted, calls2 = make_monitor(tmp_path, {"本": 20}, "change")
    restarted.tick()
    assert calls2 == [] and restarted.info()["waiting"] == ["本"]
    assert "返事を待っています" in restarted.answer("本")["message"]


def test_interrupt_stops_claude_and_the_monitor_leaves_the_book_alone(tmp_path, monkeypatch):
    import monitor

    killed = []
    monkeypatch.setattr(monitor, "kill_tree", lambda proc: killed.append(proc) or setattr(proc, "alive", False))
    plan = make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20})
    mon.tick()
    assert mon.interrupt(plan) == "work" and len(killed) == 1
    assert monitor.stopped_stage(plan.parent) == "work"
    calls.clear()
    mon.tick()
    assert calls == []  # 中断の印があるあいだは、起動し直さない
    assert mon.answer("本")["problems"] == ["中断しています。続けるときは「再開」を押してください"]


def test_resume_of_an_applied_book_starts_claude_again_even_without_a_mark(tmp_path):
    import monitor

    plan = make_plan(tmp_path, "本", ["p1-9"])
    mon, calls = make_monitor(tmp_path, {"本": 20}, max_running=1)
    assert mon.resume(plan, 20)["ok"] and calls == [("launch", "本", 20)]  # 途中で止まった（印なし）ものも再開できる
    again = mon.resume(plan, 20)  # 古い表示から押しても、失敗にはせず、作業中だと伝える。二重には起動しない
    assert again["ok"] and "作業中" in again["message"] and len(calls) == 1
    monitor.mark_stopped(plan.parent, "work")
    mon.running[plan].alive = False
    other = make_plan(tmp_path, "別", ["p1-9"])
    mon.running[other] = FakeProc()  # ほかの資料が動いている
    try:
        mon.resume(plan, 20)
        raise AssertionError("同時に2本動いた")
    except ValueError as e:
        assert "ほかの資料" in str(e)
    assert monitor.stopped_stage(plan.parent) == "work"  # 断ったときは、印を残す


def test_resume_of_an_interrupted_change_review_hands_it_over_again(tmp_path):
    import monitor

    plan = make_plan(tmp_path, "本", [])
    (plan.parent / "claude-change.hash").write_text("古い", encoding="utf-8")
    monitor.mark_stopped(plan.parent, "change")
    mon, calls = make_monitor(tmp_path, {"本": 20}, "change")
    mon.resume(plan, 20)
    assert not (plan.parent / monitor.STOP_MARK).exists() and calls == [("change", "本", 20)]


def test_a_split_question_from_the_working_claude_waits_for_a_reply_then_is_reviewed(tmp_path):
    """作業中の Claude が分け方を聞いたら、反映を取り消して「質問あり」にする。返事が付いたら、分け方の確認に渡す。"""
    plan = make_plan(tmp_path, "本", ["p1-9"])
    content = ["本文", "区切りを変えたい"]
    ra.await_split(plan, 20, fetch=lambda n: tuple(content))
    assert json.loads(plan.read_text(encoding="utf-8"))["split"]["approved"] == []
    mon, calls = make_monitor(tmp_path, {"本": 20})  # チェックの上では「ready」でも
    mon._fetch = lambda n: tuple(content)
    assert mon.tick() == [] and calls == [] and mon.info()["waiting"] == ["本"]  # 同じ内容では、始めない
    content[1] += "\n\nA でお願いします"
    mon.tick()
    assert calls == [("change", "本", 20)]  # 返事は、作業ではなく、分け方の確認に回る


def test_the_split_question_mark_is_gone_once_the_answers_are_applied(tmp_path):
    plan = make_plan(tmp_path, "本", ["p1-9"])
    ra.await_split(plan, 20, fetch=lambda n: ("本文", ""))
    ra.apply_answers(plan, json.loads(plan.read_text(encoding="utf-8")), ra.Result("ready", [], ["p1-9"], {}))
    assert ra.split_question(plan.parent) is None


def test_a_work_run_that_asked_about_the_split_shows_as_waiting_right_away(tmp_path):
    plan = make_plan(tmp_path, "本", [])
    mon, _ = make_monitor(tmp_path, {"本": 20})
    mon.tick()
    ra.await_split(plan, 20, fetch=lambda n: ("本文", "コメント"))
    mon.running[plan].alive = False
    assert mon.info()["waiting"] == ["本"]


def test_the_screen_is_told_as_soon_as_claude_finishes(tmp_path, monkeypatch):
    """仕上げ（pipeline.py）の知らせは Claude が動いている間に届くので、終わったときにも知らせる（1回だけ）。"""
    import monitor

    pings = []
    monkeypatch.setattr(monitor.live, "ping", lambda: pings.append(True))
    make_plan(tmp_path, "本", [])
    mon, _ = make_monitor(tmp_path, {"本": 20})
    mon.tick()
    mon.info()
    assert pings == []  # 動いている間は、知らせない
    next(iter(mon.running.values())).alive = False
    mon.info()
    mon.info()
    assert pings == [True]


def test_a_waiting_book_does_not_wait_for_the_next_regular_check(tmp_path):
    """前の本が終わったら、定期の確認（既定は2分おき）を待たずに、順番待ちの本を始める。"""
    import threading
    import time

    a = make_plan(tmp_path, "本A", [])
    make_plan(tmp_path, "本B", [])
    mon, _ = make_monitor(tmp_path, {"本A": 20, "本B": 21}, max_running=1)
    mon.interval, mon.queue_poll = 60, 0.02
    mon.tick()
    assert mon.info()["queued"] == ["本B"]
    threading.Timer(0.1, lambda: setattr(mon.running[a], "alive", False)).start()
    began = time.monotonic()
    mon._wait_next()
    assert time.monotonic() - began < 5  # 60秒を待たずに戻る


def test_without_a_waiting_book_the_regular_interval_is_kept(tmp_path):
    import time

    make_plan(tmp_path, "本", [])
    mon, _ = make_monitor(tmp_path, {"本": 20}, max_running=1)
    mon.interval, mon.queue_poll = 0.3, 0.02
    began = time.monotonic()
    mon._wait_next()
    assert time.monotonic() - began >= 0.3


def test_stop_ends_the_wait_at_once(tmp_path):
    import time

    mon, _ = make_monitor(tmp_path, {})
    mon.interval = 60
    mon.stop()
    began = time.monotonic()
    mon._wait_next()
    assert time.monotonic() - began < 1


def _review(tmp_path, **options):
    """「分け方を変えたい」を Claude に渡したところ。(見張り, 呼び出しの記録, articles.json, 動いている Claude)"""
    plan = make_plan(tmp_path, "本", [])
    mon, calls = make_monitor(tmp_path, {"本": 20}, "change", remote=False, **options)
    mon.tick()
    return mon, calls, plan, mon.running[plan]


def test_finished_review_stays_in_review_until_rechecked(tmp_path):
    """終わった直後に「回答待ち」へ戻さない。Issue を読み直して、初めて「質問あり」にする。"""
    mon, calls, _, proc = _review(tmp_path)
    proc.alive = False
    info = mon.info()
    assert info["kinds"] == {"本": "change"} and info["working"] == ["本"] and info["waiting"] == []
    mon.tick()
    assert mon.info()["waiting"] == ["本"] and mon.info()["working"] == []
    assert calls == [("change", "本", 20)]


def test_finished_review_is_rechecked_without_waiting(tmp_path):
    """画面を開いていなくても（info を呼ばなくても）、定期の確認を待たずに読み直す。"""
    import threading
    import time

    mon, _, _, proc = _review(tmp_path)
    mon.interval, mon.queue_poll = 60, 0.02
    threading.Timer(0.1, lambda: setattr(proc, "alive", False)).start()
    began = time.monotonic()
    mon._wait_next()
    assert time.monotonic() - began < 5


def test_crashed_review_becomes_stopped(tmp_path):
    """質問は届いていないので「質問あり」にしない。自動ではやり直さず、「再開」でもう一度確かめる。"""
    import monitor

    mon, calls, plan, proc = _review(tmp_path)
    proc.poll = lambda: 1
    mon.info()
    assert monitor.stopped_stage(plan.parent) == "change"
    mon.tick()
    assert mon.info()["waiting"] == [] and mon.info()["working"] == [] and len(calls) == 1
    assert mon.resume(plan, 20)["ok"] and len(calls) == 2


def test_interrupt_stage_is_kept(tmp_path, monkeypatch):
    import monitor

    mon, _, plan, proc = _review(tmp_path)
    monkeypatch.setattr(monitor, "kill_tree", lambda p: setattr(p, "poll", lambda: 1))
    assert mon.interrupt(plan) == "change"
    before = (plan.parent / monitor.STOP_MARK).read_text(encoding="utf-8")
    mon.info()
    assert (plan.parent / monitor.STOP_MARK).read_text(encoding="utf-8") == before


def test_a_crash_after_the_answers_were_applied_is_not_a_stopped_review(tmp_path):
    """反映したあとに落ちたものは、作業の途中。「内容の確認を中断」とは言わない。"""
    import monitor

    mon, _, plan, proc = _review(tmp_path)
    ra.apply_answers(plan, json.loads(plan.read_text(encoding="utf-8")), ra.Result("ready", [], ["p1-9"], {}))
    proc.poll = lambda: 1
    mon.info()
    assert monitor.stopped_stage(plan.parent) == "" and mon.info()["working"] == []


def test_recreated_issue_goes_back_to_asking(tmp_path):
    """分け方を直して、質問の Issue を作り直した。返事を待つ相手はいないので、「質問あり」にしない。"""
    mon, _, _, proc = _review(tmp_path)
    mon._open_issues = lambda: {"本": 21}
    mon._evaluate = lambda plan, n: ra.Result("incomplete", ["未回答"])
    proc.alive = False
    mon.info()
    mon.tick()
    assert mon.info()["waiting"] == [] and mon.info()["working"] == []


def test_a_closed_issue_does_not_keep_the_book_in_review(tmp_path):
    mon, _, _, proc = _review(tmp_path)
    mon._open_issues = dict
    proc.alive = False
    mon.info()
    mon.tick()
    assert mon.info()["working"] == []


def test_recheck_failure_keeps_review_and_retries(tmp_path):
    import time

    mon, _, _, proc = _review(tmp_path)
    ok = mon._open_issues

    def broken():
        raise OSError("gh")

    mon._open_issues = broken
    proc.alive = False
    mon.info()
    mon.tick()
    assert mon.info()["kinds"] == {"本": "change"} and mon.error
    mon.interval, mon.queue_poll = 0.3, 0.02
    began = time.monotonic()
    mon._wait_next()
    assert time.monotonic() - began >= 0.3  # 失敗が続く間、間を置かずに gh を呼び続けない
    mon._open_issues = ok
    mon.tick()
    assert mon.info()["waiting"] == ["本"]


@pytest.mark.parametrize(
    ("log", "stage"),
    [
        ('{"type": "assistant"}\n', "change"),  # 終わりの行が無い = 途中で止まった
        ('{"type": "assistant"}\n{"type": "result", "result": "聞きました"}\n', ""),
    ],
)
def test_a_review_cut_off_by_a_restart_is_stopped_not_a_question(tmp_path, log, stage):
    """画面のサーバーと一緒に止まった確認は、質問を届けていない。立て直したあと「質問あり」にしない。"""
    import monitor

    mon, _, plan, _ = _review(tmp_path)
    (plan.parent / "claude-change.log").write_text(log, "utf-8")
    restarted, calls = make_monitor(tmp_path, {"本": 20}, "change", remote=False)
    restarted.tick()
    assert calls == [] and monitor.stopped_stage(plan.parent) == stage
    assert restarted.info()["waiting"] == ([] if stage else ["本"])


@pytest.mark.parametrize(("log_first", "stage"), [(False, "change"), (True, "")])
def test_a_cut_off_review_of_a_reply_is_told_from_a_new_question(tmp_path, log_first, stage):
    """分け方の質問の印は、返事を確かめている間も残る。途中で止まったのが、質問の前か後かで見分ける。"""
    import os

    import monitor

    plan = make_plan(tmp_path, "本", ["p1-9"])
    ra.await_split(plan, 20, fetch=lambda n: ("本文", "コメント"))
    log = plan.parent / "claude-change.log"
    log.write_text('{"type": "assistant"}\n', "utf-8")
    asked = (plan.parent / ra.SPLIT_QUESTION).stat().st_mtime
    os.utime(log, (asked - 5, asked - 5) if log_first else (asked + 5, asked + 5))
    mon, calls = make_monitor(tmp_path, {"本": 20}, remote=False)
    mon.tick()
    assert calls == [] and monitor.stopped_stage(plan.parent) == stage
    assert mon.info()["waiting"] == ([] if stage else ["本"])


def test_a_failure_while_cleaning_up_does_not_stop_the_monitor(tmp_path, monkeypatch):
    """後始末（使用量の記録など）に失敗しても、見張りのスレッドは止まらない。"""
    import time

    import monitor

    mon, _, _, proc = _review(tmp_path)
    mon.interval, mon.queue_poll = 0.05, 0.02

    def broken(*a):
        raise OSError("書けません")

    monkeypatch.setattr(monitor.usage, "record", broken)
    ticks = []
    monkeypatch.setattr(mon, "tick", lambda: ticks.append(True) or [])
    proc.alive = False
    thread = mon.start_thread()
    time.sleep(0.4)
    assert thread.is_alive() and len(ticks) >= 2
    mon.stop()
    thread.join(5)


def test_reopening_right_after_an_interrupt_is_not_stopped_again(tmp_path, monkeypatch):
    """中断の後始末が遅れて走り、選び直しに戻した資料を、また「中断」にしない。"""
    import monitor

    mon, _, plan, proc = _review(tmp_path)
    ra.apply_answers(plan, json.loads(plan.read_text(encoding="utf-8")), ra.Result("ready", [], ["p1-9"], {}))
    monkeypatch.setattr(monitor, "kill_tree", lambda p: setattr(p, "poll", lambda: 1))
    mon.interrupt(plan)
    (plan.parent / monitor.STOP_MARK).unlink()  # 以下、web.reopen_answers と同じ
    data = json.loads(plan.read_text(encoding="utf-8"))
    ra.write_plan(plan, {**data, "split": {"approved": []}})
    mon.info()
    assert monitor.stopped_stage(plan.parent) == ""


def test_the_book_stays_in_review_while_the_issue_is_read_again(tmp_path):
    """読み直している最中（gh を呼んでいる間）も、「回答待ち」に戻さない。"""
    mon, _, _, proc = _review(tmp_path)
    proc.alive = False
    mon.info()
    seen = []

    def fetch(number):
        seen.append(mon.info())
        return "本文", "コメント"

    mon._fetch = fetch
    mon.tick()
    assert [(i["working"], i["kinds"]) for i in seen] == [(["本"], {"本": "change"})]
    assert mon.info()["waiting"] == ["本"] and mon.info()["working"] == []


@pytest.mark.parametrize(("step", "status"), [("_evaluate", "change"), ("_fetch", "change"), ("_apply", "ready")])
def test_a_failed_reread_keeps_the_review_until_the_next_check(tmp_path, step, status):
    mon, _, _, proc = _review(tmp_path)
    proc.alive = False
    mon.info()
    mon._evaluate = lambda plan, n: ra.Result(status)
    ok = getattr(mon, step)

    def broken(*a):
        raise OSError("gh")

    setattr(mon, step, broken)
    mon.tick()
    assert mon.error and mon.info()["kinds"] == {"本": "change"} and mon.info()["working"] == ["本"]
    setattr(mon, step, ok)
    mon._evaluate = lambda plan, n: ra.Result("change")
    mon.tick()
    assert mon.info()["waiting"] == ["本"] and mon.info()["working"] == []


@pytest.mark.parametrize("status", ["change", "ready"])
def test_a_rechecked_book_that_has_to_wait_leaves_the_review(tmp_path, status):
    """読み直した結果が「順番待ち」なら、「分け方を確認中」に残さない。"""
    mon, _, _, proc = _review(tmp_path, max_running=1)
    proc.alive = False
    mon.info()
    mon.running[tmp_path / "別"] = FakeProc()  # ほかの資料が、枠を使っている
    mon._evaluate = lambda plan, n: ra.Result(status)
    mon._fetch = lambda n: ("本文", "新しいコメント")
    mon.tick()
    del mon.running[tmp_path / "別"]
    assert mon.info()["queued"] == ["本"] and mon.info()["working"] == []


def test_a_rechecked_book_that_starts_working_leaves_the_review(tmp_path):
    mon, calls, plan, proc = _review(tmp_path)
    proc.alive = False
    mon.info()
    mon._evaluate = lambda plan, n: ra.Result("ready")
    mon.tick()
    assert calls[-1] == ("launch", "本", 20)
    mon.running[plan].alive = False
    assert mon.info()["working"] == []


def test_a_new_review_that_ends_at_once_is_still_rechecked(tmp_path):
    """起動し直した確認がすぐ終わっても、その読み直し待ちを消さない。"""
    mon, _, _, proc = _review(tmp_path)
    proc.alive = False
    mon.info()
    started = mon._started

    def started_then_reaped(plan_path, kind):
        started(plan_path, kind)
        mon.info()  # 画面が状況を取る（後始末が走る）

    mon._started = started_then_reaped
    mon._launch_change = lambda path, n: FakeProc(alive=False)
    mon._fetch = lambda n: ("本文", "新しいコメント")
    mon.tick()
    assert mon.info()["working"] == ["本"] and mon.info()["kinds"] == {"本": "change"}


def test_interrupt_just_as_the_review_finishes_does_not_get_stuck(tmp_path, monkeypatch):
    """止める直前に正常に終わっても、「分け方を確認中」のまま固まらない。"""
    import monitor

    mon, _, plan, _ = _review(tmp_path)
    monkeypatch.setattr(monitor, "kill_tree", lambda p: setattr(p, "alive", False))  # poll は 0 を返す
    assert mon.interrupt(plan) == "change"
    assert mon.info()["working"] == [] and monitor.stopped_stage(plan.parent) == "change"


def test_a_mark_left_by_a_person_is_not_overwritten_when_the_review_dies(tmp_path):
    import monitor

    mon, _, plan, proc = _review(tmp_path)
    monitor.mark_stopped(plan.parent, "queued")  # 上書きされたら分かるよう、別の段階にする
    proc.poll = lambda: 1
    mon.info()
    assert monitor.stopped_stage(plan.parent) == "queued"


def test_a_review_this_monitor_ran_to_the_end_is_not_cut_off(tmp_path):
    """この見張りが起動して正常に終わった確認は、ログに終わりの行が無くても「中断」にしない。"""
    import monitor

    mon, _, plan, proc = _review(tmp_path)
    (plan.parent / "claude-change.log").write_text('{"type": "assistant"}\n', "utf-8")
    proc.alive = False
    mon.info()
    mon.tick()
    assert monitor.stopped_stage(plan.parent) == "" and mon.info()["waiting"] == ["本"]


def test_the_screen_is_told_when_the_question_is_ready(tmp_path, monkeypatch):
    import monitor

    mon, _, _, proc = _review(tmp_path)
    proc.alive = False
    mon.info()
    pings = []
    monkeypatch.setattr(monitor.live, "ping", lambda: pings.append(mon.info()["waiting"]))
    mon.tick()
    assert pings == [["本"]]  # 「質問あり」に決まってから、知らせる
    mon.tick()
    assert len(pings) == 1  # 何も変わらない確認では、知らせない


def test_the_screen_is_told_when_a_closed_issue_ends_the_review(tmp_path, monkeypatch):
    import monitor

    mon, _, _, proc = _review(tmp_path)
    mon._open_issues = dict
    proc.alive = False
    mon.info()
    pings = []
    monkeypatch.setattr(monitor.live, "ping", lambda: pings.append(True))
    mon.tick()
    mon.tick()
    assert pings == [True]


@pytest.mark.parametrize("queued", [False, True])
def test_a_persistent_unexpected_failure_keeps_the_regular_interval(tmp_path, monkeypatch, queued):
    """想定外の失敗が続いても、gh を短い間隔で呼び続けない（順番待ちがあっても）。"""
    import time

    mon, _ = make_monitor(tmp_path, {})
    mon.interval, mon.queue_poll = 60, 0.02
    if queued:
        mon._queued.add(tmp_path / "本" / "articles.json")  # 空きもある
    ticks = []

    def broken():
        ticks.append(True)
        raise AttributeError("想定外")

    monkeypatch.setattr(mon, "tick", broken)
    thread = mon.start_thread()
    time.sleep(0.3)
    alive = thread.is_alive()
    mon.stop()
    thread.join(5)
    assert alive and len(ticks) == 1 and "AttributeError" in mon.error


def test_a_failing_wait_does_not_spin(tmp_path, monkeypatch):
    """次の確認までの待ちが失敗し続けても、短い待ちを挟んで続ける。"""
    import time

    mon, _ = make_monitor(tmp_path, {})
    mon.queue_poll = 0.1
    ticks = []

    def broken(**k):
        raise OSError("書けません")

    monkeypatch.setattr(mon, "tick", lambda: ticks.append(True) or [])
    monkeypatch.setattr(mon, "_wait_next", broken)
    thread = mon.start_thread()
    time.sleep(0.45)
    alive = thread.is_alive()
    mon.stop()
    thread.join(5)
    assert alive and 2 <= len(ticks) <= 10


def test_a_known_failure_with_a_queue_keeps_the_regular_interval(tmp_path):
    """通信が切れている間、順番待ちと空きがあっても、gh を休みなく呼ばない。"""
    import time

    mon, _ = make_monitor(tmp_path, {})
    mon.interval, mon.queue_poll = 60, 0.02
    mon._queued.add(tmp_path / "本" / "articles.json")
    calls = []

    def offline():
        calls.append(True)
        raise OSError("つながりません")

    mon._open_issues = offline
    thread = mon.start_thread()
    time.sleep(0.3)
    mon.stop()
    thread.join(5)
    assert len(calls) == 1 and "つながりません" in mon.error
