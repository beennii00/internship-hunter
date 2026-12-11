# Database dump + documents archive into data\backups (gitignored).
$root = Split-Path $PSScriptRoot -Parent
$dest = Join-Path $root "data\backups"
New-Item -ItemType Directory -Force $dest | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmm"
$dc = "$root\docker-compose.yml"
# dump inside the container then copy out (PowerShell 5.1 redirection would corrupt binary output)
docker compose -f $dc exec -T db pg_dump -U ih -Fc -f /tmp/ih.dump internship_hunter
docker compose -f $dc cp db:/tmp/ih.dump "$dest\ih-$stamp.dump"
if (Test-Path "$root\data\documents") {
  Compress-Archive -Path "$root\data\documents\*" -DestinationPath "$dest\documents-$stamp.zip" -Force
}
Write-Host "Backup written to $dest (ih-$stamp.*)"
