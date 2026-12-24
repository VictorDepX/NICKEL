"""Onda 4: servidor MCP, prompts salvos, conversa temporária e tela de configurações."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import call, run, say

from nickel import mcp_server
from nickel.app import create_app
from nickel.config import Settings
from nickel.core import tuning


@pytest.fixture
def client(services):
    with TestClient(create_app(services=services, background=False)) as test_client:
        yield test_client


# ------------------------------------------------------------------ prompts salvos
def test_prompts_salvar_editar_e_apagar(client):
    made = client.post("/api/prompts", json={"title": " Resumo  curto ", "text": "Resuma em três linhas: "}).json()
    assert (made["title"], made["text"]) == ("Resumo curto", "Resuma em três linhas:")
    assert client.post("/api/prompts", json={"title": "RESUMO CURTO", "text": "x"}).status_code == 422
    assert client.post("/api/prompts", json={"title": "Vazio", "text": "  "}).status_code == 422
    assert client.post("/api/prompts", json={"title": "Longo", "text": "x" * 4001}).status_code == 422
    # editar sem mudar o nome não esbarra no próprio nome
    edited = client.put(f"/api/prompts/{made['id']}", json={"title": "Resumo curto", "text": "Resuma em uma linha"})
    assert edited.json()["text"] == "Resuma em uma linha"
    assert client.put("/api/prompts/999", json={"title": "a", "text": "b"}).status_code == 404
    assert [item["title"] for item in client.get("/api/prompts").json()] == ["Resumo curto"]
    assert client.delete(f"/api/prompts/{made['id']}").json() == {"deleted": True}
    assert client.get("/api/prompts").json() == []


# ------------------------------------------------------------------ conversa temporária
def test_conversa_temporaria_nao_chega_ao_banco(client, services, llm):
    services.memory.save("cor", "verde")
    chat = client.post("/api/conversations?temporary=true").json()["id"]
    llm.queue(say("segredo de volta"))
    client.post("/api/chat", json={"text": "segredo de ida", "conversation": chat})

    assert [m["content"] for m in client.get(f"/api/messages?conversation={chat}").json()] == ["segredo de ida", "segredo de volta"]
    assert "verde" not in json.dumps(llm.calls[-1]["messages"], ensure_ascii=False)
    assert client.get("/api/conversations").json() == []
    assert client.get("/api/conversations/search?q=segredo").json() == []
    assert services.db.query("SELECT 1 FROM messages") == []

    # a segunda pergunta enxerga a primeira
    llm.queue(say("ok"))
    client.post("/api/chat", json={"text": "e agora?", "conversation": chat})
    assert "segredo de ida" in json.dumps(llm.calls[-1]["messages"], ensure_ascii=False)

    assert client.delete(f"/api/conversations/{chat}").json() == {"deleted": True}
    assert client.get(f"/api/messages?conversation={chat}").status_code == 404
    assert services.db.query("SELECT 1 FROM audit WHERE kind = 'turn'") == []


def test_conversa_temporaria_nao_grava_memoria(client, services, llm):
    chat = client.post("/api/conversations?temporary=true").json()["id"]
    llm.queue(call("memory_save", key="time", value="Vasco"), say("Aqui eu não guardo nada."))
    reply = client.post("/api/chat", json={"text": "lembre que torço para o Vasco", "conversation": chat}).json()
    assert reply["pending_action_id"] is None
    assert services.memory.all() == [] and services.pending.list_pending() == []


def test_refazer_resposta_na_conversa_temporaria(client, llm):
    chat = client.post("/api/conversations?temporary=true").json()["id"]
    llm.queue(say("um"), say("dois"))
    client.post("/api/chat", json={"text": "oi", "conversation": chat})
    first = client.get(f"/api/messages?conversation={chat}").json()[0]["id"]
    assert client.post("/api/chat", json={"text": "", "conversation": chat, "replace_id": first}).status_code == 200
    assert [m["content"] for m in client.get(f"/api/messages?conversation={chat}").json()] == ["oi", "dois"]


def test_auditoria_de_temporaria_esquecida_sai_ao_abrir(services):
    from nickel.core.stores import ConversationStore
    from nickel.core.trace import run_scope

    with run_scope("r-temp"):
        services.audit.record("turn", "ui", "start", {"chat": "t-abc"})
        services.audit.record("tool", "notes_read", "ok", {"x": 1})
    with run_scope("r-normal"):
        services.audit.record("turn", "ui", "start", {"chat": "c1"})
    ConversationStore(services.db)
    assert {row["run_id"] for row in services.db.query("SELECT run_id FROM audit")} == {"r-normal"}


# ------------------------------------------------------------------ configurações
def test_ajustes_valem_na_hora_e_depois_de_reabrir(client, services, settings, llm):
    before = settings.llm_max_tokens
    body = client.patch("/api/settings", json={"llm_max_tokens": 1024, "llm_think": True}).json()
    item = next(i for i in body["items"] if i["name"] == "llm_max_tokens")
    assert (item["value"], item["default"], item["changed"], body["when"]) == (1024, before, True, "now")
    assert services.settings.llm_max_tokens == 1024
    assert client.get("/api/state").json()["think_default"] is True

    fresh = tuning.apply(settings.with_overrides(llm_max_tokens=before, env_values={}))
    assert fresh.llm_max_tokens == 1024

    client.patch("/api/settings", json={"llm_max_tokens": None})
    assert services.settings.llm_max_tokens == before
    assert "llm_max_tokens" not in tuning.saved(settings)


@pytest.mark.parametrize(
    "change", [{"llm_max_tokens": 10}, {"llm_max_tokens": 1000.5}, {"llm_max_tokens": True}, {"llm_think": 1}, {"edge_tts_voice": "x"}, {"bridge_token": "x"}]
)
def test_ajuste_invalido_nao_grava_nada(client, services, settings, change):
    before = settings.backup_keep
    assert client.patch("/api/settings", json={"backup_keep": 3, **change}).status_code == 422
    assert services.settings.backup_keep == before and tuning.saved(settings) == {}


def test_configuracoes_nao_mostram_segredos(client):
    names = {item["name"] for item in client.get("/api/settings").json()["items"]}
    assert names == set(tuning.BY_NAME)
    assert not [name for name in names if any(word in name for word in ("token", "key", "secret", "url", "path"))] or names & {"llm_max_tokens"}
    fields = set(Settings.__dataclass_fields__)
    assert names <= fields


def test_arquivo_de_ajustes_estragado_nao_derruba(settings):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / tuning.FILE_NAME).write_text('{"llm_max_tokens": "x", "backup_keep": 2, "nada": 1}', encoding="utf-8")
    assert tuning.saved(settings) == {"backup_keep": 2}
    (settings.data_dir / tuning.FILE_NAME).write_text("{quebrado", encoding="utf-8")
    assert tuning.saved(settings) == {}


# ------------------------------------------------------------------ servidor MCP
def test_api_so_executa_o_que_e_oferecido(client, services):
    assert client.post("/api/tools/call", json={"tool": "memory_delete", "arguments": {"key": "a"}}).status_code == 404
    assert client.post("/api/tools/call", json={"tool": "reminder_list", "arguments": []}).status_code in (200, 422)
    services.memory.save("cor", "verde")
    body = client.post("/api/tools/call", json={"tool": "memory_list"}).json()
    assert body["ok"] and "verde" in json.dumps(body, ensure_ascii=False)
    assert client.post("/api/tools/call", json={"tool": "reminder_cancel", "arguments": {}}).json()["ok"] is False
    assert any(e["channel"] == "claude" for e in (json.loads(r["detail"]) for r in services.db.query("SELECT detail FROM audit WHERE kind='turn' AND status='start'")))


def test_nada_oferecido_pede_confirmacao():
    from nickel.skills import build_registry

    registry = build_registry()
    assert not [name for name in mcp_server.EXPOSED if registry.get(name) is None or registry.get(name).confirm]


@pytest.fixture
def live(services):
    import uvicorn

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(services=services, background=False), port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


def _talk(url: str, work):
    """Abre `nickel mcp` como o Claude abre: outro processo, por stdin/stdout."""
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "nickel", "mcp"], env={"NICKEL_URL": url}, cwd=str(Path(__file__).parents[1]))
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            hello = await session.initialize()
            return await work(hello, session)

    return run(go())


def test_cliente_mcp_de_verdade_cria_lista_e_cancela_lembrete(live, services):
    async def work(hello, session):
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        made = await session.call_tool("reminder_create", {"text": "comprar pão", "when": "2099-01-02T09:00:00-03:00"})
        listed = await session.call_tool("reminder_list", {})
        reminder = services.reminders.upcoming(5)[0]
        gone = await session.call_tool("reminder_cancel", {"id": reminder["id"]})
        bad = await session.call_tool("reminder_cancel", {})
        return hello, tools, made, listed, gone, bad

    hello, tools, made, listed, gone, bad = _talk(live, work)
    assert hello.server_info.name == "nickel" and "NICKEL" in hello.instructions
    assert set(tools) == set(mcp_server.EXPOSED)
    assert tools["notes_search"].annotations.read_only_hint and not tools["reminder_create"].annotations.read_only_hint
    assert not made.is_error and "comprar pão" in listed.content[0].text
    assert not gone.is_error and services.reminders.upcoming(5) == []
    assert bad.is_error and "inválidos" in bad.content[0].text


def test_mcp_com_o_nickel_fechado_explica():
    async def work(_hello, session):
        return await session.call_tool("reminder_list", {})

    result = _talk("http://127.0.0.1:9", work)
    assert result.is_error and "não está aberto" in result.content[0].text


def test_registro_no_claude_preserva_o_resto(tmp_path):
    path = tmp_path / "claude_desktop_config.json"
    path.write_text('\ufeff{"tema": "escuro", "mcpServers": {"outro": {"command": "x"}}}', encoding="utf-8")
    assert mcp_server.register(path, "http://127.0.0.1:8000")
    config = json.loads(path.read_text(encoding="utf-8"))
    assert config["tema"] == "escuro" and set(config["mcpServers"]) == {"outro", "nickel"}
    assert path.with_suffix(".json.bak-nickel").exists()
    assert not mcp_server.register(path, "http://127.0.0.1:8000")
    assert mcp_server.register(path, "", remove=True)
    assert set(json.loads(path.read_text(encoding="utf-8"))["mcpServers"]) == {"outro"}
    path.write_text("{quebrado", encoding="utf-8")
    with pytest.raises(ValueError):
        mcp_server.register(path, "http://x")
    assert path.read_text(encoding="utf-8") == "{quebrado"
