$desktop = [Environment]::GetFolderPath('Desktop')
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut("$desktop\Freefall Voice.lnk")
$shortcut.TargetPath = "$PSScriptRoot\Freefall-Voice.bat"
$shortcut.WorkingDirectory = $PSScriptRoot
$shortcut.Save()
Write-Host "Created Desktop shortcut: $desktop\Freefall Voice.lnk"
