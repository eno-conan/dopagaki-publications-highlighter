"""E2E が落ちたときの保存（tests/failure_dump.py）"""

import os
import subprocess
import sys
from pathlib import Path

from tests import failure_dump

APP = Path(__file__).resolve().parents[1]


class FakePage:
    url = "http://127.0.0.1:1/"

    def screenshot(self, path, full_page):
        Path(path).write_bytes(b"png")

    def content(self):
        return "<p>画面</p>"


class ClosedPage(FakePage):
    def screenshot(self, path, full_page):
        raise RuntimeError("ページは閉じています")


def test_saves_the_screen_and_the_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw1")
    folder = failure_dump.save(FakePage(), "tests/test_e2e.py::test_x[1-3]", "assert 174 == 176", tmp_path)

    assert folder.parent == tmp_path
    assert (folder / "screen.png").read_bytes() == b"png"
    assert (folder / "page.html").read_text(encoding="utf-8") == "<p>画面</p>"
    info = (folder / "info.txt").read_text(encoding="utf-8")
    for part in ("tests/test_e2e.py::test_x[1-3]", "gw1", FakePage.url, "assert 174 == 176"):
        assert part in info


def test_what_can_be_saved_is_saved_even_if_the_screenshot_fails(tmp_path):
    folder = failure_dump.save(ClosedPage(), "t::x", "boom", tmp_path)
    assert (folder / "page.html").exists()
    assert "ページは閉じています" in (folder / "info.txt").read_text(encoding="utf-8")


def test_long_names_that_differ_only_at_the_end_get_different_folders(tmp_path):
    a = failure_dump.save(FakePage(), "t::" + "x" * 300 + "1", "", tmp_path)
    b = failure_dump.save(FakePage(), "t::" + "x" * 300 + "2", "", tmp_path)
    assert a != b and len(a.name) < 120


def test_a_failing_e2e_test_leaves_a_folder_through_the_conftest_hook(tmp_path):
    (tmp_path / "test_s.py").write_text(
        "import pytest\n"
        "from tests.test_failure_dump import FakePage\n"
        "@pytest.fixture\n"
        "def e2e(): yield None, 'base', FakePage()\n"
        "def test_ng(e2e): assert 1 == 2\n"
        "def test_ok(e2e): pass\n",
        encoding="utf-8",
    )
    out = tmp_path / "dump"
    env = {**os.environ, "PYTHONPATH": str(APP), failure_dump.ENV_DIR: str(out)}
    subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "tests.conftest", "test_s.py"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        check=False,
    )
    [folder] = out.iterdir()
    assert "test_ng" in folder.name and (folder / "screen.png").exists()
