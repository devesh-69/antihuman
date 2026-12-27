@echo off
setlocal enabledelayedexpansion

set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"
set "URL=http://localhost:8000"
set "DATA_DIR=%APP_DIR%\data"
set "LOG_FILE=%DATA_DIR%\server.log"

if not exist "%DATA_DIR%\learning" mkdir "%DATA_DIR%\learning"

REM Locate Python 3 (python or py -3)
set "SYS_PY="
where python >nul 2>&1 && set "SYS_PY=python"
if not defined SYS_PY (
  where py >nul 2>&1 && set "SYS_PY=py -3"
)
if not defined SYS_PY (
  echo Error: Python 3 is required. Install it from https://www.python.org/downloads/
  pause
  exit /b 1
)

REM Auto-create virtual environment on a fresh clone
if not exist "%APP_DIR%\.venv\Scripts\python.exe" (
  echo First-time setup: creating .venv...
  %SYS_PY% -m venv "%APP_DIR%\.venv"
  if errorlevel 1 (
    echo Error: Failed to create virtual environment.
    pause
    exit /b 1
  )
)

set "PY=%APP_DIR%\.venv\Scripts\python.exe"

REM Ensure the package is importable (zero-dependency editable install, works offline)
"%PY%" -c "import antiwatermark" >nul 2>&1
if errorlevel 1 (
  echo First-time setup: installing package...
  "%PY%" -m pip install --quiet --no-build-isolation --no-deps -e "%APP_DIR%"
)

REM Check if server is already running
"%PY%" -c "import urllib.request; urllib.request.urlopen('%URL%/api/health', timeout=1).read()" >nul 2>&1
if errorlevel 1 (
  pushd "%APP_DIR%"
  start "" /B "%PY%" "%APP_DIR%\app.py" >"%LOG_FILE%" 2>&1
  popd

  for /L %%I in (1,1,30) do (
    "%PY%" -c "import urllib.request; urllib.request.urlopen('%URL%/api/health', timeout=1).read()" >nul 2>&1
    if not errorlevel 1 goto :open_browser
    timeout /t 1 /nobreak >nul
  )
)

:open_browser
start "" "%URL%"
exit /b 0
