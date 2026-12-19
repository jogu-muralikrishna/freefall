# Starts Freefall automatically when Windows starts (it waits quietly for "Hey Krishna").
#   Turn on :  .\Startup.ps1
#   Turn off:  .\Startup.ps1 -Remove
param([switch]$Remove)

$startup = [Environment]::GetFolderPath('Startup')
$link = Join-Path $startup 'Freefall Voice.lnk'

if ($Remove) {
    Remove-Item $link -ErrorAction SilentlyContinue
    Write-Host 'Removed. Freefall will no longer start with Windows.'
    exit
}

$root = $PSScriptRoot
$py = $null
foreach ($c in @("$root\.venv\Scripts\python.exe", "$root\engine\.venv\Scripts\python.exe")) {
    if (Test-Path $c) { $py = $c; break }
}
if (-not $py) { $py = (Get-Command python -ErrorAction Stop).Source }

$sh = New-Object -ComObject WScript.Shell
$lnk = $sh.CreateShortcut($link)
$lnk.TargetPath = $py
$lnk.Arguments = "-X utf8 `"$root\freefall_run.py`""
$lnk.WorkingDirectory = $root
$lnk.WindowStyle = 7   # minimized
$lnk.Description = 'Freefall voice assistant (say Hey Krishna)'
$lnk.Save()
Write-Host "Done. Freefall will start minimized when Windows starts. Say 'Hey Krishna' to wake it."
Write-Host "To turn this off later: .\Startup.ps1 -Remove"
