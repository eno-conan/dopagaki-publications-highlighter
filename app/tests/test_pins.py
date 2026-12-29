"""「よむ」のピン止め（#216）: 保存・5件の上限・API の応答。"""

from __future__ import annotations

import json

import pytest

import pins
import start
import web


def make_books(tmp_path, *names):
    for n in names:
        (tmp_path / "pdf" / n).mkdir(parents=True)
    return tmp_path


def test_pins_keep_the_order_they_were_added(tmp_path):
    out = make_books(tmp_path, "a", "b", "c")
    pins.set_pinned(out, "b", True)
    pins.set_pinned(out, "a", True)
    pins.set_pinned(out, "b", True)  # 付け直しても、順番は変えない
    assert pins.names(out) == ["b", "a"]
    assert pins.set_pinned(out, "b", False) == ["a"]
    assert json.loads((out / "pins.json").read_text(encoding="utf-8"))["pins"][0]["name"] == "a"


def test_sixth_pin_is_refused_and_nothing_is_replaced(tmp_path):
    for i in range(5):
        pins.set_pinned(tmp_path, f"n{i}", True)
    with pytest.raises(pins.PinLimit):
        pins.set_pinned(tmp_path, "n5", True)
    assert pins.names(tmp_path) == [f"n{i}" for i in range(5)]
    assert pins.set_pinned(tmp_path, "n0", True)[0] == "n0"  # すでに付いているものは、5件でも付け直せる


def test_missing_or_broken_file_means_no_pins(tmp_path):
    assert pins.names(tmp_path) == []
    (tmp_path / "pins.json").write_text("{壊れた", encoding="utf-8")
    assert pins.names(tmp_path) == []
    (tmp_path / "pins.json").write_text('{"pins": [{"name": "a"}, {"name": "a"}, 3]}', encoding="utf-8")
    assert pins.names(tmp_path) == ["a"]


def test_gone_books_are_hidden_and_dropped_on_the_next_write(tmp_path):
    out = make_books(tmp_path, "a", "b")
    pins.set_pinned(out, "a", True)
    pins.set_pinned(out, "b", True)
    assert pins.names(out, {"b"}) == ["b"]
    assert pins.set_pinned(out, "b", True, {"b"}) == ["b"]
    assert pins.names(out) == ["b"]


def test_pin_api_checks_name_and_limit(tmp_path, monkeypatch):
    out = make_books(tmp_path, *[f"n{i}" for i in range(6)])
    monkeypatch.setattr(start, "OUTPUT", out)
    for i in range(5):
        assert web.pin_book(f"n{i}", True)["pins"][-1] == f"n{i}"
    with pytest.raises(web.PinLimit):
        web.pin_book("n5", True)
    with pytest.raises(ValueError):
        web.pin_book("無い資料", True)
    with pytest.raises(ValueError):
        web.pin_book("../x", True)
    assert web.pin_book("n0", False)["pins"] == ["n1", "n2", "n3", "n4"]
    assert web.pin_book("n5", True)["pins"][-1] == "n5"
    assert web.pin_book("サマリー Issue #7", False)["ok"]  # 外すのは、名前が無くても通る
