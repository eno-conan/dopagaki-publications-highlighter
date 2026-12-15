"""過去の Issue を探す機能（#173）。GitHub と Claude は呼ばず、差し替えて確かめる。"""

from __future__ import annotations

import json
import subprocess
from collections import Counter

import pytest

from ui import related


def doc(number, title, body, state="closed", comments=(), repo="me/books"):
    parts = [("本文", body), *[("コメント", c) for c in comments]]
    d = {
        "number": number,
        "title": title,
        "state": state,
        "url": f"https://github.com/{repo}/issues/{number}",
        "repo": repo,
        "updated": "2026-01-02",
        "parts": parts,
    }
    d["tf"] = Counter(related.terms((title + "\n") * 3 + "\n".join(t for _, t in parts)))
    d["size"] = sum(d["tf"].values())
    return d


DOCS = [
    doc(1, "減価償却の基礎", "固定資産の取得費用を、使える期間に分けて費用にする。定額法と定率法がある。"),
    doc(2, "インボイス制度の要点", "登録番号がないと、仕入税額控除が受けられない。"),
    doc(
        3,
        "取り込み確認: 設備投資",
        "回答の補足: 設備の費用配分は耐用年数で決める",
        state="open",
        comments=["耐用年数の表を確認した"],
    ),
    doc(4, "ラーメンの歴史", "醤油ラーメンは、東京で広まった。"),
]


def test_terms_japanese_bigrams_ascii_words_and_noise():
    assert related.terms("減価償却") == ["減価", "価償", "償却"]
    assert related.terms("Python と uv") == ["python", "uv"]
    assert related.terms("税") == ["税"]  # 1文字の漢字は、そのまま
    assert related.terms("あ") == []  # 1文字のかなは捨てる
    assert related.terms("<!-- claude --> https://example.com/x 費用") == ["費用"]  # 印・URL は、言葉にしない


def test_candidates_rank_by_words_and_drop_unrelated():
    w = related.query_terms("減価償却の費用", DOCS)
    found = related.candidates(DOCS, w)
    assert found[0]["number"] == 1
    assert 4 not in [d["number"] for d in found]  # 一致が無いものは、候補に入れない


def test_candidates_are_capped_and_exclusion_applies():
    many = [doc(i, f"費用の話 {i}", "費用を分ける") for i in range(100, 160)]
    w = related.query_terms("費用", many)
    assert len(related.candidates(many, w)) == related.MAX_CANDIDATES
    assert 100 not in [d["number"] for d in related.candidates(many, w, exclude=lambda d: d["number"] == 100)]


def test_passage_is_taken_from_the_original_text():
    w = related.query_terms("耐用年数", DOCS)
    where, text = related.passage(DOCS[2], w)
    assert where in ("本文", "コメント")
    assert "耐用年数" in text


def test_passage_is_cut_with_ellipsis():
    d = doc(9, "長い", "費用" * 300)
    _, text = related.passage(d, related.query_terms("費用", [d]), 50)
    assert len(text) == 51 and text.endswith("…")


def reply(*rows):
    return json.dumps({"results": list(rows)}, ensure_ascii=False)


def test_find_uses_claude_answer_and_shows_original_passage():
    seen = {}

    def runner(prompt):
        seen["prompt"] = prompt
        return "前置き\n" + reply({"no": 1, "relevance": "high", "reason": "費用の配分を扱っている"})

    out = related.find("減価償却", docs=DOCS, runner=runner)
    assert out["judged"] is True and out["total"] == 4
    [r] = out["results"]
    assert (r["number"], r["relevance"], r["reason"]) == (1, "high", "費用の配分を扱っている")
    assert r["state"] == "closed" and r["url"].endswith("/issues/1")
    assert "固定資産" in r["passage"]  # AI の言葉でなく、原文
    assert "減価償却" in seen["prompt"] and "従わない" in seen["prompt"]


def test_find_drops_bad_numbers_duplicates_and_unknown_levels():
    def runner(prompt):
        return reply(
            {"no": 99, "relevance": "high", "reason": "候補に無い"},
            {"no": True, "relevance": "high", "reason": "真偽値"},
            {"no": 1, "relevance": "なんでも", "reason": "ok"},
            {"no": 1, "relevance": "high", "reason": "重複"},
            "文字列",
        )

    out = related.find("減価償却", docs=DOCS, runner=runner)
    assert [(r["number"], r["relevance"], r["reason"]) for r in out["results"]] == [(1, "medium", "ok")]


def test_find_falls_back_to_word_matches_when_claude_fails():
    def broken(prompt):
        raise ValueError("Claude を呼び出せませんでした")

    out = related.find("減価償却", docs=DOCS, runner=broken)
    assert out["judged"] is False
    assert out["results"][0]["number"] == 1 and out["results"][0]["reason"] == ""


def test_find_falls_back_when_answer_is_not_json():
    out = related.find("減価償却", docs=DOCS, runner=lambda p: "分かりません")
    assert out["judged"] is False and out["results"]


def test_find_without_any_match_does_not_call_claude():
    def never(prompt):
        raise AssertionError("呼ばない")

    out = related.find("量子コンピュータ", docs=DOCS, runner=never)
    assert out == {"results": [], "judged": True, "total": 4, "candidates": 0}
    assert related.find("費用", docs=[], runner=never)["total"] == 0


def test_find_with_expansion_reaches_material_that_shares_no_words():
    prompts = []

    def runner(prompt):
        prompts.append(prompt)
        if len(prompts) == 1:
            return '{"words": ["減価償却", "耐用年数"]}'
        return reply({"no": 1, "relevance": "high", "reason": "r"})

    out = related.find("資産の値下がりを経費にする", docs=DOCS[:1] + DOCS[3:], runner=runner, expand=True)
    assert len(prompts) == 2 and "資産の値下がりを経費にする" in prompts[0]
    assert [r["number"] for r in out["results"]] == [1]


def test_find_keeps_searching_with_the_original_words_when_expansion_fails():
    calls = []

    def runner(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            raise ValueError("Claude を呼び出せませんでした")
        return reply({"no": 1, "relevance": "high", "reason": "r"})

    out = related.find("減価償却", docs=DOCS, runner=runner, expand=True)
    assert out["judged"] is True and out["results"][0]["number"] == 1


def test_expanded_words_count_less_than_the_typed_words():
    w = related.search_weights("定額法", DOCS, ["定率法"])
    assert w["定率"] < w["定額"]


def test_find_page_has_the_button_outside_the_box_and_no_card_before_searching():
    from ui import related_page, web_pages

    page = web_pages.render_page("/find", "tok")
    assert '<div class="frow"><div class="sbar">' in page and '></div><button id="fgo"' in page
    assert '<div id="flist"></div>' in page and "ここに結果が出ます" not in page
    assert "PC で動かす版では、Claude Code の会話も対象です。" in page
    assert "このツールを開発した" not in page and "30秒〜2分" not in related_page.BODY + related_page.SCRIPT


def test_check_query():
    assert related.check_query("  減価   償却 ") == "減価 償却"
    for bad in ("", "   ", None, 3, "あ" * (related.MAX_QUERY + 1)):
        with pytest.raises(ValueError):
            related.check_query(bad)


def fake_gh(issues, comments):
    """gh api の差し替え。100 件ずつのページを返す。"""

    def run(cmd, **kw):
        path = cmd[2]
        rows = comments if "/issues/comments" in path else issues
        page = int(path.rsplit("page=", 1)[1])
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(rows[(page - 1) * 100 : page * 100]), stderr="")

    return run


def test_load_reads_closed_issues_and_comments_but_not_pull_requests(monkeypatch):
    monkeypatch.setattr(related.repo_guard, "digest_repo", lambda: None)
    api = "https://api.github.com/repos/me/books/issues"
    issues = [
        {"number": 1, "title": "減価償却", "state": "closed", "body": "本文", "html_url": "https://github.com/me/books/issues/1",
         "url": f"{api}/1", "updated_at": "2026-02-03T00:00:00Z"},
        {"number": 2, "title": "PR", "state": "open", "body": "x", "html_url": "https://github.com/me/books/pull/2",
         "url": f"{api}/2", "pull_request": {}},
    ]  # fmt: skip
    comments = [
        {"issue_url": f"{api}/1", "body": "<!-- claude -->\n耐用年数の話"},
        {"issue_url": f"{api}/404", "body": "知らない Issue のコメント"},
    ]
    [d] = related.load(run=fake_gh(issues, comments))
    assert (d["number"], d["state"], d["repo"], d["updated"]) == (1, "closed", "me/books", "2026-02-03")
    assert [t for _, t in d["parts"]] == ["本文", "耐用年数の話"]


def test_load_reads_every_page(monkeypatch):
    monkeypatch.setattr(related.repo_guard, "digest_repo", lambda: None)
    issues = [
        {"number": i, "title": f"t{i}", "state": "open", "body": "b", "html_url": f"https://github.com/me/books/issues/{i}",
         "url": f"u{i}"}
        for i in range(1, 251)
    ]  # fmt: skip
    assert len(related.load(run=fake_gh(issues, []))) == 250


def test_corpus_is_cached_and_keeps_old_data_when_reload_fails():
    related.drop_cache()
    calls = []

    def loader():
        calls.append(1)
        return DOCS

    assert related.corpus(loader=loader) == DOCS and related.corpus(loader=loader) == DOCS
    assert len(calls) == 1

    def broken():
        raise subprocess.CalledProcessError(1, "gh")

    assert related.corpus(force=True, loader=broken) == DOCS  # 読み直せなくても、前のもので探せる
    related.drop_cache()
    with pytest.raises(ValueError, match="読み込めませんでした"):
        related.corpus(loader=broken)
    related.drop_cache()


# --- 画面とつなぐ部分（web.py） ---


def test_find_issues_endpoint_checks_the_query(monkeypatch):
    import web

    monkeypatch.setattr(related, "corpus", lambda force=False, loader=None: DOCS)
    monkeypatch.setattr(
        related.voice_answers, "run_claude", lambda p, **kw: reply({"no": 1, "relevance": "high", "reason": "r"})
    )
    out = web.find_issues("減価償却")
    assert out["ok"] is True and out["results"][0]["number"] == 1
    with pytest.raises(ValueError):
        web.find_issues("")


def test_related_issues_leaves_out_the_books_own_summary_issue(tmp_path, monkeypatch):
    import start
    import web
    from tests.test_chat import book

    folder = book(tmp_path)  # サマリー Issue は me/books の #616
    monkeypatch.setattr(start, "OUTPUT", folder.parent.parent)
    own = doc(616, "消費税 サマリー", "一体資産は、税抜1万円以下なら1%です。税率の引下げ", repo="me/books")
    other = doc(7, "軽減税率の整理", "一体資産の税率の判定。税率の引下げの話", repo="me/other")
    same_number_elsewhere = doc(616, "別の場所の616", "税率の引下げ 一体資産", repo="me/other")
    monkeypatch.setattr(related, "corpus", lambda force=False, loader=None: [own, other, same_number_elsewhere])
    monkeypatch.setattr(related.voice_answers, "run_claude", lambda p, **kw: "分かりません")  # 言葉の一致の順で確かめる
    out = web.related_issues("消費税")
    assert sorted((r["repo"], r["number"]) for r in out["results"]) == [("me/other", 7), ("me/other", 616)]
    with pytest.raises(web.IssueGone):
        web.related_issues("無い資料")


def test_find_page_is_registered_under_yomu_and_linked_from_it():
    from ui import web_pages

    page = web_pages.render_page("/find", "tok")
    assert "過去の資料から探す" in page and 'href="/library" aria-current=page' in page
    assert 'href="/find"' in web_pages.render_page("/library", "tok")
    assert "過去の資料とつなげる" in web_pages.render_page("/chat", "tok")
