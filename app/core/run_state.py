"""動いている Claude の状態と、同時実行の防止を、作業フォルダのファイルで持つ（Cloud Run の Job 用）。

ローカルでは、`web.py` の `Monitor` がメモリで持つ（子プロセスの `Popen` を持っているため）。
Cloud Run では、画面（サービス）と見張り（Job）が別のコンテナで、インスタンスも消える。そこで、次の3つをファイルに置く。

- `claude-running.json`  動いている Claude の種類と、最後の心拍。Job が書き直し続け、途絶えたら、止まったと見なす
- `claude-attempts.json`  作業を起動した回数。途中で止まった作業を、自動で何度も起動し直さないための上限
- `claude-finished.json`  Claude が正常に終わった印。無いまま止まった作業だけを、起動し直す
- `.tick.lock`            見張り（Job）を同時に2つ動かさないための印。`O_CREAT | O_EXCL` で作る

GCS をマウントした場所（GCS FUSE）では、`O_EXCL` の `open` は、2つのコンテナの両方で通ることがある。勝ち負けが決まるのは
閉じるとき（書き込みを GCS に確定させるとき）で、先に確定させた側だけが成功し、負けた側は `ESTALE`（116、Stale file
handle）で失敗する（GCS FUSE は、新しいファイルを「まだ無いこと」を条件に書くため）。
そこで、閉じるまで成功したときだけ、取れたことにする。
実際の Cloud Run で、2つの Job を40回同時にぶつけ、二重に取れたことは一度も無かった（Issue #40、
`lock_probe.py`）。心拍と有効期限は、落ちた見張りの印を片づけるために残す。
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path

from core import layout

RUNNING_MARK = "claude-running.json"
ATTEMPTS_MARK = "claude-attempts.json"
FINISHED_MARK = "claude-finished.json"
RESUME_MARK = "claude-resume-requested.json"
LOCK_NAME = ".tick.lock"
RESUME_SECONDS = 300  # 「再開」を頼んでから、Job が起動するのを待つ時間の上限
STALE_SECONDS = 600  # 心拍がこれ以上途絶えたら、止まったものと見なす
MAX_ATTEMPTS = 2  # 途中で止まった作業を、自動で起動し直す回数の上限（人が「再開」を押せば、数え直す）


def write_running(folder: Path, kind: str, now: float | None = None) -> None:
    """動いている Claude の印を書く（心拍も兼ねる）。kind は "work"（作業）か "change"（意図の読み取り）。"""
    data = {"kind": kind, "beat": now if now is not None else time.time()}
    (folder / RUNNING_MARK).write_text(json.dumps(data) + "\n", encoding="utf-8")


def clear_running(folder: Path) -> None:
    (folder / RUNNING_MARK).unlink(missing_ok=True)


def running_kind(folder: Path, now: float | None = None) -> str:
    """動いている Claude の種類。動いていない、または心拍が途絶えているときは空。"""
    try:
        data = json.loads((folder / RUNNING_MARK).read_text(encoding="utf-8"))
        beat = float(data["beat"])
        kind = str(data.get("kind") or "work")
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return kind if (now if now is not None else time.time()) - beat < STALE_SECONDS else ""


def running_books(output: Path, now: float | None = None) -> dict[str, str]:
    """output 直下の、Claude が動いている本・号。{名前: 種類}"""
    found = {}
    if not output.is_dir():
        return found
    for folder in layout.book_folders(output):
        kind = running_kind(folder, now)
        if kind:
            found[folder.name] = kind
    return found


def attempts(folder: Path) -> int:
    try:
        return int(json.loads((folder / ATTEMPTS_MARK).read_text(encoding="utf-8")).get("count", 0))
    except (OSError, ValueError, AttributeError, TypeError):
        return 0


def bump_attempts(folder: Path) -> int:
    count = attempts(folder) + 1
    (folder / ATTEMPTS_MARK).write_text(json.dumps({"count": count}) + "\n", encoding="utf-8")
    return count


def reset_attempts(folder: Path) -> None:
    (folder / ATTEMPTS_MARK).unlink(missing_ok=True)


def mark_resume_requested(folder: Path, now: float | None = None) -> None:
    """リモートの画面が「再開」を Job に頼んだ印。起動するまでの間、画面が「再開」を出し直さないために使う。"""
    data = {"at": now if now is not None else time.time()}
    (folder / RESUME_MARK).write_text(json.dumps(data) + "\n", encoding="utf-8")


def clear_resume_requested(folder: Path) -> None:
    (folder / RESUME_MARK).unlink(missing_ok=True)


def resume_requested(folder: Path, now: float | None = None) -> bool:
    """「再開」を頼んで、起動を待っているか。RESUME_SECONDS たっても起動しなければ、頼めていないと見なす。"""
    try:
        at = float(json.loads((folder / RESUME_MARK).read_text(encoding="utf-8"))["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return (now if now is not None else time.time()) - at < RESUME_SECONDS


def mark_finished(folder: Path) -> None:
    (folder / FINISHED_MARK).write_text(json.dumps({"at": time.time()}) + "\n", encoding="utf-8")


def clear_finished(folder: Path) -> None:
    (folder / FINISHED_MARK).unlink(missing_ok=True)


def finished(folder: Path) -> bool:
    return (folder / FINISHED_MARK).is_file()


class TickLock:
    """見張りを同時に2つ動かさない印。取れなかったら、別の見張りが動いているので、何もせず終わる。"""

    def __init__(self, output: Path, stale: float = 3600) -> None:
        self.path = output / LOCK_NAME
        self.stale = stale  # この秒数より古い印は、落ちた見張りが残したものと見なして、取り直す

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except OSError:
                    continue  # 消えた。取り直す
                if age < self.stale:
                    return False
                with contextlib.suppress(OSError):
                    self.path.unlink()  # 古い印を消して、取り直す
                continue
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(json.dumps({"pid": os.getpid(), "at": time.time()}) + "\n")
            except OSError:
                # GCS FUSE: 同時に作った相手が先に確定させると、閉じるときに ESTALE になる。負けたので、取れなかった
                return False
            return True
        return False

    def touch(self) -> None:
        """生きていることを知らせる（印が古くならないように）。"""
        with contextlib.suppress(OSError):
            os.utime(self.path)

    def release(self) -> None:
        with contextlib.suppress(OSError):
            self.path.unlink()
