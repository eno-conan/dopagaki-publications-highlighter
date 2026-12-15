"""本ごとの一括ダウンロード（zip）と、チャンク転送のテスト。"""

from __future__ import annotations

import io
import json
import threading
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import web
from core import usage


def make_book(output: Path, name: str = "本", files: dict[str, bytes] | None = None) -> Path:
    marked = output / "pdf" / name / "マーカー付き"
    marked.mkdir(parents=True)
    for fn, data in (files or {"第1章.pdf": b"%PDF-one", "Rule1〜Rule3.pdf": b"%PDF-two" * 1000}).items():
        (marked / fn).write_bytes(data)
    return output / "pdf" / name


class Sink:
    def __init__(self) -> None:
        self.data = b""

    def write(self, b: bytes) -> int:
        self.data += b
        return len(b)


def test_chunked_writer_frames_the_data_and_ends_with_a_zero_chunk():
    sink = Sink()
    out = web.ChunkedWriter(sink, size=4)
    out.write(b"ab")
    assert sink.data == b""  # まだ、ためている
    out.write(b"cdef")
    assert sink.data == b"6\r\nabcdef\r\n"
    out.write(b"g")
    out.finish()
    assert sink.data == b"6\r\nabcdef\r\n1\r\ng\r\n0\r\n\r\n"


def test_zip_files_lists_only_marked_pdfs(tmp_path):
    make_book(tmp_path)
    assert [p.name for p in web.zip_files("本", tmp_path)] == ["Rule1〜Rule3.pdf", "第1章.pdf"]
    with pytest.raises(ValueError, match="見つかりません"):
        web.zip_files("無い", tmp_path)
    for bad in ("", "..", "a/b"):
        with pytest.raises(ValueError):
            web.zip_files(bad, tmp_path)


def test_marked_pdfs_are_in_number_order(tmp_path):
    """第10章が第1章の前に来ない（数字は数として比べる）。"""
    sub = tmp_path / "マーカー付き"
    sub.mkdir()
    for name in ("第10章B.pdf", "第2章A.pdf", "第1章C.pdf", "10-Rule.pdf"):
        (sub / name).write_bytes(b"%PDF")
    assert [p.name for p in web.marked_pdfs(tmp_path)] == ["10-Rule.pdf", "第1章C.pdf", "第2章A.pdf", "第10章B.pdf"]


# ---- 完了の表示 ----


def finished_book(output: Path, name: str = "本") -> Path:
    folder = make_book(output, name)
    articles = [{"id": "p1-9", "target": True}, {"id": "p10-19", "target": True}]
    (folder / "articles.json").write_text(json.dumps({"split": {"approved": ["p1-9"]}, "articles": articles}), "utf-8")
    (folder / f"{name}.pdf").write_bytes(b"%PDF")  # 元の PDF（一覧は、これがある本だけ出す）
    (folder / "highlights").mkdir()
    for a in articles:
        (folder / "highlights" / f"{a['id']}.json").write_text("{}", encoding="utf-8")
    return folder


def test_finished_detail_shows_the_local_path_only_when_local(tmp_path, monkeypatch):
    folder = finished_book(tmp_path)
    monkeypatch.delenv("DOPAGAKI_REMOTE", raising=False)
    assert web.book_status(folder) == ("完了", "")  # 保存先のフォルダは、画面に出さない
    monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
    assert web.book_status(folder) == ("完了", "")  # クラウドでは、ローカルのパスを出さない


def test_status_offers_a_zip_only_for_two_or_more_files(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    info = {"working": [], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    out = tmp_path / "output"
    finished_book(out)
    [book] = web.status_payload(out, tmp_path / "inbox")["books"]
    zip_info = book["zip"]
    assert (zip_info["name"], zip_info["url"], zip_info["count"]) == ("本_マーカー付き.zip", "/zip/%E6%9C%AC", 2)
    assert zip_info["size"] == sum(f["size"] for f in book["files"]) > 0  # 合計の大きさ
    assert book["done_at"]  # 完了した日時
    assert len(book["files"]) == 2


# ---- 実際にサーバーを立てて受け取る ----


@pytest.fixture
def server(tmp_path, monkeypatch):
    output = tmp_path / "output"
    output.mkdir()
    monkeypatch.setattr(web.start, "OUTPUT", output)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    port = srv.server_address[1]
    monkeypatch.setattr(web, "ALLOWED_HOSTS", {f"127.0.0.1:{port}"})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield {"base": f"http://127.0.0.1:{port}", "output": output}
    srv.shutdown()
    srv.server_close()


def get(base: str, path: str):
    try:
        with urllib.request.urlopen(base + path, timeout=30) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def test_zip_is_streamed_as_chunks_and_contains_every_marked_pdf(server):
    make_book(server["output"], files={"第1章.pdf": b"%PDF-one", "Rule1〜Rule3.pdf": b"%PDF-two" * 50000})
    code, body, headers = get(server["base"], "/zip/%E6%9C%AC")
    assert code == 200
    assert headers["Transfer-Encoding"] == "chunked" and headers["Content-Length"] is None  # 長さを決めずに送る
    assert headers["Content-Type"] == "application/zip" and headers["Content-Disposition"].startswith("attachment")
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        assert z.testzip() is None
        assert sorted(z.namelist()) == ["Rule1〜Rule3.pdf", "第1章.pdf"]
        assert z.read("第1章.pdf") == b"%PDF-one" and z.read("Rule1〜Rule3.pdf") == b"%PDF-two" * 50000


def test_zip_of_an_unknown_book_is_refused(server):
    assert get(server["base"], "/zip/%E7%84%A1%E3%81%84")[0] == 400
    assert get(server["base"], "/zip/..%2Fx")[0] == 400


def test_a_big_single_pdf_is_also_sent_as_chunks(server, monkeypatch):
    """Cloud Run は、HTTP/1 の応答を 32 MiB までしか受けない。大きい PDF は、チャンク転送にする。"""
    data = b"%PDF-" + b"x" * 5000
    make_book(server["output"], files={"大きい.pdf": data})
    monkeypatch.setattr(web, "CHUNKED_OVER", 1000)
    code, body, headers = get(server["base"], "/files/%E6%9C%AC/%E5%A4%A7%E3%81%8D%E3%81%84.pdf")
    assert code == 200 and body == data and headers["Transfer-Encoding"] == "chunked"
    monkeypatch.setattr(web, "CHUNKED_OVER", 10**9)
    code, body, headers = get(server["base"], "/files/%E6%9C%AC/%E5%A4%A7%E3%81%8D%E3%81%84.pdf")
    assert code == 200 and body == data and headers["Content-Length"] == str(len(data))  # 小さいものは、今までどおり


# ---- 所要時間の内訳 ----


def test_summary_has_the_seconds_of_each_kind(tmp_path):
    t0 = 1_700_000_000
    usage.record(tmp_path, "import", tmp_path / "x.log", t0, t0 + 30, 0)
    usage.record(tmp_path, "work", tmp_path / "x.log", t0 + 100, t0 + 536, 0)
    usage.record(tmp_path, "work", tmp_path / "x.log", t0 + 600, t0 + 660, 0)
    total = usage.summarize(tmp_path)
    assert total["seconds_by_kind"] == {"import": 30, "work": 496} and total["runs"] == {"import": 1, "work": 2}
    assert total["seconds"] == 526


def test_the_status_says_when_the_files_expire_only_when_a_retention_is_set(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    monkeypatch.setattr(web, "digest_issues", lambda: ([], False))  # 保存期間があると、サマリー Issue の一覧も見る
    info = {"working": [], "queued": [], "waiting": [], "kinds": {}, "started": [], "interval": 120}
    monkeypatch.setattr(web.MONITOR, "info", lambda: info)
    out = tmp_path / "output"
    finished_book(out)
    monkeypatch.delenv("DOPAGAKI_RETENTION_DAYS", raising=False)
    [book] = web.status_payload(out, tmp_path / "inbox")["books"]
    assert "expires_at" not in book  # ローカルは、自動では消えない
    monkeypatch.setenv("DOPAGAKI_RETENTION_DAYS", "7")
    [book] = web.status_payload(out, tmp_path / "inbox")["books"]
    assert book["retention_days"] == 7 and book["expires_at"] > book["done_at"]
    monkeypatch.setenv("DOPAGAKI_RETENTION_DAYS", "ばつ")
    assert web.retention_days() == 0  # 読めない値は、無いものとして扱う
