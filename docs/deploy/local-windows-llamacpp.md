# Modelo local no Windows (llama.cpp + Gemma 4 26B-A4B)

> Em 2026-11-22 o modelo local passou do Qwen3.6-35B-A3B para o **Gemma 4 26B-A4B** (IQ4_XS, 13,2 GB). Com o Qwen (18,4 GB) e o VoiceStudio abertos sobravam 0,3 GB de RAM e o Windows paginava; com o Gemma sobram ~3,2 GB.

Guia do [ADR-0003](../adr/0003-workspaces-e-modelo-local.md). Roda o modelo no seu PC (RX 6600 de 8 GB, 24 GB de RAM) e o NICKEL fala com ele por `LLM_PROVIDER=llamacpp`.

## O que roda

- `llama-server` (llama.cpp, backend **Vulkan**): carrega `gemma-4-26B-A4B-it` em `IQ4_XS` (~13,2 GB). Os pesos dos experts MoE ficam na RAM e a GPU guarda atenção e camadas fixas.
- NICKEL (Python): `nickel serve` ou `nickel chat`, apontando para `http://127.0.0.1:8081/v1` (a 8080 é do MoneyPrinterTurbo). A porta sai só do `LLM_BASE_URL`: o NICKEL a repassa ao `start-llama.ps1`.

## 1. Baixar o llama.cpp

```powershell
.\scripts\windows\get-llama.ps1
```

Baixa o build `bin-win-vulkan-x64` da última release para `data\llama.cpp`, dentro da pasta do NICKEL (em `AppData`, um terminal aberto pelo app do Claude grava numa pasta que só ele enxerga). Se o nome do arquivo mudar, o script lista os assets do Windows e você baixa à mão.

## 2. Baixar o modelo

```powershell
.\scripts\windows\get-model.ps1 -WithVision
```

Grava em `D:\models` o `google_gemma-4-26B-A4B-it-IQ4_XS.gguf` e, com `-WithVision`, o `mmproj-…-f16.gguf` (~1,2 GB; necessário para fotos). Já tem o modelo? Use `-OnlyVision`. O download retoma se cair. Outras quantizações: `-Quant Q4_K_M` (~15,9 GB) ou `-Quant IQ3_M` (~12,4 GB) se a RAM faltar.

## 3. Subir o servidor

O NICKEL faz isto sozinho no primeiro pedido (`LLAMA_AUTOSTART=true`). À mão, só para testar:

```powershell
.\scripts\windows\start-llama.ps1 -Port 8081            # texto
.\scripts\windows\start-llama.ps1 -Port 8081 -Vision    # com fotos
```

Padrão medido numa RX 6600 8 GB com 20 GB de RAM: `--n-cpu-moe 20` e `--load-mode none` (experts das 20 primeiras camadas residentes na RAM, o resto na GPU; ~190 tok/s de leitura e 17 a 20 de escrita), contexto de 16k, um slot (`-np 1`) e `--jinja` (necessário para chamada de ferramentas). Espere a mensagem de que o servidor está escutando.

O script também limita a memória, porque os padrões do llama-server são altos para este PC:

- `--cache-ram 1024`: o cache de prompts tem teto padrão de 8 GB, e o log de novembro mostra que ele o atingiu e passou a descartar entradas.
- `--ctx-checkpoints 8` (padrão: 32): o Gemma 4 guarda checkpoints grandes, e há relatos de falta de RAM com eles e o mmproj ([llama.cpp #21690](https://github.com/ggml-org/llama.cpp/issues/21690)).
- **MTP** (`LLAMA_MTP=true`; `get-model.ps1 -OnlyMtp`, ~460 MB; desligado por padrão desde 25/12/2026): um modelo auxiliar rascunha as próximas palavras. Medido em 23/12/2026, com as mesmas perguntas:

  | Configuração | Leitura | Escrita: texto | Escrita: resumo | Escrita: ferramenta |
  |---|---|---|---|---|
  | sem MTP, `-ub 2048` | 245 tok/s | 18,1 | 18,0 | 18,0 |
  | MTP, `-ub 1024` | 198 tok/s | 21,3 | 28,3 | 28,6 |
  | MTP, `-ub 512` | 147 tok/s | 20,7 | 27,9 | 28,7 |
  | MTP, `--no-host`, `--n-cpu-moe 22` | 152 tok/s | 19,8 | 25,9 | 27,0 |
  | MTP, `-ub 2048` | falta memória na placa | | | |

  No `nickel eval` do mesmo dia (22 cenários, 100% nos dois casos), a escrita foi de 17,4 para 24,4 tok/s, mas o tempo total empatou em 205,5 s: as respostas são curtas, e a leitura mais lenta consome o ganho. A primeira resposta depois de ligar foi de 13,4 para 15,6 s. O MTP compensa em respostas longas, resumos, rotinas e com "Pensar" ligado.

  **Por que vem desligado.** Ele ocupa ~1 GB a mais da placa e da RAM. Em 25/12/2026, com 992 MB da placa já em uso por programas comuns (Spotify, navegador, o próprio Windows), não coube: a leitura caiu para ~20 tok/s, a escrita para 5 a 7, e o Windows reiniciou a placa no meio da resposta (`ErrorDeviceLost`; evento *Display 4101*). Sem ele, até com 7,8 GB da placa ocupados:

  | Sem MTP | Leitura (2.664 tokens) | Escrita | Placa | RAM livre |
  |---|---|---|---|---|
  | `-ub 512` | 141 tok/s | 18 a 20 | 7,3 GB | 5,2 GB |
  | **`-ub 1024` (padrão)** | 191 tok/s | 18 a 20 | 7,4 GB | 5,4 GB |
  | `-ub 2048` | 195 tok/s | 17 a 20 | 7,8 GB | 5,5 GB |

  Com o MTP ligado, o NICKEL mede a placa e a RAM antes de carregar o modelo e o deixa de fora se faltar folga. Se a placa cair mesmo assim, religa o modelo no modo leve (sem MTP, `-ub 512`) e refaz o pedido uma vez. O Windows só deixa a placa usar metade da RAM, e as camadas do modelo ocupam ~8,9 GB dessa cota: por isso `-NCpuMoe` maior também piora (com 21, a leitura caiu para 12 tok/s).
- **Instruções em disco** (`-SlotDir`, que o NICKEL preenche com `data/prompt-cache`): depois do primeiro turno, o começo fixo do prompt (instruções e ferramentas, sem nenhuma mensagem sua) fica salvo num arquivo de ~0,9 GB. Na próxima vez que o modelo liga, ele volta em 0,7 s em vez de ser relido. Medido em 23/12/2026: a primeira palavra, contada depois de ligar, foi de 19,1 para 6,7 s. São no máximo 4 arquivos (um por workspace, canal e modo Pensar); `LLAMA_PROMPT_CACHE=false` desliga.
- **O disco manda no tempo de ligar.** São 13 GB lidos a cada partida. Num ADATA LEGEND 710 com 90% ocupado, o arquivo saía a ~275 MB/s e ligar levava de 66 a 83 s. Liberar 53 GB, sozinho, não mudou isso; regravar o arquivo depois de liberar, sim: ~915 MB/s, estáveis por 28 min, e 27 s para ligar. Com o disco cheio, a regravação só durou 5 minutos. Se a partida voltar a passar de um minuto, deixe ~20% do SSD livre e, com o modelo desligado, regrave: `robocopy D:\models D:\models\novo *.gguf /J`, confira os arquivos (`Get-FileHash`) e troque os antigos pelos novos.
- **Modelo de conversa corrigido** (`scripts/windows/gemma4.jinja`, passado por `--chat-template-file`): é o do próprio Gemma 4, com um ramo a mais. O original fecha o bloco de raciocínio vazio no primeiro turno, mas não depois de uma ferramenta. O modelo então o abria sozinho, e às vezes o llama.cpp (build b12532) cortava a resposta transmitida em `thought`. Em 23/12/2026 isso aconteceu em 4 de 9 pesquisas de um teste. Se ainda acontecer, o NICKEL refaz o pedido sem transmissão.
- `-ub 1024`: lê o pedido 35% mais rápido que o padrão de 512 do llama.cpp. Reduza com `-UBatch 512` se faltar VRAM.
- `--sleep-idle-seconds`: ocioso, o servidor descarrega o modelo e o recarrega no pedido seguinte.
- `LLAMA_MIN_FREE_GB=12` no `.env`: com menos RAM livre, o NICKEL não liga o modelo. Em 23/12, com 10,9 GB livres e um vídeo renderizando, a memória virtual acabou e o PC travou por ~25 min.
- Com `-Vision`, o mmproj fica na CPU (`--no-mmproj-offload`) porque a VRAM já está quase cheia, e cada foto usa até 280 tokens.

## 4. Medir

Em outra janela, com o servidor de pé:

```powershell
.\scripts\windows\bench-llama.ps1
```

Mostra tokens/s de prefill e de geração (prompt curto e longo) e a RAM livre antes e depois. Referências para decidir:

| Resultado | Ação |
|---|---|
| Geração abaixo de ~5 tokens/s | Confira se a GPU é usada (log do servidor deve citar Vulkan e a RX 6600); não use `-Mmap` (com mmap o Windows pagina os experts do disco e o prefill cai para ~4 tok/s); reduza `-Ctx` |
| RAM livre abaixo de ~2 GB | Feche o navegador, use `-Quant IQ3_M` ou `-Ctx 8192` |
| VRAM sobrando | Reduza `-NCpuMoe` (ex.: `-NCpuMoe 18`) para trazer camadas de experts para a GPU e acelerar; repita o benchmark |
| Falha de memória na GPU | Feche programas que usam a placa, use `-UBatch 512` ou `-NCpuMoe -1` (`--cpu-moe`) |

## 5. Configurar o NICKEL

No `.env`:

```ini
LLM_PROVIDER=llamacpp
LLM_BASE_URL=http://127.0.0.1:8081/v1
LLM_MODEL=gemma-4-26b-a4b
LLM_THINK=false
LLM_TIMEOUT_SECONDS=300
LLM_MAX_TOKENS=1500
LLM_VISION=true
STT_MODEL=small
STT_DEVICE=cpu
STT_COMPUTE_TYPE=int8
OBSIDIAN_VAULT_PATH=C:\Users\voce\Documents\MeuVault
```

Troque o corpo dos arquivos de `workspaces\` pelas instruções reais dos seus Projetos (ou aponte `WORKSPACES_DIR` para uma pasta do vault). Depois:

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -e ".[all]"
nickel doctor
nickel up
```

Na Conversa: `/ws` lista os workspaces; `/rpg texto` troca e envia.

## Backend na nuvem para workspaces pesados

Para um workspace pedir mais raciocínio ao 27B do RunPod (ADR-0002), ponha `backend: cloud` no frontmatter e configure:

```ini
LLM_CLOUD_BASE_URL=https://api.runpod.ai/v2/<ENDPOINT_ID>/openai/v1
LLM_CLOUD_API_KEY=<chave do RunPod>
LLM_CLOUD_MODEL=qwen3.6-27b
```

Sem `LLM_CLOUD_BASE_URL`, esses workspaces usam o modelo local.

## Início com o Windows

```powershell
.\scripts\windows\instalar-logon.ps1            # tarefa "NICKEL" no Agendador, só do seu usuário
.\scripts\windows\instalar-logon.ps1 -Remover
```

Sobe o servidor 20 s depois do logon, sem janela e sem carregar o modelo.

## Busca, arquivos e RAM

O modelo de busca (~130 MB em disco) usa ~600 MB de RAM enquanto indexa e sai da memória após 10 min sem uso. A indexação espera quando há menos de 1,5 GB livre; com o Gemma carregado, ela pode só avançar depois que ele entrar em repouso. `nickel notes --index` faz a carga completa na hora: rode com o modelo desligado.

## Problemas comuns

- **`nickel doctor` mostra "llama-server ainda carregando":** o modelo leva de dezenas de segundos a alguns minutos para carregar na primeira vez.
- **O modelo não liga (Windows).** Veja `data\logs\llama.log`. Para testar à mão: `.\scripts\windows\start-llama.ps1 -Port 8081`.
- **O atalho de voz não responde.** Outro programa pode estar usando a combinação: troque `VOICE_HOTKEY` e rode `nickel down` e `nickel up`.
- **Respostas sem ferramentas:** confirme `--jinja` nos argumentos impressos pelo `start-llama.ps1`.
- **Timeout:** aumente `LLM_TIMEOUT_SECONDS`; com `think: true` a geração cresce em milhares de tokens.
- **Workspace não aparece:** o arquivo precisa terminar em `.md`, não começar com `_` e não se chamar `README.md`.

## Medições do Gemma 4 26B-A4B (RX 6600 8 GB, 20 GB de RAM)

| Configuração | Geração | Prefill (2.281 tokens) | VRAM | RAM livre |
|---|---|---|---|---|
| IQ4_XS, `--n-cpu-moe 20`, `--load-mode none`, ctx 16k, VoiceStudio aberto | ~19 tok/s | ~126 tok/s | ~7,5 GB | ~3,2 GB |

O raciocínio liga pelo mesmo `chat_template_kwargs.enable_thinking` e chega em `reasoning_content`. Em pedidos que viram chamada de ferramenta direta o modelo costuma pular o raciocínio.
