"""usage（Claude の使用量の記録）のテスト。Claude は起動しない。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import read_answers as ra
import start
import web
from core import run_state, usage
from monitor import Monitor


def line(**kw) -> str:
    return json.dumps(kw, ensure_ascii=False) + "\n"


T0 = 1_700_000_000  # 現実的な時刻（Windows は、エポック付近の値を変換できない）
INIT = line(type="system", subtype="init", model="claude-sonnet-5-5")
RESULT = line(
    type="result",
    subtype="success",
    is_error=False,
    num_turns=7,
    duration_ms=1234,
    total_cost_usd=0.42,
    result="質問の Issue を作りました。",
    usage={
        "input_tokens": 100,
        "output_tokens": 200,
        "cache_read_input_tokens": 3000,
        "cache_creation_input_tokens": 400,
    },
)


def write_log(path: Path, *lines: str) -> Path:
    path.write_text("".join(lines), encoding="utf-8")
    return path


# ---- ログの読み取り ----


def test_parse_log_reads_the_result_line(tmp_path):
    got = usage.parse_log(write_log(tmp_path / "a.log", INIT, RESULT))
    assert got["model"] == "claude-sonnet-5-5" and got["turns"] == 7 and got["cost_usd"] == 0.42
    assert (got["input_tokens"], got["output_tokens"]) == (100, 200)
    assert (got["cache_read_tokens"], got["cache_creation_tokens"]) == (3000, 400)
    assert got["partial"] is False and got["is_error"] is False


def test_parse_log_estimates_from_the_answers_when_stopped_halfway(tmp_path):
    """途中で止めると result が無い。各応答の使用量を足した概算にする（同じ応答の重複は、最後の値だけ）。"""
    a1 = line(type="assistant", message={"id": "m1", "usage": {"input_tokens": 10, "output_tokens": 1}})
    a1b = line(type="assistant", message={"id": "m1", "usage": {"input_tokens": 10, "output_tokens": 5}})
    a2 = line(type="assistant", message={"id": "m2", "usage": {"input_tokens": 20, "output_tokens": 7}})
    got = usage.parse_log(write_log(tmp_path / "a.log", INIT, a1, a1b, a2, "壊れた行\n"))
    assert got["partial"] is True and got["turns"] == 2
    assert (got["input_tokens"], got["output_tokens"]) == (30, 12)


def test_parse_log_of_a_missing_file_is_all_zeros(tmp_path):
    got = usage.parse_log(tmp_path / "無い.log")
    assert got["input_tokens"] == got["output_tokens"] == got["turns"] == 0 and got["partial"] is True


def test_result_text_prefers_the_result_line_and_falls_back_to_plain_text(tmp_path):
    assert usage.result_text(write_log(tmp_path / "a.log", INIT, RESULT)) == "質問の Issue を作りました。"
    assert usage.result_text(write_log(tmp_path / "b.log", "ただの文章\n")) == "ただの文章"
    assert usage.result_text(tmp_path / "無い.log") == ""


# ---- 記録 ----


def test_record_appends_to_usage_json_and_prints_one_json_line(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("CLOUD_RUN_JOB", raising=False)
    monkeypatch.delenv("K_SERVICE", raising=False)
    folder = tmp_path / "本"
    folder.mkdir()
    log = write_log(folder / "claude-run.log", INIT, RESULT)
    first = usage.record(folder, "work", log, started=T0, ended=T0 + 90, exit_code=0)
    usage.record(folder, "import", log, started=T0 + 100, ended=T0 + 110, exit_code=1)
    entries = json.loads((folder / usage.USAGE_FILE).read_text(encoding="utf-8"))
    assert [e["kind"] for e in entries] == ["work", "import"]  # 追記される（上書きしない）
    assert first["seconds"] == 90 and first["env"] == "local" and first["ok"] is True
    assert entries[1]["ok"] is False  # 終了コードが 0 でない
    logged = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.startswith("{")]
    assert logged[0]["event"] == "claude_usage" and logged[0]["book"] == "本" and logged[0]["input_tokens"] == 100


def test_record_tells_cloud_run_from_local(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOUD_RUN_JOB", "dopagaki-tick")
    assert usage.environment() == "cloud-run"
    monkeypatch.delenv("CLOUD_RUN_JOB")
    monkeypatch.setenv("K_SERVICE", "dopagaki")
    assert usage.environment() == "cloud-run"
    monkeypatch.delenv("K_SERVICE")
    assert usage.environment() == "local"


def test_record_does_not_raise_when_the_folder_is_not_writable(tmp_path, capsys):
    entry = usage.record(tmp_path / "無い" / "本", "work", tmp_path / "x.log", T0, T0 + 1, 0)
    assert entry["seconds"] == 1
    assert "記録できませんでした" in capsys.readouterr().out  # 作業は止めない


def test_summarize_totals_all_runs(tmp_path):
    folder = tmp_path
    assert usage.summarize(folder) is None
    log = write_log(folder / "claude-run.log", INIT, RESULT)
    usage.record(folder, "import", log, T0, T0 + 60, 0)
    usage.record(folder, "work", log, T0 + 100, T0 + 700, 0)
    total = usage.summarize(folder)
    assert total["count"] == 2 and total["runs"] == {"import": 1, "work": 1} and total["seconds"] == 660
    assert total["input_tokens"] == 200 and total["output_tokens"] == 400 and total["cost_usd"] == 0.84
    assert total["partial"] is False and len(total["envs"]) == 1


# ---- 組み込み ----


class Proc:
    def __init__(self, code: int | None = 0) -> None:
        self.code, self.killed = code, False

    def poll(self):
        return self.code


def make_plan(output: Path, name: str) -> Path:
    plan = output / "pdf" / name / "articles.json"
    plan.parent.mkdir(parents=True)
    plan.write_text(json.dumps({"split": {"approved": []}, "articles": [{"id": "p1-9", "target": True}]}), "utf-8")
    return plan


def monitor_for(tmp_path, remote: bool) -> Monitor:
    return Monitor(
        interval=1,
        open_issues=lambda: {"本": 20},
        evaluate=lambda plan, n: ra.Result("ready"),
        apply=lambda path, plan, result, n: None,
        launch=lambda path, n: Proc(0),
        fetch=lambda n: ("", ""),
        output=tmp_path,
        remote=remote,
    )


@pytest.mark.parametrize("remote", [False, True])
def test_a_finished_claude_is_recorded_exactly_once(tmp_path, remote):
    """ローカルは画面の状況の取得（info）で、リモートは見張りの Job の中で、使用量を1回だけ記録する。"""
    plan = make_plan(tmp_path, "本")
    write_log(plan.parent / "claude-run.log", INIT, RESULT)
    mon = monitor_for(tmp_path, remote)
    if remote:
        mon.once(beat=0)
    else:
        mon.tick()
        mon.info()
        mon.info()
        mon.tick()
    entries = json.loads((plan.parent / usage.USAGE_FILE).read_text(encoding="utf-8"))
    assert len(entries) == 1 and entries[0]["kind"] == "work" and entries[0]["output_tokens"] == 200
    assert run_state.finished(plan.parent) is remote  # 正常終了の印は、リモートだけ


def test_plan_command_uses_stream_json_so_the_usage_can_be_read():
    cmd = start.plan_command("本")
    assert cmd[cmd.index("--output-format") + 1] == "stream-json" and "--verbose" in cmd


def test_status_carries_the_usage_summary(tmp_path, monkeypatch):
    output = tmp_path / "output"
    folder = output / "pdf" / "本"
    folder.mkdir(parents=True)
    (folder / "本.pdf").write_bytes(b"%PDF")
    (folder / "articles.json").write_text(json.dumps({"split": {"approved": []}, "articles": []}), "utf-8")
    usage.record(folder, "import", write_log(folder / "claude-plan.log", INIT, RESULT), T0, T0 + 30, 0)
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    info = {"working": [], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    [book] = web.status_payload(output, tmp_path / "inbox")["books"]
    assert book["usage"]["input_tokens"] == 100 and book["usage"]["runs"] == {"import": 1}
