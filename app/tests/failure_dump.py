"""E2E が落ちた瞬間の画面を残す（後から再現できないことがある）。呼ぶのは conftest.py のフック。"""

import hashlib
import os
import re
from datetime import datetime
from pathlib import Path

ENV_DIR = "DOPAGAKI_E2E_DUMP_DIR"
DEFAULT_DIR = Path(__file__).resolve().parents[2] / "work-dev" / "e2e-failures"


def root() -> Path:
    return Path(os.environ.get(ENV_DIR) or DEFAULT_DIR)


def save(page, nodeid: str, message: str, base: Path) -> Path:
    """画面の画像・HTML・失敗の内容を残す。取れないものがあっても、取れるものは残し、例外は出さない"""
    digest = hashlib.sha1(nodeid.encode()).hexdigest()[:8]
    name = re.sub(r"[^\w.-]+", "_", nodeid.split("::")[-1])[:80]
    folder = base / f"{datetime.now():%Y%m%d-%H%M%S}_{name}_{digest}"
    folder.mkdir(parents=True, exist_ok=True)
    info = [f"test: {nodeid}", f"worker: {os.environ.get('PYTEST_XDIST_WORKER', 'なし')}"]
    for label, take in (
        ("url", lambda: info.append(f"url: {page.url}")),
        ("screen.png", lambda: page.screenshot(path=folder / "screen.png", full_page=True)),
        ("page.html", lambda: (folder / "page.html").write_text(page.content(), encoding="utf-8")),
    ):
        try:
            take()
        except Exception as e:  # noqa: BLE001  保存の失敗で、元の失敗を隠さない
            info.append(f"{label} は保存できない: {e}")
    (folder / "info.txt").write_text("\n".join([*info, "", message]), encoding="utf-8")
    return folder
