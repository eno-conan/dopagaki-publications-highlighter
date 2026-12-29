"""「よむ」のピン止め（#216）。何度も見返す資料を、最大 5 件、一覧の上に出す。

このアプリの中だけの目印（GitHub には反映しない）。

保存は `output/pins.json`（ローカルは PC の output/、リモートは GCS のマウント）。
形は `{"pins": [{"name": "<資料の名前>", "at": "<ISO 日時>"}]}`。付けた順（古いものが先）。
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from datetime import datetime
from pathlib import Path

MAX_PINS = 5
FILE = "pins.json"
_LOCK = threading.Lock()


class PinLimit(ValueError):
    """5件を超えて付けようとした（API は 409 で断る）。"""


def _path(output: Path) -> Path:
    return output / FILE


def load(output: Path) -> list[dict]:
    """保存されているピン（付けた順）。無い・壊れているときは空。"""
    try:
        data = json.loads(_path(output).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = data.get("pins") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    seen: set[str] = set()
    out = []
    for r in rows:
        name = r.get("name") if isinstance(r, dict) else None
        if isinstance(name, str) and name and name not in seen:
            seen.add(name)
            out.append({"name": name, "at": str(r.get("at", ""))})
    return out


def names(output: Path, existing: set[str] | None = None) -> list[str]:
    """ピンの名前（付けた順）。existing があれば、そこに無い名前（消した・名前が変わった資料）は除く。"""
    return [p["name"] for p in load(output) if existing is None or p["name"] in existing]


def _save(output: Path, rows: list[dict]) -> None:
    path = _path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps({"pins": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)  # 一時ファイルからの置き換え（書き込み途中の中身を、読ませない）
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def set_pinned(
    output: Path, name: str, pinned: bool, existing: set[str] | None = None, now: datetime | None = None
) -> list[str]:
    """name のピンを付ける・外す。付けたあとのピン（付けた順）を返す。

    付けるときだけ、5件を超えるなら PinLimit。自動で入れ替えない。すでに付いているものを付け直しても、順番は変えない。
    existing は、いま資料として存在する名前。次に書き込むとき、そこに無いピンを除く（外すときは、除かずに残さない）。
    """
    with _LOCK:
        rows = [p for p in load(output) if existing is None or p["name"] in existing or p["name"] == name]
        has = any(p["name"] == name for p in rows)
        if pinned and not has:
            if len(rows) >= MAX_PINS:
                raise PinLimit(f"ピンは{MAX_PINS}件までです。ほかのピンを外してください")
            rows.append({"name": name, "at": (now or datetime.now().astimezone()).isoformat(timespec="seconds")})
        elif not pinned:
            rows = [p for p in rows if p["name"] != name]
        _save(output, rows)
        return [p["name"] for p in rows]
