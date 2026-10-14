@echo off
chcp 65001 >NUL
rem start.bat / 자동 시작으로 켠 백그라운드 서버를 끈다.
setlocal
cd /d "%~dp0"

if not exist "logs\server.pid" (
    echo 백그라운드 서버가 켜져 있지 않습니다.
    goto end
)
set /p PID=<"logs\server.pid"

rem PID가 다른 프로그램에 재사용됐을 수 있으니 pythonw.exe 인지 확인하고 끈다.
tasklist /FI "PID eq %PID%" /FI "IMAGENAME eq pythonw.exe" /NH | find "%PID%" >NUL
if errorlevel 1 (
    echo 서버가 이미 꺼져 있습니다.
) else (
    taskkill /PID %PID% /F >NUL && echo 서버를 껐습니다.
)
del "logs\server.pid" 2>NUL
rem 일부러 껐다는 표시 — 데스크톱 앱의 서버 지킴이가 다시 켜지 않게 (start.bat·자동 시작으로 켜면 지워짐)
if not exist "data" mkdir "data"
echo %DATE% %TIME%> "data\server_off"

:end
ping -n 3 127.0.0.1 >NUL
