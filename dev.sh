#!/usr/bin/env sh
# 画面（web.py）を、開発モードで起動する。app/*.py を変えると、サーバーを立て直し、開いている画面も読み込み直す。
# 使い方: ./dev.sh   （Windows では Git Bash から。ダブルクリックなら dev.bat）
set -e
cd "$(dirname "$0")/app"
PYTHONIOENCODING=utf-8 exec uv run python web.py --dev
