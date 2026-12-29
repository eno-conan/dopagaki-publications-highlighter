"""check_links / post_references のテスト（ネットワークは使わない）。"""

from __future__ import annotations

import email.message
import http.client
import json
from pathlib import Path

import pytest

import check_links as cl
import post_references as pr


@pytest.mark.parametrize(
    ("url", "final_url", "body", "status"),
    [
        # 転送先が、エラーのページ（200 で返るソフト 404）
        ("https://example.com/a/2508.htm", "https://example.com/error/404.htm", "", "not_found"),
        ("https://example.com/a", "https://example.com/404", "", "not_found"),
        ("https://example.com/a", "https://example.com/page-not-found/", "", "not_found"),
        ("https://example.com/a", "https://example.com/not_found.html", "", "not_found"),
        # 題がエラーのページ
        ("https://example.com/a", "https://example.com/a", "<title>404 Not Found</title>", "not_found"),
        (
            "https://example.com/a",
            "https://example.com/a",
            "<title>Page Not Found | Example</title>",
            "not_found",
        ),
        (
            "https://example.com/a",
            "https://example.com/a",
            "<title>\nお探しのページは見つかりませんでした｜国税庁</title>",
            "not_found",
        ),
        (
            "https://example.com/a",
            "https://example.com/a",
            '<title lang="ja">ページが見つかりません</title>',
            "not_found",
        ),
        # 落とさない
        ("https://example.com/docs/", "https://docs.example.com/", "<title>Docs</title>", "ok"),  # トップへの引っ越し
        ("https://example.com/a", "https://example.com/a", "<title>404 ページの作り方</title>", "ok"),
        ("https://example.com/a", "https://example.com/a", "<title>HTTP 404 - Wikipedia</title>", "ok"),
        ("https://example.com/a", "https://example.com/a", "<title>本文</title><p>404 Not Found</p>", "ok"),
        ("https://example.com/a", "https://example.com/posts/4040", "", "ok"),
        # 404 そのものを解説するページは、指定した URL に 404 がある
        (
            "https://example.com/Status/404",
            "https://example.com/Status/404",
            "<title>404 Not Found - HTTP</title>",
            "ok",
        ),
    ],
)
def test_classify_soft_404(url, final_url, body, status):
    assert cl.classify(200, final_url, body, url).status == status


@pytest.mark.parametrize(
    ("http", "url", "body", "status"),
    [
        (200, "https://example.com/doc", "<p>本文</p>", "ok"),
        (404, "https://example.com/x", "", "not_found"),
        (410, "https://example.com/x", "", "not_found"),
        (401, "https://example.com/x", "", "login"),
        (403, "https://example.com/x", "", "blocked"),
        (429, "https://example.com/x", "", "blocked"),
        (500, "https://example.com/x", "", "error"),
        (200, "https://example.com/login?next=/doc", "<p>x</p>", "login"),  # ログイン画面へのリダイレクト
        (200, "https://example.com/users/sign_in", "", "login"),
        (200, "https://example.com/blog/catalog", "<p>x</p>", "ok"),  # blog / catalog に反応しない
        (200, "https://example.com/a", "<p>この記事の続きを読むには会員登録が必要です</p>", "login"),
        (200, "https://example.com/a", '<form><input type="password"></form>', "login"),
    ],
)
def test_classify(http, url, body, status):
    assert cl.classify(http, url, body).status == status


@pytest.mark.parametrize(
    ("http", "status"),
    [
        (200, "ok"),
        (300, "error"),  # 2xx の外。ok の境界の、すぐ外側
        (301, "error"),
        (400, "error"),
        (401, "login"),
        (407, "login"),  # プロキシの認証。隣の 408 は、認証ではない
        (408, "error"),
        (403, "blocked"),
        (404, "not_found"),
        (410, "not_found"),
        (429, "blocked"),
        (500, "error"),
        (503, "blocked"),  # 隣の 502・504 は、ボット扱いと決められない
        (502, "error"),
        (504, "error"),
        (None, "error"),  # 応答が無い
    ],
)
def test_classify_status_boundaries(http, status):
    assert cl.classify(http, "https://example.com/x", "").status == status


@pytest.mark.parametrize("http", [200, 300, 401, 403, 404, 407, 410, 429, 500, 503, None])
def test_classify_keeps_http_and_final_url_for_every_status(http):
    """どの status でも、HTTP の番号とリダイレクト先の URL を、取り違えずに残す（JSON の http / final_url）。"""
    res = cl.classify(http, "https://example.com/redirected", "")
    assert res.http == http
    assert res.final_url == "https://example.com/redirected"


@pytest.mark.parametrize(
    ("http", "body", "url", "must_contain"),
    [
        (401, "", "https://example.com/x", "401"),
        (404, "", "https://example.com/x", "404"),
        (410, "", "https://example.com/x", "410"),
        (429, "", "https://example.com/x", "429"),
        (503, "", "https://example.com/x", "503"),
        (500, "", "https://example.com/x", "500"),
        (None, "", "https://example.com/x", "None"),
        (200, "<p>x</p>", "https://example.com/login?next=/doc", "login"),  # 理由が空にならない
    ],
)
def test_classify_note_says_why(http, body, url, must_contain):
    """載せられない理由を、人が読めるように残す（note_check）。番号は、実際の番号。"""
    note = cl.classify(http, url, body).note
    assert note
    assert must_contain in note


def test_classify_blocked_note_tells_to_check_in_a_browser():
    """blocked は、人が次にすること（実ブラウザで確認）を伝える。"""
    assert "ブラウザ" in cl.classify(403, "https://example.com/x", "").note


def test_classify_ok_has_no_note():
    res = cl.classify(200, "https://example.com/doc", "<p>本文</p>")
    assert res.note == ""
    assert res.http == 200


def test_classify_login_page_after_redirect_keeps_the_login_url():
    res = cl.classify(200, "https://example.com/login?next=/doc", "<p>x</p>")
    assert res.status == "login"
    assert res.http == 200
    assert res.final_url == "https://example.com/login?next=/doc"
    assert res.note


def test_long_page_with_password_input_is_not_login():
    body = "<p>" + "本文" * 3000 + '</p><input type="password">'
    assert cl.classify(200, "https://example.com/doc", body).status == "ok"


def write_refs(tmp_path: Path, refs: list[dict]) -> Path:
    path = tmp_path / "p1-9.json"
    path.write_text(json.dumps({"title": "第1章", "references": refs}, ensure_ascii=False), encoding="utf-8")
    return path


def test_load_rejects_bad_input(tmp_path):
    with pytest.raises(ValueError, match="title"):
        cl.load_refs(write_refs(tmp_path, [{"url": "https://a.example/"}]))
    with pytest.raises(ValueError, match="http"):
        cl.load_refs(write_refs(tmp_path, [{"url": "ftp://a.example/", "title": "a"}]))
    with pytest.raises(ValueError, match="重複"):
        cl.load_refs(write_refs(tmp_path, [{"url": "https://a.example/", "title": "a"}] * 2))
    with pytest.raises(ValueError, match="status"):
        cl.load_refs(write_refs(tmp_path, [{"url": "https://a.example/", "title": "a", "status": "fine"}]))


def test_check_all_writes_status_and_skips_browser_verified(tmp_path):
    path = write_refs(
        tmp_path,
        [
            {"url": "https://a.example/", "title": "a"},
            {"url": "https://b.example/", "title": "b", "status": "ok", "verified_by": "browser"},
            {"url": "https://c.example/", "title": "c"},
        ],
    )
    data = cl.load_refs(path)
    fetched = []

    def fake(url):
        fetched.append(url)
        return cl.LinkResult("ok" if "a." in url else "not_found", 200 if "a." in url else 404, url + "x")

    cl.check_all(data, fetcher=fake)
    assert fetched == ["https://a.example/", "https://c.example/"]  # ブラウザ確認済みは取得しない
    assert [r["status"] for r in data["references"]] == ["ok", "ok", "not_found"]
    assert data["references"][0]["final_url"] == "https://a.example/x"
    cl.check_all(data, force=True, fetcher=fake)
    assert "https://b.example/" in fetched  # --force なら取る


def test_post_renders_only_ok_links(tmp_path):
    data = {
        "title": "第1章 ログの基礎",
        "references": [
            {
                "url": "https://a.example/",
                "title": "公式",
                "kind": "official",
                "summary": "仕様",
                "status": "ok",
                "checked": "2026-11-15",
            },
            {"url": "https://b.example/", "title": "壊れ", "status": "not_found"},
            {"url": "https://c.example/", "title": "会員", "status": "login"},
            {"url": "https://d.example/", "title": "未確認"},
        ],
    }
    body, skipped = pr.render_comment("p11-64", data)
    assert body.startswith("<!-- references:p11-64 -->")
    assert "[公式](https://a.example/)（公式） — 仕様" in body
    assert "確認済み" not in body  # 注記は付けない
    assert "b.example" not in body and "c.example" not in body and "d.example" not in body
    assert [r["title"] for r in skipped] == ["壊れ", "会員", "未確認"]


def test_post_refuses_when_nothing_ok(tmp_path, capsys):
    path = write_refs(tmp_path, [{"url": "https://a.example/", "title": "a", "status": "not_found"}])
    assert pr.main(["--refs", str(path)]) == 1
    assert "status が ok" in capsys.readouterr().err


def test_post_keeps_json_order():
    data = {
        "references": [
            {"url": "https://z.example/", "title": "後で", "status": "ok"},
            {"url": "https://a.example/", "title": "先に", "status": "ok"},
        ]
    }
    body, _ = pr.render_comment("x", data)
    assert body.index("z.example") < body.index("a.example")  # 並べ替えず、JSON の順（先頭ほど有益）


def test_pipeline_closes_issue_only_when_everything_went_well(tmp_path, monkeypatch):
    import pipeline

    plan = tmp_path / "articles.json"
    refs = tmp_path / "references"
    refs.mkdir()
    (refs / "p1-9.json").write_text("{}", encoding="utf-8")
    closed = []
    monkeypatch.setattr(pipeline.subprocess, "run", lambda cmd, **k: closed.append(cmd))
    monkeypatch.setattr(
        pipeline.check_links, "main", lambda argv: 1
    )  # 載せられないリンクがあっても、閉じるのは妨げない
    monkeypatch.setattr(pipeline.post_references, "main", lambda argv: 0)
    monkeypatch.setattr(pipeline.build_issue, "main", lambda argv: 0)
    pipeline.main(["--plan", str(plan), "--issue", "7", "--close"])
    assert closed == [["gh", "issue", "close", "7"]]

    closed.clear()
    monkeypatch.setattr(pipeline.build_issue, "main", lambda argv: 1)  # マーカーの未適用
    pipeline.main(["--plan", str(plan), "--issue", "7", "--close"])
    assert closed == []

    monkeypatch.setattr(pipeline.build_issue, "main", lambda argv: 0)
    pipeline.main(["--plan", str(plan), "--issue", "7"])  # --close が無ければ閉じない
    assert closed == []


def test_ascii_url_encodes_japanese_but_keeps_existing_encoding():
    assert cl.ascii_url("https://ja.wikipedia.org/wiki/要件定義?a=1&b=2#x") == (
        "https://ja.wikipedia.org/wiki/%E8%A6%81%E4%BB%B6%E5%AE%9A%E7%BE%A9?a=1&b=2#x"
    )
    assert cl.ascii_url("https://example.com/a%20b") == "https://example.com/a%20b"  # すでにエンコード済みは、そのまま


@pytest.mark.parametrize(
    ("url", "body", "dates"),
    [
        ("https://e.com/a", '<meta property="article:published_time" content="2025-03-04T10:00:00Z">', ("2025-03", "")),
        ("https://e.com/a", '<meta content="2025/3/4" name="citation_publication_date">', ("2025-03", "")),  # 順が逆
        (
            "https://e.com/a",
            '<script type="application/ld+json">{"datePublished":"2024-05-01","dateModified":"2025-06-02"}</script>',
            ("2024-05", "2025-06"),
        ),
        ("https://e.com/a", '<meta property="article:modified_time" content="2024-11-30">', ("", "2024-11")),
        ("https://arxiv.org/abs/2402.01234v2", "", ("2024-02", "")),
        ("https://arxiv.org/pdf/2402.01234", "", ("2024-02", "")),
        ("https://e.com/blog/2023/07/post", "", ("2023-07", "")),
        ("https://e.com/a", '<time datetime="2025-01-01">', ("", "")),  # 何の日付か分からないので使わない
        ("https://e.com/a", '<meta name="citation_date" content="2999-01-01">', ("", "")),  # 未来
        ("https://e.com/a", '<meta name="citation_date" content="1970-01-01">', ("", "")),  # 古すぎる
        ("https://e.com/a", '<meta name="citation_date" content="2025-13-01">', ("", "")),  # 無い月
    ],
)
def test_page_dates(url, body, dates):
    assert cl.page_dates(url, body) == dates


def test_check_all_fills_dates_only_when_the_entry_has_none():
    data = {
        "references": [
            {"url": "https://e.com/1", "title": "空"},
            {"url": "https://e.com/2", "title": "手書き", "updated": "2020-01"},
            {"url": "https://e.com/3", "title": "取れない"},
        ]
    }

    def fetcher(url):
        found = "" if url.endswith("3") else "2025-03"
        return cl.LinkResult("ok", 200, url, published=found)

    cl.check_all(data, fetcher=fetcher)
    one, two, three = data["references"]
    assert one["published"] == "2025-03" and "updated" not in one
    assert "published" not in two and two["updated"] == "2020-01"
    assert "published" not in three and "updated" not in three


@pytest.mark.parametrize("value", ["2025", "2025-3", "2025-13", "2025-03-01", 202503])
def test_load_refs_rejects_a_date_that_is_not_year_and_month(tmp_path, value):
    path = tmp_path / "a.json"
    refs = [{"url": "https://e.com/1", "title": "a", "published": value}]
    path.write_text(json.dumps({"references": refs}), encoding="utf-8")
    with pytest.raises(ValueError, match="published"):
        cl.load_refs(path)


@pytest.mark.parametrize(
    ("body", "status"),
    [
        # 画面に出ないところの言葉には反応しない
        ('<p>本文</p><script>{"banner": "ログインしてください"}</script>', "ok"),
        ('<p>本文</p><SCRIPT type="application/json">\n"members only"\n</SCRIPT >', "ok"),
        ("<p>本文</p><style>/* login required */</style>", "ok"),
        ("<p>本文</p><!-- 会員限定 -->", "ok"),
        ("<p>本文</p><template><p>有料会員</p></template>", "ok"),
        ("<p>本文</p><noscript>sign in to continue</noscript>", "ok"),
        ('<p title="ログインが必要">本文</p>', "ok"),
        ('<p>本文</p><script>var s = "会員限定', "ok"),  # 取得の上限で、途中で切れたスクリプト
        # 画面に出る言葉は、今までどおり
        ("<script>var a</script><p>この先は<b>会員</b>限定です</p>", "login"),
        # 画面の文字がほとんど無いログインフォームは、大きいスクリプトがあっても分かる
        ('<input type="password"><script>' + "x" * 3000 + "</script>", "login"),
    ],
)
def test_classify_reads_only_visible_text(body, status):
    assert cl.classify(200, "https://example.com/a", body).status == status


class _Response:
    status = 200
    url = "https://a.example/"

    def __init__(self, charset="utf-8", error=None):
        self.headers = email.message.Message()
        self.headers["Content-Type"] = f"text/html; charset={charset}"
        self.error = error

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        if self.error:
            raise self.error
        return "<title>本文</title>".encode()


def test_fetch_reads_a_page_that_names_an_unknown_charset(monkeypatch):
    monkeypatch.setattr(cl.urllib.request, "urlopen", lambda *a, **k: _Response(charset="utf8mb4"))
    assert cl.fetch("https://a.example/").status == "ok"


def test_fetch_reports_a_response_cut_off_midway_as_an_error(monkeypatch):
    cut = _Response(error=http.client.IncompleteRead(b""))
    monkeypatch.setattr(cl.urllib.request, "urlopen", lambda *a, **k: cut)
    assert cl.fetch("https://a.example/").status == "error"


def closing_run(tmp_path, monkeypatch, *, reading=None, refs=True, highlights=True):
    """対象1記事の資料で pipeline を流し、`gh issue close` を呼んだかを返す。"""
    import pipeline

    plan = tmp_path / "articles.json"
    article = {"id": "p1-9", "title": "章", "first": 1, "last": 9, "target": True}
    plan.write_text(json.dumps({"pdf": "book.pdf", "articles": [article]}), encoding="utf-8")
    (tmp_path / "book.pdf").write_bytes(b"%PDF-")
    if reading:
        (tmp_path / "reading.json").write_text(json.dumps(reading), encoding="utf-8")
    for folder, wanted in (("references", refs), ("highlights", highlights)):
        if wanted:
            (tmp_path / folder).mkdir()
            (tmp_path / folder / "p1-9.json").write_text("{}", encoding="utf-8")
    closed = []
    monkeypatch.setattr(pipeline.subprocess, "run", lambda cmd, **k: closed.append(cmd))
    monkeypatch.setattr(pipeline.repo_guard, "require_private", lambda *a, **k: None)
    monkeypatch.setattr(pipeline.reference_domains, "run", lambda: None)
    monkeypatch.setattr(pipeline.records_table, "main", lambda argv: 0)
    monkeypatch.setattr(pipeline.start, "clean_scratch", lambda name: False)
    monkeypatch.setattr(pipeline.check_links, "main", lambda argv: 0)
    monkeypatch.setattr(pipeline.post_references, "main", lambda argv: 0)
    monkeypatch.setattr(pipeline.build_issue, "main", lambda argv: 0)
    digest = pipeline.digest
    monkeypatch.setattr(digest, "ensure", lambda *a, **k: digest.Digest(8, None))
    monkeypatch.setattr(digest, "saved_keywords", lambda folder: ["a", "b"])
    monkeypatch.setattr(digest, "saved_essentials", lambda folder: ["c"])
    pipeline.main(["--plan", str(plan), "--issue", "7", "--close", "--label", "x"])
    return closed == [["gh", "issue", "close", "7"]]


def test_pipeline_keeps_the_issue_open_while_a_target_has_no_highlights(tmp_path, monkeypatch, capsys):
    assert not closing_run(tmp_path, monkeypatch, highlights=False)
    assert "p1-9: 重要箇所（highlights/p1-9.json）がまだありません" in capsys.readouterr().out


@pytest.mark.parametrize("refs", [True, False])
def test_pipeline_keeps_the_pdf_until_there_are_references(tmp_path, monkeypatch, refs):
    closing_run(tmp_path, monkeypatch, reading={"output": "issue"}, refs=refs)
    assert (tmp_path / "book.pdf").exists() is not refs
