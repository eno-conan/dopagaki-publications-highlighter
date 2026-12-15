@echo off
rem Dev entry (see also dev.sh): restarts the server when app/*.py changes and reloads open pages.
chcp 65001 > nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0app"
uv run python web.py --dev
echo.
pause
