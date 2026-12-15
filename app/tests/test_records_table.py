"""実績の表（records_table）。output/ の JSON から数える。"""

from __future__ import annotations

import json
from pathlib import Path

import records_table


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _work(root: Path) -> Path:
    work = root / "pdf" / "本A"
    _write(work / "articles.json", {"articles": [
        {"id": "p1-4", "name": "第1章", "first": 1, "last": 4, "target": True},
        {"id": "p5-6", "name": "対象外", "first": 5, "last": 6, "target": False},
        {"id": "p7-8", "name": "空", "first": 7, "last": 8, "target": True},
    ]})  # fmt: skip
    _write(work / "highlights" / "p1-4.json", {"highlights": [
        {"page": 1, "text": "a", "category": "definition", "verification": "verified"},
        {"page": 1, "text": "b", "category": "warning", "verification": "partial"},
        {"page": 2, "text": "c", "category": "warning"},
        {"page": 3, "text": "d", "category": "practice"},
    ]})  # fmt: skip
    _write(work / "highlights" / "p5-6.json", {"highlights": [{"page": 1, "text": "x", "category": "principle"}]})
    _write(work / "references" / "p1-4.json", {"references": [
        {"url": "u1", "status": "ok"}, {"url": "u2", "status": "blocked"},
    ]})  # fmt: skip
    _write(work / "reading.json", {"answered": "2026-12-01", "purpose": "実務に使う", "colors": list("abc")})
    return work


def test_数字は_JSON_から数える(tmp_path):
    _work(tmp_path)
    text = records_table.build(tmp_path)
    assert "### 本A（PDF）" in text
    assert "| p1-4 | 第1章 | 4 | 4 | 1.3 | 1 | 0 | 0 | 1 | 2 | 1 / 1 | 1 |" in text
    assert "| 合計 | | | 4 | | 1 | 0 | 0 | 1 | 2 | 1 / 1 | 1 |" in text
    assert "目的「実務に使う」、色は3色" in text


def test_対象外とハイライトの無い記事は載せない(tmp_path):
    _work(tmp_path)
    text = records_table.build(tmp_path)
    assert "対象外" not in text
    assert "| p7-8 |" not in text


def test_ハイライトの無い本は節を作らない(tmp_path):
    _write(tmp_path / "url" / "空の記事" / "articles.json", {"articles": []})
    assert "空の記事" not in records_table.build(tmp_path)


def test_判断メモは_notes_json_から載せる(tmp_path):
    work = _work(tmp_path)
    note = {"kind": "偏り", "text": "後半は件数が多め", "articles": ["p1-4"]}
    _write(work / "notes.json", {"notes": [note]})
    assert "- 【偏り】後半は件数が多め（p1-4）" in records_table.build(tmp_path)


def test_壊れた_JSON_は飛ばす(tmp_path):
    work = _work(tmp_path)
    (work / "highlights" / "p1-4.json").write_text("{壊れた", encoding="utf-8")
    assert "本A" not in records_table.build(tmp_path)
