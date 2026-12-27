@echo off
setlocal
REM Stop AntiHuman server listening on port 8000 (Windows)
for /f "tokens=5" %%P in ('netstat -aon ^| findstr ":8000 " ^| findstr "LISTENING"') do (
  taskkill /PID %%P /F >nul 2>&1 && echo Stopped AntiHuman ^(PID %%P^).
)
if exist "%~dp0data\server.pid" del /q "%~dp0data\server.pid" >nul 2>&1
exit /b 0
