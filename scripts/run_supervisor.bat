@echo off
rem orchestra auto supervisor (Claude worker + Gemini reviewer + Telegram)
rem   run_supervisor.bat         console run (close window = stop)
rem   run_supervisor.bat bg      background run (no window), log: logs\supervisor.log
rem   run_supervisor.bat check   CLI check + Telegram ping/pong
rem   run_supervisor.bat stop    ask the running supervisor to stop after the current step
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
cd /d "%~dp0.."
set PY=.venv\Scripts\python.exe
set PYW=.venv\Scripts\pythonw.exe
if not exist "%PY%" set PY=python
if not exist "%PYW%" set PYW=pythonw
if /i "%~1"=="check" goto check
if /i "%~1"=="stop" goto stop
if /i "%~1"=="bg" goto bg
echo [orchestra supervisor] console mode - Ctrl+C or close this window to stop
"%PY%" scripts\auto_supervisor.py
pause
goto :eof
:bg
start "" /b "%PYW%" scripts\auto_supervisor.py
echo [orchestra supervisor] started in background. Log: logs\supervisor.log  Stop: run_supervisor.bat stop
timeout /t 3 >nul
goto :eof
:check
"%PY%" scripts\auto_supervisor.py --check --wait 600
pause
goto :eof
:stop
"%PY%" scripts\auto_supervisor.py --stop
timeout /t 3 >nul
