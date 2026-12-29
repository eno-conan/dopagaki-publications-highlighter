"""「よむ」の詳細ページを開いた回数: 保存・加算・一覧と詳細への出力。"""

from __future__ import annotations

import json

import visits


def test_record_counts_up_per_book(tmp_path):
    assert visits.record(tmp_path, "a") == 1
    assert visits.record(tmp_path, "a") == 2
    assert visits.record(tmp_path, "b") == 1
    assert visits.load(tmp_path) == {"a": 2, "b": 1}
    assert json.loads((tmp_path / "visits.json").read_text(encoding="utf-8"))["visits"]["a"] == 2


def test_missing_or_broken_file_means_no_visits(tmp_path):
    assert visits.load(tmp_path) == {}
    (tmp_path / "visits.json").write_text("{broken", encoding="utf-8")
    assert visits.load(tmp_path) == {}
    assert visits.record(tmp_path, "a") == 1  # 壊れていても、数え直せる


def test_bad_values_are_ignored(tmp_path):
    (tmp_path / "visits.json").write_text(
        json.dumps({"visits": {"a": 3, "b": "x", "c": -1, "d": True}}), encoding="utf-8"
    )
    assert visits.load(tmp_path) == {"a": 3}
