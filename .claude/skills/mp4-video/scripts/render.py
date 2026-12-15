"""scenes.json（場面の並び）から、1920x1080 の MP4 を作る。書き方は ../SKILL.md。

各フレームを player.html の renderAt(t) で描き、Playwright で撮って ffmpeg に流す。app/ で実行する。

    uv run python ../.claude/skills/mp4-video/scripts/render.py scenes.json --stills 確認用フォルダ
    uv run python ../.claude/skills/mp4-video/scripts/render.py scenes.json --out 出力.mp4

画像のパスは、scenes.json のあるフォルダからの相対。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

PLAYER = Path(__file__).resolve().parent / "player.html"
# スマホを横向きにしたときの、動画の表示幅の目安（CSS px）
PHONE_WIDTH = 693


def build_page(scenes: Path, work: Path) -> Path:
    data = json.loads(scenes.read_text(encoding="utf-8"))
    for s in data["scenes"]:
        if s.get("img"):
            img = (scenes.resolve().parent / s["img"]).resolve()
            if not img.is_file():
                raise SystemExit(f"画像がありません: {img}")
            s["img"] = img.as_uri()
    embedded = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = work / "player.html"
    page.write_text(PLAYER.read_text(encoding="utf-8").replace("/*DATA*/null", embedded), encoding="utf-8")
    return page


def stills(page: Page, out: Path) -> None:
    """吹き出しごとの静止画を、原寸と、スマホの横向きの大きさで書き出す。"""
    out.mkdir(parents=True, exist_ok=True)
    shots = page.evaluate("SC.map((s,i)=>stops(s).map(t=>[i,s.start+t])).flat()")
    count: dict[int, int] = {}
    for scene, t in shots:
        n = count[scene] = count.get(scene, -1) + 1
        full = out / f"scene{scene:02d}_{n}.png"
        page.evaluate("t=>renderAt(t)", t)
        page.screenshot(path=str(full))
        phone = out / f"scene{scene:02d}_{n}_phone.png"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(full), "-vf", f"scale={PHONE_WIDTH}:-1", str(phone)],
            check=True,
        )
    print(f"静止画 {len(shots)} 組: {out}")


def encode(page: Page, out: Path, fps: int) -> None:
    total = page.evaluate("TOTAL")
    print(f"合計 {total:.1f} 秒", flush=True)
    # JPEG はフルレンジなので、テレビレンジの yuv420p に直す（直さないと、スマホで色がずれることがある）
    command = [
        "ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-",
        "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p",
        "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-profile:v", "high", "-level", "4.1",
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-movflags", "+faststart", "-an", str(out),
    ]  # fmt: skip
    with subprocess.Popen(command, stdin=subprocess.PIPE) as ffmpeg:
        for i in range(int(total * fps)):
            page.evaluate("t=>renderAt(t)", i / fps)
            ffmpeg.stdin.write(page.screenshot(type="jpeg", quality=93))
            if i % (fps * 10) == 0:
                print(f"{i / fps:.0f}s", flush=True)
    if ffmpeg.returncode:
        raise SystemExit(f"ffmpeg が失敗しました（{ffmpeg.returncode}）")
    print(f"書き出しました: {out}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("scenes", type=Path)
    p.add_argument("--out", type=Path, help="MP4 の出力先")
    p.add_argument("--stills", type=Path, help="確認用の静止画の出力先")
    p.add_argument("--fps", type=int, default=24)
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as work, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.goto(build_page(a.scenes, Path(work)).as_uri())
        page.wait_for_function("window.READY===true || window.FAILED")
        if failed := page.evaluate("window.FAILED||null"):
            raise SystemExit(f"読み込みに失敗しました: {failed}")
        warnings = page.evaluate("check()")
        print("\n".join(warnings) if warnings else "点検: 指摘なし")
        if a.stills:
            stills(page, a.stills)
        if a.out:
            encode(page, a.out, a.fps)
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
