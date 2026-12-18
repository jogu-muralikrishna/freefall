@echo off
cd /d "%~dp0"

:: Set to 0 to hide the corner mic badge (Freefall still works normally), or right-click the badge to hide it anytime.
set SHOW_MIC_BADGE=1

if "%GEMINI_API_KEY%"=="" (
    echo GEMINI_API_KEY is not saved in your Windows environment yet.
    echo Run this once in PowerShell, then reopen this launcher:
    echo   setx GEMINI_API_KEY "your-key-here"
    echo.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment .venv not found.
    echo Run setup first:
    echo   python -m venv .venv
    echo   .\.venv\Scripts\pip.exe install -e ".[voice]"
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
    start "" ".venv\Scripts\pythonw.exe" "%~dp0mic_overlay.py" "%~dp0.mic_active"
)

:loop
echo.
echo [Listening for your next voice command...]
".venv\Scripts\python.exe" -m freefall.cli run --provider gemini:gemini-3.5-flash-lite --stt gemini:gemini-3.5-flash-lite --live --yes-live --no-confirm --voice
timeout /t 1 /nobreak >nul
goto loop

:end
if exist .mic_active del /f /q .mic_active
echo.
echo Stopped.
pause
