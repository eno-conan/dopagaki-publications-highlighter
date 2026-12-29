"""watch（Claude を起動する見張り）のテスト。Claude は起動しない。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import start
import watch


def test_prompt_points_to_the_book_and_issues():
    root = Path(__file__).resolve().parents[2]
    plan = root / "output" / "本" / "articles.json"
    text = watch.build_prompt(plan, 20, 21, root)
    assert "output/本/articles.json" in text and "#20" in text
    assert "pipeline.py --plan ../output/本/articles.json --issue 21" in text


def test_claude_is_started_with_limited_permissions():
    cmd = watch.claude_command("p")
    assert cmd[:3] == ["claude", "-p", "p"]
    assert "acceptEdits" in cmd and "--dangerously-skip-permissions" not in cmd
    tools = cmd[cmd.index("--allowedTools") + 1 :]
    assert "Bash(uv run python *)" in tools and "Bash(gh issue *)" in tools
    assert not any(t in ("Bash", "Bash(*)") for t in tools)  # 任意のコマンドは許さない


def test_claude_is_not_started_when_answers_are_not_ready(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(watch.read_answers, "main", lambda argv: 3)
    started = []
    monkeypatch.setattr(watch.subprocess, "run", lambda *a, **k: started.append(a))
    assert watch.main(["--plan", str(tmp_path / "articles.json"), "--issue", "1"]) == 3
    assert started == []


def test_prompt_forbids_editing_the_tool_itself(tmp_path):
    """無人の Claude が app/ を書き換えると、開発モードの画面サーバーが立て直され、作業ごと止まる。"""
    assert "ツールの本体（`app/`" in watch.STEPS


def test_the_work_prompt_hands_a_split_request_in_the_note_back_to_the_person():
    assert "--await-split" in watch.PROMPT
    assert "--await-split" not in watch.STEPS  # 分け方の確認の続きの手順には、入れない


@pytest.mark.parametrize("tools", [watch.ALLOWED_TOOLS, start.PLAN_TOOLS], ids=["watch", "start"])
def test_unattended_claude_cannot_call_gh_api_directly(tools):
    """無人の Claude に `gh api` を直接許さない（リポジトリのどこにでも書けてしまう）。Issue の操作は `gh issue`。"""
    assert not [t for t in tools if t.startswith("Bash(gh api") or t in ("Bash", "Bash(gh *)")]


def test_unattended_claude_can_list_labels():
    """サマリー Issue のラベルは `gh label list` から選ぶ（docs/workflow.md）。許可に無いと、そこで作業ごと終わる。"""
    assert "Bash(gh label list*)" in watch.ALLOWED_TOOLS


@pytest.mark.parametrize(
    ("launch", "name"), [("launch_claude", "claude-run"), ("launch_change_review", "claude-change")]
)
def test_restart_keeps_the_previous_log(monkeypatch, tmp_path, launch, name):
    """起動し直しても、落ちた回の経過を消さない。今の回は、いつもの名前に残る。"""
    monkeypatch.setattr(watch, "build_prompt", lambda *a: "p")
    monkeypatch.setattr(watch, "build_change_prompt", lambda *a: "p")
    runs = iter(["1回目", "2回目", "3回目"])
    monkeypatch.setattr(watch.subprocess, "Popen", lambda cmd, stdout, **k: stdout.write(next(runs)))
    for _ in range(3):  # 同じ秒のうちに続けて起動しても、上書きしない
        getattr(watch, launch)(tmp_path / "articles.json", 1)
    assert (tmp_path / f"{name}.log").read_text(encoding="utf-8") == "3回目"
    kept = [p.read_text(encoding="utf-8") for p in tmp_path.glob(f"{name}-*.log")]
    assert sorted(kept) == ["1回目", "2回目"]


def test_launch_goes_on_when_the_previous_log_cannot_be_moved(monkeypatch, tmp_path):
    """Windows では、ほかで開いているファイルの名前を変えられない。それで作業を止めない。"""
    monkeypatch.setattr(watch, "build_prompt", lambda *a: "p")
    monkeypatch.setattr(watch.subprocess, "Popen", lambda cmd, stdout, **k: "起動した")
    (tmp_path / "claude-run.log").write_text("前の回", encoding="utf-8")

    def refuse(self, target):
        raise PermissionError

    monkeypatch.setattr(Path, "rename", refuse)
    assert watch.launch_claude(tmp_path / "articles.json", 1) == "起動した"


@pytest.mark.parametrize("name", ["claude-run", "claude-change"])
def test_kept_logs_are_not_committed(name):
    """経過には資料の本文が入る。退避した名前も、Git に入れない。"""
    root = Path(__file__).resolve().parents[2]
    path = f"output/pdf/本/{name}-20260101-000000.log"
    assert subprocess.run(["git", "check-ignore", "-q", path], cwd=root, check=False).returncode == 0
