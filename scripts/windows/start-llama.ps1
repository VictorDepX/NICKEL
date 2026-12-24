<#
.SYNOPSIS
  Sobe o llama-server (llama.cpp, Vulkan) com o Gemma 4 26B-A4B para o NICKEL.
.DESCRIPTION
  O modelo é MoE: os pesos dos experts ficam na RAM e só atenção/camadas fixas ocupam a VRAM.
  -NCpuMoe 20 (padrão) mantém na RAM os experts das 20 primeiras camadas e leva o resto para a GPU.
  Medido numa RX 6600 8 GB + 20 GB RAM: ~19 tok/s de geração e ~126 tok/s de prefill, VRAM ~7,5 GB. Use -NCpuMoe -1 (--cpu-moe) se faltar VRAM.
  -IdleSeconds N: ocioso por N segundos, o servidor tira o modelo da memória e o recarrega no pedido seguinte.
  -CacheRam (MiB) limita o cache de prompts; o padrão do llama-server é 8192 e ele chega a ocupar tudo.
  -UBatch (tokens) é o lote de leitura do prompt. Medido em 23/12/2026: 141 tok/s com 512, 191 com 1024 e 221 com 2048. Reduza se faltar VRAM.
  -Mtp aponta o modelo auxiliar que rascunha as próximas palavras; se o arquivo existir, ele entra. Medido em 23/12/2026: a escrita
  vai de 18 para ~21 tok/s em texto e ~28 em resumos e ferramentas; a leitura cai de 245 para 198, porque o lote baixa para 1024.
  Não aumente -NCpuMoe com ele: o Windows deixa a GPU usar só metade da RAM, e acima disso a leitura cai para ~12 tok/s.
  -NoMtp desliga. O NICKEL usa isso sozinho quando falta memória na placa.
  -Vision carrega o mmproj na CPU: a VRAM já fica quase cheia com o modelo.
  O NICKEL chama este script sozinho no primeiro pedido (LLAMA_AUTOSTART). Use-o à mão só para testar.
  Sem mmap é o padrão (-Mmap liga). -NoMmap ainda é aceito, mas é obsoleto e não muda nada.
.EXAMPLE
  .\start-llama.ps1
  .\start-llama.ps1 -NCpuMoe 22 -Ctx 8192 -Vision
#>
param(
    [string]$LlamaDir = "",  # vazio: data\llama.cpp e, depois, %LOCALAPPDATA%\llama.cpp
    [string]$Model = "D:\models\google_gemma-4-26B-A4B-it-IQ4_XS.gguf",
    [string]$Mmproj = "D:\models\mmproj-google_gemma-4-26B-A4B-it-f16.gguf",
    [switch]$Vision,
    [int]$Ctx = 16384,
    [int]$Port = 8080,
    [string]$Alias = "gemma-4-26b-a4b",
    [int]$NCpuMoe = 20,
    [int]$Threads = 0,
    [int]$IdleSeconds = 0,
    [int]$CacheRam = 1024,
    [int]$Checkpoints = 8,
    [int]$UBatch = 0,  # 0: 2048, ou 1024 com o MTP
    [string]$Mtp = "D:\models\mtp-gemma-4-26B-A4B-it.gguf",
    [switch]$NoMtp,
    [string]$SlotDir = "",  # pasta das instruções já lidas (o NICKEL a informa)
    [int]$ImageTokens = 280,
    [switch]$Check,   # só confere se o executável e os arquivos do modelo existem
    [string]$Template = (Join-Path $PSScriptRoot "gemma4.jinja"),  # modelo de conversa do Gemma 4, com uma correção (veja o guia)
    [switch]$KvQuant,
    [switch]$Mmap,
    [switch]$NoMmap  # obsoleto: sem mmap já é o padrão
)
$ErrorActionPreference = "Stop"
if ($NoMmap) { Write-Warning "-NoMmap está obsoleto e não muda nada: sem mmap já é o padrão (use -Mmap para ligar)." }

# O NICKEL mostra a última linha da saída: o motivo precisa caber numa só e chegar em UTF-8.
try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding($false) } catch { }
function Stop-WithReason([string]$Text) { [Console]::Error.WriteLine($Text); exit 1 }

$candidates = if ($LlamaDir) { @($LlamaDir) } else { @((Join-Path $PSScriptRoot "..\..\data\llama.cpp"), "$env:LOCALAPPDATA\llama.cpp") }
$server = $null
foreach ($dir in $candidates) {
    # Sem o Test-Path, -Recurse numa pasta que não existe varre a pasta-mãe inteira (AppData: até 3 min).
    if (-not $server -and (Test-Path -PathType Container $dir)) {
        $server = Get-ChildItem -Path $dir -Recurse -Filter "llama-server.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    }
}
if (-not $server) { Stop-WithReason "llama-server.exe não encontrado. Rode scripts\windows\get-llama.ps1." }
if (-not (Test-Path $Model)) { Stop-WithReason "Modelo não encontrado: $Model. Rode scripts\windows\get-model.ps1." }
if ($Check) {
    if ($Vision -and -not (Test-Path $Mmproj)) { Stop-WithReason "mmproj não encontrado: $Mmproj. Rode scripts\windows\get-model.ps1 -OnlyVision." }
    [Console]::Out.WriteLine($server.FullName)
    exit 0
}

# Opções recentes: uma build antiga do llama.cpp recusaria a linha inteira por causa de uma delas.
# No PowerShell 5.1, com "Stop", qualquer linha em stderr viraria erro fatal; daí o "Continue" só aqui.
$ErrorActionPreference = "Continue"
$help = (& $server.FullName --help 2>&1 | Out-String)
$ErrorActionPreference = "Stop"
$useMtp = -not $NoMtp -and $Mtp -and (Test-Path $Mtp) -and $help -match "draft-mtp"
if ($UBatch -le 0) { $UBatch = if ($useMtp) { 1024 } else { 2048 } }

$serverArgs = @(
    "-m", $Model,
    "--alias", $Alias,
    "--host", "127.0.0.1",
    "--port", $Port,
    "-c", $Ctx,
    "-np", 1,                 # um slot só: o contexto inteiro vai para a conversa atual
    "-ngl", 99,
    "-b", 2048,
    "-ub", $UBatch,          # lote de leitura
    "--flash-attn", "on",
    "--jinja"                 # necessário para chamada de ferramentas (tool calling)
)
if ($Template -and (Test-Path $Template) -and (Split-Path $Model -Leaf) -match "gemma-4") { $serverArgs += @("--chat-template-file", $Template) }
function Add-IfSupported([string]$Flag, $Value) {
    if ($help -match [regex]::Escape($Flag)) { $script:serverArgs += @($Flag, $Value) }
    else { Write-Warning "$Flag não existe nesta build do llama.cpp; seguindo sem ela (get-llama.ps1 atualiza)." }
}
Add-IfSupported "--cache-ram" $CacheRam
if ($SlotDir) {
    New-Item -ItemType Directory -Force -Path $SlotDir | Out-Null
    Add-IfSupported "--slot-save-path" $SlotDir
}
Add-IfSupported "--ctx-checkpoints" $Checkpoints
Add-IfSupported "--cors-origins" "localhost"  # páginas de outros sites não falam com o modelo
if ($IdleSeconds -gt 0) { Add-IfSupported "--sleep-idle-seconds" $IdleSeconds }
if ($useMtp) { $serverArgs += @("--spec-type", "draft-mtp", "-md", $Mtp, "--spec-draft-n-max", 2, "--spec-draft-ngl", 99, "--spec-draft-n-ubatch", 256) }
if ($NCpuMoe -lt 0) { $serverArgs += "--cpu-moe" } else { $serverArgs += @("--n-cpu-moe", $NCpuMoe) }
if ($Threads -gt 0) { $serverArgs += @("-t", $Threads) }
if ($KvQuant) { $serverArgs += @("--cache-type-k", "q8_0", "--cache-type-v", "q8_0") }
# Sem mmap os experts ficam residentes na RAM; com mmap o Windows pagina do disco e o prefill despenca.
if (-not $Mmap) { $serverArgs += @("--load-mode", "none") }
if ($Vision) {
    if (Test-Path $Mmproj) {
        $serverArgs += @("--mmproj", $Mmproj, "--no-mmproj-offload")
        Add-IfSupported "--image-max-tokens" $ImageTokens
    } else {
        Write-Warning "mmproj não encontrado: $Mmproj. Subindo sem visão; rode get-model.ps1 -WithVision."
    }
}

Write-Host "llama-server: $($server.FullName)"
Write-Host ("Argumentos: " + ($serverArgs -join " "))
Write-Host "Aguarde 'server is listening'. O NICKEL usa http://127.0.0.1:$Port/v1 (LLM_PROVIDER=llamacpp)."
& $server.FullName @serverArgs
