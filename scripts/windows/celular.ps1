<#
.SYNOPSIS
  Abre o NICKEL no celular pelo Tailscale, só para os seus aparelhos.
.DESCRIPTION
  Liga o `tailscale serve`: um endereço HTTPS da sua rede privada que repassa para 127.0.0.1. O NICKEL segue
  escutando só neste PC, nada vai para a internet aberta e nenhuma porta do roteador muda.
  O HTTPS põe o nome do PC no registro público de certificados; o acesso continua fechado.
  Grava no .env o endereço e a sua conta; qualquer outra conta recebe "sem acesso". Reinicie o NICKEL depois.
.EXAMPLE
  .\celular.ps1           # liga e mostra o endereço
  .\celular.ps1 -Desligar # tira o endereço do ar
#>
param([switch]$Desligar)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$envFile = Join-Path $root ".env"
$tailscale = Join-Path $env:ProgramFiles "Tailscale\tailscale.exe"
if (-not (Test-Path $tailscale)) { throw "Tailscale não encontrado. Instale em https://tailscale.com/download e entre na sua conta." }

function Set-EnvValue([string]$Key, [string]$Value) {
    $utf8 = New-Object Text.UTF8Encoding($false)
    $lines = [Collections.Generic.List[string]]([IO.File]::ReadAllLines($envFile, $utf8))
    $index = $lines.FindIndex([Predicate[string]] { param($line) $line -match "^\s*$Key\s*=" })
    if ($index -ge 0) { $lines[$index] = "$Key=$Value" } else { $lines.Add("$Key=$Value") }
    [IO.File]::WriteAllLines($envFile, $lines, $utf8)
}

if ($Desligar) {
    & $tailscale serve --https=443 off
    if ($LASTEXITCODE -ne 0) { throw "O Tailscale não desligou o endereço." }
    Set-EnvValue "NICKEL_REMOTE_HOST" ""
    Set-EnvValue "NICKEL_REMOTE_USER" ""
    Write-Host "Endereço do celular desligado."
    exit 0
}

$status = (& $tailscale status --json) -join "`n" | ConvertFrom-Json
if ($status.BackendState -ne "Running") { throw "O Tailscale não está conectado ($($status.BackendState)). Abra o app e entre na sua conta." }
$address = $status.Self.DNSName.TrimEnd(".").ToLower()
$user = $status.User."$($status.Self.UserID)".LoginName.ToLower()
$port = 8000
$configured = Select-String -Path $envFile -Pattern "^\s*NICKEL_PORT\s*=\s*(\d+)" | Select-Object -First 1
if ($configured) { $port = [int]$configured.Matches[0].Groups[1].Value }

# O `serve` espera sem prazo quando o HTTPS da rede está desligado: o prazo mostra o link em vez de travar.
$log = Join-Path $env:TEMP "nickel-serve.log"
$process = Start-Process $tailscale -ArgumentList "serve", "--bg", "$port" -NoNewWindow -PassThru -RedirectStandardOutput $log -RedirectStandardError "$log.err"
$null = $process.Handle  # sem isto, o ExitCode vem vazio
if (-not $process.WaitForExit(30000)) {
    $process.Kill()
    $link = [regex]::Match((Get-Content $log, "$log.err" -Raw) -join " ", "https://login\.tailscale\.com/\S+").Value
    Write-Host "Falta liberar o Serve na sua conta do Tailscale. Abra $link, confirme e rode este script de novo."
    Write-Host "Não ligue o Funnel: ele abriria o endereço para a internet."
    exit 1
}
if ($process.ExitCode -ne 0) { throw "O Tailscale recusou: $((Get-Content $log, "$log.err") -join ' ')" }

Copy-Item $envFile "$envFile.bak-celular" -Force
Set-EnvValue "NICKEL_REMOTE_HOST" $address
Set-EnvValue "NICKEL_REMOTE_USER" $user
Write-Host "Pronto: https://$address"
Write-Host "Só a conta $user abre. Reinicie o NICKEL para valer."
