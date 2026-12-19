@echo off
cd /d "%~dp0"

:: Set to 0 to hide the corner mic badge (voice still works normally), or right-click the badge to hide it anytime.
set SHOW_MIC_BADGE=1

:: Models (change here if you like). Main = fast Gemini 3.5 Flash. Fallback is used automatically when the daily limit of your key runs out.
set FREEFALL_MODEL=gemini-3.1-flash-lite
set FREEFALL_HEAVY_MODEL=gemini-3.5-flash
set FREEFALL_FALLBACK_MODEL=gemini-3.1-flash-lite
:: Optional: set FREEFALL_STT_MODEL=gemini-3.1-flash-lite to save quota on speech-to-text (default = same as main model)
:: If gemini-3.5-flash is slow for your key, the launcher tests it for up to 10 seconds, switches to the fallback model
:: by itself, and remembers that for 2 hours. To skip the test on this PC, use: set FREEFALL_MODEL=gemini-3.1-flash-lite

:: The API key is checked by freefall_run.py. It reads the key you saved with setx straight from Windows,
:: so a shortcut started before you saved the key (or an old window) no longer says "key missing" by mistake.


set "VENV=%~dp0.venv"
if exist "%~dp0engine\.venv\Scripts\python.exe" set "VENV=%~dp0engine\.venv"

if not exist "%VENV%\Scripts\python.exe" (
    echo Engine not installed yet. Run these in PowerShell from the repo folder first:
    echo   py install 3.12        ^(only if "py -3.12" says Python 3.12 is not installed^)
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
