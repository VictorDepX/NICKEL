"""Instruções já lidas, guardadas em disco: ligar o modelo não custa reler ~3 mil tokens iguais.

O llama-server salva o estado do slot num arquivo (`--slot-save-path`) e o devolve em segundos. Aqui só entra o
começo fixo do prompt (instruções e ferramentas); nenhuma mensagem do usuário vai para o arquivo. O servidor compara
os tokens antes de reaproveitar, então um arquivo velho custa tempo, nunca uma resposta errada.
"""

from __future__ import annotations

import hashlib
import json
import logging
import mmap
import os
import shutil
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger(__name__)
MAX_FILES = 8  # ~0,7 GB cada: um por workspace, canal e modo Pensar; trocar de workspace lê daqui
MIN_FREE_GB = 5.0
_PROBES = ("A", "Z")  # duas mensagens diferentes: o que o template tem de igual nelas é o começo fixo


class PromptCache:
    def __init__(self, directory: Path, root: str, client: httpx.AsyncClient, timeout: float) -> None:
        self.directory = directory
        self.root = root
        self._client = client
        self._timeout = timeout
        self._held: mmap.mmap | None = None

    def path(self, server: str, system: str, tools: list[dict[str, Any]] | None, think: bool) -> Path:
        """`server`: o que muda o estado além do texto (modelo, contexto, MTP)."""
        raw = json.dumps([server, system, tools or [], bool(think)], ensure_ascii=False, sort_keys=True)
        return self.directory / f"{hashlib.sha256(raw.encode()).hexdigest()[:20]}.bin"

    def hold(self) -> None:
        """Lê o arquivo mais usado enquanto o modelo carrega e o segura na RAM.

        Carregar 13 GB despeja o resto do cache do Windows e ocupa o disco: lido só depois, o arquivo leva ~7 s; daqui, ~0,5 s.
        """
        self.release()
        files = sorted(self.directory.glob("*.bin"), key=lambda file: file.stat().st_mtime)
        if not files:
            return
        try:
            with open(files[-1], "rb") as file:
                view = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)
                while file.read(8 * 2**20):
                    pass
        except (OSError, ValueError) as exc:
            log.warning("Não adiantei a leitura das instruções: %s", exc)
            return
        for page in range(0, len(view), mmap.PAGESIZE):
            view[page]  # no conjunto de trabalho do NICKEL, as páginas não saem para dar lugar ao modelo
        self._held = view

    def release(self) -> None:
        if self._held is not None:
            self._held.close()
            self._held = None

    async def recall(self, path: Path) -> int:
        """Devolve o estado salvo ao servidor. Tokens recuperados, ou 0 se não havia nada aproveitável."""
        if not path.is_file():
            self.release()
            return 0
        try:
            response = await self._slot("restore", path.name)
        except httpx.HTTPError as exc:
            log.warning("Não recuperei as instruções do disco: %s", exc)
            return 0
        finally:
            self.release()
        if response.status_code >= 400:
            log.warning("O llama-server recusou %s: %s", path.name, response.text[:200])
            if response.status_code == 400:  # arquivo truncado ou de outra versão
                path.unlink(missing_ok=True)
            return 0
        os.utime(path)  # os mais usados ficam na limpeza
        return int(response.json().get("n_restored") or 0)

    async def keep(self, path: Path, system: str, tools: list[dict[str, Any]] | None, think: bool) -> int:
        """Salva o começo fixo do prompt. Tokens salvos, ou 0 se não deu; falhar aqui nunca atrapalha a conversa."""
        self.directory.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.directory).free < MIN_FREE_GB * 2**30:
            return 0
        part = path.with_suffix(".part")
        try:
            prefix = os.path.commonprefix([await self._render(probe, system, tools, think) for probe in _PROBES])
            if not prefix:
                return 0
            body = {"prompt": prefix, "n_predict": 0, "cache_prompt": True, "id_slot": 0}
            (await self._client.post(f"{self.root}/completion", json=body, timeout=self._timeout)).raise_for_status()
            saved = (await self._slot("save", part.name)).raise_for_status().json()
            part.replace(path)
        except (httpx.HTTPError, OSError, ValueError, KeyError) as exc:
            log.warning("Não guardei as instruções em disco: %s", exc)
            part.unlink(missing_ok=True)
            return 0
        self._prune()
        return int(saved.get("n_saved") or 0)

    async def _render(self, text: str, system: str, tools: list[dict[str, Any]] | None, think: bool) -> str:
        body: dict[str, Any] = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
            "chat_template_kwargs": {"enable_thinking": bool(think)},
        }
        if tools:
            body["tools"] = tools
        response = await self._client.post(f"{self.root}/apply-template", json=body, timeout=self._timeout)
        return response.raise_for_status().json()["prompt"]

    async def _slot(self, action: str, filename: str) -> httpx.Response:
        url = f"{self.root}/slots/0"
        return await self._client.post(url, params={"action": action}, json={"filename": filename}, timeout=self._timeout)

    def _prune(self) -> None:
        files = sorted(self.directory.glob("*.bin"), key=lambda file: file.stat().st_mtime, reverse=True)
        for file in [*files[MAX_FILES:], *self.directory.glob("*.part")]:
            file.unlink(missing_ok=True)
