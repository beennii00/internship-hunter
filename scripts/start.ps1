# One-click start: Ollama (if needed), backend, dashboard, scheduler — all hidden — then opens the browser.
# Used by the desktop icon "Internship Hunter". Logs: data\logs\*.log
param([switch]$NoBrowser)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$logs = Join-Path $root "data\logs"
New-Item -ItemType Directory -Force $logs | Out-Null
Add-Type -AssemblyName System.Windows.Forms

function Test-Port($port) { [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) }
function Wait-Url($url, $seconds) {
  for ($i = 0; $i -lt $seconds; $i++) {
    try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3 | Out-Null; return $true } catch { Start-Sleep 1 }
  }
  return $false
}
function Fail($msg) {
  [System.Windows.Forms.MessageBox]::Show("$msg`n`nLogs: $logs", "Internship Hunter", "OK", "Error") | Out-Null
  exit 1
}
function Start-Hidden($exe, $argList, $dir, $name) {
  Start-Process -FilePath $exe -ArgumentList $argList -WorkingDirectory $dir -WindowStyle Hidden `
    -RedirectStandardOutput "$logs\$name.log" -RedirectStandardError "$logs\$name.err.log"
}

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
$npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
if (-not $uv -or -not $npm) { Fail "uv or Node.js was not found. Reinstall them, then try again." }

# 1. Local AI
if (-not (Get-Process ollama -ErrorAction SilentlyContinue)) {
  $ollamaApp = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama app.exe"
  if (Test-Path $ollamaApp) { Start-Process $ollamaApp -WindowStyle Hidden }
}

# 2. Backend (database migrations first, so updates apply automatically)
if (-not (Test-Port 8000)) {
  $p = Start-Process -FilePath $uv -ArgumentList "run alembic upgrade head" -WorkingDirectory "$root\backend" `
    -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput "$logs\migrate.log" -RedirectStandardError "$logs\migrate.err.log"
  if ($p.ExitCode -ne 0) { Fail "Database update failed." }
  # PDF/form browser: re-downloads only if missing or incomplete (no-op otherwise)
  Start-Process -FilePath $uv -ArgumentList "run playwright install chromium" -WorkingDirectory "$root\backend" `
    -WindowStyle Hidden -Wait -RedirectStandardOutput "$logs\playwright.log" -RedirectStandardError "$logs\playwright.err.log"
  Start-Hidden $uv "run uvicorn app.main:app --host 127.0.0.1 --port 8000" "$root\backend" "backend"
}

# 3. Dashboard (production build; rebuilt automatically when the code changed)
if (-not (Test-Port 3000)) {
  $buildId = "$root\frontend\.next\BUILD_ID"
  $stale = -not (Test-Path $buildId)
  if (-not $stale) {
    $built = (Get-Item $buildId).LastWriteTime
    $stale = [bool](Get-ChildItem "$root\frontend\src" -Recurse -File | Where-Object { $_.LastWriteTime -gt $built } | Select-Object -First 1)
  }
  if ($stale) {
    $p = Start-Process -FilePath $npm -ArgumentList "run build" -WorkingDirectory "$root\frontend" -WindowStyle Hidden `
      -Wait -PassThru -RedirectStandardOutput "$logs\build.log" -RedirectStandardError "$logs\build.err.log"
    if ($p.ExitCode -ne 0) { Fail "Building the dashboard failed." }
  }
  Start-Hidden $npm "run start -- -p 3000" "$root\frontend" "dashboard"
}

# 4. Scheduler (automatic daily tasks) — only if not already running
$worker = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match "app\.worker" }
if (-not $worker) { Start-Hidden $uv "run python -m app.worker" "$root\backend" "worker" }

if (-not (Wait-Url "http://127.0.0.1:8000/api/health" 90)) { Fail "The backend did not start." }
if (-not (Wait-Url "http://localhost:3000" 120)) { Fail "The dashboard did not start." }
if (-not $NoBrowser) { Start-Process "http://localhost:3000" }
