@echo off
REM Bastion: set up (first time) and run the demo. Windows.
cd /d "%~dp0"
where uv >nul 2>nul
if errorlevel 1 (
  echo uv is not installed. Install it from https://docs.astral.sh/uv/ and run this again.
  exit /b 1
)
uv sync
if "%~1"=="" (uv run bastion --demo) else (uv run bastion %*)
