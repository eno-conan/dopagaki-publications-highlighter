"""Cloud Run の Job を、画面（サービス）から起動・確認・中断する（標準ライブラリだけ。Cloud Run の上でだけ使う）。

画面は、取り込み（import の Job）と、見張り（tick の Job）を起動するだけで、Claude は動かさない。
認証は、Cloud Run のメタデータサーバーから取ったトークン（サービスアカウント）。必要な権限は、infra/iam.tf の
カスタムロール（run.jobs.run / run.jobs.get / run.executions.get / list / cancel）。

環境変数（Cloud Run のサービスに、Terraform が設定する）:
  DOPAGAKI_GCP_PROJECT  プロジェクトID
  DOPAGAKI_GCP_REGION   リージョン
  DOPAGAKI_JOB_IMPORT   取り込みの Job の名前
  DOPAGAKI_JOB_TICK     見張りの Job の名前
4つ揃っているときだけ有効（ローカルでは無効。従来どおり Popen で動く）。
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

API = "https://run.googleapis.com/v2"
TOKEN_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
CACHE_SECONDS = 5  # 画面は状況を頻繁に取りに来るので、Job の状況は少しの間、使い回す


class CloudRunError(RuntimeError):
    pass


def _env(name: str) -> str:
    return os.environ.get(name, "")


def enabled() -> bool:
    return all(
        _env(n) for n in ("DOPAGAKI_GCP_PROJECT", "DOPAGAKI_GCP_REGION", "DOPAGAKI_JOB_IMPORT", "DOPAGAKI_JOB_TICK")
    )


_token: tuple[str, float] = ("", 0.0)


def _access_token() -> str:
    global _token
    if _token[0] and time.time() < _token[1] - 60:
        return _token[0]
    req = urllib.request.Request(TOKEN_URL, headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310  固定の内部アドレス
        data = json.load(r)
    _token = (data["access_token"], time.time() + float(data.get("expires_in", 300)))
    return _token[0]


def _http(method: str, url: str, body: dict | None = None) -> dict:
    """Cloud Run Admin API を呼ぶ。テストでは、この関数を差し替える。"""
    req = urllib.request.Request(
        url,
        data=json.dumps(body if body is not None else {}).encode("utf-8") if method == "POST" else None,
        method=method,
        headers={"Authorization": f"Bearer {_access_token()}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310  固定の https アドレス
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise CloudRunError(f"Cloud Run の API が {e.code} を返しました: {detail}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise CloudRunError(f"Cloud Run の API を呼べませんでした: {e}") from e


def _job_url(job: str) -> str:
    return f"{API}/projects/{_env('DOPAGAKI_GCP_PROJECT')}/locations/{_env('DOPAGAKI_GCP_REGION')}/jobs/{job}"


def run_job(job: str) -> None:
    """Job の実行を、いま始める（終わるのは待たない）。"""
    _http("POST", f"{_job_url(job)}:run")
    _cache.pop(job, None)  # 状況を、すぐ取り直す


def trigger_tick() -> None:
    """見張りを、いますぐ1回動かす（定期の起動は無い。回答の確定のときの入口）。動いていても、後から来た方は、ロックで何もせず終わる。"""
    run_job(_env("DOPAGAKI_JOB_TICK"))


def start_import() -> None:
    run_job(_env("DOPAGAKI_JOB_IMPORT"))


_cache: dict[str, tuple[float, list[dict]]] = {}


def running_executions(job: str) -> list[dict]:
    """動いている（まだ終わっていない）実行。新しい順に取った最近の数件から探す。"""
    now = time.monotonic()
    hit = _cache.get(job)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    data = _http("GET", f"{_job_url(job)}/executions?pageSize=5")
    running = [e for e in data.get("executions", []) if not e.get("completionTime") and not e.get("deleteTime")]
    _cache[job] = (now, running)
    return running


def import_running() -> bool:
    return bool(running_executions(_env("DOPAGAKI_JOB_IMPORT")))
