<#
.SYNOPSIS
    Automated Windows 10/11 installer for Freefall Windows Voice Pack.

.DESCRIPTION
    Checks/installs Git and Python 3.12+, clones the Freefall engine from the
    windows-edition branch (with fallback to walidboulanouar/freefall), creates
    engine\.venv, installs Freefall voice dependencies, checks GEMINI_API_KEY
    and microphone availability, and creates a Desktop shortcut.

    On default Windows systems, PowerShell execution policy may block running
    .\Install-Windows.ps1 directly. Run it with ExecutionPolicy Bypass:

        powershell -ExecutionPolicy Bypass -File .\Install-Windows.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\Install-Windows.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\Install-Windows.ps1 -RecreateVenv

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\Install-Windows.ps1 -WithLocalStt
#>

param(
    [switch]$WithLocalStt,
    [switch]$RecreateVenv,
    [switch]$SkipWinget
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Engine repository configuration
$PrimaryEngineRepo = "https://github.com/jogu-muralikrishna/freefall.git"
$PrimaryEngineBranch = "windows-edition"
$FallbackEngineRepo = "https://github.com/walidboulanouar/freefall.git"

$EngineDir = Join-Path $PSScriptRoot "engine"
$VenvDir = Join-Path $EngineDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvFreefall = Join-Path $VenvDir "Scripts\freefall.exe"
$MicActiveFile = Join-Path $PSScriptRoot ".mic_active"

$InstalledOk = New-Object System.Collections.Generic.List[string]
$FailedItems = New-Object System.Collections.Generic.List[string]
$WarningItems = New-Object System.Collections.Generic.List[string]

function Refresh-SessionPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machinePath;$userPath"
}

function Invoke-NativeCommand {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @()
    )
    # Windows PowerShell 5.1 treats stderr from native commands (such as git progress)
    # as terminating errors when $ErrorActionPreference is "Stop".
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $FilePath @Arguments
        return $LASTEXITCODE
    } catch {
        return 1
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

function Show-ManualDownloadLinks {
    Write-Host ""
    Write-Host "Please install the missing prerequisites manually, then re-run this installer:" -ForegroundColor Yellow
    Write-Host "  - Python 3.12+: https://www.python.org/downloads/" -ForegroundColor Yellow
    Write-Host "    (During Python setup, check 'Add python.exe to PATH')" -ForegroundColor Yellow
    Write-Host "  - Git for Windows: https://git-scm.com/downloads" -ForegroundColor Yellow
    Write-Host ""
}

function Test-Python312Plus {
    param(
        [string]$Exe,
        [string[]]$BaseArgs = @()
    )
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $ver = & $Exe @BaseArgs -c "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}'); raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $ver) {
            return [pscustomobject]@{
                Exe     = $Exe
                Args    = $BaseArgs
                Version = ($ver | Select-Object -Last 1).Trim()
            }
        }
    } catch {
    } finally {
        $ErrorActionPreference = $prevPref
    }
    return $null
}

function Find-Python312Plus {
    $candidates = @(
        @{ Exe = "py"; Args = @("-3.13") },
        @{ Exe = "py"; Args = @("-3.12") },
        @{ Exe = "py"; Args = @("-3") },
        @{ Exe = "python"; Args = @() },
        @{ Exe = "python3"; Args = @() },
        @{ Exe = (Join-Path $env:LocalAppData "Programs\Python\Python313\python.exe"); Args = @() },
        @{ Exe = (Join-Path $env:LocalAppData "Programs\Python\Python312\python.exe"); Args = @() },
        @{ Exe = (Join-Path $env:ProgramFiles "Python313\python.exe"); Args = @() },
        @{ Exe = (Join-Path $env:ProgramFiles "Python312\python.exe"); Args = @() }
    )

    foreach ($c in $candidates) {
        if (-not $c.Exe) { continue }
        $cmd = Get-Command $c.Exe -ErrorAction SilentlyContinue
        $exePath = if ($cmd) { $cmd.Source } elseif (Test-Path $c.Exe) { $c.Exe } else { $null }
        if ($exePath) {
            $found = Test-Python312Plus -Exe $exePath -BaseArgs $c.Args
            if ($found) { return $found }
        }
    }
    return $null
}

function Stop-FreefallVenvProcesses {
    if (Test-Path $MicActiveFile) {
        Remove-Item -LiteralPath $MicActiveFile -Force -ErrorAction SilentlyContinue
    }

    $stoppedAny = $false
    Get-Process -ErrorAction SilentlyContinue | ForEach-Object {
        try {
            $procPath = $_.Path
            if ($procPath -and $procPath.StartsWith($VenvDir, [System.StringComparison]::OrdinalIgnoreCase)) {
                Write-Host "Stopping running venv process: $($_.ProcessName) (PID $($_.Id))" -ForegroundColor Yellow
                Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
                $stoppedAny = $true
            }
        } catch {
        }
    }

    # Also stop any background mic_overlay.py or freefall.cli launched from another interpreter
    try {
        Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and $_.CommandLine -match "mic_overlay\.py|freefall\.cli" } |
            ForEach-Object {
                Write-Host "Stopping background Freefall process (PID $($_.ProcessId))" -ForegroundColor Yellow
                Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
                $stoppedAny = $true
            }
    } catch {
    }

    if ($stoppedAny) {
        Start-Sleep -Milliseconds 750
    }
}

function Get-GeminiApiKey {
    if (-not [string]::IsNullOrWhiteSpace($env:GEMINI_API_KEY)) {
        return $env:GEMINI_API_KEY
    }
    $userKey = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "User")
    if (-not [string]::IsNullOrWhiteSpace($userKey)) {
        $env:GEMINI_API_KEY = $userKey
        return $userKey
    }
    $machineKey = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "Machine")
    if (-not [string]::IsNullOrWhiteSpace($machineKey)) {
        $env:GEMINI_API_KEY = $machineKey
        return $machineKey
    }
    return $null
}

Write-Host "1. Checking Git and Python 3.12+..." -ForegroundColor Cyan
$hasWinget = [bool](Get-Command winget -ErrorAction SilentlyContinue)

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    if (-not $SkipWinget -and $hasWinget) {
        Write-Host "Git not found. Installing Git via winget..." -ForegroundColor Yellow
        $wingetExit = Invoke-NativeCommand -FilePath "winget" -Arguments @("install", "-e", "--id", "Git.Git", "--accept-package-agreements", "--accept-source-agreements")
        Refresh-SessionPath
        if ($wingetExit -ne 0 -or -not (Get-Command git -ErrorAction SilentlyContinue)) {
            Write-Host "ERROR: Git installation via winget failed or Git is not on PATH yet." -ForegroundColor Red
            Show-ManualDownloadLinks
            exit 1
        }
    } else {
        Write-Host "ERROR: Git is not installed and winget is unavailable (or -SkipWinget was passed)." -ForegroundColor Red
        Show-ManualDownloadLinks
        exit 1
    }
}

$gitVerExit = Invoke-NativeCommand -FilePath "git" -Arguments @("--version")
if ($gitVerExit -ne 0) {
    Write-Host "ERROR: 'git --version' failed." -ForegroundColor Red
    Show-ManualDownloadLinks
    exit 1
}
$InstalledOk.Add("Git")

$pyInfo = Find-Python312Plus
if (-not $pyInfo) {
    if (-not $SkipWinget -and $hasWinget) {
        Write-Host "Python 3.12+ not found (older versions like 3.8 are unsupported). Installing Python 3.12 via winget..." -ForegroundColor Yellow
        $wingetPyExit = Invoke-NativeCommand -FilePath "winget" -Arguments @("install", "-e", "--id", "Python.Python.3.12", "--accept-package-agreements", "--accept-source-agreements")
        Refresh-SessionPath
        $pyInfo = Find-Python312Plus
        if ($wingetPyExit -ne 0 -or -not $pyInfo) {
            Write-Host "ERROR: Python 3.12+ installation via winget failed or is not on PATH yet." -ForegroundColor Red
            Show-ManualDownloadLinks
            exit 1
        }
    } else {
        Write-Host "ERROR: Python 3.12+ is required (older Python 3.8 causes SyntaxError in cli.py), and winget is unavailable." -ForegroundColor Red
        Show-ManualDownloadLinks
        exit 1
    }
}
Write-Host "Using Python $($pyInfo.Version) ($($pyInfo.Exe) $($pyInfo.Args -join ' '))" -ForegroundColor Green
$InstalledOk.Add("Python $($pyInfo.Version)")

# Remove empty leftover engine directory if a previous clone failed halfway
if ((Test-Path $EngineDir) -and -not (Test-Path (Join-Path $EngineDir "pyproject.toml"))) {
    $existingItems = Get-ChildItem -LiteralPath $EngineDir -Force -ErrorAction SilentlyContinue
    if (-not $existingItems -or $existingItems.Count -eq 0) {
        Remove-Item -LiteralPath $EngineDir -Force -ErrorAction SilentlyContinue
    }
}

if (-not (Test-Path $EngineDir)) {
    Write-Host "2. Downloading Freefall engine..." -ForegroundColor Cyan

    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $lsRemoteOut = & git ls-remote --heads $PrimaryEngineRepo $PrimaryEngineBranch
    $lsRemoteExit = $LASTEXITCODE
    $ErrorActionPreference = $prevPref

    $cloned = $false
    if ($lsRemoteExit -eq 0 -and -not [string]::IsNullOrWhiteSpace(($lsRemoteOut | Out-String))) {
        Write-Host "Cloning from primary source: $PrimaryEngineRepo (branch: $PrimaryEngineBranch)..." -ForegroundColor Cyan
        $cloneExit = Invoke-NativeCommand -FilePath "git" -Arguments @("clone", "-b", $PrimaryEngineBranch, $PrimaryEngineRepo, $EngineDir)
        if ($cloneExit -eq 0 -and (Test-Path (Join-Path $EngineDir "pyproject.toml"))) {
            Write-Host "Engine cloned from $PrimaryEngineRepo ($PrimaryEngineBranch)." -ForegroundColor Green
            $InstalledOk.Add("Freefall engine ($PrimaryEngineRepo [$PrimaryEngineBranch])")
            $cloned = $true
        } else {
            Write-Host "Primary clone failed; cleaning up partial directory before trying fallback..." -ForegroundColor Yellow
            if (Test-Path $EngineDir) {
                Remove-Item -LiteralPath $EngineDir -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
    } else {
        Write-Host "Branch '$PrimaryEngineBranch' not found on $PrimaryEngineRepo; trying fallback..." -ForegroundColor Yellow
    }

    if (-not $cloned) {
        Write-Host "Cloning from fallback source: $FallbackEngineRepo..." -ForegroundColor Cyan
        $fallbackExit = Invoke-NativeCommand -FilePath "git" -Arguments @("clone", $FallbackEngineRepo, $EngineDir)
        if ($fallbackExit -eq 0 -and (Test-Path (Join-Path $EngineDir "pyproject.toml"))) {
            Write-Host "Engine cloned from fallback source: $FallbackEngineRepo." -ForegroundColor Green
            $InstalledOk.Add("Freefall engine ($FallbackEngineRepo)")
            $cloned = $true
        }
    }

    if (-not $cloned) {
        Write-Host "ERROR: Failed to clone Freefall engine from both:" -ForegroundColor Red
        Write-Host "  - Primary : $PrimaryEngineRepo (branch: $PrimaryEngineBranch)" -ForegroundColor Red
        Write-Host "  - Fallback: $FallbackEngineRepo" -ForegroundColor Red
        Write-Host "Check your internet connection and Git access, then re-run this script." -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "2. Engine folder already exists, skipping clone." -ForegroundColor Cyan
    $InstalledOk.Add("Freefall engine (existing folder)")
}

$needCreateVenv = $RecreateVenv -or (-not (Test-Path $VenvPython))
if (-not $needCreateVenv -and (Test-Path $VenvPython)) {
    $venvOk = Test-Python312Plus -Exe $VenvPython
    if (-not $venvOk) {
        Write-Host "Existing engine\.venv uses Python < 3.12; recreating with Python $($pyInfo.Version)..." -ForegroundColor Yellow
        $needCreateVenv = $true
    }
}

if ($needCreateVenv) {
    Write-Host "3. Stopping any locked venv processes and creating engine\.venv..." -ForegroundColor Cyan
    Stop-FreefallVenvProcesses
    if (Test-Path $VenvDir) {
        Remove-Item -LiteralPath $VenvDir -Recurse -Force
    }
    $venvArgs = @($pyInfo.Args) + @("-m", "venv", $VenvDir)
    $venvExit = Invoke-NativeCommand -FilePath $pyInfo.Exe -Arguments $venvArgs
    if ($venvExit -ne 0 -or -not (Test-Path $VenvPython)) {
        Write-Host "ERROR: Failed to create virtual environment at $VenvDir." -ForegroundColor Red
        exit 1
    }
    $InstalledOk.Add("Virtual environment (engine\.venv)")
} else {
    Write-Host "3. Existing Python 3.12+ engine\.venv found." -ForegroundColor Cyan
    $InstalledOk.Add("Virtual environment (existing engine\.venv)")
}

Write-Host "4. Upgrading pip, setuptools, wheel and installing Freefall engine..." -ForegroundColor Cyan
$pipUpgradeExit = Invoke-NativeCommand -FilePath $VenvPython -Arguments @("-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel")
if ($pipUpgradeExit -ne 0) {
    Write-Host "ERROR: Failed to upgrade pip/setuptools/wheel." -ForegroundColor Red
    exit 1
}

$extras = @("voice")
if ($WithLocalStt) {
    $minor = [int]($pyInfo.Version.Split('.')[1])
    if ($minor -ge 14) {
        Write-Host "Warning: [local-stt] wheels currently target Python 3.12-3.13; skipping local-stt on Python $($pyInfo.Version)." -ForegroundColor Yellow
        $WarningItems.Add("Skipped [local-stt] on Python $($pyInfo.Version)")
    } else {
        $extras += "local-stt"
    }
}
$extraSpec = "$EngineDir[$($extras -join ',')]"
$pipInstallExit = Invoke-NativeCommand -FilePath $VenvPython -Arguments @("-m", "pip", "install", "-e", $extraSpec)
if ($pipInstallExit -ne 0) {
    Write-Host "ERROR: Failed to install Freefall engine package ($extraSpec)." -ForegroundColor Red
    exit 1
}
$InstalledOk.Add("Freefall package ($($extras -join ', '))")

Write-Host "5. Checking GEMINI_API_KEY, doctor, and microphone..." -ForegroundColor Cyan
$apiKey = Get-GeminiApiKey
if (-not $apiKey) {
    Write-Host ""
    Write-Host "GEMINI_API_KEY is not set yet." -ForegroundColor Yellow
    Write-Host "Get a free Gemini API key at: https://aistudio.google.com/" -ForegroundColor Yellow
    Write-Host "Then save it in PowerShell before running Freefall:" -ForegroundColor Yellow
    Write-Host '  setx GEMINI_API_KEY "your-key-here"' -ForegroundColor Yellow
    Write-Host '  $env:GEMINI_API_KEY = "your-key-here"   # for the current PowerShell session' -ForegroundColor Yellow
    Write-Host ""
    $WarningItems.Add("GEMINI_API_KEY not set (get a free key at https://aistudio.google.com/)")
} else {
    $InstalledOk.Add("GEMINI_API_KEY detected")
}

if (Test-Path $VenvFreefall) {
    $docExit = Invoke-NativeCommand -FilePath $VenvFreefall -Arguments @("doctor")
} else {
    $docExit = Invoke-NativeCommand -FilePath $VenvPython -Arguments @("-m", "freefall.cli", "doctor")
}
if ($docExit -eq 0) {
    $InstalledOk.Add("freefall doctor")
} else {
    $WarningItems.Add("freefall doctor reported issues (exit code $docExit)")
}

$micCheckScript = @"
import sys
import sounddevice as sd
devices = sd.query_devices()
inputs = [d for d in devices if d.get("max_input_channels", 0) > 0]
default_dev = sd.default.device
default_in = default_dev[0] if default_dev is not None else -1
if not inputs or default_in is None or int(default_in) < 0:
    print("No active default microphone detected.")
    sys.exit(2)
print(f"Default audio devices [in, out]: {default_dev}")
"@
$micExit = Invoke-NativeCommand -FilePath $VenvPython -Arguments @("-c", $micCheckScript)
if ($micExit -eq 0) {
    $InstalledOk.Add("Microphone detected")
} else {
    Write-Host "No active microphone was found. Voice mode needs a microphone, but installation will continue." -ForegroundColor Yellow
    Write-Host "To enable a microphone later: Windows Settings > Privacy & security > Microphone, and System > Sound > Input." -ForegroundColor Yellow
    $WarningItems.Add("No active microphone detected (voice mode requires a microphone)")
}

Write-Host "6. Creating Desktop shortcut..." -ForegroundColor Cyan
$shortcutScript = Join-Path $PSScriptRoot "Create-Desktop-Shortcut.ps1"
if (Test-Path $shortcutScript) {
    try {
        & $shortcutScript
        $InstalledOk.Add("Desktop shortcut (Freefall Voice.lnk)")
    } catch {
        Write-Host "Warning: Could not create Desktop shortcut: $($_.Exception.Message)" -ForegroundColor Yellow
        $FailedItems.Add("Desktop shortcut creation")
    }
} else {
    Write-Host "Warning: Create-Desktop-Shortcut.ps1 not found." -ForegroundColor Yellow
    $FailedItems.Add("Desktop shortcut (script missing)")
}

Write-Host ""
Write-Host "==================== Install Summary ====================" -ForegroundColor Cyan
Write-Host "Installed OK:" -ForegroundColor Green
foreach ($item in $InstalledOk) {
    Write-Host "  [OK] $item" -ForegroundColor Green
}

if ($WarningItems.Count -gt 0) {
    Write-Host "Warnings:" -ForegroundColor Yellow
    foreach ($item in $WarningItems) {
        Write-Host "  [!]  $item" -ForegroundColor Yellow
    }
}

if ($FailedItems.Count -gt 0) {
    Write-Host "Failed:" -ForegroundColor Red
    foreach ($item in $FailedItems) {
        Write-Host "  [X]  $item" -ForegroundColor Red
    }
}

Write-Host ""
Write-Host "Next steps:" -ForegroundColor Cyan
if (-not $apiKey) {
    Write-Host "  1. Get a free Gemini API key at https://aistudio.google.com/" -ForegroundColor Yellow
    Write-Host '  2. Run: setx GEMINI_API_KEY "your-key-here"' -ForegroundColor Yellow
    Write-Host '  3. Run: $env:GEMINI_API_KEY = "your-key-here"' -ForegroundColor Yellow
}
Write-Host '  - Verify setup: .\engine\.venv\Scripts\freefall.exe doctor' -ForegroundColor White
Write-Host '  - Test key and model limits: powershell -ExecutionPolicy Bypass -File .\Check-GeminiKey.ps1' -ForegroundColor White
Write-Host '  - Dry-run text: .\engine\.venv\Scripts\freefall.exe run --provider gemini:gemini-3.5-flash --dry-run --text "Open Notepad"' -ForegroundColor White
Write-Host '  - Launch voice: Double-click "Freefall Voice" on your Desktop (press Esc twice to stop).' -ForegroundColor White
Write-Host "=========================================================" -ForegroundColor Cyan
