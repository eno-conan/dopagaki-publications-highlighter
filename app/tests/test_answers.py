"""ask_issue（質問の Issue）と read_answers（答えの読み取り）のテスト。ネットワークは使わない。"""

from __future__ import annotations

import json

import ask_issue as ask
import read_answers as ra

PLAN = {
    "pdf": "b.pdf",
    "split": {"unit": "book"},
    "articles": [
        {"id": "p1-2", "title": "表紙", "first": 1, "last": 2, "readable": "ok", "target": None},
        {"id": "p3-9", "title": "第1章　基礎", "first": 3, "last": 9, "readable": "ok", "target": None},
        {"id": "p10-19", "title": "第2章　応用", "first": 10, "last": 19, "readable": "ok", "target": None},
        {"id": "p20", "title": "索引", "first": 20, "last": 20, "readable": "ok", "target": None},
    ],
}
TITLES = {a["id"]: a["title"].replace("　", " ") for a in PLAN["articles"]}


def body(emphasis=(), **kw):
    return ask.render_body(
        PLAN,
        "テスト本",
        purpose="実務に使う",
        recommend=ask.recommended_ids(PLAN["articles"]),
        emphasis=list(emphasis),
        **kw,
    )


def check(text: str, *labels: str) -> str:
    """本文のうち、labels を含むチェックボックス行にチェックを付ける。"""
    out = []
    for line in text.splitlines():
        if line.startswith("- [ ] ") and any(lb in line for lb in labels):
            line = "- [x] " + line[6:]
        out.append(line)
    return "\n".join(out)


def test_recommends_skip_front_and_back_matter():
    assert ask.recommended_ids(PLAN["articles"]) == ["p3-9", "p10-19"]


def uncheck(text: str, *labels: str) -> str:
    """本文のうち、labels を含むチェック済みの行のチェックを外す。"""
    out = []
    for line in text.splitlines():
        if line.startswith("- [x] ") and any(lb in line for lb in labels):
            line = "- [ ] " + line[6:]
        out.append(line)
    return "\n".join(out)


def test_fresh_issue_has_the_stars_and_recommendations_prechecked_and_waits_for_start():
    b = body()
    checked = [ln for ln in b.splitlines() if ln.startswith("- [x]")]
    stars = [ln for ln in checked if "★" in ln]
    recs = [ln for ln in checked if "← 推奨" in ln]
    assert (
        len(stars) == 2 and len(recs) == 4
    )  # 対象の★と、推奨（目的・仕上がり・日本語の要約・使う色）が最初からチェック済み
    assert "- [ ] 概要をつかむ" in b and "- [ ] 短め" in b  # 推奨でないものは付けない
    assert "] 付けない" not in b  # 日本語の要約に「付けない」の選択肢は出さない（付けないことはまず無い）
    r = ra.resolve(ra.parse_body(b), TITLES)
    assert r.status == "incomplete" and len(r.problems) == 1 and "作業開始" in r.problems[0]  # あとは、作業開始OKだけ
    assert ra.resolve(ra.parse_body(check(b, ask.START)), TITLES).status == "ready"  # 何も選び直さなくても、進める


def test_choosing_another_option_replaces_the_recommendation_like_a_radio_button():
    """スマホで Issue に直接答えるとき、別のものにチェックを付けるだけでよい（推奨のチェックを外さなくてよい）。"""
    b = check(body(), ask.START, "概要をつかむ", "2色（「用語・根拠」と「方針・実践」")
    r = ra.resolve(ra.parse_body(b), TITLES)
    assert r.status == "ready" and r.reading["purpose"] == "概要をつかむ" and r.reading["colors"] == ["know", "do"]
    two = check(body(), ask.START, "概要をつかむ", "体系的に学ぶ")  # 推奨でないものが2つは、矛盾
    assert any("目的は1つ" in p for p in ra.resolve(ra.parse_body(two), TITLES).problems)
    only = uncheck(check(body(), ask.START, "概要をつかむ"), "実務に使う")  # 推奨を外して別のものだけ
    assert ra.resolve(ra.parse_body(only), TITLES).reading["purpose"] == "概要をつかむ"


def test_no_emphasis_drops_the_recommended_chapters():
    b = check(body(emphasis=["p10-19"]), ask.START, ask.NO_EMPHASIS)
    r = ra.resolve(ra.parse_body(b), TITLES)
    assert r.status == "ready" and r.reading["emphasis"] == []  # 「特になし」を選べば、推奨の章は外れる
    manual = check(b, "第1章 基礎（`p3-9` p.3-9）")  # 推奨でない章を自分で付けたなら、矛盾
    assert any("特になし" in p for p in ra.resolve(ra.parse_body(manual), TITLES).problems)


def test_checked_stars_are_targets_and_reading_comes_from_choices():
    b = check(body(emphasis=["p10-19"]), ask.START, "実務に使う", "3色（注意を積極的に）", "（`p10-19` p.10-19）")
    r = ra.resolve(ra.parse_body(b), TITLES, note="2章は読み飛ばす", today="2026-11-16")
    assert r.status == "ready" and r.targets == ["p3-9", "p10-19"]
    assert r.reading == {
        "answered": "2026-11-16",
        "purpose": "実務に使う",
        "emphasis": ["第2章 応用"],
        "colors": ["know", "do", "warn"],
        "warning": "積極的に拾う",
        "summary": "standard",
        "note": "2章は読み飛ばす",
    }


def test_individual_answers():
    b = check(body(), ask.START, "概要をつかむ", "2色（「用語・根拠」と「方針・実践」", "第1章 基礎（`p3-9` p.3-9）")
    b = b.replace("- [x] ★ 第2章 応用", "- [ ] ★ 第2章 応用")  # 対象から外す
    # 個別: 対象は p3-9 のみ、目的=概要、色=2色、重点=第1章
    r = ra.resolve(ra.parse_body(b), TITLES, today="d")
    assert r.status == "ready" and r.targets == ["p3-9"]
    assert r.reading["purpose"] == "概要をつかむ" and r.reading["colors"] == ["know", "do"]
    assert "warning" not in r.reading and r.reading["emphasis"] == ["第1章 基礎"]


def test_conflicts_and_gaps_are_reported():
    unanswered = uncheck(
        check(body(), ask.START), "実務に使う", "3色（注意を積極的に）"
    )  # 人が推奨を外して、目的と色が未選択
    assert len([p for p in ra.resolve(ra.parse_body(unanswered), TITLES).problems if p.startswith("2.")]) == 2
    none = body().replace("- [x]", "- [ ]")
    assert any("1." in p for p in ra.resolve(ra.parse_body(check(none, ask.START)), TITLES).problems)  # 対象が空
    two_purposes = check(body(), ask.START, "概要をつかむ", "体系的に学ぶ")
    r = ra.resolve(ra.parse_body(two_purposes), TITLES)
    assert r.status == "incomplete" and any("目的は1つ" in p for p in r.problems)


def test_change_request_stops():
    b = check(body(), ask.START, ask.CHANGE, "実務に使う", "3色（注意を積極的に）")
    assert ra.resolve(ra.parse_body(b), TITLES).status == "change"


def test_apply_writes_plan_and_reading(tmp_path):
    plan_path = tmp_path / "articles.json"
    plan = json.loads(json.dumps(PLAN))
    ra.write_plan(plan_path, plan)
    r = ra.resolve(ra.parse_body(check(body(), ask.START, "実務に使う", "3色（注意を積極的に）")), TITLES, today="d")
    ra.apply_answers(plan_path, plan, r)
    saved = json.loads(plan_path.read_text(encoding="utf-8"))
    assert saved["split"]["approved"] == ["p1-2", "p3-9", "p10-19", "p20"]
    assert [a["target"] for a in saved["articles"]] == [False, True, True, False]
    assert json.loads((tmp_path / "reading.json").read_text(encoding="utf-8"))["purpose"] == "実務に使う"


def test_stale_issue_is_rejected(monkeypatch):
    changed = json.loads(json.dumps(PLAN))
    changed["articles"].pop()
    monkeypatch.setattr(ra, "fetch_issue", lambda n: (body(), ""))
    r = ra.evaluate(changed, 1)
    assert r.status == "incomplete" and "違います" in r.problems[0]


def test_nothing_happens_until_start_is_checked():
    b = check(body(), "実務に使う", "3色（注意を積極的に）")  # 答えは揃っているが「作業開始OK」が無い
    r = ra.resolve(ra.parse_body(b), TITLES)
    assert r.status == "incomplete" and r.problems == [
        "4. 最後の「作業開始OK」が未チェックです（チェックが付くまで、作業は始めません）"
    ]
    assert ra.resolve(ra.parse_body(check(b, ask.START)), TITLES).status == "ready"


def test_apply_comments_but_does_not_close_the_issue(tmp_path, monkeypatch):
    plan_path = tmp_path / "articles.json"
    ra.write_plan(plan_path, json.loads(json.dumps(PLAN)))
    ready = check(body(), ask.START, "実務に使う", "3色（注意を積極的に）")
    calls = []
    monkeypatch.setattr(ra, "fetch_issue", lambda n: (ready, ""))
    monkeypatch.setattr(ra.subprocess, "run", lambda cmd, **k: calls.append(cmd))
    assert ra.main(["--plan", str(plan_path), "--issue", "5", "--apply"]) == 0
    assert [c[2] for c in calls] == ["comment"]  # コメントだけ。閉じるのは、作業が終わってから
    assert calls[0][-1].startswith("<!-- applied -->")  # 次に読むとき、人のコメントとして扱わない目印


def test_merged_articles_list_the_chapters_they_contain():
    plan = {
        "articles": [
            {
                "id": "p3-9",
                "title": "第3章　状態管理+第4章　通信",
                "name": "第3章〜第4章",
                "first": 3,
                "last": 9,
                "merged": ["p3-5", "p6-9"],
            },
            {"id": "p10-19", "title": "第5章　テーマ", "name": "第5章", "first": 10, "last": 19},
        ]
    }
    text = ask.render_body(plan, "本", purpose="実務に使う", recommend=["p3-9", "p10-19"], emphasis=[])
    assert "- [x] ★ 第3章〜第4章（`p3-9` p.3-9・7ページ）\n  - 第3章 状態管理\n  - 第4章 通信\n" in text
    assert text.count("  - 第3章 状態管理") == 2  # 重点の欄にも、含まれる章を出す（短い名前だけでは、中身が分からない）
    assert "  - 第5章" not in text  # 合体していない記事は、題がそのまま出ているので、足さない
    answers = ra.parse_body(check(text, ask.START, "実務に使う", "3色（注意を積極的に）"))
    assert answers.target_ids == ["p3-9", "p10-19"]  # 下の見出しの行は、チェックボックスとして読まない


def test_ids_with_a_letter_suffix_are_read(tmp_path):
    plan = {
        "articles": [
            {"id": "p353", "title": "A", "first": 353, "last": 353},
            {"id": "p353b", "title": "B", "first": 353, "last": 353},
        ]
    }
    text = ask.render_body(plan, "本", purpose="実務に使う", recommend=["p353", "p353b"], emphasis=[])
    assert ra.parse_body(text).target_ids == ["p353", "p353b"]


def test_summary_choice_goes_to_reading_and_standard_is_the_default():
    base = check(body(), ask.START, "実務に使う", "3色（注意を積極的に）")
    r = ra.resolve(ra.parse_body(base), TITLES)
    assert r.status == "ready" and r.reading["summary"] == "standard"  # 標準が最初から選ばれている
    r = ra.resolve(ra.parse_body(check(base, "短め（")), TITLES)
    assert r.reading["summary"] == "short"  # 別のものにチェックを付ければ、そちら
    # 古い Issue（「付けない」があった）のチェックも読める
    old = base.replace("- [x] 標準", "- [x] 付けない\n- [ ] 標準")
    assert "summary" not in ra.resolve(ra.parse_body(old), TITLES).reading


def test_two_summary_choices_are_incomplete():
    b = check(body(), ask.START, "実務に使う", "3色（注意を積極的に）", "短め（")
    b = uncheck(b, "標準（").replace(
        "- [x] 短め", "- [x] 付けない\n- [x] 短め"
    )  # 推奨でないものが2つ（古い Issue の「付けない」を含む）
    r = ra.resolve(ra.parse_body(b), TITLES)
    assert r.status == "incomplete" and any("要約" in p for p in r.problems)


def test_issue_tells_when_the_plan_was_inferred_without_a_toc():
    plan = {
        "articles": [
            {
                "id": "p1-9",
                "title": "記事",
                "first": 1,
                "last": 9,
                "name": "記事",
                "chars": 5000,
                "note": "目次が無かったため、本文から推定した分け方",
            }
        ]
    }
    text = ask.render_body(plan, "本", purpose="実務に使う", recommend=["p1-9"], emphasis=[])
    assert "目次（ブックマーク）が無かった" in text
    plan["articles"][0]["note"] = ""
    assert "目次（ブックマーク）" not in ask.render_body(
        plan, "本", purpose="実務に使う", recommend=["p1-9"], emphasis=[]
    )


def test_output_choice_goes_to_reading_and_needs_a_summary():
    base = check(body(), ask.START, "実務に使う", "3色（注意を積極的に）")
    assert "output" not in ra.resolve(ra.parse_body(base), TITLES).reading  # 選ばない（古い Issue も）= PDF
    no_summary = uncheck(base, "標準（")  # 古い Issue（要約を選んでいない）
    r = ra.resolve(ra.parse_body(check(no_summary, "サマリーIssueのみ（")), TITLES)
    assert r.status == "incomplete" and any("サマリー" in p for p in r.problems)  # 要約が要る
    r = ra.resolve(ra.parse_body(check(base, "サマリーIssueのみ（")), TITLES)
    assert r.status == "ready" and r.reading["output"] == "issue"
    r = ra.resolve(ra.parse_body(check(base, "両方（", "短め（")), TITLES)
    assert r.reading["output"] == "both"
    r = ra.resolve(ra.parse_body(check(base, "PDFにマーカー（")), TITLES)
    assert r.status == "ready" and "output" not in r.reading
    assert (
        ra.resolve(ra.parse_body(check(base, "両方（", "PDFにマーカー（", "標準（")), TITLES).reading["output"]
        == "both"
    )
    # 推奨でないものが2つは、矛盾
    assert (
        ra.resolve(ra.parse_body(check(base, "両方（", "サマリーIssueのみ（", "標準（")), TITLES).status == "incomplete"
    )


def test_web_source_recommends_issue_output(tmp_path):
    plan = {"articles": [{"id": "p1-9", "title": "A", "first": 1, "last": 9}]}
    text = ask.render_body(
        plan, "本", purpose="実務に使う", recommend=["p1-9"], emphasis=[], output="サマリーIssueのみ"
    )
    assert "サマリーIssueのみ（PDFは作らず、別のIssueに章ごとの要約・参考文献をまとめる） ← 推奨" in text


def test_sections_are_output_then_summary_then_color():
    b = body()
    assert b.index("### 仕上がり") < b.index("### 日本語の要約") < b.index("### 使う色")


def test_color_is_not_asked_when_the_output_is_summary_issue_only():
    only = body(output="サマリーIssueのみ")
    color = only[only.index("### 使う色") :]
    assert "- [x] 3色" not in color and "- [x] 2色" not in color  # 色は選ばない（チェックを付けない）
    assert "← 推奨" in color  # PDF に戻したときの既定は、印だけ残す
    r = ra.resolve(ra.parse_body(check(only, ask.START)), TITLES)
    assert r.status == "ready" and r.reading["output"] == "issue"
    assert "colors" not in r.reading and "warning" not in r.reading  # マーカーを付けないので、色を決めない
    # 色にチェックが付いていても、使わない（選んであっても矛盾にしない）
    r = ra.resolve(
        ra.parse_body(check(only, ask.START, "3色（注意を積極的に）", "2色（「用語・根拠」と「方針・実践」")), TITLES
    )
    assert r.status == "ready" and "colors" not in r.reading


def test_color_is_required_unless_the_output_is_summary_issue_only():
    for output in ("PDFにマーカー", "両方"):
        b = check(body(output=output), ask.START)
        assert ra.resolve(ra.parse_body(b), TITLES).status == "ready"  # 推奨の色が最初から付いている
        none = uncheck(b, "3色（注意を積極的に）")
        assert any("使う色" in p for p in ra.resolve(ra.parse_body(none), TITLES).problems)


def test_summary_added_next_to_a_short_recommendation_replaces_it():
    """要約の推奨が「短め」のとき、推奨を外さずに「標準」を足しても、標準を写す（往復テストで見つかった）。"""
    b = check(body(summary="短め"), ask.START, "標準")
    r = ra.resolve(ra.parse_body(b), TITLES)
    assert r.status == "ready" and r.reading["summary"] == "standard"


def test_an_id_like_text_in_a_chapter_title_is_not_read_as_another_article():
    """章の名前に `p5` のような文字があっても、その行の記事（末尾の「（`ID` p.…）」）だけを読む。

    往復テストで見つかった。
    """
    plan = {
        "pdf": "b.pdf",
        "articles": [
            {"id": "p1-4", "title": "設定`p9`の例", "first": 1, "last": 4, "readable": "ok", "target": None},
            {"id": "p5-9", "title": "`p1-4`を読む", "first": 5, "last": 9, "readable": "ok", "target": None},
        ],
    }
    text = ask.render_body(plan, "本", purpose="実務に使う", recommend=["p1-4", "p5-9"], emphasis=["p1-4"])
    r = ra.evaluate_body(plan, check(text, ask.START))
    assert r.status == "ready", r.problems
    assert r.targets == ["p1-4", "p5-9"] and r.reading["emphasis"] == ["設定`p9`の例"]


def test_translation_is_on_by_default_and_sits_right_above_start():
    lines = [ln for ln in body(translate=True).splitlines() if ln.startswith("- [")]
    assert lines[-2:] == [f"- [x] {ask.TRANSLATE}{ask.RECOMMENDED}", f"- [ ] {ask.START}"]
    assert ask.TRANSLATE not in body()  # 原文が英語でない資料には、出さない


def test_translation_is_recommended_for_a_foreign_text_and_can_be_turned_off():
    """原文が日本語でない資料では、最初から付いている。何もしなければ和訳を作り、外せば作らない。"""
    b = body(translate=True)
    assert f"- [x] {ask.TRANSLATE}{ask.RECOMMENDED}" in b
    kept = ra.resolve(ra.parse_body(check(b, ask.START)), TITLES)
    off = ra.resolve(ra.parse_body(check(uncheck(b, ask.TRANSLATE), ask.START)), TITLES)
    assert (kept.status, off.status) == ("ready", "ready")
    assert kept.reading == {**off.reading, "translation": True} and "translation" not in off.reading


def test_translation_is_written_to_reading_only_when_checked():
    off = ra.resolve(ra.parse_body(check(uncheck(body(translate=True), ask.TRANSLATE), ask.START)), TITLES)
    on = ra.resolve(ra.parse_body(check(body(translate=True), ask.START, ask.TRANSLATE)), TITLES)
    old = ra.resolve(ra.parse_body(check(body(), ask.START)), TITLES)  # 項目の無い Issue
    assert (off.status, on.status, old.status) == ("ready", "ready", "ready")
    assert on.reading == {**off.reading, "translation": True}
    assert "translation" not in off.reading and "translation" not in old.reading


def test_apply_goes_on_when_the_comment_fails(tmp_path, monkeypatch):
    """反映（articles.json）は済んでいるので、コメントの失敗で止めない（作業が始まらないまま残るため）。"""
    plan_path = tmp_path / "articles.json"
    plan = json.loads(json.dumps(PLAN))
    ra.write_plan(plan_path, plan)
    ready = check(body(), ask.START, "実務に使う", "3色（注意を積極的に）")
    asked = []

    def hang(cmd, **kwargs):
        asked.append(kwargs.get("timeout"))
        raise ra.subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(ra.subprocess, "run", hang)
    ra.apply_and_comment(plan_path, plan, ra.evaluate_body(plan, ready), 5)
    assert ra.layout.read_plan(plan_path)["split"]["approved"]
    assert asked and asked[0]
