@echo off
rem Runs the card detector in this window (normally OBS starts it in the background: see obs-start-detector.lua).
rem It watches while OBS records or streams the tournament scene, and sends each card played to the overlay.
rem Ctrl+C stops. Options (after start-detector.bat in a terminal): --always (watch even when OBS isn't recording),
rem --no-send (log cards, don't send them), --no-save-frames, --fps 2, --scene "...", --source "..."
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m rbdetect run %*
pause
