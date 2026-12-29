"""Edit / Write のあとに、編集した Python ファイルだけを ruff format し、ruff check（検査）をかける（PostToolUse フック）。

app/ の外のファイルや、Python 以外は何もしない。`ruff format .` のように全体にはかけない
（関係ないファイルの差分が出るため）。検査は直さずに報告だけする（終了コード 2 で、違反を Claude に返す）。
整形そのものの失敗は作業を止めず、標準エラーに出すだけ。
app/ のファイル（Python 以外も）を編集したら、Stop フック（stop_check.py）がテストを走らせるよう、印を付ける。
"""

import json
import subprocess
import sys
from pathlib import Path

from hook_state import APP, mark_edited


def main() -> int:
    sys.stderr.reconfigure(encoding="utf-8")  # Windows の既定（cp932）だと、見出しが文字化けする
    try:
        data = json.load(sys.stdin)
        path = Path(data["tool_input"]["file_path"]).resolve()
    except (ValueError, KeyError, TypeError, OSError):
        return 0
    if APP in path.parents and data.get("session_id"):
        mark_edited(data["session_id"])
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
