@echo off
chcp 65001 >NUL
rem v41.5 오케스트라 대화창 전용 Claude 구독 열쇠(1년)를 받아 .env 에 넣는다.
rem 노트북의 Claude Code 와 로그인 파일(~\.claude)을 같이 쓰면, 한쪽이 열쇠를 새로 받을 때 다른 쪽 열쇠가 무효가 되어
rem "OAuth session expired and could not be refreshed" 로 풀리는 일이 생긴다 → 오케스트라는 따로 받은 열쇠만 쓴다.
setlocal
cd /d "%~dp0.."
set "CLI=.venv\Lib\site-packages\claude_agent_sdk\_bundled\claude.exe"
if not exist "%CLI%" set "CLI=%USERPROFILE%\.local\bin\claude.exe"
if not exist "%CLI%" (
  echo Claude 엔진이 아직 설치되지 않았습니다. tools\claude_install.bat 을 실행하세요.
  pause
  exit /b 1
)
echo [1/2] 잠시 뒤 브라우저가 열립니다 — Claude 구독 계정으로 승인(Authorize)하세요.
echo       끝나면 이 창에 sk-ant-oat01- 로 시작하는 긴 열쇠가 나옵니다.
echo       마우스로 열쇠 전체를 드래그해 고른 뒤 Ctrl+C 로 복사하세요. (줄이 바뀌어 보여도 끝까지)
echo.
set "ANTHROPIC_API_KEY="
"%CLI%" setup-token
echo.
echo [2/2]
".venv\Scripts\python.exe" tools\save_claude_token.py
echo.
pause
