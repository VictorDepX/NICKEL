"""Loop do agente: histórico + tools nativas + confirmações."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nickel.core.files import fence
from nickel.core.library import paginate
from nickel.core.llama_runtime import LlamaError
from nickel.core.llm import LLMError, LLMReply
from nickel.core.persona import build_system_prompt, memory_block, now_stamp
from nickel.core.reasoning import ReasoningTracker
from nickel.core.routing import Router
from nickel.core.skills import ToolContext, ToolRegistry, ToolResult, validate_arguments
from nickel.core.stores import MAIN_CONVERSATION, PendingAction, StoredMessage
from nickel.core.tokens import estimate_tokens
from nickel.core.trace import current_run_id, new_run_id, run_scope
from nickel.core.workspaces import Resolution, Workspace

if TYPE_CHECKING:  # pragma: no cover
    from nickel.services import Services

log = logging.getLogger(__name__)

NO_IMAGE_TEXT = "(imagem sem legenda)"
NO_FILE_TEXT = "(arquivo sem pergunta)"
_FILE_DEFAULT = "Diga em poucas linhas o que é este arquivo e os pontos principais."
NO_VISION = (
    "Recebi a imagem, mas o modelo local está sem visão. Ligue com LLM_VISION=true no .env "
    "(e o arquivo mmproj em D:\\models) e reinicie o NICKEL."
)
TOOL_ROOM = 2500  # tokens reservados para o resultado de uma ferramenta ao decidir o que do histórico cabe
CLOUD_FILE_TOKENS = 24000  # teto do prompt com arquivos quando o modelo é de nuvem
QUESTION_KEPT = 300  # caracteres da pergunta guardados na auditoria, para o Monitor dizer o que foi pedido
IMAGE_MEMORY = 4  # mensagens: até aqui, "e a cor dela?" ainda enxerga a última imagem

_USAGE_KEYS = ("prompt_tokens", "completion_tokens", "tokens_per_second")

_YES = {
    "sim", "s", "confirmo", "confirma", "confirmado", "pode", "ok", "okay", "manda", "envia", "faz",
    "isso", "claro", "yes", "y", "positivo", "beleza", "blz", "bora", "certo", "fechado", "vai",
    "mandar", "enviar", "fazer", "ser",
}
_NO = {"nao", "n", "cancela", "cancelar", "cancelado", "deixa", "esquece", "no", "negativo", "para", "nem"}
_FILLER = {"pode", "por", "favor", "pfv", "pf", "e", "isso", "mesmo", "precisa", "agora", "ai", "la"}

# Marcador textual que versões antigas punham no histórico; o modelo aprendeu a imitá-lo sem chamar a tool.
# Singular ou plural, com ou sem `**` em volta. O fim é o último `]` da linha em que o marcador fecha
# (o resumo pode ter `]` dentro); sem `]`, vai até o fim do texto.
_FAKE_ACTION_MARKER = re.compile(
    r"[ \t]*\n?[ \t]*(?:\*\*)?\[\s*a[çc](?:[õo]es|[ãa]o)\s+executadas?\s*:"
    r"(?:(?:[^\]\n]*\n)*?[^\n]*\](?:\*\*)?|[\s\S]*\Z)",
    re.IGNORECASE,
)
_FAKE_ACTION_WARNING = "(Atenção: nenhuma ação foi executada.)"
_FAKE_ACTION_RETRY = (
    "Sistema: sua última resposta afirmou uma ação, mas nenhuma ferramenta foi chamada e nada foi executado. "
    "Se a ação é necessária, chame a ferramenta agora. Se não, responda sem afirmar que fez algo."
)

# Afirmação de ação concluída sem marcador (ex.: "Lembrete #2 criado: Alongar."). Padrão PT-BR estrito,
# oração a oração: substantivo de recurso + particípio em até 60 caracteres, ou o id `#N` do resumo de tool,
# ou a primeira pessoa no passado. Não contam: perguntas, orações com negação, futuro, condicional ou modal
# ("Nenhum lembrete foi criado.", "O lembrete será criado…", "Se o e-mail for enviado…") e orações cujos
# `#N` já apareceram, do mesmo tipo, em resumos de tools do histórico (recapitulação de ação real).
_RESOURCE = r"(?:lembretes?|mem[óo]rias?|prefer[êe]ncias?|notas?|eventos?|e-?mails?|mensage(?:m|ns)|compromissos?|tarefas?)"
_PARTICIPLE = r"(?:criad|salv|agendad|enviad|cancelad|apagad|removid|registrad|anotad|marcad)[oa]s?"
_CLAIM_RE = re.compile(
    rf"\b{_RESOURCE}\b(?:\s*#\d+|[^.!?\n]{{0,60}}?\b{_PARTICIPLE}\b)"
    r"|^(?:guardad|anotad|salv|agendad|criad|enviad|cancelad|registrad)[oa]s?[.!]*$"  # "Guardado: …", "Anotado."
    r"|\b(?:criei|salvei|guardei|agendei|enviei|cancelei|apaguei|removi|anotei|marquei|registrei)\b",
    re.IGNORECASE,
)
_NOT_DONE_RE = re.compile(
    r"\b(?:n[ãa]o|nunca|nenhum|nenhuma|ser|ser[áa]|ser[ãa]o|seria|seriam|vai|v[ãa]o|vou|pode|podem|posso|"
    r"quer|deseja|h[áa]|tem|for|fica|ficar[áa]|estar[áa]|se)\b",
    re.IGNORECASE,
)
_IDIOMS_RE = re.compile(r"\bpode deixar\b", re.IGNORECASE)  # "pode deixar" confirma, não é modal
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
# Orações: , ; : — (um "e"/"mas"/"porém" depois da vírgula fica no começo da oração seguinte).
_CLAUSE_SPLIT = re.compile(r"\s*[,;:—]\s*")
_ID_RE = re.compile(rf"(?:\b({_RESOURCE})\s*)?#(\d+)", re.IGNORECASE)
# Tools cujos resumos citam `#N` sem o substantivo (ex.: reminder_list: "#2 Café — …").
_TOOL_NOUN = {"reminder": "lembrete", "notes": "nota", "memory": "memoria", "email": "email", "calendar": "evento"}


def _noun_key(noun: str) -> str:
    """'Lembretes' → 'lembrete', 'Memória' → 'memoria', 'E-mails' → 'email', 'mensagens' → 'mensagem'."""
    key = unicodedata.normalize("NFKD", noun.lower())
    key = "".join(ch for ch in key if not unicodedata.combining(ch)).replace("-", "")
    if key.endswith("ns"):
        return key[:-2] + "m"
    return key[:-1] if key.endswith("s") else key


def _cited_ids(text: str, default: str | None = None) -> set[tuple[str | None, int]]:
    return {(_noun_key(noun) if noun else default, int(n)) for noun, n in _ID_RE.findall(text)}


def known_action_ids(history: list[StoredMessage]) -> set[tuple[str, int]]:
    """Pares (tipo, id) citados nos resumos das tools que rodaram de fato em turnos anteriores."""
    ids: set[tuple[str, int]] = set()
    for item in history:
        if item.role != "assistant":
            continue
        for attachment in item.attachments:
            if attachment.get("type") != "tools":
                continue
            for action in attachment.get("items") or []:
                default = _TOOL_NOUN.get(str(action.get("name") or "").split("_", 1)[0])
                cited = _cited_ids(str(action.get("summary") or ""), default)
                ids.update((noun, n) for noun, n in cited if noun)
    return ids


def _all_known(cited: set[tuple[str | None, int]], known: set[tuple[str, int]] | frozenset) -> bool:
    known_numbers = {n for _, n in known}
    return all((noun, n) in known if noun else n in known_numbers for noun, n in cited)


def claims_unexecuted_action(
    text: str, known_ids: set[tuple[str, int]] | frozenset[tuple[str, int]] = frozenset()
) -> bool:
    """Verdadeiro quando alguma oração afirma uma ação concluída (usado só quando nenhuma tool rodou)."""
    for sentence in _SENTENCE_SPLIT.split(text or ""):
        sentence = sentence.strip()
        if not sentence or sentence.endswith("?"):
            continue
        for clause in _CLAUSE_SPLIT.split(sentence):
            if not _CLAIM_RE.search(clause) or _NOT_DONE_RE.search(_IDIOMS_RE.sub(" ", clause)):
                continue
            cited = _cited_ids(clause)
            if cited and _all_known(cited, known_ids):
                continue
            return True
    return False


def strip_fake_action_marker(text: str) -> str:
    """Remove blocos `[ações executadas: …]`/`[ação executada: …]` (mesmo em várias linhas) do texto."""
    if not _FAKE_ACTION_MARKER.search(text):
        return text
    return _FAKE_ACTION_MARKER.sub("", text).strip()


# Pergunta sobre algo do usuário ("minha campanha") respondida com "não sei" ou "me dê mais detalhes" sem
# olhar as notas: modelos menores pulam a busca. Vale uma nova tentativa, com o pedido explícito.
_PERSONAL_RE = re.compile(r"\b(?:meus?|minhas?|nossos?|nossas?|anotei|escrevi|planejei|guardei)\b", re.IGNORECASE)
_LACKS_RE = re.compile(
    r"\bpreciso (?:de|que|saber)\b[^.!?\n]{0,40}\b(?:informaç|contexto|detalhe|forneça|qual|sobre)"
    r"|\bmais (?:informações|detalhes|contexto)\b"
    r"|\bn[ãa]o (?:tenho|possuo|encontrei|h[áa]|consta|achei)\b[^.!?\n]{0,40}\b(?:informaç|acesso|dados|registro|contexto|detalhe|nada)"
    r"|\bn[ãa]o (?:sei|est[áa] dispon[íi]vel)\b",
    re.IGNORECASE,
)
_SEARCH_FIRST = (
    "Sistema: isso pode estar nas notas do usuário. Chame notes_search com as palavras do assunto e responda "
    "com o que vier. Se nada servir, diga que não achou nas notas."
)


def should_search_notes(question: str, answer: str) -> bool:
    return bool(_PERSONAL_RE.search(question) and _LACKS_RE.search(answer))


def classify_confirmation(text: str) -> str | None:
    """Devolve 'yes', 'no' ou None (mensagem não é uma confirmação)."""
    normalized = unicodedata.normalize("NFKD", text.lower())
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    tokens = re.findall(r"[a-z]+", normalized)
    if not tokens or len(tokens) > 5:
        return None
    token_set = set(tokens)
    if token_set & _NO and token_set <= (_NO | _FILLER):
        return "no"
    if token_set <= _YES | _FILLER and token_set & _YES:
        return "yes"
    return None


@dataclass
class Turn:
    channel: str
    text: str
    llm_text: str | None = None
    images: list[str] = field(default_factory=list)  # base64, só do turno atual
    attachments: list[dict[str, Any]] = field(default_factory=list)
    last_audio_path: Path | None = None
    think: bool | None = None  # sobrescreve `think` nas opções do LLM quando definido
    chat: str | None = None  # conversa avulsa da GUI; None = a contínua da área ativa
    workspace: str | None = None  # escolhido pelo usuário para este pedido; None = o NICKEL escolhe
    replaces: int | None = None  # mensagem do usuário refeita: ela e as seguintes saem do histórico
    replaces_in: str | None = None  # conversa dela; refazer pode mandar a pergunta para outro workspace
    on_text: Callable[[str, str], None] | None = None  # ("delta", texto) | ("reset", ""): a resposta ao vivo


def stable_window(recent: list[Any], total: int, limit: int) -> list[Any]:
    """Corta o histórico em degraus em vez de deslizar 1 mensagem por turno.

    Com janela deslizante, o início do histórico muda a cada turno e o llama-server relê
    tudo depois do system prompt. Com degraus de `limit // 2` (par, para começar no usuário),
    o prefixo fica igual por vários turnos e o cache de prompt é reaproveitado.
    O tamanho fica entre `limit - step` e `limit`.
    """
    if total <= limit or limit < 4:
        return recent
    step = max(2, (limit // 2) // 2 * 2)
    start = -(-(total - limit) // step) * step  # arredonda para cima
    first = total - len(recent)
    return recent[max(0, start - first):]


def trim_history(past: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Tira as mensagens mais antigas até o histórico caber em `limit` tokens. Começa sempre numa fala do usuário,
    para nunca separar uma chamada de ferramenta do resultado dela."""
    sizes = [estimate_tokens(m.get("content") or "") + (60 if m.get("tool_calls") else 0) for m in past]
    total = sum(sizes)
    start = 0
    while start < len(past) and total > limit:
        total -= sizes[start]
        start += 1
        while start < len(past) and past[start].get("role") != "user":
            total -= sizes[start]
            start += 1
    return past[start:]


def shorten_results(messages: list[dict[str, Any]], limit: int) -> None:
    """Encurta os resultados de ferramenta mais antigos deste turno quando o contexto enche (leituras em sequência)."""
    total = sum(estimate_tokens(m.get("content") or "") for m in messages)
    results = [m for m in messages if m.get("role") == "tool"]
    for message in results[:-1]:
        if total <= limit:
            return
        content = message.get("content") or ""
        if len(content) <= 400:
            continue
        message["content"] = content[:300] + "…(encurtado para caber; chame a ferramenta de novo se precisar)"
        total += estimate_tokens(message["content"]) - estimate_tokens(content)


def history_transcript(past: list[dict[str, Any]], current_text: str) -> str:
    """Histórico em texto corrido + mensagem atual; ações passadas viram linhas com o resultado real."""
    lines: list[str] = []
    for message in past:
        role = message.get("role")
        if role == "tool":
            lines.append(f"[resultado de {message.get('tool_name', 'ferramenta')}: {message.get('content', '')}]")
        elif role == "assistant" and message.get("tool_calls"):
            for call in message["tool_calls"]:
                fn = call.get("function", {})
                args = json.dumps(fn.get("arguments") or {}, ensure_ascii=False)
                lines.append(f"[NICKEL executou {fn.get('name', '')} {args} (id {call.get('id', '')})]")
        elif message.get("content"):
            speaker = "Usuário" if role == "user" else "NICKEL"
            lines.append(f"{speaker}: {message['content']}")
    return "Conversa anterior (só contexto):\n" + "\n".join(lines) + "\n\nMensagem atual:\n" + current_text


@dataclass
class AgentReply:
    text: str
    pending_action_id: str | None = None
    links: list[str] = field(default_factory=list)
    tools: list[dict[str, Any]] = field(default_factory=list)
    stopped: bool = False
    failed: bool = False  # o modelo não ligou ou não respondeu; `text` diz o motivo
    workspace: Workspace | None = None  # quem respondeu; None em comandos e avisos
    switched: bool = False  # não é o mesmo da resposta anterior


STOPPED = "(interrompido)"


class Stopped(Exception):
    """O usuário mandou parar enquanto o NICKEL esperava o modelo."""


@dataclass
class _TurnStats:
    """Contadores de um turno, preenchidos pelo laço e lidos ao fechar o turno."""

    steps: int = 0
    error: str | None = None


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


class Agent:
    def __init__(self, services: "Services", registry: ToolRegistry) -> None:
        self.services = services
        self.registry = registry
        self.router = Router(services)
        self._lock = asyncio.Lock()
        self._stops: dict[str, asyncio.Event] = {}  # run_id → pedido de parar
        self._chats: dict[str, str | None] = {}  # run_id → conversa avulsa do turno
        self._instructions: tuple[str, list[dict[str, Any]], bool] | None = None  # as do último turno local
        self._keeping: asyncio.Task | None = None
        self._saving = False

    # ---------------------------------------------------------------- entrada
    @property
    def busy(self) -> bool:
        """Há um turno em andamento? Guardar as instruções em disco não conta: desligar o modelo espera por isso."""
        return self._lock.locked() and not self._saving

    async def handle(self, turn: Turn) -> AgentReply:
        run_id = current_run_id.get() or new_run_id()
        self._stops[run_id] = asyncio.Event()
        self._chats[run_id] = turn.chat
        try:
            return await self._queue(turn, run_id)
        finally:
            del self._stops[run_id], self._chats[run_id]
            if self._instructions is not None and (self._keeping is None or self._keeping.done()):
                self._keeping = asyncio.create_task(self._keep_instructions())

    async def _keep_instructions(self) -> None:
        """Guarda em disco as instruções que o modelo acabou de ler. Fora do turno: a resposta não espera por isto."""
        async with self._lock:
            kept, self._instructions = self._instructions, None
            if kept is None:
                return
            self._saving = True
            try:
                await self.services.llama.keep(*kept)
            except Exception:
                log.exception("falha ao guardar as instruções em disco")
            finally:
                self._saving = False

    def stop(self, run_id: str | None = None) -> bool:
        """Interrompe o turno `run_id` (ou todos). O texto já escrito vira a resposta."""
        events = [self._stops[run_id]] if run_id in self._stops else list(self._stops.values()) if run_id is None else []
        for event in events:
            event.set()
        return bool(events)

    async def close_temporary(self, chat: str) -> None:
        """Para o que ela estiver fazendo e apaga tudo dela: mensagens, anexos, ações pendentes e auditoria."""
        for run_id in [run_id for run_id, owner in self._chats.items() if owner == chat]:
            self.stop(run_id)
        while chat in self._chats.values():  # o turno parado ainda grava os últimos eventos
            await asyncio.sleep(0.05)
        for message in self.services.conversations.recent(1000, chat):
            for item in message.attachments:
                if item.get("type") == "image" and item.get("path"):
                    Path(item["path"]).unlink(missing_ok=True)
                elif item.get("type") == "file" and self.services.files is not None:
                    self.services.files.remove(item["id"])
        self.services.conversations.delete(chat)

    async def call_tool(self, name: str, arguments: dict[str, Any], *, channel: str) -> ToolResult:
        """Executa uma ferramenta pedida de fora (MCP), sem o modelo. Aparece no Monitor como uma execução."""
        tool = self.registry.get(name)
        if tool is None or not tool.is_available(self.services):
            return ToolResult.fail(f"{name} não está disponível agora.")
        arguments, errors = validate_arguments(tool.parameters, arguments)
        if errors:
            return ToolResult.fail("Argumentos inválidos: " + "; ".join(errors))
        results: list[ToolResult] = []

        async def body(_stats: _TurnStats) -> AgentReply:
            ctx = self._context(channel, str(arguments.get("content") or ""), workspace=self._outside_workspace())
            results.append(await self._run_tool(name, ctx, arguments))
            return AgentReply(text=results[0].summary)

        await self._traced(channel, "", body)
        return results[0]

    def _outside_workspace(self) -> Workspace:
        """Para chamadas de fora da conversa (MCP): o que o NICKEL escolheu para outro pedido não vale para elas."""
        manager = self.services.workspaces
        return manager.default if manager.auto_route else manager.active()

    # ---------------------------------------------------------------- trabalho nas pastas
    async def work(self, name: str, text: str, body: Callable[[str], Awaitable[AgentReply]]) -> AgentReply:
        """Uma tarefa longa fora do chat, com execução própria no Monitor. `body` recebe o `run_id`, que `stop` interrompe.

        A vez do modelo é tomada a cada chamada (`complete`), e não na tarefa toda: uma mensagem no chat entra no meio.
        """
        run_id = new_run_id()
        self._stops[run_id] = asyncio.Event()
        self._chats[run_id] = None
        try:
            with run_scope(run_id):
                return await self._traced(name, text, lambda _stats: body(run_id))
        finally:
            del self._stops[run_id], self._chats[run_id]

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        step: int = 0,
        max_tokens: int | None = None,
        on_delta: Callable[[str, str], None] | None = None,
    ) -> LLMReply:
        """Uma chamada ao modelo local, na fila com os turnos. Levanta `Stopped`, `LlamaError` ou `LLMError`."""
        settings, audit, llm = self.services.settings, self.services.audit, self.services.llm
        options: dict[str, Any] = {"think": False, "temperature": 0.2}
        if max_tokens:
            options["max_tokens"] = max_tokens
        extra: dict[str, Any] = {"options": options}
        if on_delta is not None and getattr(llm, "supports_stream", False) and settings.llm_stream:
            extra["on_delta"] = on_delta
        async with self._lock:
            await self._unless_stopped(self._prepare_model())
            audit.record("llm", settings.llm_model, "start", {"step": step, "model": settings.llm_model, "backend": "local", "think": False})
            started = time.monotonic()
            for attempt in (1, 2):
                try:
                    reply = await self._unless_stopped(llm.chat(messages, tools, **extra))
                    break
                except Stopped:
                    audit.record("llm", settings.llm_model, "done", {"step": step, "stopped": True}, duration_ms=_elapsed_ms(started))
                    raise
                except LLMError as exc:
                    audit.record("llm", settings.llm_model, "error", {"step": step, "detail": str(exc)}, duration_ms=_elapsed_ms(started))
                    if attempt == 2 or self.services.llama is None or not await self._unless_stopped(self.services.llama.recover()):
                        raise
            done: dict[str, Any] = {"step": step} | {key: reply.usage[key] for key in _USAGE_KEYS if key in reply.usage}
            done["tool_calls"] = [item.name for item in reply.tool_calls]
            audit.record("llm", settings.llm_model, "done", done, duration_ms=_elapsed_ms(started))
            return reply

    async def _unless_stopped(self, work: Awaitable[Any]) -> Any:
        """Espera `work`, ou levanta `Stopped` se o usuário mandar parar antes."""
        event = self._stops.get(current_run_id.get() or "")
        if event is None:
            return await work
        task = asyncio.ensure_future(work)
        stop = asyncio.ensure_future(event.wait())
        try:
            await asyncio.wait({task, stop}, return_when=asyncio.FIRST_COMPLETED)
            if task.done():
                return task.result()
            raise Stopped
        finally:
            stop.cancel()
            if not task.done():  # também quando o próprio turno é cancelado
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def _queue(self, turn: Turn, run_id: str) -> AgentReply:
        with run_scope(run_id):
            if self.busy:  # um modelo só: os turnos rodam um por vez, e a GUI mostra "na fila"
                self.services.audit.record("turn", turn.channel, "queued", {"channel": turn.channel})
            async with self._lock:
                return await self._traced(turn.channel, turn.text, lambda stats: self._handle(turn, stats), turn.chat)

    async def confirm(self, action_id: str, channel: str = "ui") -> AgentReply:
        async with self._lock:
            return await self._traced(channel, "", lambda stats: self._confirm(action_id, channel), self._chat_of(action_id))

    async def cancel(self, action_id: str, channel: str = "ui") -> AgentReply:
        async with self._lock:
            return await self._traced(channel, "", lambda stats: self._cancel(action_id, channel), self._chat_of(action_id))

    def _chat_of(self, action_id: str) -> str | None:
        pending = self.services.pending.get(action_id)
        return pending.conversation if pending and pending.conversation != MAIN_CONVERSATION else None

    async def _handle(self, turn: Turn, stats: _TurnStats) -> AgentReply:
        route = await self._route(turn)
        workspace = route.workspace
        self.services.audit.record(
            "route",
            workspace.id,
            "resolved",
            {"command": route.command, "workspace": workspace.id, "switched": route.switched, "reason": route.reason},
        )
        if route.command_only:
            if route.switched:
                self._drop_pending(channel=turn.channel)
            return AgentReply(text=self._command_text(route, turn.channel))
        if route.command == "switch":
            llm_text = route.text if turn.llm_text in (None, turn.text) else turn.llm_text
            turn = replace(turn, text=route.text, llm_text=None if turn.llm_text is None else llm_text)
        if route.switched:
            self._drop_pending(channel=turn.channel)

        store = self.services.conversations
        conversation = turn.chat or workspace.conversation
        if turn.replaces is not None:
            store.hide_from(turn.replaces, turn.replaces_in or conversation)
        limit = workspace.history or self.services.settings.agent_history_messages
        history = stable_window(store.recent(limit, conversation), store.count(conversation), limit)
        if turn.chat and not store.count(conversation) and not (store.get(turn.chat) or {}).get("fixed"):
            store.file(turn.chat, workspace.id)  # o primeiro pedido diz onde a conversa fica arquivada
        store.add(
            "user",
            turn.llm_text or turn.text,
            channel=turn.channel,
            attachments=turn.attachments,
            conversation=conversation,
            workspace=workspace.id,
        )

        pending = self.services.pending.current(turn.chat or MAIN_CONVERSATION)
        if pending:
            decision = classify_confirmation(turn.text)
            if decision == "yes":
                reply = await self._execute_pending(pending, turn.channel, workspace)
                return self._finish(reply, turn.channel, workspace, turn.chat)
            if decision == "no":
                self.services.pending.resolve(pending.id, "cancelled")
                self.services.audit.record("confirmation", pending.tool, "cancelled", {"id": pending.id})
                return self._finish(AgentReply(text="Cancelado."), turn.channel, workspace, turn.chat)
            # Mensagem nova não é consentimento: a ação pendente cai.
            self.services.pending.resolve(pending.id, "dropped")
            self.services.audit.record("confirmation", pending.tool, "dropped", {"id": pending.id})

        reply = await self._run_llm(turn, history, workspace, stats)
        reply.switched = route.switched
        return self._finish(reply, turn.channel, workspace, turn.chat)

    async def _route(self, turn: Turn) -> Resolution:
        """Workspace deste pedido: o que o usuário escolheu ou, sem escolha, o do assunto."""
        manager = self.services.workspaces
        manager.refresh()
        previous = self._place(turn.chat, turn.channel)
        picked = manager.get(turn.workspace) if turn.workspace else None
        if picked is not None:
            route = Resolution(picked, turn.text, reason="chosen")
        elif turn.chat is None:
            route = manager.resolve(turn.text, turn.channel)
            if route.command:
                return route
        else:
            route = Resolution(previous, turn.text, reason="chosen" if self._fixed(turn.chat) else "active")
        if picked is None and manager.auto_route and not self._fixed(turn.chat) and not self._answers_pending(turn):
            fresh = turn.chat is not None and not self.services.conversations.count(turn.chat)
            current = manager.ongoing(turn.channel) if turn.chat is None else None if fresh else previous
            choice = await self.router.pick(turn.text, current)
            route = Resolution(choice.workspace, turn.text, reason=choice.reason)
        route.switched = route.workspace.id != previous.id
        if turn.chat is None:  # também sem troca: marca que a conversa continua viva
            by_user = None if route.reason in {"active", "kept"} or not route.switched else picked is not None
            manager.activate(route.workspace.id, turn.channel, chosen=by_user)
        return route

    def _fixed(self, chat: str | None) -> bool:
        return bool(chat and (self.services.conversations.get(chat) or {}).get("fixed"))

    def _answers_pending(self, turn: Turn) -> bool:
        """Um "sim" para a ação pendente não é um assunto novo."""
        return bool(self.services.pending.current(turn.chat or MAIN_CONVERSATION)) and classify_confirmation(turn.text) is not None

    def _place(self, chat: str | None, channel: str) -> Workspace:
        """Workspace em uso: o da última mensagem da conversa avulsa ou, na contínua, o ativo do canal."""
        manager, store = self.services.workspaces, self.services.conversations
        if chat is None:
            return manager.active(channel)
        row = store.get(chat) or {}
        last = store.recent(1, chat)
        used = last[0].workspace if last and not row.get("fixed") else None
        return manager.get(used or "") or manager.get(row.get("workspace") or "") or manager.default

    def _pending_place(self, pending: PendingAction) -> tuple[Workspace, str | None]:
        """Área e conversa avulsa (se houver) em que a ação foi pedida."""
        chat = None if pending.conversation == MAIN_CONVERSATION else pending.conversation
        return self._place(chat, pending.channel), chat

    async def _confirm(self, action_id: str, channel: str) -> AgentReply:
        pending = self.services.pending.get(action_id)
        if not pending or pending.status != "pending":
            return AgentReply(text="Essa ação não está mais pendente.")
        workspace, chat = self._pending_place(pending)
        reply = await self._execute_pending(pending, channel, workspace)
        return self._finish(reply, channel, workspace, chat)

    async def _cancel(self, action_id: str, channel: str) -> AgentReply:
        pending = self.services.pending.get(action_id)
        if not pending or pending.status != "pending":
            return AgentReply(text="Essa ação não está mais pendente.")
        self.services.pending.resolve(action_id, "cancelled")
        self.services.audit.record("confirmation", pending.tool, "cancelled", {"id": action_id})
        return self._finish(AgentReply(text=f"Cancelado: {pending.summary}."), channel, *self._pending_place(pending))

    # ---------------------------------------------------------------- internos
    async def _traced(
        self, channel: str, text: str, body: Callable[[_TurnStats], Awaitable[AgentReply]], chat: str | None = None
    ) -> AgentReply:
        """Roda um turno num `run_scope` (reaproveita o do chamador, se houver), entre `turn/start` e `turn/done` (ou `turn/error`)."""
        audit = self.services.audit
        stats = _TurnStats()
        with run_scope(current_run_id.get() or new_run_id()):
            started = time.monotonic()
            audit.record(
                "turn",
                channel,
                "start",
                {"channel": channel, "workspace": self._place(chat, channel).id, "chars": len(text)}
                | ({"text": text[:QUESTION_KEPT]} if text else {})
                | ({"chat": chat} if chat else {}),
            )
            try:
                reply = await body(stats)
            except asyncio.CancelledError:  # turno cancelado: fecha a fase na UI e propaga
                audit.record("turn", channel, "error", {"detail": "cancelado"}, duration_ms=_elapsed_ms(started))
                raise
            except Exception as exc:
                audit.record("turn", channel, "error", {"detail": str(exc)}, duration_ms=_elapsed_ms(started))
                raise
            elapsed = _elapsed_ms(started)
            if stats.error is not None:
                audit.record("turn", channel, "error", {"detail": stats.error}, duration_ms=elapsed)
            else:
                audit.record(
                    "turn",
                    channel,
                    "done",
                    {"duration_ms": elapsed, "steps": stats.steps, "reply_chars": len(reply.text)},
                    duration_ms=elapsed,
                )
            return reply

    def _command_text(self, route: Resolution, channel: str) -> str:
        manager = self.services.workspaces
        if route.command == "list":
            return manager.describe(channel)
        if route.command == "unknown":
            return f"Não existe o workspace '{route.target}'.\n{manager.describe(channel)}"
        description = f" {route.workspace.description}" if route.workspace.description else ""
        return f"Workspace ativo: {route.workspace.name}.{description}"

    def _drop_pending(self, *, channel: str) -> None:
        pending = self.services.pending.current()
        if pending:
            self.services.pending.resolve(pending.id, "dropped")
            self.services.audit.record("confirmation", pending.tool, "dropped", {"id": pending.id, "channel": channel})

    def _finish(self, reply: AgentReply, channel: str, workspace: Workspace, chat: str | None = None) -> AgentReply:
        attachments: list[dict[str, Any]] = []
        if reply.tools:
            attachments.append({"type": "tools", "items": reply.tools})
        if reply.pending_action_id:
            attachments.append({"type": "pending", "id": reply.pending_action_id})
        self.services.conversations.add(
            "assistant",
            reply.text,
            channel=channel,
            attachments=attachments,
            conversation=chat or workspace.conversation,
            workspace=workspace.id,
        )
        reply.workspace = workspace
        return reply

    def _context(
        self,
        channel: str,
        user_text: str,
        audio: Path | None = None,
        workspace: Workspace | None = None,
        chat: str | None = None,
    ) -> ToolContext:
        return ToolContext(
            channel=channel,
            user_text=user_text,
            services=self.services,
            last_audio_path=audio,
            workspace=workspace,
            chat=chat,
        )

    async def _run_tool(self, name: str, ctx: ToolContext, arguments: dict[str, Any]) -> ToolResult:
        tool = self.registry.get(name)
        if tool is None:
            return ToolResult.fail(f"Tool desconhecida: {name}")
        self.services.audit.record("tool", name, "start", {"arguments": arguments})
        started = time.monotonic()
        try:
            result = await tool.handler(ctx, arguments)
        except Exception as exc:  # a falha da tool vira resultado, não derruba o turno
            log.exception("Tool %s falhou", name)
            result = ToolResult.fail(f"{name} falhou: {exc}")
        self.services.audit.record(
            "tool",
            name,
            "ok" if result.ok else "error",
            {"arguments": arguments, "summary": result.summary},
            duration_ms=_elapsed_ms(started),
        )
        return result

    async def _execute_pending(self, pending: PendingAction, channel: str, workspace: Workspace) -> AgentReply:
        ctx = self._context(channel, "", workspace=workspace, chat=self._pending_place(pending)[1])
        result = await self._run_tool(pending.tool, ctx, pending.arguments)
        self.services.pending.resolve(pending.id, "confirmed" if result.ok else "failed", result.data)
        self.services.audit.record("confirmation", pending.tool, "confirmed", {"id": pending.id})
        return AgentReply(
            text=result.summary,
            links=ctx.links,
            tools=[
                {
                    "name": pending.tool,
                    "ok": result.ok,
                    "summary": result.summary,
                    "arguments": pending.arguments,
                    "id": f"pending-{pending.id}",
                }
            ],
        )

    async def _memories_for(self, items: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
        if not items or self.services.library is None:
            return items
        chosen = await self.services.library.relevant_memories(items, text)
        if len(chosen) < len(items):
            self.services.memory.touch([item["key"] for item in chosen])
        return chosen

    async def _current_files(self, turn: Turn) -> str:
        """Texto dos arquivos desta mensagem."""
        files = self.services.files
        if files is None:
            return ""
        budget = files.inline_limit()
        blocks: list[str] = []
        question = turn.llm_text or turn.text
        for item in turn.attachments:
            if item.get("type") != "file":
                continue
            block, tokens = files.block(item["id"], item["name"], budget)
            row = files.get(item["id"])
            if row and row["tokens"] > budget and question != NO_FILE_TEXT:
                block = f"{block}\n{await files.passages(item['id'], question)}".rstrip()
            elif row and row["tokens"] > budget:
                opening = paginate(files.text(item["id"]) or "", 1).text
                block = f"{block}\nComeço do arquivo:\n{fence(opening)}"
            budget = max(0, budget - tokens)
            blocks.append(block)
        return "\n\n".join(blocks)

    def _file_blocks(self, history: list[StoredMessage], budget: int) -> dict[tuple[int, str], str]:
        """Conteúdo dos arquivos do histórico, do mais recente para o mais antigo, enquanto couber."""
        files = self.services.files
        blocks: dict[tuple[int, str], str] = {}
        if files is None:
            return blocks
        for message in reversed(history):
            for item in message.attachments:
                if item.get("type") == "file" and item.get("id"):
                    block, tokens = files.block(item["id"], str(item.get("name") or ""), budget)
                    budget = max(0, budget - tokens)
                    blocks[(message.id, item["id"])] = block
        return blocks

    def _context_limit(self, tools: list[dict[str, Any]], options: dict[str, Any]) -> int:
        """Tokens que as mensagens podem ocupar no modelo local, já descontadas a resposta e as ferramentas."""
        settings = self.services.settings
        answer = options.get("max_tokens") or settings.llm_max_tokens
        schemas = estimate_tokens(json.dumps(tools, ensure_ascii=False)) if tools else 0
        return max(2000, int(settings.llm_num_ctx * 0.93) - answer - schemas)  # folga para o erro da estimativa

    def _history_messages(
        self, history: list[StoredMessage], files: dict[tuple[int, str], str] | None = None
    ) -> list[dict[str, Any]]:
        """Histórico para o LLM; ações passadas voltam como tool calls reais, nunca como texto."""
        messages: list[dict[str, Any]] = []
        for item in history:
            if item.role not in {"user", "assistant"}:
                continue
            content = item.content
            actions: list[dict[str, Any]] = []
            for attachment in item.attachments:
                if attachment.get("type") == "image":
                    content = f"[imagem enviada] {content}".strip()
                elif attachment.get("type") == "file":
                    block = (files or {}).get((item.id, attachment.get("id")), f"[arquivo anexado: {attachment.get('name')}]")
                    content = f"{block}\n\n{_FILE_DEFAULT if content == NO_FILE_TEXT else content}"
                elif attachment.get("type") == "tools":
                    actions.extend(attachment.get("items") or [])
            if item.role == "assistant":
                content = strip_fake_action_marker(content)
                if actions:
                    messages.extend(self._replayed_actions(item.id, actions))
            messages.append({"role": item.role, "content": content})
        return messages

    @staticmethod
    def _recent_image(history: list[StoredMessage]) -> tuple[int, str] | None:
        """(posição no histórico, base64) da última imagem enviada nas `IMAGE_MEMORY` mensagens finais."""
        for index in range(len(history) - 1, max(-1, len(history) - 1 - IMAGE_MEMORY), -1):
            for attachment in history[index].attachments:
                if attachment.get("type") != "image" or not attachment.get("path"):
                    continue
                try:
                    return index, base64.b64encode(Path(attachment["path"]).read_bytes()).decode()
                except OSError:  # a mídia expira depois de 30 dias
                    return None
        return None

    async def _prepare_model(self, *, vision: bool = False) -> str:
        """Liga o llama-server se preciso. Devolve o estado (`ready`/`sleeping`); levanta LlamaError."""
        return await self.services.llama.ensure(vision=vision) if self.services.llama is not None else "ready"

    @staticmethod
    def _replayed_actions(message_id: int, actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Mesma forma que `_run_llm` monta dentro do turno: assistant com `tool_calls` e um `tool` por ação."""
        calls: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        for index, action in enumerate(actions):
            name = action.get("name", "")
            arguments = action.get("arguments")
            call_id = action.get("id") or f"hist-{message_id}-{index}"
            calls.append(
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": arguments if isinstance(arguments, dict) else {}},
                }
            )
            prefix = "ok: " if action.get("ok") else "erro: "
            results.append(
                {"role": "tool", "tool_call_id": call_id, "tool_name": name, "content": prefix + action.get("summary", "")}
            )
        return [{"role": "assistant", "content": "", "tool_calls": calls}, *results]

    async def _run_llm(
        self, turn: Turn, history: list[StoredMessage], workspace: Workspace, stats: _TurnStats
    ) -> AgentReply:
        settings = self.services.settings
        system = build_system_prompt(channel=turn.channel, timezone=settings.timezone, workspace=workspace)
        user_text = turn.llm_text or turn.text
        temporary = self.services.conversations.is_temporary(turn.chat)
        memories = [] if temporary else self.services.memory.all()
        chosen = await self._memories_for(memories, user_text)
        attached = await self._current_files(turn)
        content = f"{now_stamp(settings.timezone)}\n{memory_block(chosen)}"
        if attached:
            asked = _FILE_DEFAULT if user_text == NO_FILE_TEXT else user_text
            content += f"{attached}\n\n{asked}"
        else:
            content += user_text
        current: dict[str, Any] = {"role": "user", "content": content}
        if turn.images:
            current["images"] = turn.images
        llm = self.services.llm_for(workspace)
        cloud = self.services.llm_cloud is not None and llm is self.services.llm_cloud
        waking = False
        if not cloud:
            try:
                waking = await self._unless_stopped(self._prepare_model(vision=bool(turn.images))) == "sleeping"
            except Stopped:
                return AgentReply(text=STOPPED, stopped=True)
            except LlamaError as exc:
                stats.error = str(exc)
                return AgentReply(text=f"Não consegui ligar o modelo local ({exc}).", failed=True)
        # Só o gerenciador sabe se o llama-server subiu com o mmproj; sem ele, o provedor decide.
        vision = True if cloud or self.services.llama is None else self.services.llama.vision
        if turn.images and vision is False:
            return AgentReply(text=NO_VISION)
        options = workspace.llm_options()
        if turn.think is not None:
            options["think"] = turn.think
        tools = self.registry.schemas(self.services, workspace, cloud=cloud)
        limit = 0 if cloud else self._context_limit(tools, options)
        spent = estimate_tokens(system) + estimate_tokens(content)
        room = (limit or CLOUD_FILE_TOKENS) - spent - TOOL_ROOM
        room -= sum(estimate_tokens(item.content) for item in history)
        past = self._history_messages(history, self._file_blocks(history, max(0, room)))
        if not turn.images and vision and (recent := self._recent_image(history)):
            index, image = recent
            position = len(self._history_messages(history[:index]))  # ações repostas ocupam mais de uma mensagem
            past[position] = {**past[position], "images": [image]}
        if limit:
            past = trim_history(past, limit - spent)
        # O mesmo valor que os clientes mandam ao servidor (`options.get("think", settings.llm_think)`).
        think = options.get("think", settings.llm_think)
        if think and past:
            # Com o histórico em turnos, o Gemma 4 imita as respostas antigas (que chegam sem
            # pensamento) e deixa de pensar; como transcrição na mensagem atual, ele pensa.
            images = [*(image for message in past for image in message.get("images", [])), *turn.images]
            current = {**current, "content": history_transcript(past, current["content"])}
            if images:
                current["images"] = images
            past = []
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}, *past, current]
        tool_names = [t.get("function", {}).get("name", "") for t in tools or []]
        self.services.audit.record(
            "prompt",
            workspace.id,
            "built",
            {
                "messages": len(messages),
                "history": len(past),
                "tools": len(tool_names),
                "system_chars": len(system),
                "est_tokens": sum(estimate_tokens(m.get("content") or "") for m in messages),
                "memories": [item["key"] for item in chosen],
                "memories_total": len(memories),
                "files": [item["name"] for item in turn.attachments if item.get("type") == "file"],
            },
        )
        ctx = self._context(turn.channel, turn.text, turn.last_audio_path, workspace, turn.chat)
        executed: list[dict[str, Any]] = []
        model = (settings.llm_cloud_model or settings.llm_model) if cloud else settings.llm_model
        backend = "cloud" if cloud else "local"
        stream = bool(getattr(llm, "supports_stream", False) and settings.llm_stream)
        extra: dict[str, Any] = {"options": options} if options else {}
        known_ids = known_action_ids(history)
        retried = False
        recovered = False

        for step in range(settings.agent_max_steps):
            stats.steps = step + 1
            self.services.audit.record(
                "llm",
                model,
                "start",
                {
                    "step": step,
                    "model": model,
                    "backend": backend,
                    "requested_backend": workspace.backend,
                    "think": think,
                },
            )
            if waking:  # depois de llm/start, para a fase ficar em "Ligando o modelo" até o primeiro token
                self.services.audit.record("model", model, "waking", {})
                waking = False
            if limit:
                shorten_results(messages, limit)
            tracker = ReasoningTracker(self.services.audit, step=step, tool_names=tool_names) if stream else None
            written: list[str] = []
            if turn.on_text is not None:
                turn.on_text("reset", "")  # o texto de um passo anterior não faz parte da resposta final

            def on_delta(kind: str, text: str) -> None:
                tracker.feed(kind, text)
                if kind == "content" and text:
                    written.append(text)
                    if turn.on_text is not None:
                        turn.on_text("delta", text)

            call_extra = {**extra, "on_delta": on_delta} if tracker is not None else extra
            while True:  # repete só quando o modelo caiu e foi religado
                started = time.monotonic()
                try:
                    try:
                        if step == 0 and not cloud and self.services.llama is not None:
                            await self._unless_stopped(self.services.llama.recall(system, tools, bool(think)))
                        reply = await self._unless_stopped(llm.chat(messages, tools, **call_extra))
                        if step == 0 and not cloud and self.services.llama is not None:
                            self._instructions = (system, tools, bool(think))
                    finally:  # o raciocínio parcial fecha também quando a chamada falha
                        if tracker is not None:
                            tracker.finish()
                except Stopped:
                    self.services.audit.record("llm", model, "done", {"step": step, "stopped": True}, duration_ms=_elapsed_ms(started))
                    text = strip_fake_action_marker("".join(written)).strip()
                    return AgentReply(text=f"{text}\n\n{STOPPED}" if text else STOPPED, tools=executed, links=ctx.links, stopped=True)
                except LLMError as exc:
                    self.services.audit.record(
                        "llm", model, "error", {"step": step, "detail": str(exc)}, duration_ms=_elapsed_ms(started)
                    )
                    if not cloud and not recovered and self.services.llama is not None:
                        recovered = True  # uma vez por turno: se a placa cair de novo, o usuário precisa saber
                        try:
                            again = await self._unless_stopped(self.services.llama.recover())
                        except Stopped:
                            return AgentReply(text=STOPPED, tools=executed, links=ctx.links, stopped=True)
                        if again:
                            written.clear()
                            if turn.on_text is not None:
                                turn.on_text("reset", "")
                            if tracker is not None:
                                tracker = ReasoningTracker(self.services.audit, step=step, tool_names=tool_names)
                            continue
                    stats.error = str(exc)
                    return AgentReply(text=f"O modelo local não respondeu ({exc}).", tools=executed, links=ctx.links, failed=True)
                except Exception as exc:  # erro inesperado: fecha o llm/start antes de propagar
                    self.services.audit.record(
                        "llm", model, "error", {"step": step, "detail": str(exc)}, duration_ms=_elapsed_ms(started)
                    )
                    raise
                break
            elapsed = _elapsed_ms(started)
            done: dict[str, Any] = {"step": step, "duration_ms": elapsed}
            done.update({key: reply.usage[key] for key in _USAGE_KEYS if key in reply.usage})
            done["tool_calls"] = [c.name for c in reply.tool_calls]
            self.services.audit.record("llm", model, "done", done, duration_ms=elapsed)

            if not reply.tool_calls:
                fallback = "Feito." if executed else "Sem resposta do modelo."
                text = reply.content or fallback
                cleaned = strip_fake_action_marker(text)
                faked = not executed and (cleaned != text or claims_unexecuted_action(cleaned, known_ids))
                if faked and not retried and step + 1 < settings.agent_max_steps:
                    # Uma nova tentativa por turno; o pedido não vai para o histórico gravado.
                    retried = True
                    self.services.audit.record(
                        "tool",
                        "<fake>",
                        "error",
                        {"detail": "modelo afirmou ação sem chamar a ferramenta; pedindo nova tentativa"},
                    )
                    messages.append({"role": "assistant", "content": cleaned})
                    messages.append({"role": "user", "content": _FAKE_ACTION_RETRY})
                    continue
                if (
                    not executed and not retried and not faked and step + 1 < settings.agent_max_steps
                    and "notes_search" in tool_names and should_search_notes(user_text, cleaned)
                ):
                    retried = True
                    messages.append({"role": "assistant", "content": cleaned})
                    messages.append({"role": "user", "content": _SEARCH_FIRST})
                    continue
                if faked:  # afirmou ação sem chamar a tool, e persistiu
                    self.services.audit.record(
                        "tool", "<fake>", "error", {"detail": "modelo afirmou ação sem chamar a ferramenta"}
                    )
                    cleaned = f"{cleaned}\n{_FAKE_ACTION_WARNING}" if cleaned else _FAKE_ACTION_WARNING
                return AgentReply(text=cleaned or fallback, tools=executed, links=ctx.links)

            messages.append(
                {
                    "role": "assistant",
                    "content": reply.content or "",
                    "tool_calls": [
                        {"id": call.id, "type": "function", "function": {"name": call.name, "arguments": call.arguments}}
                        for call in reply.tool_calls
                    ],
                }
            )
            for call in reply.tool_calls:
                tool = self.registry.get(call.name)
                if tool is None or not self.registry.allowed(tool, self.services, workspace, cloud=cloud):
                    result = ToolResult.fail(f"Tool desconhecida: {call.name}. Use só as tools listadas.")
                else:
                    arguments, errors = validate_arguments(tool.parameters, call.arguments)
                    if errors:
                        result = ToolResult.fail("Argumentos inválidos: " + "; ".join(errors))
                    elif temporary and tool.name.startswith("memory_"):
                        # As ferramentas ficam no prompt (mudá-lo custaria reler tudo); a recusa é aqui.
                        result = ToolResult.fail("Não é uma falha: esta é uma conversa temporária, e nela a memória fica desligada. Diga isso ao usuário e que, para guardar, ele deve pedir em outra conversa.")
                    elif tool.confirm:
                        summary = tool.confirmation_text(arguments)
                        pending = self.services.pending.create(
                            tool.name, arguments, summary, channel=turn.channel, conversation=turn.chat or MAIN_CONVERSATION
                        )
                        self.services.audit.record("confirmation", tool.name, "requested", {"id": pending.id})
                        return AgentReply(
                            text=f"Confirma: {summary}? Responda sim ou não.",
                            pending_action_id=pending.id,
                            tools=executed,
                            links=ctx.links,
                        )
                    else:
                        result = await self._run_tool(tool.name, ctx, arguments)
                        executed.append(
                            {
                                "name": tool.name,
                                "ok": result.ok,
                                "summary": result.summary,
                                "arguments": arguments,
                                "id": call.id,
                            }
                        )
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "tool_name": call.name, "content": result.to_llm()}
                )

        last = executed[-1]["summary"] if executed else "nenhuma ação concluída"
        return AgentReply(
            text=f"Parei após {settings.agent_max_steps} passos. Último resultado: {last}",
            tools=executed,
            links=ctx.links,
        )
