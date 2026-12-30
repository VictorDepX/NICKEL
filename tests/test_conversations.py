"""Conversas avulsas, resposta ao vivo, parar e refazer."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from conftest import StreamingFakeLLM, call, run, say
from nickel.app import create_app
from nickel.core.agent import STOPPED, Agent, Turn
from nickel.core.routines import RoutineStore
from nickel.core.stores import title_from
from nickel.skills import build_registry


@pytest.fixture
def client(services):
    with TestClient(create_app(services=services, background=False)) as test_client:
        yield test_client


def _new(client) -> str:
    return client.post("/api/conversations").json()["id"]


def _send(client, text: str, **extra) -> dict:
    response = client.post("/api/chat", json={"text": text, **extra})
    assert response.status_code == 200, response.text
    return response.json()


def _texts(client, conversation: str | None = None) -> list[str]:
    params = {"conversation": conversation} if conversation else {}
    return [m["content"] for m in client.get("/api/messages", params=params).json()]


def _prompt(services) -> str:
    return " ".join(str(m.get("content")) for m in services.llm.calls[-1]["messages"])


def test_a_new_conversation_has_its_own_history_and_title(client, services):
    services.llm.queue(say("Oi."), say("Boa ideia."))
    _send(client, "segredo da contínua")
    chat = _new(client)
    _send(client, "planejar a viagem ao Jalapão", conversation=chat)
    assert "segredo da contínua" not in _prompt(services)
    assert _texts(client, chat) == ["planejar a viagem ao Jalapão", "Boa ideia."]
    assert _texts(client) == ["segredo da contínua", "Oi."]
    [row] = client.get("/api/conversations").json()
    assert (row["id"], row["title"]) == (chat, "planejar a viagem ao Jalapão")


def test_title_is_cut_at_a_word():
    title = title_from("\n  Preciso de ajuda para comparar o financiamento da moto nova com o consórcio do banco")
    assert title == "Preciso de ajuda para comparar o financiamento da moto nova…"


def test_rename_export_and_delete(client, services):
    services.llm.queue(say("Feito."))
    chat = _new(client)
    _send(client, "oi", conversation=chat)
    assert client.patch(f"/api/conversations/{chat}", json={"title": "Moto"}).json()["title"] == "Moto"
    assert client.patch(f"/api/conversations/{chat}", json={"title": " "}).status_code == 422
    exported = client.get(f"/api/conversations/{chat}/export.md")
    assert exported.text.startswith("# Moto\n\n**Você** · ") and "Feito." in exported.text
    assert "Moto.md" in exported.headers["content-disposition"]
    assert client.delete(f"/api/conversations/{chat}").json() == {"deleted": True}
    assert client.get("/api/messages", params={"conversation": chat}).status_code == 404
    assert services.db.query("SELECT * FROM messages") == []


def test_search_ignores_accents_and_finds_the_middle_of_a_conversation(client, services):
    services.llm.queue(say("O consórcio não tem juros, mas tem taxa de administração."), say("Certo."))
    chat = _new(client)
    _send(client, "moto nova", conversation=chat)
    _send(client, "outra coisa")
    [hit] = client.get("/api/conversations/search", params={"q": "CONSORCIO juros"}).json()
    assert hit["conversation"] == chat and "consórcio" in hit["content"]
    [hit] = client.get("/api/conversations/search", params={"q": "outra"}).json()
    assert hit["conversation"] is None and hit["title"] == "Conversa contínua"
    assert client.get("/api/conversations/search", params={"q": " "}).json() == []


def test_redo_hides_the_old_version_from_screen_and_model(client, services):
    services.llm.queue(say("Resposta velha."), say("Resposta nova."))
    chat = _new(client)
    _send(client, "pergunta errada", conversation=chat)
    first = client.get("/api/messages", params={"conversation": chat}).json()[0]
    _send(client, "pergunta certa", conversation=chat, replace_id=first["id"])
    assert _texts(client, chat) == ["pergunta certa", "Resposta nova."]
    assert "errada" not in _prompt(services) and "velha" not in _prompt(services)
    assert len(services.db.query("SELECT * FROM messages")) == 4  # nada foi apagado


def test_redo_without_text_repeats_the_original_and_rejects_foreign_messages(client, services):
    services.llm.queue(say("A"), say("B"))
    chat = _new(client)
    _send(client, "conte uma história", conversation=chat)
    question, answer = client.get("/api/messages", params={"conversation": chat}).json()
    for payload in ({"replace_id": answer["id"], "conversation": chat}, {"replace_id": question["id"]}):
        assert client.post("/api/chat", json=payload).status_code == 404
    _send(client, "", conversation=chat, replace_id=question["id"])
    assert _texts(client, chat) == ["conte uma história", "B"]


def test_confirmation_belongs_to_the_conversation_that_asked(client, services):
    services.llm.queue(call("memory_save", key="cor", value="azul"), say("Não entendi."))
    chat = _new(client)
    _send(client, "guarda que gosto de azul", conversation=chat)
    _send(client, "sim")  # na conversa contínua: não confirma o que a outra pediu
    assert services.memory.all() == []
    _send(client, "sim", conversation=chat)
    assert services.memory.all()[0]["value"] == "azul"
    assert _texts(client, chat)[-1] == "Guardado: cor."


def _stream(client, **payload) -> list[dict]:
    with client.stream("POST", "/api/chat", json={**payload, "stream": True}) as response:
        return [json.loads(line) for line in response.iter_lines()]


def test_the_answer_arrives_in_pieces(client, services):
    services.llm = StreamingFakeLLM([say("Olá, Victor.")], [("reasoning", "hmm"), ("content", "Olá, "), ("content", "Victor.")])
    events = _stream(client, text="oi")
    assert [e["type"] for e in events] == ["start", "reset", "delta", "delta", "done"]
    assert "".join(e["text"] for e in events if e["type"] == "delta") == events[-1]["text"] == "Olá, Victor."


def test_a_failure_during_the_stream_is_reported(client, services):
    class Broken(StreamingFakeLLM):
        async def chat(self, *args, **kwargs):
            raise RuntimeError("quebrou")

    services.llm = Broken()
    assert _stream(client, text="oi")[-1] == {"type": "error", "detail": "quebrou"}


def test_stop_keeps_what_was_written_and_cancels_the_model(services):
    cancelled = []

    class Endless(StreamingFakeLLM):
        async def chat(self, messages, tools=None, options=None, on_delta=None):
            on_delta("content", "Era uma vez")
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled.append(True)
                raise

    services.llm = Endless()
    agent = Agent(services, build_registry())

    async def scenario():
        turn = asyncio.create_task(agent.handle(Turn(channel="ui", text="história")))
        await asyncio.sleep(0.05)
        assert agent.stop("outro") is False
        assert agent.stop() is True
        return await asyncio.wait_for(turn, 2)

    reply = run(scenario())
    assert reply.stopped and reply.text == f"Era uma vez\n\n{STOPPED}"
    assert cancelled == [True]
    assert services.conversations.recent(5)[-1].content == reply.text
    assert agent.stop() is False


@pytest.fixture
def spaces(services):
    folder = services.settings.workspaces_dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "codigo.md").write_text("---\nname: Código\nkeywords: [bug, deploy]\n---\nSeja direto.\n", encoding="utf-8")
    (folder / "rpg.md").write_text("---\nname: RPG\nkeywords: [dado, monstro]\n---\nNarre.\n", encoding="utf-8")
    services.workspaces.refresh()


def test_conversations_are_filed_like_projects(client, services, spaces):
    chat = _new(client)
    reply = _send(client, "tem um bug no deploy", conversation=chat)
    assert reply["workspace"] == "codigo"
    assert [m["workspace"] for m in client.get("/api/messages", params={"conversation": chat}).json()] == ["codigo", "codigo"]

    chosen = client.post("/api/conversations", params={"workspace": "rpg"}).json()
    assert (chosen["workspace"], chosen["fixed"]) == ("rpg", 1)
    assert _send(client, "tem um bug no deploy", conversation=chosen["id"])["workspace"] == "rpg"  # a escolha do usuário vale

    assert {row["id"] for row in client.get("/api/conversations").json()} == {chat, chosen["id"]}
    assert [row["id"] for row in client.get("/api/conversations", params={"workspace": "codigo"}).json()] == [chat]
    info = client.get("/api/workspaces").json()
    assert info["auto"] is True
    assert {item["id"]: item["conversations"] for item in info["items"]} == {"geral": 0, "codigo": 1, "rpg": 1}


def test_moving_a_conversation_and_giving_the_choice_back(client, services, spaces):
    chat = _new(client)
    _send(client, "tem um bug no deploy", conversation=chat)
    row = client.patch(f"/api/conversations/{chat}", json={"workspace": "rpg"}).json()
    assert (row["workspace"], row["fixed"], row["title"]) == ("rpg", 1, "tem um bug no deploy")
    assert client.patch(f"/api/conversations/{chat}", json={"workspace": "nada"}).status_code == 404
    row = client.patch(f"/api/conversations/{chat}", json={"auto": True}).json()
    assert (row["workspace"], row["fixed"]) == ("rpg", 0)


def test_redo_in_another_workspace(client, services, spaces):
    _send(client, "me ajuda com isso")
    question = client.get("/api/messages").json()[0]["id"]
    assert _send(client, "", replace_id=question, workspace="codigo")["workspace"] == "codigo"
    assert client.get("/api/state").json()["workspace"] == "codigo"
    assert client.get("/api/messages", params={"workspace": "geral"}).json() == []
    question = client.get("/api/messages").json()[0]["id"]
    assert _send(client, "", replace_id=question)["workspace"] == "codigo"  # repetir fica no mesmo
    assert client.post("/api/chat", json={"text": "oi", "workspace": "nada"}).status_code == 404


def test_old_messages_show_the_workspace_of_their_conversation(client, services, spaces):
    services.db.execute(
        "INSERT INTO messages (conversation, channel, role, content, created_at) VALUES ('rpg', 'ui', 'assistant', 'antiga', '2026-10-01')"
    )
    assert client.get("/api/messages", params={"workspace": "rpg"}).json()[0]["workspace"] == "rpg"


def test_a_routine_lives_in_the_workspace_of_its_request(client, services, spaces):
    services.routines = RoutineStore(services.db, "America/Sao_Paulo")
    row = client.post("/api/routines", json={"title": "Revisão", "prompt": "liste cada bug do deploy", "time": "08:00", "days": "01234"})
    assert row.status_code == 201 and row.json()["workspace"] == "codigo"


def test_whatsapp_replies_name_the_workspace(services, spaces):
    from nickel.channels.whatsapp import WhatsAppChannel

    from conftest import FakeWhatsApp

    services.whatsapp = FakeWhatsApp()
    channel = WhatsAppChannel(services, Agent(services, build_registry()))
    services.llm.queue(say("Veja o log."))
    run(channel.handle_inbound({"id": "1", "type": "chat", "body": "tem um bug no deploy"}))
    assert services.whatsapp.sent == ["_Código_\nVeja o log."]
    assert services.conversations.recent(1, "codigo")[0].content == "Veja o log."  # o rótulo não entra no histórico
