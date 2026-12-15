"""分割アップロードと、成果物のダウンロードのテスト（Cloud Run の 32 MiB の制限を超える PDF を送るため）。"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import web

ID = "a" * 32


def pdf_bytes(size: int) -> bytes:
    return b"%PDF-1.7\n" + os.urandom(size - 9)


def send_all(inbox: Path, data: bytes, upload_id: str = ID, chunk: int = 1000) -> int:
    n = 0
    for i in range(0, len(data), chunk):
        web.save_chunk(upload_id, n, data[i : i + chunk], inbox)
        n += 1
    return n


# ---- 関数 ----


def test_chunks_are_reassembled_into_the_original_pdf(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    data = pdf_bytes(3500)
    n = send_all(inbox, data)
    dest = web.finish_upload(ID, "本.pdf", len(data), n, inbox=inbox, output=output)
    assert dest == inbox / "本.pdf" and dest.read_bytes() == data  # 元とまったく同じ
    assert not (inbox / web.PARTS / ID).exists()  # 断片は片付く


def test_retrying_the_same_chunk_overwrites_it(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    data = pdf_bytes(2500)
    web.save_chunk(ID, 0, b"broken", inbox)
    n = send_all(inbox, data)  # 0 番を、正しい中身で送り直す
    assert web.finish_upload(ID, "本.pdf", len(data), n, inbox=inbox, output=output).read_bytes() == data


def test_missing_chunk_or_wrong_size_places_nothing(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    data = pdf_bytes(3500)
    n = send_all(inbox, data)
    (inbox / web.PARTS / ID / "00001").unlink()
    with pytest.raises(ValueError, match="届いていない断片"):
        web.finish_upload(ID, "本.pdf", len(data), n, inbox=inbox, output=output)
    web.save_chunk(ID, 1, b"x" * 10, inbox)  # 短い断片
    with pytest.raises(ValueError, match="大きさが"):
        web.finish_upload(ID, "本.pdf", len(data), n, inbox=inbox, output=output)
    assert not (inbox / "本.pdf").exists()


def test_not_a_pdf_and_too_big_are_refused(tmp_path, monkeypatch):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    n = send_all(inbox, b"not a pdf" * 200)
    with pytest.raises(ValueError, match="PDF ではない"):
        web.finish_upload(ID, "本.pdf", 1800, n, inbox=inbox, output=output)
    monkeypatch.setattr(web, "MAX_UPLOAD", 1000)
    with pytest.raises(ValueError, match="大きすぎます"):
        web.finish_upload(ID, "本.pdf", 1001, 2, inbox=inbox, output=output)


@pytest.mark.parametrize("bad", ["", "../x", "A" * 32, "a" * 31, "a" * 33, "a/" + "b" * 30])
def test_upload_id_must_be_32_hex_digits(tmp_path, bad):
    with pytest.raises(ValueError, match="ID"):
        web.save_chunk(bad, 0, b"x", tmp_path)


def test_chunk_number_and_size_are_checked(tmp_path):
    with pytest.raises(ValueError, match="番号"):
        web.save_chunk(ID, -1, b"x", tmp_path)
    with pytest.raises(ValueError, match="大きさ"):
        web.save_chunk(ID, 0, b"", tmp_path)
    with pytest.raises(ValueError, match="大きさ"):
        web.save_chunk(ID, 0, b"x" * (web.CHUNK_MAX + 1), tmp_path)


def test_an_existing_name_is_refused_like_the_plain_upload(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    inbox.mkdir()
    (inbox / "本.pdf").write_bytes(b"%PDF-old")
    data = pdf_bytes(2500)
    n = send_all(inbox, data)
    with pytest.raises(ValueError, match="すでに"):
        web.finish_upload(ID, "本.pdf", len(data), n, inbox=inbox, output=output)
    assert (inbox / "本.pdf").read_bytes() == b"%PDF-old"  # 上書きしない


def test_stale_parts_are_purged_but_fresh_ones_stay(tmp_path):
    old, fresh = tmp_path / web.PARTS / ("b" * 32), tmp_path / web.PARTS / ("c" * 32)
    for d in (old, fresh):
        d.mkdir(parents=True)
    past = time.time() - web.PARTS_MAX_AGE - 10
    os.utime(old, (past, past))
    web.purge_stale_parts(tmp_path)
    assert not old.exists() and fresh.exists()


# ---- ダウンロード ----


def make_book(output: Path, name: str = "本") -> Path:
    marked = output / "pdf" / name / "マーカー付き"
    marked.mkdir(parents=True)
    (marked / "第1章.pdf").write_bytes(b"%PDF-marked")
    (marked / "メモ.txt").write_text("pdf ではない", encoding="utf-8")
    (output / "pdf" / name / "articles.json").write_text("{}", encoding="utf-8")
    return marked / "第1章.pdf"


def test_download_path_allows_only_marked_pdfs(tmp_path):
    pdf = make_book(tmp_path)
    assert web.download_path("本", "第1章.pdf", tmp_path) == pdf
    for book, name in [("本", "メモ.txt"), ("本", "articles.json"), ("本", "無い.pdf"), ("無い本", "第1章.pdf")]:
        with pytest.raises(ValueError, match="見つかりません"):
            web.download_path(book, name, tmp_path)
    for book, name in [("..", "x.pdf"), ("本", "../articles.json"), ("本", "a/b.pdf"), ("本", "..")]:
        with pytest.raises(ValueError):
            web.download_path(book, name, tmp_path)


def test_marked_pdfs_lists_only_pdfs(tmp_path):
    make_book(tmp_path)
    assert [p.name for p in web.marked_pdfs(tmp_path / "pdf" / "本")] == ["第1章.pdf"]
    assert web.marked_pdfs(tmp_path / "無い") == []


# ---- 実際にサーバーを立てて、書籍サイズの PDF を送る ----


@pytest.fixture
def server(tmp_path, monkeypatch):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    inbox.mkdir()
    output.mkdir()
    monkeypatch.setattr(web.start, "INBOX", inbox)
    monkeypatch.setattr(web.start, "OUTPUT", output)
    started = []
    monkeypatch.setattr(web, "start_import", lambda: started.append(1) or "ok")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(web, "ALLOWED_HOSTS", {f"127.0.0.1:{port}"})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield {"base": f"http://127.0.0.1:{port}", "inbox": inbox, "output": output, "started": started}
    srv.shutdown()
    srv.server_close()


def call(base: str, path: str, data: bytes | None = None, headers: dict | None = None):
    req = urllib.request.Request(
        base + path, data=data, headers=headers or {}, method="POST" if data is not None else "GET"
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def test_a_45mb_book_goes_through_in_16mb_pieces(server):
    """Cloud Run の 32 MiB を超える PDF を、16MB ずつ送って、元と同じ PDF になる。"""
    base = server["base"]
    data = pdf_bytes(45 * 1024 * 1024)
    chunk = 16 * 1024 * 1024
    pieces = [data[i : i + chunk] for i in range(0, len(data), chunk)]
    assert len(pieces) == 3
    for i, piece in enumerate(pieces):
        headers = {
            "X-Token": web.TOKEN,
            "X-Upload-Id": ID,
            "X-Chunk-Index": str(i),
            "Content-Type": "application/octet-stream",
        }
        code, body, _ = call(base, "/upload-chunk", piece, headers)
        assert code == 200 and json.loads(body)["ok"], body
    meta = {"id": ID, "name": "書籍.pdf", "size": len(data), "chunks": len(pieces), "replace": False}
    code, body, _ = call(
        base, "/upload-finish", json.dumps(meta).encode(), {"X-Token": web.TOKEN, "Content-Type": "application/json"}
    )
    assert code == 200 and json.loads(body) == {"ok": True, "name": "書籍.pdf"}
    assert (server["inbox"] / "書籍.pdf").read_bytes() == data
    assert server["started"] == [1]  # 取り込みも始まる


def test_a_wrong_token_or_content_type_is_refused(server):
    base = server["base"]
    ok = {"X-Upload-Id": ID, "X-Chunk-Index": "0", "Content-Type": "application/octet-stream"}
    assert call(base, "/upload-chunk", b"x", {**ok, "X-Token": "wrong"})[0] == 403
    code, body, _ = call(base, "/upload-finish", b"{}", {"X-Token": web.TOKEN, "Content-Type": "text/plain"})
    assert code == 415  # JSON の API は、Content-Type も見る


def test_download_serves_the_pdf_as_an_attachment_and_nothing_else(server):
    make_book(server["output"])
    base = server["base"]
    code, body, headers = call(base, "/files/%E6%9C%AC/%E7%AC%AC1%E7%AB%A0.pdf")
    assert code == 200 and body == b"%PDF-marked"
    assert headers["Content-Type"] == "application/pdf" and headers["Content-Disposition"].startswith("attachment")
    assert call(base, "/files/%E6%9C%AC/articles.json")[0] == 400
    assert call(base, "/files/%E6%9C%AC/..%2Farticles.json")[0] == 400
    assert call(base, "/files/%E6%9C%AC")[0] == 400


def test_download_opens_inline_only_when_asked(server):
    make_book(server["output"])
    code, body, headers = call(server["base"], "/files/%E6%9C%AC/%E7%AC%AC1%E7%AB%A0.pdf?inline=1")
    assert code == 200 and body == b"%PDF-marked"
    assert headers["Content-Disposition"].startswith("inline")


def test_reference_urls_ride_along_with_the_pdf_into_the_work_folder(tmp_path):
    """PDF に添えた参考資料の URL は、inbox で PDF の隣に置かれ、取り込みで作業フォルダの supplements.json になる。"""
    import start

    inbox, output = tmp_path / "inbox", tmp_path / "output"
    data = pdf_bytes(2500)
    n = send_all(inbox, data)
    refs = ["https://example.com/a", "https://example.com/a/", "https://example.com/b"]  # 同じページは1つにする
    dest = web.finish_upload(ID, "本.pdf", len(data), n, inbox=inbox, output=output, refs=refs)
    side = inbox / f"本{start.SUPPLEMENTS}"
    assert json.loads(side.read_text(encoding="utf-8"))["urls"] == ["https://example.com/a", "https://example.com/b"]
    moved = start.move_to_output(dest, output)
    assert json.loads((moved.parent / "supplements.json").read_text(encoding="utf-8"))["urls"][0].startswith("https")
    assert not side.exists()


def test_bad_reference_urls_stop_the_upload_before_anything_is_placed(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    data = pdf_bytes(2500)
    n = send_all(inbox, data)
    with pytest.raises(ValueError, match="参考資料"):
        web.finish_upload(ID, "本.pdf", len(data), n, inbox=inbox, output=output, refs=["ftp://x.example/a"])
    with pytest.raises(ValueError, match="3つまで"):
        web.finish_upload(ID, "本.pdf", len(data), n, inbox=inbox, output=output, refs=["https://a.example/"] * 4)
    assert not (inbox / "本.pdf").exists()


def test_links_to_summarized_books_ride_along_and_reach_the_digest(tmp_path, monkeypatch):
    """「選んだものをまとめる」の先は、作成日の古い順に並び、取り込みで link.json になり、新しい Issue の本文に出る。"""
    import digest
    import start

    inbox, output = tmp_path / "inbox", tmp_path / "output"
    for name, number in (("新しい資料", 9), ("古い資料", 7)):
        folder = output / "pdf" / name
        folder.mkdir(parents=True)
        (folder / "digest.json").write_text(json.dumps({"issue": number}), encoding="utf-8")
    monkeypatch.setattr(web, "issues_info", lambda: ({}, "https://github.com/o/r"))
    monkeypatch.setattr(
        web,
        "digest_issues",
        lambda: (
            [
                {
                    "number": 9,
                    "url": "https://github.com/o/r/issues/9",
                    "createdAt": "2026-12-05T00:00:00Z",
                    "title": "サマリー: 新",
                },
                {
                    "number": 7,
                    "url": "https://github.com/o/r/issues/7",
                    "createdAt": "2026-10-01T00:00:00Z",
                    "title": "サマリー: 古",
                },
            ],
            False,
        ),
    )
    links = web.resolve_links(["新しい資料", "古い資料"], output)
    assert [x["issue"] for x in links] == [7, 9] and links[0]["created"] == "2026-10-01"  # 古い順
    with pytest.raises(ValueError, match="見つからない"):
        web.resolve_links(["存在しない"], output)
    with pytest.raises(ValueError, match="5件まで"):
        web.resolve_links([f"n{i}" for i in range(6)], output)
    assert web.resolve_links([], output) == []  # 付けないときは、何もしない
    web.attach_link("まとめ", links, inbox)
    pdf = inbox / "まとめ.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    moved = start.move_to_output(pdf, output)
    assert [x["issue"] for x in digest.read_link(moved.parent)] == [7, 9] and not (
        inbox / f"まとめ{start.LINK}"
    ).exists()
    plan = {"articles": [{"id": "a1", "name": "記事", "title": "記事", "target": True}]}
    body = digest.render_body(plan, None, link=links)
    assert "- つなぎ先: https://github.com/o/r/issues/7（古い資料、作成日 2026-10-01）" in body


def test_merging_without_new_information_builds_one_text_from_the_issues(tmp_path):
    """新しい情報なしの「まとめる」は、Issue の中身を、作成日の古い順に、Issue ごとの章にして取り込む。"""
    links = [
        {"issue": 7, "url": "https://github.com/o/r/issues/7", "title": "古い", "created": "2026-10-01"},
        {"issue": 9, "url": "https://github.com/o/r/issues/9", "title": "新しい", "created": "2026-12-05"},
    ]
    issues = {
        links[0]["url"]: {
            "title": "サマリー: 古い",
            "body": "## 対象\n- 記事A",
            "comments": [{"body": "<!-- claude -->\n要約です"}],
        },
        links[1]["url"]: {"title": "サマリー: 新しい", "body": "本文", "comments": []},
    }
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    name = web.save_merge(links, "", inbox, output, fetch=lambda url: issues[url])
    request = json.loads(web.web_to_pdf.request_path(inbox, name).read_text(encoding="utf-8"))
    text = request["text"]
    assert text.index("# 古い（作成日: 2026-10-01）") < text.index("# 新しい（作成日: 2026-12-05）")  # 古い順
    assert "要約です" in text and "<!-- claude -->" not in text and "### 対象" in text  # 中身の見出しは一段下げる
    assert name.startswith("まとめ")
    with pytest.raises(ValueError, match="2件以上"):
        web.save_merge(links[:1], "", inbox, output)
