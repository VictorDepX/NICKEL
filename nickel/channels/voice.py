"""Canal de voz push-to-talk: o atalho chama `nickel listen`, que alterna gravar/parar."""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import TYPE_CHECKING

from nickel.core.agent import Agent, Turn
from nickel.core.desktop import desktop_notify, open_link
from nickel.core.llama_runtime import LlamaError
from nickel.core.trace import new_run_id, run_scope
from nickel.speech.playback import cue, discard
from nickel.speech.recorder import NoMicrophone

if TYPE_CHECKING:  # pragma: no cover
    from nickel.services import Services

log = logging.getLogger(__name__)


class VoiceController:
    def __init__(self, services: "Services", agent: Agent) -> None:
        self.services = services
        self.agent = agent
        self.state = "idle"
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._background: set[asyncio.Task] = set()

    @property
    def available(self) -> bool:
        s = self.services
        return bool(s.settings.voice_enabled and s.recorder and s.stt)

    def status(self) -> dict[str, object]:
        return {
            "available": self.available,
            "state": self.state,
            "stt": self.services.stt is not None,
            "tts": self.services.tts is not None,
            "microphone": self.services.recorder is not None,
        }

    async def toggle(self) -> str:
        if not self.available:
            return "unavailable"
        if self.state == "idle":
            self._stop = asyncio.Event()
            self.state = "listening"
            self._task = asyncio.create_task(self._session())
            return "listening"
        if self.state == "listening":
            self._stop.set()
            return "processing"
        if self.state == "speaking" and self.services.tts is not None:
            self.services.stop_speaking()
            return "stopped"
        return self.state

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    def _notify(self, body: str) -> None:
        """Em segundo plano: no Windows o toast leva ~1 s e atrasaria a gravação e a fala."""
        if self.services.settings.voice_notify:
            self._spawn(desktop_notify("NICKEL", body))

    async def _warm_model(self) -> None:
        """Traz o modelo para a memória enquanto o usuário fala, em vez de só depois da transcrição."""
        try:
            await self.services.llama.warm()
        except LlamaError as exc:  # o turno tenta de novo e relata o erro
            log.warning("Não consegui adiantar o modelo: %s", exc)

    def _set_state(self, state: str, detail: dict[str, object] | None = None) -> None:
        self.state = state
        self.services.audit.record("voice", state, state, detail)

    async def _session(self) -> None:
        with run_scope(new_run_id()):
            await self._run_session()

    async def _run_session(self) -> None:
        settings = self.services.settings
        try:
            self._set_state("listening")
            if sys.platform == "win32":
                await cue("start")
            else:
                self._notify("Ouvindo…")
            if self.services.llama is not None:
                self._spawn(self._warm_model())
            if hasattr(self.services.stt, "warm_up"):  # carrega enquanto o usuário fala
                self._spawn(self.services.stt.warm_up())
            audio = await self.services.recorder.record(
                self._stop, settings.voice_max_seconds, settings.voice_silence_seconds
            )
            self._set_state("transcribing")
            await cue("stop")
            text = (await self.services.stt.transcribe(audio)).strip()
            discard(audio)
            if not text:
                await cue("error")
                self._notify("Não entendi.")
                return
            self._set_state("thinking", {"chars": len(text)})
            reply = await self.agent.handle(Turn(channel="voice", text=text))
            self._set_state("speaking")
            name = self.services.workspaces.label(reply.workspace)
            self._notify(f"{name}: {reply.text}" if name else reply.text)
            if settings.voice_open_links and reply.links:
                await open_link(reply.links[0])
            if self.services.tts is not None:
                # Falado, o nome só entra quando muda: ouvi-lo em toda resposta cansa.
                spoken = f"{name}. {reply.text}" if name and reply.switched else reply.text
                error = await self.services.speak(spoken, source="voice")  # nunca levanta
                if error:
                    self._notify(f"Erro na voz: {error}")
        except NoMicrophone as exc:
            self.services.audit.record("voice", "error", "error", {"detail": str(exc)})
            self._notify(str(exc))
        except Exception as exc:
            log.exception("Sessão de voz falhou")
            self.services.audit.record("voice", "error", "error", {"detail": str(exc)})
            self._notify(f"Erro na voz: {exc}")
        finally:
            self._set_state("idle")
