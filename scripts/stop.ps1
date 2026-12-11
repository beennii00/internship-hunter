# Stops the backend, dashboard and scheduler started by start.ps1 (Ollama is left running).
param([switch]$Quiet)
foreach ($port in 8000, 3000) {
  Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}
Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='uv.exe'" |
  Where-Object { $_.CommandLine -match "app\.worker" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
if (-not $Quiet) {
  Add-Type -AssemblyName System.Windows.Forms
  [System.Windows.Forms.MessageBox]::Show("Internship Hunter stopped.", "Internship Hunter") | Out-Null
}
