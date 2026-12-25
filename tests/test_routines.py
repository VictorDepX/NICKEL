"""Rotinas: horários, novas tentativas e desligar o modelo no fim."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from conftest import call, run, say
from nickel.app import create_app
from nickel.core import routines
from nickel.core.agent import Agent, Turn
from nickel.core.db import iso
from nickel.core.llm import LLMError
from nickel.core.routines import EVERY_DAY, RoutineRunner, RoutineStore, next_slot
from nickel.skills import build_registry

TZ = ZoneInfo("America/Sao_Paulo")
WEDNESDAY_8H = datetime(2026, 12, 23, 8, 0, tzinfo=TZ)


class FakeLlama:
    def __init__(self, state="off") -> None:
        self.now, self.stopped, self.vision = state, 0, None

    async def state(self):
        return self.now

    async def ensure(self, *, vision=False):
        self.now = "ready"
        return "ready"

    async def recall(self, *_):
        pass

    async def keep(self, *_):
        pass

    async def recover(self):
        return False

    async def stop(self):
        self.now, self.stopped = "off", self.stopped + 1
        return True


@pytest.fixture
def runner(services, monkeypatch) -> RoutineRunner:
    services.routines = RoutineStore(services.db, "America/Sao_Paulo")
    services.llama = FakeLlama()
    runner = RoutineRunner(services, Agent(services, build_registry()))
    runner.clock = WEDNESDAY_8H - timedelta(hours=1)
    monkeypatch.setattr(routines, "utcnow", lambda: runner.clock)
    return runner


def _create(runner, **changes):
    return runner.store.create({"title": "Briefing", "prompt": "Resuma meus lembretes", "time": "8:00", **changes}, "geral")


def _at(runner, **after):
    """Horas em que a rotina roda, olhando a cada minuto por `after`."""
    end, seen = runner.clock + timedelta(**after), []
    while runner.clock < end:
        for routine, slot in runner.due(runner.store.now()):
            seen.append(runner.clock.strftime("%d %H:%M"))
            run(runner.execute(routine, slot))
        runner.clock += timedelta(minutes=1)
    return seen


def test_runs_once_a_day_in_its_own_conversation_and_turns_the_model_off(runner, services):
    services.llm.queue(say("Nada para hoje."), say("Dentista às 15h."))
    routine = _create(runner)
    assert _at(runner, hours=30) == ["23 08:00", "24 08:00"]
    chat = runner.store.get(routine["id"])["chat"]
    assert services.conversations.get(chat)["title"] == "Briefing"
    assert [m.content for m in services.conversations.recent(10, chat)][-1] == "Dentista às 15h."
    assert services.conversations.recent(10) == []  # não se repete na contínua
    assert services.llama.stopped == 2
    assert services.whatsapp.sent[0] == "Briefing: Nada para hoje."


def test_a_model_already_in_use_stays_on(runner, services):
    services.llama.now = "ready"
    run(runner.execute(_create(runner)))
    assert services.llama.stopped == 0


def test_only_on_the_chosen_days_and_when_enabled(runner):
    _create(runner, days="01234", title="Úteis")
    _create(runner, enabled=False)
    assert _at(runner, days=6) == ["23 08:00", "24 08:00", "25 08:00", "28 08:00"]


def test_a_late_start_still_runs_but_not_after_the_window(runner):
    _create(runner)
    runner.clock = WEDNESDAY_8H + timedelta(hours=2, minutes=59)
    assert _at(runner, minutes=2) == ["23 10:59"]
    runner.clock = WEDNESDAY_8H + timedelta(days=1, hours=3, minutes=1)
    assert _at(runner, minutes=30) == []


def test_creating_after_the_time_waits_for_tomorrow(runner):
    runner.clock = WEDNESDAY_8H + timedelta(minutes=5)
    routine = _create(runner)
    assert _at(runner, hours=2) == []
    assert routine["next_run"] == iso(WEDNESDAY_8H + timedelta(days=1))


def test_retries_until_the_model_can_start_and_then_gives_up(runner, services):
    class Broken:
        async def chat(self, *args, **kwargs):
            raise LLMError("sem RAM")

    services.llm = Broken()
    routine = _create(runner)
    tries = _at(runner, hours=5)
    assert tries[:3] == ["23 08:00", "23 08:10", "23 08:20"] and tries[-1] == "23 11:00"
    row = runner.store.get(routine["id"])
    assert row["last_status"] == "error" and "sem RAM" in row["last_detail"]
    assert len(services.conversations.recent(50, row["chat"])) == 2
    assert len(services.whatsapp.sent) == 1 and "não rodou" in services.whatsapp.sent[0]


def test_next_slot_skips_days():
    routine = {"time": "08:00", "days": "0", "enabled": True}
    assert next_slot(routine, WEDNESDAY_8H) == datetime(2026, 12, 28, 8, 0, tzinfo=TZ)


def test_routes_and_validation(services):
    services.routines = RoutineStore(services.db, "America/Sao_Paulo")
    with TestClient(create_app(services=services, background=False)) as client:
        good = {"title": "Briefing", "prompt": "Resuma", "time": "8:05"}
        for bad in ({"title": " "}, {"time": "25:00"}, {"days": "9"}):
            assert client.post("/api/routines", json={**good, **bad}).status_code == 422
        row = client.post("/api/routines", json=good).json()
        assert (row["time"], row["days"], row["enabled"]) == ("08:05", EVERY_DAY, True)
        assert client.patch(f"/api/routines/{row['id']}", json={"enabled": False}).json()["next_run"] is None
        assert client.delete(f"/api/routines/{row['id']}").json() == {"deleted": True}
        assert client.get("/api/routines").json() == []


def test_the_model_needs_a_yes_to_create_a_routine(services):
    services.routines = RoutineStore(services.db, "America/Sao_Paulo")
    agent = Agent(services, build_registry())
    services.llm.queue(call("routine_create", title="Notícias", prompt="Pesquise notícias de TI", time="18:30", days="dias_uteis"))
    reply = run(agent.handle(Turn(channel="ui", text="todo dia útil às 18:30 me traga notícias de TI")))
    assert reply.text == "Confirma: criar a rotina 'Notícias', nos dias úteis às 18:30: Pesquise notícias de TI? Responda sim ou não."
    assert services.routines.all() == []
    run(agent.handle(Turn(channel="ui", text="sim")))
    assert services.routines.all()[0]["days"] == "01234"
