@echo off
chcp 65001 >NUL
rem 오케스트라 대화창의 Claude 엔진(Claude Code, claude.exe)을 설치하고 구독 계정으로 로그인한다. (v22, 2026-10-11)
rem 설치 = Anthropic 공식 설치 스크립트(https://claude.ai/install.ps1) -> %USERPROFILE%\.local\bin\claude.exe
rem 오케스트라는 그 자리를 저절로 찾는다(PATH 를 몰라도 됨).
setlocal
cd /d "%~dp0.."
set "CLI=%USERPROFILE%\.local\bin\claude.exe"
if exist "%CLI%" (
  echo Claude Code 가 이미 있습니다: %CLI%
) else (
  echo Claude Code 를 설치합니다 ^(1~2분^)...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://claude.ai/install.ps1 | iex"
)
if not exist "%CLI%" (
  echo.
  echo 설치 위치에서 claude.exe 를 찾지 못했습니다. 위 메시지를 Claude 에게 보여 주세요.
  pause
  exit /b 1
)
echo.
echo 이제 로그인합니다. 잠시 뒤 Claude 화면이 열립니다.
echo   1) 이 폴더를 믿는지 물으면 Yes.
echo   2) 로그인 방법을 물으면 "Claude account with subscription" 을 고르고, 브라우저에서 승인합니다.
echo      묻지 않으면 /login 을 입력하세요 (이미 로그인돼 있으면 그냥 /exit).
echo   3) 끝나면 /exit 를 입력해 닫습니다.
echo.
set "ANTHROPIC_API_KEY="
"%CLI%"
echo.
echo 끝났습니다. 오케스트라 화면에서 새로고침(F5)한 뒤 Claude 에게 다시 물어보세요.
pause
