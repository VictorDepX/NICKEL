"""Fotos na GUI, memória da última imagem, fila de turnos, controle do modelo e origem dos pedidos."""

from __future__ import annotations

import asyncio
import base64
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import call, run, say
from nickel.app import create_app
from nickel.core.agent import NO_VISION, Agent, Turn
from nickel.core.db import iso, utcnow
from nickel.core.llama_runtime import LlamaError
from nickel.evals import _png
from nickel.skills import build_registry

PNG = _png(220, 20, 20)


class FakeRuntime:
    def __init__(self, state: str = "ready", vision: bool | None = True, error: str = "") -> None:
        self._state, self.vision, self.error = state, vision, error
        self.calls: list[str] = []

    async def status(self):
        return {"state": self._state, "vision": self.vision, "idle_minutes": 20}

    async def ensure(self, *, vision=False):
        self.calls.append("ensure")
        if self.error:
            raise LlamaError(self.error)
        return self._state

    async def recall(self, system, tools, think):
        self.calls.append("recall")

    async def keep(self, system, tools, think):
        self.calls.append("keep")

    async def warm(self):
        self.calls.append("warm")

    async def stop(self):
        self.calls.append("stop")
        return True

    async def aclose(self):
        pass


@pytest.fixture
def client(services):
    with TestClient(create_app(services=services, background=False)) as test_client:
        yield test_client


def _events(services, kind: str) -> list[str]:
    return [event["status"] for event in reversed(services.audit.recent(200)) if event["kind"] == kind]


# ---------------------------------------------------------------- fotos
def test_image_reaches_the_model_and_comes_back_in_the_history(client, services, llm):
    llm.queue(say("Vermelho."))
    response = client.post("/api/chat", json={"text": "que cor é?", "images": [f"data:image/png;base64,{PNG}"]})
    assert response.status_code == 200 and response.json()["text"] == "Vermelho."
    assert llm.calls[0]["messages"][-1]["images"] == [PNG]

    message = client.get("/api/messages").json()[0]
    (attachment,) = message["attachments"]
    assert set(attachment) == {"type", "mime", "url"}  # o caminho no disco não sai na API
    media = client.get(attachment["url"])
    assert media.status_code == 200 and media.headers["content-type"] == "image/png"
    assert media.content == base64.b64decode(PNG)


def test_image_without_text_is_a_valid_message(client, llm):
    llm.queue(say("Um quadrado vermelho."))
    assert client.post("/api/chat", json={"text": "", "images": [PNG]}).status_code == 200
    assert "(imagem sem legenda)" in llm.calls[0]["messages"][-1]["content"]


@pytest.mark.parametrize(
    ("images", "message"),
    [
        (["não é base64!"], "Imagem inválida"),
        ([base64.b64encode(b"<svg onload=alert(1)>").decode()], "Formato não suportado"),
        ([PNG] * 5, "no máximo 4"),
        ("texto", "Imagem inválida"),
        ([base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * (8 * 1024 * 1024 + 9)).decode()], "grande demais"),
    ],
)
def test_bad_images_are_refused_before_anything_is_saved(client, services, llm, images, message):
    response = client.post("/api/chat", json={"text": "oi", "images": images})
    assert response.status_code == 422 and message in response.json()["detail"]
    assert not llm.calls and not list(services.settings.media_dir.glob("*"))


def test_media_only_serves_images_from_the_media_folder(client, services):
    services.settings.media_dir.mkdir(parents=True)
    (services.settings.media_dir / "wa-audio.ogg").write_bytes(b"x")
    (services.settings.data_dir / "segredo.png").write_bytes(b"x")
    for name in ("wa-audio.ogg", "nao-existe.png", "..%2Fsegredo.png", "..%5Csegredo.png"):
        assert client.get(f"/api/media/{name}").status_code == 404


def test_follow_up_still_sees_the_last_image(services, llm):
    agent = Agent(services, build_registry())
    services.settings.media_dir.mkdir(parents=True)
    path = services.settings.media_dir / "foto.png"
    path.write_bytes(base64.b64decode(PNG))
    attachment = {"type": "image", "path": str(path), "mime": "image/png"}
    llm.queue(call("reminder_list"), say("sem lembretes"), say("Uma foto."), *[say("ok")] * 4)

    run(agent.handle(Turn(channel="ui", text="quais meus lembretes?")))  # ação antes: ocupa mais de uma mensagem
    run(agent.handle(Turn(channel="ui", text="o que é?", images=[PNG], attachments=[attachment])))
    run(agent.handle(Turn(channel="ui", text="e a cor?")))
    with_image = [m for m in llm.calls[-1]["messages"] if m.get("images")]
    assert [m["role"] for m in with_image] == ["user"] and "o que é?" in with_image[0]["content"]

    run(agent.handle(Turn(channel="ui", text="pense nisso", think=True)))  # com think, o histórico vira texto
    assert llm.calls[-1]["messages"][-1]["images"] == [PNG]

    run(agent.handle(Turn(channel="ui", text="outra coisa")))
    assert not any(m.get("images") for m in llm.calls[-1]["messages"])  # saiu da janela


def test_model_without_vision_says_so_instead_of_failing(services, llm):
    services.llama = FakeRuntime(vision=False)
    agent = Agent(services, build_registry())
    reply = run(agent.handle(Turn(channel="ui", text="o que é?", images=[PNG])))
    assert reply.text == NO_VISION and not llm.calls


# ---------------------------------------------------------------- modelo sob demanda
def test_agent_turns_the_model_on_and_reports_failure(services, llm):
    services.llama = FakeRuntime(state="sleeping")
    agent = Agent(services, build_registry())
    llm.queue(say("oi"))
    assert run(agent.handle(Turn(channel="ui", text="oi"))).text == "oi"
    assert services.llama.calls == ["ensure", "recall", "keep"] and _events(services, "model") == ["waking"]

    services.llama = FakeRuntime(error="sem memória")
    reply = run(agent.handle(Turn(channel="ui", text="oi")))
    assert "sem memória" in reply.text and _events(services, "turn")[-1] == "error"


def test_model_buttons(client, services):
    assert client.post("/api/model/start").status_code == 409  # instalação sem gerenciador
    services.llama = FakeRuntime()
    assert client.post("/api/model/start").status_code == 202
    assert client.post("/api/model/stop").json() == {"stopped": True}
    assert services.llama.calls == ["warm", "stop"]


def test_a_resting_model_is_not_a_broken_connector(client, services):
    services.llama = FakeRuntime(state="off", vision=None)
    state = client.get("/api/state").json()
    (model,) = [c for c in state["connectors"] if c["id"] == "llm"]
    assert model["level"] == "ok" and "liga no próximo pedido" in model["detail"]
    assert state["llm"]["runtime"]["state"] == "off"


# ---------------------------------------------------------------- fila
def test_second_turn_is_announced_as_queued(services, llm):
    agent = Agent(services, build_registry())
    gate = asyncio.Event()
    answer = llm.chat

    async def slow(*args, **kwargs):
        await gate.wait()
        return await answer(*args, **kwargs)

    llm.chat = slow
    llm.queue(say("um"), say("dois"))

    async def scenario():
        first = asyncio.create_task(agent.handle(Turn(channel="whatsapp", text="a")))
        await asyncio.sleep(0.01)
        second = asyncio.create_task(agent.handle(Turn(channel="ui", text="b")))
        await asyncio.sleep(0.01)
        assert agent.busy
        gate.set()
        await asyncio.gather(first, second)

    run(scenario())
    turns = [(e["name"], e["status"], e["run_id"]) for e in reversed(services.audit.recent(100)) if e["kind"] == "turn"]
    assert [t[:2] for t in turns] == [("whatsapp", "start"), ("ui", "queued"), ("whatsapp", "done"), ("ui", "start"), ("ui", "done")]
    assert turns[1][2] == turns[3][2]  # mesma execução: a GUI sabe quando sai da fila


# ---------------------------------------------------------------- origem
def test_other_sites_cannot_write(client):
    evil = {"origin": "https://site.exemplo"}
    assert client.post("/voice/toggle", headers=evil).status_code == 403
    assert client.post("/voice/toggle", headers={"origin": "null"}).status_code == 403
    assert client.post("/voice/toggle", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert client.post("/voice/toggle", headers={"origin": "http://testserver"}).status_code == 200
    assert client.post("/voice/toggle").status_code == 200  # `nickel listen` e a bridge não mandam Origin
    assert client.get("/api/state", headers=evil).status_code == 200


# ---------------------------------------------------------------- lembretes
def _reminder(services, minutes: float, repeat: str = "none") -> int:
    return services.db.execute(
        "INSERT INTO reminders (text, due_at, repeat, status, created_at) VALUES (?, ?, ?, 'scheduled', ?)",
        ("regar as plantas", iso(utcnow() + timedelta(minutes=minutes)), repeat, iso(utcnow())),
    )


def test_fired_reminder_is_an_event_and_is_spoken(services):
    spoken: list[tuple[str, str]] = []

    async def speak(text, *, source):
        spoken.append((text, source))

    services.tts, services.speak = object(), speak
    reminder_id = _reminder(services, -1)

    async def scenario():
        assert await services.reminders.deliver_due() == [reminder_id]
        await asyncio.sleep(0)

    run(scenario())
    assert spoken == [("Lembrete: regar as plantas.", "reminder")]
    assert _events(services, "reminder") == ["delivered"]


def test_open_gui_counts_as_a_channel(services):
    services.whatsapp.ok = False
    reminder_id = _reminder(services, -1)

    async def scenario():
        assert await services.reminders.deliver_due() == []  # ninguém para avisar: tenta de novo depois
        queue = services.audit.subscribe()
        assert await services.reminders.deliver_due() == [reminder_id]
        services.audit.unsubscribe(queue)

    run(scenario())


def test_missed_reminder_is_announced_listed_and_dismissed(client, services):
    reminder_id = _reminder(services, -13 * 60)
    run(services.reminders.deliver_due())
    assert "Lembrete perdido: regar as plantas" in services.whatsapp.sent[0]
    (missed,) = client.get("/api/reminders/missed").json()
    assert missed["id"] == reminder_id and missed["due_local"]
    assert client.post(f"/api/reminders/{reminder_id}/dismiss").status_code == 200
    assert client.get("/api/reminders/missed").json() == []
    assert client.post(f"/api/reminders/{reminder_id}/dismiss").status_code == 404
