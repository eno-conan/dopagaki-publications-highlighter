"""core/ の import 禁止の一覧（core/ruff.toml）に、漏れが無いことを確かめる。"""

import tomllib
from pathlib import Path

APP = Path(__file__).resolve().parent.parent


def test_core_bans_every_upper_module():
    config = tomllib.loads((APP / "core/ruff.toml").read_text(encoding="utf-8"))
    banned = set(config["lint"]["flake8-tidy-imports"]["banned-api"])
    assert banned == {p.stem for p in APP.glob("*.py")} | {"ingest", "ui"}
