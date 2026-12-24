# NICKEL v2

Assistente pessoal que roda no seu PC, com o Gemma 4 26B-A4B no llama.cpp. Conversa pela interface local (texto e foto), por voz com um atalho do teclado e pelo WhatsApp (texto, áudio e foto).

- **Skills:** Spotify, reconhecimento de música (Spotify ou YouTube), pensamentos no Obsidian, lembretes que avisam no celular, Gmail, Google Agenda e memória opt-in.
- **Workspaces:** perfis de trabalho (instruções, ferramentas, pasta de notas e histórico próprios) sobre o mesmo modelo, ao estilo dos Projetos do Claude. Troque com `/ws` e `/<nome>`. Veja [`workspaces/README.md`](workspaces/README.md).
- **Decisões de arquitetura e trade-offs:** [`0001`](docs/adr/0001-arquitetura-v2.md) (arquitetura), [`0002`](docs/adr/0002-implantacao-oracle-runpod.md) (Oracle + RunPod), [`0003`](docs/adr/0003-workspaces-e-modelo-local.md) (workspaces e modelo local) e [`0004`](docs/adr/0004-monitor-e-auditoria.md) (monitor e auditoria).

```
WhatsApp ─┐                                   ┌─ Spotify / ShazamIO / YouTube
Voz (PC) ─┼─► Agente (LLM + tools)  ─► Skills ─┼─ Obsidian (vault)
UI local ─┘        │                           └─ Gmail / Google Agenda
                   └─ SQLite: conversa, confirmações, lembretes, memória, tokens, auditoria
```

## Modos de implantação

| Modo | Onde roda o NICKEL | Onde roda o modelo | Guia |
|---|---|---|---|
| **Local (Windows)** (em uso) | PC Windows (8 GB de VRAM, 20 GB de RAM) | `llama-server` com Gemma 4 26B-A4B (MoE) | Seção abaixo e [`docs/deploy/local-windows-llamacpp.md`](docs/deploy/local-windows-llamacpp.md) |
| **Servidor** | VM ARM grátis da Oracle, 24 h | RunPod Serverless (vLLM), pago por segundo | [`docs/deploy/oracle-runpod.md`](docs/deploy/oracle-runpod.md) |
| **Local (Linux)** | Linux com GPU NVIDIA de 24 GB | Ollama na mesma máquina | [Seção abaixo](#instalação-no-linux) |

Voz falada: Edge TTS (`TTS_PROVIDER=edge`, padrão no PC: voz neural fixa, ~2 s por frase, precisa de internet e ffmpeg) ou VoiceStudio/OmniVoice ([`docs/deploy/voicestudio.md`](docs/deploy/voicestudio.md)).

O modo é definido por `LLM_PROVIDER` no `.env`: `openai` para o RunPod ou outro provedor compatível, `ollama` para GPU local, `llamacpp` para o `llama-server`. Workspaces com `backend: cloud` podem usar o RunPod mesmo com o modelo local como padrão.

No modo servidor, a voz por atalho não existe (a VM não tem microfone), mas áudios pelo WhatsApp funcionam normalmente.

## No Windows

```powershell
.\scripts\windows\atualizar.ps1            # código, pacotes, .env e reinício
.\scripts\windows\atualizar.ps1 -Visao     # também baixa o mmproj (~1,2 GB) e liga as fotos
.\scripts\windows\atualizar.ps1 -Logon     # também sobe sozinho quando você entra no Windows
```

A primeira instalação (llama.cpp, modelo e `.venv`) está no [guia do Windows](docs/deploy/local-windows-llamacpp.md). No dia a dia:

| Comando | O que faz |
|---|---|
| `nickel up` | Sobe o servidor e a ponte do WhatsApp em segundo plano e abre a interface |
| `nickel down` | Encerra tudo, inclusive o modelo (`--keep-model` o deixa) |
| `nickel doctor` | Lista o que falta e como resolver |
| `nickel notes "assunto"` | Busca nas notas pelo terminal. `--index` indexa tudo agora; `--check perguntas.txt` mede a busca com perguntas suas (`pergunta ; título da nota` por linha) |
| `nickel eval` | Mede o modelo real num conjunto fixo de pedidos, sem tocar nos seus dados |

- **Modelo sob demanda.** O NICKEL liga o `llama-server` no primeiro pedido (de 30 s a 2 min). Depois de `LLAMA_IDLE_MINUTES` sem uso (padrão: 20), o modelo sai da memória e volta no pedido seguinte. Com menos de `LLAMA_MIN_FREE_GB` livres (padrão: 12), ele não liga e diz o motivo. No painel *Recursos* há um botão para ligar e desligar na hora.
- **Voz.** Aperte **Ctrl+Alt+N** (`VOICE_HOTKEY`) em qualquer programa, espere o bipe e fale. Ele para sozinho após 1,5 s de silêncio; apertar enquanto ele fala interrompe. A transcrição roda na CPU (`STT_MODEL=small`, ~1 GB de RAM).
- **Fotos.** Anexe, cole ou solte até 4 imagens na Conversa. O módulo de visão ocupa ~1,5 GB a mais, então só é carregado quando chega uma foto: a primeira espera uma nova carga do modelo. As perguntas seguintes ainda enxergam a última foto.
- **Arquivos.** Anexe até 3 (PDF, DOCX, XLSX, PPTX, CSV, TXT, MD; 20 MB cada). Os curtos vão inteiros para o modelo; os longos ele lê por partes. São apagados em 30 dias; *Salvar no vault* guarda uma cópia em `Pessoal/Arquivos`.
- **Notas.** Pergunte sobre qualquer assunto do vault, com as suas palavras. O índice (`data/index.db`) é feito em segundo plano, com o NICKEL livre e pelo menos 1,5 GB de RAM sobrando. As notas não vão para modelos de nuvem, a menos que você ligue `NOTES_IN_CLOUD`; `OBSIDIAN_SEARCH_EXCLUDE` tira pastas da busca.
- **Memória.** Até ~30 itens, todos acompanham a mensagem. Acima disso, só os marcados com o alfinete (*sempre*) e os ligados ao pedido. O Monitor mostra quais foram.
- **Conversas.** Cada área tem uma conversa contínua, que também recebe WhatsApp, voz e lembretes. As conversas novas têm histórico próprio; **Ctrl+K** busca em todas. A resposta aparece enquanto é escrita, *Parar* guarda o que já saiu, e *Repetir* e *Editar* refazem a última pergunta.
- **Internet.** O NICKEL pesquisa sem chave (`ddgs`) e lê páginas públicas. Ele só abre links que você mandou ou que a pesquisa trouxe, e nunca endereços da sua rede. `WEB_SEARCH=false` desliga.
- **Rotinas.** Pedidos em horário fixo, como um briefing às 8h. Cada rotina tem a própria conversa, avisa quando termina e desliga o modelo se foi ela que o ligou. Sem RAM ou com um vídeo renderizando, ela tenta de novo a cada 10 min, por até 3 h.
- **Vídeos.** Quando um `ffmpeg` de outro programa começa a renderizar, o modelo sai da memória (`LLAMA_YIELD_TO`), e não liga até ele acabar.
- **Cópia do banco.** Uma por dia em `data/backups`, com 7 guardadas (`BACKUP_DIR`, `BACKUP_KEEP`). Para restaurar: `nickel down`, copie o arquivo escolhido para `data/nickel.db` e apague `data/nickel.db-wal` e `data/nickel.db-shm`. A auditoria guarda 30 dias (`AUDIT_DAYS`).
- **Lembretes.** Avisam por notificação do Windows, na interface aberta, em voz alta (`REMINDER_SPEAK`) e no WhatsApp. O que vencer com o NICKEL desligado aparece como *perdido*.

### No celular

Com o Tailscale instalado no PC e no celular, na mesma conta:

```powershell
.\scripts\windows\celular.ps1            # liga e mostra o endereço
.\scripts\windows\celular.ps1 -Desligar  # tira do ar
```

Reinicie o NICKEL, abra o endereço no Chrome do celular e use *Adicionar à tela inicial*. O endereço existe só na sua rede privada e só abre com a sua conta. O PC precisa estar ligado e acordado.

No celular, "Ouvir" usa a voz do próprio aparelho. O microfone e "Falar respostas" somem, porque ligariam os do PC: para ditar, use o microfone do teclado.

### No Claude

O NICKEL também é um servidor MCP: com ele, o app do Claude neste PC lista, cria e cancela lembretes, busca, lê e cria notas, e vê a sua memória. O modelo local não é ligado.

```powershell
.venv\Scripts\python.exe -m nickel mcp --instalar   # registra no app do Claude (guarda uma cópia do arquivo)
.venv\Scripts\python.exe -m nickel mcp --remover    # tira o registro
```

Feche e abra o app do Claude depois. O NICKEL precisa estar aberto. O que o Claude ler vai para os servidores da Anthropic, como qualquer mensagem da conversa.

## Requisitos (Linux)

- Linux com GPU NVIDIA de 24 GB (o `qwen3.6:27b` ocupa ~19 GB).
- Python 3.11+, Node.js 20+, ffmpeg.
- Spotify Premium: o Development Mode da API exige isso desde fev/2026.
- Vault do Obsidian nesta máquina (sincronizado, se for o caso).

## Instalação no Linux

```bash
git checkout v2
./scripts/install.sh          # pacotes, Ollama + modelo, .venv, voz do Piper, bridge, .env com chaves
$EDITOR .env                  # OBSIDIAN_VAULT_PATH, Google, Spotify
./scripts/install-services.sh # serviços systemd de usuário + comando nickel-listen
```

Depois:

1. **Pareie o WhatsApp.** Rode `journalctl --user -fu nickel-whatsapp` e escaneie o QR em *WhatsApp → Aparelhos conectados → Conectar um aparelho*. A sessão fica em `data/wa-session/`.
2. **Converse.** No celular, abra a conversa *"Você"* (mensagem para você mesmo). O NICKEL lê só esse chat e responde nele.
3. **Conecte Google e Spotify.** Abra `http://127.0.0.1:8000` e use *Conexões → Conectar*.
4. **Configure o atalho de voz.**
   - GNOME: *Configurações → Teclado → Atalhos personalizados*, comando `~/.local/bin/nickel-listen`.
   - KDE: *Atalhos personalizados*, mesmo comando.
   - Uso: aperte uma vez para falar. Ele para sozinho após 1,5 s de silêncio, ou quando você aperta de novo. Enquanto ele fala, apertar interrompe.
5. **Confira.** `nickel doctor` lista o que falta.

### Google (Gmail + Agenda)

1. No Google Cloud Console, crie um projeto e ative a Gmail API e a Google Calendar API.
2. Crie um *OAuth client ID* do tipo **Web application**, com o redirect `http://localhost:8000/auth/google/callback`.
3. Coloque o ID e o segredo no `.env`.
4. Na tela de consentimento, adicione seu e-mail como usuário de teste.

### Spotify

1. Crie um app em developer.spotify.com.
2. Cadastre o redirect **`http://127.0.0.1:8000/auth/spotify/callback`**. O Spotify não aceita `localhost`.
3. Coloque o ID e o segredo no `.env`.
4. O app fica em Development Mode, ligado à sua conta Premium.

### Obsidian

As notas vão para `Pessoal/Pensamentos/` no vault (`OBSIDIAN_NOTES_DIR`).

- Cada nota tem frontmatter (`type: pensamento`, `categoria`, `fonte`, `status: inbox`) e guarda o texto original num callout recolhido.
- O NICKEL só **cria** arquivos, nunca edita os existentes, para não gerar conflito no Syncthing.
- O índice `Pessoal/Pensamentos/Pensamentos.md` usa Dataview e já está ligado à `Home`.

## Uso

| Você diz/escreve | O que acontece |
|---|---|
| "me lembra de pagar a luz amanhã às 9" | Lembrete local + evento no Google Agenda. O celular avisa mesmo com o PC desligado; com o PC ligado, chega também no WhatsApp |
| *áudio de uma música tocando* | ShazamIO identifica e devolve o link do Spotify (ou do YouTube) |
| "que música é essa?" (pela voz, no PC) | Grava 10 s do microfone e identifica |
| "toca Clube da Esquina" | Busca e toca no dispositivo Spotify ativo |
| "anota: …" ou um pensamento solto | Nota organizada no Obsidian |
| *foto* + "o que é isso?" | O modelo analisa a imagem |
| "manda um e-mail pra Ana dizendo…" | Pede confirmação (*sim/não*) antes de enviar |

Confirmações podem ser respondidas no WhatsApp, pela voz ou na UI. Política completa: [`docs/Nickel/policy_confirmation.md`](docs/Nickel/policy_confirmation.md).

Comandos: `nickel up` · `nickel down` · `nickel serve` · `nickel listen` · `nickel notes` · `nickel eval` · `nickel chat` (texto no terminal) · `nickel doctor` · `nickel keys` · `nickel audit`.

### Na GUI

- **Prompts salvos:** digite `/` no campo da conversa e escolha. Crie e edite em *Configurações*. Um trecho entre colchetes já vem selecionado.
- **Conversa temporária:** em *Nova conversa*, ligue *Temporária*. As mensagens ficam só na RAM, a memória não é lida nem gravada, e sair da tela apaga tudo, inclusive o rastro no Monitor. Ações confirmadas (um lembrete criado, por exemplo) continuam valendo.
- **Configurações:** os ajustes do dia a dia, gravados em `data/ajustes.json` por cima do `.env`. Chaves, pastas e endereços continuam só no `.env`.

## Monitor e auditoria

A tela **Monitor** da UI (menu lateral) mostra, ao vivo, a fase do agente (roteando, pensando, executando ferramenta etc.), o raciocínio do modelo, as ferramentas usadas e a linha do tempo de cada execução; na **Conversa**, a linha de status e a esfera seguem a mesma fase. Para o modelo pensar antes de responder, ative o botão **Pensar** no campo de mensagem da Conversa (ou do Início); sem mexer nele, vale o padrão do servidor (`think` do workspace ativo ou `LLM_THINK`). O monitor não tem senha. O servidor escuta só em `127.0.0.1`, e o endereço do celular ([abaixo](#no-celular)) só abre com a sua conta do Tailscale. O guia da Oracle ([seção 6](docs/deploy/oracle-runpod.md#6-celular-opcional)) publica a UI, com o monitor, na sua tailnet com `tailscale serve`: qualquer aparelho da tailnet consegue abri-la.

Pela linha de comando:

- `nickel audit report <run_id>`: relatório em Markdown de uma execução.
- `nickel audit export [--since ISO] [--format jsonl|md]`: exporta os eventos.
- `nickel audit docs [--out docs/processos]`: regrava a documentação gerada do código.

Decisões: [`ADR-0004`](docs/adr/0004-monitor-e-auditoria.md). Processos gerados: [`docs/processos/`](docs/processos/catalogo-de-eventos.md) (catálogo de eventos e fluxo de um turno).

## Estrutura

```
nickel/
  core/          agente, clientes LLM (Ollama e OpenAI/RunPod), registro de skills, SQLite, persona
  skills/        uma tool por função; cada módulo expõe register(registry)
  integrations/  Google, Spotify, música, Obsidian
  channels/      WhatsApp e voz
  speech/        faster-whisper, Edge TTS, VoiceStudio, Piper, microfone
  ui/static/     UI local (build do React em web/; não edite à mão)
whatsapp-bridge/ open-wa v5 → HTTP local
docs/Nickel/     persona e políticas (canônicas)
docs/adr/        decisões de arquitetura
docs/deploy/     guias de implantação
docs/processos/  catálogo de eventos e fluxo de um turno (gerados)
scripts/         install.sh (Linux), install-server.sh (VM), install-services.sh, windows/
```

**Nova skill:** crie `nickel/skills/<nome>.py` com `register(registry)`, inclua em `SKILL_MODULES` e atualize `docs/Nickel/tool_contracts.md`.

## Desenvolvimento

```bash
.venv/bin/pytest                 # Python
(cd whatsapp-bridge && npm test) # filtros da bridge
```

Os testes usam dublês para o LLM, o WhatsApp, o Spotify e o reconhecimento; não precisam de GPU nem de rede.

## Problemas comuns

- **Primeira resposta demora (modo servidor).** É a partida a frio do worker no RunPod. O WhatsApp avisa depois de `WA_SLOW_NOTICE_SECONDS`. Para respostas mais rápidas, aumente o *Idle timeout* do endpoint (custa mais).
- **Falta VRAM (CUDA OOM).** Reduza `LLM_NUM_CTX` ou mova o STT para a CPU com `STT_DEVICE=cpu` e `STT_COMPUTE_TYPE=int8`.
- **O modelo não liga (Windows).** Veja `data\logs\llama.log`. Para testar à mão: `.\scripts\windows\start-llama.ps1 -Port 8081`.
- **O atalho de voz não responde.** Outro programa pode estar usando a combinação: troque `VOICE_HOTKEY` e rode `nickel down` e `nickel up`.
- **WhatsApp desconectou.** Rode `systemctl --user restart nickel-whatsapp` e, se pedir, escaneie o QR de novo. O open-wa é um cliente não oficial: use com moderação.
- **Notificação ou áudio não saem pelo serviço.** Rode `systemctl --user import-environment DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS` e reinicie o `nickel`.
- **Spotify retorna "Nenhum dispositivo".** Abra o Spotify em algum aparelho, ou defina `SPOTIFY_DEVICE_NAME`.

## Licença

MIT.

## GUI (web/)

A interface fica em `web/` (Vite + React + TypeScript + Tailwind v4 + shadcn/ui + AI Elements). O FastAPI serve o build em `/`.

```bash
cd web
npm install
npm run dev     # Vite em http://localhost:5173, com proxy de /api para 127.0.0.1:8000
npm test        # Vitest + jsdom
npm run build   # tsc -b + vite build, escreve em nickel/ui/static/
```

Para desenvolver, deixe o NICKEL rodando em `127.0.0.1:8000` e abra o endereço do Vite: as chamadas a `/api` vão para o backend.

O build (`nickel/ui/static/`) **vai para o git**, então o PC não precisa de Node: rode `npm run build` antes de commitar mudanças em `web/`. Não edite os arquivos de `nickel/ui/static/` à mão.

Ao adicionar componentes com `npx shadcn add`, confira os imports: a CLI pode gerar `import { cn } from "cn"` (o certo é `"@/lib/utils"`). Um teste (`web/src/guard.test.ts`) falha se isso acontecer.
