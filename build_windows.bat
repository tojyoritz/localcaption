@echo off
setlocal
cd /d "%~dp0"
set PIP_NO_INDEX=1
set PIP_DISABLE_PIP_VERSION_CHECK=1
if not exist ".venv\Scripts\python.exe" (
  echo Run install_offline.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" scripts\verify_resources.py
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip --isolated install --no-index --disable-pip-version-check --only-binary=:all: --find-links="%CD%\wheelhouse" -r requirements-build.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" scripts\build_windows.py
if errorlevel 1 goto failed
echo Build complete. keep all of dist\LocalCaption together.
pause
exit /b 0
:failed
echo Build failed. See the error above.
pause
exit /b 1
