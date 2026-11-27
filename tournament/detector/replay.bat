@echo off
rem Runs the detector over a recording and prints what it would have shown. Drag a folder from captures\ onto this
rem file, or in a terminal: replay.bat captures\2026-11-23_180238 [--save-cards] [--quiet]
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
if "%~1"=="" (
  echo Drag a folder from captures\ onto replay.bat.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m rbdetect replay %*
pause
