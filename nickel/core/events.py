"""Catálogo de eventos de auditoria do NICKEL.

Fonte única de verdade para kinds, estados, fases da interface e o fluxo
esperado de um turno. A UI, a documentação gerada e o teste de completude
(tests/test_event_catalog.py) leem daqui.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EventSpec:
    kind: str
    description: str
    statuses: tuple[str, ...]
    fields: tuple[str, ...]
    source: str


def _spec(kind: str, description: str, statuses: tuple[str, ...], fields: tuple[str, ...], source: str) -> tuple[str, EventSpec]:
    return kind, EventSpec(kind, description, statuses, fields, source)


CATALOG: dict[str, EventSpec] = dict(
    [
        _spec("oauth", "Conexão de contas externas via OAuth (Google, Spotify).", ("connected",), (), "nickel/app.py"),
        _spec("whatsapp", "Mensagens recebidas e respondidas pelo canal WhatsApp.", ("received", "replied", "error"), ("type", "id", "chars", "voice", "detail"), "nickel/channels/whatsapp.py"),
        _spec("outbound", "Envio de mensagens proativas por um canal.", ("ok", "undelivered"), ("text",), "nickel/core/outbound.py"),
        _spec("reminder", "Disparo de lembretes: entregue ou perdido (venceu com o NICKEL desligado).", ("delivered", "missed"), ("id", "text", "due"), "nickel/skills/reminders.py"),
        _spec("routine", "Rotina agendada; `retry` = o modelo não pôde ligar e ela tenta de novo.", ("start", "done", "retry", "error"), ("id", "chat", "text", "detail"), "nickel/core/routines.py"),
        _spec("model", "Ciclo do modelo local: ligar, voltar do repouso e desligar; `yielded` = saiu da memória para um vídeo renderizar; `kept`/`recalled` = instruções já lidas guardadas em disco e trazidas de volta.", ("starting", "waking", "ready", "stopped", "yielded", "kept", "recalled", "error"), ("port", "vision", "tokens", "detail"), "nickel/core/llama_runtime.py"),
        _spec("index", "Índice de busca (notas, arquivos e memória) e grafo das notas: atualização, download do modelo de embeddings e vetores.", ("updated", "downloading", "ready", "error"), ("changed", "removed", "notes", "chunks", "pending", "embedded", "linked", "links", "detail"), "nickel/core/library.py"),
        _spec("notes", "Leitura das notas, para o mapa da memória no Monitor: todas comparadas com a pergunta (`near` = [nota, 0 a 100] das mais próximas), as entregues ao modelo, as abertas e as consultadas pelos links.", ("compared", "found", "read", "linked"), ("query", "notes", "chunks", "near", "hits", "linked", "ref", "part", "parts", "refs"), "nickel/skills/notes.py"),
        _spec("folder", "Pastas conectadas: conexão, proposta de contexto ou de plano, trabalho e desfazer.", ("connected", "removed", "started", "proposed", "approved", "paused", "done", "undone", "error"), ("folder", "job", "title", "paths", "detail"), "nickel/core/workshop.py"),
        _spec("confirmation", "Ciclo de confirmação de ações sensíveis.", ("requested", "confirmed", "cancelled", "dropped"), ("id", "channel"), "nickel/core/agent.py"),
        _spec("tool", "Execução de ferramentas pelo agente.", ("start", "ok", "error"), ("arguments", "summary", "detail"), "nickel/core/agent.py"),
        _spec("llm", "Chamadas ao modelo de linguagem.", ("start", "done", "error"), ("step", "model", "backend", "requested_backend", "think", "duration_ms", "prompt_tokens", "completion_tokens", "tokens_per_second", "tool_calls", "stopped", "detail"), "nickel/core/agent.py"),
        _spec("turn", "Ciclo completo de um turno de conversa; `queued` = esperando outro turno terminar.", ("queued", "start", "done", "error"), ("channel", "workspace", "chat", "text", "chars", "duration_ms", "steps", "reply_chars", "detail"), "nickel/core/agent.py"),
        _spec("route", "Resolução da rota (workspace/skill) de um turno.", ("resolved",), ("command", "workspace", "switched", "reason"), "nickel/core/agent.py"),
        _spec("prompt", "Montagem do prompt enviado ao modelo.", ("built",), ("messages", "history", "tools", "system_chars", "est_tokens", "memories", "memories_total", "files"), "nickel/core/agent.py"),
        _spec("reasoning", "Raciocínio do modelo (parcial e final) e o início da resposta.", ("progress", "answering", "final"), ("step", "chars", "tokens_est", "headline", "tail", "content_chars", "text", "conclusion", "tools_mentioned"), "nickel/core/reasoning.py"),
        _spec("voice", "Estados do pipeline de voz.", ("listening", "transcribing", "thinking", "speaking", "idle", "error"), ("chars", "detail"), "nickel/channels/voice.py"),
        _spec("tts", "Fala (síntese e reprodução) de uma resposta: GUI, voz, botão Ouvir e nota de voz do WhatsApp; `skipped` = nota de voz pulada porque já havia uma fala.", ("start", "done", "error", "skipped"), ("source", "chars", "provider", "voice", "interrupted", "detail"), "nickel/services.py"),
        _spec("system", "Ciclo de vida e saúde do sistema.", ("startup", "shutdown", "health"), ("version", "llm", "workspace_count", "whatsapp", "google", "spotify", "obsidian", "voice"), "nickel/app.py"),
    ]
)

PHASE_LABELS: dict[str, str] = {
    "idle": "Ocioso",
    "routing": "Roteando",
    "prompting": "Montando prompt",
    "loading": "Ligando o modelo",
    "thinking": "Pensando",
    "answering": "Respondendo",
    "tool": "Executando ferramenta",
    "confirming": "Aguardando confirmação",
    "listening": "Ouvindo",
    "transcribing": "Transcrevendo",
    "speaking": "Falando",
    "error": "Erro",
}

PHASES: dict[tuple[str, str], str] = {
    ("turn", "start"): "routing",
    ("route", "resolved"): "prompting",
    ("prompt", "built"): "thinking",
    ("llm", "start"): "thinking",
    ("model", "starting"): "loading",
    ("model", "waking"): "loading",
    ("reasoning", "progress"): "thinking",
    ("reasoning", "answering"): "answering",
    ("tool", "start"): "tool",
    ("tool", "ok"): "thinking",
    ("tool", "error"): "thinking",
    ("confirmation", "requested"): "confirming",
    ("turn", "done"): "idle",
    ("turn", "error"): "error",
    ("llm", "error"): "error",
    ("voice", "listening"): "listening",
    ("voice", "transcribing"): "transcribing",
    ("voice", "speaking"): "speaking",
    ("voice", "idle"): "idle",
    # A UI só aplica estas três se a fase permite (monitor-core.js `ttsMayChangePhase`):
    # a fala roda em segundo plano e pode cruzar o turno seguinte.
    ("tts", "start"): "speaking",
    ("tts", "done"): "idle",
    ("tts", "error"): "error",
    # Reinício do servidor no meio de um turno: nenhum turn/done virá, então volta a "idle".
    ("system", "startup"): "idle",
}

TURN_FLOW: tuple[tuple[str, str], ...] = (
    ("turn", "start"),
    ("route", "resolved"),
    ("prompt", "built"),
    ("llm", "start"),
    ("reasoning", "final"),
    ("llm", "done"),
    ("tool", "start"),
    ("tool", "ok"),
    ("llm", "start"),
    ("reasoning", "answering"),
    ("llm", "done"),
    ("turn", "done"),
)


def phase_for(kind: str, status: str) -> str | None:
    """Fase da interface para o par (kind, status), ou None se não muda a fase."""
    return PHASES.get((kind, status))
