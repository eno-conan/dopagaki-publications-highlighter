"""フックどうしで受け渡す、セッションごとの小さな状態（ruff_format.py が付け、stop_check.py が読む）。

置き場所は OS の一時フォルダ（リポジトリの中には置かない）。
"""

import json
import re
import tempfile
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
DIR = Path(tempfile.gettempdir()) / "dopagaki-claude-hooks"


def _path(session: str) -> Path:
    return DIR / (re.sub(r"[^A-Za-z0-9_-]", "_", session) + ".json")


def load(session: str) -> dict:
    try:
        return json.loads(_path(session).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(session: str, state: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    _path(session).write_text(json.dumps(state), encoding="utf-8")


def clear(session: str) -> None:
    _path(session).unlink(missing_ok=True)


def mark_edited(session: str) -> None:
    """Claude が app/ のファイルを編集した印（Stop フックが、テストを走らせる合図にする）。"""
    state = load(session)
    if not state.get("edited"):
        save(session, {**state, "edited": True})
