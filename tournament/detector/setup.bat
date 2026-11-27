@echo off
rem Once per computer, online: makes a Python environment in detector\.venv and installs what the detector needs.
setlocal
cd /d "%~dp0"
set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto :nopython
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto :nopython
if not exist ".venv\Scripts\python.exe" (
  echo Making the Python environment in %CD%\.venv ...
  %PY% -m venv .venv
  if errorlevel 1 goto :fail
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail
echo.
echo Setup done.
pause
exit /b 0
:nopython
echo Python 3.10 or newer isn't installed. Install it once (online), then run setup.bat again:
echo     winget install Python.Python.3.12
pause
exit /b 1
:fail
echo.
echo Setup failed: see the messages above.
pause
exit /b 1
