"""資料を土台に理解を広げる動画（#139）: 台本の確認・時間の割り当て・Claude への依頼・書き出し・画面の API。"""

from __future__ import annotations

import copy
import json
import subprocess
import time
from pathlib import Path

import pytest

import start
import web
from tests.test_chat import book
from ui import explainer, explainer_render

EXAMPLE = (
    Path(__file__).resolve().parents[2] / ".claude" / "skills" / "explainer-video" / "examples" / "harvey-balls.json"
)


def script():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def test_the_example_script_is_valid_and_fits_the_short_length():
    timed = explainer.timeline(explainer.check_script(script()))
    assert timed["total"] <= explainer.LENGTHS["short"]["limit"]
    assert timed["warnings"] == []


def test_pace_rules_give_each_scene_time_to_look_at_the_figure_first():
    timed = explainer.timeline(explainer.check_script(script()))
    cover, steps, compare, table, summary = timed["scenes"]
    assert cover["dur"] == explainer.COVER
    for scene in (steps, compare, table):
        assert scene["bubbles"][0]["t"] == explainer.LEAD  # 場面が変わったら、まず図だけを見せる
    text = steps["bubbles"][0]["text"]
    assert steps["bubbles"][0]["until"] - steps["bubbles"][0]["t"] == pytest.approx(
        len(text) / 7 + 1.2 + 1.5, abs=0.01
    )  # 読む時間のあと、1.5秒残す
    # 表・比較は、見比べる時間を足す
    assert table["bubbles"][0]["until"] - table["bubbles"][0]["t"] == pytest.approx(
        explainer.bubble_seconds(table["bubbles"][0]["text"], explainer.EXTRA_COMPARE), abs=0.01
    )
    # 吹き出しは同時に1つ。次の吹き出しは、前の吹き出しが終わってから
    assert compare["bubbles"][1]["t"] == compare["bubbles"][0]["until"]
    # 場面は切れ目なく続く
    assert summary["start"] == pytest.approx(table["start"] + table["dur"])


def test_too_long_script_warns_instead_of_speeding_up():
    long = script()
    long["scenes"] += copy.deepcopy(long["scenes"][1:4]) * 3
    timed = explainer.timeline(explainer.check_script(long))
    assert timed["total"] > explainer.LENGTHS["short"]["limit"]
    assert timed["warnings"] and "減らす" in timed["warnings"][0]
    assert (
        timed["scenes"][1]["bubbles"][0]["until"] - timed["scenes"][1]["bubbles"][0]["t"] > 3
    )  # 吹き出しの時間は縮めない


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s.update(scenes=[]),
        lambda s: s["scenes"].pop(0),  # 表紙が無い
        lambda s: s["scenes"][1].update(type="movie"),
        lambda s: s["scenes"][1]["bubbles"][0].update(text="あ" * 41),
        lambda s: s["scenes"][1]["bubbles"][0].update(text="  "),
        lambda s: s["scenes"][1].update(bubbles=[{"text": "あ"}] * 5),
        lambda s: s["scenes"][3]["rows"][0].pop(),  # 表の列がそろわない
        lambda s: s["scenes"][2].update(columns=s["scenes"][2]["columns"][:1]),
        lambda s: s.update(scenes=s["scenes"] * 5),
    ],
)
def test_check_script_rejects_a_broken_script(change):
    broken = script()
    change(broken)
    with pytest.raises(ValueError):
        explainer.check_script(broken)


def test_check_script_normalizes_and_drops_unknown_things():
    raw = script()
    raw["length"] = "huge"
    raw["scenes"][1]["bubbles"][0]["focus"] = 99  # 図の外を指していたら、捨てる
    raw["scenes"][1]["extra"] = "<script>"
    out = explainer.check_script(raw)
    assert out["length"] == explainer.DEFAULT_LENGTH
    assert "focus" not in out["scenes"][1]["bubbles"][0]
    assert "extra" not in out["scenes"][1]


def test_parse_reply_reads_json_inside_text_and_code_fences():
    body = json.dumps(script(), ensure_ascii=False)
    assert explainer.parse_reply(f"はい。\n```json\n{body}\n```\n")["title"] == script()["title"]
    for bad in ("", "台本です", "{壊れた"):
        with pytest.raises(ValueError):
            explainer.parse_reply(bad)


def test_generate_asks_claude_for_the_length_and_direction_and_checks_the_reply(tmp_path):
    asked = []

    def runner(prompt):
        asked.append(prompt)
        return json.dumps(script(), ensure_ascii=False)

    out = explainer.generate("消費税", explainer.material(book(tmp_path)), "standard", "身近な例で", runner)
    assert out["length"] == "standard"
    prompt = asked[0]
    assert "標準" in prompt and "広げる方向は2つ" in prompt and "身近な例で" in prompt
    assert "一体資産は、税抜1万円以下なら1%です。" in prompt  # 材料は、資料の要約
    assert "資料の外" in prompt and "時間（秒）は書かない" in prompt
    with pytest.raises(ValueError):
        explainer.generate("題", "材料", "huge", runner=runner)
    with pytest.raises(ValueError):
        explainer.generate("題", "", "short", runner=runner)
    with pytest.raises(ValueError):
        explainer.generate("題", "材料", "short", "あ" * 201, runner)


def test_save_load_and_status(tmp_path):
    folder = book(tmp_path)
    assert explainer.load_script(folder) is None
    assert explainer.status(folder)["state"] == "none"
    explainer.save_script(folder, explainer.check_script(script()))
    assert explainer.load_script(folder)["title"] == script()["title"]
    explainer.write_status(folder, "running")
    assert explainer.status(folder)["state"] == "running"
    explainer.video_path(folder).write_bytes(b"x")
    explainer.write_status(folder, "done")
    st = explainer.status(folder)
    assert st["state"] == "done" and st["video"] and not st["stale"]
    time.sleep(0.05)
    explainer.save_script(folder, explainer.check_script(script()))
    assert explainer.status(folder)["stale"]  # 台本を直したら、動画は古い


def test_render_writes_an_mp4_and_stills(tmp_path):
    small = {"title": "試し", "scenes": [script()["scenes"][0], script()["scenes"][1]]}
    out = tmp_path / "v.mp4"
    total = explainer_render.encode(small, out, fps=4)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height,pix_fmt", "-of", "csv=p=0", str(out)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert probe == "h264,1920,1080,yuv420p" or probe.endswith("1920,1080,yuv420p") or "1920,1080" in probe
    assert total == explainer.timeline(explainer.check_script(small))["total"]
    assert not list(tmp_path.glob("*.part.mp4"))  # 一時ファイルは残さない
    assert explainer_render.stills(small, tmp_path / "s") >= 3
    assert (tmp_path / "s" / "scene01_1_phone.png").is_file()


def test_render_refuses_a_script_over_three_minutes(tmp_path):
    long = {"title": "長い", "scenes": [script()["scenes"][0]]}
    scene = {"type": "steps", "title": "x", "items": ["a"], "bubbles": [{"text": "あ" * 40}] * 4}
    long["scenes"] += [scene] * 8
    with pytest.raises(explainer_render.RenderError):
        explainer_render.encode(long, tmp_path / "v.mp4")


def setup_book(tmp_path, monkeypatch):
    folder = book(tmp_path)
    monkeypatch.setattr(start, "OUTPUT", folder.parent.parent)
    monkeypatch.setattr(web, "issues_info", lambda: ({}, ""))
    return folder


def test_web_make_save_and_info(tmp_path, monkeypatch):
    setup_book(tmp_path, monkeypatch)
    monkeypatch.setattr(explainer.voice_answers, "run_claude", lambda p: json.dumps(script(), ensure_ascii=False))
    assert web.chat_info("消費税")["explainer"] is True
    assert web.explainer_info("消費税")["script"] is None
    made = web.explainer_make("消費税", "short", "")
    assert made["script"]["total"] > 0 and made["script"]["scenes"][1]["bubbles"][0]["t"] == explainer.LEAD
    assert web.explainer_info("消費税")["script"] is None  # 保存するまでは、保存されない
    saved = web.explainer_save("消費税", script())
    assert saved["script"]["title"] == script()["title"]
    assert web.explainer_info("消費税")["script"]["total"] == saved["script"]["total"]
    with pytest.raises(ValueError):
        web.explainer_save("消費税", {"scenes": []})
    with pytest.raises(ValueError):
        web.explainer_video("消費税")  # まだ書き出していない


def test_web_render_runs_in_the_background_and_one_at_a_time(tmp_path, monkeypatch):
    folder = setup_book(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="先に台本"):
        web.explainer_render_start("消費税")
    web.explainer_save("消費税", script())
    started = []

    def encode(s, out):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"mp4")
        started.append(s)
        return 12.0

    monkeypatch.setattr(web.explainer_render, "encode", encode)
    assert web.explainer_render_start("消費税")["status"]["state"] == "running"
    deadline = time.time() + 5
    while explainer.status(folder)["state"] == "running" and time.time() < deadline:
        time.sleep(0.02)
    st = explainer.status(folder)
    assert st["state"] == "done" and st["video"] and started
    assert web.explainer_video("消費税").read_bytes() == b"mp4"
    # 書き出し中は、ほかの書き出しを断る
    assert web._RENDER_LOCK.acquire(blocking=False)
    try:
        with pytest.raises(ValueError, match="途中"):
            web.explainer_render_start("消費税")
    finally:
        web._RENDER_LOCK.release()


def test_web_render_failure_is_shown_in_plain_words(tmp_path, monkeypatch):
    folder = setup_book(tmp_path, monkeypatch)
    web.explainer_save("消費税", script())

    def boom(s, out):
        raise explainer_render.RenderError("動画を作る部品（ffmpeg）が見つかりません")

    monkeypatch.setattr(web.explainer_render, "encode", boom)
    web.explainer_render_start("消費税")
    deadline = time.time() + 5
    while explainer.status(folder)["state"] == "running" and time.time() < deadline:
        time.sleep(0.02)
    st = explainer.status(folder)
    assert st["state"] == "error" and "ffmpeg" in st["message"]


def test_remote_has_no_video_feature(tmp_path, monkeypatch):
    setup_book(tmp_path, monkeypatch)
    monkeypatch.setenv("DOPAGAKI_REMOTE", "1")
    assert web.chat_info("消費税")["explainer"] is False
    with pytest.raises(web.IssueGone):
        web.explainer_info("消費税")
