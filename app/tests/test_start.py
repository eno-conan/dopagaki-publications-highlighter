"""start（ダブルクリックの入口）のテスト。Claude も gh も起動しない。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import start


def make_plan(output: Path, name: str, approved: list[str] | None) -> Path:
    plan = output / "pdf" / name / "articles.json"
    plan.parent.mkdir(parents=True)
    data: dict = {"pdf": f"{name}.pdf", "articles": []}
    if approved is not None:
        data["split"] = {"unit": "book", "approved": approved}
    plan.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return plan


def test_inbox_pdfs_ignores_other_files(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"x")
    (tmp_path / ".gitkeep").write_bytes(b"")
    (tmp_path / "メモ.txt").write_text("x", encoding="utf-8")
    assert [p.name for p in start.inbox_pdfs(tmp_path)] == ["a.pdf"]


def test_move_to_output_moves_into_pdf_named_folder_and_never_overwrites(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    inbox.mkdir()
    pdf = inbox / "サンプルの本.pdf"
    pdf.write_bytes(b"abc")
    dest = start.move_to_output(pdf, output)
    assert (
        dest == output / "pdf" / "サンプルの本" / "サンプルの本.pdf"
        and dest.read_bytes() == b"abc"
        and not pdf.exists()
    )
    pdf.write_bytes(b"new")
    with pytest.raises(ValueError, match="上書きしません"):
        start.move_to_output(pdf, output)
    assert pdf.read_bytes() == b"new"  # 失敗したら、inbox の PDF はそのまま


def test_pending_books_are_open_issues_not_yet_applied(tmp_path):
    waiting = make_plan(tmp_path, "待ち", [])  # 承認が空 = まだ反映していない
    make_plan(tmp_path, "反映済み", ["p1-9"])
    make_plan(tmp_path, "Issueなし", [])
    make_plan(tmp_path, "split無し", None)
    issues = {"待ち": 20, "反映済み": 21, "split無し": 22, "計画なし": 23}
    assert start.pending_books(issues, tmp_path) == [
        (tmp_path / "pdf" / "split無し" / "articles.json", 22),
        (waiting, 20),
    ]  # 名前順


def test_plan_command_is_limited_and_names_the_issue_after_the_folder():
    cmd = start.plan_command("本")
    assert cmd[:2] == ["claude", "-p"] and "output/pdf/本/本.pdf" in cmd[2] and "取り込み確認: 本" in cmd[2]
    tools = cmd[cmd.index("--allowedTools") + 1 :]
    assert "Bash(uv run python *)" in tools and not any(t in ("Bash", "Bash(*)") for t in tools)


def test_watch_command_quotes_paths_with_japanese_and_spaces():
    text = start.watch_command(Path("C:/a b/要件/articles.json"), 20)
    assert 'watch.py --plan "C:' in text and "--issue 20" in text and text.endswith("& pause")


def test_clean_scratch_removes_only_the_book_folder_inside_work_reading(tmp_path, monkeypatch):
    work = tmp_path / "work-reading"
    (work / "号" / "sub").mkdir(parents=True)
    (work / "号" / "sub" / "p1.txt").write_text("x", encoding="utf-8")
    (work / "別の号").mkdir()
    monkeypatch.setattr(start, "WORK", work)
    assert start.clean_scratch("号") and not (work / "号").exists()
    assert (work / "別の号").is_dir()  # ほかの本・号の一時フォルダは残す
    assert not start.clean_scratch("号")  # もう無い
    assert (
        not start.clean_scratch("") and not start.clean_scratch("..") and work.is_dir()
    )  # work-reading/ そのものや外は消さない


def test_prompts_point_to_the_per_book_scratch_folder(tmp_path):
    import watch

    plan = tmp_path / "output" / "pdf" / "号" / "articles.json"
    plan.parent.mkdir(parents=True)
    assert "`work-reading/号/`" in watch.build_prompt(plan, 5, 5, tmp_path)
    assert "`work-reading/号/`" in watch.build_change_prompt(plan, 5, 5, tmp_path)
    assert "`work-reading/本/`" in start.PLAN_PROMPT.format(stem="本", kind="pdf")


def test_move_file_across_mounts_copies_only_the_content(tmp_path, monkeypatch):
    """GCS のマウントをまたぐ移動は、属性（copystat）を写さない。写そうとすると Operation not permitted で失敗する。"""
    import errno
    import os

    src, dst = tmp_path / "a.pdf", tmp_path / "b.pdf"
    src.write_bytes(b"%PDF-x")

    def no_rename(a, b):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    def no_stat_copy(*a, **k):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(os, "rename", no_rename)
    monkeypatch.setattr(start.shutil, "copystat", no_stat_copy)
    monkeypatch.setattr(start.shutil, "copymode", no_stat_copy)
    start.move_file(src, dst)
    assert dst.read_bytes() == b"%PDF-x" and not src.exists()


def test_move_to_output_uses_move_file(tmp_path, monkeypatch):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    inbox.mkdir()
    pdf = inbox / "本.pdf"
    pdf.write_bytes(b"%PDF-x")
    dest = start.move_to_output(pdf, output)
    assert dest == output / "pdf" / "本" / "本.pdf" and dest.read_bytes() == b"%PDF-x" and not pdf.exists()


class FakeClaude:
    """案づくりの Claude の代わり。`ticks` 回 poll されると終わる。"""

    def __init__(self, stem, ticks, live, log):
        self.stem, self.ticks, self.live, self.returncode = stem, ticks, live, None
        live.add(stem)
        log.append((stem, len(live)))  # (起動した資料, そのとき動いている数)

    def poll(self):
        if self.returncode is None:
            self.ticks -= 1
            if self.ticks < 0:
                self.end(0)
        return self.returncode

    def end(self, code):
        self.returncode = code
        self.live.discard(self.stem)


@pytest.fixture
def dispatch(tmp_path, monkeypatch):
    """inbox と output は本物のファイル。Claude だけを偽物にする。"""
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    inbox.mkdir()
    real_move, real_list = start.move_to_output, start.inbox_pdfs
    env = {"inbox": inbox, "started": [], "killed": [], "live": set(), "ticks": {}, "on_wait": []}
    monkeypatch.delenv("DOPAGAKI_PARALLEL", raising=False)
    monkeypatch.setattr(start.repo_guard, "require_private", lambda allow: None)
    monkeypatch.setattr(start.repo_guard, "is_remote", lambda: False)
    monkeypatch.setattr(start, "convert_web_pages", lambda: None)
    monkeypatch.setattr(start, "inbox_pdfs", lambda: real_list(inbox))
    monkeypatch.setattr(start, "OUTPUT", output)
    monkeypatch.setattr(start, "move_to_output", lambda pdf: real_move(pdf, output))
    monkeypatch.setattr(start, "plan_command", lambda stem, kind="pdf": ["claude", stem])
    monkeypatch.setattr(start.usage, "record", lambda *a, **k: None)
    monkeypatch.setattr(start.usage, "result_text", lambda log: "ok")

    def popen(cmd, **kwargs):
        return FakeClaude(cmd[1], env["ticks"].get(cmd[1], 3), env["live"], env["started"])

    def kill(proc):
        env["killed"].append(proc.stem)
        proc.end(1)

    def wait(seconds):
        assert len(env["started"]) < 20, "終わらない繰り返し"
        if env["on_wait"]:
            env["on_wait"].pop(0)()

    def no_real_claude(*a, **k):
        raise AssertionError("本物の claude を起動しようとした")

    monkeypatch.setattr(start.subprocess, "run", no_real_claude)
    monkeypatch.setattr(start.subprocess, "Popen", popen)
    monkeypatch.setattr(start, "kill_tree", kill, raising=False)
    monkeypatch.setattr(start.time, "sleep", wait)

    def put(*stems):
        for stem in stems:
            (inbox / f"{stem}.pdf").write_bytes(b"%PDF-x")

    env["put"] = put
    env["folder"] = lambda stem: output / "pdf" / stem
    return env


def test_main_plans_two_books_at_once_and_queues_the_third(dispatch):
    dispatch["put"]("a", "b", "c")
    dispatch["ticks"]["b"] = 6  # c は、a が空けた枠で、b と並んで動く
    assert start.main(["--no-watch"]) == 0
    assert dispatch["started"] == [("a", 1), ("b", 2), ("c", 2)]


def test_main_keeps_importing_pdfs_that_arrive_while_it_runs(dispatch):
    """処理している間に届いた PDF も、空いた枠で続けて処理する（取りこぼさない）。"""
    dispatch["put"]("a")
    dispatch["on_wait"].append(lambda: dispatch["put"]("b"))
    assert start.main(["--no-watch"]) == 0
    assert dispatch["started"] == [("a", 1), ("b", 2)]


def test_a_stop_mark_kills_only_that_book(dispatch):
    dispatch["put"]("a", "b")
    mark = dispatch["folder"]("a") / "claude-stopped.json"
    dispatch["on_wait"].append(lambda: mark.write_text('{"stage": "plan"}', encoding="utf-8"))
    assert start.main(["--no-watch"]) == 0
    assert dispatch["killed"] == ["a"]


def test_a_book_whose_pdf_was_taken_back_is_killed(dispatch):
    """中断の直後に「再開」されると、PDF は作業フォルダから inbox に戻る。古い Claude は止めて、作り直す。"""
    dispatch["put"]("a")
    dispatch["ticks"]["a"] = 5
    pdf = dispatch["folder"]("a") / "a.pdf"
    dispatch["on_wait"].append(lambda: pdf.rename(dispatch["inbox"] / "a.pdf"))
    assert start.main(["--no-watch"]) == 0
    assert dispatch["killed"] == ["a"]
    assert [s for s, _ in dispatch["started"]] == ["a", "a"] and pdf.is_file()


def test_one_unmovable_pdf_does_not_stop_the_others(dispatch):
    dispatch["put"]("a", "b")
    dispatch["folder"]("a").mkdir(parents=True)
    (dispatch["folder"]("a") / "a.pdf").write_bytes(b"old")  # 同じ名前がある（上書きしない）
    assert start.main(["--no-watch"]) == 1
    assert dispatch["started"] == [("b", 1)]
    assert (dispatch["inbox"] / "a.pdf").exists()


def test_the_planning_mark_exists_only_while_claude_runs(dispatch):
    """画面が「順番待ち」を出すための印。前の回に残ったものは、始めに消す。"""
    stale = dispatch["folder"]("old") / "claude-planning"
    stale.parent.mkdir(parents=True)
    stale.touch()
    dispatch["put"]("a")
    seen = []
    mark = dispatch["folder"]("a") / "claude-planning"
    dispatch["on_wait"].append(lambda: seen.append((mark.exists(), stale.exists())))
    assert start.main(["--no-watch"]) == 0
    assert seen == [(True, False)] and not mark.exists()


def test_the_pending_mark_stays_when_claude_ends_without_an_issue(dispatch):
    """Issue を作れずに終わったことを、取り込みが終わったあとも分かるようにする。消すのは ask_issue.py だけ。"""
    dispatch["put"]("a")
    assert start.main(["--no-watch"]) == 0
    assert (dispatch["folder"]("a") / "claude-plan-pending").exists()


def test_a_pdf_cancelled_just_before_it_is_taken_is_not_an_error(dispatch, monkeypatch):
    (dispatch["inbox"] / "a.pdf").write_bytes(b"%PDF")
    move = start.move_to_output

    def cancelled_first(pdf):
        pdf.unlink()  # 一覧を取ったあと、移す前に、画面で「取りやめる」
        return move(pdf)

    monkeypatch.setattr(start, "move_to_output", cancelled_first)
    assert start.plan_inbox()
    assert dispatch["started"] == [] and not (start.OUTPUT / "pdf" / "a").exists()
