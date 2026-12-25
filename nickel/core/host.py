"""Informações do host e controle de processos (`nickel up/down/doctor` e o gerenciador do modelo)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import psutil

_ASSET_TAG = Path("/sys/class/dmi/id/chassis_asset_tag")
_MEMINFO = Path("/proc/meminfo")


def is_oracle_cloud(asset_tag_path: Path = _ASSET_TAG) -> bool:
    try:
        return "oraclecloud" in asset_tag_path.read_text().strip().lower()
    except OSError:
        return False


def memory_used_percent(meminfo: str | None = None) -> float | None:
    """Uso de memória como a maioria dos monitores calcula: (total - disponível) / total."""
    if meminfo is None:
        try:
            meminfo = _MEMINFO.read_text()
        except OSError:
            return None
    values: dict[str, int] = {}
    for line in meminfo.splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            values[key.strip()] = int(parts[0])
    total, available = values.get("MemTotal"), values.get("MemAvailable")
    if not total or available is None:
        return None
    return 100.0 * (total - available) / total


# ---------------------------------------------------------------- processos
# Sem isto, cada processo filho de um servidor sem console abre uma janela preta no Windows.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def listener(port: int) -> psutil.Process | None:
    """Processo que escuta em `port`, ou None (também quando o sistema não deixa ver o dono)."""
    try:
        for connection in psutil.net_connections(kind="tcp"):
            if connection.status == psutil.CONN_LISTEN and connection.laddr.port == port and connection.pid:
                return psutil.Process(connection.pid)
    except psutil.Error:
        pass
    return None


def kill_tree(pid: int, timeout: float = 5.0) -> bool:
    """Encerra um processo e os filhos. False se ele já não existia ou se continua de pé."""
    try:
        parent = psutil.Process(pid)
        family = [*parent.children(recursive=True), parent]
    except psutil.NoSuchProcess:
        return False
    for process in family:
        try:
            process.terminate()
        except psutil.Error:
            pass
    deadline = time.monotonic() + timeout
    alive = [process for process in family if not _ended(process, deadline)]
    for process in alive:
        try:
            process.kill()
        except psutil.Error:
            pass
    deadline = time.monotonic() + 2
    return all(_ended(process, deadline) for process in alive)


def ollama_model() -> bool:
    """O Ollama está com um modelo na memória? O serviço dele fica sempre aberto; o que pesa é o processo do modelo."""
    for process in psutil.process_iter(["name"]):
        name = (process.info["name"] or "").lower()
        if name.startswith("ollama_llama_server"):
            return True
        if name.startswith("llama-server"):
            try:
                if "ollama" in process.exe().lower():
                    return True
            except psutil.Error:
                pass
    return False


_VRAM_SCRIPT = (
    r"(Get-Counter '\GPU Adapter Memory(*)\Dedicated Usage').CounterSamples"
    " | Measure-Object CookedValue -Maximum | ForEach-Object { [long]$_.Maximum }"
)


def vram_used_mb() -> int | None:
    """Memória da placa de vídeo em uso por todos os programas (Windows). None quando não dá para medir."""
    if sys.platform != "win32":
        return None
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command", _VRAM_SCRIPT],
            capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW, check=False,
        )  # fmt: skip
        return int(done.stdout.strip()) // 2**20
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def _ended(process: psutil.Process, deadline: float) -> bool:
    """Espera um processo sair, até `deadline`. No Windows, um que está fechando pode negar a espera."""
    try:
        process.wait(timeout=max(0.0, deadline - time.monotonic()))
        return True
    except psutil.TimeoutExpired:
        return False
    except psutil.Error:
        while process.is_running():
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        return True


def running_program(names: tuple[str, ...], min_age: float = 5.0) -> str | None:
    """Programa em execução cujo nome começa com um de `names`, fora os filhos do próprio NICKEL.

    Pelo começo do nome: o MoneyPrinterTurbo usa o binário do imageio, `ffmpeg-win-x86_64-v7.1.exe`.
    `min_age` ignora conversões curtas.
    """
    prefixes = tuple(name.lower() for name in names)
    now = time.time()
    for process in psutil.process_iter(["name", "ppid", "create_time"]):
        name = (process.info["name"] or "").lower()
        if (
            prefixes
            and name.startswith(prefixes)
            and process.info["ppid"] != os.getpid()
            and now - (process.info["create_time"] or now) >= min_age
        ):
            return process.info["name"]
    return None
