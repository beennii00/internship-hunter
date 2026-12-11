# Starts Postgres, migrates, then API + frontend in separate windows.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Created .env from .env.example - fill in keys." }
docker compose up -d db
if ($LASTEXITCODE -ne 0) { Write-Error "Docker is not running. Start Docker Desktop first."; exit 1 }
Push-Location backend
uv sync
uv run alembic upgrade head
Pop-Location
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\backend'; uv run uvicorn app.main:app --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\frontend'; npm install; npm run dev"
Write-Host "API http://127.0.0.1:8000/docs  Dashboard http://localhost:3000"
