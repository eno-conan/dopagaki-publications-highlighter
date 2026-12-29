"""Claude のプロセスまわりの、取り込み（start.py）と見張り（monitor.py）で共通の決まり。"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading

PLANNING_MARK = "claude-planning"  # start.py が案を作っている間だけ、作業フォルダに置く印（画面の「順番待ち」の判定）
# start.py が案づくりの開始時に置き、質問の Issue を作った ask_issue.py だけが消す。残っていれば、終わっていない
PENDING_PLAN_MARK = "claude-plan-pending"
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


_job: int | None = None  # このプロセスのジョブ。閉じない（このプロセスが終わると OS が閉じ、中のプロセスが止まる）
_job_lock = threading.Lock()


def tie_to_me(proc: subprocess.Popen) -> bool:
    """このプロセスがどう終わっても（落ちた場合も）、proc とその子孫が一緒に止まるようにする。できたら True。

    Windows では、親が止まっても子は残る。残った Claude は画面から見えないので、「再開」で二重に動いてしまう。
    自分自身は入れない（画面のサーバーが開いたブラウザまで、一緒に閉じてしまうため）。
    失敗しても、作業は続ける。Windows 以外では何もしない（Cloud Run は、コンテナごと止まる）。
    """
    global _job
    if sys.platform != "win32":
        return False
    try:
        with _job_lock:
            if _job is None:
                _job = _kill_on_close_job()
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        if not kernel.AssignProcessToJobObject(_job, int(proc._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
    except (OSError, AttributeError, ValueError) as e:
        print(f"Claude を、この画面と一緒に止める設定ができませんでした（作業は続けます）: {e}", flush=True)
        return False
    return True


def _kill_on_close_job() -> int:
    """閉じると、中のプロセスがすべて止まるジョブ（Windows のプロセスのまとまり）を作る。"""

    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [
            ("times", ctypes.c_int64 * 2),
            ("flags", ctypes.c_uint32),
            ("working_set", ctypes.c_size_t * 2),
            ("active", ctypes.c_uint32),
            ("affinity", ctypes.c_size_t),
            ("priority", ctypes.c_uint32 * 2),
            ("io", ctypes.c_uint64 * 6),
            ("memory", ctypes.c_size_t * 4),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    job = kernel.CreateJobObjectW(None, None)
    limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    # 9 = JobObjectExtendedLimitInformation
    if not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        raise ctypes.WinError(ctypes.get_last_error())
    return job


def parallel_limit(remote: bool) -> int:
    """同時に動かす Claude の数。環境変数 DOPAGAKI_PARALLEL（1以上の整数）。無ければ、ローカルは2、リモートは1。

    案づくり（start.py）と、回答のあとの作業（monitor.py）は、別々にこの数まで動かす。
    """
    value = os.environ.get("DOPAGAKI_PARALLEL", "").strip()
    if value.isdecimal() and int(value) > 0:
        return int(value)
    return 1 if remote else 2
