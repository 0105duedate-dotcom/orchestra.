@echo off
chcp 65001 >NUL
rem orchestra 열기: 서버가 꺼져 있으면 창 없이 켜고, 브라우저로 연다.
setlocal
cd /d "%~dp0"
set "URL=http://127.0.0.1:8000"

curl -sf -o NUL -m 2 %URL%/api/notes && goto open

start "" ".venv\Scripts\pythonw.exe" "tools\serve.py"

rem 최대 약 20초 동안 서버가 준비되길 기다린다.
for /l %%i in (1,1,20) do (
    curl -sf -o NUL -m 1 %URL%/api/notes && goto open
    ping -n 2 127.0.0.1 >NUL
)

rem 끝내 응답이 없으면 로그를 열어 원인을 보여준다.
if exist "logs\server.log" start "" notepad "logs\server.log"
exit /b 1

:open
start "" %URL%
exit /b 0
