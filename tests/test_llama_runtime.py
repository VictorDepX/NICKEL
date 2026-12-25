"""Gerenciador do llama-server: estados, partida, repouso e encerramento."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import textwrap
import time
import types

import httpx
import pytest

from conftest import run
from nickel.config import Settings
from nickel.core import host, llama_runtime
from nickel.core.db import Database
from nickel.core.llama_runtime import LlamaError, LlamaRuntime, start_command
from nickel.core.stores import AuditLog

FAKE_SERVER = textwrap.dedent(
    """
    import json, sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = {"/health": {"status": "ok"}, "/props": {"is_sleeping": False, "modalities": {"vision": True}}}[self.path]
            data = json.dumps(body).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers()
            self.wfile.write(data)
        def log_message(self, *a): pass
    HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
    """
)


def _settings(tmp_path, **changes) -> Settings:
    base = dict(
        data_dir=tmp_path / "data", llm_provider="llamacpp", llm_base_url="http://127.0.0.1:8081/v1", llm_model="gemma"
    )
    return Settings(**{**base, **changes})


def _audit() -> AuditLog:
    return AuditLog(Database(":memory:"))


def _statuses(audit: AuditLog) -> list[str]:
    return [event["status"] for event in reversed(audit.recent(20)) if event["kind"] == "model"]


def _runtime(tmp_path, handler, **changes) -> LlamaRuntime:
    return LlamaRuntime(_settings(tmp_path, **changes), _audit(), command=["x"], transport=httpx.MockTransport(handler))


def _responses(*, sleeping=False, vision=True, health=200):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(health, json={})
        return httpx.Response(200, json={"is_sleeping": sleeping, "modalities": {"vision": vision}})

    return handler


@pytest.mark.parametrize(
    ("handler", "expected"),
    [(_responses(), "ready"), (_responses(sleeping=True), "sleeping"), (_responses(health=503), "starting")],
)
def test_state_from_the_server(tmp_path, handler, expected):
    runtime = _runtime(tmp_path, handler)
    assert run(runtime.state()) == expected


def test_state_off_and_vision(tmp_path):
    def refused(request):
        raise httpx.ConnectError("recusado")

    assert run(_runtime(tmp_path, refused).state()) == "off"
    runtime = _runtime(tmp_path, _responses(vision=False))
    assert runtime.vision is None
    run(runtime.state())
    assert runtime.vision is False


def test_running_server_is_reused_without_spawning(tmp_path):
    runtime = _runtime(tmp_path, _responses(sleeping=True))
    assert run(runtime.ensure()) == "sleeping"
    assert _statuses(runtime.audit) == []


def test_warm_wakes_a_sleeping_model(tmp_path):
    asked: list[str] = []
    answer = _responses(sleeping=True)

    def handler(request):
        asked.append(request.url.path)
        return answer(request)

    runtime = _runtime(tmp_path, handler)
    run(runtime.warm())
    assert "/completion" in asked
    assert _statuses(runtime.audit) == ["waking", "ready"]


def test_start_and_stop_a_real_process(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    script = tmp_path / "servidor.py"
    script.write_text(FAKE_SERVER)
    settings = _settings(tmp_path, llm_base_url=f"http://127.0.0.1:{port}/v1")
    runtime = LlamaRuntime(settings, _audit(), command=[sys.executable, str(script), str(port)], start_timeout=20)

    async def scenario():
        assert await runtime.state() == "off"
        assert await runtime.ensure() == "ready"
        assert runtime.vision is True
        assert await runtime.stop() is True
        assert await runtime.state() == "off"
        assert await runtime.stop() is False
        await runtime.aclose()

    run(scenario())
    assert _statuses(runtime.audit) == ["starting", "ready", "stopped"]


def test_a_server_that_dies_reports_its_last_line(tmp_path):
    settings = _settings(tmp_path, llm_base_url="http://127.0.0.1:9/v1")
    runtime = LlamaRuntime(settings, _audit(), command=[sys.executable, "-c", "print('modelo não encontrado'); raise SystemExit(1)"])
    with pytest.raises(LlamaError, match="modelo não encontrado"):
        run(runtime.ensure())
    assert _statuses(runtime.audit) == ["starting", "error"]


def test_start_command_only_for_a_local_llama_server(tmp_path, monkeypatch):
    custom = {"llama_start_command": "meu-servidor --porta 1"}
    assert start_command(_settings(tmp_path, **custom)) == ["meu-servidor", "--porta", "1"]
    assert start_command(_settings(tmp_path, llm_provider="ollama", **custom)) is None
    assert start_command(_settings(tmp_path, llm_base_url="http://192.168.0.9:8081/v1", **custom)) is None
    assert start_command(_settings(tmp_path, llama_autostart=False, **custom)) is None

    monkeypatch.setattr("nickel.core.llama_runtime.sys.platform", "win32")
    command = start_command(_settings(tmp_path, llm_vision=True, llama_idle_minutes=20))
    assert command[command.index("-Port") + 1] == "8081"  # a porta sai do LLM_BASE_URL, num lugar só
    assert command[command.index("-IdleSeconds") + 1] == "1200"
    assert "-Vision" not in command  # só entra quando chega uma foto


def test_missing_files_reports_the_script_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(llama_runtime.sys, "platform", "win32")
    settings = _settings(tmp_path)
    calls = []

    def result(code, stderr=""):
        def run(command, **_options):
            calls.append(command)
            return subprocess.CompletedProcess(command, code, b"", stderr.encode())

        monkeypatch.setattr(llama_runtime.subprocess, "run", run)

    result(0)
    assert llama_runtime.missing_files(settings) is None and calls[0][-1] == "-Check"
    result(1, "aviso\nllama-server.exe não encontrado. Rode x.\r\n")
    assert llama_runtime.missing_files(settings) == "llama-server.exe não encontrado. Rode x."
    assert llama_runtime.missing_files(_settings(tmp_path, llm_provider="ollama")) is None


def test_vision_is_loaded_only_for_photos_and_dropped_after_idle(tmp_path, monkeypatch):
    monkeypatch.setattr(llama_runtime.sys, "platform", "win32")
    monkeypatch.setattr(llama_runtime.psutil, "virtual_memory", lambda: types.SimpleNamespace(available=16 * 2**30))
    server = {"up": False, "vision": False, "sleeping": False}

    def handler(request):
        if not server["up"]:
            raise httpx.ConnectError("recusado")
        if request.url.path == "/health":
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"is_sleeping": server["sleeping"], "modalities": {"vision": server["vision"]}})

    runtime = LlamaRuntime(_settings(tmp_path, llm_vision=True), _audit(), transport=httpx.MockTransport(handler))
    starts: list[bool] = []

    def spawn(vision=False, lean=False):
        starts.append(vision)
        server.update(up=True, vision=vision, sleeping=False)

    monkeypatch.setattr(runtime, "_spawn", spawn)
    monkeypatch.setattr(runtime, "_stop", lambda: bool(server.update(up=False)) or True)
    assert "-Vision" not in runtime.command

    async def scenario():
        await runtime.ensure()
        assert (await runtime.status())["vision"] is True  # a GUI aceita fotos mesmo sem o mmproj carregado
        await runtime.ensure(vision=True)
        await runtime.ensure()  # conversa segue com a visão carregada: reiniciar custaria caro
        assert starts == [False, True] and runtime.vision is True
        server["sleeping"] = True
        await runtime.ensure()
        assert starts == [False, True, False] and runtime.vision is False
        server["sleeping"] = True
        assert await runtime.ensure() == "sleeping"  # já está sem visão: basta acordar

    run(scenario())
    assert len(starts) == 3


def test_a_custom_server_is_never_restarted_for_vision(tmp_path):
    runtime = _runtime(tmp_path, _responses(vision=False), llm_vision=True)
    assert run(runtime.ensure(vision=True)) == "ready" and runtime.vision is False


def _low_ram(monkeypatch, free_gb: float) -> None:
    memory = types.SimpleNamespace(available=free_gb * 2**30)
    monkeypatch.setattr(llama_runtime.psutil, "virtual_memory", lambda: memory)


def _managed(tmp_path, handler, **changes) -> LlamaRuntime:
    command = ["powershell.exe", "-File", str(llama_runtime.START_SCRIPT)]
    return LlamaRuntime(
        _settings(tmp_path, **changes), _audit(), command=command, transport=httpx.MockTransport(handler)
    )


@pytest.mark.parametrize("handler", [_responses(health=404), _responses(sleeping=True)], ids=["desligado", "repouso"])
def test_low_memory_keeps_the_model_off_and_says_why(tmp_path, monkeypatch, handler):
    _low_ram(monkeypatch, 10.94)
    runtime = _managed(tmp_path, handler)
    monkeypatch.setattr(runtime, "_spawn", lambda vision=False: pytest.fail("não devia ligar"))
    with pytest.raises(LlamaError, match="há 10,9 GB livres e ele precisa de 12"):
        run(runtime.ensure())
    assert _statuses(runtime.audit) == ["error"]


@pytest.mark.parametrize(("handler", "changes"), [(_responses(), {}), (_responses(sleeping=True), {"llama_min_free_gb": 0})])
def test_low_memory_is_ignored_when_loaded_or_turned_off(tmp_path, monkeypatch, handler, changes):
    _low_ram(monkeypatch, 3)
    assert run(_managed(tmp_path, handler, **changes).ensure()) in {"ready", "sleeping"}


def test_a_render_keeps_the_model_off(tmp_path, monkeypatch):
    _low_ram(monkeypatch, 16)
    monkeypatch.setattr(llama_runtime, "running_program", lambda names: "ffmpeg-win.exe")
    with pytest.raises(LlamaError, match="vídeo sendo renderizado"):
        run(_managed(tmp_path, _responses(health=404)).ensure())


@pytest.mark.parametrize(
    ("busy", "free_gb", "yields"), [(False, 8, True), (True, 8, False), (True, 0.5, True)],
    ids=["livre", "respondendo", "respondendo sem RAM"],
)
def test_a_render_takes_the_model_out_of_memory(tmp_path, monkeypatch, busy, free_gb, yields):
    _low_ram(monkeypatch, free_gb)
    monkeypatch.setattr(llama_runtime, "running_program", lambda names: "ffmpeg")
    runtime = _managed(tmp_path, _responses())
    monkeypatch.setattr(runtime, "_stop", lambda: True)
    assert run(runtime._yield_once(lambda: busy)) is yields
    assert _statuses(runtime.audit) == (["stopped", "yielded"] if yields else [])


def test_running_program_matches_by_prefix_and_ignores_own_children(monkeypatch):
    def process(name, ppid, age):
        return types.SimpleNamespace(info={"name": name, "ppid": ppid, "create_time": time.time() - age})

    def seen(*processes):
        monkeypatch.setattr(host.psutil, "process_iter", lambda attrs: processes)
        return host.running_program(("ffmpeg",))

    assert seen(process("FFmpeg-win-x86_64-v7.1.exe", 1, 60)) == "FFmpeg-win-x86_64-v7.1.exe"
    assert seen(process("ffmpeg.exe", os.getpid(), 60)) is None  # conversão da própria fala
    assert seen(process("ffmpeg.exe", 1, 1), process("chrome.exe", 1, 60)) is None


def test_mtp_is_opt_in(tmp_path, monkeypatch):
    monkeypatch.setattr(llama_runtime.sys, "platform", "win32")
    assert "-NoMtp" in start_command(_settings(tmp_path))
    assert "-NoMtp" not in start_command(_settings(tmp_path, llama_mtp=True))


LOADED = b"I srv server_on_li: listening on http://127.0.0.1:8081\n"
OOM = b"E srv decode() failed: vk::Device::allocateMemory: ErrorOutOfDeviceMemory\n"


def _crowded_card(tmp_path, monkeypatch, *, crash_with_mtp=False):
    """Runtime com o script de verdade no comando e um servidor falso que registra como foi ligado."""
    alive, spawned = [True], []
    runtime = LlamaRuntime(
        _settings(tmp_path, llama_min_free_gb=0, llama_yield_to=(), llama_mtp=True),
        _audit(),
        command=["powershell.exe", "-File", str(llama_runtime.START_SCRIPT)],
        transport=httpx.MockTransport(lambda request: _responses(health=200 if alive[0] else 404)(request)),
    )
    runtime.log_path.parent.mkdir(parents=True)
    monkeypatch.setattr(runtime, "_stop", lambda: alive.__setitem__(0, False) or True)
    monkeypatch.setattr(llama_runtime, "ollama_model", lambda: False)
    monkeypatch.setattr(llama_runtime, "_crowded", lambda: False)

    def popen(command, stdout, **_):
        mtp = "-NoMtp" not in command
        spawned.append("mtp" if mtp else "sem mtp")
        alive[0] = not (mtp and crash_with_mtp)
        stdout.write(b"I srv ok\n" if alive[0] else OOM)
        return types.SimpleNamespace(poll=lambda: None if alive[0] else 1, pid=1)

    monkeypatch.setattr(llama_runtime.subprocess, "Popen", popen)
    return runtime, alive, spawned


def test_a_running_model_that_filled_the_card_restarts_once_without_mtp(tmp_path, monkeypatch):
    runtime, alive, spawned = _crowded_card(tmp_path, monkeypatch)
    runtime.log_path.write_bytes(LOADED + OOM)

    assert run(runtime.ensure()) == "ready"
    assert run(runtime.ensure()) == "ready"
    assert spawned == ["sem mtp"]

    alive[0], runtime._process = False, None  # desligado: a próxima partida tenta o MTP de novo
    run(runtime.ensure())
    assert spawned == ["sem mtp", "mtp"]


def test_an_old_loading_failure_does_not_cost_the_mtp(tmp_path, monkeypatch):
    runtime, alive, spawned = _crowded_card(tmp_path, monkeypatch)
    alive[0] = False
    runtime.log_path.write_bytes(OOM)  # ex.: o Ollama ocupava a placa naquela hora

    assert run(runtime.ensure()) == "ready"
    assert spawned == ["mtp"]


def test_loading_falls_back_to_no_mtp_in_the_same_request(tmp_path, monkeypatch):
    runtime, alive, spawned = _crowded_card(tmp_path, monkeypatch, crash_with_mtp=True)
    alive[0] = False

    assert run(runtime.ensure()) == "ready"
    assert spawned == ["mtp", "sem mtp"]


def test_the_model_waits_while_ollama_holds_another_one(tmp_path, monkeypatch):
    runtime, alive, spawned = _crowded_card(tmp_path, monkeypatch)
    alive[0] = False
    monkeypatch.setattr(llama_runtime, "ollama_model", lambda: True)
    monkeypatch.setattr(llama_runtime, "running_program", lambda _names: None)
    runtime.settings = runtime.settings.with_overrides(llama_yield_to=("ffmpeg",))

    with pytest.raises(LlamaError, match="Ollama"):
        run(runtime.ensure())
    assert spawned == []


@pytest.mark.parametrize(
    ("name", "path", "busy"),
    [
        ("llama-server.exe", r"D:\Apps\Ollama\lib\ollama\llama-server.exe", True),
        ("llama-server.exe", r"D:\NICKEL\data\llama.cpp\llama-server.exe", False),
        ("ollama.exe", r"D:\Apps\Ollama\ollama.exe", False),
    ],
)
def test_only_the_model_process_of_ollama_counts(monkeypatch, name, path, busy):
    process = types.SimpleNamespace(info={"name": name}, exe=lambda: path)
    monkeypatch.setattr(host.psutil, "process_iter", lambda _fields: [process])
    assert host.ollama_model() is busy


LOST = b"E ggml_vulkan: device lost on Vulkan0\nE srv update_slots: decode() failed: vk::Queue::submit: ErrorDeviceLost\n"


def test_no_mtp_when_other_programs_take_the_card_or_the_ram(tmp_path, monkeypatch):
    runtime, alive, spawned = _crowded_card(tmp_path, monkeypatch)
    alive[0] = False
    monkeypatch.setattr(llama_runtime, "_crowded", lambda: True)
    assert run(runtime.ensure()) == "ready"
    assert spawned == ["sem mtp"]


@pytest.mark.parametrize(
    ("free", "used", "crowded"), [(14.2, 300, False), (14.2, 992, True), (12.1, 300, True), (14.2, None, False)]
)
def test_what_counts_as_crowded(monkeypatch, free, used, crowded):
    monkeypatch.setattr(llama_runtime, "_free_gb", lambda: free)
    monkeypatch.setattr(llama_runtime, "vram_used_mb", lambda: used)
    assert llama_runtime._crowded() is crowded


def test_recovers_after_windows_resets_the_card(tmp_path, monkeypatch):
    runtime, alive, spawned = _crowded_card(tmp_path, monkeypatch)
    assert run(runtime.ensure()) == "ready"  # já estava ligado
    assert run(runtime.recover()) is False  # erro qualquer, com a placa bem: não religa
    runtime.log_path.write_bytes(LOADED + LOST)  # o servidor ainda responde, mas a placa se foi
    assert run(runtime.recover()) is True
    assert spawned == ["sem mtp"]


def test_a_model_turned_off_by_the_user_is_not_a_crash(tmp_path, monkeypatch):
    runtime, alive, spawned = _crowded_card(tmp_path, monkeypatch)
    run(runtime.ensure())
    run(runtime.stop())
    assert run(runtime.recover()) is False
    assert spawned == []


def test_light_mode_does_not_repeat_a_flag(tmp_path, monkeypatch):
    """O PowerShell recusa o comando inteiro se um parâmetro vier duas vezes."""
    runtime, alive, _spawned = _crowded_card(tmp_path, monkeypatch)
    runtime.command.append("-NoMtp")
    runtime._mtp, alive[0] = False, True
    runtime.log_path.write_bytes(LOADED + LOST)
    seen = []
    popen = llama_runtime.subprocess.Popen
    monkeypatch.setattr(llama_runtime.subprocess, "Popen", lambda command, **rest: seen.append(command) or popen(command, **rest))
    assert run(runtime.ensure()) == "ready"
    assert seen[0].count("-NoMtp") == 1 and seen[0][-2:] == ["-UBatch", "512"]
