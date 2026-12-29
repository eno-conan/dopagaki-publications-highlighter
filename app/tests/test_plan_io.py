"""articles.json の読み書き（core/layout.py）。画面・見張り・無人の Claude が、同じファイルを同時に読み書きする。"""

from __future__ import annotations

import json
import threading
import time

import pytest

import read_answers
from core import layout


def test_a_reader_never_sees_a_half_written_plan(tmp_path):
    path = tmp_path / "articles.json"
    plans = [json.dumps({"n": n, "pad": "あ" * 20000 * (n + 1)}, ensure_ascii=False) for n in range(2)]
    layout.write_atomic(path, plans[0])
    stop, failures, reads, writes = threading.Event(), [], [0], [0]

    def run(count, work):
        while not stop.is_set():
            try:
                work()
                count[0] += 1
            except Exception as e:  # noqa: BLE001  スレッドの中の失敗を、外で確かめる
                failures.append(repr(e))

    def write():
        layout.write_atomic(path, plans[writes[0] % 2])
        time.sleep(0.002)  # 実際の書き込みは、1つの資料で数回だけ

    threads = [threading.Thread(target=run, args=a) for a in ((reads, lambda: layout.read_plan(path)), (writes, write))]
    for t in threads:
        t.start()
    time.sleep(1)
    stop.set()
    for t in threads:
        t.join()
    assert failures == [] and reads[0] > 20 and writes[0] > 5
    assert [p.name for p in tmp_path.iterdir()] == ["articles.json"]  # 一時ファイルを残さない


def test_a_failed_write_keeps_the_old_plan(tmp_path, monkeypatch):
    path = tmp_path / "articles.json"
    path.write_text('{"n": 1}', "utf-8")

    def refuse(*a):
        raise PermissionError("使用中")

    monkeypatch.setattr(layout.os, "replace", refuse)
    monkeypatch.setattr(layout, "RETRY_WAIT", 0)
    with pytest.raises(PermissionError):
        layout.write_atomic(path, '{"n": 2}')
    assert layout.read_plan(path) == {"n": 1} and len(list(tmp_path.iterdir())) == 1


def test_a_plan_being_written_by_someone_else_is_read_again(tmp_path):
    """無人の Claude は、この部品を通さずに書くことがある。書き終わるのを、少し待つ。"""
    path = tmp_path / "articles.json"
    path.write_text('{"n": ', "utf-8")
    threading.Timer(0.06, lambda: path.write_text('{"n": 3}', "utf-8")).start()
    assert layout.read_plan(path) == {"n": 3}


def test_a_broken_plan_still_fails(tmp_path):
    path = tmp_path / "articles.json"
    path.write_text('{"n": ', "utf-8")
    began = time.monotonic()
    with pytest.raises(ValueError):
        layout.read_plan(path)
    assert time.monotonic() - began < 0.5


def test_a_missing_plan_is_not_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(layout.time, "sleep", lambda s: pytest.fail("待たない"))
    with pytest.raises(FileNotFoundError):
        layout.read_plan(tmp_path / "articles.json")


def test_the_cloud_keeps_writing_in_place(tmp_path, monkeypatch):
    """GCS のマウントでは、名前の変更が安全とは限らない。今までどおり、直接書く。"""
    monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
    monkeypatch.setattr(layout.os, "replace", lambda *a: pytest.fail("置き換えない"))
    layout.write_atomic(tmp_path / "articles.json", "{}")
    assert layout.read_plan(tmp_path / "articles.json") == {}


def test_answers_are_written_safely(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(layout, "write_atomic", lambda path, text: seen.append(json.loads(text)))
    plan = {"pdf": "a.pdf", "split": {"approved": []}, "articles": [{"id": "p1"}]}
    read_answers.write_plan(tmp_path / "articles.json", plan)
    assert seen == [plan]
