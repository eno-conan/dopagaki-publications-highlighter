"""output/ の置き場所（出どころごと: pdf / url）。"""

import json

import start
from core import layout


def test_find_book_looks_in_both_kinds_and_defaults_to_pdf(tmp_path):
    (tmp_path / "url" / "記事").mkdir(parents=True)
    (tmp_path / "pdf" / "本").mkdir(parents=True)
    assert layout.find_book(tmp_path, "記事") == tmp_path / "url" / "記事"
    assert layout.find_book(tmp_path, "本") == tmp_path / "pdf" / "本"
    assert layout.find_book(tmp_path, "新しい") == tmp_path / "pdf" / "新しい"
    assert [p.name for p in layout.book_folders(tmp_path)] == ["本", "記事"]
    assert layout.book_kind(tmp_path / "url" / "記事") == "url"


def test_migrate_sorts_old_folders_by_source_json_and_leaves_hidden_ones(tmp_path):
    (tmp_path / "古い記事").mkdir()
    (tmp_path / "古い記事" / "source.json").write_text(json.dumps({"url": "https://example.com/"}), encoding="utf-8")
    (tmp_path / "古い本").mkdir()
    (tmp_path / ".lockprobe").mkdir()
    moved = layout.migrate(tmp_path)
    assert sorted(moved) == ["pdf/古い本", "url/古い記事"]
    assert (tmp_path / "url" / "古い記事" / "source.json").is_file()
    assert (tmp_path / "pdf" / "古い本").is_dir() and (tmp_path / ".lockprobe").is_dir()
    assert layout.migrate(tmp_path) == []  # 2回目は、何も動かさない


def test_a_pdf_from_a_web_page_goes_under_url(tmp_path):
    (tmp_path / "output" / "url" / "記事").mkdir(parents=True)  # 変換のときに、出どころを置いてある
    pdf = tmp_path / "記事.pdf"
    pdf.write_bytes(b"%PDF-x")
    assert start.move_to_output(pdf, tmp_path / "output") == tmp_path / "output" / "url" / "記事" / "記事.pdf"
