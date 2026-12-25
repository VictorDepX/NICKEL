"""Liga e desliga o `llama-server` local sob demanda.

O próprio `llama-server` descarrega o modelo depois de um tempo ocioso (`--sleep-idle-seconds`) e o
recarrega no pedido seguinte. Aqui fica só o que ele não faz: subir o processo quando não há nenhum,
dizer em que estado está e encerrar a pedido do usuário.

Estados: `off` (sem processo), `starting` (carregando), `sleeping` (processo de pé, modelo fora da
memória), `ready` (modelo carregado).

Fotos exigem o mmproj, que ocupa mais ~1,5 GB de RAM num PC em que o modelo já usa quase tudo. Por isso o
servidor sobe sem ele e só é reiniciado com visão quando chega uma foto; no repouso seguinte, volta sem.

Carregar o modelo sem RAM livre esgota a memória virtual do Windows e trava o PC inteiro. Antes de ligar ou
acordar o modelo, `LLAMA_MIN_FREE_GB` é conferido, e o pedido falha com o motivo. Se uma renderização de vídeo
(`LLAMA_YIELD_TO`) começa com o modelo já ligado, `yield_to_renders` o tira da memória.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shlex
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx
import psutil

from nickel.core.host import NO_WINDOW, kill_tree, listener, ollama_model, running_program, vram_used_mb
from nickel.core.prompt_cache import PromptCache

if TYPE_CHECKING:  # pragma: no cover
    from nickel.config import Settings
    from nickel.core.stores import AuditLog

log = logging.getLogger(__name__)

START_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "windows" / "start-llama.ps1"
START_TIMEOUT = 480.0  # segundos: a carga leva de 1 a 2 min; com o disco ocupado por uma cópia grande, já passou de 4
POLL = 0.5
RENDER_POLL = 5.0
CRITICAL_FREE_GB = 1.0  # abaixo disso, nem espera o turno em curso terminar
NO_VRAM = "faltou memória na placa de vídeo: religo o modelo no modo leve, um pouco mais lento e com mais folga"
CROWDED = "outros programas ocupam a placa de vídeo ou a RAM: ligo o modelo sem a escrita acelerada (MTP), que precisa de ~1 GB em cada uma"
# O rascunho só compensa com folga. Em 25/12/2026, com 992 MB da placa e 7,8 GB de RAM ocupados por outros programas, a
# leitura caiu de ~200 para 20 tokens/s, e o Windows reiniciou a placa no meio da resposta (ErrorDeviceLost).
MTP_MAX_VRAM_MB = 700  # ocupados por outros programas
MTP_MIN_FREE_GB = 13.5
_GPU_FAILURES = (b"ErrorOutOfDeviceMemory", b"ErrorDeviceLost")
OLLAMA = "Ollama"
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_PROVIDERS = {"llamacpp", "llama.cpp", "llama-server"}


class LlamaError(RuntimeError):
    """O llama-server não subiu."""


def start_command(settings: "Settings") -> list[str] | None:
    """Comando que sobe o servidor, ou None quando o NICKEL não deve cuidar dele."""
    url = urlsplit(settings.llm_base_url)
    if settings.llm_provider.lower() not in _PROVIDERS or url.hostname not in _LOOPBACK or not settings.llama_autostart:
        return None
    if settings.llama_start_command:
        return shlex.split(settings.llama_start_command)
    if sys.platform != "win32" or not START_SCRIPT.exists():
        return None
    command = [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(START_SCRIPT),
        "-Port", str(url.port or 8080),
        "-Ctx", str(settings.llm_num_ctx),
        "-Alias", settings.llm_model,
        "-IdleSeconds", str(max(0, settings.llama_idle_minutes) * 60),
    ]
    if settings.llama_prompt_cache:
        command += ["-SlotDir", str(prompt_cache_dir(settings))]
    return command if settings.llama_mtp else [*command, "-NoMtp"]


def prompt_cache_dir(settings: "Settings") -> Path:
    return settings.data_dir.resolve() / "prompt-cache"


def missing_files(settings: "Settings") -> str | None:
    """Motivo pelo qual o `start-llama.ps1` não conseguiria subir o servidor; None se está tudo no lugar."""
    command = start_command(settings)
    if command is None or str(START_SCRIPT) not in command:
        return None
    try:
        result = subprocess.run(
            [*command, "-Check", *(["-Vision"] if settings.llm_vision else [])], stdin=subprocess.DEVNULL, capture_output=True, timeout=30, creationflags=NO_WINDOW
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    if result.returncode == 0:
        return None
    lines = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
    return lines[-1] if lines else f"start-llama.ps1 saiu com código {result.returncode}"


class LlamaRuntime:
    def __init__(
        self,
        settings: "Settings",
        audit: "AuditLog",
        *,
        command: list[str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        start_timeout: float = START_TIMEOUT,
    ) -> None:
        self.settings = settings
        self.audit = audit
        self.command = command if command is not None else start_command(settings)
        self.start_timeout = start_timeout
        self.vision_on_demand = settings.llm_vision and str(START_SCRIPT) in (self.command or [])
        url = urlsplit(settings.llm_base_url)
        self.port = url.port or 8080
        self.root = f"{url.scheme}://{url.netloc}"
        self.vision: bool | None = None  # None até o servidor responder uma vez
        self._client = httpx.AsyncClient(timeout=3.0, transport=transport)
        self._process: subprocess.Popen | None = None
        self._lock = asyncio.Lock()
        self._lean = False  # a execução atual está no modo leve: sem o MTP e com lotes de leitura menores
        self._dismissed = True  # desligado a pedido (ou nunca ligado): uma queda agora não é falha
        self._loaded_prompt: Path | None = None  # instruções que estão no slot do servidor
        self._model_file = ""
        cached = settings.llama_prompt_cache and str(START_SCRIPT) in (self.command or [])
        self.prompts = PromptCache(prompt_cache_dir(settings), self.root, self._client, start_timeout) if cached else None
        self._mtp = settings.llama_mtp and str(START_SCRIPT) in (self.command or [])

    @classmethod
    def from_settings(cls, settings: "Settings", audit: "AuditLog") -> "LlamaRuntime | None":
        command = start_command(settings)
        return cls(settings, audit, command=command) if command else None

    def retune(self) -> None:
        """Refaz o comando depois de uma mudança na tela Configurações. Vale na próxima vez que o modelo ligar."""
        if str(START_SCRIPT) in (self.command or []):
            self.command = start_command(self.settings) or self.command
            self.vision_on_demand = self.settings.llm_vision
            self._mtp = self.settings.llama_mtp

    @property
    def log_path(self) -> Path:
        return self.settings.data_dir / "logs" / "llama.log"

    async def state(self) -> str:
        try:
            health = await self._client.get(f"{self.root}/health")
            if health.status_code == 503:
                return "starting"
            if health.status_code >= 400:
                return "off"
            props = await self._client.get(f"{self.root}/props")
            data = props.json() if props.status_code < 400 else {}
        except (httpx.HTTPError, ValueError):
            return "starting" if self._alive() else "off"
        self._model_file = str(data.get("model_path") or "")
        modalities = data.get("modalities")
        if isinstance(modalities, dict):
            self.vision = bool(modalities.get("vision"))
        return "sleeping" if data.get("is_sleeping") else "ready"

    async def status(self) -> dict[str, Any]:
        state = await self.state()
        return {"state": state, "vision": True if self.vision_on_demand else self.vision, "idle_minutes": self.settings.llama_idle_minutes}

    def _wrong_vision(self, state: str, vision: bool) -> bool:
        """Precisa reiniciar? Com foto, se não há visão; sem foto, só no repouso, quando recarregar custa o mesmo."""
        if not self.vision_on_demand or self.vision is None:
            return False
        return not self.vision if vision else (self.vision and state == "sleeping")

    async def ensure(self, *, vision: bool = False) -> str:
        """Garante um servidor respondendo. Devolve `ready` ou `sleeping` (o próximo pedido recarrega o modelo)."""
        async with self._lock:  # duas mensagens juntas não sobem dois servidores
            state = await self.state()
            if state in {"ready", "sleeping"} and self._managed and await asyncio.to_thread(self._gpu_failed):
                await asyncio.to_thread(self._stop)  # responde, mas a placa já não atende; `_start` o religa sem o rascunho
                state = "off"
            if state in {"off", "sleeping"}:
                self._loaded_prompt = None
                await self._check_room()
            if state in {"ready", "sleeping"} and not self._wrong_vision(state, vision):
                self._dismissed = False
                return state
            started = time.monotonic()
            self.audit.record("model", self.settings.llm_model, "starting", {"port": self.port, "vision": vision})
            try:
                if state == "starting":  # alguém já estava ligando: espera e só então vê se serve
                    state = await self._wait_ready(started)
                if state != "off" and self._wrong_vision(state, vision):
                    await asyncio.to_thread(self._stop)
                    state = "off"
                if state == "off":
                    await self._start(vision, started)
            except LlamaError as exc:
                self.audit.record(
                    "model", self.settings.llm_model, "error", {"detail": str(exc)}, duration_ms=_ms(started)
                )
                raise
            self.audit.record(
                "model", self.settings.llm_model, "ready", {"vision": self.vision}, duration_ms=_ms(started)
            )
            return "ready"

    async def _start(self, vision: bool, started: float) -> None:
        """Sobe o servidor. No modo leve se faltou memória na placa agora ou durante o último uso; na partida seguinte volta ao normal."""
        reason = NO_VRAM if self._managed and await asyncio.to_thread(self._gpu_failed, in_use=True) else None
        if self._mtp and reason is None and await asyncio.to_thread(_crowded):
            reason = CROWDED
        for lean in (True,) if reason else (False, True):
            if lean:
                self.audit.record(
                    "model", self.settings.llm_model, "starting", {"port": self.port, "vision": vision, "detail": reason or NO_VRAM}
                )
            await asyncio.to_thread(self._spawn, vision, lean)
            if self.prompts is not None and not vision:
                await asyncio.to_thread(self.prompts.hold)
            try:
                await self._wait_ready(started)
                return
            except LlamaError:
                if lean or not self._managed or not self._gpu_failed():
                    raise
                await asyncio.to_thread(self._stop)

    async def recover(self) -> bool:
        """Um pedido falhou: se foi porque a placa caiu ou o servidor morreu, religa o modelo. True: vale repetir o pedido."""
        if self._dismissed or not self._managed:
            return False
        async with self._lock:
            if not await asyncio.to_thread(self._gpu_failed) and await self.state() != "off":
                return False
            self.audit.record("model", self.settings.llm_model, "error", {"detail": "a placa de vídeo ou o modelo caiu no meio da resposta; religando"})
            await asyncio.to_thread(self._stop)
        try:
            await self.ensure(vision=bool(self.vision))
        except LlamaError as exc:
            log.warning("o modelo não religou depois da queda: %s", exc)
            return False
        return True

    async def warm(self) -> None:
        """Liga o modelo e, se ele estava em repouso, pede um token para trazê-lo de volta à memória."""
        if await self.ensure() == "sleeping":
            self.audit.record("model", self.settings.llm_model, "waking", {})
            started = time.monotonic()
            try:
                response = await self._client.post(
                    f"{self.root}/completion", json={"prompt": " ", "n_predict": 1}, timeout=self.start_timeout
                )
                response.raise_for_status()
            except httpx.HTTPError as exc:
                detail = str(exc) or type(exc).__name__
                self.audit.record("model", self.settings.llm_model, "error", {"detail": detail})
                raise LlamaError(f"o modelo não voltou do repouso: {detail}") from exc
            self.audit.record(
                "model", self.settings.llm_model, "ready", {"vision": self.vision}, duration_ms=_ms(started)
            )

    def _prompt_path(self, system: str, tools: list[dict[str, Any]] | None, think: bool) -> Path:
        try:
            stat = os.stat(self._model_file)
            model = f"{self._model_file}:{stat.st_size}:{stat.st_mtime_ns}"
        except OSError:
            model = self.settings.llm_model
        return self.prompts.path(f"{model}|{self.settings.llm_num_ctx}|{self._mtp and not self._lean}", system, tools, think)

    async def recall(self, system: str, tools: list[dict[str, Any]] | None, think: bool) -> None:
        """Antes de um turno: põe no servidor as instruções guardadas, se as que estão lá são outras."""
        if self.prompts is not None and self.vision:
            self.prompts.release()
        if self.prompts is None or self.vision:  # com o mmproj carregado, o servidor não salva nem restaura slots
            return
        async with self._lock:
            path = self._prompt_path(system, tools, think)
            if path == self._loaded_prompt:
                return
            self._loaded_prompt = path
            started = time.monotonic()
            if tokens := await self.prompts.recall(path):
                self.audit.record("model", self.settings.llm_model, "recalled", {"tokens": tokens}, duration_ms=_ms(started))

    async def keep(self, system: str, tools: list[dict[str, Any]] | None, think: bool) -> None:
        """Depois de um turno: guarda as instruções em disco, se ainda não estão lá."""
        if self.prompts is None or self.vision:
            return
        async with self._lock:
            path = self._prompt_path(system, tools, think)
            if path.exists() or await self.state() != "ready":
                return
            started = time.monotonic()
            if tokens := await self.prompts.keep(path, system, tools, think):
                self.audit.record("model", self.settings.llm_model, "kept", {"tokens": tokens}, duration_ms=_ms(started))

    async def stop(self) -> bool:
        """Encerra o `llama-server` da porta configurada (e só ele). Devolve False se não havia nenhum."""
        self._dismissed = True
        async with self._lock:
            stopped = await asyncio.to_thread(self._stop)
            if self.prompts is not None:
                self.prompts.release()
        if stopped:
            self.audit.record("model", self.settings.llm_model, "stopped", {"port": self.port})
        return stopped

    async def aclose(self) -> None:
        # O servidor fica de pé: reiniciar o NICKEL não deve recarregar 13 GB. Ocioso, ele mesmo descarrega.
        await self._client.aclose()

    # ---------------------------------------------------------------- internos
    async def _rendering(self) -> str | None:
        """Quem precisa da memória do modelo: o programa de vídeo em execução, o Ollama com um modelo aberto ou ninguém."""
        if not self.settings.llama_yield_to or str(START_SCRIPT) not in (self.command or []):
            return None
        return await asyncio.to_thread(running_program, self.settings.llama_yield_to) or (
            OLLAMA if await asyncio.to_thread(ollama_model) else None
        )

    async def yield_to_renders(self, stop: asyncio.Event, busy: Callable[[], bool]) -> None:
        """Vigia as renderizações: o modelo e um vídeo não cabem juntos na RAM."""
        while not stop.is_set():
            await asyncio.sleep(RENDER_POLL)
            try:
                await self._yield_once(busy)
            except Exception:
                log.exception("falha ao vigiar renderizações")

    async def _yield_once(self, busy: Callable[[], bool]) -> bool:
        program = await self._rendering()
        if program is None or await self.state() not in {"ready", "starting"}:
            return False
        if busy() and _free_gb() > CRITICAL_FREE_GB:
            return False  # deixa a resposta em curso terminar
        if not await self.stop():
            return False
        self.audit.record("model", self.settings.llm_model, "yielded", {"detail": program})
        return True

    async def _check_room(self) -> None:
        needed = self.settings.llama_min_free_gb
        if str(START_SCRIPT) not in (self.command or []):
            return
        program = await self._rendering()
        if program == OLLAMA:
            detail = "o Ollama está com um modelo na memória, e os dois não cabem no PC. Peça de novo em alguns minutos: ele libera a memória sozinho depois do último uso"
        elif program:
            detail = f"há um vídeo sendo renderizado ({program}), e os dois não cabem na RAM. Peça de novo quando ele acabar"
        elif needed > 0 and (free := _free_gb()) < needed:
            detail = f"faltou RAM: há {_gb(free)} GB livres e ele precisa de {_gb(needed)}. Feche programas pesados"
        else:
            return
        self.audit.record("model", self.settings.llm_model, "error", {"detail": detail})
        raise LlamaError(detail)

    @property
    def _managed(self) -> bool:
        return str(START_SCRIPT) in (self.command or [])

    def _alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def _spawn(self, vision: bool = False, lean: bool = False) -> None:
        if self._alive():
            return
        self._lean = lean
        self._dismissed = False
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(self.log_path, "wb") as output:
                self._process = subprocess.Popen(
                    [
                        *self.command,
                        *(["-Vision"] if vision and self.vision_on_demand else []),
                        *(["-UBatch", "512"] if lean else []),
                        *(["-NoMtp"] if lean and "-NoMtp" not in self.command else []),  # repetido, o PowerShell recusa
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    creationflags=NO_WINDOW,
                )
        except OSError as exc:
            raise LlamaError(f"não consegui iniciar o llama-server: {exc}") from exc

    async def _wait_ready(self, started: float) -> str:
        while time.monotonic() - started < self.start_timeout:
            if (state := await self.state()) in {"ready", "sleeping"}:
                return state
            if self._process is not None and self._process.poll() is not None:
                raise LlamaError(f"o llama-server encerrou ao iniciar: {self._log_tail()}")
            await asyncio.sleep(POLL)
        raise LlamaError(f"o llama-server não ficou pronto em {self.start_timeout:.0f} s (veja {self.log_path})")

    def _gpu_failed(self, in_use: bool = False) -> bool:
        """Na execução atual (ou na última), a placa ficou sem memória ou foi reiniciada pelo Windows?

        `in_use`: só conta se foi depois de carregar. Uma carga que falhou diz mais sobre o que estava aberto na hora.
        """
        try:
            log_text = self.log_path.read_bytes()
        except OSError:
            return False
        found = [at for mark in _GPU_FAILURES if (at := log_text.find(mark)) >= 0]
        return bool(found) and (not in_use or 0 <= log_text.find(b"listening on http") < min(found))

    def _log_tail(self) -> str:
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        except OSError:
            lines = []
        return lines[-1][:200] if lines else f"sem saída em {self.log_path}"

    def _stop(self) -> bool:
        found = listener(self.port)
        stopped = False
        if found is not None and "llama" in found.name().lower():
            stopped = kill_tree(found.pid)
        if self._alive():  # o PowerShell que lançou o servidor (ou o próprio, com LLAMA_START_COMMAND)
            stopped = kill_tree(self._process.pid) or stopped
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:  # pragma: no cover
                log.warning("O processo do llama-server demorou para encerrar.")
        self._process = None
        return stopped


def _crowded() -> bool:
    """Falta folga para o rascunho (MTP)? Medido antes de ligar, então conta só os outros programas."""
    return _free_gb() < MTP_MIN_FREE_GB or (vram_used_mb() or 0) > MTP_MAX_VRAM_MB


def _free_gb() -> float:
    return psutil.virtual_memory().available / 2**30


def _gb(value: float) -> str:
    return f"{value:.1f}".removesuffix(".0").replace(".", ",")


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
