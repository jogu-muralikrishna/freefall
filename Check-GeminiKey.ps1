<#
.SYNOPSIS
    Tests your Gemini API key against gemini-3.5-flash (and the fallback model).
    Shows OK / speed, or exactly why it fails (limit reached, bad key, model missing).
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\Check-GeminiKey.ps1
#>
param(
    [string]$Model = "gemini-3.5-flash",
    [string]$Fallback = "gemini-3.1-flash-lite"
)

$key = $env:GEMINI_API_KEY
if ([string]::IsNullOrWhiteSpace($key)) { $key = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "User") }
if ([string]::IsNullOrWhiteSpace($key)) { $key = [Environment]::GetEnvironmentVariable("GEMINI_API_KEY", "Machine") }
if ([string]::IsNullOrWhiteSpace($key)) {
    Write-Host "GEMINI_API_KEY is not set." -ForegroundColor Red
    Write-Host '  Get a key: https://aistudio.google.com/apikey'
    Write-Host '  Save it  : setx GEMINI_API_KEY "your-key"'
    exit 1
}

function Test-Model([string]$name) {
    $uri = "https://generativelanguage.googleapis.com/v1beta/models/${name}:generateContent"
    $body = '{"contents":[{"parts":[{"text":"Reply with the word OK"}]}],"generationConfig":{"maxOutputTokens":64}}'
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $code = 0; $resp = ""
    try {
        $r = Invoke-WebRequest -Uri $uri -Method Post -UseBasicParsing -TimeoutSec 30 `
            -Headers @{ "x-goog-api-key" = $key } -ContentType "application/json" -Body $body
        $code = [int]$r.StatusCode
    } catch {
        if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode }
        $resp = "$($_.ErrorDetails.Message)"
        if (-not $resp) { $resp = $_.Exception.Message }
    }
    $sw.Stop()
    $ms = $sw.ElapsedMilliseconds

    if ($code -eq 200) {
        Write-Host ("[OK]      {0,-26} {1} ms" -f $name, $ms) -ForegroundColor Green
        return "ok"
    }
    if ($code -eq 429) {
        $kind = "per-minute limit (wait ~1 minute)"
        if ($resp -match "(?i)perday|per day|daily") { $kind = "DAILY limit used up (resets at midnight Pacific time, about 12:30-1:30 PM IST)" }
        $wait = ""
        if ($resp -match 'retry(?:Delay)?\D{0,12}?(\d+(?:\.\d+)?)\s*s') { $wait = " Retry in ~$($Matches[1])s." }
        Write-Host ("[LIMIT]   {0,-26} {1}.{2}" -f $name, $kind, $wait) -ForegroundColor Yellow
        return "limit"
    }
    if ((@(400,401,403) -contains $code) -and $resp -match "(?i)api key|API_KEY|PERMISSION_DENIED") {
        Write-Host ("[BAD KEY] {0,-26} Key invalid/expired/blocked. Make a new one at aistudio.google.com/apikey" -f $name) -ForegroundColor Red
        return "badkey"
    }
    if ($code -eq 404) {
        Write-Host ("[MISSING] {0,-26} Model not available for this key." -f $name) -ForegroundColor Red
        return "missing"
    }
    Write-Host ("[ERROR]   {0,-26} HTTP {1}: {2}" -f $name, $code, ($resp -replace "\s+", " ").Substring(0, [Math]::Min(160, ($resp -replace "\s+", " ").Length))) -ForegroundColor Red
    return "error"
}

Write-Host ""
Write-Host "Testing your Gemini API key..." -ForegroundColor Cyan
$main = Test-Model $Model
$fb = Test-Model $Fallback
Write-Host ""
if ($main -eq "ok") {
    Write-Host "All good. Freefall will use $Model." -ForegroundColor Green
} elseif ($fb -eq "ok") {
    Write-Host "$Model is not usable right now, but $Fallback works. Freefall switches to it automatically." -ForegroundColor Yellow
} else {
    Write-Host "Neither model works right now. See messages above." -ForegroundColor Red
}
