"""lock_probe（Issue #40 の試験）の集計と、手元のフォルダでの試験のテスト。GCS・gcloud は使わない。"""

from __future__ import annotations

import lock_probe


def _rec(i: int, claimed: bool, delay: float = 0.0, **extra) -> dict:
    r = {"start": 100.0 + i, "end": 100.5 + i, "claimed": claimed, **extra}
    return {"round": i, "delay": delay, "excl": dict(r), "ticklock": dict(r)}


def _results(a: list[dict], b: list[dict]) -> dict:
    return {"A": {"rounds": a}, "B": {"rounds": b}}


def _truth(owners: dict[int, str]) -> dict:
    return {
        "excl": {i: {"role": o, "round": i} for i, o in owners.items()},
        "ticklock": {i: {"pid": 1, "at": 100.2 + i} for i in owners},
    }


def test_one_winner_passes():
    results = _results([_rec(0, True), _rec(1, False)], [_rec(0, False), _rec(1, True)])
    a = lock_probe.analyze(results, _truth({0: "A", 1: "B"}))
    assert a["passed"]
    assert a["summary"]["excl"] == {"ok": 2}
    assert a["summary"]["ticklock"] == {"ok": 2}


def test_double_claim_fails():
    results = _results([_rec(0, True)], [_rec(0, True)])
    a = lock_probe.analyze(results, _truth({0: "B"}))
    assert not a["passed"]
    assert a["rows"][0]["excl"] == "double"
    assert "二重に成功" in lock_probe.report(a, "t")


def test_close_error_and_late_round():
    a_rounds = [_rec(0, True), _rec(1, True)]
    b_rounds = [_rec(0, False), {"round": 1, "delay": 0.0, "late": True}]
    b_rounds[0]["excl"]["close"] = "close error: OSError(5)"
    a = lock_probe.analyze(_results(a_rounds, b_rounds), _truth({0: "A", 1: "A"}))
    assert a["rows"][0]["excl"] == "error"
    assert a["rows"][1]["excl"] == "skipped"
    assert not a["passed"]


def test_mismatch_when_content_is_from_loser():
    results = _results([_rec(0, True)], [_rec(0, False)])
    a = lock_probe.analyze(results, _truth({0: "B"}))
    assert a["rows"][0]["excl"] == "mismatch"


def test_local_run_on_plain_disk(tmp_path):
    """普通のディスクでは、O_EXCL は必ず1つだけを成功させる（試験の仕組みそのものの確認）。"""
    code = lock_probe.main(
        ["local", "--rounds", "3", "--interval", "0.3", "--offsets", "0:0.05", "--dir", str(tmp_path)]
    )
    assert code == 0
    assert len(list(tmp_path.glob("*/result-*.json"))) == 2


def test_offsets_have_no_comma():
    """gcloud の --args はカンマ区切りなので、引数にカンマを入れない。"""
    assert "," not in lock_probe.DEFAULT_OFFSETS
    assert lock_probe.parse_offsets("0:0.01:") == [0.0, 0.01]


def test_collect_reads_bucket_with_two_calls(monkeypatch, tmp_path):
    """collect は、結果2つと、残った中身（excl・ticklock を1回ずつ）を読んで集計する。"""
    import json
    import subprocess

    results = _results([_rec(0, True), _rec(1, False)], [_rec(0, False), _rec(1, True)])
    for role in ("A", "B"):
        results[role]["execution"] = f"exec-{role}"
    files = {
        "result-A.json": json.dumps(results["A"]),
        "result-B.json": json.dumps(results["B"]),
        "r*-excl": '{"role": "A", "round": 0}\n{"role": "B", "round": 1}\n',
        "r*-tl/.tick.lock": '{"pid": 1, "at": 100.2}\n{"pid": 1, "at": 101.2}\n',
    }
    calls = []

    def fake(*args, check=True, capture=True):
        calls.append(args)
        out = files.get(args[2].split("/run1/", 1)[-1], "") if args[1] == "cat" else ""
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(lock_probe, "gcloud", fake)
    monkeypatch.setattr(lock_probe, "ROOT", tmp_path)
    assert lock_probe.collect("proj", "bkt", "run1", {}, keep=True) == 0
    assert [c[1] for c in calls] == ["cat"] * 4
    assert (tmp_path / "work-gai" / "lockprobe" / "run1.json").is_file()
