"""Web ページの URL を PDF にして取り込む部分のテスト。"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pymupdf
import pytest

import start
import web
import web_to_pdf


def test_parse_url_accepts_only_plain_http_urls():
    assert web_to_pdf.parse_url(" https://example.com/a#top ") == "https://example.com/a"
    for bad in ("", "ftp://example.com/a", "file:///etc/passwd", "javascript:alert(1)", "https://u:p@example.com/"):
        with pytest.raises(ValueError):
            web_to_pdf.parse_url(bad)
    with pytest.raises(ValueError):
        web_to_pdf.parse_url("https://example.com/" + "a" * web_to_pdf.MAX_URL)


def test_name_from_url():
    f = web_to_pdf.name_from_url
    assert f("https://www.anthropic.com/engineering/redesigning-source-control-at-anthropic") == (
        "redesigning-source-control-at-anthropic"
    )
    assert f("https://example.com/posts/hello.html") == "hello"
    assert f("https://example.com/") == "example.com"
    assert "/" not in f("https://example.com/a%2Fb")


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "169.254.169.254", "10.0.0.5", "192.168.1.1", "::1"])
def test_internal_hosts_are_not_public(host):
    assert web_to_pdf.is_public_host(host) is False


def test_unresolvable_host_is_not_public():
    assert web_to_pdf.is_public_host("no-such-host.invalid") is False


def test_save_url_puts_a_pending_mark_and_refuses_duplicates(tmp_path, monkeypatch):
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    assert web.save_url("https://example.com/posts/a", "", inbox, output) == "a"
    assert json.loads((inbox / "a.url.json").read_text(encoding="utf-8")) == {"url": "https://example.com/posts/a"}
    with pytest.raises(ValueError, match="すでに"):
        web.save_url("https://example.com/posts/a", "", inbox, output)
    assert web.save_url("https://example.com/posts/a", "別名", inbox, output) == "別名"


def test_save_url_refuses_internal_addresses(tmp_path):
    with pytest.raises(ValueError, match="開けません"):
        web.save_url("http://169.254.169.254/latest/meta-data/", "", tmp_path / "inbox", tmp_path / "output")
    assert not (tmp_path / "inbox").exists()


def test_failed_conversion_moves_the_mark_aside_and_resending_clears_it(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    web_to_pdf.write_request(inbox, "a", "https://example.com/a")

    def broken(url, name, inbox, output):
        raise web_to_pdf.ConvertError("ページを開けませんでした（HTTP 404）")

    assert web_to_pdf.convert_pending(inbox, output, broken) == [("a", "ページを開けませんでした（HTTP 404）")]
    assert not web_to_pdf.pending_requests(inbox)
    [(name, error, failed_at)] = web_to_pdf.failed_requests(inbox)
    assert (name, error) == ("a", "ページを開けませんでした（HTTP 404）")
    assert datetime.fromisoformat(failed_at)
    later = datetime.now().astimezone() + web_to_pdf.FAILED_KEEP + timedelta(hours=1)
    assert not web_to_pdf.failed_requests(inbox, now=later)  # 期間を過ぎた印は消える
    assert not (inbox / web_to_pdf.FAILED / "a.url.json").exists()
    web_to_pdf.write_request(inbox, "a", "https://example.com/a")
    web_to_pdf.convert_pending(inbox, output, broken)
    web_to_pdf.write_request(inbox, "a", "https://example.com/a")  # 送り直し
    assert not web_to_pdf.failed_requests(inbox)


def test_one_failure_does_not_stop_the_others(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    web_to_pdf.write_request(inbox, "bad", "https://example.com/bad")
    web_to_pdf.write_request(inbox, "good", "https://example.com/good")

    def fake(url, name, inbox, output):
        if name == "bad":
            raise web_to_pdf.ConvertError("x")
        (inbox / f"{name}.pdf").write_bytes(b"%PDF")

    results = dict(web_to_pdf.convert_pending(inbox, output, fake))
    assert results == {"bad": "x", "good": None}
    assert (inbox / "good.pdf").exists() and not web_to_pdf.request_path(inbox, "good").exists()


def test_pending_marks_count_as_inbox_work_and_show_in_status(tmp_path, monkeypatch):
    monkeypatch.setattr(start, "INBOX", tmp_path / "inbox")
    assert not start.has_inbox_work()
    web_to_pdf.write_request(tmp_path / "inbox", "a", "https://example.com/a")
    assert start.has_inbox_work()
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    books = web.status_payload(tmp_path / "output", tmp_path / "inbox")["books"]
    assert [(b["name"], b["label"]) for b in books] == [("a", "取り込み中")]


def test_import_that_is_not_running_is_shown_as_stalled_after_a_grace_period(tmp_path, monkeypatch):
    """取り込みが動いていないのに、受け取ったものが残っているときは、回る印を出さず、止まっていると知らせる。"""
    inbox = tmp_path / "inbox"
    path = web_to_pdf.write_request(inbox, "a", "https://example.com/a")
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))

    def book(running):
        monkeypatch.setattr(web, "import_running", lambda: running)
        return web.status_payload(tmp_path / "output", inbox)["books"][0]

    assert "stalled" not in book(False)  # 受け取った直後は、動き出すまで待つ
    old = path.stat().st_mtime - web.STALL_GRACE - 1
    os.utime(path, (old, old))
    assert book(False)["stalled"] is True and "再開" in book(False)["detail"]
    assert "stalled" not in book(True)  # 動いているなら、古い依頼でも止まっていない


def test_convert_makes_a_pdf_with_bookmarks_and_source(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    html = (
        '<html><head><meta charset="utf-8"></head><body>'
        "<h1>はじめに</h1><p>本文です。</p><h2>次の節</h2><p>続きです。</p></body></html>"
    )
    (site / "a.html").write_text(html, encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)  # ローカルのテスト用サーバーだけ許す
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    try:
        dest = web_to_pdf.convert(f"http://127.0.0.1:{server.server_port}/a.html", "a", inbox, output)
    except web_to_pdf.ConvertError as e:
        if "Executable doesn't exist" in str(e):
            pytest.skip("Chromium が入っていません（uv run playwright install chromium）")
        raise
    finally:
        server.shutdown()
    with pymupdf.open(dest) as doc:
        assert "本文です" in doc[0].get_text()
        assert [t for _, t, _ in doc.get_toc()] == ["はじめに", "次の節"]
    assert json.loads((output / "url" / "a" / "source.json").read_text(encoding="utf-8"))["url"].endswith("/a.html")
    assert not (inbox / "a.pdf.tmp").exists()


def test_convert_blocks_internal_requests_made_by_the_page(tmp_path, monkeypatch):
    """公開ページのふりをして、内部アドレスの画像を読ませようとしても、その要求は通らない。"""
    seen: list[str] = []
    hosts = {"public.test": True}
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda h: seen.append(h) or hosts.get(h, False))
    with pytest.raises(web_to_pdf.ConvertError, match="開けません"):
        web_to_pdf.convert("http://169.254.169.254/", "x", tmp_path / "inbox", tmp_path / "output")
    assert not (tmp_path / "inbox" / "x.pdf").exists()


def test_convert_works_for_pages_whose_network_never_goes_idle(tmp_path, monkeypatch):
    """解析・動画などで通信が止まないページ（Google のブログなど）でも、PDF にできる。"""
    site = tmp_path / "site"
    site.mkdir()
    html = (
        '<html><head><meta charset="utf-8"></head><body><h1>通信が止まらないページ</h1><p>本文です。</p>'
        "<script>setInterval(()=>fetch('/p.txt?'+Date.now()),150)</script></body></html>"
    )
    (site / "a.html").write_text(html, encoding="utf-8")
    (site / "p.txt").write_text("x", encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    try:
        dest = web_to_pdf.convert(
            f"http://127.0.0.1:{server.server_port}/a.html", "a", tmp_path / "inbox", tmp_path / "output"
        )
    except web_to_pdf.ConvertError as e:
        if "Executable doesn't exist" in str(e):
            pytest.skip("Chromium が入っていません（uv run playwright install chromium）")
        raise
    finally:
        server.shutdown()
    with pymupdf.open(dest) as doc:
        assert "本文です" in doc[0].get_text()


def test_convert_works_for_pages_that_reload_themselves_after_loading(tmp_path, monkeypatch):
    """同じ URL を読み込み直し続けるページ（広告のスクリプトなど）でも、PDF にできる。"""
    site = tmp_path / "site"
    site.mkdir()
    html = (
        '<html><head><meta charset="utf-8"></head><body><h1>読み込み直すページ</h1><p>本文です。</p>'
        '<div style="height:20000px"></div>'  # スクロールに時間がかかる長さ。その途中で、読み込み直す
        "<script>setTimeout(()=>location.reload(),500)</script></body></html>"
    )
    (site / "a.html").write_text(html, encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    try:
        dest = web_to_pdf.convert(
            f"http://127.0.0.1:{server.server_port}/a.html", "a", tmp_path / "inbox", tmp_path / "output"
        )
    except web_to_pdf.ConvertError as e:
        if "Executable doesn't exist" in str(e):
            pytest.skip("Chromium が入っていません（uv run playwright install chromium）")
        raise
    finally:
        server.shutdown()
    with pymupdf.open(dest) as doc:
        assert "本文です" in doc[0].get_text()


def test_chrome_endpoint_is_local_only_and_off_by_default(monkeypatch):
    monkeypatch.delenv("DOPAGAKI_CHROME_CDP", raising=False)
    assert web_to_pdf.chrome_endpoint() is None  # 未設定なら、ふつうの（ログインしていない）ブラウザ
    monkeypatch.setenv("DOPAGAKI_CHROME_CDP", "http://127.0.0.1:9333")
    monkeypatch.setattr(web_to_pdf.repo_guard, "is_remote", lambda: False)
    assert web_to_pdf.chrome_endpoint() == "http://127.0.0.1:9333"
    monkeypatch.setenv("DOPAGAKI_CHROME_CDP", "http://example.com:9333")
    with pytest.raises(web_to_pdf.ConvertError):
        web_to_pdf.chrome_endpoint()  # 外の接続先には、つながない
    monkeypatch.setenv("DOPAGAKI_CHROME_CDP", "http://127.0.0.1:9333")
    monkeypatch.setattr(web_to_pdf.repo_guard, "is_remote", lambda: True)
    assert web_to_pdf.chrome_endpoint() is None  # リモートでは使わない


@pytest.mark.parametrize(
    ("raw", "expect"),
    [
        ("Page.goto: net::ERR_NAME_NOT_RESOLVED at https://example.invalid/", "アドレスが見つかりません"),
        ("Page.goto: Timeout 30000ms exceeded.", "時間がかかりすぎました"),
        ("Page.goto: net::ERR_CONNECTION_REFUSED at https://x/", "つながりませんでした"),
        ("Page.goto: net::ERR_CERT_AUTHORITY_INVALID at https://x/", "証明書"),
        ("BrowserType.launch: Executable doesn't exist at C:/x/chrome.exe", "ブラウザが使えません"),
        ("なにか知らない例外", "原因は分かりません"),
    ],
)
def test_browser_errors_become_plain_reasons_without_the_exception_text(raw, expect):
    reason = web_to_pdf.explain_browser_error(raw)
    assert expect in reason
    assert "net::" not in reason and "Page.goto" not in reason and "C:\\" not in reason


def test_internal_errors_are_not_shown_on_the_screen(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    web_to_pdf.write_request(inbox, "k", "https://example.com/k")

    def broken(url, name, inbox, output):
        raise PermissionError(13, "Permission denied", "C:/Users/me/inbox/k.pdf")

    [(name, reason)] = web_to_pdf.convert_pending(inbox, output, broken)
    assert "C:\\" not in reason and "Errno" not in reason and "もう一度" in reason
    [(_, shown, _)] = web_to_pdf.failed_requests(inbox)
    assert shown == reason  # 画面に出る表示も、同じ文


def test_a_site_that_cuts_the_automated_connection_is_told_what_to_do_next():
    """ERR_HTTP2_PROTOCOL_ERROR は、待っても直らないことが多い。次にすることを書く。"""
    reason = web_to_pdf.explain_browser_error("Page.goto: net::ERR_HTTP2_PROTOCOL_ERROR at https://example.com/")
    assert "自動での読み込み" in reason and "「テキスト」" in reason and "時間をおいて" not in reason


@pytest.mark.parametrize("fails", [False, True])
def test_a_request_cancelled_during_conversion_leaves_nothing(tmp_path, fails):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    mark = web_to_pdf.write_request(inbox, "a", "https://example.com/a")

    def converter(url, name, inbox, output):
        mark.unlink()  # 変換している間に、画面で「取りやめる」
        if fails:
            raise web_to_pdf.ConvertError("開けません")
        (inbox / f"{name}.pdf").write_bytes(b"%PDF")
        (output / "url" / name).mkdir(parents=True)

    assert web_to_pdf.convert_pending(inbox, output, converter) == []
    assert not (inbox / "a.pdf").exists() and not (output / "url" / "a").exists()
    assert not web_to_pdf.failed_requests(inbox)


def test_a_request_cancelled_before_its_turn_is_skipped(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    web_to_pdf.write_request(inbox, "a", "https://example.com/a")
    second = web_to_pdf.write_request(inbox, "b", "https://example.com/b")
    converted = []

    def converter(url, name, inbox, output):
        converted.append(name)
        second.unlink()

    assert web_to_pdf.convert_pending(inbox, output, converter) == [("a", None)]
    assert converted == ["a"] and not web_to_pdf.failed_requests(inbox)


def test_a_request_resent_during_conversion_keeps_the_new_one(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    mark = web_to_pdf.write_request(inbox, "a", "https://example.com/old")

    def converter(url, name, inbox, output):
        web_to_pdf.write_request(inbox, name, "https://example.com/new")
        (inbox / f"{name}.pdf").write_bytes(b"%PDF")

    assert web_to_pdf.convert_pending(inbox, output, converter) == []
    assert not (inbox / "a.pdf").exists() and "new" in mark.read_text(encoding="utf-8")


def test_convert_with_several_urls_records_where_each_url_starts(tmp_path, monkeypatch):
    """つないだ PDF の中で、各 URL が何ページ目から始まるかを source.json に残す（分け方の区切りに使う。#187）。"""
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda host: True)
    pages = {"https://a.example/x": 3, "https://b.example/y": 2}

    def fake_render(url, dest):
        with pymupdf.open() as doc:
            for _ in range(pages[url]):
                doc.new_page()
            doc.save(dest)

    monkeypatch.setattr(web_to_pdf, "render", fake_render)
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    web_to_pdf.convert("https://a.example/x", "ab", inbox, output, urls=list(pages))
    source = json.loads((output / "url" / "ab" / "source.json").read_text(encoding="utf-8"))
    assert source["starts"] == [1, 4]
