@echo off
chcp 65001 >NUL
rem 윈도우 로그인 시 서버 자동 시작 켜기/끄기.
rem   tools\autostart.bat on      등록 (시작프로그램 폴더에 바로가기 생성)
rem   tools\autostart.bat off     해제 (바로가기 삭제)
rem   tools\autostart.bat status  현재 상태 확인
setlocal
set "ROOT=%~dp0.."
for %%I in ("%ROOT%") do set "ROOT=%%~fI"
set "LNK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\orchestra-server.lnk"

if /i "%~1"=="on" goto on
if /i "%~1"=="off" goto off
if /i "%~1"=="status" goto status
echo 사용법: tools\autostart.bat on ^| off ^| status
exit /b 1

:on
powershell -NoProfile -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); $s.TargetPath = '%ROOT%\.venv\Scripts\pythonw.exe'; $s.Arguments = '\"%ROOT%\tools\serve.py\"'; $s.WorkingDirectory = '%ROOT%'; $s.Description = 'orchestra server autostart'; $s.Save()"
if exist "%LNK%" (echo 자동 시작을 켰습니다. 다음 로그인부터 서버가 창 없이 켜집니다.) else (echo 등록에 실패했습니다.)
exit /b 0

:off
if exist "%LNK%" (del "%LNK%" && echo 자동 시작을 껐습니다.) else (echo 자동 시작이 이미 꺼져 있습니다.)
exit /b 0

:status
if exist "%LNK%" (echo 자동 시작: 켜짐) else (echo 자동 시작: 꺼짐)
exit /b 0
