# Restore a dump made by backup.ps1. Overwrites current database contents.
param([Parameter(Mandatory)][string]$Dump)
$root = Split-Path $PSScriptRoot -Parent
$dc = "$root\docker-compose.yml"
docker compose -f $dc cp $Dump db:/tmp/restore.dump
docker compose -f $dc exec -T db pg_restore -U ih -d internship_hunter --clean --if-exists /tmp/restore.dump
Write-Host "Restored $Dump"
