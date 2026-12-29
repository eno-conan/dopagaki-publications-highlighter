"""Claude のプロセスを、起動した側と一緒に止める（core/proc.py の tie_to_me）。"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

import start
import watch
import web
from core import proc

APP = str(Path(proc.__file__).resolve().parent.parent)
SLEEP = "import time; time.sleep(30)"
# 子（Claude の代わり）は、少し待ってから孫（Claude が起動するコマンドの代わり）を起動する
CHILD = f"""
import subprocess, sys, time
time.sleep(0.5)
g = subprocess.Popen([sys.executable, "-c", {SLEEP!r}])
print(g.pid, flush=True)
time.sleep(30)
"""
PARENT = f"""
import subprocess, sys, time
sys.path.insert(0, {APP!r})
from core import proc
c = subprocess.Popen([sys.executable, "-c", {CHILD!r}], stdout=subprocess.PIPE, text=True)
print(proc.tie_to_me(c), c.pid, c.stdout.readline().strip(), flush=True)
time.sleep(30)
"""


def _alive(pid: str) -> bool:
    out = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, check=False
    ).stdout
    return f'"{pid}"'.encode() in out


@pytest.mark.skipif(sys.platform != "win32", reason="Windows のジョブを使う")
def test_children_die_with_the_parent():
    """画面のサーバーだけが落ちても、Claude が残らない（残ると、「再開」で二重に動く）。"""
    parent = subprocess.Popen([sys.executable, "-c", PARENT], stdout=subprocess.PIPE, text=True)
    tied, child, grandchild = parent.stdout.readline().split()
    assert tied == "True" and _alive(child) and _alive(grandchild)
    parent.kill()  # 子を止める間を与えない
    parent.wait()
    deadline = time.monotonic() + 10
    while (_alive(child) or _alive(grandchild)) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(child) and not _alive(grandchild)


def test_tie_failure_does_not_stop_the_launch():
    class Broken:
        pid = 1
        _handle = 0  # 無効

    assert proc.tie_to_me(Broken()) is False


def test_every_launch_is_tied(tmp_path, monkeypatch):
    """見張りの Claude 2種類・案づくりの Claude・取り込みの、どれも入れ忘れない。"""
    tied: list = []

    class Fake:
        pid = 1

        def __init__(self, *a, **k):
            pass

        def poll(self):
            return None

    plan = Path(watch.__file__).resolve().parent.parent / "output" / "pdf" / "本" / "articles.json"
    for mod in (watch, start, web):
        monkeypatch.setattr(mod.subprocess, "Popen", Fake)
        monkeypatch.setattr(mod, "tie_to_me", lambda p, mod=mod: tied.append(mod.__name__) or True)
    monkeypatch.setattr(watch, "open_log", lambda log: (tmp_path / "log").open("w", encoding="utf-8"))
    watch.launch_claude(plan, 1)
    watch.launch_change_review(plan, 1)
    pdf = tmp_path / "output" / "pdf" / "本" / "本.pdf"
    pdf.parent.mkdir(parents=True)
    start.start_planning(pdf)
    monkeypatch.setattr(web, "_runner", None)
    monkeypatch.setattr(web.cloudrun, "enabled", lambda: False)
    monkeypatch.setattr(web.start, "has_inbox_work", lambda: True)
    monkeypatch.setattr(web.start, "ROOT", tmp_path)
    web.start_import()
    assert tied == ["watch", "watch", "start", "web"]
