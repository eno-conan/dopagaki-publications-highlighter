"""scenes.json の shot の画像を、4枚ずつ 2x2 に並べた一覧画像にする。

確認用。原寸を全部開く前に、ずれ・重なりを見つける。

python sheet.py <scenes.json> <出力フォルダ>
"""

import json
import subprocess
import sys
from pathlib import Path

scenes, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
imgs = [str(scenes.parent / s["img"]) for s in json.loads(scenes.read_text(encoding="utf-8"))["scenes"] if s.get("img")]
for i in range(0, len(imgs), 4):
    g = imgs[i : i + 4]
    g += [g[-1]] * (4 - len(g))
    args = [a for x in g for a in ("-i", x)]
    fc = (
        "".join(f"[{j}]scale=960:-1[v{j}];" for j in range(4))
        + "[v0][v1][v2][v3]xstack=inputs=4:layout=0_0|w0_0|0_h0|w0_h0"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *args, "-filter_complex", fc, str(out / f"s{i // 4:02d}.png")],
        check=True,
    )
print(f"{len(imgs)} 枚 → {out}")
