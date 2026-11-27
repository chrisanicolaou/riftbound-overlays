@echo off
rem Records the overhead camera's frames (as the detector sees them) and OBS's stats, for testing. Ctrl+C stops.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m rbdetect capture %*
pause
