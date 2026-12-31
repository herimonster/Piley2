@echo off
setlocal
cd /d "%~dp0"
if not exist ".build-env\Scripts\python.exe" (
  py -3 -m venv .build-env
  if errorlevel 1 goto failed
)
".build-env\Scripts\python.exe" -m pip install -r build_tools\requirements.txt
if errorlevel 1 goto failed
".build-env\Scripts\python.exe" build_tools\portable.py
if errorlevel 1 goto failed
echo Windows setup and source ZIPs built in dist.
pause
exit /b 0
:failed
echo Build failed. See the messages above and README.md.
pause
exit /b 1
