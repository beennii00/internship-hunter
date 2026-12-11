# Creates "Internship Hunter" and "Stop Internship Hunter" icons on the desktop (no console window).
$root = Split-Path $PSScriptRoot -Parent
$desktop = [Environment]::GetFolderPath("Desktop")
$shell = New-Object -ComObject WScript.Shell
$items = @(
  @{ Name = "Internship Hunter"; Script = "start.ps1"; Icon = "%SystemRoot%\System32\shell32.dll,22" },
  @{ Name = "Stop Internship Hunter"; Script = "stop.ps1"; Icon = "%SystemRoot%\System32\shell32.dll,27" }
)
foreach ($it in $items) {
  $lnk = $shell.CreateShortcut((Join-Path $desktop "$($it.Name).lnk"))
  $lnk.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
  $lnk.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$root\scripts\$($it.Script)`""
  $lnk.WorkingDirectory = $root
  $lnk.IconLocation = $it.Icon
  $lnk.Save()
  Write-Host "Created: $($it.Name)"
}
