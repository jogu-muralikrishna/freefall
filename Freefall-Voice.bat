@echo off
cd /d "%~dp0"

:: Set to 0 to hide the corner mic badge (voice still works normally), or right-click the badge to hide it anytime.
set SHOW_MIC_BADGE=1

:: Models (change here if you like). Main = fast Gemini 3.5 Flash. Fallback is used automatically when the daily limit of your key runs out.
set FREEFALL_MODEL=gemini-3.5-flash
set FREEFALL_FALLBACK_MODEL=gemini-3.1-flash-lite
:: Optional: set FREEFALL_STT_MODEL=gemini-3.1-flash-lite to save quota on speech-to-text (default = same as main model)

if "%GEMINI_API_KEY%"=="" (
    echo GEMINI_API_KEY is not saved in your Windows environment yet.
    echo Get a free key at: https://aistudio.google.com/
    echo Then run this once in PowerShell and reopen this launcher:
    echo   setx GEMINI_API_KEY "your-key-here"
    echo.
    pause
    exit /b 1
)

set "VENV=%~dp0.venv"
if exist "%~dp0engine\.venv\Scripts\python.exe" set "VENV=%~dp0engine\.venv"

if not exist "%VENV%\Scripts\python.exe" (
    echo Engine not installed yet. Run these in PowerShell from the repo folder first:
    echo   py -3.12 -m venv .venv
    echo   .\.venv\Scripts\python.exe -m pip install -e ".[voice]"
    echo.
    pause
    exit /b 1
)

echo LIVE mode moves your mouse and types on this computer.
echo Press Esc twice to stop a task, or Ctrl+C in this window to exit.
set /p confirm="Type 'live' to start continuous voice mode: "
if /i not "%confirm%"=="live" exit /b 0

:: Clean up any stale overlay process before starting
if exist "%~dp0.mic_active" del /f /q "%~dp0.mic_active"
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name = 'pythonw.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*mic_overlay.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

if "%SHOW_MIC_BADGE%"=="1" (
    echo active > "%~dp0.mic_active"
    start "" "%VENV%\Scripts\pythonw.exe" "%~dp0mic_overlay.py" "%~dp0.mic_active"
)

:: freefall_run.py runs the voice loop, shows key/limit problems clearly, and switches to the fallback model if needed.
"%VENV%\Scripts\python.exe" -X utf8 "%~dp0freefall_run.py"
set EXITCODE=%ERRORLEVEL%

if exist "%~dp0.mic_active" del /f /q "%~dp0.mic_active"
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name = 'pythonw.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*mic_overlay.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
echo.
echo Stopped.
pause
exit /b %EXITCODE%
