@echo off
setlocal
cd /d "%~dp0"
set PIP_NO_INDEX=1
set PIP_DISABLE_PIP_VERSION_CHECK=1
set HF_HUB_OFFLINE=1
set TRANSFORMERS_OFFLINE=1
set HF_HUB_DISABLE_TELEMETRY=1
if not exist "wheelhouse\*.whl" (
  echo ERROR: Offline dependency wheels are missing from wheelhouse.
  echo Read README_JA.md. This installer does not download anything.
  pause
  exit /b 1
)
py -3.12 -c "import struct,sys;sys.exit(0 if sys.version_info[:2]==(3,12) and struct.calcsize('P')==8 else 1)"
if errorlevel 1 (
  echo ERROR: Install Python 3.12 x64 from a local installer first.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" py -3.12 -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" scripts\verify_resources.py
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip --isolated install --no-index --disable-pip-version-check --only-binary=:all: --find-links="%CD%\wheelhouse" -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" scripts\diagnostics.py
if errorlevel 1 goto failed
echo Setup complete. Double-click start.bat.
pause
exit /b 0
:failed
echo Setup failed. Read the error above and README_JA.md.
pause
exit /b 1
