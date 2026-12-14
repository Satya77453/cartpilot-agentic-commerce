@echo off
REM CartPilot - one-click local start on Windows.
REM First run: creates .venv, installs requirements and copies .env.example to .env.
REM Then starts the app on http://localhost:8000  (press Ctrl+C to stop).
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  py -3 -m venv .venv 2>nul || python -m venv .venv
  if not exist ".venv\Scripts\python.exe" (
    echo Python was not found. Install Python 3.12 from python.org and tick "Add python.exe to PATH".
    pause
    exit /b 1
  )
)

echo Installing / checking requirements...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
  echo Dependency install failed - see the message above.
  pause
  exit /b 1
)

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo Created .env from .env.example - edit it with: notepad .env
)


echo.
if /I "%1"=="showcase" set CATALOG=showcase
if /I "%1"=="showcase" set DB_PATH=.\data\showcase.db
set HOST=127.0.0.1
echo Starting CartPilot on http://localhost:8000   (ops console: http://localhost:8000/admin)
".venv\Scripts\python.exe" -m cartpilot.server
pause
