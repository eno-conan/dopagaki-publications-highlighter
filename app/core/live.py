"""状態が変わったことを、開いている画面へすぐ知らせる（ローカルだけ。SSE）。

Issue を作る・回答を写す・仕上げる、といった作業は、画面のサーバーとは別のプロセスで動く。
そのため、画面は変わったことを知れず、聞きに行く（ポーリング）しかなかった。
作業の終わりに ping() で目印のファイルを触り、サーバー側の見張り（watch_loop）が気づいて、
つながっている画面へ「changed」を送る。Cloud Run は、作業が別の Job で動き、サーバーも複数になるので、使わない
（画面は、これまでどおり、ポーリングで更新する）。
"""

from __future__ import annotations

import contextlib
import os
import queue
import threading
import time
from pathlib import Path

from core import repo_guard

SIGNAL = Path(__file__).resolve().parents[2] / "work-reading" / ".changed"
WATCH_SECONDS = 1.0  # 目印の更新を確かめる間隔（ファイルの更新時刻を見るだけ）
MAX_CLIENTS = 20  # つながっている画面の上限（開きっぱなしのタブが溜まって、スレッドが尽きないように）

_clients: set[queue.Queue] = set()
_lock = threading.Lock()


def ping(path: Path | None = None) -> None:
    """状態が変わったことを、サーバーに伝える（目印のファイルを触る）。失敗しても、作業は止めない。"""
    if repo_guard.is_remote():
        return
    path = path or SIGNAL
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        # 更新時刻が粗い環境（同じ秒に2回触る）でも、変わったと分かるように、必ず進める
        now = time.time_ns()
        os.utime(path, ns=(now, now))


def subscribe() -> queue.Queue | None:
    """画面を1つ登録する。上限なら None（画面は、ポーリングで更新する）。"""
    with _lock:
        if len(_clients) >= MAX_CLIENTS:
            return None
        q: queue.Queue = queue.Queue()
        _clients.add(q)
        return q


def unsubscribe(q: queue.Queue) -> None:
    with _lock:
        _clients.discard(q)


def broadcast(message: str = "changed") -> int:
    """つながっている全部の画面に送る。送った数を返す。"""
    with _lock:
        targets = list(_clients)
    for q in targets:
        q.put(message)
    return len(targets)


def watch_loop(on_change=None, path: Path | None = None, stop: threading.Event | None = None) -> None:
    """目印の更新を見張り、変わったら、画面へ送る（on_change は、先に呼ぶ。Issue 一覧の使い回しを捨てるため）。"""
    path = path or SIGNAL
    stop = stop or threading.Event()

    def mtime() -> int:
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return 0

    seen = mtime()
    while not stop.wait(WATCH_SECONDS):
        now = mtime()
        if now != seen:
            seen = now
            if on_change:
                with contextlib.suppress(Exception):
                    on_change()
            broadcast()
