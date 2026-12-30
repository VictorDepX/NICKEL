"""API local do NICKEL: UI, OAuth, voz e entrada do WhatsApp."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import threading
from contextlib import asynccontextmanager
from ipaddress import ip_address
from pathlib import Path, PureWindowsPath
from typing import Any, Literal
from urllib.parse import quote, unquote, urlsplit

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from nickel.channels.hotkey import GlobalHotkey
from nickel.channels.voice import VoiceController
from nickel.channels.whatsapp import WhatsAppChannel, prune_media
from nickel.config import Settings, load_settings
from nickel.core import maintenance, tuning
from nickel.core.agent import NO_FILE_TEXT, NO_IMAGE_TEXT, Agent, Turn
from nickel.core.connectors import build_connectors
from nickel.core.db import utcnow
from nickel.core.events import CATALOG, PHASE_LABELS, PHASES
from nickel.core.files import MAX_BYTES as MAX_FILE_BYTES, MAX_FILES, MIMES as FILE_MIMES, FileError
from nickel.core.images import MIMES, ImageError, media_file, read_images, save_images
from nickel.core.llama_runtime import LlamaError
from nickel.core.prompts import PromptError
from nickel.core.report import render_conversation, render_run_report
from nickel.core.trace import new_run_id, run_scope
from nickel.core.routines import RoutineError, RoutineRunner
from nickel.core.skills import ToolRegistry
from nickel.core.sysmon import MemorySampler
from nickel.core.workshop import Workshop
from nickel.core.workspaces import Workspace
from nickel.folders_api import register_folders
from nickel.integrations.spotify import SpotifyError
from nickel.mcp_server import EXPOSED
from nickel.services import SPEECH_MAX_CHARS, Services, build_services
from nickel.skills import build_registry
from nickel.skills.reminders import REPEATS, format_local, parse_when_or_clock

log = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "ui" / "static"
VERSION = "2.0.0"
STT_IDLE_SECONDS = 600.0  # o Whisper sai da memória depois disto
HEALTH_TIMEOUT = 3.0  # segundos: teto da consulta de saúde no startup
SSE_PING = 15.0  # segundos entre comentários `: ping`
SSE_POLL = 1.0  # segundos entre checagens de desconexão
SSE_REPLAY = 100  # eventos reprisados quando `after` é omitido
SSE_PAGE = 500  # tamanho do lote ao paginar `since`
SPEAK_KEY = "ui.speak"  # StateStore: "1" fala as respostas do chat da GUI
# Ligado por `nickel serve` no Ctrl+C: os streams SSE abertos (aba do Monitor) encerram em até SSE_POLL,
# antes de o uvicorn esgotar `timeout_graceful_shutdown` e cancelar a conexão à força.
SHUTDOWN = threading.Event()


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _public_attachments(attachments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Anexos para a GUI: a imagem vira uma URL da API, sem o caminho no disco."""
    public = []
    for item in attachments:
        if item.get("type") == "image" and item.get("path"):
            name = PureWindowsPath(str(item["path"])).name  # aceita `\\` e `/`
            public.append({"type": "image", "mime": item.get("mime"), "url": f"/api/media/{name}"})
        else:
            public.append({key: value for key, value in item.items() if key != "path"})
    return public


def _cross_site(request: Request) -> bool:
    """Escrita vinda de outra página: o navegador sempre manda `Origin` em POST/DELETE; CLI e bridge, não."""
    origin = request.headers.get("origin")
    if origin is None:
        return request.headers.get("sec-fetch-site") == "cross-site"
    return urlsplit(origin).netloc != request.headers.get("host")


def _host_refusal(request: Request, settings: Settings) -> str | None:
    """Motivo para recusar o endereço usado, ou None.

    Um site malicioso pode apontar o próprio domínio para 127.0.0.1 (DNS rebinding) e ler as conversas como se fosse
    a GUI. IP e nome sem ponto (`localhost`) não passam por DNS público; nome com ponto, só o do Tailscale Serve,
    que informa a conta de quem acessa em `Tailscale-User-Login`.
    """
    name = (urlsplit(f"//{request.headers.get('host', '')}").hostname or "").lower()
    if name and name == settings.remote_host:
        user = request.headers.get("tailscale-user-login", "").lower()
        return None if settings.remote_user and user == settings.remote_user else "Conta sem acesso a este NICKEL."
    if "." not in name:
        return None
    try:
        ip_address(name)
    except ValueError:
        return "Endereço não autorizado."
    return None


def _frame(event: dict[str, Any]) -> str:
    return f"id: {event['id']}\nevent: audit\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


def create_app(
    settings: Settings | None = None,
    services: Services | None = None,
    registry: ToolRegistry | None = None,
    *,
    background: bool = True,
) -> FastAPI:
    settings = settings or (services.settings if services else load_settings())
    tuning.apply(settings)
    services = services or build_services(settings)
    registry = registry or build_registry()
    agent = Agent(services, registry)
    routines = RoutineRunner(services, agent) if services.routines is not None else None
    whatsapp = WhatsAppChannel(services, agent)
    workshop = Workshop(services, agent, services.folders)
    voice = VoiceController(services, agent)
    memory_sampler = MemorySampler()
    hotkey = GlobalHotkey(settings.voice_hotkey, lambda: spawn(voice.toggle()))
    pending_tasks: set[asyncio.Task] = set()
    if services.library is not None:
        services.library.busy = lambda: agent.busy

    def spawn(coro) -> None:
        task = asyncio.create_task(coro)
        pending_tasks.add(task)
        task.add_done_callback(pending_tasks.discard)

    async def _bounded(coro, fallback: dict[str, Any], timeout: float | None) -> dict[str, Any]:
        if timeout is None:
            return await coro
        try:
            return await asyncio.wait_for(coro, timeout)
        except Exception as exc:  # offline, lento ou com erro: registra o que houver
            return {**fallback, "detail": str(exc) or type(exc).__name__}

    async def services_snapshot(timeout: float | None = None) -> dict[str, Any]:
        """Estado dos serviços (sem tokens/chaves), usado por `/api/state` e por `system/health`."""

        async def llm_health() -> dict[str, Any]:
            return await services.llm.health() if hasattr(services.llm, "health") else {"ok": True}

        async def wa_health() -> dict[str, Any]:
            if not services.whatsapp:
                return {"ready": False, "detail": "BRIDGE_TOKEN ausente"}
            return await services.whatsapp.health()

        async def runtime_status() -> dict[str, Any] | None:
            return await services.llama.status() if services.llama is not None else None

        llm_state, wa, tts_state, runtime = await asyncio.gather(
            _bounded(llm_health(), {"ok": False}, timeout),
            _bounded(wa_health(), {"ready": False}, timeout),
            services.tts_status(),
            runtime_status(),
        )
        if runtime is not None:
            llm_state = {**llm_state, "model": settings.llm_model, "runtime": runtime}
        vault = services.obsidian
        return {
            "llm": llm_state,
            "whatsapp": wa,
            "google": services.google.status() if services.google else {"status": "disabled"},
            "spotify": services.spotify.status() if services.spotify else {"status": "disabled"},
            "obsidian": {
                "available": bool(vault and vault.available),
                "notes_dir": settings.obsidian_notes_dir,
                "vault": str(settings.obsidian_vault_path or ""),
                "index": services.library.status() if services.library is not None and vault and vault.available else None,
            },
            "voice": {
                **voice.status(),
                "tts": tts_state,
                "hotkey": hotkey.combo if hotkey.active else None,
                "hotkey_error": hotkey.error or None,
            },
        }

    async def release_stt(stop: asyncio.Event) -> None:
        while not stop.is_set():
            await asyncio.sleep(60)
            await services.stt.release_if_idle(STT_IDLE_SECONDS)

    async def prune_daily(stop: asyncio.Event) -> None:
        """Cópia do banco, limite da auditoria e anexos vencidos, mesmo que o servidor nunca reinicie."""
        while not stop.is_set():
            await asyncio.to_thread(maintenance.daily, services.db, settings)
            try:
                if services.files is not None:
                    await asyncio.to_thread(services.files.prune)
                await asyncio.to_thread(prune_media, settings.media_dir)
                await asyncio.to_thread(services.folders.prune)
            except Exception:
                log.exception("falha ao apagar anexos antigos")
            await asyncio.sleep(86400)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop = asyncio.Event()
        workers: list[asyncio.Task] = []
        SHUTDOWN.clear()
        if background:
            removed = prune_media(settings.media_dir)
            if removed:
                log.info("%s mídia(s) antiga(s) removida(s)", removed)
            workers.append(asyncio.create_task(prune_daily(stop)))
        if background and services.library is not None:
            workers.append(asyncio.create_task(services.library.run(stop)))
        if background and services.reminders is not None:
            workers.append(asyncio.create_task(services.reminders.run(stop)))
        if background and routines is not None:
            workers.append(asyncio.create_task(routines.run(stop)))
        if background:
            workers.append(asyncio.create_task(memory_sampler.run(stop)))
        if background and hasattr(services.stt, "release_if_idle"):
            workers.append(asyncio.create_task(release_stt(stop)))
        if background and services.llama is not None:
            workers.append(asyncio.create_task(services.llama.yield_to_renders(stop, lambda: agent.busy)))
        if background and voice.available:
            await hotkey.start()
        async def announce_health() -> None:
            try:
                services.audit.record("system", "nickel", "health", await services_snapshot(HEALTH_TIMEOUT))
            except Exception:
                log.exception("falha ao registrar o evento de saúde")

        try:
            try:
                removed = services.audit.prune_stale_progress()
                if removed:
                    log.info("%s evento(s) reasoning/progress órfão(s) removido(s)", removed)
            except Exception:
                log.exception("falha ao limpar raciocínio parcial antigo")
            try:
                services.audit.record(
                    "system",
                    "nickel",
                    "startup",
                    {
                        "version": VERSION,
                        "llm": f"{settings.llm_provider}:{settings.llm_model}",
                        "workspace_count": len(services.workspaces.all()),
                    },
                )
            except Exception:
                log.exception("falha ao registrar os eventos de startup")
            # A saúde consulta serviços (até HEALTH_TIMEOUT); roda depois do startup para não atrasar a subida.
            workers.append(asyncio.create_task(announce_health()))
            yield
        finally:
            try:  # nenhuma fala registra depois do `system/shutdown`, e nenhum player fica tocando
                await services.shutdown_speech()
            except Exception:
                log.exception("falha ao parar a fala no desligamento")
            await workshop.aclose()
            services.audit.record("system", "nickel", "shutdown")
            hotkey.stop()
            stop.set()
            for task in workers:
                task.cancel()
            for client in (services.llm, services.llm_cloud, services.llama, services.spotify, services.whatsapp, services.tts):
                if client is not None and hasattr(client, "aclose"):
                    await client.aclose()
            if background and services.library is not None:
                services.library.close()

    app = FastAPI(title="NICKEL", version=VERSION, lifespan=lifespan)

    @app.middleware("http")
    async def revalidate_ui(request, call_next):
        # A GUI muda a cada atualização do NICKEL: o navegador sempre revalida (ETag) em vez de usar cópia velha.
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.middleware("http")
    async def known_hosts(request: Request, call_next):
        if reason := _host_refusal(request, services.settings):
            return JSONResponse({"detail": reason}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def same_origin_writes(request: Request, call_next):
        # Sem isto, qualquer site aberto no navegador poderia ligar o microfone ou falar com o agente.
        if request.method not in {"GET", "HEAD", "OPTIONS"} and _cross_site(request):
            return JSONResponse({"detail": "Pedido de outra origem recusado."}, status_code=403)
        return await call_next(request)

    app.state.services = services
    app.state.agent = agent
    app.state.registry = registry
    app.state.voice = voice
    app.state.whatsapp = whatsapp
    app.state.workshop = workshop
    register_folders(app, services, workshop)
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    # ------------------------------------------------------------------ UI
    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/state")
    async def state() -> dict[str, Any]:
        active = services.workspaces.active()
        snapshot = await services_snapshot()
        return {
            **snapshot,
            **build_connectors(
                snapshot,
                whatsapp=services.whatsapp is not None,
                music=services.music is not None,
                reminders=services.reminders is not None,
                obsidian_path=str(settings.obsidian_vault_path or ""),
            ),
            "music": services.music is not None,
            "tools": [tool.name for tool in registry.available(services)],
            "workspace": active.id,
            # Padrão efetivo de `think` quando a UI não manda: o do workspace ativo, senão LLM_THINK.
            "think_default": active.think if active.think is not None else settings.llm_think,
        }

    @app.get("/api/system/memory")
    async def system_memory() -> dict[str, Any]:
        return memory_sampler.snapshot()

    # ------------------------------------------------------------------ Conversas
    def workspace_or_404(identifier: str) -> Workspace:
        selected = services.workspaces.get(identifier)
        if selected is None:
            raise HTTPException(404, "Workspace inexistente.")
        return selected

    def conversation_row(conversation: str) -> dict[str, Any]:
        row = services.conversations.get(conversation)
        if row is None:
            raise HTTPException(404, "Esta conversa não existe mais.")
        return row

    @app.get("/api/conversations")
    async def conversations(workspace: str | None = None) -> list[dict[str, Any]]:
        return services.conversations.list(workspace_or_404(workspace).id if workspace else None)

    @app.post("/api/conversations", status_code=201)
    async def create_conversation(temporary: bool = False, workspace: str | None = None) -> dict[str, Any]:
        """Sem `workspace`, o primeiro pedido decide onde a conversa fica arquivada."""
        store, manager = services.conversations, services.workspaces
        home = workspace_or_404(workspace) if workspace else manager.default if manager.auto_route else manager.active()
        fixed = workspace is not None or not manager.auto_route
        return (store.create_temporary if temporary else store.create)(home.id, fixed=fixed)

    @app.get("/api/conversations/search")
    async def search_conversations(q: str = "") -> list[dict[str, Any]]:
        names = {item.conversation: item for item in services.workspaces.all()}
        found = []
        for row in await asyncio.to_thread(services.conversations.search, q[:200]):
            area = names.get(row["conversation"])
            if row["title"] is None and area is None:
                continue  # conversa contínua de uma área que não existe mais
            found.append(
                {
                    **row,
                    "conversation": None if row["title"] is None else row["conversation"],
                    "title": row["title"] if row["title"] is not None else "Conversa contínua",
                    "workspace": row["workspace"] or area.id,
                }
            )
        return found

    @app.patch("/api/conversations/{conversation}")
    async def update_conversation(conversation: str, payload: dict[str, Any]) -> dict[str, Any]:
        """`title` renomeia; `workspace` arquiva em outro e fixa a escolha; `auto` devolve a escolha ao NICKEL."""
        store = services.conversations
        conversation_row(conversation)
        if payload.get("workspace"):
            store.file(conversation, workspace_or_404(str(payload["workspace"])).id, fixed=True)
        elif payload.get("auto") is True:
            store.file(conversation, fixed=False)
        else:
            title = str(payload.get("title") or "").strip()[:120]
            if not title:
                raise HTTPException(422, "Escreva um título.")
            store.rename(conversation, title)
        return conversation_row(conversation)

    @app.delete("/api/conversations/{conversation}")
    async def delete_conversation(conversation: str) -> dict[str, bool]:
        conversation_row(conversation)
        if services.conversations.is_temporary(conversation):
            await agent.close_temporary(conversation)
            return {"deleted": True}
        return {"deleted": services.conversations.delete(conversation)}

    @app.get("/api/conversations/{conversation}/export.md")
    async def export_conversation(conversation: str) -> Response:
        row = conversation_row(conversation)
        text = render_conversation(row, services.conversations.recent(100_000, conversation), settings.timezone)
        name = quote(f"{row['title'] or 'conversa'}.md")
        return Response(
            text,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"},
        )

    @app.get("/api/messages")
    async def messages(limit: int = 60, workspace: str | None = None, conversation: str | None = None) -> list[dict[str, Any]]:
        if conversation:
            row = conversation_row(conversation)
            target, home = row["id"], row["workspace"]
        else:
            selected = workspace_or_404(workspace) if workspace else services.workspaces.active()
            target, home = selected.conversation, selected.id
        recent = services.conversations.recent(min(limit, 300), target)
        return [
            {**message.__dict__, "workspace": message.workspace or home, "attachments": _public_attachments(message.attachments)}
            for message in recent
        ]

    @app.get("/api/media/{name}")
    async def media(name: str) -> FileResponse:
        path = media_file(name, settings.media_dir)
        if path is None:
            raise HTTPException(404, "Imagem não encontrada (as mídias são apagadas depois de 30 dias).")
        return FileResponse(
            path,
            media_type=MIMES[path.suffix.lower()],
            headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"},
        )

    @app.get("/api/workspaces")
    async def workspaces() -> dict[str, Any]:
        manager = services.workspaces
        manager.refresh()
        active, filed = manager.active(), services.conversations.filed()
        return {
            "active": active.id,
            "auto": manager.auto_route,
            "items": [
                {
                    "id": item.id,
                    "name": item.name,
                    "description": item.description,
                    "instructions": item.instructions,
                    "conversations": filed.get(item.id, 0),
                    "aliases": list(item.aliases),
                    "backend": item.backend,
                    "tools": None if item.tools is None else list(item.tools),
                    "notes_dir": item.notes_dir,
                }
                for item in manager.all()
            ],
        }

    @app.post("/api/workspaces/{workspace_id}/activate")
    async def activate_workspace(workspace_id: str) -> dict[str, Any]:
        selected = services.workspaces.activate(workspace_or_404(workspace_id).id)
        return {"active": selected.id, "name": selected.name}

    def speak_preference() -> bool:
        """Preferência "Falar respostas" da GUI, guardada no StateStore (padrão: desligada)."""
        return services.state is not None and services.state.get(SPEAK_KEY) == "1"

    async def build_turn(payload: dict[str, Any]) -> Turn:
        """Valida o pedido da GUI. Com `replace_id`, refaz uma mensagem do usuário (com texto novo ou o mesmo).
        Com `workspace`, o pedido usa esse, sem o NICKEL escolher."""
        text = str(payload.get("text") or "").strip()
        chat = str(payload["conversation"]) if payload.get("conversation") else None
        if chat:
            conversation_row(chat)
        think = payload.get("think")
        picked = workspace_or_404(str(payload["workspace"])).id if payload.get("workspace") else None
        common: dict[str, Any] = {"channel": "ui", "think": think if isinstance(think, bool) else None, "chat": chat}
        if payload.get("replace_id") is not None:
            place = chat or services.workspaces.active().conversation
            original = services.conversations.message(int(payload["replace_id"]), place)
            if original is None or original.role != "user":
                raise HTTPException(404, "Esta mensagem não existe mais. Recarregue a conversa.")
            attachments = [item for item in original.attachments if item.get("type") in {"image", "file"}]
            images = await asyncio.to_thread(read_images, attachments)
            return Turn(
                text=text or original.content,
                images=images,
                attachments=attachments,
                replaces=original.id,
                replaces_in=place,
                workspace=picked or (None if text else original.workspace),  # repetir não troca de workspace
                **common,
            )
        try:
            images = await asyncio.to_thread(save_images, payload.get("images"), settings.media_dir)
        except ImageError as exc:
            raise HTTPException(422, str(exc)) from exc
        files = chat_files(payload.get("files"))
        if not text and not images and not files:
            raise HTTPException(400, "Mensagem vazia.")
        return Turn(
            text=text or (NO_IMAGE_TEXT if images else NO_FILE_TEXT),
            images=[image.b64 for image in images],
            attachments=[{"type": "image", "path": str(i.path), "mime": i.mime} for i in images] + files,
            workspace=picked,
            **common,
        )

    @app.post("/api/chat", response_model=None)
    async def chat(payload: dict[str, Any]) -> dict[str, Any] | StreamingResponse:
        turn = await build_turn(payload)
        speak = payload.get("speak")

        async def answer() -> dict[str, Any]:
            reply = await agent.handle(turn)
            wants = speak if isinstance(speak, bool) else speak_preference()
            if wants and not reply.stopped and services.tts is not None and reply.text.strip():
                spawn(services.speak(reply.text, source="ui"))  # a resposta HTTP não espera a fala
            return {
                "text": reply.text,
                "pending_action_id": reply.pending_action_id,
                "links": reply.links,
                "stopped": reply.stopped,
                "workspace": reply.workspace.id if reply.workspace else services.workspaces.active().id,
            }

        with run_scope(new_run_id()) as run_id:  # a fala herda o run_id do turno (mesma execução no Monitor)
            if payload.get("stream") is not True:
                return await answer()
            queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            queue.put_nowait({"type": "start", "run_id": run_id})
            turn.on_text = lambda kind, text: queue.put_nowait({"type": kind, "text": text})

            async def work() -> None:
                try:
                    queue.put_nowait({"type": "done", **await answer()})
                except Exception as exc:
                    log.exception("falha no turno")
                    queue.put_nowait({"type": "error", "detail": str(exc) or type(exc).__name__})

            spawn(work())  # fora da resposta HTTP: fechar a aba não derruba o turno

        async def lines():
            while True:
                item = await queue.get()
                yield json.dumps(item, ensure_ascii=False) + "\n"
                if item["type"] in {"done", "error"}:
                    return

        return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})

    @app.post("/api/chat/stop")
    async def stop_chat(payload: dict[str, Any]) -> dict[str, bool]:
        return {"stopped": agent.stop(str(payload.get("run_id") or "") or None)}

    # ------------------------------------------------------------------ Arquivos
    def file_store():
        if services.files is None:
            raise HTTPException(409, "Os anexos não estão disponíveis nesta instalação.")
        return services.files

    def public_file(row: dict[str, Any]) -> dict[str, Any]:
        return {key: row[key] for key in ("id", "name", "size", "tokens", "pages")} | {
            "inline": row["tokens"] <= services.files.inline_limit(),
            "saved": bool(row["saved_path"]),
        }

    def chat_files(ids: Any) -> list[dict[str, Any]]:
        if ids is None:
            return []
        if not isinstance(ids, list) or len(ids) > MAX_FILES:
            raise HTTPException(422, f"Envie no máximo {MAX_FILES} arquivos por mensagem.")
        found = []
        for file_id in dict.fromkeys(str(item) for item in ids):
            row = file_store().get(file_id)
            if row is None:
                raise HTTPException(422, "Um dos arquivos não existe mais. Anexe de novo.")
            found.append({"type": "file", **{key: row[key] for key in ("id", "name", "size", "pages")}})
        return found

    @app.post("/api/files", status_code=201)
    async def upload_file(request: Request, x_file_name: str = Header(default="")) -> dict[str, Any]:
        store = file_store()
        data = bytearray()
        async for piece in request.stream():
            data += piece
            if len(data) > MAX_FILE_BYTES:
                raise HTTPException(413, f"Arquivo grande demais: o limite é {MAX_FILE_BYTES // 1024 // 1024} MB.")
        try:
            return public_file(await store.add(unquote(x_file_name), bytes(data)))
        except FileError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/files/{file_id}")
    async def download_file(file_id: str) -> FileResponse:
        row = file_store().get(file_id)
        path = services.files.original(row) if row else None
        if path is None:
            raise HTTPException(404, "Arquivo não encontrado (os anexos são apagados depois de 30 dias).")
        return FileResponse(
            path,
            media_type=FILE_MIMES[path.suffix],
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(row['name'])}",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.delete("/api/files/{file_id}")
    async def delete_file(file_id: str) -> dict[str, bool]:
        return {"deleted": await asyncio.to_thread(file_store().remove, file_id)}

    @app.post("/api/files/{file_id}/save")
    async def save_file(file_id: str) -> dict[str, str]:
        try:
            return {"path": await asyncio.to_thread(file_store().save_to_vault, file_id)}
        except FileError as exc:
            raise HTTPException(422, str(exc)) from exc

    # ------------------------------------------------------------------ Modelo local
    def managed_llama():
        if services.llama is None:
            raise HTTPException(409, "O NICKEL não controla o modelo nesta instalação.")
        return services.llama

    @app.post("/api/model/start", status_code=202)
    async def model_start() -> dict[str, bool]:
        runtime = managed_llama()

        async def warm() -> None:
            try:
                await runtime.warm()
            except LlamaError as exc:  # já auditado; a GUI mostra o evento
                log.warning("Falha ao ligar o modelo: %s", exc)

        spawn(warm())  # a carga leva de 30 s a 2 min; o andamento sai em `model/*`
        return {"accepted": True}

    @app.post("/api/model/stop")
    async def model_stop() -> dict[str, bool]:
        runtime = managed_llama()
        if agent.busy:
            raise HTTPException(409, "O modelo está respondendo. Tente de novo quando ele terminar.")
        return {"stopped": await runtime.stop()}

    # ------------------------------------------------------------------ Preferências e fala
    @app.get("/api/preferences")
    async def get_preferences() -> dict[str, bool]:
        return {"speak": speak_preference()}

    @app.post("/api/preferences")
    async def set_preferences(payload: dict[str, Any]) -> dict[str, bool]:
        speak = payload.get("speak")
        if not isinstance(speak, bool):
            raise HTTPException(400, "Informe `speak` como verdadeiro ou falso.")
        services.state.set(SPEAK_KEY, "1" if speak else "0")
        return {"speak": speak}

    @app.post("/api/tts/speak", status_code=202)
    async def tts_speak(payload: dict[str, Any]) -> dict[str, bool]:
        text = str(payload.get("text") or "").strip()
        if not text:
            raise HTTPException(400, "Texto vazio: informe o que falar.")
        if len(text) > SPEECH_MAX_CHARS:
            raise HTTPException(
                413, f"Texto longo demais para falar: o limite é {SPEECH_MAX_CHARS} caracteres (recebi {len(text)})."
            )
        spawn(services.speak(text, source="ui"))
        return {"accepted": True}

    @app.post("/api/tts/stop")
    async def tts_stop() -> dict[str, bool]:
        services.stop_speaking()
        return {"stopped": True}

    @app.get("/api/pending")
    async def pending() -> list[dict[str, Any]]:
        return [action.__dict__ for action in services.pending.list_pending()]

    @app.post("/api/pending/{action_id}/confirm")
    async def confirm(action_id: str) -> dict[str, Any]:
        reply = await agent.confirm(action_id, "ui")
        return {"text": reply.text}

    @app.post("/api/pending/{action_id}/cancel")
    async def cancel(action_id: str) -> dict[str, Any]:
        reply = await agent.cancel(action_id, "ui")
        return {"text": reply.text}

    @app.get("/api/reminders")
    async def reminders() -> list[dict[str, Any]]:
        return services.reminders.upcoming(50)

    @app.get("/api/reminders/missed")
    async def missed_reminders() -> list[dict[str, Any]]:
        return services.reminders.missed()

    @app.post("/api/reminders/{reminder_id}/dismiss")
    async def dismiss_reminder(reminder_id: int) -> dict[str, Any]:
        if not services.reminders.dismiss(reminder_id):
            raise HTTPException(404, "Lembrete não encontrado.")
        return {"dismissed": reminder_id}

    @app.post("/api/reminders", status_code=201)
    async def create_reminder(request: Request) -> dict[str, Any]:
        if not request.headers.get("content-type", "").lower().startswith("application/json"):
            raise HTTPException(422, "Envie o corpo como application/json.")
        try:
            payload = await request.json()
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            raise HTTPException(422, "Envie um objeto JSON com text, when e repeat.")
        service = services.reminders
        text = str(payload.get("text") or "").strip()
        if not text:
            raise HTTPException(422, "Escreva o que lembrar.")
        repeat = payload.get("repeat") or "none"
        if not isinstance(repeat, str) or repeat not in REPEATS:
            raise HTTPException(422, "Repetição inválida: use nenhuma, diária, semanal ou mensal.")
        try:
            when = parse_when_or_clock(str(payload.get("when") or ""), service.tz)
        except ValueError:
            raise HTTPException(422, "Horário inválido: use HH:MM ou data e hora (2026-11-27T15:02).") from None
        if when <= utcnow() and repeat == "none":
            raise HTTPException(422, f"{format_local(when, service.tz)} já passou. Escolha um horário futuro.")
        created = await service.create(text, when, repeat)
        row = next((r for r in service.upcoming(500) if r["id"] == created["id"]), None)
        return row or created

    @app.delete("/api/reminders/{reminder_id}")
    async def delete_reminder(reminder_id: int) -> dict[str, Any]:
        row = await services.reminders.cancel(reminder_id)
        if not row:
            raise HTTPException(404, "Lembrete não encontrado.")
        return {"cancelled": reminder_id}

    # ------------------------------------------------------------------ Rotinas
    def routine_store():
        if services.routines is None:
            raise HTTPException(409, "As rotinas não estão disponíveis nesta instalação.")
        return services.routines

    def routine_row(routine_id: int) -> dict[str, Any]:
        row = routine_store().get(routine_id)
        if row is None:
            raise HTTPException(404, "Esta rotina não existe mais.")
        return row

    async def routine_workspace(prompt: str) -> str:
        manager = services.workspaces
        return (await agent.router.pick(prompt)).workspace.id if manager.auto_route else manager.active().id

    @app.get("/api/routines")
    async def list_routines() -> list[dict[str, Any]]:
        return routine_store().all()

    @app.post("/api/routines", status_code=201)
    async def create_routine(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return routine_store().create(payload, await routine_workspace(str(payload.get("prompt") or "")))
        except RoutineError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.patch("/api/routines/{routine_id}")
    async def update_routine(routine_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        routine_row(routine_id)
        try:
            return routine_store().update(routine_id, payload)
        except RoutineError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.delete("/api/routines/{routine_id}")
    async def delete_routine(routine_id: int) -> dict[str, bool]:
        return {"deleted": routine_store().delete(routine_row(routine_id)["id"])}

    @app.post("/api/routines/{routine_id}/run", status_code=202)
    async def run_routine(routine_id: int) -> dict[str, bool]:
        spawn(routines.execute(routine_row(routine_id)))
        return {"accepted": True}

    # ------------------------------------------------------------------ Prompts salvos
    @app.get("/api/prompts")
    async def list_prompts() -> list[dict[str, Any]]:
        return services.prompts.all()

    def save_prompt(payload: dict[str, Any], prompt_id: int | None = None) -> dict[str, Any]:
        try:
            return services.prompts.save(payload.get("title"), payload.get("text"), prompt_id)
        except PromptError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/prompts", status_code=201)
    async def create_prompt(payload: dict[str, Any]) -> dict[str, Any]:
        return save_prompt(payload)

    @app.put("/api/prompts/{prompt_id}")
    async def update_prompt(prompt_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        if services.prompts.get(prompt_id) is None:
            raise HTTPException(404, "Este prompt não existe mais.")
        return save_prompt(payload, prompt_id)

    @app.delete("/api/prompts/{prompt_id}")
    async def delete_prompt(prompt_id: int) -> dict[str, bool]:
        return {"deleted": services.prompts.delete(prompt_id)}

    # ------------------------------------------------------------------ Configurações
    @app.get("/api/settings")
    async def get_settings() -> dict[str, Any]:
        return {"items": tuning.describe(settings), "remote": settings.remote_host}

    @app.patch("/api/settings")
    async def change_settings(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            changed = await asyncio.to_thread(tuning.change, settings, payload)
        except tuning.TuningError as exc:
            raise HTTPException(422, str(exc)) from exc
        services.retune_web()
        if services.llama is not None:
            services.llama.retune()
        return {"items": tuning.describe(settings), "remote": settings.remote_host, "when": "model" if any(f.when == "model" for f in changed) else "now"}

    # ------------------------------------------------------------------ Ferramentas para o servidor MCP
    @app.post("/api/tools/call")
    async def call_tool(payload: dict[str, Any]) -> dict[str, Any]:
        name, arguments = str(payload.get("tool") or ""), payload.get("arguments") or {}
        if name not in EXPOSED:
            raise HTTPException(404, f"Ferramenta não oferecida: {name}.")
        if not isinstance(arguments, dict):
            raise HTTPException(422, "Envie os argumentos como objeto.")
        result = await agent.call_tool(name, arguments, channel="claude")
        return {"ok": result.ok, "summary": result.summary, "data": result.data}

    @app.get("/api/audit")
    async def audit(limit: int = 80) -> list[dict[str, Any]]:
        return services.audit.recent(min(limit, 500))

    @app.get("/api/events/stream")
    async def events_stream(request: Request, after: str | None = None, once: bool = False) -> StreamingResponse:
        last = _int_or_none(request.headers.get("last-event-id"))
        if last is None:
            last = _int_or_none(after)
        audit_log = services.audit

        async def backfill(start: int):
            """Eventos com id > start, em lotes até um lote curto (sem teto de 500)."""
            while True:
                batch = audit_log.since(start, SSE_PAGE)
                for item in batch:
                    yield item
                if len(batch) < SSE_PAGE:
                    return
                start = batch[-1]["id"]

        async def generate():
            queue = audit_log.subscribe()  # antes da reprise: sem lacunas
            try:
                sent = last if last is not None else 0
                if last is None:
                    for event in reversed(audit_log.recent(SSE_REPLAY)):
                        sent = max(sent, event["id"])
                        yield _frame(event)
                else:
                    async for event in backfill(sent):
                        sent = event["id"]
                        yield _frame(event)
                if once:
                    return
                idle = 0.0
                while not SHUTDOWN.is_set() and not await request.is_disconnected():
                    try:
                        event = await asyncio.wait_for(queue.get(), SSE_POLL)
                    except asyncio.TimeoutError:
                        idle += SSE_POLL
                        if idle >= SSE_PING:
                            idle = 0.0
                            yield ": ping\n\n"
                        continue
                    idle = 0.0
                    if event["id"] <= sent:
                        continue
                    if event["id"] > sent + 1:  # fila cheia descartou eventos: preenche a lacuna
                        async for missing in backfill(sent):
                            if missing["id"] >= event["id"]:
                                break
                            sent = missing["id"]
                            yield _frame(missing)
                    if event["id"] > sent:
                        sent = event["id"]
                        yield _frame(event)
            except asyncio.CancelledError:
                # Desligamento do servidor (timeout_graceful_shutdown) com a aba aberta: encerra sem traceback.
                return
            finally:
                audit_log.unsubscribe(queue)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/events/catalog")
    async def events_catalog() -> dict[str, Any]:
        return {
            "kinds": {
                kind: {
                    "description": spec.description,
                    "statuses": list(spec.statuses),
                    "fields": list(spec.fields),
                    "source": spec.source,
                }
                for kind, spec in CATALOG.items()
            },
            "phases": {f"{kind}/{status}": phase for (kind, status), phase in PHASES.items()},
            "labels": PHASE_LABELS,
        }

    @app.get("/api/runs")
    async def runs(limit: int = 30) -> list[dict[str, Any]]:
        return services.audit.runs(max(1, min(limit, 200)))

    @app.get("/api/runs/{run_id}")
    async def run_detail(run_id: str) -> list[dict[str, Any]]:
        events = services.audit.run(run_id)
        if not events:
            raise HTTPException(404, "Execução não encontrada.")
        return events

    @app.get("/api/runs/{run_id}/report.md")
    async def run_report(run_id: str) -> Response:
        events = services.audit.run(run_id)
        if not events:
            raise HTTPException(404, "Execução não encontrada.")
        safe = "".join(c for c in run_id if c.isalnum() or c in "-_.")
        return Response(
            render_run_report(events),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="nickel-{safe}.md"'},
        )

    # ------------------------------------------------------------------ Memória viva (Monitor)
    @app.get("/api/notes/map")
    async def notes_map() -> dict[str, Any]:
        library = services.library
        if library is None or not library.has_notes:
            return {"notes": [], "links": []}
        return await asyncio.to_thread(library.map)

    @app.get("/api/notes/readings")
    async def notes_readings(limit: int = 8) -> list[dict[str, Any]]:
        return services.audit.readings(max(1, min(limit, 50)))

    @app.get("/api/memory")
    async def memory() -> list[dict[str, Any]]:
        return services.memory.all()

    @app.post("/api/memory/pin")
    async def pin_memory(payload: dict[str, Any]) -> dict[str, Any]:
        """Marca "sempre": o item acompanha toda mensagem, mesmo com muitas memórias."""
        key, pinned = payload.get("key"), payload.get("pinned")
        if not isinstance(key, str) or not isinstance(pinned, bool):
            raise HTTPException(422, "Informe `key` e `pinned`.")
        if not services.memory.pin(key, pinned):
            raise HTTPException(404, "Esse item não está na memória.")
        return {"key": key, "pinned": pinned}

    @app.delete("/api/memory/{key}")
    async def forget(key: str) -> dict[str, Any]:
        return {"deleted": services.memory.delete(key)}

    # ------------------------------------------------------------------ Spotify (cartão do Início)
    @app.get("/api/spotify")
    async def spotify_player() -> dict[str, Any]:
        """Estado da conta e do player. Erro da API vira `error`: o cartão mostra o motivo sem derrubar a tela."""
        if services.spotify is None:
            return {"status": "disabled", "track": None}
        status = services.spotify.status()
        if status["status"] != "ready":
            return {**status, "track": None}
        try:
            return {"status": "ready", "track": await services.spotify.player()}
        except (SpotifyError, httpx.HTTPError) as exc:
            return {"status": "ready", "track": None, "error": str(exc) or type(exc).__name__}

    @app.post("/api/spotify/{action}")
    async def spotify_control(action: Literal["play", "pause", "next", "previous"]) -> dict[str, bool]:
        if services.spotify is None or services.spotify.status()["status"] != "ready":
            raise HTTPException(409, "O Spotify não está conectado.")
        try:
            await getattr(services.spotify, action)()
        except SpotifyError as exc:
            raise HTTPException(409, str(exc)) from exc
        except httpx.HTTPError as exc:
            raise HTTPException(502, "Sem resposta do Spotify.") from exc
        return {"ok": True}

    # ------------------------------------------------------------------ OAuth
    @app.get("/auth/google/start", include_in_schema=False)
    async def google_start():
        from nickel.integrations.google import NotConnected

        try:
            return RedirectResponse(services.google.start())
        except NotConnected as exc:
            raise HTTPException(400, exc.status.get("message")) from exc

    @app.get("/auth/google/callback", include_in_schema=False)
    async def google_callback(code: str, state: str):
        try:
            await asyncio.to_thread(services.google.finish, code, state)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        services.audit.record("oauth", "google", "connected")
        return RedirectResponse("/?connected=google")

    @app.get("/auth/spotify/start", include_in_schema=False)
    async def spotify_start():
        try:
            return RedirectResponse(services.spotify.start())
        except SpotifyError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/auth/spotify/callback", include_in_schema=False)
    async def spotify_callback(code: str, state: str):
        try:
            await services.spotify.finish(code, state)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        services.audit.record("oauth", "spotify", "connected")
        return RedirectResponse("/?connected=spotify")

    # ------------------------------------------------------------------ Voz
    @app.post("/voice/toggle")
    async def voice_toggle() -> dict[str, str]:
        return {"state": await voice.toggle()}

    # ------------------------------------------------------------------ WhatsApp
    @app.post("/channels/whatsapp/inbound", status_code=202)
    async def whatsapp_inbound(
        request: Request, x_nickel_token: str | None = Header(default=None)
    ) -> dict[str, bool]:
        expected = settings.bridge_token
        if not expected:
            raise HTTPException(503, "BRIDGE_TOKEN não configurado.")
        if not x_nickel_token or not hmac.compare_digest(x_nickel_token, expected):
            raise HTTPException(401, "Token inválido.")
        payload = await request.json()
        spawn(whatsapp.handle_inbound(payload))
        return {"accepted": True}

    return app


def main_app() -> FastAPI:
    """Fábrica usada pelo uvicorn (`nickel.app:main_app`)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return create_app()
