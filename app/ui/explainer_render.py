"""資料を土台に理解を広げる動画の台本（`explainer.py` の台本）を、1920x1080 の MP4 にする（#139）。

各フレームを explainer_player.html の renderAt(t) で描き、Playwright で撮って ffmpeg に流す（ローカルだけ。Chromium と ffmpeg が要る）。

    uv run python -m ui.explainer_render 台本.json --stills 確認用フォルダ
    uv run python -m ui.explainer_render 台本.json --out 出力.mp4
"""

# ruff: noqa: E501  （日本語の説明・Claude への依頼文は、行が長くなる）

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ui import explainer

PLAYER = Path(__file__).resolve().parent / "explainer_player.html"
FPS = 12
PHONE_WIDTH = 693  # スマホを横向きにしたときの、動画の表示幅の目安（CSS px）


class RenderError(ValueError):
    """書き出せなかった（人に向けた文。画面にそのまま出す）。"""


def build_page(timed: dict, work: Path) -> Path:
    embedded = json.dumps(timed, ensure_ascii=False).replace("</", "<\\/")
    page = work / "player.html"
    page.write_text(PLAYER.read_text(encoding="utf-8").replace("/*DATA*/null", embedded), encoding="utf-8")
    return page


def _open(work: Path, script: dict):
    """台本を確かめて時間を割り当て、ページを開く。(playwright の context, page, timed) を返す。"""
    timed = explainer.timeline(explainer.check_script(script))
    if timed["total"] > explainer.MAX_SECONDS:
        raise RenderError(timed["warnings"][0])
    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    try:
        browser = pw.chromium.launch()
    except Exception as e:  # Chromium が無い・合わない
        pw.stop()
        raise RenderError("動画を描くブラウザ（Chromium）を起動できませんでした") from e
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.goto(build_page(timed, work).as_uri())
    return pw, page, timed


def stills(script: dict, out: Path) -> int:
    """場面ごとの静止画を、原寸と、スマホの横向きの大きさで書き出す。"""
    if not shutil.which("ffmpeg"):
        raise RenderError("ffmpeg が見つかりません")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        pw, page, _ = _open(Path(tmp), script)
        try:
            shots = page.evaluate("D.scenes.map((s,i)=>stops(s).map(t=>[i,s.start+t])).flat()")
            count: dict[int, int] = {}
            for scene, t in shots:
                n = count[scene] = count.get(scene, -1) + 1
                full = out / f"scene{scene:02d}_{n}.png"
                page.evaluate("t=>renderAt(t)", t)
                page.screenshot(path=str(full))
                phone = out / f"scene{scene:02d}_{n}_phone.png"
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-loglevel",
                        "error",
                        "-i",
                        str(full),
                        "-vf",
                        f"scale={PHONE_WIDTH}:-1",
                        str(phone),
                    ],
                    check=True,
                )
        finally:
            pw.stop()
    return len(shots)


def encode(script: dict, out: Path, fps: int = FPS, progress=None) -> float:
    """MP4 に書き出す。書き出し中の一時ファイルに書き、できてから置き換える（途中で止まっても、前の MP4 を壊さない）。"""
    if not shutil.which("ffmpeg"):
        raise RenderError("動画を作る部品（ffmpeg）が見つかりません")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_name(out.stem + ".part.mp4")
    with tempfile.TemporaryDirectory() as tmp:
        pw, page, timed = _open(Path(tmp), script)
        try:
            frames = int(timed["total"] * fps)
            # JPEG はフルレンジなので、テレビレンジの yuv420p に直す（スマホで色がずれないように）
            command = [
                "ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-",
                "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-profile:v", "high", "-level", "4.1",
                "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                "-movflags", "+faststart", "-an", str(tmp_out),
            ]  # fmt: skip
            with subprocess.Popen(command, stdin=subprocess.PIPE) as ffmpeg:
                for i in range(frames):
                    page.evaluate("t=>renderAt(t)", i / fps)
                    ffmpeg.stdin.write(page.screenshot(type="jpeg", quality=93))
                    if progress and i % fps == 0:
                        progress(i / frames)
                ffmpeg.stdin.close()
            if ffmpeg.returncode:
                raise RenderError("動画の書き出しに失敗しました（ffmpeg）")
        finally:
            pw.stop()
    tmp_out.replace(out)
    return timed["total"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("script", type=Path, help="台本の JSON")
    ap.add_argument("--stills", type=Path, help="確認用の静止画を書き出すフォルダ")
    ap.add_argument("--out", type=Path, help="書き出す MP4")
    args = ap.parse_args(argv)
    script = json.loads(args.script.read_text(encoding="utf-8"))
    try:
        if args.stills:
            print(f"静止画 {stills(script, args.stills)} 枚: {args.stills}")
        if args.out:
            print(f"書き出しました（{encode(script, args.out):.1f} 秒）: {args.out}")
    except (RenderError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
