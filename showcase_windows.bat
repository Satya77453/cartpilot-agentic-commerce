@echo off
setlocal
cd /d "%~dp0"
set PORT=8000
set DEMO_MODE=true
set LLM_PROVIDER=offline
set CONTENT_SAFETY_ENDPOINT=
call run_windows.bat showcase
