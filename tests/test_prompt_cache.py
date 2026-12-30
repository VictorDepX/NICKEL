"""Instruções já lidas em disco: guardar, recuperar, limpar e não atrapalhar a conversa quando algo falha."""

from __future__ import annotations

import json
import os

import httpx
import pytest

from conftest import run
from nickel.config import Settings
from nickel.core import llama_runtime, prompt_cache
from nickel.core.db import Database
from nickel.core.llama_runtime import LlamaRuntime
from nickel.core.prompt_cache import MAX_FILES, PromptCache
from nickel.core.stores import AuditLog

TOOLS = [{"type": "function", "function": {"name": "nota"}}]


class Server:
    """llama-server de mentira: guarda os slots em arquivos, como o de verdade."""

    def __init__(self, directory, refuse: int = 0) -> None:
        self.directory, self.refuse, self.calls = directory, refuse, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, action = request.url.path, request.url.params.get("action", "")
        body = json.loads(request.content or b"{}")
        self.calls.append(action or path)
        if path == "/health":
            return httpx.Response(200, json={})
        if path == "/props":
            return httpx.Response(200, json={"modalities": {"vision": False}, "model_path": "gemma.gguf"})
        if path == "/apply-template":
            system, user = (message["content"] for message in body["messages"])
            return httpx.Response(200, json={"prompt": f"<sys>{system}{len(body.get('tools', []))}<user>{user}<fim>"})
        if path == "/completion":
            self.prefix = body["prompt"]
            return httpx.Response(200, json={})
        if self.refuse:
            return httpx.Response(self.refuse, json={"error": "não"})
        file = self.directory / body["filename"]
        if action == "save":
            file.write_text(self.prefix)
            return httpx.Response(200, json={"n_saved": 2800})
        return httpx.Response(200, json={"n_restored": 2800})


def _cache(tmp_path, server) -> PromptCache:
    return PromptCache(tmp_path, "http://x", httpx.AsyncClient(transport=httpx.MockTransport(server)), 5)


def test_only_the_fixed_part_goes_to_disk_and_comes_back(tmp_path):
    server = Server(tmp_path)
    cache = _cache(tmp_path, server)
    path = cache.path("gemma", "Regras.", TOOLS, False)

    assert run(cache.recall(path)) == 0 and server.calls == []  # nada salvo: nem pergunta ao servidor
    assert run(cache.keep(path, "Regras.", TOOLS, False)) == 2800
    assert path.read_text() == "<sys>Regras.1<user>"  # sem mensagem de ninguém
    assert run(cache.recall(path)) == 2800


def test_anything_that_changes_the_prompt_changes_the_file(tmp_path):
    cache = _cache(tmp_path, Server(tmp_path))
    paths = {
        cache.path(*args)
        for args in [("m", "a", TOOLS, False), ("m", "b", TOOLS, False), ("m", "a", [], False), ("m", "a", TOOLS, True), ("n", "a", TOOLS, False)]
    }
    assert len(paths) == 5


@pytest.mark.parametrize(("status", "stays"), [(400, False), (501, True)])
def test_a_refused_file_is_dropped_only_when_it_is_the_problem(tmp_path, status, stays):
    cache = _cache(tmp_path, Server(tmp_path, refuse=status))
    path = tmp_path / "x.bin"
    path.write_text("velho")
    assert run(cache.recall(path)) == 0
    assert path.exists() is stays


def test_a_failed_save_leaves_nothing_behind(tmp_path):
    cache = _cache(tmp_path, Server(tmp_path, refuse=500))
    assert run(cache.keep(tmp_path / "x.bin", "Regras.", None, False)) == 0
    assert list(tmp_path.iterdir()) == []


def test_keeps_the_most_used_files_and_respects_a_full_disk(tmp_path, monkeypatch):
    cache = _cache(tmp_path, Server(tmp_path))
    for age in range(MAX_FILES + 1):
        file = tmp_path / f"{age}.bin"
        file.write_text("")
        os.utime(file, (1000 - age, 1000 - age))
    assert run(cache.keep(tmp_path / "novo.bin", "Regras.", None, False))
    assert {file.stem for file in tmp_path.iterdir()} == {"novo", *(str(age) for age in range(MAX_FILES - 1))}

    monkeypatch.setattr(prompt_cache, "MIN_FREE_GB", 10**9)
    assert run(cache.keep(tmp_path / "outro.bin", "Regras.", None, False)) == 0


def _runtime(tmp_path, server) -> LlamaRuntime:
    settings = Settings(data_dir=tmp_path, llm_provider="llamacpp", llm_base_url="http://127.0.0.1:8081/v1", llm_model="gemma")
    return LlamaRuntime(
        settings, AuditLog(Database(":memory:")), command=[str(llama_runtime.START_SCRIPT)], transport=httpx.MockTransport(server)
    )


def test_the_runtime_recalls_once_per_set_of_instructions(tmp_path):
    server = Server(tmp_path / "prompt-cache")
    runtime = _runtime(tmp_path, server)

    async def scenario():
        await runtime.ensure()
        await runtime.keep("Regras.", TOOLS, False)
        await runtime.keep("Regras.", TOOLS, False)  # já está em disco
        await runtime.recall("Regras.", TOOLS, False)
        await runtime.recall("Regras.", TOOLS, False)  # já está no servidor
        await runtime.recall("Outras.", TOOLS, False)  # nada em disco
        await runtime.recall("Regras.", TOOLS, False)  # voltou ao workspace anterior

    run(scenario())
    assert (server.calls.count("save"), server.calls.count("restore")) == (1, 2)
    statuses = [event["status"] for event in runtime.audit.recent(20) if event["kind"] == "model"]
    assert (statuses.count("kept"), statuses.count("recalled")) == (1, 2)


def test_no_cache_while_the_vision_file_is_loaded(tmp_path):
    server = Server(tmp_path / "prompt-cache")
    runtime = _runtime(tmp_path, server)
    runtime.vision = True
    run(runtime.keep("Regras.", TOOLS, False))
    run(runtime.recall("Regras.", TOOLS, False))
    assert server.calls == []


def test_the_script_receives_the_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(llama_runtime.sys, "platform", "win32")
    base = Settings(data_dir=tmp_path, llm_provider="llamacpp", llm_base_url="http://127.0.0.1:8081/v1")
    command = llama_runtime.start_command(base)
    assert command[command.index("-SlotDir") + 1] == str(tmp_path / "prompt-cache")
    assert "-SlotDir" not in llama_runtime.start_command(base.with_overrides(llama_prompt_cache=False))


def test_the_most_used_file_waits_in_memory_until_it_is_recalled(tmp_path):
    cache = _cache(tmp_path, Server(tmp_path))
    cache.hold()  # sem arquivos, nada a fazer
    for age, name in enumerate(("novo", "velho")):
        (tmp_path / f"{name}.bin").write_bytes(name.encode() * 5000)
        os.utime(tmp_path / f"{name}.bin", (1000 - age, 1000 - age))
    cache.hold()
    assert cache._held[:4] == b"novo"
    assert run(cache.recall(tmp_path / "novo.bin")) == 2800
    assert cache._held is None  # a RAM volta para o PC
