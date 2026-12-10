@echo off
chcp 65001 >NUL
rem orchestra 업데이트 적용: git 커밋 → 서버 다시 켜기 → Claude 데스크톱 앱 다시 켜기(새 MCP 도구).
rem 커밋 메시지는 data\update_message.txt (Claude 가 써 둠). 없으면 "업데이트 적용 (날짜)".
rem   업데이트.bat          전부
rem   업데이트.bat noapp    앱은 그대로 두고 커밋 + 서버만
rem 서버(tools\serve.py)는 v75 부터 0.0.0.0:8000 에 묶임 — 다른 기기(jbc 호스트)는 http://<이 노트북 IP>:8000 로 접속.
rem 이 노트북에서는 예전처럼 127.0.0.1:8000 으로 연다.
setlocal
cd /d "%~dp0"
set "APP=--app"
if /i "%~1"=="noapp" set "APP="
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=py -3"
%PY% "tools\apply_update.py" --commit --deps --server %APP%
if not errorlevel 1 start "" http://127.0.0.1:8000
echo.
pause
