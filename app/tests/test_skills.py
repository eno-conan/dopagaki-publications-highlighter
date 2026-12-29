"""このリポジトリのスキル（.claude/skills/）が、古くなる・隠れるのに気づくための検査。

決まりは docs/scripts.md の「スキル一覧」。中身が効いているかは、ここでは分からない（eval/skills/ の有無比較で見る）。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / ".claude" / "skills"
PERSONAL = Path.home() / ".claude" / "skills"
NAMES = sorted(p.name for p in SKILLS.iterdir() if (p / "SKILL.md").is_file())

# 個人用にも同じ中身で置いてよいスキル（食い違ったら落ちる）
SHARED_WITH_PERSONAL = {"fixing-accessibility"}

# 書き方の例や、実行すると作られるファイル。リポジトリには無くてよい
EXAMPLE_FILES = {"0001-slug.md", "0002-slug.md", "GLOSSARY-MAP.md", "scenes.json"}


def skill_text(name: str) -> str:
    return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


def frontmatter(text: str) -> dict[str, str]:
    """先頭の --- の間を読む。字下げした続きの行は、直前の項目に足す（`description: |` のため）。"""
    fields: dict[str, str] = {}
    key = ""
    for line in text.split("---", 2)[1].splitlines():
        if line.startswith((" ", "\t")) and key:
            fields[key] = f"{fields[key]} {line.strip()}".strip()
        elif ":" in line:
            key, value = line.split(":", 1)
            fields[key] = "" if value.strip() in ("|", ">") else value.strip()
    return fields


def test_table_matches_folders():
    doc = (ROOT / "docs" / "scripts.md").read_text(encoding="utf-8")
    section = doc.split("## スキル一覧", 1)[1].split("\n## ", 1)[0]
    assert sorted(re.findall(r"^\| `([\w-]+)` \|", section, re.M)) == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_frontmatter(name):
    fields = frontmatter(skill_text(name))
    assert fields["name"] == name
    assert 0 < len(fields["description"]) <= 1024


@pytest.mark.parametrize("name", NAMES)
def test_skill_length(name):
    assert len(skill_text(name).splitlines()) < 500


@pytest.fixture(scope="module")
def repo_files() -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return ["/" + path for path in listed.split("\0") if path and (ROOT / path).is_file()]


@pytest.mark.parametrize("name", NAMES)
def test_referenced_files_exist(name, repo_files):
    quoted = re.findall(r"`([\w./-]+\.(?:py|md|json|tf|yml|html|sh))`", skill_text(name))
    missing = [
        ref
        for ref in quoted
        if ref.rsplit("/", 1)[-1] not in EXAMPLE_FILES
        and not any(path.endswith("/" + ref.removeprefix("./")) for path in repo_files)
        and not (SKILLS / name / ref).is_file()
    ]
    assert missing == []


@pytest.mark.parametrize("name", NAMES)
def test_no_shadowing_by_personal_skill(name):
    """同じ名前では個人用が優先され、リポジトリのスキルが読まれなくなる。個人用が無い環境（CI）では飛ばす。"""
    personal = PERSONAL / name / "SKILL.md"
    if not personal.is_file():
        pytest.skip("同じ名前の個人用スキルは無い")
    assert name in SHARED_WITH_PERSONAL, f"個人用の {name} に隠れる。別の名前にする"
    assert personal.read_text(encoding="utf-8") == skill_text(name), "個人用と中身が食い違っている"
