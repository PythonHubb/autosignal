@echo off
rem No goto or labels: cmd can miss them when the file has Unix line endings, as in a GitHub zip.
cd /d "%~dp0"

set "PY="
if not exist ".venv\Scripts\python.exe" (
  py -3 -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul && set "PY=py -3"
  if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul && set "PY=python"
  if not defined PY (
    echo AutoSignal needs Python 3.12 or newer. Get it from https://www.python.org/downloads/
    pause
    exit /b 1
  )
)

rem A half-made .venv is removed, so the next double-click starts the setup again.
if defined PY (
  echo Setting up AutoSignal. This happens once and takes a few minutes.
  %PY% -m venv .venv && .venv\Scripts\python -m pip install -r requirements.txt || (
    rmdir /s /q .venv 2>nul
    echo The setup did not finish. Check your internet connection and try again.
    pause
    exit /b 1
  )
)

.venv\Scripts\python run.py
rem -1073741510 is Ctrl+C, a normal way to stop.
if %errorlevel% neq 0 if %errorlevel% neq -1073741510 pause
