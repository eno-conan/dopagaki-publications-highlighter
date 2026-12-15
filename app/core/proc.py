"""Claude のプロセスまわりの、取り込み（start.py）と見張り（monitor.py）で共通の決まり。"""

from __future__ import annotations

import os
import subprocess
import sys

PLANNING_MARK = "claude-planning"  # start.py が案を作っている間だけ、作業フォルダに置く印（画面の「順番待ち」の判定）
STOP_MARK = "claude-stopped.json"  # 中断した印（どの段階で止めたか）。再開するまで、この本・号には触らない


def kill_tree(proc: subprocess.Popen) -> None:
    """プロセスを、子プロセス（Claude が起動したコマンドなど）ごと止める。"""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        proc.kill()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()


def parallel_limit(remote: bool) -> int:
    """同時に動かす Claude の数。環境変数 DOPAGAKI_PARALLEL（1以上の整数）。無ければ、ローカルは2、リモートは1。

    案づくり（start.py）と、回答のあとの作業（monitor.py）は、別々にこの数まで動かす。
    """
    value = os.environ.get("DOPAGAKI_PARALLEL", "").strip()
    if value.isdecimal() and int(value) > 0:
        return int(value)
    return 1 if remote else 2
