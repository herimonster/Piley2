@echo off
setlocal
cd /d "%~dp0"
if not exist "app\runtime\ready.txt" (
    start "" /wait "Piley2.exe" --prepare-only
    if errorlevel 1 exit /b 1
)
echo Running local checks for PDF import, editing, export and OCR...
"app\runtime\python.exe" -B "app\main.py" --self-test
set "result=%ERRORLEVEL%"
if not "%result%"=="0" echo FAILED - keep these messages for troubleshooting.
pause
exit /b %result%
