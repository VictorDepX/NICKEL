"""Índice, busca nas notas e memória por relevância."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

import numpy as np
import pytest

from nickel.core import library as library_module
from nickel.core.agent import Agent, Turn, should_search_notes
from nickel.core.embedder import Embedder
from nickel.core.index import Chunk, SearchIndex, keywords, split_chunks
from nickel.core.library import MEMORY_LIMIT, Library, note_body, paginate, snippet
from nickel.core.tokens import estimate_tokens
from nickel.skills import build_registry

from conftest import call, run, say

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "memorias.json").read_text(encoding="utf-8"))
_CONCEPTS = [{"gato", "felino", "bichano"}, {"carro", "automóvel", "veículo"}, {"música", "canção", "disco"}, {"multa", "penalidade"}]


class FakeEmbedder:
    """Um eixo por conceito: sinônimos ficam perto, o resto fica no eixo "outros"."""

    model_id = "fake"
    ready = True
    downloaded = True

    def __init__(self) -> None:
        self.calls = 0

    def _vector(self, text: str) -> np.ndarray:
        words = set(keywords(text))
        vector = np.array([float(bool(words & concept)) for concept in _CONCEPTS] + [0.2], dtype=np.float32)
        return vector / np.linalg.norm(vector)

    def query(self, text):
        return self._vector(text)

    def passages(self, texts):
        self.calls += len(texts)
        return [self._vector(text).tobytes() for text in texts]

    def release_if_idle(self, _seconds):
        return False


def write(vault: Path, name: str, text: str) -> Path:
    path = vault / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def semantic(services) -> Library:
    services.library = Library(services.settings, services.obsidian, services.audit, embedder=FakeEmbedder(), index=SearchIndex(":memory:"))
    return services.library


# ------------------------------------------------------------------ trechos
def test_chunks_follow_headings_and_keep_the_path():
    chunks = split_chunks("intro\n# Contrato\n## Multa\n2% ao mês\n```\n# não é título\n```\n# Fim\ntchau")
    assert [chunk.heading for chunk in chunks] == ["", "Contrato › Multa", "Fim"]
    assert "# não é título" in chunks[1].text


def test_long_sections_are_split_without_losing_text():
    words = " ".join(f"palavra{n}" for n in range(2000))
    text = f"# A\n{words}\n\n" + "\n\n".join(f"parágrafo {n} " * 20 for n in range(30))
    chunks = split_chunks(text)
    assert max(len(chunk.text) for chunk in chunks) <= 1500
    joined = " ".join(chunk.text for chunk in chunks)
    assert joined.split() == text.removeprefix("# A\n").split()


def test_empty_notes_and_bare_headings_are_still_found(services, vault):
    write(vault, "Orçamento catraca.md", "")
    write(vault, "Lista.md", "# Pendências\n## Trocar torneira\n## Comprar tinta\nazul")
    assert run(services.library.search_notes("catraca"))[0].title == "Orçamento catraca"
    assert run(services.library.search_notes("torneira"))[0].heading == "Pendências › Trocar torneira"


def test_frontmatter_tags_become_searchable_text():
    assert note_body("---\ntags: [rpg, horror]\naliases: [Farol]\ntype: x\n---\nCorpo") == "rpg, horror, Farol\n\nCorpo"
    assert note_body("Corpo") == "Corpo"


# ------------------------------------------------------------------ índice
def test_words_ignore_accents_and_inflection(services, vault):
    write(vault, "Casa.md", "As MULTAS de condomínio e a manutenção do portão.")
    for query in ("multa condominio", "manutencao", "condomínios"):
        assert [hit.title for hit in run(services.library.search_notes(query))] == ["Casa"], query
    assert run(services.library.search_notes("de a o que")) == []  # só palavras vazias
    assert run(services.library.search_notes('") OR 1=1 --')) == []  # sintaxe do FTS5 na pergunta


def test_meaning_finds_what_words_miss(semantic, vault):
    write(vault, "Pets.md", "O felino dorme na janela.")
    write(vault, "Garagem.md", "Trocar o óleo do automóvel.")
    run(semantic.sync_notes())
    assert run(semantic.search_notes("bichano")) == []  # sem vetores ainda, só palavras
    assert run(semantic.embed_pending()) == semantic.status()["chunks"]
    assert run(semantic.search_notes("bichano"))[0].title == "Pets"
    assert semantic.status()["state"] == "ready"


def test_changed_removed_and_moved_notes(semantic, vault):
    path = write(vault, "Pets.md", "# Um\nO felino dorme.\n# Dois\nComprar ração.")
    run(semantic.sync_notes())
    run(semantic.embed_pending())
    before = semantic.embedder.calls
    path.write_text("# Um\nO felino dorme.\n# Dois\nComprar areia.", encoding="utf-8")
    os.utime(path, ns=(time.time_ns(), time.time_ns() + 10**9))
    run(semantic.sync_notes())
    assert [c.text for c in semantic.index.chunks("note", "Pets.md")] == ["O felino dorme.", "Comprar areia."]
    assert any(hit.by_words for hit in run(semantic.search_notes("areia")))
    assert not any(hit.by_words for hit in run(semantic.search_notes("ração")))
    run(semantic.embed_pending())
    assert semantic.embedder.calls == before + 1  # o trecho que não mudou manteve o vetor
    path.unlink()
    run(semantic.sync_notes())
    assert "Pets" not in {hit.title for hit in run(semantic.search_notes("areia"))}


def test_missing_vault_keeps_the_index(services, vault, tmp_path):
    write(vault, "Casa.md", "portão azul")
    run(services.library.sync_notes())
    vault.rename(tmp_path / "fora")
    run(services.library.sync_notes())
    assert services.library.index.counts("note")["documents"] == 3


def test_excluded_and_hidden_folders_stay_out(services, vault):
    write(vault, "Pessoal/Diário/hoje.md", "segredo lilás")
    write(vault, "Pessoal/ok.md", "assunto lilás")
    write(vault, ".trash/velha.md", "lilás apagada")
    library = Library(services.settings.with_overrides(obsidian_search_exclude=("pessoal\\Diario",)), services.obsidian, services.audit, index=SearchIndex(":memory:"))
    assert [hit.title for hit in run(library.search_notes("lilás"))] == ["ok"]


def test_one_long_note_does_not_fill_the_results(services, vault):
    write(vault, "Livro.md", "\n".join(f"# Cap {n}\ndragão {n}" for n in range(30)))
    write(vault, "Ideia.md", "um dragão pequeno")
    hits = run(services.library.search_notes("dragão"))
    assert [hit.title for hit in hits].count("Livro") == 2 and "Ideia" in {hit.title for hit in hits}


def test_index_is_rebuilt_when_corrupted_but_not_when_locked(tmp_path):
    path = tmp_path / "index.db"
    path.write_bytes(b"isto nao e um banco" * 100)
    index = SearchIndex(path)
    index.put("note", "a", "a", [Chunk("", "texto")])
    index.close()
    assert SearchIndex(path).counts("note")["documents"] == 1

    def locked(self):
        raise sqlite3.OperationalError("database is locked")

    original = SearchIndex._connect
    SearchIndex._connect = locked
    try:
        with pytest.raises(sqlite3.OperationalError):
            SearchIndex(path)
    finally:
        SearchIndex._connect = original
    assert SearchIndex(path).counts("note")["documents"] == 1


def test_background_indexing_waits_for_memory_and_for_the_agent(semantic, vault, monkeypatch):
    write(vault, "Pets.md", "O felino.")
    run(semantic.sync_notes())
    free, waits = [0, 10**12], []
    monkeypatch.setattr(library_module, "free_ram", lambda: free[0])

    async def sleep(seconds):
        waits.append(seconds)
        free.pop(0) if len(free) > 1 else setattr(semantic, "busy", lambda: False)

    monkeypatch.setattr(library_module.asyncio, "sleep", sleep)
    semantic.busy = lambda: len(waits) == 1
    assert run(semantic.embed_pending()) == 3 and waits == [30, 1]


def test_new_embedding_model_discards_old_vectors(semantic, vault):
    write(vault, "Pets.md", "O felino.")
    run(semantic.sync_notes())
    run(semantic.embed_pending())
    semantic.index.use_model("outro")
    assert semantic.status()["pending"] == semantic.status()["chunks"]


def test_embedding_failure_falls_back_to_words(semantic, vault):
    write(vault, "Pets.md", "O felino.")

    def broken(_text):
        raise RuntimeError("sem memória")

    semantic.embedder.query = broken
    assert run(semantic.search_notes("felino"))[0].title == "Pets"
    assert semantic.audit.recent(5)[0]["kind"] == "index" and semantic.status()["error"] == "sem memória"


# ------------------------------------------------------------------ ferramentas
def test_notes_tools_search_and_read(services, llm, vault):
    write(vault, "RPG/Farol.md", "# Farol\nO vilão é Anselmo.\n" + "linha comprida de texto\n" * 900)
    llm.queue(call("notes_search", query="vilão"), call("notes_read", note="[[farol]]", part=2), say("É o Anselmo (Farol)."))
    run(Agent(services, build_registry()).handle(Turn(channel="ui", text="quem é o vilão?")))
    search = json.loads(llm.calls[1]["messages"][-1]["content"])
    assert search["data"]["results"][0] == {"note": "RPG/Farol", "section": "Farol", "text": search["data"]["results"][0]["text"]}
    assert "Anselmo" in search["data"]["results"][0]["text"]
    read = json.loads(llm.calls[2]["messages"][-1]["content"])
    assert read["ok"] and read["data"]["part"] == 2 and read["data"]["parts"] > 1


def test_short_notes_go_whole_and_only_once(services, llm, vault):
    write(vault, "Vessa.md", "---\ntags: [lore]\n---\n# Vessa\nRecruta do mês 19.\n## Por que importa\nBrilhou na infiltração do mês 23.")
    llm.queue(call("notes_search", query="recruta"), call("notes_search", query="recruta mês"), say("Na infiltração."))
    run(Agent(services, build_registry()).handle(Turn(channel="ui", text="em que operação a recruta se destacou?")))
    first, second = (json.loads(llm.calls[n]["messages"][-1]["content"])["data"]["results"] for n in (1, 2))
    assert first == [{"note": "Vessa", "section": "nota inteira", "text": "lore\n## Vessa\nRecruta do mês 19.\n## Por que importa\nBrilhou na infiltração do mês 23."}]
    assert second == [{"note": "Vessa", "section": "nota inteira", "text": "(já enviada acima)"}]


def test_long_notes_bring_the_next_sections_without_repeating(services, vault):
    parts = "\n".join(f"## Parte {n}\nassunto {n} " + "palavra " * 40 for n in range(12))
    write(vault, "Longa.md", f"# Longa\n{parts}\n## Preço\n5 po por cabeça")
    library = services.library
    found = run(library.explore_notes("assunto 10"))
    passages = run(library.passages(found.hits, "assunto 10"))
    target = next(item for item in passages if "assunto 10 " in item.text)
    assert not target.whole and target.section.endswith("Parte 10")
    assert "## Parte 11" in target.text and "5 po por cabeça" in target.text and "Parte 9" not in target.text
    assert sum("5 po" in item.text for item in passages) == 1


def test_a_search_has_a_size_limit(services, vault, monkeypatch):
    monkeypatch.setattr(library_module, "PASSAGES_CHARS", 1000)
    for number in range(4):
        write(vault, f"N{number}.md", f"dragão {number} " + "texto " * 200)
    found = run(services.library.explore_notes("dragão"))
    passages = run(services.library.passages(found.hits, "dragão"))
    assert [item.whole for item in passages] == [True, False, False, False]
    assert all(len(item.text) <= 503 for item in passages[1:])


def test_the_first_search_also_uses_what_the_user_wrote(services, llm, vault):
    write(vault, "Pets.md", "O gato dorme na janela.")
    llm.queue(call("notes_search", query="animal"), call("notes_search", query="animal"), say("Na janela."))
    run(Agent(services, build_registry()).handle(Turn(channel="ui", text="onde dorme o gato?")))
    first, second = (json.loads(llm.calls[n]["messages"][-1]["content"])["data"]["results"] for n in (1, 2))
    assert [item["note"] for item in first] == ["Pets"] and second == []  # a segunda é só o que o modelo pediu
    assert run(services.library.explore_notes("animal", question="gato " * 200)).hits == []  # texto colado fica de fora


def test_not_knowing_about_the_users_things_triggers_one_search(services, llm, vault):
    write(vault, "Farol.md", "O vilão é Anselmo.")
    llm.queue(say("Preciso de mais informações. Qual é a campanha?"), call("notes_search", query="vilão campanha"), say("Anselmo."))
    reply = run(Agent(services, build_registry()).handle(Turn(channel="ui", text="quem é o vilão da minha campanha?")))
    assert reply.text == "Anselmo." and "notes_search" in llm.calls[1]["messages"][-1]["content"]
    # De novo sem saber: aceita a resposta, sem insistir.
    llm.queue(say("Não sei."), say("Não achei nas notas."))
    assert run(Agent(services, build_registry()).handle(Turn(channel="ui", text="e o meu carro?"))).text == "Não achei nas notas."


@pytest.mark.parametrize(
    ("question", "answer", "expected"),
    [
        ("quem é o vilão da minha campanha?", "A informação não está disponível.", True),
        ("qual o prazo do meu projeto?", "Você pode dar mais detalhes?", True),
        ("me lembra de ligar pro meu pai", "Que horas?", False),
        ("quem descobriu o Brasil?", "Não sei.", False),
        ("qual é a minha cor favorita?", "Verde.", False),
    ],
)
def test_when_to_insist_on_the_notes(question, answer, expected):
    assert should_search_notes(question, answer) is expected


def test_notes_read_never_leaves_the_vault_and_suggests(services, vault, tmp_path):
    (tmp_path / "fora.md").write_text("segredo", encoding="utf-8")
    write(vault, "A/Nota.md", "a")
    write(vault, "B/Nota.md", "b")
    run(services.library.sync_notes())
    assert services.library.find_note("../fora") == (None, [])
    assert services.library.find_note("nota") == (None, ["A/Nota.md", "B/Nota.md"])
    assert services.library.find_note("b/nota.md") == ("B/Nota.md", [])


def test_new_note_is_found_right_away(services, llm, vault):
    run(services.library.sync_notes())
    llm.queue(call("notes_capture", title="Chuveiro", content="Trocar a carrapeta."), say("Anotado."))
    run(Agent(services, build_registry()).handle(Turn(channel="ui", text="anota: trocar a carrapeta")))
    assert run(services.library.search_notes("carrapeta"))[0].title == "Chuveiro"


def test_notes_stay_off_the_cloud_model_unless_allowed(services):
    registry = build_registry()
    names = lambda s, cloud: {tool["function"]["name"] for tool in registry.schemas(s, None, cloud=cloud)}  # noqa: E731
    assert {"notes_search", "notes_read"} <= names(services, False)
    assert not {"notes_search", "notes_read"} & names(services, True)
    assert "notes_capture" in names(services, True)
    services.settings = services.settings.with_overrides(notes_in_cloud=True)
    assert {"notes_search", "notes_read"} <= names(services, True)


# ------------------------------------------------------------------ texto
def test_paginate_covers_everything():
    text = "\n".join(f"linha {n}" for n in range(3000))
    parts = paginate(text, 1).parts
    joined = "\n".join(paginate(text, n + 1).text for n in range(parts))
    assert joined == text and parts > 1
    assert paginate(text, 999).part == parts and paginate("curto", 5).text == "curto"


def test_snippet_centers_on_the_words():
    text = "começo " * 200 + "a multa é de 2% ao mês " + "fim " * 200
    assert "multa é de 2%" in snippet(text, "qual a multa?") and len(snippet(text, "multa")) <= 503


def test_token_estimate_counts_digits():
    assert estimate_tokens("12345678") >= 8
    assert 8 <= estimate_tokens("Uma frase comum em português do Brasil.") <= 14


# ------------------------------------------------------------------ memória
def sent(llm, index=0):
    return llm.calls[index]["messages"]


def test_few_memories_go_whole_with_the_message_and_not_in_the_system_prompt(services, llm):
    services.memory.save("cor favorita", "verde")
    llm.queue(say("Verde."))
    run(Agent(services, build_registry()).handle(Turn(channel="ui", text="qual minha cor?")))
    assert "verde" not in sent(llm)[0]["content"]
    assert "- cor favorita: verde" in sent(llm)[-1]["content"]
    built = next(e for e in services.audit.recent(20) if e["kind"] == "prompt")["detail"]
    assert built["memories"] == ["cor favorita"] and built["memories_total"] == 1


def test_saving_a_memory_keeps_the_system_prompt_identical(services, llm):
    agent = Agent(services, build_registry())
    run(agent.handle(Turn(channel="ui", text="oi")))
    services.memory.save("time", "Palmeiras")
    run(agent.handle(Turn(channel="ui", text="oi")))
    assert sent(llm, 0)[0] == sent(llm, 1)[0]


def test_many_memories_send_pinned_and_related_only(semantic, services, llm):
    for number in range(60):
        services.memory.save(f"assunto {number}", "anotação longa de teste sem relação com nada " * 2)
    services.memory.save("tom", "responda curto", pinned=True)
    services.memory.save("disco de foco", "Lo-fi")
    llm.queue(say("ok"))
    run(Agent(services, build_registry()).handle(Turn(channel="ui", text="toca uma canção")))
    built = next(e for e in services.audit.recent(20) if e["kind"] == "prompt")["detail"]
    assert built["memories"][0] == "tom" and "disco de foco" in built["memories"]
    assert len(built["memories"]) <= 1 + MEMORY_LIMIT and built["memories_total"] == 62
    used = {item["key"] for item in services.memory.all() if item["last_used_at"]}
    assert used == set(built["memories"])


def test_many_memories_without_the_model_use_words(services):
    for number in range(60):
        services.memory.save(f"assunto {number}", "anotação longa de teste sem relação com nada " * 2)
    services.memory.save("playlist de foco", "Lo-fi")
    chosen = run(services.library.relevant_memories(services.memory.all(), "toca a playlist"))
    assert [item["key"] for item in chosen] == ["playlist de foco"]
    services.memory.delete("playlist de foco")
    assert run(services.library.relevant_memories(services.memory.all(), "toca a playlist")) == []


def test_pin_survives_an_update(services):
    services.memory.save("tom", "curto", pinned=True)
    services.memory.save("tom", "bem curto")
    assert services.memory.all()[0]["pinned"] is True and services.memory.all()[0]["value"] == "bem curto"


@pytest.mark.skipif(not os.environ.get("NICKEL_E5_DIR"), reason="defina NICKEL_E5_DIR com o modelo de busca real")
def test_memory_cut_with_the_real_model(services, tmp_path):
    """A certa entra em 9 de 10 pedidos; 3 de 4 pedidos sem relação não trazem nada."""
    library = Library(services.settings, services.obsidian, services.audit, embedder=Embedder(Path(os.environ["NICKEL_E5_DIR"])), index=SearchIndex(":memory:"))
    items = {key: {"key": key, "value": value} for key, value in FIXTURE["memories"].items()}
    related = FIXTURE["related"] + FIXTURE["holdout"]["related"]
    unrelated = FIXTURE["unrelated"] + FIXTURE["holdout"]["unrelated"]
    right = sum(key in library._rank_memories(items, query) for query, key in related)
    clean = sum(not library._rank_memories(items, query) for query in unrelated)
    print(f"certa: {right}/{len(related)}; sem relação e limpos: {clean}/{len(unrelated)}")
    assert right >= 0.9 * len(related) and clean >= 0.75 * len(unrelated)
