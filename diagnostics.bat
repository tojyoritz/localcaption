@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" scripts\diagnostics.py
) else (
  py -3.12 scripts\diagnostics.py
)
pause
