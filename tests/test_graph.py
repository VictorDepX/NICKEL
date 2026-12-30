"""Grafo das notas: montagem pelo Graphify, vizinhas na busca, caminho entre notas."""

from __future__ import annotations

import json
import subprocess

import pytest

from nickel.core import library as library_module
from nickel.core.agent import Agent, Turn
from nickel.core.graph import KnowledgeGraph, headline
from nickel.core.index import Chunk, SearchIndex
from nickel.core.library import Library, note_body
from nickel.skills import build_registry

from conftest import call, run, say
from test_library import write

NOTES = {
    "RPG/Miúda.md": "---\ntags: [pnj]\naliases: [Micaela]\n---\n# Miúda\nContrabandista presa há quatro anos. A filha é [[Teja]].",
    "RPG/Teja.md": "---\ntags: [pnj]\nsummary: Turno da noite na salga; D&D 5e.\n---\n# Teja\nCabelo preso num lenço.",
    "RPG/Salga.md": "# Salga\n> [!info] Local\nGalpão de tanques onde trabalha [[RPG/Teja|a moça]].",
    "Diário/hoje.md": "Pensei na [[Miúda]] hoje.",
    "Solta.md": "Nada a ver com o resto.",
}


def graph_of(links: dict[str, list[str]]) -> KnowledgeGraph:
    graph = KnowledgeGraph.__new__(KnowledgeGraph)
    graph._use({"links": links, "summaries": {}, "labelled": [], "stamp": "x"})
    return graph


@pytest.fixture
def connected(services, vault) -> Library:
    """Vault de teste com o grafo montado pelo Graphify de verdade."""
    pytest.importorskip("graphify")
    for name, text in NOTES.items():
        write(vault, name, text)
    settings = services.settings.with_overrides(obsidian_search_exclude=("Diário",))
    graph = KnowledgeGraph(settings.data_dir / "grafo")
    services.library = Library(settings, services.obsidian, services.audit, index=SearchIndex(":memory:"), graph=graph)
    run(services.library.sync_notes())
    assert run(services.library.update_graph())
    return services.library


# ------------------------------------------------------------------ montagem
def test_graph_reads_links_without_touching_the_vault(connected, vault):
    assert connected.graph.links["RPG/Miúda.md"] == {"RPG/Teja.md"}
    assert connected.graph.links["RPG/Salga.md"] == {"RPG/Teja.md"}
    assert connected.graph.around["RPG/Teja.md"] == {"RPG/Miúda.md", "RPG/Salga.md"}
    assert connected.graph.summaries["RPG/Teja.md"] == "Turno da noite na salga; D&D 5e."  # sem o &amp; do Graphify
    assert sorted(path.name for path in vault.iterdir()) == [".obsidian", "00 Processos", "Diário", "Home.md", "RPG", "Solta.md"]
    assert connected.status()["links"] == connected.graph.counts()["links"] == 3


def test_graph_is_rebuilt_only_when_a_note_changes(connected, vault):
    assert not run(connected.update_graph())
    (vault / "RPG/Salga.md").unlink()
    run(connected.sync_notes())
    assert run(connected.update_graph())
    assert connected.graph.around["RPG/Teja.md"] == {"RPG/Miúda.md"}
    assert KnowledgeGraph(connected.graph.folder).links == connected.graph.links  # sobrevive a reiniciar


def test_build_hides_the_keys_and_leaves_the_users_skill_alone(tmp_path, monkeypatch):
    seen = {}

    def fake(command, **options):
        seen.update(options, command=command)
        return subprocess.CompletedProcess(command, 1, "", "quebrou")

    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "segredo")
    monkeypatch.setenv("GEMINI_API_KEY", "segredo")
    monkeypatch.setattr(subprocess, "run", fake)
    graph = KnowledgeGraph(tmp_path / "grafo")
    with pytest.raises(RuntimeError, match="quebrou"):
        graph.build(tmp_path, "x")
    assert "segredo" not in seen["env"].values() and "PATH" in seen["env"]
    assert seen["env"]["GRAPHIFY_NO_AUTO_REFRESH"] == "1" and seen["env"]["GRAPHIFY_BACKEND"] == "none"
    assert seen["env"]["GRAPHIFY_OUT"] == str((tmp_path / "grafo").resolve())


def test_a_failed_build_keeps_the_old_graph_and_does_not_insist(connected, vault, monkeypatch):
    before, attempts = connected.graph.links, []

    def broken(*_args):
        attempts.append(1)
        raise RuntimeError("sem memória")

    write(vault, "Nova.md", "[[Teja]]")
    run(connected.sync_notes())
    monkeypatch.setattr(connected.graph, "build", broken)
    assert not run(connected.update_graph()) and not run(connected.update_graph())
    assert len(attempts) == 1 and connected.graph.links == before
    assert connected.audit.recent(1)[0]["status"] == "error"


def test_build_waits_for_memory_and_for_the_agent(connected, vault, monkeypatch):
    write(vault, "Nova.md", "[[Teja]]")
    run(connected.sync_notes())
    free, waits = [0, 10**12], []

    async def sleep(seconds):
        waits.append(seconds)
        free.pop(0) if len(free) > 1 else setattr(connected, "busy", lambda: False)

    monkeypatch.setattr(library_module, "free_ram", lambda: free[0])
    monkeypatch.setattr(library_module.asyncio, "sleep", sleep)
    connected.busy = lambda: len(waits) == 1
    assert run(connected.update_graph()) and waits == [30, 1]


def test_unreadable_graph_is_ignored(tmp_path):
    (tmp_path / "notas.json").write_text("{quebrado", encoding="utf-8")
    assert not KnowledgeGraph(tmp_path).ready
    (tmp_path / "notas.json").write_text("[]", encoding="utf-8")
    assert not KnowledgeGraph(tmp_path).ready


# ------------------------------------------------------------------ vizinhas e caminho
def test_neighbors_prefer_direct_links_over_indexes():
    everything = [f"n{i}" for i in range(40)]
    graph = graph_of({"índice": ["a", "b", *everything], "a": ["b"]})
    near = graph.neighbors(["a"], limit=2)
    assert [(item.ref, item.via) for item in near] == [("b", "a"), ("índice", "a")]
    assert [item.ref for item in graph.neighbors(["a"], accept=lambda ref: ref != "b")] == ["índice"]
    assert graph.neighbors(["não existe"]) == []


def test_closeness_breaks_ties():
    graph = graph_of({"a": ["x", "y", "z"]})
    assert [item.ref for item in graph.neighbors(["a"], closeness={"x": 0.7, "y": 0.7, "z": 0.9})] == ["z", "x", "y"]


def test_path_avoids_the_index_that_links_everything():
    graph = graph_of({"índice": ["a", "d", *(f"n{i}" for i in range(60))], "a": ["b"], "b": ["d"]})
    assert graph.path("a", "d") == ["a", "b", "d"]
    assert graph.path("a", "a") == ["a"] and graph.path("a", "fora") == []


def test_headline_skips_labels_and_markup():
    text = "lore, character\n\n> [!info] Character · [[Cradle]]\n> Anciã de [[Kestrel's Bounty|Kestrel]], **consultada** por todos."
    assert headline(text, skip_labels=True) == "Anciã de Kestrel, consultada por todos."
    assert headline("# Título\n") == ""


# ------------------------------------------------------------------ busca e ferramentas
def test_search_brings_the_linked_note(connected, services, llm):
    llm.queue(call("notes_search", query="contrabandista presa"), say("Na salga (Teja)."))
    run(Agent(services, build_registry()).handle(Turn(channel="ui", text="onde trabalha a filha da contrabandista?")))
    data = json.loads(llm.calls[1]["messages"][-1]["content"])["data"]
    assert [item["note"] for item in data["results"]] == ["RPG/Miúda"]
    assert data["linked"] == ["Teja: Turno da noite na salga; D&D 5e. (ligada a Miúda)"]  # e não a do Diário, excluída


def test_folder_filter_also_limits_the_linked_notes(connected, vault):
    write(vault, "Casa/Porta.md", "A porta azul da [[Miúda]].")
    run(connected.sync_notes())
    assert run(connected.update_graph())
    assert [item.ref for item in run(connected.explore_notes("porta azul")).linked] == ["RPG/Miúda.md"]
    assert run(connected.explore_notes("porta azul", folder="Casa")).linked == []


def test_links_tool_shows_both_directions_and_the_path(connected, services, llm):
    llm.queue(call("notes_links", note="Teja"), call("notes_links", note="miúda", to="Salga"), call("notes_links", note="Teja", to="Solta"), say("ok"))
    run(Agent(services, build_registry()).handle(Turn(channel="ui", text="o que tem a ver com a Teja?")))
    around, path, none = (json.loads(llm.calls[n]["messages"][-1]["content"]) for n in (1, 2, 3))
    assert around["data"]["linked"] == [
        "citada por Salga: Galpão de tanques onde trabalha a moça.",
        "citada por Miúda: Contrabandista presa há quatro anos. A filha é Teja.",  # tem outro link: pesa menos
    ]
    assert path["summary"] == "Miúda → Teja → Salga."
    assert none["ok"] and none["data"] == {"path": []}


def test_without_a_graph_nothing_changes(services, llm, vault):
    write(vault, "Miúda.md", "Contrabandista. [[Teja]]")
    names = {tool["function"]["name"] for tool in build_registry().schemas(services, None)}
    assert "notes_search" in names and "notes_links" not in names
    llm.queue(call("notes_search", query="contrabandista"), say("ok"))
    run(Agent(services, build_registry()).handle(Turn(channel="ui", text="quem é?")))
    assert "linked" not in json.loads(llm.calls[1]["messages"][-1]["content"])["data"]
    assert not run(services.library.update_graph())


def test_links_stay_off_the_cloud_model(connected, services):
    names = {tool["function"]["name"] for tool in build_registry().schemas(services, None, cloud=True)}
    assert "notes_links" not in names


# ------------------------------------------------------------------ resumo no índice
def test_summary_is_searchable_and_old_indexes_are_updated(services, vault, tmp_path):
    assert note_body("---\ntags: [a]\nsummary: Um resumo.\n---\nCorpo") == "a\n\nUm resumo.\n\nCorpo"
    path = write(vault, "Loja.md", "---\nsummary: Conserto de bicicletas.\n---\nAberta aos sábados.")
    info, index = path.stat(), SearchIndex(tmp_path / "i.db")
    index.put("note", "Loja.md", "Loja", [Chunk("", "Aberta aos sábados.")], mtime_ns=info.st_mtime_ns, size=info.st_size)
    index.close()
    index = SearchIndex(tmp_path / "i.db")
    library = Library(services.settings, services.obsidian, services.audit, index=index)
    assert run(library.search_notes("bicicleta"))[0].title == "Loja"
    assert not index.format_changed("note", library_module.NOTE_FORMAT)  # só na primeira vez


def test_closeness_uses_the_best_chunk():
    np = pytest.importorskip("numpy")
    index = SearchIndex(":memory:")
    index.put("note", "a", "a", [Chunk("", "um"), Chunk("", "dois")])
    index.put("note", "b", "b", [Chunk("", "três")])
    vectors = [np.array(v, dtype=np.float32).tobytes() for v in ([1, 0], [0, 1], [0.6, 0.8])]
    index.set_vectors(zip([row[0] for row in index.without_vector(9)], vectors))
    near = index.closeness("note", np.array([0, 1], dtype=np.float32))
    assert near == {"a": 1.0, "b": pytest.approx(0.8)}
