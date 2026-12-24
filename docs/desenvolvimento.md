# Desenvolvimento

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

## Testes

```bash
pip install -e ".[all,dev]"
pytest                                # Python
(cd web && npm install && npm test)   # interface
(cd whatsapp-bridge && npm test)      # filtros da ponte do WhatsApp
```

Os testes usam dublês para o modelo, o WhatsApp, o Spotify e o reconhecimento de música; não precisam de GPU nem de rede. O modelo real é medido à parte, com `nickel eval`.

## Interface (`web/`)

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
