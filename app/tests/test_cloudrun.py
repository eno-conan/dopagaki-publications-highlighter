"""cloudrun（Cloud Run の Job を、画面から起動・確認・中断する）のテスト。API は呼ばない（_http を差し替える）。"""

from __future__ import annotations

import pytest

import web
from ui import cloudrun

ENV = {
    "DOPAGAKI_GCP_PROJECT": "proj",
    "DOPAGAKI_GCP_REGION": "asia-northeast1",
    "DOPAGAKI_JOB_IMPORT": "imp",
    "DOPAGAKI_JOB_TICK": "tick",
}
BASE = "https://run.googleapis.com/v2/projects/proj/locations/asia-northeast1/jobs"


@pytest.fixture
def api(monkeypatch):
    """4つの環境変数を設定し、API の呼び出しを記録する。executions に、返す実行の一覧を入れる。"""
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    cloudrun._cache.clear()
    state = {"calls": [], "executions": []}

    def fake(method, url, body=None):
        state["calls"].append((method, url))
        return {"executions": state["executions"]} if method == "GET" else {}

    monkeypatch.setattr(cloudrun, "_http", fake)
    return state


def test_enabled_only_when_all_four_variables_are_set(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    assert not cloudrun.enabled()
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    assert cloudrun.enabled()
    monkeypatch.delenv("DOPAGAKI_JOB_TICK")
    assert not cloudrun.enabled()


def test_run_job_posts_to_the_run_endpoint(api):
    cloudrun.start_import()
    cloudrun.trigger_tick()
    assert api["calls"] == [("POST", f"{BASE}/imp:run"), ("POST", f"{BASE}/tick:run")]


def test_only_executions_that_have_not_finished_count_as_running(api):
    api["executions"] = [
        {"name": "projects/p/locations/l/jobs/imp/executions/a", "completionTime": "2026-11-19T10:00:00Z"},
        {"name": "projects/p/locations/l/jobs/imp/executions/b"},
        {"name": "projects/p/locations/l/jobs/imp/executions/c", "deleteTime": "x"},
    ]
    assert [e["name"][-1] for e in cloudrun.running_executions("imp")] == ["b"]
    assert cloudrun.import_running()
    api["executions"] = []
    cloudrun._cache.clear()
    assert not cloudrun.import_running()


def test_status_is_reused_for_a_few_seconds_and_refreshed_after_starting(api):
    cloudrun.import_running()
    cloudrun.import_running()
    assert [m for m, _ in api["calls"]].count("GET") == 1  # 画面の頻繁な問い合わせを、API に流さない
    cloudrun.start_import()  # 起動したら、すぐ取り直す
    cloudrun.import_running()
    assert [m for m, _ in api["calls"]].count("GET") == 2


# ---- web.py（Cloud Run のとき、取り込みは Job を使う） ----


def test_start_import_runs_the_job_on_cloud_run(api, monkeypatch):
    pdfs = []
    monkeypatch.setattr(web.start, "inbox_pdfs", lambda *a, **k: pdfs)
    monkeypatch.setattr(
        web.start.web_to_pdf, "pending_requests", lambda *a, **k: []
    )  # 実際の inbox の URL 依頼を見ない
    assert "PDF がありません" in web.start_import()  # inbox が空
    pdfs.append("本.pdf")
    assert "取り込みを始めました" in web.start_import()
    assert ("POST", f"{BASE}/imp:run") in api["calls"]
    api["executions"] = [{"name": "projects/proj/locations/asia-northeast1/jobs/imp/executions/x"}]
    cloudrun._cache.clear()
    assert "すでに動いています" in web.start_import()  # 二重には起動しない


def test_start_import_reports_an_api_failure_without_raising(api, monkeypatch):
    monkeypatch.setattr(web.start, "inbox_pdfs", lambda *a, **k: ["本.pdf"])

    def boom(*args, **kwargs):
        raise cloudrun.CloudRunError("403")

    monkeypatch.setattr(cloudrun, "_http", boom)
    assert "取り込みを始められませんでした" in web.start_import()
    assert web.import_running() is False  # 状況を取れなくても、画面は止めない


def test_import_running_uses_the_local_process_when_not_on_cloud_run(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(web, "_runner", None)
    assert web.import_running() is False
