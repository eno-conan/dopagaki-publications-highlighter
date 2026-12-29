"""全文の和訳（translations/<ID>.md）の、対象の判定・点検・読み込みのテスト。"""

import json

import pymupdf
import pytest

import pipeline
import translation

ENGLISH = "Agent skills are written in large numbers but rarely tested before release. " * 12
JAPANESE = "スキルは大量に書かれているのに、ほとんど試験されないまま使われている。" * 12


def make_book(folder, pages, *, ask=True, target=None):
    """pages の1つを1ページ・1記事にした資料。ask は、回答で和訳を頼んだか。"""
    folder.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(40, 40, 550, 800), text, fontname="japan", fontsize=9)
    doc.save(folder / "b.pdf")
    doc.close()
    articles = [
        {"id": f"p{n}", "title": f"章{n}", "first": n, "last": n, "target": target is None or n in target}
        for n in range(1, len(pages) + 1)
    ]
    plan = folder / "articles.json"
    plan.write_text(json.dumps({"pdf": "b.pdf", "articles": articles}, ensure_ascii=False), "utf-8")
    (folder / "reading.json").write_text(json.dumps({"translation": True} if ask else {}), "utf-8")
    return plan


def write(plan, article_id, text):
    folder = plan.parent / "translations"
    folder.mkdir(exist_ok=True)
    (folder / f"{article_id}.md").write_text(text, "utf-8")


@pytest.mark.parametrize(
    ("text", "english"),
    [
        (ENGLISH, True),
        (JAPANESE, False),
        (JAPANESE + "Agent Skills API", False),
        ("", False),
        ("2026 100% --- 42", False),
        ("someone@example.com\n" * 2, False),  # 文字のほとんど無い表紙・扉（購入者のメールアドレスだけ、など）
        (ENGLISH * 2 + "おすすめの記事はこちらから、ぜひご覧ください。" * 7, True),  # 日本語の広告が混ざる
    ],
)
def test_is_english(text, english):
    assert translation.is_english(text) is english


def test_offered_only_when_an_english_article_can_be_read(tmp_path):
    assert translation.offered(make_book(tmp_path / "en", [ENGLISH]))
    assert translation.offered(make_book(tmp_path / "mixed", [JAPANESE, ENGLISH]))
    assert not translation.offered(make_book(tmp_path / "ja", [JAPANESE]))
    plan = make_book(tmp_path / "gone", [ENGLISH])
    (plan.parent / "b.pdf").unlink()
    assert not translation.offered(plan)


def test_not_offered_for_a_video(tmp_path):
    plan = make_book(tmp_path / "v", [ENGLISH])
    (plan.parent / "source.json").write_text('{"kind": "video", "url": "https://example.com/v"}', "utf-8")
    assert not translation.offered(plan)


def test_wanted_is_the_english_targets_only_when_asked(tmp_path):
    assert translation.wanted(make_book(tmp_path / "a", [ENGLISH, JAPANESE, ENGLISH], target=[1, 2])) == ["p1"]
    assert translation.wanted(make_book(tmp_path / "b", [ENGLISH], ask=False)) == []


def test_missing_and_half_finished_translations_are_reported(tmp_path):
    plan = make_book(tmp_path / "a", [ENGLISH, ENGLISH, ENGLISH])
    write(plan, "p2", "# 題\n\n途中まで。")
    write(plan, "p3", "# 題\n\n" + JAPANESE)
    found = translation.problems(plan)
    assert len(found) == 2
    assert "p1" in found[0] and "まだありません" in found[0]
    assert "p2" in found[1] and "短すぎます" in found[1]


def test_rerun_after_the_pdf_was_deleted_does_not_stop(tmp_path):
    """「サマリーIssueのみ」は、仕上げのあと PDF を消す。もう一度動かしても、止めない。"""
    plan = make_book(tmp_path / "a", [ENGLISH])
    write(plan, "p1", "# 題\n\n" + JAPANESE)
    (plan.parent / "b.pdf").unlink()
    assert translation.problems(plan) == []


def test_load_follows_the_article_order_and_uses_the_first_heading_as_the_title(tmp_path):
    plan = make_book(tmp_path / "a", [ENGLISH, ENGLISH, ENGLISH])
    write(plan, "p2", "見出しの無い訳文。")
    write(plan, "p1", "# 訳した題\n\n## 節\n\n> [!TIP]\n> 先に試す\n\n```\nx = 1 < 2\n```\n")
    write(plan, "p3", "  \n")  # 空のものは出さない
    first, second = translation.load(plan.parent)
    assert (first["id"], first["title"], second["title"]) == ("p1", "訳した題", "章2")
    assert "訳した題" not in first["html"]  # 題は、章の見出しに1回だけ出す
    assert "<h4>節</h4>" in first["html"] and "malert-tip" in first["html"] and "x = 1 &lt; 2" in first["html"]


def test_load_without_translations_is_empty(tmp_path):
    assert translation.load(make_book(tmp_path / "a", [ENGLISH]).parent) == []


def test_pipeline_does_not_finish_or_delete_the_pdf_until_translated(tmp_path, monkeypatch, capsys):
    plan = make_book(tmp_path / "a", [ENGLISH])
    (plan.parent / "reading.json").write_text('{"translation": true, "output": "issue"}', "utf-8")
    monkeypatch.setattr(pipeline.reference_domains, "run", lambda: None)
    monkeypatch.setattr(pipeline.records_table, "main", lambda argv: 0)
    assert pipeline.main(["--plan", str(plan)]) == 1
    assert "全文の和訳（translations/p1.md）がまだありません" in capsys.readouterr().out
    assert (plan.parent / "b.pdf").is_file()
    write(plan, "p1", "# 題\n\n" + JAPANESE)
    assert pipeline.main(["--plan", str(plan)]) == 0
