# Configura o endereco de acesso local (usado por: iniciar.bat endereco <nome> | iniciar.bat endereco remover)
param([string]$Nome = "")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

function Set-Env([string]$chave, [string]$valor) {
  $linhas = @(); if (Test-Path ".env") { $linhas = Get-Content ".env" }
  $achou = $false
  $saida = foreach ($l in $linhas) { if ($l -match "^$chave=") { "$chave=$valor"; $achou = $true } else { $l } }
  if (-not $achou) { $saida = @($saida) + "$chave=$valor" }
  [IO.File]::WriteAllText((Join-Path (Get-Location) ".env"), (($saida -join "`n") + "`n"), (New-Object Text.UTF8Encoding($false)))
}

if ($Nome -eq "") {
  Write-Host "Uso: iniciar.bat endereco <nome>     ex.: iniciar.bat endereco lakehouse.test"
  Write-Host "     iniciar.bat endereco remover    volta para http://localhost:8080"
  exit 2
}
if ($Nome -eq "remover" -or $Nome -eq "localhost") {
  Set-Env "LAKE_PUBLIC_URL" "http://localhost:8080"; Set-Env "LAKE_JUPYTERHUB_URL" "http://localhost:8000"
  Set-Env "COMPOSE_PROFILES" ""; Set-Env "LAKE_HTTP_BIND" "0.0.0.0"; Set-Env "LAKE_TRUSTED_PROXIES" "0"
  Write-Host "REMOVER"
  exit 0
}
$Nome = $Nome.ToLower() -replace '^https?://', '' -replace '/.*$', ''
if ($Nome -notmatch '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$') {
  Write-Host "[X] Nome invalido: use algo como lakehouse.test ou lakehouse.empresa.com.br"; exit 1
}
$conf = "Caddyfile"
if ((Test-Path "certs\certificado.pem") -and (Test-Path "certs\chave.pem")) { $conf = "Caddyfile.certificado"; Write-Host "> Usando o certificado da empresa (certs\)." }
Set-Env "LAKE_HOSTNAME" $Nome; Set-Env "LAKE_PROXY_CONF" $conf
Set-Env "LAKE_PUBLIC_URL" "https://$Nome"; Set-Env "LAKE_JUPYTERHUB_URL" "https://${Nome}:8443"
Set-Env "COMPOSE_PROFILES" "https"; Set-Env "LAKE_HTTP_BIND" "127.0.0.1"; Set-Env "LAKE_TRUSTED_PROXIES" "1"
Write-Host "OK $Nome $conf"
exit 0
