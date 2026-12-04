@echo off
rem Bac Exercise Splitter - double-click to start.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo First start: preparing the app, this takes a minute...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if not exist ".venv\Scripts\python.exe" (
        echo.
        echo Python was not found. Install Python 3.11 or newer from https://www.python.org
        echo and tick "Add python.exe to PATH" during installation.
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
)

rem Start-menu shortcut: created on first start, kept up to date if this folder moves.
rem A failure here must never stop the app, so errors are ignored.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install_shortcut.ps1" -ProjectDir "%~dp0." 2>nul

".venv\Scripts\python.exe" -m app %*
if errorlevel 1 pause
