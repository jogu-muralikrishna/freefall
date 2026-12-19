<#
.SYNOPSIS
    Tests your Gemini API key against gemini-3.5-flash (and the fallback model).
    Shows OK / speed, or exactly why it fails (limit reached, bad key, model missing, too slow).
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\Check-GeminiKey.ps1
#>
param(
    [string]$Model = "gemini-3.5-flash",
    [string]$Fallback = "gemini-3.1-flash-lite",
    [int]$TimeoutSec = 15
)

# Saved key (setx) first, then this window's variable. Same key the Desktop shortcut uses.
$procKey = $env:GEMINI_API_KEY
$key = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "User")
if ([string]::IsNullOrWhiteSpace($key)) { $key = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "Machine") }
if ([string]::IsNullOrWhiteSpace($key)) { $key = $procKey }
if ([string]::IsNullOrWhiteSpace($key)) {
    Write-Host "GEMINI_API_KEY is not set." -ForegroundColor Red
    Write-Host '  Get a key: https://aistudio.google.com/apikey'
    Write-Host '  Save it  : setx GEMINI_API_KEY "your-key"   (then open a NEW PowerShell window)'
    exit 1
}
$key = $key.Trim().Trim('"').Trim("'").Trim()

Write-Host ""
Write-Host ("Using key: {0}... ({1} characters)" -f $key.Substring(0, [Math]::Min(4, $key.Length)), $key.Length) -ForegroundColor DarkGray

# Obvious mistakes first (keys can start with AIza or AQ. - both are fine)
$looksWrong = $null
if ($key -match "\s") { $looksWrong = "The key has a space inside it (bad copy and paste)." }
elseif ($key.Length -lt 20) { $looksWrong = "The key is only $($key.Length) characters. Real keys are much longer." }
elseif ($key -match "(?i)your[-_ ]?key|paste|api[-_]?key|here|\.\.\.") { $looksWrong = "The key looks like placeholder text, not a real key." }
if ($looksWrong) {
    Write-Host "[BAD KEY] $looksWrong" -ForegroundColor Red
    Write-Host "          Make a new key at https://aistudio.google.com/apikey and run: setx GEMINI_API_KEY `"new-key`"" -ForegroundColor Red
    Write-Host "          Then close PowerShell, open a new one, and run this check again." -ForegroundColor Red
    exit 1
}
if (-not [string]::IsNullOrWhiteSpace($procKey) -and $procKey.Trim() -ne $key) {
    Write-Host "Note: this PowerShell window has an older GEMINI_API_KEY value. Using your saved key instead. Open a new PowerShell window to fix this." -ForegroundColor Yellow
}

function Get-ErrorBody($err) {
    $body = ""
    if ($err.ErrorDetails -and $err.ErrorDetails.Message) { $body = "$($err.ErrorDetails.Message)" }
    if (-not $body -and $err.Exception.Response) {
        try {
            $stream = $err.Exception.Response.GetResponseStream()
            $reader = New-Object System.IO.StreamReader($stream)
            $body = $reader.ReadToEnd()
            $reader.Close()
        } catch { }
    }
    if (-not $body) { $body = "$($err.Exception.Message)" }
    return $body
}

function Test-Model([string]$name) {
    $uri = "https://generativelanguage.googleapis.com/v1beta/models/${name}:generateContent"
    $body = '{"contents":[{"parts":[{"text":"Reply with the word OK"}]}]}'
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $code = 0; $resp = ""
    try {
        $r = Invoke-WebRequest -Uri $uri -Method Post -UseBasicParsing -TimeoutSec $TimeoutSec `
            -Headers @{ "x-goog-api-key" = $key } -ContentType "application/json" -Body $body
        $code = [int]$r.StatusCode
    } catch {
        $err = $_
        if ($err.Exception.Response) { $code = [int]$err.Exception.Response.StatusCode }
        $resp = Get-ErrorBody $err
    }
    $sw.Stop()
    $ms = $sw.ElapsedMilliseconds

    if ($code -eq 200) {
        if ($ms -gt 6000) {
            Write-Host ("[SLOW]    {0,-26} {1} ms - works, but too slow for live voice" -f $name, $ms) -ForegroundColor Yellow
            return "slow"
        }
        Write-Host ("[OK]      {0,-26} {1} ms" -f $name, $ms) -ForegroundColor Green
        return "ok"
    }

    # No HTTP answer at all: timeout or no internet
    if ($code -eq 0) {
        if ($ms -ge ($TimeoutSec * 1000 - 1500)) {
            Write-Host ("[SLOW]    {0,-26} No answer in {1} seconds. The model is too slow right now (not a key problem)." -f $name, $TimeoutSec) -ForegroundColor Yellow
            return "slow"
        }
        Write-Host ("[OFFLINE] {0,-26} Could not reach Google. Check your internet / VPN / firewall. {1}" -f $name, $resp) -ForegroundColor Red
        return "offline"
    }

    $msg = $resp
    try { $j = $resp | ConvertFrom-Json; if ($j.error.message) { $msg = $j.error.message } } catch { }
    $msg = ($msg -replace "\s+", " ")
    if ($msg.Length -gt 200) { $msg = $msg.Substring(0, 200) }

    if ($code -eq 429) {
        $kind = "per-minute limit (wait ~1 minute)"
        if ($resp -match "(?i)perday|per day|daily") { $kind = "DAILY limit used up (resets at midnight Pacific time, about 12:30-1:30 PM IST)" }
        $wait = ""
        if ($resp -match 'retry(?:Delay)?\D{0,12}?(\d+(?:\.\d+)?)\s*s') { $wait = " Retry in ~$($Matches[1])s." }
        Write-Host ("[LIMIT]   {0,-26} {1}.{2}" -f $name, $kind, $wait) -ForegroundColor Yellow
        return "limit"
    }
    if ((@(400, 401, 403) -contains $code) -and $resp -match "(?i)api key|API_KEY|PERMISSION_DENIED") {
        Write-Host ("[BAD KEY] {0,-26} {1}" -f $name, $msg) -ForegroundColor Red
        Write-Host "          Make a new key at https://aistudio.google.com/apikey and run: setx GEMINI_API_KEY `"new-key`"" -ForegroundColor Red
        return "badkey"
    }
    if ($code -eq 404) {
        Write-Host ("[MISSING] {0,-26} Model not available for this key. {1}" -f $name, $msg) -ForegroundColor Red
        return "missing"
    }
    Write-Host ("[ERROR]   {0,-26} HTTP {1}: {2}" -f $name, $code, $msg) -ForegroundColor Red
    return "error"
}

Write-Host "Testing your Gemini API key..." -ForegroundColor Cyan
$main = Test-Model $Model
$fb = Test-Model $Fallback
Write-Host ""
if ($main -eq "ok") {
    Write-Host "All good. Freefall will use $Model." -ForegroundColor Green
} elseif ($fb -eq "ok") {
    Write-Host "$Model is not usable right now, but $Fallback works. Freefall switches to it automatically." -ForegroundColor Yellow
    Write-Host "Voice will work normally. No action needed." -ForegroundColor Yellow
} else {
    Write-Host "Neither model works right now. See messages above." -ForegroundColor Red
    exit 1
}
