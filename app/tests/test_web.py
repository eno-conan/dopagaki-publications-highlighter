"""web（ローカルのアップロード画面）のテスト。Claude も gh も起動しない。"""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import threading
from http.server import ThreadingHTTPServer
from urllib.parse import quote

import pytest

import web


def multipart(name: str, data: bytes) -> tuple[bytes, str]:
    b = "XBOUNDARYX"
    body = (
        (
            f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: application/pdf\r\n\r\n"
        ).encode()
        + data
        + f"\r\n--{b}--\r\n".encode()
    )
    return body, f"multipart/form-data; boundary={b}"


@pytest.mark.parametrize(
    ("raw", "safe"),
    [
        ("本.pdf", "本.pdf"),
        (r"C:\Users\x\..\本.PDF", "本.PDF"),
        ("../../etc/本.pdf", "本.pdf"),
        ('a:b?"c.pdf', "a-b--c.pdf"),
    ],
)
def test_safe_pdf_name_drops_paths_and_bad_characters(raw, safe):
    assert web.safe_pdf_name(raw) == safe


@pytest.mark.parametrize("raw", ["本.txt", ".pdf", "", "本.pdf.exe"])
def test_safe_pdf_name_rejects_non_pdf(raw):
    with pytest.raises(ValueError, match="PDF"):
        web.safe_pdf_name(raw)


def test_parse_multipart_keeps_japanese_name_and_binary_content():
    data = b"%PDF-1.7\r\n\x00\xff binary \r\n"
    body, ctype = multipart("サンプルの本.pdf", data)
    assert web.parse_multipart(body, ctype) == ("サンプルの本.pdf", data)
    with pytest.raises(ValueError):
        web.parse_multipart(b"x", "text/plain")


def test_save_upload_checks_content_and_never_overwrites(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    (output / "pdf" / "既存").mkdir(parents=True)
    with pytest.raises(ValueError, match="PDF ではない"):
        web.save_upload("本.pdf", b"not pdf", inbox, output)
    dest = web.save_upload("本.pdf", b"%PDF-x", inbox, output)
    assert dest == inbox / "本.pdf" and dest.read_bytes() == b"%PDF-x"
    with pytest.raises(ValueError, match="取り込み待ち"):
        web.save_upload("本.pdf", b"%PDF-y", inbox, output)  # inbox に同名
    with pytest.raises(ValueError, match="取り込み済み"):
        web.save_upload("既存.pdf", b"%PDF-y", inbox, output)  # output に同名の作業フォルダ
    assert dest.read_bytes() == b"%PDF-x"


def test_book_status_follows_the_phases(tmp_path):
    folder = tmp_path / "本"
    folder.mkdir()
    assert web.book_status(folder)[0] == "分け方の案を作成中"
    plan = folder / "articles.json"
    articles = [{"id": "p1-9", "target": True}]
    plan.write_text(json.dumps({"split": {"approved": []}, "articles": articles}), encoding="utf-8")
    assert web.book_status(folder, has_open_issue=True)[0] == "回答待ち"
    assert web.book_status(folder)[0] == "作業中"  # Issue が無い（以前の流れ）なら、回答待ちとは言わない
    plan.write_text(json.dumps({"articles": [{"id": "p1-9", "target": None}]}), encoding="utf-8")
    assert web.book_status(folder)[0] == "未着手"  # 対象がまだ決まっていない
    plan.write_text(json.dumps({"split": {"approved": []}, "articles": articles}), encoding="utf-8")
    plan.write_text(json.dumps({"split": {"approved": ["p1-9"]}, "articles": articles}), encoding="utf-8")
    assert web.book_status(folder) == ("作業中", "重要箇所の選定: 0/1件（Claude が進めています）")
    (folder / "highlights").mkdir()
    (folder / "highlights" / "p1-9.json").write_text("{}", encoding="utf-8")
    assert web.book_status(folder)[0] == "仕上げ中"
    (folder / "マーカー付き").mkdir()
    (folder / "マーカー付き" / "a.pdf").write_bytes(b"x")
    (folder / "references").mkdir()
    assert web.book_status(folder)[0] == "完了"


def test_summary_issues_stay_in_library_after_work_data_expired(tmp_path, monkeypatch):
    base = "https://github.com/o/r/issues/"
    found = [
        {"number": 7, "title": "サマリー: 消えた資料", "url": f"{base}7", "createdAt": "2026-01-02T03:04:05Z",
         "body": "- 出どころ: https://example.com/a\n\n## 対象\n"},
        {"number": 8, "title": "サマリー: 残っている資料", "url": f"{base}8", "createdAt": "2026-01-03T03:04:05Z",
         "body": ""},
    ]  # fmt: skip
    folder = tmp_path / "output" / "pdf" / "本"
    folder.mkdir(parents=True)
    (folder / "articles.json").write_text('{"articles": [{"id": "a", "target": true}]}', "utf-8")
    (folder / "reading.json").write_text('{"output": "issue"}', "utf-8")
    (folder / "highlights").mkdir()
    (folder / "highlights" / "a.json").write_text("{}", "utf-8")
    (folder / "digest.json").write_text('{"issue": 8, "repo": "o/r"}', "utf-8")
    monkeypatch.setattr(web, "issues_info", lambda: ({}, "https://github.com/o/r"))
    monkeypatch.setattr(web, "_digest_cache", None)
    monkeypatch.setattr(web.digest, "list_issues", lambda repo, known=(): found)

    def library():
        return web.status_payload(tmp_path / "output", tmp_path / "inbox")

    monkeypatch.delenv("DOPAGAKI_RETENTION_DAYS", raising=False)
    assert [b["name"] for b in library()["books"]] == ["本"]  # ローカルは、足さない
    monkeypatch.setenv("DOPAGAKI_RETENTION_DAYS", "7")
    books = {b["name"]: b for b in library()["books"]}
    assert set(books) == {"本", "サマリー Issue #7"}  # 作業フォルダがある資料は、重ねて出さない
    gone = books["サマリー Issue #7"]
    assert (gone["label"], gone["title"], gone["source"], gone["digest_url"]) == (
        "完了",
        "消えた資料",
        "URL",
        f"{base}7",
    )

    def broken(repo, known=()):
        raise OSError("gh")

    monkeypatch.setattr(web, "_digest_cache", None)
    monkeypatch.setattr(web.digest, "list_issues", broken)
    payload = library()
    assert payload["archive_error"] and [b["name"] for b in payload["books"]] == ["本"]


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(web.start, "INBOX", tmp_path / "inbox")
    monkeypatch.setattr(web.start, "OUTPUT", tmp_path / "output")
    started = []
    monkeypatch.setattr(web, "start_import", lambda: started.append(1) or "ok")
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    monkeypatch.setattr(web, "ALLOWED_HOSTS", {f"127.0.0.1:{srv.server_port}"})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, started
    srv.shutdown()


def request(srv, method, path, body=None, headers=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
    h = {"Host": host or f"127.0.0.1:{srv.server_port}", **(headers or {})}
    conn.request(method, path, body=body, headers=h)
    r = conn.getresponse()
    return r.status, r.read()


def test_wait_for_port_waits_until_the_server_listens_and_gives_up_when_the_process_ends(server):
    class Alive:
        def poll(self):
            return None

    class Dead:
        def poll(self):
            return 1

    srv, _ = server
    assert web.wait_for_port(srv.server_port, Alive(), timeout=2)
    assert not web.wait_for_port(srv.server_port, Dead(), timeout=2)  # 子プロセスが終わっていたら、待たない


def test_other_host_headers_are_refused(server):
    srv, _ = server
    assert request(srv, "GET", "/", host="evil.example")[0] == 403
    assert request(srv, "POST", "/run", host="evil.example")[0] == 403
    assert request(srv, "GET", "/")[0] == 200


def test_status_page_and_api(server):
    srv, _ = server
    status, body = request(srv, "GET", "/api/status")
    payload = json.loads(body)
    assert status == 200 and payload["books"] == [] and payload["repo_url"] == ""
    assert "last_check" in payload["monitor"] and "working" in payload["monitor"]  # 見張りの状況も返す


def test_upload_rejects_non_pdf_over_http(server):
    srv, started = server
    body, ctype = multipart("本.pdf", b"not pdf")
    headers = {"Content-Type": ctype, "Content-Length": str(len(body)), "X-Token": web.TOKEN}
    status, resp = request(srv, "POST", "/upload", body, headers)
    assert status == 400 and not json.loads(resp)["ok"] and started == []


def test_every_response_has_the_security_headers(server):
    """フロントエンドのチェック表（.claude/skills/frontend-checklist/）のセキュリティの項。ページも API も同じ。"""
    srv, _ = server
    for path in ("/", "/new", "/progress", "/library", "/api/status", "/nope"):
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        conn.request("GET", path, headers={"Host": f"127.0.0.1:{srv.server_port}"})
        r = conn.getresponse()
        r.read()
        assert r.getheader("X-Content-Type-Options") == "nosniff", path
        assert r.getheader("X-Frame-Options") == "DENY", path
        assert r.getheader("Referrer-Policy") == "same-origin", path
        assert r.getheader("Cache-Control") == "no-store", path


def get_page(srv, path):
    status, body = request(srv, "GET", path)
    return status, body.decode("utf-8")


def test_every_page_has_the_tabs_with_icons_and_the_unanswered_count(server):
    """どのページにも、3つのタブ（狭い幅ではアイコン。名前は読み上げ用に残す）と、「こたえる」の件数の欄がある。"""
    srv, _ = server
    for path in ("/", "/new", "/progress", "/library"):
        status, page = get_page(srv, path)
        assert status == 200 and 'id="burger"' not in page and 'id="drawer"' not in page
        for href, name in (("/new", "わたす"), ("/progress", "こたえる"), ("/library", "よむ")):
            assert f'href="{href}"' in page and f'<span class="navt">{name}</span>' in page
        assert page.count('id="nav-ask"') == 1 and 'id="nav-ask-n"' in page
    assert get_page(srv, "/nope")[0] == 404


def test_new_page_has_upload_and_explanation_but_no_finished_work(server):
    srv, _ = server
    _, page = get_page(srv, "/new")
    assert "PDF をドロップ" in page and 'id="nextstep"' in page  # 流れは全部並べず、次の一歩だけ出す
    assert "送信後の流れ" not in page and "vsteps" not in page
    assert (
        "'完了'" not in page.split("const GROUPS")[1].split("new:")[1].split("]")[0]
    )  # 新規の画面に、完成した成果物は出さない


def test_other_pages_have_no_upload_and_keep_groups_apart(server):
    srv, _ = server
    for path in ("/", "/progress", "/library"):
        assert 'id="drop"' not in get_page(srv, path)[1]
    assert "renderList('library'" in get_page(srv, "/library")[1]
    assert "renderList('progress'" in get_page(srv, "/progress")[1]


def test_menu_page_has_no_notice_tiles_or_issue_link(server):
    srv, _ = server
    page = get_page(srv, "/")[1]
    assert 'id="ask"' not in page and 'class="tiles"' not in page
    assert 'id="issues-link"' not in page  # 常設の Issue 一覧リンクは置かない


def test_page_scripts_have_valid_javascript(tmp_path):
    """埋め込みの JS に構文エラーがあると、メニューなど画面全体が動かなくなる（node があるときだけ確かめる）。"""
    import re
    import shutil
    import subprocess

    import pytest

    node = shutil.which("node")
    if node is None:
        pytest.skip("node がありません")
    from test_frontend_checklist import PATHS, render

    for path in PATHS:
        js = re.search(r"<script>((?:(?!<script>).)*)</script></body>", render(path), re.S).group(1)
        f = tmp_path / "page.js"
        f.write_text(js, encoding="utf-8")
        r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True, encoding="utf-8", check=False)
        assert r.returncode == 0, f"{path}: {r.stderr}"


def post_json(srv, path, obj, *, token=None, origin=None, ctype="application/json"):
    body = json.dumps(obj).encode()
    token = web.TOKEN if token is None else token
    headers = {"Content-Type": ctype, "Content-Length": str(len(body)), "X-Token": token}
    if origin:
        headers["Origin"] = origin
    status, resp = request(srv, "POST", path, body, headers)
    return status, json.loads(resp)


def test_posts_need_the_token_our_origin_and_json(server):
    srv, started = server
    own = f"http://127.0.0.1:{srv.server_port}"
    body = {"url": "https://example.com/article", "name": "記事"}
    assert post_json(srv, "/api/url", body, token="")[0] == 403  # 合言葉が無い
    assert post_json(srv, "/api/url", body, token="wrong")[0] == 403
    assert post_json(srv, "/api/url", body, origin="http://evil.example")[0] == 403  # 他のサイトから
    assert post_json(srv, "/api/url", body, ctype="text/plain")[0] == 415  # 他のサイトのフォームから送れる形
    assert started == []
    assert post_json(srv, "/api/url", body, origin=own)[0] == 200 and started == [1]


def test_resume_import_starts_the_import_again(server):
    srv, started = server
    status, j = post_json(srv, "/api/resume-import", {})
    assert (
        status == 200 and j["ok"] is True and started == [1]
    )  # 合言葉の確認は、test_posts_need_the_token... が受け持つ


def test_pages_embed_the_token(server):
    srv, _ = server
    assert f'const TOKEN="{web.TOKEN}"' in get_page(srv, "/progress")[1]


@pytest.fixture
def issue_server(server, monkeypatch):
    srv, _ = server
    calls = []
    monkeypatch.setattr(web, "issue_number", lambda name: 7)
    monkeypatch.setattr(web, "_guard_ok", True)
    monkeypatch.setattr(web.issue_io, "post_comment", lambda n, text: calls.append(("comment", n, text)))
    answer = lambda name: calls.append(("answer", name)) or {"ok": True, "message": "m"}  # noqa: E731
    monkeypatch.setattr(web.MONITOR, "answer", answer)
    return srv, calls


def test_reply_is_posted_to_the_issue_and_then_checked(issue_server):
    srv, calls = issue_server
    status, j = post_json(srv, "/api/comment", {"name": "本", "body": " 1で "})
    assert status == 200 and j["ok"] and j["posted"]
    assert calls == [("comment", 7, "1で"), ("answer", "本")]  # 返事のあと、すぐ確認する（「回答完了」と同じ）
    status, j = post_json(srv, "/api/comment", {"name": "本", "body": "<!-- claude --> x"})
    assert status == 400 and len(calls) == 2  # 自動投稿や Claude のふりはできない
    assert post_json(srv, "/api/comment", {"name": "../x", "body": "a"})[0] == 400


def test_a_closed_issue_is_not_worth_retrying_and_errors_are_not_escaped_twice(server, monkeypatch):
    """画面は retry=False なら自動の再試行を止める。エラーの文は JSON に生で入れる（画面がエスケープする）。"""
    srv, _ = server
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    monkeypatch.setattr(web.start, "open_issues", lambda: {})
    status, body = request(srv, "GET", "/api/issue?name=" + quote("本"))
    j = json.loads(body)
    assert status == 400 and j["retry"] is False and "見つかりません" in j["error"]
    assert post_json(srv, "/api/comment", {"name": "本", "body": ""})[1]["retry"] is True  # 入力の誤りは、直せば通る
    assert web.error_body(ValueError("A & B <x>"))["error"] == "A & B <x>"


def test_screen_text_does_not_leak_internal_words_or_raw_error_codes():
    """使う人に意味のない内部の言葉・エラーの番号を、画面の文言に出さない（ニールセンの原則2・9。#81）。"""
    from ui.web_pages import JS_COMMON, PAGES

    scripts = JS_COMMON + "".join(script for _, _, script in PAGES.values())
    assert "トークン" not in scripts and "キャッシュ" not in scripts  # 利用費は、所要時間と費用だけ
    assert "+e.error+" not in scripts  # 音声入力のエラーの英語を、そのまま出さない
    assert "r.status+'）'" not in scripts  # 502 などの番号を、そのまま出さない
    for old in ("分割案を作成中", "PDF作成待ち", "意図の読み取り"):  # 作る側の言葉
        assert old not in scripts


def test_usage_is_shown_only_on_finished_cards():
    """Claude の利用費の目安は、完了した資料だけ（詳細のページか、それが無い資料のカード）。進行中には出さない。"""
    from ui.web_pages import JS_COMMON

    assert "fin&&!b.chat?`${files(b)}${usageLine(b)}`" in JS_COMMON


def test_two_press_confirmations_wait_the_same_time():
    from ui.web_pages import JS_COMMON

    assert JS_COMMON.count("CONFIRM_MS") >= 3  # 定義と、「中断」と、「取りやめる」
    assert "},4000)" not in JS_COMMON and "},8000)" not in JS_COMMON  # 待ち時間を、べた書きで食い違わせない


def test_stop_is_a_plain_button_and_the_replace_dialog_does_not_pre_arm_the_danger():
    """戻せる「中断」は赤にしない。戻せない「取り込み直す」を、最初から塗りつぶさず、「やめる」を先に置く。"""
    from ui.web_pages import JS_COMMON, PAGES

    assert 'class="btn danger" data-fk="stop:' not in JS_COMMON
    title, body, script = PAGES["/new"]
    assert "danger armed" not in script
    assert body.index('id="rep-no"') < body.index(
        'id="rep-yes"'
    )  # キャンセルを先に置く（最初のフォーカスも、キャンセル）
    assert "<dialog" in body


def test_page_scripts_always_end_their_requests():
    """「読み込み中…」のまま止まらないように、通信は getJSON（時間切れ・JSON でない応答を失敗にする）だけを通す。"""
    from ui.web_pages import JS_COMMON, PAGES

    scripts = JS_COMMON + "".join(script for _, _, script in PAGES.values())
    # getJSON の中と、合言葉を取り直すところ（getJSON からだけ呼ぶ）の2か所だけ。どちらも時間切れがある
    assert scripts.count("fetch(") == 2 and "AbortSignal.timeout" in scripts
    assert "signal:AbortSignal.timeout(10000)})).text()" in scripts
    assert "'通信に失敗しました: '+e" not in scripts  # 例外の文字をそのまま出さない
    assert "catch(e){}finally" not in scripts  # 一覧の読み込みの失敗を、黙って捨てない


def test_public_repo_blocks_writing_from_the_screen(issue_server, monkeypatch):
    srv, calls = issue_server
    monkeypatch.setattr(web, "_guard_ok", False)

    def refuse(allow_public=False):
        raise web.repo_guard.PublicRepoError("公開リポジトリです")

    monkeypatch.setattr(web.repo_guard, "require_private", refuse)
    status, j = post_json(srv, "/api/comment", {"name": "本", "body": "1で"})
    assert status == 400 and "公開" in j["error"] and calls == []


@pytest.fixture
def fake_issue(issue_server, tmp_path, monkeypatch):
    """質問の Issue（本物の本文）と、その articles.json。書き込みは手元に残す。"""
    import ask_issue

    plan = {
        "pdf": "本.pdf",
        "articles": [
            {"id": "p1-9", "title": "第1章", "first": 1, "last": 9},
            {"id": "p10-19", "title": "第2章", "first": 10, "last": 19},
        ],
    }
    folder = tmp_path / "output" / "pdf" / "本"
    folder.mkdir(parents=True)
    (folder / "articles.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    state = {"body": ask_issue.render_body(plan, "本", purpose="実務に使う", recommend=["p1-9"], emphasis=[])}
    monkeypatch.setattr(web.issue_io, "view", lambda n: {"body": state["body"], "comments": [], "url": "u"})
    monkeypatch.setattr(web.issue_io, "edit_body", lambda n, body: state.update(body=body))
    return issue_server, state


def check(state, *texts):
    """画面のフォームで、指定した項目にチェックを付けたときの changes。"""
    items = web.issue_io.form(state["body"])
    return [{**i, "checked": True} for i in items if i["kind"] == "check" and i["text"].startswith(texts)]


def test_draft_save_writes_the_checks_but_never_starts_work(fake_issue):
    (srv, calls), state = fake_issue
    ver = web.issue_io.version(state["body"])
    changes = check(state, "実務に使う", "3色（注意を積極的に）", web.START)  # 作業開始OK は、下書きでは書かない
    status, j = post_json(srv, "/api/answers", {"name": "本", "version": ver, "changes": changes})
    assert status == 200 and j["ok"] and "作業はまだ始まりません" in j["message"] and calls == []
    a = web.read_answers.parse_body(state["body"])
    assert a.purposes == ["実務に使う"] and not a.start


def test_confirm_without_enough_answers_saves_the_checks_but_does_not_start(fake_issue):
    import re

    (srv, calls), state = fake_issue
    state["body"] = re.sub(r"- \[x\] (.*← 推奨)", r"- [ ] \1", state["body"])  # 推奨を外して、目的も色も未回答
    ver = web.issue_io.version(state["body"])
    status, j = post_json(
        srv, "/api/answers", {"name": "本", "version": ver, "changes": check(state, "実務に使う"), "start": True}
    )
    assert not j["ok"] and "作業はまだ始めていません" in j["problems"][0] and calls == []
    assert any("使う色" in p for p in j["problems"]) and not any("作業開始OK" in p for p in j["problems"])
    a = web.read_answers.parse_body(state["body"])
    assert a.purposes == ["実務に使う"] and not a.start  # 足りないので、作業開始OK は付けない


def test_confirm_with_enough_answers_checks_start_and_starts_work(fake_issue):
    (srv, calls), state = fake_issue
    ver = web.issue_io.version(state["body"])
    changes = check(state, "実務に使う", "3色（注意を積極的に）")
    status, j = post_json(srv, "/api/answers", {"name": "本", "version": ver, "changes": changes, "start": True})
    assert j == {"ok": True, "message": "m"} and calls == [("answer", "本")]
    assert web.read_answers.parse_body(state["body"]).start


def test_voice_returns_changes_without_writing_and_never_touches_start(fake_issue, monkeypatch):
    (srv, calls), state = fake_issue
    before, seen = state["body"], []
    ver = web.issue_io.version(before)

    def fake_interpret(form, text, runner=None):
        seen.append([i["text"] for i in form if i["kind"] == "check"])
        return {"changes": [], "unclear": ["色は不明"]}

    monkeypatch.setattr(web.voice_answers, "interpret", fake_interpret)
    status, j = post_json(srv, "/api/voice", {"name": "本", "version": ver, "text": "実務に使う"})
    assert status == 200 and j == {"ok": True, "changes": [], "unclear": ["色は不明"]}
    assert state["body"] == before and calls == []  # Issue には書かない
    assert web.START not in seen[0]  # 「作業開始OK」は、Claude に見せない
    status, j = post_json(srv, "/api/voice", {"name": "本", "version": "古い版", "text": "x"})
    assert not j["ok"] and j["conflict"] and len(seen) == 1  # 古い版では、Claude を呼ばない


def test_saving_reports_a_conflict_instead_of_overwriting(fake_issue):
    (srv, calls), state = fake_issue
    before = state["body"]
    status, j = post_json(srv, "/api/answers", {"name": "本", "version": "古い版", "changes": [], "start": True})
    assert status == 200 and not j["ok"] and j["conflict"] and calls == [] and state["body"] == before
    assert post_json(srv, "/api/answers", {"name": "本", "version": "v", "changes": "x"})[0] == 400


def test_issue_api_returns_form_without_the_start_checkbox(issue_server, monkeypatch):
    srv, _ = issue_server
    body = "## 1. 分け方と対象\n\n- [x] 第1章\n\n## 4. 作業開始\n\n- [x] 作業開始OK（上の回答を終えました）\n"
    comments = [{"body": "<!-- claude -->\nどうしますか", "createdAt": "t"}, {"body": "<!-- applied -->\nx"}]
    monkeypatch.setattr(web.issue_io, "view", lambda n: {"body": body, "comments": comments, "url": "u"})
    status, raw = request(srv, "GET", "/api/issue?name=" + "%E6%9C%AC")
    j = json.loads(raw)
    assert status == 200 and j["number"] == 7 and j["version"] == web.issue_io.version(body)
    assert [i["text"] for i in j["form"]] == ["1. 分け方と対象", "第1章"]  # 作業開始は、画面ではボタンにする
    assert j["started"] is True  # GitHub で作業開始OK が付いている
    assert j["thread"] == [{"who": "claude", "created_at": "t", "body": "どうしますか", "html": "<p>どうしますか</p>"}]


def test_book_url_points_to_the_page_of_the_state():
    base = "http://127.0.0.1:8765"
    assert web.book_url(base, "a&b 号", "回答待ち") == base + "/progress?book=a%26b%20%E5%8F%B7"
    assert web.book_url(base, "n", "完了") == base + "/library?book=n"


def test_transitions_notify_only_on_changes_into_the_states_to_know():
    books = [
        {"name": "a", "label": "質問あり"},
        {"name": "b", "label": "完了"},
        {"name": "c", "label": "完了"},
        {"name": "d", "label": "回答待ち"},
        {"name": "e", "label": "作業中"},
    ]
    prev = {"a": "分け方を確認中", "b": "作業中", "d": "回答待ち", "e": "回答待ち"}
    # c は初めて見る「完了」（起動したときから完了していた）なので知らせない。d は変わっていない
    assert web.transitions(prev, books) == [("a", "質問あり"), ("b", "完了")]
    assert web.transitions({}, [{"name": "n", "label": "回答待ち"}]) == [("n", "回答待ち")]


@pytest.fixture
def replace_env(tmp_path, monkeypatch):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    folder = output / "pdf" / "号"
    (folder / "highlights").mkdir(parents=True)
    (folder / "号.pdf").write_bytes(b"%PDF-old")
    (folder / "articles.json").write_text(json.dumps({"articles": [{"id": "p1-9", "target": True}]}), "utf-8")
    (folder / "highlights" / "p1-9.json").write_text("{}", "utf-8")
    closed = []
    monkeypatch.setattr(web.start, "INBOX", inbox)
    monkeypatch.setattr(web.start, "OUTPUT", output)
    monkeypatch.setattr(web, "REPLACED", tmp_path / "replaced")
    monkeypatch.setattr(web, "_guard_ok", True)
    monkeypatch.setattr(web, "_runner", None)
    monkeypatch.setattr(web, "issues_info", lambda: ({"号": 12}, ""))
    monkeypatch.setattr(web.start, "open_issues", lambda: {"号": 12})
    monkeypatch.setattr(web.issue_io, "close_issue", lambda n, c: closed.append((n, c)))
    monkeypatch.setattr(web.MONITOR, "info", lambda: {"working": [], "queued": []})
    return tmp_path, folder, closed


def test_reupload_warns_and_replaces_only_after_approval(replace_env):
    tmp_path, folder, closed = replace_env
    warning = web.replace_warning("号.pdf")
    assert "すでに取り込んであります" in warning and "Issue #12" in warning and "退避" in warning
    assert web.replace_warning("別の号.pdf") is None
    with pytest.raises(ValueError, match="上書きしません"):
        web.save_upload("号.pdf", b"%PDF-new")  # 承認が無ければ、今までどおり断る
    web.prepare_replace("号.pdf")
    assert not folder.exists() and closed and closed[0][0] == 12 and closed[0][1].startswith("<!-- replaced -->")
    [backup] = (tmp_path / "replaced").iterdir()
    assert backup.name.startswith("号-") and (backup / "号.pdf").read_bytes() == b"%PDF-old"  # 古いものは残す
    assert (backup / "highlights" / "p1-9.json").is_file()
    dest = web.save_upload("号.pdf", b"%PDF-new", replace=True)
    assert dest.read_bytes() == b"%PDF-new"


def test_reupload_is_refused_while_claude_is_working(replace_env, monkeypatch):
    _, folder, closed = replace_env
    monkeypatch.setattr(web.MONITOR, "info", lambda: {"working": ["号"], "queued": []})
    with pytest.raises(ValueError, match="作業中"):
        web.prepare_replace("号.pdf")
    assert folder.exists() and closed == []


def test_reupload_of_a_pdf_still_in_the_inbox_just_replaces_it(replace_env):
    tmp_path, _, closed = replace_env
    web.save_upload("待ち.pdf", b"%PDF-1")
    assert "取り込み前" in web.replace_warning("待ち.pdf")
    web.prepare_replace("待ち.pdf")
    assert web.save_upload("待ち.pdf", b"%PDF-2", replace=True).read_bytes() == b"%PDF-2" and closed == []


def test_upload_check_api(server, monkeypatch):
    srv, _ = server
    monkeypatch.setattr(web, "replace_warning", lambda name: "警告" if name == "号.pdf" else None)
    j = json.loads(request(srv, "GET", "/api/upload-check?name=%E5%8F%B7.pdf")[1])
    assert j == {"ok": True, "exists": True, "warning": "警告", "max_mb": web.MAX_UPLOAD // 1024 // 1024}
    j = json.loads(request(srv, "GET", "/api/upload-check?name=new.pdf")[1])
    assert j["exists"] is False


def test_book_that_stopped_halfway_is_shown_as_interrupted(tmp_path, monkeypatch):
    output = tmp_path / "output"
    folder = output / "pdf" / "号"
    folder.mkdir(parents=True)
    (folder / "号.pdf").write_bytes(b"%PDF")
    articles = [{"id": "p1-9", "target": True}]
    (folder / "articles.json").write_text(json.dumps({"split": {"approved": ["p1-9"]}, "articles": articles}), "utf-8")
    monkeypatch.setattr(web, "issues_info", lambda: ({"号": 3}, ""))
    info = {"working": [], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    [book] = web.status_payload(output, tmp_path / "inbox")["books"]
    assert book["label"] == "中断" and "動いていません" in book["detail"] and not book["stoppable"]
    info["working"] = ["号"]
    [book] = web.status_payload(output, tmp_path / "inbox")["books"]
    assert book["label"] == "作業中" and book["stoppable"]  # 本当に動いているときは、中断できる


def test_a_requested_resume_is_shown_as_working_without_the_resume_button(tmp_path, monkeypatch):
    """「再開」を Job に頼んでから起動するまでは、「中断」に戻さない（「中断」だと「再開」が出る）。"""
    output = tmp_path / "output"
    folder = output / "pdf" / "号"
    folder.mkdir(parents=True)
    (folder / "号.pdf").write_bytes(b"%PDF")
    articles = [{"id": "p1-9", "target": True}]
    (folder / "articles.json").write_text(json.dumps({"split": {"approved": ["p1-9"]}, "articles": articles}), "utf-8")
    web.run_state.mark_resume_requested(folder)
    monkeypatch.setattr(web, "issues_info", lambda: ({"号": 3}, ""))
    info = {"working": [], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    [book] = web.status_payload(output, tmp_path / "inbox")["books"]
    assert book["label"] == "作業中" and "再開を依頼しました" in book["detail"]
    assert book["working"] and not book["stoppable"]


def test_book_waiting_for_pdf_without_claude_is_shown_as_interrupted(tmp_path, monkeypatch):
    """重要箇所が揃い、PDF がまだ無いのに Claude が動いていなければ、「仕上げ中」のまま止めず「中断」にする。"""
    output = tmp_path / "output"
    folder = output / "pdf" / "号"
    (folder / "highlights").mkdir(parents=True)
    (folder / "号.pdf").write_bytes(b"%PDF")
    (folder / "highlights" / "p1-9.json").write_text("{}", "utf-8")
    articles = [{"id": "p1-9", "target": True}]
    (folder / "articles.json").write_text(json.dumps({"split": {"approved": ["p1-9"]}, "articles": articles}), "utf-8")
    monkeypatch.setattr(web, "issues_info", lambda: ({"号": 3}, ""))
    info = {"working": [], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    [book] = web.status_payload(output, tmp_path / "inbox")["books"]
    assert book["label"] == "中断" and "動いていません" in book["detail"]
    info["working"] = ["号"]
    [book] = web.status_payload(output, tmp_path / "inbox")["books"]
    assert book["label"] == "仕上げ中" and book["stoppable"]  # 本当に動いているときは、そのまま


def test_book_is_not_done_until_the_references_step_is_over(tmp_path, monkeypatch):
    """PDF ができても、参考文献の工程（リンクの確認・投稿）が終わるまでは、「完了」にしない。"""
    output = tmp_path / "output"
    folder = output / "pdf" / "号"
    (folder / "マーカー付き").mkdir(parents=True)
    (folder / "号.pdf").write_bytes(b"%PDF")
    (folder / "マーカー付き" / "p1-9.pdf").write_bytes(b"%PDF")
    (folder / "highlights").mkdir()
    (folder / "highlights" / "p1-9.json").write_text("{}", "utf-8")
    articles = [{"id": "p1-9", "target": True}]
    (folder / "articles.json").write_text(json.dumps({"split": {"approved": ["p1-9"]}, "articles": articles}), "utf-8")
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    info = {"working": ["号"], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    (folder / "references").mkdir()
    refs = {"references": [{"url": "https://a.example/", "status": "ok"}, {"url": "https://b.example/"}]}
    (folder / "references" / "p1-9.json").write_text(json.dumps(refs), "utf-8")
    [book] = web.status_payload(output, tmp_path / "inbox")["books"]
    assert book["label"] == "参考文献を確認中" and book["working"] and "files" not in book
    assert "確認済み 1/2本" in book["detail"]
    info["working"] = []  # Claude が終わったら、完了（成果物に出る）
    [book] = web.status_payload(output, tmp_path / "inbox")["books"]
    assert book["label"] == "完了" and not book["working"]


def test_stop_without_running_work_is_refused(tmp_path, monkeypatch):
    (tmp_path / "pdf" / "号").mkdir(parents=True)
    monkeypatch.setattr(web, "_runner", None)
    monkeypatch.setattr(web.MONITOR, "info", lambda: {"working": [], "queued": []})
    with pytest.raises(ValueError, match="止める作業がありません"):
        web.stop_book("号", tmp_path)


def test_menu_page_introduces_the_product_and_the_marker_colors(server):
    from apply_highlights import GROUPS

    srv, _ = server
    page = get_page(srv, "/")[1]
    assert "どぱがき とは" in page and "リソースの有効利用" in page
    for g in GROUPS.values():  # 凡例は、マーカーの色の定義から作る
        assert g.label in page and "#{:02X}{:02X}{:02X}".format(*(round(c * 255) for c in g.color)) in page
    assert "<title>ホーム - dopagaki-publications-highlighter</title>" in page
    assert "どぱがき とは" not in get_page(srv, "/progress")[1]  # 説明は、トップだけ


def test_環境変数で待ち受け先と許可するHostを切り替える(monkeypatch):
    import importlib

    monkeypatch.setenv("DOPAGAKI_BIND", "0.0.0.0")
    monkeypatch.setenv("PORT", "8080")
    monkeypatch.setenv("DOPAGAKI_ALLOWED_HOSTS", "app-x.a.run.app, other.example")
    try:
        m = importlib.reload(web)
        assert (m.HOST, m.PORT) == ("0.0.0.0", 8080)
        expected = {"127.0.0.1:8080", "localhost:8080", "app-x.a.run.app", "other.example"}
        assert expected == m.ALLOWED_HOSTS
    finally:
        monkeypatch.undo()
        importlib.reload(web)
    assert (web.HOST, web.PORT) == ("127.0.0.1", 8765)  # 未設定なら、今までどおりローカル専用


def test_token_is_stable_when_a_key_is_given_and_random_otherwise(monkeypatch):
    """Cloud Run は、サーバーが何度も起動し直される。合言葉が変わると、開いていた画面が使えなくなる。"""
    for k in ("DOPAGAKI_TOKEN_KEY", "GH_TOKEN", "DOPAGAKI_REMOTE"):
        monkeypatch.delenv(k, raising=False)
    assert web.make_token() != web.make_token()  # ローカルは、起動ごとにランダム
    monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
    assert web.make_token() != web.make_token()  # リモートでも、鍵が無ければランダム
    monkeypatch.setenv("GH_TOKEN", "github_pat_secret")
    a = web.make_token()
    assert a == web.make_token() and "github_pat_secret" not in a  # 同じ値。鍵そのものは出ない
    monkeypatch.setenv("DOPAGAKI_TOKEN_KEY", "other")
    assert web.make_token() != a  # 専用の鍵があれば、そちらを使う
    monkeypatch.delenv("DOPAGAKI_REMOTE")
    monkeypatch.delenv("DOPAGAKI_TOKEN_KEY")
    assert web.make_token() != web.make_token()  # ローカルでは GH_TOKEN があっても使わない


def test_book_with_closed_issue_and_no_target_is_hidden(tmp_path, monkeypatch):
    output = tmp_path / "output"
    folder = output / "pdf" / "号"
    folder.mkdir(parents=True)
    (folder / "号.pdf").write_bytes(b"%PDF")
    (folder / "articles.json").write_text(
        json.dumps({"split": {}, "articles": [{"id": "p1-9", "target": False}]}), "utf-8"
    )
    info = {"working": [], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    monkeypatch.setattr(web, "import_running", lambda: False)
    monkeypatch.setattr(web, "issues_info", lambda: ({}, "https://example.test/r"))
    assert web.status_payload(output, tmp_path / "inbox")["books"] == []  # Issue が閉じている: 表示しない
    monkeypatch.setattr(web, "issues_info", lambda: ({"号": 3}, "https://example.test/r"))
    [book] = web.status_payload(output, tmp_path / "inbox")["books"]
    assert book["label"] != "中断"  # Issue が開いていれば、表示する
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))  # gh が使えないときは、隠さない
    assert len(web.status_payload(output, tmp_path / "inbox")["books"]) == 1


def test_completed_book_shows_japanese_summaries_in_articles_order(tmp_path):
    from web import read_summaries

    folder = tmp_path / "本"
    (folder / "summaries").mkdir(parents=True)
    (folder / "articles.json").write_text(json.dumps({"articles": [{"id": "b"}, {"id": "a"}]}), "utf-8")
    (folder / "summaries" / "a.json").write_text(
        json.dumps({"title": "A章", "summary": "一\n\n二", "points": ["要点"]}), "utf-8"
    )
    (folder / "summaries" / "b.json").write_text(json.dumps({"summary": "B"}), "utf-8")
    (folder / "summaries" / "c.json").write_text("{壊れている", "utf-8")
    got = read_summaries(folder)
    assert [(x["id"], x["title"]) for x in got] == [("b", "b"), ("a", "A章")]
    assert got[1]["points"] == ["要点"]
    assert got[1]["html"] == "<p>一</p><p>二</p>"
    assert read_summaries(tmp_path / "無い") == []


def test_summaries_are_sent_as_html_made_from_the_same_markdown_as_the_issue(tmp_path):
    from web import read_summaries

    folder = tmp_path / "本"
    (folder / "summaries").mkdir(parents=True)
    body = {"summary": "結論。\n\n> [!TIP]\n> 先に読む\n\n<script>x</script>", "points": ["**用語**: 説明", "<b>x</b>"]}
    (folder / "summaries" / "a.json").write_text(json.dumps(body), "utf-8")
    [got] = read_summaries(folder)
    assert 'class="malert malert-tip"' in got["html"]
    assert "<script" not in got["html"] and "&lt;script&gt;" in got["html"]
    assert got["points_html"][0] == "<strong>用語</strong>: 説明"
    assert "<b>" not in got["points_html"][1]


def test_completed_book_shows_only_verified_references_in_articles_order(tmp_path):
    from web import read_references

    folder = tmp_path / "本"
    (folder / "references").mkdir(parents=True)
    (folder / "articles.json").write_text(json.dumps({"articles": [{"id": "b"}, {"id": "a"}]}), "utf-8")
    ok = {"title": "公式", "url": "https://e.com/x", "status": "ok", "kind": "official", "summary": "要点"}
    refs = [ok, {"title": "404", "url": "https://e.com/y", "status": "not_found"}]
    refs.append({"title": "危険", "url": "javascript:alert(1)", "status": "ok"})
    (folder / "references" / "a.json").write_text(json.dumps({"title": "A章", "references": refs}), "utf-8")
    (folder / "references" / "b.json").write_text(json.dumps({"references": [refs[1]]}), "utf-8")  # ok が無い章は飛ばす
    (folder / "references" / "c.json").write_text("{壊れている", "utf-8")
    got = read_references(folder)
    assert got == [
        {
            "id": "a",
            "title": "A章",
            "links": [{"title": "公式", "url": "https://e.com/x", "kind": "公式", "summary": "要点"}],
        }
    ]
    assert read_references(tmp_path / "無い") == []


def test_issue_only_output_never_waits_for_pdfs(tmp_path):
    """「サマリーIssueのみ」は、PDF を作らない。重要箇所が揃ったあと、サマリー Issue ができたら完了にする。"""
    folder = tmp_path / "本"
    (folder / "highlights").mkdir(parents=True)
    articles = [{"id": "p1-9", "target": True}]
    (folder / "articles.json").write_text(
        json.dumps({"split": {"approved": ["p1-9"]}, "articles": articles}), encoding="utf-8"
    )
    (folder / "reading.json").write_text(json.dumps({"output": "issue"}), encoding="utf-8")
    assert web.book_status(folder)[0] == "作業中"
    (folder / "highlights" / "p1-9.json").write_text("{}", encoding="utf-8")
    label, detail = web.book_status(folder)
    assert label == "作業中" and "PDF" not in detail and "サマリー Issue" in detail  # 「仕上げ中」にしない
    (folder / "digest.json").write_text(json.dumps({"issue": 7}), encoding="utf-8")
    assert web.book_status(folder) == ("完了", "")
    assert web.output_kind(folder) == "issue" and web.digest_issue(folder) == 7
    (folder / "reading.json").write_text(json.dumps({"output": "both"}), encoding="utf-8")
    assert web.book_status(folder)[0] == "仕上げ中"  # 「両方」は、PDF も要る


def test_digest_url_points_to_the_repo_the_digest_was_made_in(tmp_path):
    """サマリー Issue は、質問の Issue と別のリポジトリにありうる。リンクは、digest.json の repo を使う。"""
    assert web.digest_url(tmp_path, "https://github.com/me/q") is None  # まだ無い
    (tmp_path / "digest.json").write_text(json.dumps({"issue": 7}), encoding="utf-8")
    assert web.digest_url(tmp_path, "https://github.com/me/q") == "https://github.com/me/q/issues/7"  # 古いもの
    assert web.digest_url(tmp_path, "") is None
    (tmp_path / "digest.json").write_text(json.dumps({"issue": 7, "repo": "me/books"}), encoding="utf-8")
    assert web.digest_url(tmp_path, "https://github.com/me/q") == "https://github.com/me/books/issues/7"
    assert web.digest_url(tmp_path, "") == "https://github.com/me/books/issues/7"  # 質問側が調べられなくても出せる
    (tmp_path / "digest.json").write_text(json.dumps({"issue": 7, "repo": "../evil"}), encoding="utf-8")
    # 形が違うリポジトリ名は使わない
    assert web.digest_url(tmp_path, "https://github.com/me/q") == "https://github.com/me/q/issues/7"


def test_unanswered_and_recommended_badges_have_different_colors():
    """「未回答」（要対応）と「推奨」（提案）の印は、色で見分けられるようにする。"""
    from ui.web_pages import CSS

    rec = next(line for line in CSS.splitlines() if line.startswith(".rec{"))
    assert "--link" in rec and "--attn" not in rec  # 「未回答」（.miss）は琥珀のまま


def test_answered_at_is_when_the_answer_was_written(tmp_path):
    """「よむ」の並び順の基準。PDF を作らない仕上がりにも付けられる。reading.json が無い古い本は None。"""
    assert web.answered_at(tmp_path) is None
    reading = tmp_path / "reading.json"
    reading.write_text("{}", encoding="utf-8")
    os.utime(reading, (1_700_000_000, 1_700_000_000))
    assert web.answered_at(tmp_path) == web._iso(1_700_000_000)


def test_references_screen_skips_the_source_article_and_stops_at_five(tmp_path):
    from web import read_references

    folder = tmp_path / "本"
    (folder / "references").mkdir(parents=True)
    (folder / "source.json").write_text(json.dumps({"url": "https://example.com/source/"}), "utf-8")
    refs = [{"url": "https://example.com/source", "title": "元記事", "status": "ok"}]
    refs += [{"url": f"https://example.com/{i}", "title": f"文献{i}", "status": "ok"} for i in range(1, 8)]
    (folder / "references" / "a.json").write_text(json.dumps({"references": refs}), "utf-8")
    [got] = read_references(folder)
    assert [x["title"] for x in got["links"]] == [f"文献{i}" for i in range(1, 6)]


def test_delete_pdfs_removes_the_original_and_the_split_pdfs(tmp_path):
    import pipeline

    (tmp_path / "分割").mkdir()
    for path in (tmp_path / "本.pdf", tmp_path / "分割" / "p1-9.pdf"):
        path.write_bytes(b"%PDF")
    (tmp_path / "articles.json").write_text("{}", encoding="utf-8")
    assert pipeline.delete_pdfs(tmp_path) == 2
    assert list(tmp_path.rglob("*.pdf")) == []
    assert (tmp_path / "articles.json").exists()  # PDF 以外は消さない
    assert pipeline.delete_pdfs(tmp_path) == 0


def test_remote_hides_the_video_entrance_and_refuses_direct_calls(monkeypatch):
    """クラウド版は、YouTube に取得元の IP を断られる。入口（ラジオボタン・説明）を出さず、直接呼ばれても断る。"""
    from ui import web_pages

    monkeypatch.delenv("DOPAGAKI_REMOTE", raising=False)
    local = web_pages.render_page("/new", "t")
    assert 'value="video"' in local and "YouTube" in local  # ローカルは、今までどおり
    monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
    for path in ("/new", "/"):
        page = web_pages.render_page(path, "t")
        assert 'value="video"' not in page
        assert "YouTube の動画の URL を送" not in page and "PDF・URL・動画" not in page


def test_parse_url_list_reads_one_url_per_line(monkeypatch):
    monkeypatch.setattr(web.web_to_pdf, "is_public_host", lambda host: host != "localhost")
    text = "﻿# メモ\nhttps://example.com/a\n\nhttps://example.com/b#x\nhttps://example.com/a\nftp://x/y\nhttp://localhost/z\n"
    got = web.parse_url_list(text)
    assert got["urls"] == ["https://example.com/a", "https://example.com/b"]
    assert [x["line"] for x in got["skipped"]] == [5, 6, 7]  # 重複・http でない・公開されていない行を、黙って捨てない


def test_parse_url_list_limits_to_15_and_needs_one(monkeypatch):
    monkeypatch.setattr(web.web_to_pdf, "is_public_host", lambda host: True)
    assert len(web.parse_url_list("\n".join(f"https://example.com/{i}" for i in range(15)))["urls"]) == 15
    with pytest.raises(ValueError, match="15本まで"):
        web.parse_url_list("\n".join(f"https://example.com/{i}" for i in range(16)))
    with pytest.raises(ValueError, match="見つかりません"):
        web.parse_url_list("# だけ\n\n")


def test_url_file_input_is_local_only(monkeypatch):
    from ui import web_pages

    monkeypatch.setattr(web_pages.repo_guard, "is_remote", lambda: False)
    assert 'id="urlfile"' in web_pages.render_page("/new")
    monkeypatch.setattr(web_pages.repo_guard, "is_remote", lambda: True)
    assert 'id="urlfile"' not in web_pages.render_page("/new")


def test_save_url_merge_limit_is_3_unless_from_a_file(tmp_path, monkeypatch):
    monkeypatch.setattr(web.web_to_pdf, "is_public_host", lambda host: True)
    urls = [f"https://example.com/{i}" for i in range(7)]
    with pytest.raises(ValueError, match="3つまで"):
        web.save_url(urls[0], urls=urls, inbox=tmp_path / "in", output=tmp_path / "out")
    name = web.save_url(urls[0], urls=urls, inbox=tmp_path / "in", output=tmp_path / "out", max_urls=web.MAX_URL_FILE)
    assert json.loads(web.web_to_pdf.request_path(tmp_path / "in", name).read_text(encoding="utf-8"))["urls"] == urls


def test_source_urls_of_lists_every_target_url(tmp_path):
    assert web.source_urls_of(tmp_path) == []  # PDF の資料は、出どころが無い
    (tmp_path / "source.json").write_text(json.dumps({"url": "https://example.com/a"}), "utf-8")
    assert web.source_urls_of(tmp_path) == ["https://example.com/a"]
    urls = ["https://example.com/a", "https://example.com/b", "javascript:alert(1)"]
    (tmp_path / "source.json").write_text(json.dumps({"url": urls[0], "urls": urls}), "utf-8")
    assert web.source_urls_of(tmp_path) == urls[:2]  # まとめた資料は、すべて。http(s) 以外は出さない


def test_save_url_asks_before_replacing_a_taken_name(tmp_path, monkeypatch):
    monkeypatch.setattr(web.web_to_pdf, "is_public_host", lambda host: True)
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    monkeypatch.setattr(web, "book_status", lambda folder, has_issue: ("完了", ""))
    monkeypatch.setattr(web, "import_running", lambda: False)
    monkeypatch.setattr("start.open_issues", lambda: {})
    monkeypatch.setattr(web, "REPLACED", tmp_path / "replaced")
    inbox, output = tmp_path / "in", tmp_path / "out"
    book = output / "url" / "a"
    book.mkdir(parents=True)
    (book / "articles.json").write_text("{}", "utf-8")
    with pytest.raises(web.NameTaken) as e:
        web.save_url("https://example.com/a", inbox=inbox, output=output)
    assert (
        e.value.name == "a"
        and "すでに取り込んであります" in e.value.warning
        and "もう一度取り込んで、最初から" in e.value.warning
    )
    assert web.save_url("https://example.com/a", inbox=inbox, output=output, replace=True) == "a"
    assert not book.exists() and list(web.REPLACED.glob("a-*"))  # 古いものは退避して、新しく取り込む
    assert web.web_to_pdf.request_path(inbox, "a").exists()


def _taken_books(tmp_path, monkeypatch, names):
    monkeypatch.setattr(web.web_to_pdf, "is_public_host", lambda host: True)
    monkeypatch.setattr("start.open_issues", lambda: {})
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    monkeypatch.setattr(web, "book_status", lambda folder, has_issue: ("完了", ""))
    monkeypatch.setattr(web, "import_running", lambda: False)
    monkeypatch.setattr(web, "REPLACED", tmp_path / "replaced")
    output = tmp_path / "out"
    for n in names:
        (output / "url" / n).mkdir(parents=True)
        (output / "url" / n / "articles.json").write_text("{}", "utf-8")
    return tmp_path / "in", output


def test_url_conflicts_lists_every_taken_name_at_once(tmp_path, monkeypatch):
    inbox, output = _taken_books(tmp_path, monkeypatch, ["a", "b"])
    items = [{"url": f"https://example.com/{n}"} for n in "abc"] + [{"url": "ftp://x"}]
    assert web.url_conflicts(items, inbox, output) == [{"name": "a", "status": "完了"}, {"name": "b", "status": "完了"}]


def test_replace_taken_clears_all_or_none(tmp_path, monkeypatch):
    inbox, output = _taken_books(tmp_path, monkeypatch, ["a", "b"])
    with pytest.raises(ValueError, match="見つかりません"):  # 同じ名前が無いものが混じっていたら、1つも消さない
        web.replace_taken(["a", "zzz"], inbox, output)
    assert (output / "url" / "a").exists()
    web.replace_taken(["a", "b"], inbox, output)
    assert not (output / "url" / "a").exists() and not (output / "url" / "b").exists()


def test_normalize_url_treats_the_same_page_as_the_same():
    n = web.web_to_pdf.normalize_url
    a = "https://www.freee.co.jp/kb/kb-journal/transportation-expenses/?utm_source=google&utm_medium=organic"
    b = "https://www.freee.co.jp/kb/kb-journal/transportation-expenses"
    assert n(a) == n(b) == b
    assert (
        n("HTTPS://Example.COM/a/?id=7&utm_campaign=x&gclid=1#top") == "https://example.com/a?id=7"
    )  # 内容の違いになる id は残す
    assert n("https://example.com/") == "https://example.com/"  # ルートの / は残す
    assert web.web_to_pdf.parse_url(a + "#x") == b


def test_same_pages_in_one_send_are_found(monkeypatch):
    monkeypatch.setattr(web.web_to_pdf, "is_public_host", lambda host: True)
    a = "https://www.freee.co.jp/kb/transportation-expenses/?utm_source=google&utm_medium=organic"
    items = [
        {"url": a},
        {"url": "https://www.freee.co.jp/kb/transportation-expenses"},
        {"url": "https://example.com/x"},
    ]
    assert web.same_urls(items) == ["https://www.freee.co.jp/kb/transportation-expenses"]
    got = web.parse_url_list(a + "\nhttps://www.freee.co.jp/kb/transportation-expenses\n")
    assert got["urls"] == ["https://www.freee.co.jp/kb/transportation-expenses"] and got["skipped"][0]["line"] == 2


def test_reopen_answers_goes_back_to_the_answering_stage(fake_issue, monkeypatch, tmp_path):
    (srv, calls), state = fake_issue
    monkeypatch.setattr(web.start, "OUTPUT", tmp_path / "output")
    monkeypatch.setattr(web, "issue_number", lambda name: 5)
    monkeypatch.setattr(web, "require_private", lambda: None)
    monkeypatch.setattr(web.MONITOR, "info", lambda: {"working": [], "queued": [], "waiting": [], "kinds": {}})
    folder = tmp_path / "output" / "pdf" / "本"
    plan = json.loads((folder / "articles.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="確定していません"):  # まだ確定していなければ、戻すものが無い
        web.reopen_answers("本")
    plan["split"] = {"approved": ["p1-9", "p10-19"]}
    web.read_answers.write_plan(folder / "articles.json", plan)
    ver = web.issue_io.version(state["body"])
    state["body"] = web.issue_io.toggle(state["body"], check(state, web.START))  # 作業開始OK が付いている
    assert web.read_answers.parse_body(state["body"]).start
    (folder / "highlights").mkdir()
    (folder / "highlights" / "p1-9.json").write_text("{}", "utf-8")
    assert web.approved_of(folder)
    assert web.reopen_answers("本")["ok"]
    assert not web.read_answers.parse_body(state["body"]).start  # 作業開始OK を外した
    assert not web.approved_of(folder)  # 回答待ちに戻る
    assert (folder / "highlights" / "p1-9.json").exists()  # 途中まで選んだ重要箇所は、残す
    assert ver


def test_dev_mode_watches_the_packages_too(tmp_path):
    """開発用の立て直しは、ui/ などの下のコードの変更も拾う（テストと仮想環境は見ない）。"""
    from pathlib import Path

    for name in ("web.py", "ui/web_pages.py", "core/a.py", "tests/test_a.py", ".venv/x.py"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("", encoding="utf-8")
    seen = {Path(f).relative_to(tmp_path).as_posix() for f in web._source_stamp(tmp_path)}
    assert seen == {"web.py", "ui/web_pages.py", "core/a.py"}


def test_set_issue_state_closes_and_reopens_only_summary_issues(tmp_path, monkeypatch):
    """閉じる・再オープンは、資料の名前からサマリー Issue を引く。失敗しても残りは続け、一覧の状態もすぐ変える。"""
    url = "https://github.com/o/r/issues/"
    folder = tmp_path / "output" / "pdf" / "本"
    folder.mkdir(parents=True)
    (folder / "digest.json").write_text('{"issue": 8, "repo": "o/r"}', "utf-8")
    monkeypatch.setattr(web.start, "OUTPUT", tmp_path / "output")
    listed = [{"number": n, "url": f"{url}{n}", "state": "OPEN"} for n in (7, 8, 18)]
    monkeypatch.setattr(web, "_digest_cache", (float("inf"), listed, False))
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[3] == "7":
            raise web.subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(web.subprocess, "run", run)
    result = web.set_issue_state(["本", "サマリー Issue #7", "無い本"], "closed")
    assert result == {"ok": True, "done": ["本"], "failed": ["サマリー Issue #7", "無い本"]}
    assert calls[0] == ["gh", "issue", "close", "8", "--repo", "o/r"]
    states = web.issue_states()[0]
    assert states == {f"{url}7": "open", f"{url}8": "closed", f"{url}18": "open"}  # 番号の末尾が同じ #18 は変えない
    assert web.set_issue_state(["本"], "open")["done"] == ["本"] and calls[-1][2] == "reopen"
    for names, state in (([], "closed"), ("本", "closed"), (["本"], "delete")):
        with pytest.raises(ValueError):
            web.set_issue_state(names, state)


def test_issue_states_look_into_the_repos_recorded_in_digest_json(tmp_path, monkeypatch):
    """作成先の設定が無くても、digest.json に記録したリポジトリのサマリー Issue の状態が分かる。"""
    folder = tmp_path / "output" / "pdf" / "本"
    folder.mkdir(parents=True)
    (folder / "digest.json").write_text('{"issue": 8, "repo": "o/books"}', "utf-8")
    monkeypatch.setattr(web.start, "OUTPUT", tmp_path / "output")
    monkeypatch.delenv("GH_REPO", raising=False)
    monkeypatch.setattr(web, "_digest_cache", None)
    url = "https://github.com/o/books/issues/8"
    monkeypatch.setattr(
        web.digest, "list_issues", lambda repo, known=(): [{"url": url, "state": "OPEN"}] if repo == "o/books" else []
    )
    assert web.issue_states() == ({url: "open"}, False)


@pytest.fixture
def planning_env(tmp_path, monkeypatch):
    """取り込みが動いていて、output には案づくり中の資料、inbox には順番を待つ資料がある。"""
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    inbox.mkdir()
    started = []
    monkeypatch.setattr(web.start, "INBOX", inbox)
    monkeypatch.setattr(web.start, "OUTPUT", output)
    monkeypatch.setattr(web, "REPLACED", tmp_path / "replaced")
    monkeypatch.setattr(web, "import_running", lambda: True)
    monkeypatch.setattr(web, "start_import", lambda: started.append(True) or "取り込みはすでに動いています")
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    monkeypatch.setattr(web.start, "open_issues", lambda: {})
    info = {"working": [], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    monkeypatch.setattr(web.MONITOR, "max_running", 2)

    def plan(name):
        folder = output / "pdf" / name
        folder.mkdir(parents=True)
        (folder / f"{name}.pdf").write_bytes(b"%PDF")
        (folder / "claude-planning").touch()  # start.py が、案を作っている間だけ置く印
        return folder

    return {"inbox": inbox, "output": output, "info": info, "plan": plan, "started": started}


def test_stopping_a_plan_marks_only_that_book(planning_env):
    """案づくりの中断は、印を置くだけ。取り込み全体は止めないし、始め直しもしない。"""
    a, b = planning_env["plan"]("a"), planning_env["plan"]("b")
    assert web.stop_book("a", planning_env["output"])["ok"]
    assert web.stopped_stage(a) == "plan" and not web.stopped_stage(b)
    assert planning_env["started"] == []


def test_a_stopped_plan_can_be_restarted_while_another_import_runs(planning_env):
    folder = planning_env["plan"]("a")
    web.mark_stopped(folder, "plan")
    assert web.resume_book("a", planning_env["output"])["ok"]
    assert (planning_env["inbox"] / "a.pdf").is_file() and not folder.exists()


def test_a_plan_in_progress_can_be_stopped_and_then_cancelled(planning_env, tmp_path, monkeypatch):
    """案づくり中の資料は、「中断」のあと「取りやめる」で、取り込みが動いていても片づけられる。"""
    monkeypatch.setattr(web, "CANCELLED", tmp_path / "cancelled")

    def no_issue(name):
        raise web.IssueGone(name)

    monkeypatch.setattr(web, "issue_number", no_issue)
    folder = planning_env["plan"]("a")
    web.stop_book("a", planning_env["output"])
    [book] = web.status_payload(planning_env["output"], planning_env["inbox"])["books"]
    assert book["label"] == "中断" and book["cancelable"]
    assert web.cancel_book("a", planning_env["output"], planning_env["inbox"])["ok"]
    assert not folder.exists()


def test_inbox_items_are_queued_when_both_slots_are_planning(planning_env):
    (planning_env["inbox"] / "c.pdf").write_bytes(b"%PDF")
    web.web_to_pdf.write_request(planning_env["inbox"], "d", "https://example.com/d")

    def waiting():
        books = web.status_payload(planning_env["output"], planning_env["inbox"])["books"]
        return {b["name"]: (b.get("queued", False), b["detail"]) for b in books if b["name"] in ("c", "d")}

    planning_env["plan"]("a")
    assert [q for q, _ in waiting().values()] == [False, False]  # 空きが1つある
    planning_env["plan"]("b")
    text = "順番待ちです。ほかの資料の案ができ次第、始めます"
    assert waiting() == {"c": (True, text), "d": (True, text)}


def test_the_queue_message_of_a_work_tells_the_real_limit(planning_env):
    folder = planning_env["plan"]("a")
    (folder / "articles.json").write_text(json.dumps({"split": {}, "articles": []}), "utf-8")
    planning_env["info"]["queued"] = ["a"]
    [book] = web.status_payload(planning_env["output"], planning_env["inbox"])["books"]
    assert book["label"] == "順番待ち" and "同時に進められるのは2件まで" in book["detail"]


def test_parse_url_list_groups_urls_between_delimiter_lines(monkeypatch):
    monkeypatch.setattr(web.web_to_pdf, "is_public_host", lambda host: True)
    a, b, c = "https://example.com/a", "https://example.com/b", "https://example.com/c"
    got = web.parse_url_list(f"===\n{a}\n{b}\n=====\n# メモ\n{c}\n===\n")
    assert got["groups"] == [[a, b], [c]] and got["urls"] == [a, b, c]  # 空のまとまりは、数えない
    assert web.parse_url_list(f"{a}\n{b}\n")["groups"] is None  # 区切りが無ければ、今までどおり


def test_parse_url_list_refuses_more_than_three_urls_in_one_group(monkeypatch):
    monkeypatch.setattr(web.web_to_pdf, "is_public_host", lambda host: True)
    lines = [f"https://example.com/{i}" for i in range(10)]
    ok = "\n".join(lines[:3] + ["==="] + lines[3:6])
    assert [len(g) for g in web.parse_url_list(ok)["groups"]] == [3, 3]
    bad = "\n".join(lines[:2] + ["==="] + lines[2:6] + ["==="] + lines[6:10])
    with pytest.raises(ValueError, match="3つまで.*2つ目のまとまりに4つ、3つ目のまとまりに4つ"):
        web.parse_url_list(bad)


def test_references_screen_is_newest_first_and_shows_the_year_and_month(tmp_path):
    from web import read_references

    folder = tmp_path / "本"
    (folder / "references").mkdir(parents=True)
    refs = [
        {"url": "https://e.com/1", "title": "日付なし", "status": "ok"},
        {"url": "https://e.com/2", "title": "更新だけ", "status": "ok", "updated": "2024-11"},
        {"url": "https://e.com/3", "title": "新しい", "status": "ok", "published": "2026-09", "kind": "paper"},
        {"url": "https://e.com/4", "title": "壊れた値", "status": "ok", "published": 2026},
    ]
    (folder / "references" / "a.json").write_text(json.dumps({"references": refs}), "utf-8")
    [got] = read_references(folder)
    assert [(x["title"], x["kind"]) for x in got["links"]] == [
        ("新しい", "論文・2026-09"),
        ("更新だけ", "2024-11更新"),
        ("日付なし", ""),
        ("壊れた値", ""),
    ]


def test_replacing_with_a_non_pdf_keeps_the_old_book(server, monkeypatch, tmp_path):
    srv, started = server
    folder = tmp_path / "output" / "pdf" / "本"
    folder.mkdir(parents=True)
    (folder / "本.pdf").write_bytes(b"%PDF-old")
    monkeypatch.setattr(web, "REPLACED", tmp_path / "replaced")
    monkeypatch.setattr(web.start, "open_issues", lambda: {})
    body, ctype = multipart("本.pdf", b"not pdf")
    headers = {"Content-Type": ctype, "Content-Length": str(len(body)), "X-Token": web.TOKEN, "X-Replace": "1"}
    status, _ = request(srv, "POST", "/upload", body, headers)
    assert status == 400 and started == []
    assert (folder / "本.pdf").read_bytes() == b"%PDF-old"  # 断るときは、前の資料に手を付けない


LINKED = [{"issue": 1, "url": "https://github.com/o/r/issues/1", "title": "a", "created": "2026-01-01"}]
PARENTED = {"name": "親", "title": "親", "digest_url": "https://github.com/o/r/issues/1", "question_url": None}


@pytest.mark.parametrize("kind", ["link", "parent"])
def test_text_import_has_its_sidecar_before_the_request_appears(server, monkeypatch, tmp_path, kind):
    """取り込みが動いていると、依頼が現れた瞬間に拾う。つなぎ先・続きの元は、その前に置いてある。"""
    srv, _ = server
    monkeypatch.setattr(web, "resolve_links", lambda names: LINKED if kind == "link" else [])
    monkeypatch.setattr(web, "resolve_parent", lambda name, links=None: PARENTED if kind == "parent" else None)
    seen = []
    real = web.web_to_pdf.write_request

    def spy(inbox, name, *args, **kwargs):
        seen.append((inbox / f"{name}.{kind}.json").is_file())
        return real(inbox, name, *args, **kwargs)

    monkeypatch.setattr(web.web_to_pdf, "write_request", spy)
    status, resp = post_json(srv, "/api/text", {"text": "本文です。" * 20, "from": "paste", "name": "メモ"})
    assert status == 200 and resp["ok"]
    assert seen == [True]


def test_uploaded_pdf_has_its_sidecars_before_it_appears(server, monkeypatch, tmp_path):
    srv, _ = server
    monkeypatch.setattr(web, "resolve_links", lambda names: LINKED)
    monkeypatch.setattr(web, "resolve_parent", lambda name, links=None: None)
    upload_id = "0" * 32
    web.save_chunk(upload_id, 0, b"%PDF-1.4 x")
    seen = []
    real = web.start.move_file

    def spy(src, dst):
        seen.append([dst.with_name(dst.stem + s).is_file() for s in (web.start.LINK, web.start.SUPPLEMENTS)])
        real(src, dst)

    monkeypatch.setattr(web.start, "move_file", spy)
    sent = {"id": upload_id, "name": "本.pdf", "size": 10, "chunks": 1, "refs": ["https://example.com/a"]}
    status, resp = post_json(srv, "/upload-finish", sent)
    assert status == 200 and resp["ok"]
    assert seen == [[True, True]]


def test_issue_list_gives_up_when_gh_hangs(monkeypatch):
    """gh が固まっても、状況の表示が止まらない。"""
    asked = []

    def hang(cmd, **kwargs):
        asked.append(kwargs.get("timeout"))
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(web, "_issue_cache", (float("-inf"), {}, ""))
    monkeypatch.setattr(web.subprocess, "run", hang)
    assert web.issues_info() == ({}, "")
    assert asked and asked[0]
