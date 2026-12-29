"""Claude が止まろうとしたときに、ruff check と pytest を走らせる（Stop フック）。

「変更したら pytest と ruff を通す」を、プロンプトの依頼でなく、仕組みで強制する
（books-articles #675「検証は、プロンプトでなくフックと CI で強制する」）。

- 走らせるのは、このセッションで Claude が `app/` のファイルを Edit / Write したときだけ
  （印は ruff_format.py が付ける）。チャット・音声・見張りが起動する `claude -p` は `app/` を編集しないので、
  ここでは何もしない。Bash（sed など）での編集は印が付かないので、対象外
- 通らなければ、終了コード 2 で、出力の末尾を Claude に返し、直させる。通れば印を消す
- 3回続けて通らなければ、あきらめて止める（人に報告させる）。延々と回らないように
- 9分で終わらなければ、打ち切って止める（フックは10分で切られる）。遅い検査は CI とコミット前のフックが受け持つ
- 一時的に止めたいときは、環境変数 DOPAGAKI_STOP_CHECK=0
"""

import json
import os
import subprocess
import sys

from hook_state import APP, clear, load, save

MAX_FAILURES = 3
TIMEOUT = 540  # 秒。フックの上限（600秒）より短く
TAIL = 80  # Claude に返す出力の行数


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONUTF8": "1"}
    return subprocess.run(
        cmd, cwd=APP, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT, env=env
    )


def tail(text: str) -> str:
    return "\n".join(text.strip().splitlines()[-TAIL:])


def tell_user(message: str) -> None:
    print(json.dumps({"systemMessage": message}, ensure_ascii=False))


def main() -> int:
    sys.stderr.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    if os.environ.get("DOPAGAKI_STOP_CHECK") == "0":
        return 0
    try:
        session = json.load(sys.stdin)["session_id"]
    except (ValueError, KeyError, TypeError):
        return 0
    state = load(session)
    if not state.get("edited"):
        return 0

    checks = [
        ("ruff check", ["uv", "run", "ruff", "check", "."]),
        ("pytest", ["uv", "run", "python", "-m", "pytest", "-q", "-x", "-n", "2"]),
    ]
    for name, cmd in checks:
        try:
            done = run(cmd)
        except subprocess.TimeoutExpired:
            clear(session)
            minutes = TIMEOUT // 60
            tell_user(f"Stop フック: {name} が {minutes} 分で終わらず、打ち切りました。手元で走らせてください。")
            return 0
        except OSError as e:
            tell_user(f"Stop フック: {name} を起動できませんでした（{e}）。")
            return 0
        if done.returncode == 0:
            continue
        failures = state.get("failures", 0) + 1
        if failures >= MAX_FAILURES:
            clear(session)
            tell_user(f"Stop フック: {name} が {MAX_FAILURES} 回続けて通らなかったので、止めました。直っていません。")
            return 0
        save(session, {**state, "failures": failures})
        print(
            f"{name} が通りません（{failures}/{MAX_FAILURES} 回目）。直してから終えてください。"
            f"テストを書き換えて通すのではなく、コードを直してください。\n\n{tail(done.stdout + done.stderr)}",
            file=sys.stderr,
        )
        return 2

    clear(session)
    return 0


if __name__ == "__main__":
    sys.exit(main())
