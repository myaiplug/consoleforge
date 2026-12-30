@echo off
cd /d "%~dp0"
echo Starting ConsoleForge dashboard at http://127.0.0.1:8500 ...
start "" "http://127.0.0.1:8500"
python hub.py serve
pause
