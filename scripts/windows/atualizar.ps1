<#
.SYNOPSIS
  Atualiza o NICKEL neste PC: código, pacotes, .env e reinício.
.DESCRIPTION
  Pode rodar quantas vezes quiser. Guarda uma cópia do .env antes de mexer nele e só acrescenta ou corrige
  as chaves listadas abaixo; o resto fica como está.
.EXAMPLE
  .\atualizar.ps1            # código, pacotes, .env e reinício
  .\atualizar.ps1 -Visao     # também baixa o mmproj (~1,2 GB) e liga as fotos
  .\atualizar.ps1 -Logon     # também sobe sozinho quando você entra no Windows
#>
param([switch]$Visao, [switch]$Logon)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $root
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Não encontrei $python. Crie o ambiente .venv antes." }

function Step([string]$Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }
function Check([string]$What) { if ($LASTEXITCODE -ne 0) { throw "$What falhou (código $LASTEXITCODE)." } }

Step "Encerrando o que estiver rodando"
& $python -m nickel down
if ($LASTEXITCODE -ne 0) {
    # Versão anterior a `nickel down`: encerra só o processo que escuta na porta do NICKEL.
    $listener = Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($listener) { Stop-Process -Id $listener.OwningProcess -Force -ErrorAction SilentlyContinue }
}

Step "Código"
git pull --ff-only origin v2
Check "git pull"

Step "Pacotes (voz, busca, arquivos e música)"
& $python -m pip install --disable-pip-version-check -q -e ".[voice]"
Check "pip install (voz)"
& $python -m pip install --disable-pip-version-check -q -e ".[search,graph,files,web]"
if ($LASTEXITCODE -ne 0) { Write-Warning "Os pacotes de busca e de leitura de arquivos não instalaram; a busca fica só por palavras." }
& $python -m pip install --disable-pip-version-check -q -e ".[music]"
if ($LASTEXITCODE -ne 0) { Write-Warning "Os pacotes de música não instalaram; o resto segue normalmente." }

$llama = @((Join-Path $root "data\llama.cpp"), "$env:LOCALAPPDATA\llama.cpp") |
    Where-Object { (Test-Path $_) -and (Get-ChildItem -Path $_ -Recurse -Filter "llama-server.exe" | Select-Object -First 1) }
if (-not $llama) {
    Step "llama.cpp (não encontrado neste usuário)"
    & (Join-Path $PSScriptRoot "get-llama.ps1")
}

Step "Configuração (.env)"
$envFile = Join-Path $root ".env"
$backup = "$envFile.bak-" + (Get-Date -Format "yyyyMMdd-HHmmss")
Copy-Item $envFile $backup
$text = [IO.File]::ReadAllText($envFile)
function Set-EnvKey([string]$Key, [string]$Value, [switch]$OnlyIfMissing) {
    $pattern = "(?m)^$([regex]::Escape($Key))=.*$"
    if ($script:text -match $pattern) {
        if ($OnlyIfMissing) { return }
        $script:text = [regex]::Replace($script:text, $pattern, "$Key=$Value")
    } else {
        $script:text = $script:text.TrimEnd() + "`n$Key=$Value`n"
    }
    Write-Host "  $Key=$Value"
}
# Placa AMD: a transcrição roda na CPU.
if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    if ($text -match "(?m)^STT_DEVICE=cuda") {
        Set-EnvKey "STT_DEVICE" "cpu"
        Set-EnvKey "STT_COMPUTE_TYPE" "int8"
        Set-EnvKey "STT_MODEL" "small"
    }
}
Set-EnvKey "VOICE_HOTKEY" "ctrl+alt+n" -OnlyIfMissing
Set-EnvKey "LLAMA_IDLE_MINUTES" "20" -OnlyIfMissing
Set-EnvKey "REMINDER_SPEAK" "true" -OnlyIfMissing
if ($Visao) {
    & (Join-Path $PSScriptRoot "get-model.ps1") -OnlyVision
    Set-EnvKey "LLM_VISION" "true"
}
[IO.File]::WriteAllText($envFile, $text, (New-Object Text.UTF8Encoding($false)))
Write-Host "  cópia do anterior: $backup"

if ($Logon) {
    Step "Início com o Windows"
    & (Join-Path $PSScriptRoot "instalar-logon.ps1")
}

Step "Subindo"
& $python -m nickel up
Check "nickel up"
& $python -m nickel doctor
exit 0
