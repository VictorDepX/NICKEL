"""`nickel up` e `nickel down`: sobem e encerram o servidor e a ponte do WhatsApp em segundo plano.

O modelo não entra aqui: o servidor o liga no primeiro pedido (`core/llama_runtime.py`).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path

import httpx

from nickel.config import Settings
from nickel.core.host import NO_WINDOW, kill_tree, listener

BRIDGE_DIR = Path(__file__).resolve().parents[1] / "whatsapp-bridge"
SERVER_TIMEOUT = 90.0
LOG_LIMIT = 5 * 1024 * 1024
Say = Callable[[str], None]


def base_url(settings: Settings) -> str:
    return f"http://{settings.host}:{settings.port}"


def server_up(settings: Settings, timeout: float = 2.0) -> bool:
    try:
        return httpx.get(f"{base_url(settings)}/health", timeout=timeout).json().get("status") == "ok"
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def _spawn(command: list[str], log_path: Path, cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.Popen:
    """Processo solto do terminal, com a saída em `log_path` (o anterior vira `.1` quando passa de 5 MB)."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if log_path.exists() and log_path.stat().st_size > LOG_LIMIT:
        log_path.replace(log_path.with_suffix(".1.log"))
    with open(log_path, "ab") as output:
        return subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=NO_WINDOW,
            start_new_session=sys.platform != "win32",
        )


def _python() -> str:
    """`python.exe` mesmo quando quem chamou foi `pythonw.exe` (tarefa de logon): o log precisa da saída."""
    path = Path(sys.executable)
    if path.name.lower() == "pythonw.exe":
        return str(path.with_name("python.exe"))
    return str(path)


def start_bridge(settings: Settings, say: Say) -> None:
    port = httpx.URL(settings.wa_bridge_url).port or 8002
    if not settings.bridge_token or not (BRIDGE_DIR / "node_modules").is_dir():
        say("WhatsApp: ponte não instalada (rode `npm ci` em whatsapp-bridge/).")
        return
    if listener(port) is not None:
        say("WhatsApp: ponte já estava no ar.")
        return
    node = shutil.which("node")
    if node is None:
        say("WhatsApp: Node.js não encontrado.")
        return
    log_path = (settings.data_dir / "logs" / "bridge.log").resolve()
    env = {
        **os.environ,
        "NICKEL_URL": base_url(settings),
        "BRIDGE_TOKEN": settings.bridge_token,
        "BRIDGE_PORT": str(port),
        "WA_SESSION_DIR": os.environ.get("WA_SESSION_DIR") or str((settings.data_dir / "wa-session").resolve()),
    }
    _spawn([node, "src/index.mjs"], log_path, cwd=BRIDGE_DIR, env=env)
    say(f"WhatsApp: ponte iniciada. Se pedir pareamento, o QR sai em {log_path}")


def up(settings: Settings, *, browser: bool, model: bool, bridge: bool, say: Say, timeout: float = SERVER_TIMEOUT) -> int:
    log_path = (settings.data_dir / "logs" / "serve.log").resolve()
    if server_up(settings):
        say(f"NICKEL já está no ar em {base_url(settings)}")
    else:
        process = _spawn([_python(), "-m", "nickel", "serve"], log_path)
        deadline = time.monotonic() + timeout
        while not server_up(settings):
            if process.poll() is not None:
                say(f"O servidor encerrou ao iniciar. Veja {log_path}")
                return 1
            if time.monotonic() > deadline:
                say(f"O servidor não respondeu em {timeout:.0f} s. Veja {log_path}")
                return 1
            time.sleep(0.5)
        say(f"NICKEL no ar em {base_url(settings)}")
    if bridge:
        start_bridge(settings, say)
    if model:
        try:
            response = httpx.post(f"{base_url(settings)}/api/model/start", timeout=10)
            say("Modelo: carregando (de 30 s a 2 min)." if response.status_code == 202 else f"Modelo: {response.json().get('detail')}")
        except (httpx.HTTPError, ValueError) as exc:
            say(f"Modelo: {exc}")
    if browser:
        webbrowser.open(base_url(settings))
    return 0


def down(settings: Settings, *, keep_model: bool, say: Say) -> int:
    if not keep_model:
        try:
            response = httpx.post(f"{base_url(settings)}/api/model/stop", timeout=20)
            if response.status_code == 409:
                say(f"Modelo: {response.json().get('detail')}")
            elif response.json().get("stopped"):
                say("Modelo encerrado.")
        except (httpx.HTTPError, ValueError):
            pass  # servidor já fora do ar
    bridge_port = httpx.URL(settings.wa_bridge_url).port or 8002
    for label, port, expected in (("Ponte do WhatsApp", bridge_port, "node"), ("NICKEL", settings.port, "python")):
        process = listener(port)
        if process is None:
            continue
        if expected not in process.name().lower() and "nickel" not in process.name().lower():
            say(f"{label}: a porta {port} é de outro programa ({process.name()}); não mexi.")
            continue
        kill_tree(process.pid)
        say(f"{label} encerrado." if label == "NICKEL" else f"{label} encerrada.")
    return 0
