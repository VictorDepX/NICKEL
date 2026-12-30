"""Memória viva: o mapa das notas e o rastro de cada leitura."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from nickel.app import create_app
from nickel.core.agent import Agent, Turn
from nickel.core.graph import KnowledgeGraph
from nickel.core.index import SearchIndex
from nickel.core.library import Library
from nickel.skills import build_registry
from conftest import call, run, say

NOTES = {
    "RPG/Teja.md": "---\ntags: [pnj]\n---\nTeja trabalha na [[Salga]] de Remanso.",
    "RPG/Salga.md": "Fábrica de salga de Remanso, com turno da noite.",
    "Estudos/Normalização.md": "Formas normais e dependência funcional.",
}


@pytest.fixture
def connected(services, settings, vault):
    for ref, text in NOTES.items():
        path = vault / ref
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    graph = KnowledgeGraph.__new__(KnowledgeGraph)
    graph._use({"links": {"RPG/Teja.md": ["RPG/Salga.md"], "RPG/Fora.md": ["RPG/Teja.md"]}, "summaries": {}, "labelled": [], "stamp": "x"})
    services.library = Library(settings, services.obsidian, services.audit, index=SearchIndex(":memory:"), graph=graph)
    run(services.library.sync_notes())
    return services


def _notes_events(services):
    return [(e["status"], e["detail"], e["run_id"]) for e in reversed(services.audit.recent(200)) if e["kind"] == "notes"]


def test_map_lists_searchable_notes_and_links_between_them(connected):
    drawn = connected.library.map()
    refs = [note["ref"] for note in drawn["notes"]]
    assert set(NOTES) <= set(refs) and refs == sorted(refs)
    assert all(note["chunks"] >= 1 for note in drawn["notes"])
    # A ligação vinda de uma nota fora da busca não aparece.
    assert [{refs[a], refs[b]} for a, b in drawn["links"]] == [{"RPG/Teja.md", "RPG/Salga.md"}]


def test_a_turn_leaves_the_trail_of_what_it_read(connected, llm):
    llm.queue(call("notes_search", query="Teja"), call("notes_read", note="Salga"), call("notes_links", note="Salga"), say("Na salga."))
    run(Agent(connected, build_registry()).handle(Turn(channel="ui", text="Onde a Teja trabalha?")))
    events = _notes_events(connected)
    assert [status for status, _, _ in events] == ["compared", "found", "read", "linked"]
    compared, found, read, linked = (detail for _, detail, _ in events)
    assert compared["notes"] == len(connected.library.map()["notes"]) and compared["near"] == []  # sem o modelo de busca
    assert {"ref": "RPG/Teja.md", "whole": True} in found["hits"]
    assert read == {"ref": "RPG/Salga.md", "part": 1, "parts": 1}
    assert linked == {"ref": "RPG/Salga.md", "refs": ["RPG/Teja.md"]}
    readings = connected.audit.readings()
    assert readings[0]["run_id"] == events[0][2] and readings[0]["text"] == "Onde a Teja trabalha?"


def test_near_goes_from_the_farthest_to_the_closest(connected, monkeypatch):
    monkeypatch.setattr(connected.library.index, "closeness", lambda source, vector: {"a": 0.80, "b": 0.90, "c": 0.85})
    assert connected.library._near(object(), None) == [("b", 100), ("c", 50), ("a", 0)]
    assert connected.library._near(object(), lambda ref: ref != "b") == [("c", 100), ("a", 0)]
    assert connected.library._near(None, None) == []


def test_map_routes(connected, settings):
    with TestClient(create_app(settings, connected, background=False)) as client:
        assert len(client.get("/api/notes/map").json()["links"]) == 1
        assert client.get("/api/notes/readings").json() == []
        connected.library = None
        assert client.get("/api/notes/map").json() == {"notes": [], "links": []}
