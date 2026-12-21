@echo off
rem Start the Blade & Sorcery table. Double-click this file (a .ps1 opens in Notepad when double-clicked).
rem Same as scripts\run.ps1: runs the server from the repo's .venv and opens the board in the browser.
rem Extra arguments pass through, e.g.  run.cmd --restore <backup name>
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo No .venv found. First run:  py -3.12 -m venv .venv  and  .venv\Scripts\pip install -r requirements-dev.lock ^&^& .venv\Scripts\pip install -e . --no-deps
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m hqgm --host 0.0.0.0 --open %*
rem Keep the window open if the server stops with an error, so the message can be read.
if errorlevel 1 pause
