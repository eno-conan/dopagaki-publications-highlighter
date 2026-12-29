"""サマリー Issue の一覧（gh。件数が多いと十数秒かかる）を、状況の表示が待たないことを確かめる。"""

import json
import threading

import pytest

import web

URL = "https://github.com/o/r/issues/8"
OLD = [{"url": URL, "number": 8, "title": "サマリー: 前の題", "state": "OPEN"}]
NEW = [{"url": URL, "number": 8, "title": "サマリー: 新しい題", "state": "OPEN"}]


@pytest.fixture
def slow_list(tmp_path, monkeypatch):
    """期限の切れた一覧が手元にあり、取り直しは release するまで終わらない。"""
    release, calls, pushed = threading.Event(), [], []

    def list_issues(repo, known=()):
        calls.append(repo)
        assert release.wait(5), "取り直しを待たせたままになった"
        return NEW

    monkeypatch.setattr(web.start, "OUTPUT", tmp_path)
    monkeypatch.delenv("GH_REPO", raising=False)
    monkeypatch.setattr(web.repo_guard, "digest_repo", lambda: "o/r")
    monkeypatch.setattr(web.repo_guard, "is_remote", lambda: False)
    monkeypatch.setattr(web.digest, "list_issues", list_issues)
    monkeypatch.setattr(web.live, "broadcast", lambda: pushed.append(1))
    monkeypatch.setattr(web, "_digest_cache", (0.0, OLD, False))
    yield release, calls, pushed
    _finish(release)  # 裏のスレッドを、差し替えが戻る前に終わらせる


def _stale():
    with web.stale_digests():
        return web.digest_issues()


def _finish(release):
    release.set()
    with web._digest_lock:  # 裏の取り直しが終わるまで待つ
        pass


def test_stale_list_is_returned_at_once_and_refreshed_in_background(slow_list):
    release, calls, pushed = slow_list
    assert _stale() == (OLD, False)
    assert _stale() == (OLD, False)  # 取り直し中に、重ねて gh を呼ばない
    _finish(release)
    assert _stale() == (NEW, False)
    assert len(calls) == 1
    assert pushed == [1]  # 中身が変わったことを、開いている画面へ知らせる


def test_change_made_while_refreshing_is_not_overwritten(slow_list):
    release, _, _ = slow_list
    _stale()
    web._patch_digests(lambda i: {**i, "state": "CLOSED"})  # 取り直しの途中で、画面から閉じた
    _finish(release)
    assert web._digest_cache[1][0]["state"] == "CLOSED"
    assert web._digest_cache[0] == 0.0  # 次の機会に、取り直す


def test_caller_that_needs_the_latest_list_waits_for_it(slow_list):
    release, _, _ = slow_list
    release.set()
    assert web.digest_issues() == (NEW, False)


def test_status_does_not_wait_for_the_list(slow_list, tmp_path, monkeypatch):
    release, _, _ = slow_list
    folder = tmp_path / "pdf" / "本"
    folder.mkdir(parents=True)
    (folder / "articles.json").write_text('{"articles": [{"id": "a", "target": true}]}', "utf-8")
    (folder / "reading.json").write_text('{"output": "issue"}', "utf-8")
    (folder / "highlights").mkdir()
    (folder / "highlights" / "a.json").write_text("{}", "utf-8")
    (folder / "digest.json").write_text('{"issue": 8, "repo": "o/r"}', "utf-8")
    monkeypatch.setattr(web, "issues_info", lambda: ({}, "https://github.com/o/r"))
    book = web.status_payload(tmp_path, tmp_path / "inbox")["books"][0]
    assert (book["title"], book["issue_state"]) == ("前の題", "open")
    assert not release.is_set()


@pytest.fixture
def saved_list(tmp_path, monkeypatch):
    """前回の一覧を残すファイル（main が決める場所の代わり）。"""
    path = tmp_path / ".digest-issues.json"
    monkeypatch.setattr(web, "_digest_file", path)
    return path


def _restart(monkeypatch):
    """立ち上げ直した直後（メモリは空で、残したファイルだけがある）。"""
    monkeypatch.setattr(web, "_digest_cache", None)
    web._load_digests()


def test_list_from_last_run_is_shown_at_once_after_restart(slow_list, saved_list, monkeypatch):
    release, calls, pushed = slow_list
    saved_list.write_text(json.dumps(OLD), "utf-8")
    _restart(monkeypatch)
    assert _stale() == (OLD, False)  # GitHub を待たない
    _finish(release)
    assert _stale() == (NEW, False)
    assert (len(calls), pushed) == (1, [1])  # 裏で取り直し、変わったことを画面へ知らせる


def test_fetched_list_is_kept_for_the_next_run(slow_list, saved_list, monkeypatch):
    release, _, _ = slow_list
    release.set()
    web.digest_issues()
    _restart(monkeypatch)
    assert web._digest_cache == (0.0, NEW, False)  # 期限は切れた扱い。必ず取り直す


def test_change_from_the_screen_is_kept_for_the_next_run(slow_list, saved_list, monkeypatch):
    web._patch_digests(lambda i: {**i, "state": "CLOSED"})
    _restart(monkeypatch)
    assert web._digest_cache[1][0]["state"] == "CLOSED"


@pytest.mark.parametrize("text", [None, "", "{", "{}", "[1]", '[{"url": "u"}]'])
def test_missing_or_broken_file_is_ignored(saved_list, monkeypatch, text):
    if text is not None:
        saved_list.write_text(text, "utf-8")
    _restart(monkeypatch)
    assert web._digest_cache is None  # 初めてのときと同じく、GitHub から取る
