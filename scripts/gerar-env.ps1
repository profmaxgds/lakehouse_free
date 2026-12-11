# Cria o .env com segredos novos (usado pelo iniciar.bat)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
function Rand([int]$n) { $b = New-Object byte[] $n; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); return $b }
$jwt = -join ((Rand 32) | ForEach-Object { $_.ToString("x2") })
$fernet = [Convert]::ToBase64String((Rand 32)).Replace('+', '-').Replace('/', '_')
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env"; $novo = $true } else { $novo = $false }
$linhas = Get-Content ".env"
$saida = foreach ($l in $linhas) {
  if ($l -match '^LAKE_JWT_SECRET=\s*$') { "LAKE_JWT_SECRET=$jwt" }
  elseif ($l -match '^LAKE_MASTER_KEY=\s*$') { "LAKE_MASTER_KEY=$fernet" }
  elseif ($l -match '^LAKE_HUB_API_TOKEN=\s*$') { "LAKE_HUB_API_TOKEN=" + (-join ((Rand 32) | ForEach-Object { $_.ToString("x2") })) }
  else { $l }
}
# grava em UTF-8 sem BOM e com quebra de linha LF (o docker compose lê melhor)
if (-not ($saida -match '^LAKE_HUB_API_TOKEN=')) { $saida = @($saida) + ("LAKE_HUB_API_TOKEN=" + (-join ((Rand 32) | ForEach-Object { $_.ToString("x2") }))) }
[IO.File]::WriteAllText((Join-Path (Get-Location) ".env"), (($saida -join "`n") + "`n"), (New-Object Text.UTF8Encoding($false)))
if ($novo) { Write-Host "Arquivo .env criado com segredos novos (guarde uma copia: sem a LAKE_MASTER_KEY o cofre local nao abre)." }
