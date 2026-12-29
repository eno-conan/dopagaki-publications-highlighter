"""参考文献の絞り込み（post_references）のテスト。元記事は載せない・1章に5本まで。ネットワークは使わない。"""

from __future__ import annotations

import json

import post_references as pr


def ref(n, **kw):
    return {"url": f"https://example.com/{n}", "title": f"文献{n}", "status": "ok", **kw}


def test_at_most_five_links_are_shown_from_the_front():
    shown, skipped = pr.select_links([ref(i) for i in range(1, 9)])
    assert [r["title"] for r in shown] == [f"文献{i}" for i in range(1, 6)]
    assert [r["title"] for r in skipped] == ["文献6", "文献7", "文献8"]
    assert all("5本" in r["status"] for r in skipped)


def test_links_that_are_not_ok_do_not_take_a_place():
    refs = [ref(1, status="login"), ref(2, status="not_found"), *[ref(i) for i in range(3, 9)]]
    shown, _ = pr.select_links(refs)
    assert [r["title"] for r in shown] == [f"文献{i}" for i in range(3, 8)]


def test_the_source_article_is_not_shown_even_if_written_differently():
    source = frozenset({pr.normalize_url("https://www.Example.com/post/")})
    refs = [
        {"url": "http://example.com/post#top", "title": "元記事", "status": "ok"},
        ref(1),
    ]
    shown, skipped = pr.select_links(refs, source)
    assert [r["title"] for r in shown] == ["文献1"]
    assert skipped[0]["status"] == "元記事"


def test_source_urls_reads_url_and_urls_from_source_json(tmp_path):
    assert pr.source_urls(tmp_path) == frozenset()  # source.json が無い（PDF の雑誌・書籍）
    (tmp_path / "source.json").write_text(json.dumps({"url": "https://a.com/x", "urls": ["https://b.com/y/"]}), "utf-8")
    assert pr.source_urls(tmp_path) == {"a.com/x", "b.com/y"}
    (tmp_path / "source.json").write_text("{壊れている", "utf-8")
    assert pr.source_urls(tmp_path) == frozenset()


def test_comment_has_no_source_and_no_sixth_link():
    data = {"title": "記事", "references": [ref(i) for i in range(1, 8)]}
    body, skipped = pr.render_comment("a", data, frozenset({pr.normalize_url("https://example.com/1")}))
    assert "文献1)" not in body and "/1)" not in body  # 元記事は載せない
    assert body.count("\n- [") == 5 and "/6)" in body and "/7)" not in body
    assert len(skipped) == 2


def test_combined_comment_drops_duplicates_and_keeps_the_first_chapter():
    a = {"references": [ref(1, summary="A章の説明"), ref(2)]}
    b = {"references": [{**ref(1), "url": "http://www.example.com/1/"}, ref(3)]}  # 書き方が違う同じページ
    body, skipped = pr.render_combined([a, b])
    assert body.startswith(pr.marker("all"))
    assert body.count("https://example.com/1") == 1 and "A章の説明" in body
    assert "文献2" in body and "文献3" in body
    assert [r["status"] for r in skipped] == ["重複（先の章で載せた）"]


def test_combined_comment_still_limits_each_chapter_and_skips_the_source():
    source = frozenset({pr.normalize_url("https://example.com/9")})
    a = {"references": [ref(i) for i in range(1, 8)]}  # 1章に載せるのは5本まで
    b = {"references": [ref(9), ref(20, status="login")]}  # 元記事と、確認できないもの
    body, skipped = pr.render_combined([a, b], source)
    assert body.count("\n- [") == 5
    assert {r["status"] for r in skipped} >= {"5本を超えた", "元記事", "login"}


class FakeGh:
    """gh の代わり。コメントの並びを持ち、投稿・書き換え・削除を記録する。"""

    def __init__(self, monkeypatch, comments):
        self.comments, self.calls = list(comments), []
        monkeypatch.setattr(pr, "list_comments", lambda issue, repo=None: list(self.comments))

        def run(cmd, **kw):
            self.calls.append([c for c in cmd if c in ("PATCH", "DELETE", "comment")])

        monkeypatch.setattr(pr.subprocess, "run", run)


def test_combined_is_updated_in_place_when_it_is_already_last(monkeypatch):
    mark = pr.marker("all")
    gh = FakeGh(monkeypatch, [{"id": 1, "body": "要約"}, {"id": 2, "body": mark + "\n古い"}])
    assert pr.sync_combined(5, mark + "\n新しい") == "updated"
    assert gh.calls == [["PATCH"]]


def test_combined_is_left_alone_when_nothing_changed(monkeypatch):
    mark = pr.marker("all")
    gh = FakeGh(monkeypatch, [{"id": 1, "body": "要約"}, {"id": 2, "body": mark + "\n同じ\n"}])
    assert pr.sync_combined(5, mark + "\n同じ") == "unchanged"
    assert gh.calls == []


def test_combined_is_moved_to_the_end_when_a_summary_was_added_after_it(monkeypatch):
    mark = pr.marker("all")
    gh = FakeGh(monkeypatch, [{"id": 1, "body": mark + "\n古い"}, {"id": 2, "body": "あとから足した要約"}])
    assert pr.sync_combined(5, mark + "\n新しい") == "reposted"
    assert gh.calls == [["DELETE"], ["comment"]]  # 消すのは目印のコメントだけ（要約は触らない）


def test_combined_is_posted_when_there_is_none(monkeypatch):
    gh = FakeGh(monkeypatch, [{"id": 1, "body": "要約"}])
    assert pr.sync_combined(5, pr.marker("all") + "\n本文") == "posted"
    assert gh.calls == [["comment"]]


def test_links_are_ordered_newest_first_with_undated_at_the_end():
    refs = [ref(1), ref(2, published="2025-03"), ref(3, updated="2026-01"), ref(4), ref(5, published="2026-09")]
    body, _ = pr.render_comment("a", {"references": refs})
    titles = [line.split("]")[0].removeprefix("- [") for line in body.splitlines() if line.startswith("- [")]
    assert titles == ["文献5", "文献3", "文献2", "文献1", "文献4"]


def test_the_five_links_are_chosen_by_value_before_sorting_by_date():
    refs = [ref(i) for i in range(1, 6)] + [ref(6, published="2026-09")]
    body, _ = pr.render_comment("a", {"references": refs})
    assert "/6)" not in body


def test_date_is_shown_next_to_the_kind_and_nothing_when_unknown():
    assert pr.link_line(ref(1, kind="paper", published="2026-09")).endswith("（論文・2026-09）")
    assert pr.link_line(ref(1, kind="official", updated="2024-11")).endswith("（公式・2024-11更新）")
    assert pr.link_line(ref(1, published="2026-09", updated="2026-10")).endswith("（2026-09）")  # 公開を優先
    assert pr.link_line(ref(1, kind="official")).endswith("（公式）")
    assert pr.link_line(ref(1, published="2026年")).endswith("/1)")  # 形式の違う値は出さない


def test_combined_comment_is_newest_first_across_chapters():
    a = {"references": [ref(1, published="2024-01")]}
    b = {"references": [ref(2, published="2026-01")]}
    body, _ = pr.render_combined([a, b])
    assert body.index("文献2") < body.index("文献1")


def test_combined_comment_follows_article_order(tmp_path, capsys):
    """まとめの参考文献は、ファイル名の文字順（p16-20 が p9-15 より先）ではなく、記事の順に並べる。"""
    plan = {"articles": [{"id": "p9-15"}, {"id": "p16-20"}]}
    (tmp_path / "articles.json").write_text(json.dumps(plan), encoding="utf-8")
    (tmp_path / "references").mkdir()
    for i in ("p16-20", "p9-15"):
        ref = {"title": f"{i}の文献", "url": f"https://example.com/{i}", "status": "ok"}
        (tmp_path / "references" / f"{i}.json").write_text(json.dumps({"references": [ref]}), encoding="utf-8")
    assert pr.main(["--refs-dir", str(tmp_path / "references")]) == 0
    body = capsys.readouterr().out
    assert body.index("p9-15の文献") < body.index("p16-20の文献")


def test_a_comment_that_only_quotes_the_marker_is_never_touched(monkeypatch):
    quote = {"id": 1, "body": f"メモ: {pr.marker(pr.COMBINED_ID)} は参考文献の目印"}
    calls = []
    monkeypatch.setattr(pr, "list_comments", lambda issue, repo=None: [quote, {"id": 2, "body": "要約"}])
    monkeypatch.setattr(pr.subprocess, "run", lambda cmd, **k: calls.append(cmd))
    assert pr.sync_combined(5, f"{pr.marker(pr.COMBINED_ID)}\n本文\n") == "posted"
    assert [c[1] for c in calls] == ["issue"]  # 消さない（DELETE の `gh api` を呼ばない）
    assert pr.find_comment_id(5, pr.COMBINED_ID) is None
