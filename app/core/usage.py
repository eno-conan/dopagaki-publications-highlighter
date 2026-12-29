"""Claude が1回動き終わるたびに、使用量（トークン・所要時間・費用の換算額）を記録する。ローカルでも Cloud Run でも同じ。

- `output/pdf/<本>/usage.json` に、1件ずつ追記する（画面の「成果物」などで、本ごとの合計を出す）
- 同じ内容を、1行の JSON として標準出力にも出す。Cloud Run では、Cloud Logging が構造化ログとして拾うので、
  あとで本ごと・日ごとに集計できる（`jsonPayload.event="claude_usage"`）
- どこで動かしたかを `env`（`cloud-run` / `local`）に残す。ローカルは、費用の換算額が出ないことがある

元になるのは、Claude（`claude -p --output-format stream-json`）の経過ログ。最後の `result` 行に、使用量が入っている。
途中で止めた（`result` が無い）ときは、各応答の使用量を足した概算にする（`partial`）。
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

USAGE_FILE = "usage.json"
KINDS = {"import": "取り込み", "change": "意図の読み取り", "work": "作業"}


def environment() -> str:
    """どこで動いているか。Cloud Run の Job には CLOUD_RUN_JOB、サービスには K_SERVICE がある。"""
    return "cloud-run" if os.environ.get("CLOUD_RUN_JOB") or os.environ.get("K_SERVICE") else "local"


def _events(log: Path) -> list[dict]:
    events = []
    try:
        with log.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if isinstance(data, dict):
                    events.append(data)
    except OSError:
        pass
    return events


def parse_log(log: Path) -> dict:
    """経過ログから、使用量を取り出す。読めなければ空の値（すべて 0）。"""
    out = {
        "model": "",
        "turns": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_creation_tokens": 0,
        "cost_usd": 0.0,
        "is_error": False,
        "partial": True,
    }
    model, per_message, result = "", {}, None
    for e in _events(log):
        kind = e.get("type")
        if kind == "system" and e.get("subtype") == "init":
            model = str(e.get("model") or model)
        elif kind == "assistant":
            msg = e.get("message") or {}
            if isinstance(msg.get("usage"), dict):
                per_message[msg.get("id") or len(per_message)] = msg["usage"]  # 同じ応答の重複は、最後の値だけ数える
        elif kind == "result":
            result = e
    out["model"] = model
    if result is not None:
        usage = result.get("usage") or {}
        out.update(
            turns=int(result.get("num_turns") or 0),
            cost_usd=float(result.get("total_cost_usd") or 0.0),
            is_error=bool(result.get("is_error")),
            partial=False,
        )
    else:
        usage = {}
        out["turns"] = len(per_message)
    if not usage:
        usage = {
            k: sum(int(u.get(k) or 0) for u in per_message.values())
            for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        }
    out["input_tokens"] = int(usage.get("input_tokens") or 0)
    out["output_tokens"] = int(usage.get("output_tokens") or 0)
    out["cache_read_tokens"] = int(usage.get("cache_read_input_tokens") or 0)
    out["cache_creation_tokens"] = int(usage.get("cache_creation_input_tokens") or 0)
    return out


def result_text(log: Path) -> str:
    """経過ログの最終報告（`result` 行の文章）。stream-json でなければ、ログの末尾をそのまま返す。"""
    events = _events(log)
    for e in reversed(events):
        if e.get("type") == "result" and isinstance(e.get("result"), str):
            return e["result"].strip()
    try:
        return log.read_text(encoding="utf-8", errors="replace").strip()[-600:]
    except OSError:
        return ""


def cut_off(log: Path) -> bool:
    """途中で止まった回のログか（あるのに、最後の `result` 行が無い）。"""
    return log.is_file() and not any(e.get("type") == "result" for e in _events(log))


def record(folder: Path, kind: str, log: Path, started: float, ended: float, exit_code: int | None) -> dict:
    """1回分を usage.json に追記し、標準出力に1行出す。書けなくても、作業は止めない。"""
    entry = {
        "kind": kind,
        "env": environment(),
        "started": _iso(started),
        "seconds": max(0, round(ended - started)),
        "exit_code": exit_code,
        **parse_log(log),
    }
    entry["ok"] = exit_code == 0 and not entry["is_error"] and not entry["partial"]
    try:
        path = folder / USAGE_FILE
        entries = _load(path)
        entries.append(entry)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        print(f"使用量を記録できませんでした: {e}", flush=True)
    print(json.dumps({"event": "claude_usage", "book": folder.name, **entry}, ensure_ascii=False), flush=True)
    return entry


def _iso(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError):
        return ""  # 時刻に変換できなくても、記録は止めない


def _load(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []


def summarize(folder: Path) -> dict | None:
    """本ごとの合計（画面に出す）。記録が無ければ None。"""
    entries = _load(folder / USAGE_FILE)
    if not entries:
        return None
    runs: dict[str, int] = {}
    secs: dict[str, int] = {}
    for e in entries:
        k = e.get("kind", "work")
        runs[k] = runs.get(k, 0) + 1
        secs[k] = secs.get(k, 0) + int(e.get("seconds") or 0)
    return {
        "runs": runs,
        "seconds_by_kind": secs,
        "count": len(entries),
        "seconds": sum(int(e.get("seconds") or 0) for e in entries),
        "input_tokens": sum(int(e.get("input_tokens") or 0) for e in entries),
        "output_tokens": sum(int(e.get("output_tokens") or 0) for e in entries),
        "cache_read_tokens": sum(int(e.get("cache_read_tokens") or 0) for e in entries),
        "cache_creation_tokens": sum(int(e.get("cache_creation_tokens") or 0) for e in entries),
        "cost_usd": round(sum(float(e.get("cost_usd") or 0) for e in entries), 4),
        "envs": sorted({str(e.get("env", "")) for e in entries if e.get("env")}),
        "partial": any(e.get("partial") for e in entries),
    }
