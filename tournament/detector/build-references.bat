@echo off
rem Online, once (and again when a new set comes out): downloads every card into tournament\cards and builds the
rem matching index. Images already downloaded are kept.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m rbdetect build-references %*
pause
