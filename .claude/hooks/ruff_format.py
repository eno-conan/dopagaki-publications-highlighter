"""Edit / Write のあとに、編集した Python ファイルだけを ruff format し、ruff check（検査）をかける（PostToolUse フック）。

app/ の外のファイルや、Python 以外は何もしない。`ruff format .` のように全体にはかけない
（関係ないファイルの差分が出るため）。検査は直さずに報告だけする（終了コード 2 で、違反を Claude に返す）。
整形そのものの失敗は作業を止めず、標準エラーに出すだけ。
"""

import json
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"


def main() -> int:
    sys.stderr.reconfigure(encoding="utf-8")  # Windows の既定（cp932）だと、見出しが文字化けする
    try:
        path = Path(json.load(sys.stdin)["tool_input"]["file_path"]).resolve()
    except (ValueError, KeyError, OSError):
        return 0
    if path.suffix != ".py" or not path.is_file() or APP not in path.parents:
        return 0
    ruff = ["uv", "run", "--directory", str(APP), "ruff"]
    try:
        subprocess.run([*ruff, "format", str(path)], check=True, timeout=60, capture_output=True)
        check = subprocess.run([*ruff, "check", str(path)], timeout=60, capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"ruff に失敗しました: {e}", file=sys.stderr)
        return 0
    if check.returncode:
        print(f"ruff check の指摘（{path.name}）:\n{check.stdout}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
