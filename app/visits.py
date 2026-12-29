"""「よむ」の資料ごとの、詳細ページを開いた回数。どの資料を、どれくらい読んだかを見るための数字。

このアプリの中だけの記録（GitHub には反映しない）。ピン止め（pins.py）と同じく、`output/visits.json` に置く
（ローカルは PC の output/、リモートは GCS のマウント）。形は `{"visits": {"<資料の名前>": <回数>}}`。
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from pathlib import Path

FILE = "visits.json"
_LOCK = threading.Lock()


def load(output: Path) -> dict[str, int]:
    """資料の名前 → 回数。無い・壊れているときは空。"""
    try:
        data = json.loads((output / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rows = data.get("visits") if isinstance(data, dict) else None
    if not isinstance(rows, dict):
        return {}
    return {
        k: v for k, v in rows.items() if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v > 0
    }


def record(output: Path, name: str) -> int:
    """name の回数を 1 増やして、増やしたあとの回数を返す。"""
    with _LOCK:
        rows = load(output)
        rows[name] = rows.get(name, 0) + 1
        path = output / FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            tmp.write_text(json.dumps({"visits": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, path)  # 一時ファイルからの置き換え（書き込み途中の中身を、読ませない）
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink()
        return rows[name]
