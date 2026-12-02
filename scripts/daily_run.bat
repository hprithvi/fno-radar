@echo off
REM Local daily job: live tests, then run_all.py --daily (events, OI, option chains + IV, news, history, status).
REM Schedule with Task Scheduler (see README "Daily batch job").
cd /d "%~dp0.."
if not exist logs mkdir logs
set "PY=%FNO_PYTHON%"
if "%PY%"=="" if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if "%PY%"=="" set "PY=python"
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM"') do set "MONTH=%%i"
echo === F^&O Radar daily run %DATE% %TIME% === >> "logs\daily_%MONTH%.log"
"%PY%" -m pytest -m live tests/live -q >> "logs\daily_%MONTH%.log" 2>&1
"%PY%" run_all.py --daily >> "logs\daily_%MONTH%.log" 2>&1
echo exit code: %ERRORLEVEL% >> "logs\daily_%MONTH%.log"
