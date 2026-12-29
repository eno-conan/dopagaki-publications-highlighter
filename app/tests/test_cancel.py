"""回答待ちの本の取りやめ（「取りやめる」）のテスト。gh も Claude も起動しない。"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import monitor
import web
from core import issue_io

NAME = "本"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """回答待ちの本（Issue #7 が開いている）と、inbox に残っている PDF。Issue を閉じた呼び出しを記録する。"""
    output, inbox = tmp_path / "output", tmp_path / "inbox"
    folder = output / "pdf" / NAME
    folder.mkdir(parents=True)
    (folder / f"{NAME}.pdf").write_bytes(b"%PDF-")
    (folder / "articles.json").write_text(json.dumps({"split": {"approved": []}, "articles": []}), "utf-8")
    inbox.mkdir()
    (inbox / f"{NAME}.pdf").write_bytes(b"%PDF-")
    closed: list[tuple] = []
    monkeypatch.setattr(web, "issue_number", lambda name: 7)
    monkeypatch.setattr(issue_io, "close_issue", lambda n, comment, reason=None: closed.append((n, comment, reason)))
    monkeypatch.setattr(web, "CANCELLED", tmp_path / "cancelled")
    info = {"working": [], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    monkeypatch.delenv("DOPAGAKI_REMOTE", raising=False)
    return {"output": output, "inbox": inbox, "folder": folder, "closed": closed, "info": info, "tmp": tmp_path}


def test_on_the_cloud_the_issue_is_closed_as_not_planned_and_everything_stored_is_deleted(env, monkeypatch):
    monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
    monkeypatch.setenv("GH_REPO", "me/private-repo")  # クラウドは、書き込み先を明示しないと止まる（repo_guard）
    result = web.cancel_book(NAME, env["output"], env["inbox"])
    assert result["ok"] and "削除しました" in result["message"]
    assert len(env["closed"]) == 1
    number, comment, reason = env["closed"][0]
    assert number == 7 and reason == "not planned"  # 完了ではなく、実施しない、として閉じる
    assert "作成なし" in comment and comment.startswith("<!-- cancelled -->")  # 人の補足として読まれない印
    assert not env["folder"].exists() and not (env["inbox"] / f"{NAME}.pdf").exists()


def test_locally_the_work_folder_is_moved_not_deleted(env):
    """ローカルは、元の PDF が作業フォルダにしか無いことがある。消さずに、work-reading/cancelled/ へ移す。"""
    result = web.cancel_book(NAME, env["output"], env["inbox"])
    assert "退避" in result["message"] and len(env["closed"]) == 1
    assert not env["folder"].exists()
    [moved] = list((env["tmp"] / "cancelled").iterdir())
    assert moved.name.startswith(NAME) and (moved / f"{NAME}.pdf").read_bytes() == b"%PDF-"  # 元の PDF が残る


@pytest.mark.parametrize("remote", [True, False])
def test_nothing_is_deleted_when_the_issue_cannot_be_closed(env, monkeypatch, remote):
    if remote:
        monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
        monkeypatch.setenv("GH_REPO", "me/private-repo")

    def fail(*args, **kwargs):
        raise ValueError("gh が失敗しました")

    monkeypatch.setattr(issue_io, "close_issue", fail)
    with pytest.raises(ValueError, match="gh"):
        web.cancel_book(NAME, env["output"], env["inbox"])
    assert env["folder"].exists() and (env["inbox"] / f"{NAME}.pdf").exists()  # Issue を閉じられなければ、何も消さない


def test_a_missing_issue_stops_before_anything_happens(env, monkeypatch):
    def none(name):
        raise ValueError("質問の Issue が見つかりません")

    monkeypatch.setattr(web, "issue_number", none)
    with pytest.raises(ValueError, match="Issue"):
        web.cancel_book(NAME, env["output"], env["inbox"])
    assert env["folder"].exists() and env["closed"] == []


def test_a_book_that_is_working_or_already_approved_cannot_be_cancelled(env):
    env["info"]["working"] = [NAME]
    with pytest.raises(ValueError, match="中断"):
        web.cancel_book(NAME, env["output"], env["inbox"])
    env["info"]["working"] = []
    (env["folder"] / "articles.json").write_text(json.dumps({"split": {"approved": ["p1-9"]}}), "utf-8")
    with pytest.raises(ValueError, match="中断しているとき"):
        web.cancel_book(NAME, env["output"], env["inbox"])
    assert env["folder"].exists() and env["closed"] == []


def start_work(env, *, stopped: bool):
    """回答を確定して、作業が始まったあとの本（重要箇所を選んでいる途中）。stopped=True は、「中断」の印がある。"""
    articles = [{"id": "p1-9", "target": True}, {"id": "p10-19", "target": True}]
    plan = {"split": {"approved": ["p1-9", "p10-19"]}, "articles": articles}
    (env["folder"] / "articles.json").write_text(json.dumps(plan), "utf-8")
    (env["folder"] / "highlights").mkdir()
    (env["folder"] / "highlights" / "p1-9.json").write_text("{}", "utf-8")
    if stopped:
        monitor.mark_stopped(env["folder"], "work")


@pytest.mark.parametrize("stopped", [True, False])
def test_an_interrupted_book_can_be_cancelled_and_the_issue_is_closed(env, stopped):
    """「中断」している本（印がある・Claude が動いていないのに途中）は、取りやめられる。"""
    start_work(env, stopped=stopped)
    result = web.cancel_book(NAME, env["output"], env["inbox"])
    assert result["ok"] and "Issue #7" in result["message"]
    assert [(n, r) for n, _, r in env["closed"]] == [(7, "not planned")]
    assert not env["folder"].exists()


def test_a_book_that_is_working_cannot_be_cancelled_even_if_it_was_stopped_before(env):
    start_work(env, stopped=True)
    env["info"]["working"] = [NAME]  # 再開して、動いている
    with pytest.raises(ValueError, match="中断"):
        web.cancel_book(NAME, env["output"], env["inbox"])
    assert env["closed"] == []


def test_stopping_the_plan_is_cancelable_even_without_an_issue(env, monkeypatch):
    """章の分け方の案づくりを中断した資料は、質問の Issue がまだ無い。閉じるものが無くても、取りやめられる。"""
    (env["folder"] / "articles.json").unlink()
    monitor.mark_stopped(env["folder"], "plan")

    def none(name):
        raise web.IssueGone("質問の Issue が見つかりません")

    monkeypatch.setattr(web, "issue_number", none)
    result = web.cancel_book(NAME, env["output"], env["inbox"])
    assert result["ok"] and "Issue" not in result["message"] and env["closed"] == []
    assert not env["folder"].exists()


def test_the_status_offers_cancel_for_an_interrupted_book(env, monkeypatch):
    (env["inbox"] / f"{NAME}.pdf").unlink()
    start_work(env, stopped=True)
    monkeypatch.setattr(web, "issues_info", lambda: ({NAME: 7}, "https://example.test/r"))
    [book] = web.status_payload(env["output"], env["inbox"])["books"]
    assert book["label"] == "中断" and book["cancelable"] is True
    assert "Issue #7" in book["cancel_note"]
    env["info"]["working"] = [NAME]
    [book] = web.status_payload(env["output"], env["inbox"])["books"]
    assert not book.get("cancelable")  # 動いているものには、出さない


def test_the_name_cannot_point_outside_the_output_folder(env):
    for bad in ("..", "a/b", ""):
        with pytest.raises(ValueError):
            web.cancel_book(bad, env["output"], env["inbox"])
    with pytest.raises(ValueError, match="見つかりません"):
        web.cancel_book("無い本", env["output"], env["inbox"])


def test_the_status_offers_cancel_only_while_waiting_for_answers(env, monkeypatch):
    (env["inbox"] / f"{NAME}.pdf").unlink()  # 取り込みのあと、PDF は inbox から作業フォルダへ移っている
    monkeypatch.setattr(web, "issues_info", lambda: ({NAME: 7}, "https://example.test/r"))
    [book] = web.status_payload(env["output"], env["inbox"])["books"]
    assert book["label"] == "回答待ち" and book["cancelable"] is True and "退避" in book["cancel_note"]
    monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
    [book] = web.status_payload(env["output"], env["inbox"])["books"]
    assert "削除します" in book["cancel_note"]
    env["info"]["working"] = [NAME]
    [book] = web.status_payload(env["output"], env["inbox"])["books"]
    assert "cancelable" not in book  # 動いているものには、出さない


def test_close_issue_passes_the_reason_to_gh(monkeypatch):
    calls: list[list[str]] = []
    monkeypatch.setattr(issue_io, "_gh", lambda args, stdin=None: calls.append(args) or "")
    issue_io.close_issue(3, "コメント")
    issue_io.close_issue(3, "コメント", reason="not planned")
    assert "--reason" not in calls[0]
    assert calls[1][-2:] == ["--reason", "not planned"]


# ---- 実際にサーバーを立てて ----


def test_the_endpoint_needs_the_token_and_calls_cancel_book(env, monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(web, "cancel_book", lambda name: seen.append(name) or {"ok": True, "message": "済"})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(web, "ALLOWED_HOSTS", {f"127.0.0.1:{port}"})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:

        def post(token: str):
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/cancel",
                data=json.dumps({"name": NAME}).encode(),
                headers={"X-Token": token, "Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code

        assert post("wrong") == 403 and seen == []
        assert post(web.TOKEN) == 200 and seen == [NAME]
    finally:
        srv.shutdown()
        srv.server_close()


# --------------------------------------------------------------------------- 取り込み待ち（Issue も作業フォルダも無い）


@pytest.fixture
def pending(tmp_path, monkeypatch):
    output, inbox = tmp_path / "output", tmp_path / "inbox"
    output.mkdir()
    inbox.mkdir()
    (inbox / "a.pdf").write_bytes(b"%PDF-")
    web.web_to_pdf.write_request(inbox, "u", "https://example.com/u")
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    monkeypatch.setattr(web, "import_running", lambda: False)
    monkeypatch.setattr(web, "CANCELLED", tmp_path / "cancelled")
    monkeypatch.delenv("DOPAGAKI_REMOTE", raising=False)
    return {"output": output, "inbox": inbox, "tmp": tmp_path}


def test_pending_items_are_cancelable_in_status(pending):
    books = web.status_payload(pending["output"], pending["inbox"])["books"]
    assert {b["name"]: (b["cancelable"], b["cancel_label"]) for b in books} == {
        "a": (True, "取りやめる"),
        "u": (True, "取りやめる"),
    }


def test_locally_a_pending_pdf_is_moved_not_deleted(pending):
    result = web.cancel_pending("a", pending["output"], pending["inbox"])
    assert result["ok"]
    assert not (pending["inbox"] / "a.pdf").exists()
    assert len(list((pending["tmp"] / "cancelled").glob("a-*/a.pdf"))) == 1  # 元の PDF は残る


def test_on_the_cloud_a_pending_pdf_is_deleted(pending, monkeypatch):
    monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
    web.cancel_pending("a", pending["output"], pending["inbox"])
    assert not (pending["inbox"] / "a.pdf").exists()
    assert not (pending["tmp"] / "cancelled").exists()


def test_a_pending_url_mark_is_removed(pending):
    web.cancel_pending("u", pending["output"], pending["inbox"])
    assert not web.web_to_pdf.request_path(pending["inbox"], "u").exists()
    assert (pending["inbox"] / "a.pdf").exists()  # ほかの取り込み待ちには触らない


@pytest.mark.parametrize("why", ["folder", "issue", "missing"])
def test_pending_is_refused_when_it_would_leave_things_inconsistent(pending, monkeypatch, why):
    name = "a"
    if why == "folder":
        (pending["output"] / "pdf" / "a").mkdir(parents=True)
        (pending["output"] / "pdf" / "a" / "a.pdf").write_bytes(b"%PDF-")
    elif why == "issue":
        monkeypatch.setattr(web, "issues_info", lambda: ({"a": 3}, ""))
    else:
        name = "zzz"
    with pytest.raises(ValueError):
        web.cancel_pending(name, pending["output"], pending["inbox"])
    assert (pending["inbox"] / "a.pdf").exists()


def test_pending_items_can_be_cancelled_while_an_import_runs(pending, monkeypatch):
    """順番待ちの資料は、まだ誰も触っていないので、ほかの取り込みが動いていても取りやめられる。"""
    monkeypatch.setattr(web, "import_running", lambda: True)
    assert web.cancel_pending("a", pending["output"], pending["inbox"])["ok"]
    assert web.cancel_pending("u", pending["output"], pending["inbox"])["ok"]
    assert not web.status_payload(pending["output"], pending["inbox"])["books"]


def test_a_converted_url_waiting_for_its_turn_can_be_cancelled(pending):
    """URL は、PDF にした時点で作業フォルダ（出どころの記録だけ）ができる。それは「始まった」ではない。"""
    folder = pending["output"] / "url" / "v"
    folder.mkdir(parents=True)
    (folder / "source.json").write_text('{"url": "https://example.com/v"}', encoding="utf-8")
    (pending["inbox"] / "v.pdf").write_bytes(b"%PDF-")
    assert web.cancel_pending("v", pending["output"], pending["inbox"])["ok"]
    assert not folder.exists()  # 残すと、同じ名前で送り直せない


def test_a_pdf_taken_just_before_cancelling_says_what_to_do(pending, monkeypatch):
    def taken(*args):
        raise FileNotFoundError

    monkeypatch.setattr(web.shutil, "move", taken)
    with pytest.raises(ValueError, match="中断"):
        web.cancel_pending("a", pending["output"], pending["inbox"])


def test_failed_conversion_can_be_dismissed_and_shows_a_delete_button(pending):
    web.web_to_pdf.fail(pending["inbox"], web.web_to_pdf.request_path(pending["inbox"], "u"), "HTTP 404")
    books = {b["name"]: b for b in web.status_payload(pending["output"], pending["inbox"])["books"]}
    assert books["u"]["label"] == "変換できません" and books["u"]["cancel_api"] == "/api/dismiss-failed"
    assert web.dismiss_failed("u", pending["inbox"])["ok"]
    assert "u" not in {b["name"] for b in web.status_payload(pending["output"], pending["inbox"])["books"]}
    with pytest.raises(ValueError):
        web.dismiss_failed("u", pending["inbox"])
    assert (pending["inbox"] / "a.pdf").exists()  # ほかには触らない
