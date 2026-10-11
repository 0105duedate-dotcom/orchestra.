@echo off
chcp 65001 >NUL
rem 오케스트라 대화창이 쓰는 Claude 엔진에 병철의 Claude 구독 계정으로 한 번 로그인한다.
rem (이미 이 컴퓨터의 Claude Code 명령줄에 로그인해 두었다면 할 필요 없음 — 같은 로그인 정보를 씀)
setlocal
cd /d "%~dp0.."
set "CLI=.venv\Lib\site-packages\claude_agent_sdk\_bundled\claude.exe"
if not exist "%CLI%" set "CLI=%USERPROFILE%\.local\bin\claude.exe"
if not exist "%CLI%" (
  echo Claude 엔진이 아직 설치되지 않았습니다. tools\claude_install.bat 을 실행하세요.
  pause
  exit /b 1
)
echo 잠시 뒤 Claude 화면이 열립니다.
echo   1) 이 폴더를 믿는지 물으면 Yes.
echo   2) 로그인 방법을 물으면 "Claude account with subscription" 을 고르고, 브라우저에서 승인합니다.
echo      묻지 않으면 /login 을 입력하세요.
echo   3) 로그인이 끝나면 /exit 를 입력해 닫습니다.
echo.
set "ANTHROPIC_API_KEY="
"%CLI%"
echo.
echo 끝났습니다. 오케스트라의 Claude 와 대화 탭에서 새로고침(F5)하세요.
pause
