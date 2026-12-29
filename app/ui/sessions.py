"""このパソコンに残っている、このリポジトリの Claude Code の会話を、検索の対象にする（#173 第二段階）。

- 読むのは、`~/.claude/projects/<このリポジトリのパスを - に置き換えた名前>/*.jsonl` だけ。ほかの作業フォルダは読まない
- 読むのは、人と Claude の本文だけ。ツールの実行結果・思考・画像・サブエージェントの分は読まない
- プログラムから呼んだ会話（`sdk-cli`。取り込みの自動処理）は除く
- クラウド版では読まない（置いてある会話が無い）
- 保存の形は公開の仕様ではないので、項目が無くても、壊れた行があっても、飛ばして読む
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from core import repo_guard

ROOT = Path(__file__).resolve().parents[2]
# システムが人の発言として差し込む文。会話の中身ではない
_INSERTED = ("<system-reminder", "<command-", "<local-command", "<task-notification", "<pasted_content")
# この印のある行だけを JSON として読む（ファイルの大半はツールの結果で、読むと遅い）
_WANTED = ('"type":"user"', '"type":"assistant"', '"type":"ai-title"', '"type":"custom-title"')
_ID = re.compile(r"[A-Za-z0-9-]+")

_lock = threading.Lock()
_cache: dict[str, tuple[tuple[int, int], dict | None]] = {}  # ファイルごと。大きさと更新時刻が同じなら読み直さない


def folder() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return Path(base) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(ROOT))


def _texts(row: dict) -> list[str]:
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    out = []
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
            text = block["text"].strip()
            if text and not text.startswith(_INSERTED):
                out.append(text)
    return out


def read(path: Path) -> dict | None:  # noqa: C901
    """会話1つを、検索用の形にする。対象外（自動処理・本文なし）は None。"""
    custom = ai = updated = ""
    parts: list[tuple[str, str]] = []
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if not any(mark in line for mark in _WANTED):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue  # 書いている途中の行など
            if not isinstance(row, dict):
                continue
            if row.get("entrypoint") == "sdk-cli":
                return None
            kind = row.get("type")
            if kind == "custom-title":
                custom = str(row.get("customTitle") or "")
            elif kind == "ai-title":
                ai = str(row.get("aiTitle") or "")
            elif kind in ("user", "assistant"):
                if row.get("isSidechain") or row.get("isMeta") or row.get("isCompactSummary"):
                    continue
                where = "あなたの発言" if kind == "user" else "Claude の返答"
                if texts := _texts(row):
                    parts += [(where, t) for t in texts]
                    updated = str(row.get("timestamp") or "")[:10] or updated
    if not parts or not _ID.fullmatch(path.stem):
        return None
    first = next((t for w, t in parts if w == "あなたの発言"), parts[0][1])
    return {
        "kind": "session",
        "session": path.stem,
        "number": None,
        "title": custom or ai or " ".join(first.split())[:60],
        "state": "",
        "url": "",
        "repo": "",
        "updated": updated,
        "parts": parts,
    }


def load(prepare=lambda doc: doc) -> list[dict]:
    """このリポジトリの会話。prepare は、読み直したときに1回だけ呼ぶ（言葉の数え上げなど）。"""
    if repo_guard.is_remote():
        return []
    out = []
    with _lock:
        for path in sorted(folder().glob("*.jsonl")):
            try:
                stat = path.stat()
                stamp = (stat.st_mtime_ns, stat.st_size)
                if _cache.get(str(path), (None, None))[0] != stamp:
                    doc = read(path)
                    _cache[str(path)] = (stamp, prepare(doc) if doc else None)
            except OSError:
                continue  # 読めないファイルは飛ばす
            if doc := _cache[str(path)][1]:
                out.append(doc)
    return out
