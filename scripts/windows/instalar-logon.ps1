<#
.SYNOPSIS
  Sobe o NICKEL sozinho quando você entra no Windows (tarefa "NICKEL" no Agendador, só do seu usuário).
.DESCRIPTION
  Roda `nickel up --no-browser` sem janela. O modelo não é carregado: ele liga no primeiro pedido.
.EXAMPLE
  .\instalar-logon.ps1
  .\instalar-logon.ps1 -Remover
#>
param([switch]$Remover)
$ErrorActionPreference = "Stop"
$name = "NICKEL"

if ($Remover) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Host "Tarefa '$name' removida." -ForegroundColor Green
    return
}

$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $python)) { throw "Não encontrei $python. Crie o ambiente .venv antes." }

$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $python -Argument "-m nickel up --no-browser" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$trigger.Delay = "PT20S"  # deixa a área de trabalho carregar primeiro
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -User $user -Force | Out-Null
Write-Host "Pronto: o NICKEL sobe 20 s depois do logon. Para desfazer: .\instalar-logon.ps1 -Remover" -ForegroundColor Green
