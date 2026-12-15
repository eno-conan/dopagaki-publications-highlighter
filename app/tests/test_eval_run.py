"""評価ケースの固定・生成・採点（eval_run）のテスト。claude は呼ばない（runner を差し替える）。"""

from __future__ import annotations

import json

import pytest

import eval_run

SOURCE = "The team tested 18 models."


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def read_line(number, line):
    result = {"type": "text", "file": {"filePath": "C:\\w\\text.txt", "content": line, "startLine": number}}
    return json.dumps({"type": "user", "tool_use_result": result}) + "\n"


def make_book(tmp_path):
    book = tmp_path / "book"
    write(book / "articles.json", {"articles": [{"id": "p1-9", "title": "章", "target": True}]})
    write(book / "reading.json", {"purpose": "実務に使う", "summary": "standard"})
    write(book / "source.json", {"url": "https://example.com/a"})
    good = {"title": "章", "gist": "一言。", "summary": "18モデル。", "points": ["一", "二", "三"]}
    write(book / "summaries" / "p1-9.json", good)
    write(book / "highlights" / "p1-9.json", {"highlights": [{"text": "tested 18 models", "category": "evidence"}]})
    write(book / "keywords.json", {"keywords": ["models", "team"], "essentials": ["一つ"]})
    return book


def freeze(tmp_path):
    (tmp_path / "text.txt").write_text(SOURCE, encoding="utf-8")
    eval_run.freeze(make_book(tmp_path), "case-a", tmp_path / "eval", tmp_path / "text.txt")
    return tmp_path / "eval"


def test_text_is_rebuilt_from_the_log(tmp_path):
    """分けて読んだ本文は、行番号の順につなぐ。重ねて読んだ行は、1回だけ。"""
    log = tmp_path / "claude-run.log"
    log.write_text(read_line(2, "b\nc") + read_line(1, "a\nb"), encoding="utf-8")
    assert eval_run.text_from_log(log) == "a\nb\nc"


def test_freeze_keeps_the_text_and_the_baseline(tmp_path):
    root = freeze(tmp_path)
    case = root / "cases" / "case-a"
    assert (case / "source.txt").read_text(encoding="utf-8") == SOURCE
    assert (case / "baseline" / "summaries" / "p1-9.json").is_file()
    assert json.loads((case / "case.json").read_text(encoding="utf-8"))["url"] == "https://example.com/a"


def test_freeze_does_not_overwrite_a_fixed_case(tmp_path):
    root = freeze(tmp_path)
    with pytest.raises(ValueError, match="すでに"):
        eval_run.freeze(tmp_path / "book", "case-a", root, tmp_path / "text.txt")


def test_grade_stops_when_the_text_changed(tmp_path):
    root = freeze(tmp_path)
    (root / "cases" / "case-a" / "source.txt").write_text("別の本文", encoding="utf-8")
    with pytest.raises(ValueError, match="本文が変わって"):
        eval_run.grade(root, "baseline")


def test_grade_records_counts_and_judge(tmp_path):
    root = freeze(tmp_path)
    reply = {"unsupported": [{"where": "p1-9", "claim": "x"}], "contradicted": [], "coverage": 4, "clarity": 5}
    reply["standalone"] = 3

    def runner(prompt, model=None):
        assert SOURCE in prompt and "18モデル" in prompt and "unsupported" in prompt
        return json.dumps(reply), 0.5, "m1"

    rows = eval_run.grade(root, "baseline", judge=True, runner=runner)
    assert (rows[0]["errors"], rows[0]["form"], rows[0]["cost_usd"]) == (0, 0, 0.5)
    assert rows[0]["judge"] == {"unsupported": 1, "contradicted": 0, "coverage": 4, "clarity": 5, "standalone": 3}
    assert json.loads((root / "results.jsonl").read_text(encoding="utf-8").splitlines()[0])["label"] == "baseline"


def test_generate_writes_a_new_version_that_can_be_graded(tmp_path):
    root = freeze(tmp_path)
    made = {
        "summaries": {"p1-9": {"title": "章", "gist": "一言。", "summary": "24モデル。", "points": ["一", "二", "三"]}},
        "highlights": {"p1-9": [{"text": "tested 18 models", "category": "evidence"}]},
        "keywords": ["models", "team"],
        "essentials": ["一つ"],
    }

    def runner(prompt, model=None):
        assert SOURCE in prompt and "実務に使う" in prompt and "人が示した基準" in prompt
        return "```json\n" + json.dumps(made) + "\n```", 0.2, "m2"

    eval_run.generate(root, "v2", model="m2", runner=runner)
    rows = eval_run.grade(root, "v2")
    assert (rows[0]["errors"], rows[0]["cost_usd"], rows[0]["model"]) == (1, 0.2, "m2")
    assert "v2" in eval_run.compare(root)


def test_generate_refuses_a_reply_with_missing_chapters(tmp_path):
    root = freeze(tmp_path)
    with pytest.raises(ValueError, match="p1-9"):
        eval_run.generate(root, "v3", runner=lambda p, model=None: ('{"summaries": {}, "highlights": {}}', 0, "m"))
    assert not (root / "runs" / "v3" / "case-a").exists()


def test_marks_added_while_dumping_the_text_are_removed(tmp_path):
    """本文を書き出すときに付けた、行頭の文字サイズの印とページの区切りは、本文ではない。動画の時刻は残す。"""
    log = tmp_path / "claude-run.log"
    dump = "[9.5] 長い文の\n===== page 2 =====\n===== p3 =====\n[8.3] 続き。\n[13:55] 字幕"
    log.write_text(read_line(1, dump), encoding="utf-8")
    assert eval_run.text_from_log(log) == "長い文の\n続き。\n[13:55] 字幕"
