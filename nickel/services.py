"""Container de dependências. Os testes montam `Services` com dublês."""

from __future__ import annotations

import asyncio
import importlib.util
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from nickel.config import Settings
from nickel.core.db import Database
from nickel.core.folders import FolderStore
from nickel.core.llm import LLMClient, make_cloud_llm, make_llm
from nickel.core.prompts import PromptStore
from nickel.core.stores import (
    AuditLog,
    ConversationStore,
    InboundDedup,
    MemoryStore,
    PendingActionStore,
    StateStore,
    TokenStore,
)
from nickel.core.workspaces import Workspace, WorkspaceManager
from nickel.speech.playback import discard
from nickel.speech.tts import split_for_tts


VOICE_OFF = "voz indisponível"
VOICE_BUSY = "voz ocupada"
SPEECH_MAX_CHARS = 4000  # teto de uma fala: `/api/tts/speak` recusa acima disso; o chat trunca


def speech_text(text: str) -> str:
    """Texto acima de `SPEECH_MAX_CHARS` vira só o primeiro bloco, cortado em fim de frase."""
    if len(text) <= SPEECH_MAX_CHARS:
        return text
    pieces = split_for_tts(text, SPEECH_MAX_CHARS)
    return pieces[0] if pieces else ""


def module_available(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


@dataclass
class Services:
    settings: Settings
    db: Database
    conversations: ConversationStore
    pending: PendingActionStore
    audit: AuditLog
    memory: MemoryStore
    tokens: TokenStore
    dedup: InboundDedup
    llm: LLMClient
    state: StateStore | None = None
    workspaces: WorkspaceManager | None = None
    llm_cloud: LLMClient | None = None
    llama: Any = None  # LlamaRuntime quando o NICKEL cuida do llama-server local
    google: Any = None
    gmail: Any = None
    calendar: Any = None
    spotify: Any = None
    music: Any = None
    obsidian: Any = None
    library: Any = None  # índice de busca (notas, arquivos, memória)
    files: Any = None  # anexos da Conversa
    web: Any = None  # pesquisa e leitura de páginas; None = desligada ou sem os pacotes
    routines: Any = None  # rotinas agendadas (RoutineStore)
    prompts: Any = None  # prompts salvos (PromptStore)
    folders: Any = None  # pastas conectadas (FolderStore)
    stt: Any = None
    tts: Any = None
    recorder: Any = None
    whatsapp: Any = None
    outbound: Any = None
    reminders: Any = None
    tts_provider: str | None = None  # "edge" | "voicestudio" | "piper" | None (preenchido por build_services)
    _tts_cache: tuple[float, dict[str, Any]] | None = field(default=None, init=False, repr=False)
    _speech: asyncio.Task | None = field(default=None, init=False, repr=False)
    _speech_gen: int = field(default=0, init=False, repr=False)

    @classmethod
    def core(cls, settings: Settings, llm: LLMClient, db: Database | None = None) -> "Services":
        """Só o essencial (banco + LLM). Integrações ficam None até serem atribuídas."""
        db = db or Database(settings.db_path)
        state = StateStore(db)
        return cls(
            settings=settings,
            db=db,
            conversations=ConversationStore(db),
            pending=PendingActionStore(db),
            audit=AuditLog(db),
            memory=MemoryStore(db),
            tokens=TokenStore(db, settings.oauth_token_key),
            dedup=InboundDedup(db),
            llm=llm,
            state=state,
            workspaces=WorkspaceManager.from_settings(settings, state),
            prompts=PromptStore(db),
            folders=FolderStore(db, settings.data_dir, settings.obsidian_vault_path),
        )

    def retune_web(self) -> None:
        """Liga ou desliga a pesquisa conforme o ajuste. O estado da pesquisa em uso se mantém."""
        if not self.settings.web_search:
            self.web = None
        elif self.web is None and module_available("ddgs") and module_available("trafilatura"):
            from nickel.integrations.web import WebClient

            self.web = WebClient()

    async def tts_status(self, *, ttl: float = 30.0, timeout: float = 6.0) -> dict[str, Any]:
        """Estado da voz de saída para `/api/state`: cache de `ttl` s e nunca espera mais que `timeout` s."""
        provider = self.tts_provider if self.tts is not None else None
        if self.tts is not None and provider is None:
            provider = resolve_tts_provider(self.settings)
        if self.tts is None or provider is None:
            return {"provider": None, "ok": False, "detail": "voz desligada"}
        if provider == "piper":
            path = self.settings.tts_voice_path
            return {"provider": "piper", "ok": bool(path and path.exists()), "detail": path.name if path else ""}
        now = time.monotonic()
        if self._tts_cache and now - self._tts_cache[0] < ttl:
            return {"provider": provider, **self._tts_cache[1]}
        try:
            health = await asyncio.wait_for(self.tts.health(), timeout)
            result = {"ok": bool(health.get("ok")), "detail": str(health.get("detail", ""))}
        except asyncio.TimeoutError:
            result = {"ok": False, "detail": f"sem resposta em {timeout:g} s"}
        except Exception as exc:
            result = {"ok": False, "detail": str(exc) or type(exc).__name__}
        self._tts_cache = (now, result)
        return {"provider": provider, **result}

    def speaking(self) -> bool:
        """Há uma fala (ou nota de voz) ativa."""
        return self._speech is not None and not self._speech.done()

    async def speak(self, text: str, *, source: str) -> str | None:
        """Fala `text` com auditoria (`tts/start` → `tts/done` | `tts/error`). Nunca levanta.

        Devolve a mensagem de erro, ou None (falou, foi interrompida ou substituída).
        Texto acima de `SPEECH_MAX_CHARS` é truncado em fim de frase (`speech_text`).
        Só uma síntese fica ativa: cada chamada pega uma geração nova; a fala anterior é
        cancelada e registra o fim antes de a nova começar, e quem foi substituído (ou
        parado por `stop_speaking`) enquanto esperava não chega a falar. A síntese roda
        numa tarefa própria: cancelá-la não derruba quem chamou (ex.: a sessão de voz).
        """
        if self.tts is None:
            self.audit.record("tts", "tts", "error", {"source": source, "detail": VOICE_OFF})
            return VOICE_OFF
        text = speech_text(text)
        self._speech_gen += 1
        gen = self._speech_gen
        self.tts.stop()
        while self._speech is not None and not self._speech.done():
            previous = self._speech
            previous.cancel()
            await asyncio.wait({previous})
            if self._speech_gen != gen:
                return None  # outra fala chegou depois, ou "Parar" foi pedido
        if self._speech_gen != gen:
            return None
        return await self._run_speech(self._audited(text, source, self.tts.speak))

    async def voice_note(self, text: str, *, source: str, deliver: Callable[[Path], Awaitable[None]]) -> str | None:
        """Sintetiza `text` num WAV e o entrega a `deliver` (ex.: nota de voz do WhatsApp), com a
        mesma auditoria de `speak`. Nunca levanta; devolve a mensagem de erro ou None.

        Não disputa a voz: com uma fala ativa, desiste e registra `tts/skipped` "voz ocupada".
        Enquanto sintetiza, ocupa a vez (`_speech`): uma fala nova ou "Parar" a cancela.
        """
        if self.tts is None:
            self.audit.record("tts", "tts", "error", {"source": source, "detail": VOICE_OFF})
            return VOICE_OFF
        if self.speaking():
            # `skipped`, não `error`: a fala em curso não terminou nem falhou (a GUI mantém "Parar").
            self.audit.record("tts", self._provider_name(), "skipped", {"source": source, "detail": VOICE_BUSY})
            return VOICE_BUSY
        tts = self.tts

        async def synthesize_and_deliver(spoken: str) -> None:
            wav = await tts.synthesize(spoken)
            try:
                await deliver(wav)
            finally:
                discard(wav)

        return await self._run_speech(self._audited(speech_text(text), source, synthesize_and_deliver))

    async def _run_speech(self, coro) -> str | None:
        """Roda a fala numa tarefa própria, registrada como a fala ativa."""
        task = asyncio.create_task(coro)
        self._speech = task
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            task.cancel()
            raise
        return None if task.cancelled() else task.result()

    def _provider_name(self) -> str:
        return self.tts_provider or resolve_tts_provider(self.settings) or "tts"

    async def _audited(self, text: str, source: str, action: Callable[[str], Awaitable[Any]]) -> str | None:
        provider = self._provider_name()
        if provider == "voicestudio":
            voice = self.settings.voicestudio_voice
        elif provider == "edge":
            voice = self.settings.edge_tts_voice
        else:
            voice = self.settings.tts_voice_path.name if self.settings.tts_voice_path else ""
        chars = len(text)
        # Registrado antes da síntese: no VoiceStudio ela pode levar minutos, e a fase já é "Falando".
        self.audit.record("tts", provider, "start", {"source": source, "chars": chars, "provider": provider, "voice": voice})
        started = time.monotonic()

        def elapsed() -> int:
            return int((time.monotonic() - started) * 1000)

        try:
            await action(text)
        except asyncio.CancelledError:
            self.audit.record("tts", provider, "done", {"chars": chars, "interrupted": True}, duration_ms=elapsed())
        except Exception as exc:
            message = str(exc) or type(exc).__name__
            self.audit.record("tts", provider, "error", {"source": source, "detail": message}, duration_ms=elapsed())
            return message
        else:
            self.audit.record("tts", provider, "done", {"chars": chars}, duration_ms=elapsed())
        return None

    def stop_speaking(self) -> None:
        """Para a reprodução, cancela a síntese em curso (que registra `tts/done` interrompido)
        e invalida falas que ainda esperavam a vez."""
        self._speech_gen += 1
        if self.tts is not None:
            self.tts.stop()
        if self._speech is not None and not self._speech.done():
            self._speech.cancel()

    async def shutdown_speech(self, timeout: float = 2.0) -> None:
        """`stop_speaking` e espera (até `timeout` s) a fala registrar o fim. Usado no desligamento."""
        self.stop_speaking()
        task = self._speech
        if task is not None and not task.done():
            await asyncio.wait({task}, timeout=timeout)

    def llm_for(self, workspace: Workspace | None) -> LLMClient:
        """Backend do workspace. Sem `llm_cloud` configurado, `backend: cloud` cai no modelo local."""
        if workspace is not None and workspace.backend == "cloud" and self.llm_cloud is not None:
            return self.llm_cloud
        return self.llm

    def notice_conversation(self) -> str:
        """Onde ficam os lembretes. Com a escolha automática, no padrão: o ativo é só o assunto do último pedido."""
        if self.workspaces is None:
            return "main"
        return (self.workspaces.default if self.workspaces.auto_route else self.workspaces.active()).conversation

    def google_ready(self) -> bool:
        return self.google is not None and self.google.status().get("status") == "ready"

    def google_configured(self) -> bool:
        return self.google is not None and not self.google.missing_config()

    def spotify_configured(self) -> bool:
        return self.spotify is not None and not self.spotify.missing_config()


TTS_CHOICES = ("auto", "edge", "voicestudio", "piper", "none")


def resolve_tts_provider(settings: Settings) -> str | None:
    """`auto` prefere o VoiceStudio (se há URL) e cai no Piper (se há voz); `none` desliga.

    Valor desconhecido age como `auto` (o `nickel doctor` avisa)."""
    choice = (settings.tts_provider or "auto").lower()
    if choice == "none":
        return None
    if choice == "voicestudio":
        return "voicestudio"
    if choice == "edge":
        return "edge"
    if choice == "piper":
        return "piper" if settings.tts_voice_path else None
    if settings.voicestudio_url:
        return "voicestudio"
    return "piper" if settings.tts_voice_path else None


def build_services(settings: Settings, llm: LLMClient | None = None) -> Services:
    from nickel.channels.whatsapp import WhatsAppClient
    from nickel.core.files import FileStore
    from nickel.core.library import Library
    from nickel.core.llama_runtime import LlamaRuntime
    from nickel.core.outbound import Outbound
    from nickel.core.routines import RoutineStore
    from nickel.integrations.google import CalendarService, GmailService, GoogleAuth
    from nickel.integrations.music import MusicFinder
    from nickel.integrations.obsidian import ObsidianVault
    from nickel.integrations.spotify import SpotifyClient
    from nickel.skills.reminders import ReminderService

    services = Services.core(settings, llm or make_llm(settings))
    services.llm_cloud = make_cloud_llm(settings)
    services.llama = LlamaRuntime.from_settings(settings, services.audit)

    services.google = GoogleAuth(settings, services.tokens)
    services.gmail = GmailService(services.google)
    services.calendar = CalendarService(services.google, settings.google_calendar_id, settings.timezone)
    services.spotify = SpotifyClient(settings, services.tokens)
    if module_available("shazamio"):
        services.music = MusicFinder(services.spotify)
    services.obsidian = ObsidianVault(settings.obsidian_vault_path, settings.obsidian_notes_dir)

    services.library = Library.from_settings(settings, services.obsidian, services.audit)
    services.files = FileStore(settings, services.db, services.library)

    services.retune_web()
    services.routines = RoutineStore(services.db, settings.timezone)

    if module_available("faster_whisper"):
        from nickel.speech.stt import WhisperTranscriber

        services.stt = WhisperTranscriber(settings)
    provider = resolve_tts_provider(settings)
    if provider == "voicestudio":
        from nickel.speech.voicestudio import VoiceStudioSpeaker

        services.tts = VoiceStudioSpeaker(settings, settings.data_dir / "tmp")
    elif provider == "edge":
        from nickel.speech.edge import EdgeSpeaker

        services.tts = EdgeSpeaker(settings, settings.data_dir / "tmp")
    elif provider == "piper" and module_available("piper"):
        from nickel.speech.tts import PiperSpeaker

        services.tts = PiperSpeaker(settings.tts_voice_path, settings.data_dir / "tmp")
    if services.tts is not None:
        services.tts_provider = provider
    if settings.voice_enabled and module_available("sounddevice"):
        from nickel.speech.recorder import MicRecorder

        services.recorder = MicRecorder(settings.data_dir / "tmp")

    if settings.bridge_token:
        services.whatsapp = WhatsAppClient(settings)
    services.outbound = Outbound(services)
    services.reminders = ReminderService(services)
    return services
