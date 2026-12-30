"""Canal WhatsApp: recebe da bridge (open-wa), monta o turno e devolve a resposta."""

from __future__ import annotations

import asyncio
import base64
import logging
import mimetypes
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from nickel.config import Settings
from nickel.core.agent import Agent, AgentReply, Turn
from nickel.core.trace import current_run_id, new_run_id, run_scope

if TYPE_CHECKING:  # pragma: no cover
    from nickel.services import Services

log = logging.getLogger(__name__)

SLOW_NOTICE = "Um momento. O modelo pode estar iniciando."

AUDIO_TYPES = {"ptt", "audio"}
IMAGE_TYPES = {"image"}
TEXT_TYPES = {"chat"}


class WhatsAppClient:
    """Fala com a bridge Node (whatsapp-bridge/) por HTTP local."""

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self._http = httpx.AsyncClient(
            base_url=settings.wa_bridge_url.rstrip("/"),
            timeout=30,
            transport=transport,
            headers={"X-Nickel-Token": settings.bridge_token or ""},
        )

    async def send_text(self, text: str) -> bool:
        try:
            response = await self._http.post("/send", json={"text": text})
            return response.status_code < 300
        except httpx.HTTPError:
            log.warning("Bridge do WhatsApp indisponível para envio de texto.")
            return False

    async def send_voice(self, ogg: bytes) -> bool:
        try:
            response = await self._http.post(
                "/send-voice", json={"audio_b64": base64.b64encode(ogg).decode(), "mime": "audio/ogg; codecs=opus"}
            )
            return response.status_code < 300
        except httpx.HTTPError:
            return False

    async def health(self) -> dict[str, Any]:
        try:
            response = await self._http.get("/health", timeout=3)
            return response.json() if response.status_code < 300 else {"ready": False}
        except (httpx.HTTPError, ValueError):
            return {"ready": False, "detail": "bridge offline"}

    async def aclose(self) -> None:
        await self._http.aclose()


def prune_media(media_dir: Path, days: int = 30) -> int:
    """Apaga mídias recebidas há mais de `days` dias. Devolve quantas apagou."""
    if not media_dir.exists():
        return 0
    cutoff = time.time() - days * 86400
    removed = 0
    for path in media_dir.iterdir():
        if path.is_file() and path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


def _extension(mime: str | None, fallback: str) -> str:
    if not mime:
        return fallback
    guessed = mimetypes.guess_extension(mime.split(";")[0].strip())
    return guessed or fallback


class WhatsAppChannel:
    def __init__(self, services: "Services", agent: Agent) -> None:
        self.services = services
        self.agent = agent
        # Notas de voz em segundo plano; o conjunto guarda a referência (sem ele, o GC pode coletá-las).
        self.voice_tasks: set[asyncio.Task] = set()

    def _save_media(self, message_id: str, media_b64: str, mime: str | None, fallback_ext: str) -> Path:
        media_dir = self.services.settings.media_dir
        media_dir.mkdir(parents=True, exist_ok=True)
        safe_id = "".join(ch for ch in message_id if ch.isalnum())[-40:] or "media"
        path = media_dir / f"wa-{safe_id}{_extension(mime, fallback_ext)}"
        path.write_bytes(base64.b64decode(media_b64))
        return path

    async def build_turn(self, payload: dict[str, Any]) -> Turn | str:
        """Converte a mensagem da bridge num Turn. Devolve str quando a resposta é direta (sem LLM)."""
        kind = payload.get("type", "chat")
        message_id = str(payload.get("id", ""))
        text = (payload.get("body") if kind in TEXT_TYPES else payload.get("caption")) or ""
        media = payload.get("media_b64")
        mime = payload.get("mimetype")

        if kind in TEXT_TYPES:
            return Turn(channel="whatsapp", text=text.strip())

        if kind in IMAGE_TYPES:
            if not media:
                return "Não consegui baixar a imagem. Envie de novo."
            path = self._save_media(message_id, media, mime, ".jpg")
            return Turn(
                channel="whatsapp",
                text=text.strip() or "(imagem sem legenda)",
                images=[media],
                attachments=[{"type": "image", "path": str(path), "mime": mime}],
            )

        if kind in AUDIO_TYPES:
            if not media:
                return "Não consegui baixar o áudio. Envie de novo."
            path = self._save_media(message_id, media, mime, ".ogg")
            transcript, match = await asyncio.gather(self._transcribe(path), self._recognize(path))
            spoken = transcript or ""
            llm_parts = [f"[Áudio] {spoken}" if spoken else "[Áudio sem fala reconhecível]"]
            if match:
                llm_parts.append(match.annotation())
            return Turn(
                channel="whatsapp",
                text=spoken or "(áudio)",
                llm_text="\n".join(llm_parts),
                attachments=[{"type": "audio", "path": str(path), "mime": mime}],
                last_audio_path=path,
            )

        return "Ainda não processo esse tipo de mensagem. Mande texto, áudio ou foto."

    async def _transcribe(self, path: Path) -> str | None:
        stt = self.services.stt
        if stt is None:
            return None
        try:
            return await stt.transcribe(path)
        except Exception:
            log.exception("Transcrição falhou")
            return None

    async def _recognize(self, path: Path):
        music = self.services.music
        if music is None or not self.services.settings.music_auto_detect:
            return None
        return await music.recognize(path)

    async def handle_inbound(self, payload: dict[str, Any]) -> str | None:
        message_id = str(payload.get("id") or "")
        if message_id and self.services.dedup.seen(message_id):
            return None
        with run_scope(current_run_id.get() or new_run_id()):
            return await self._process_inbound(payload, message_id)

    async def _process_inbound(self, payload: dict[str, Any], message_id: str) -> str:
        audit = self.services.audit
        audit.record("whatsapp", "inbound", "received", {"type": payload.get("type"), "id": message_id})
        client = self.services.whatsapp
        voice_text: str | None = None
        label = ""
        try:
            turn = await self.build_turn(payload)
            if isinstance(turn, str):
                reply_text = turn
            else:
                reply = await self._run_agent(turn)
                reply_text = reply.text
                name = self.services.workspaces.label(reply.workspace)
                label = f"_{name}_\n" if name else ""  # quem respondeu, em itálico
                if (
                    self.services.settings.wa_voice_replies
                    and turn.last_audio_path is not None
                    and self.services.tts is not None
                    and reply_text.strip()
                ):
                    voice_text = reply_text
        except Exception as exc:
            log.exception("Falha ao processar mensagem do WhatsApp")
            audit.record("whatsapp", "inbound", "error", {"detail": str(exc)})
            reply_text = f"Erro interno ao processar a mensagem: {exc}"
        # O texto nunca espera a voz: sai primeiro, e a nota de voz vem depois, em segundo plano.
        if client is not None:
            await client.send_text(label + reply_text)
        voice_reply = voice_text is not None and client is not None
        if voice_reply:
            task = asyncio.create_task(self._send_voice(voice_text))
            self.voice_tasks.add(task)
            task.add_done_callback(self.voice_tasks.discard)
        audit.record("whatsapp", "inbound", "replied", {"chars": len(reply_text), "voice": voice_reply})
        return reply_text

    async def _run_agent(self, turn: Turn) -> AgentReply:
        """Roda o agente; se demorar (partida a frio no RunPod), avisa uma vez no WhatsApp."""
        task = asyncio.create_task(self.agent.handle(turn))
        wait = self.services.settings.wa_slow_notice_seconds
        client = self.services.whatsapp
        if wait > 0 and client is not None:
            done, _pending = await asyncio.wait({task}, timeout=wait)
            if not done:
                await client.send_text(SLOW_NOTICE)
        return await task

    async def _send_voice(self, text: str) -> None:
        """Sintetiza e envia a nota de voz; a auditoria (`tts/*`, source "whatsapp") fica em `voice_note`."""
        from nickel.speech import tts

        async def deliver(wav: Path) -> None:
            ogg = await tts.wav_to_ogg_opus(wav)
            if not await self.services.whatsapp.send_voice(ogg):
                raise RuntimeError("a bridge do WhatsApp não entregou a nota de voz")

        try:
            await self.services.voice_note(text, source="whatsapp", deliver=deliver)
        except Exception:  # voice_note não levanta; isto é só uma rede de segurança
            log.exception("Resposta em áudio falhou; o texto já foi enviado")
