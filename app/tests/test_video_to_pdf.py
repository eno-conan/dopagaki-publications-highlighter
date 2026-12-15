"""YouTube の動画の字幕を PDF にして取り込む部分のテスト（YouTube には、つながない）。"""

from __future__ import annotations

import json

import pymupdf
import pytest

import start
import video_to_pdf
import web
import web_to_pdf
from core import layout
from web_to_pdf import ConvertError

VTT = """WEBVTT
Kind: captions
Language: en

00:00:01.000 --> 00:00:03.000 align:start position:0%
[music]
&gt;&gt; Hi everyone, I work on <00:00:02.000><c>Glean</c>

00:00:03.000 --> 00:00:05.000 align:start position:0%
&gt;&gt; Hi everyone, I work on Glean
this is the second line

00:00:05.000 --> 00:00:07.000 align:start position:0%
this is the second line
and the third line

00:01:20.000 --> 00:01:22.000
a later paragraph
"""


def info(**kw):
    base = {
        "id": "K5_ST-kMrvY",
        "title": "Stop Paying <b>LLM</b> Prices — Glean",
        "channel": "AI Engineer",
        "duration": 964,
        "language": "en-US",
        "description": "Glean Assistant and Jev (TypeSafe).",
        "subtitles": {},
        "automatic_captions": {
            "ar-orig": [{"ext": "vtt", "url": "https://example.com/ar"}],
            "en-orig": [{"ext": "vtt", "url": "https://example.com/en"}],
            "en": [{"ext": "vtt", "url": "https://example.com/en-translated"}],
        },
    }
    return base | kw


# --------------------------------------------------------------------------- URL


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=K5_ST-kMrvY",
        "https://youtube.com/watch?v=K5_ST-kMrvY&t=30s&list=PLx",
        "https://m.youtube.com/watch?v=K5_ST-kMrvY",
        "https://youtu.be/K5_ST-kMrvY?si=abc",
        "https://www.youtube.com/shorts/K5_ST-kMrvY",
        "https://www.youtube.com/live/K5_ST-kMrvY",
        "https://www.youtube.com/embed/K5_ST-kMrvY",
    ],
)
def test_parse_video_url_accepts_youtube_video_urls(url):
    assert video_to_pdf.parse_video_url(url) == ("K5_ST-kMrvY", "https://www.youtube.com/watch?v=K5_ST-kMrvY")


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://example.com/watch?v=K5_ST-kMrvY",  # YouTube 以外（行き先を、許可リストの外に出さない）
        "https://www.youtube.com.evil.example/watch?v=K5_ST-kMrvY",
        "https://www.youtube.com/playlist?list=PLxxxxxxxx",
        "https://www.youtube.com/@channel",
        "https://www.youtube.com/watch?v=short",
        "ftp://www.youtube.com/watch?v=K5_ST-kMrvY",
        "https://u:p@www.youtube.com/watch?v=K5_ST-kMrvY",
        "http://169.254.169.254/",
    ],
)
def test_parse_video_url_refuses_everything_else(url):
    with pytest.raises(ValueError):
        video_to_pdf.parse_video_url(url)


# --------------------------------------------------------------------------- 断る条件・字幕の選び方


def test_pick_caption_uses_the_original_of_the_spoken_language_not_the_translations():
    lang, auto, url = video_to_pdf.pick_caption(info())
    assert (lang, auto, url) == ("en", True, "https://example.com/en")  # ar-orig（先頭）でも、英語の翻訳（en）でもない


def test_pick_caption_prefers_the_uploaders_subtitles():
    manual = {"en": [{"ext": "vtt", "url": "https://example.com/manual"}], "live_chat": [{"ext": "json", "url": "x"}]}
    assert video_to_pdf.pick_caption(info(subtitles=manual)) == ("en", False, "https://example.com/manual")


def test_pick_caption_returns_none_without_captions():
    assert video_to_pdf.pick_caption(info(automatic_captions={})) is None
    only_translation = {"fr": [{"ext": "vtt", "url": "https://example.com/fr"}]}
    assert video_to_pdf.pick_caption(info(automatic_captions=only_translation)) is None  # 英語の字幕としては使わない


def test_check_info_refuses_long_videos_live_streams_and_no_captions():
    assert video_to_pdf.check_info(info(duration=video_to_pdf.MAX_SECONDS))[0] == "en"  # ちょうど2時間は取り込める
    with pytest.raises(ConvertError, match="長すぎ"):
        video_to_pdf.check_info(info(duration=video_to_pdf.MAX_SECONDS + 1))
    with pytest.raises(ConvertError, match="ライブ"):
        video_to_pdf.check_info(info(is_live=True))
    with pytest.raises(ConvertError, match="ライブ"):
        video_to_pdf.check_info(info(live_status="is_upcoming"))
    with pytest.raises(ConvertError, match="字幕がない"):
        video_to_pdf.check_info(info(automatic_captions={}))
    with pytest.raises(ConvertError, match="長さ"):
        video_to_pdf.check_info(info(duration=None))


def test_download_errors_are_explained_without_the_raw_message():
    f = video_to_pdf.explain_download_error
    assert "非公開" in f("ERROR: [youtube] x: Private video. Sign in if you've been granted access")
    assert "断りました" in f("ERROR: Sign in to confirm you’re not a bot")
    assert "確かめ" not in f("something strange")  # 分からないものは、丸めた文
    assert "something strange" not in f("something strange")


# --------------------------------------------------------------------------- 字幕 → 文章


def test_parse_vtt_drops_tags_entities_sound_notes_and_rolling_repeats():
    lines = video_to_pdf.parse_vtt(VTT)
    assert [text for _, text in lines] == [
        ">> Hi everyone, I work on Glean",
        "this is the second line",
        "and the third line",
        "a later paragraph",
    ]
    assert lines[0][0] == 1 and lines[-1][0] == 80


def test_paragraphs_split_by_time_and_chapters():
    lines = [(0, "a"), (30, "b"), (65, "c"), (90, "d")]
    assert video_to_pdf.paragraphs(lines) == [(0, "a b", False), (65, "c d", False)]
    chapters = [{"start_time": 0, "title": "Intro"}, {"start_time": 60, "title": "Main"}]
    assert video_to_pdf.paragraphs(lines, chapters) == [
        (0, "Intro", True),
        (0, "a b", False),
        (60, "Main", True),
        (65, "c d", False),
    ]
    assert video_to_pdf.clock(3725) == "1:02:05" and video_to_pdf.clock(125) == "02:05"


def test_html_escapes_untrusted_text_and_has_one_heading():
    html = video_to_pdf.build_html(
        info(description="<script>alert(1)</script>"), "https://www.youtube.com/watch?v=x", "en", True,
        [(0, "<img src=x onerror=alert(1)>", False)],
    )  # fmt: skip
    assert "<script>" not in html and "<img" not in html
    assert html.count("<h1>") == 1 and "<h2" not in html  # しおりは、タイトルだけ（動画1本を1記事として扱う）
    assert "自動字幕" in html and "聞き間違い" in html


def test_html_for_manual_captions_does_not_claim_speech_recognition():
    html = video_to_pdf.build_html(info(), "https://www.youtube.com/watch?v=x", "ja", False, [(0, "こんにちは", False)])
    assert "投稿者がつけた字幕" in html and "聞き間違い" not in html


# --------------------------------------------------------------------------- 取り込み


def fake_fetch(monkeypatch, data=None, body=VTT, auto=True):
    data = data or info()
    monkeypatch.setattr(video_to_pdf, "fetch_caption", lambda video_id: (data, "en", auto, body))
    monkeypatch.setattr(video_to_pdf, "fetch_info", lambda video_id: data)


def test_convert_makes_a_pdf_and_leaves_the_source_under_output_video(tmp_path, monkeypatch):
    fake_fetch(monkeypatch)
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    pdf = video_to_pdf.convert("https://youtu.be/K5_ST-kMrvY", "talk", inbox, output)
    assert pdf == inbox / "talk.pdf"
    source = json.loads((output / "video" / "talk" / "source.json").read_text(encoding="utf-8"))
    assert source["url"] == "https://www.youtube.com/watch?v=K5_ST-kMrvY"
    assert source["kind"] == "video" and source["duration"] == 964
    assert source["caption"] == {"language": "en", "auto": True}
    with pymupdf.open(pdf) as doc:
        text = "".join(page.get_text() for page in doc)
        assert len(doc.get_toc()) == 1  # 章の分け方の案が、1記事になる
    assert "second line" in text and "Glean Assistant" in text and "AI Engineer" in text
    assert not list(inbox.glob("*.tmp"))
    assert layout.book_kind(output / "video" / "talk") == "video"
    assert layout.LABELS["video"] == "動画"


def test_convert_refuses_an_empty_caption(tmp_path, monkeypatch):
    fake_fetch(monkeypatch, body="WEBVTT\n\n")
    with pytest.raises(ConvertError, match="空"):
        video_to_pdf.convert("https://youtu.be/K5_ST-kMrvY", "talk", tmp_path / "inbox", tmp_path / "output")
    assert not (tmp_path / "output" / "video").exists()


def test_pending_video_request_is_converted_by_the_shared_loop(tmp_path, monkeypatch):
    fake_fetch(monkeypatch)
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    web_to_pdf.write_request(inbox, "talk", "https://youtu.be/K5_ST-kMrvY", kind="video")
    assert web_to_pdf.request_kind(web_to_pdf.request_path(inbox, "talk")) == "video"
    assert web_to_pdf.convert_pending(inbox, output) == [("talk", None)]
    assert (inbox / "talk.pdf").is_file() and not web_to_pdf.pending_requests(inbox)
    # 取り込みは、動画由来の PDF を output/video/ の下へ移す
    assert start.move_to_output(inbox / "talk.pdf", output) == output / "video" / "talk" / "talk.pdf"


def test_a_failed_video_request_keeps_its_kind_and_reason(tmp_path, monkeypatch):
    def refuse(_video_id):
        raise ConvertError("この動画には字幕がないので、取り込めません")

    monkeypatch.setattr(video_to_pdf, "fetch_caption", refuse)
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    web_to_pdf.write_request(inbox, "talk", "https://youtu.be/K5_ST-kMrvY", kind="video")
    assert web_to_pdf.convert_pending(inbox, output) == [("talk", "この動画には字幕がないので、取り込めません")]
    failed = inbox / web_to_pdf.FAILED / "talk.url.json"
    assert web_to_pdf.request_kind(failed) == "video"
    assert web_to_pdf.failed_requests(inbox)[0][:2] == ("talk", "この動画には字幕がないので、取り込めません")


def test_web_requests_are_still_web_by_default(tmp_path):
    path = web_to_pdf.write_request(tmp_path, "a", "https://example.com/a")
    assert json.loads(path.read_text(encoding="utf-8")) == {"url": "https://example.com/a"}  # 古い印と同じ形
    assert web_to_pdf.request_kind(path) == "web"


# --------------------------------------------------------------------------- 画面の受け口


def test_save_video_checks_the_video_then_puts_a_pending_mark(tmp_path, monkeypatch):
    fake_fetch(monkeypatch)
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    name = web.save_video("https://youtu.be/K5_ST-kMrvY", "", inbox, output)
    assert name.startswith("Stop-Paying")  # 動画のタイトルから付ける
    assert "/" not in name and "<" not in name
    mark = json.loads(web_to_pdf.request_path(inbox, name).read_text(encoding="utf-8"))
    assert mark == {"url": "https://www.youtube.com/watch?v=K5_ST-kMrvY", "kind": "video"}
    with pytest.raises(ValueError, match="すでに"):
        web.save_video("https://youtu.be/K5_ST-kMrvY", "", inbox, output)
    assert web.save_video("https://youtu.be/K5_ST-kMrvY", "別名", inbox, output) == "別名"


def test_save_video_refuses_before_leaving_a_mark(tmp_path, monkeypatch):
    fake_fetch(monkeypatch, data=info(duration=3 * 3600))
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    with pytest.raises(ValueError, match="長すぎ"):
        web.save_video("https://youtu.be/K5_ST-kMrvY", "", inbox, output)
    with pytest.raises(ValueError, match="YouTube"):
        web.save_video("https://example.com/watch?v=K5_ST-kMrvY", "", inbox, output)
    assert not web_to_pdf.pending_requests(inbox)


def test_pending_and_failed_videos_are_described_as_videos_not_web_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    web_to_pdf.write_request(inbox, "waiting", "https://youtu.be/K5_ST-kMrvY", kind="video")
    web_to_pdf.write_request(inbox, "page", "https://example.com/a")
    web_to_pdf.write_request(inbox, "broken", "https://youtu.be/K5_ST-kMrvY", kind="video")
    web_to_pdf.fail(inbox, web_to_pdf.request_path(inbox, "broken"), "この動画には字幕がないので、取り込めません")
    books = {b["name"]: b for b in web.status_payload(output, inbox)["books"]}
    assert "YouTube の動画" in books["waiting"]["detail"] and "Web ページ" not in books["waiting"]["detail"]
    assert "Web ページです" in books["page"]["detail"]
    assert books["broken"]["label"] == "変換できません"
    failure = books["broken"]["failure"]
    assert "動画の字幕" in failure["what"] and "字幕がない" in failure["reason"]


# --------------------------------------------------------------------------- 質問の Issue・サマリー Issue


def plan_for(tmp_path):
    arts = [{"id": "a1", "title": "動画", "first": 1, "last": 6, "target": True}]
    return {"articles": arts}


def test_question_issue_offers_only_the_summary_issue_for_a_video(tmp_path):
    import ask_issue

    plan = plan_for(tmp_path)
    kwargs = {"purpose": "実務に使う", "recommend": ["a1"], "emphasis": []}
    video = ask_issue.render_body(plan, "talk", output="サマリーIssueのみ", video=True, **kwargs)
    assert "- [x] サマリーIssueのみ" in video
    assert "] PDFにマーカー" not in video and "] 両方" not in video  # 選択肢の行だけを見る
    web_page = ask_issue.render_body(plan, "page", output="サマリーIssueのみ", **kwargs)
    assert "] PDFにマーカー" in web_page and "] 両方" in web_page  # Web ページは、今までどおり


def test_summary_issue_says_the_captions_may_be_misheard(tmp_path):
    import digest

    source = {
        "url": "https://www.youtube.com/watch?v=K5_ST-kMrvY",
        "kind": "video",
        "caption": {"language": "en", "auto": True},
        "fetched": "2026-11-28T10:00:00+09:00",
    }
    body = digest.render_body(plan_for(tmp_path), source)
    assert "聞き間違い" in body and "https://www.youtube.com/watch?v=K5_ST-kMrvY" in body
    manual = digest.render_body(plan_for(tmp_path), source | {"caption": {"language": "ja", "auto": False}})
    assert "投稿者がつけた字幕" in manual and "聞き間違い" not in manual


def test_check_info_says_when_youtube_refused_instead_of_missing_duration():
    warnings = ["[youtube] Sign in to confirm you’re not a bot."]
    with pytest.raises(video_to_pdf.ConvertError, match="断りました"):
        video_to_pdf.check_info({"title": "x"}, warnings)
    with pytest.raises(video_to_pdf.ConvertError, match="断りました"):
        video_to_pdf.check_info({"title": "x", "_warnings": warnings})
    with pytest.raises(video_to_pdf.ConvertError, match="長さが分からない"):
        video_to_pdf.check_info({"title": "x"}, [])
