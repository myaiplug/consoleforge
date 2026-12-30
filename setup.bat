@echo off
echo === ConsoleForge setup (v1.1) ===
where python >nul 2>nul
if errorlevel 1 (
  echo Python 3 is required. Install from https://www.python.org/downloads/ and check "Add Python to PATH".
  pause
  exit /b 1
)
python --version
python hub.py init
echo.
echo Next: edit config.local.json with your 3 console IPs and Xbox Device Portal credentials.
echo Then run START.bat to open the dashboard.
pause
