# Registers two Windows scheduled tasks that start at logon (no admin needed, runs as you):
#   InternshipHunter-API     backend on http://127.0.0.1:8000
#   InternshipHunter-Worker  scheduler (discovery, research, outreach, Gmail, follow-ups)
# Remove with:  powershell -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -Remove
param([switch]$Remove)
$root = Split-Path $PSScriptRoot -Parent
$uv = (Get-Command uv).Source
$tasks = @{
  "InternshipHunter-API"    = "run uvicorn app.main:app --host 127.0.0.1 --port 8000"
  "InternshipHunter-Worker" = "run python -m app.worker"
}
foreach ($name in $tasks.Keys) {
  Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
  if ($Remove) { Write-Host "Removed $name"; continue }
  $action = New-ScheduledTaskAction -Execute $uv -Argument $tasks[$name] -WorkingDirectory "$root\backend"
  $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
  $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5) -ExecutionTimeLimit (New-TimeSpan -Days 0)
  Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings | Out-Null
  Start-ScheduledTask -TaskName $name
  Write-Host "Registered and started $name"
}
