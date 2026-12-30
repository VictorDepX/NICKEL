"""Rotas da tela de Pastas. As regras de acesso ficam em `core/folders.py`; o trabalho, em `core/workshop.py`."""

from __future__ import annotations

import asyncio
import os
import subprocess
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Request

from nickel.core.folders import FolderError, browse
from nickel.core.host import NO_WINDOW

if TYPE_CHECKING:  # pragma: no cover
    from nickel.core.workshop import Workshop
    from nickel.services import Services


def register_folders(app: FastAPI, services: "Services", workshop: "Workshop") -> None:
    store = services.folders

    def folder(folder_id: str) -> dict[str, Any]:
        row = store.get(folder_id)
        if row is None:
            raise HTTPException(404, "Esta pasta não está mais conectada.")
        return row

    def attempt(action: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        try:
            return action(*args, **kwargs)
        except FolderError as exc:
            raise HTTPException(409, str(exc)) from exc

    def at_the_pc(request: Request) -> None:
        """Dar acesso a pastas e escolher o comando de teste só no próprio PC: do celular, dá para acompanhar e pedir trabalho."""
        host = (request.url.hostname or "").lower()
        if services.settings.remote_host and host == services.settings.remote_host:
            raise HTTPException(403, "Isto só pode ser feito no PC onde o NICKEL roda.")

    async def full(folder_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(workshop.state, folder(folder_id))

    @app.get("/api/folders")
    async def list_folders() -> list[dict[str, Any]]:
        return await asyncio.to_thread(lambda: [workshop.summary(row) for row in store.all()])

    @app.get("/api/folders/browse")
    async def browse_folders(request: Request, path: str = "") -> dict[str, Any]:
        at_the_pc(request)
        return await asyncio.to_thread(attempt, browse, path)

    @app.post("/api/folders", status_code=201)
    async def connect_folder(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
        at_the_pc(request)
        row = await asyncio.to_thread(attempt, store.connect, str(payload.get("path") or ""), str(payload.get("mode") or "read"))
        services.audit.record("folder", row["name"], "connected", {"folder": row["id"]})
        return await full(row["id"])

    @app.get("/api/folders/{folder_id}")
    async def show_folder(folder_id: str) -> dict[str, Any]:
        return await full(folder_id)

    @app.patch("/api/folders/{folder_id}")
    async def change_folder(request: Request, folder_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        at_the_pc(request)
        row = folder(folder_id)
        if workshop.running is not None and workshop.running["folder"] == row["id"]:
            raise HTTPException(409, "Pause o trabalho antes de mudar a pasta.")
        fields = {key: str(payload[key]) for key in ("mode", "test_command") if payload.get(key) is not None}
        attempt(store.update, row["id"], **fields)
        return await full(folder_id)

    @app.delete("/api/folders/{folder_id}")
    async def disconnect_folder(request: Request, folder_id: str) -> dict[str, bool]:
        at_the_pc(request)
        row = folder(folder_id)
        if workshop.running is not None and workshop.running["folder"] == row["id"]:
            raise HTTPException(409, "Pause o trabalho antes de desconectar.")
        store.disconnect(row["id"])
        services.audit.record("folder", row["name"], "removed", {"folder": row["id"]})
        return {"disconnected": True}

    @app.post("/api/folders/{folder_id}/context", status_code=202)
    async def propose_context(folder_id: str) -> dict[str, Any]:
        attempt(workshop.propose_context, folder(folder_id))
        return await full(folder_id)

    @app.post("/api/folders/{folder_id}/work", status_code=202)
    async def propose_work(folder_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        attempt(workshop.propose_work, folder(folder_id), str(payload.get("request") or ""))
        return await full(folder_id)

    @app.post("/api/folders/{folder_id}/approve")
    async def approve(folder_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        texts = payload.get("files")
        if texts is not None and not isinstance(texts, dict):
            raise HTTPException(422, "Envie os arquivos como objeto.")
        attempt(workshop.approve, folder(folder_id), texts)
        return await full(folder_id)

    @app.post("/api/folders/{folder_id}/reject")
    async def reject(folder_id: str) -> dict[str, Any]:
        attempt(workshop.reject, folder(folder_id))
        return await full(folder_id)

    @app.post("/api/folders/{folder_id}/pause")
    async def pause(folder_id: str) -> dict[str, Any]:
        attempt(workshop.pause, folder(folder_id))
        return await full(folder_id)

    @app.post("/api/folders/{folder_id}/resume", status_code=202)
    async def resume(folder_id: str) -> dict[str, Any]:
        attempt(workshop.resume, folder(folder_id))
        return await full(folder_id)

    @app.post("/api/folders/{folder_id}/undo")
    async def undo(folder_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        path = payload.get("path")
        restored = attempt(workshop.undo, folder(folder_id), str(path) if path else None)
        return {**await full(folder_id), "restored": restored}

    @app.post("/api/folders/{folder_id}/reveal")
    async def reveal(request: Request, folder_id: str, payload: dict[str, Any]) -> dict[str, bool]:
        """Mostra o arquivo no Explorador, sem abrir: abrir poderia executar um script."""
        at_the_pc(request)
        path = attempt(store.files(folder(folder_id)).resolve, str(payload.get("path") or ""))[1]
        if os.name != "nt" or not path.is_file():
            raise HTTPException(409, "Não dá para mostrar este arquivo aqui.")
        subprocess.Popen(["explorer.exe", f"/select,{path}"], creationflags=NO_WINDOW)
        return {"shown": True}
