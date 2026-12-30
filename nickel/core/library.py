"""Biblioteca: mantém o índice em dia e responde às buscas (notas, arquivos do chat e memórias).

As palavras entram no índice na hora; os vetores são calculados em segundo plano, quando o agente
está livre, porque o modelo de linguagem também usa a CPU. Sem o modelo de embeddings, tudo
continua funcionando só com palavras. O grafo (`core/graph.py`) acrescenta as notas ligadas às encontradas.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nickel.core import graph as knowledge
from nickel.core.graph import KnowledgeGraph
from nickel.core.index import Chunk, Hit, SearchIndex, keywords, passage, split_chunks
from nickel.core.tokens import estimate_tokens
from nickel.core.workspaces import normalize, parse_frontmatter

if TYPE_CHECKING:  # pragma: no cover
    from nickel.config import Settings
    from nickel.core.embedder import Embedder
    from nickel.core.stores import AuditLog
    from nickel.integrations.obsidian import ObsidianVault

log = logging.getLogger(__name__)

RESCAN_SECONDS = 60.0  # uma busca refaz a varredura do vault se a última for mais velha que isto
BACKGROUND_SCAN = 300.0
RELEASE_AFTER = 600.0  # segundos sem uso até o modelo de embeddings sair da memória
DOWNLOAD_RETRY = 3600.0
MIN_FREE_RAM = 1.5 * 1024**3  # abaixo disto a indexação espera: o Gemma ocupa quase toda a RAM
NOTE_MAX_BYTES = 5 * 1024 * 1024
EMBED_BATCH = 16
SNIPPET_CHARS = 500
NOTE_FORMAT = "2"  # sobe quando `note_body` muda, para o índice regravar as notas
WHOLE_NOTE_CHARS = 1600  # até aqui a nota achada vai inteira: as notas são curtas e a resposta costuma estar na seção ao lado
WINDOW_CHARS = 1100  # nas longas, o trecho achado e as seções seguintes
PASSAGES_CHARS = 6500  # soma de uma busca; depois disso, só a janela em volta das palavras
QUESTION_CHARS = 400  # mensagem maior que isto (texto colado) não entra na busca
NEAR_SHOWN = 48  # notas que o Monitor acende ao comparar com a pergunta
PART_TOKENS = 2000  # tamanho de uma parte de `notes_read` e `file_read`

# Memória por relevância. O e5 dá similaridade alta para tudo, então o corte desconta duas coisas: o quanto
# a memória combina com qualquer pergunta e o quanto a pergunta é genérica (as âncoras). Calibrado em 50
# memórias e 60 pedidos (tests/fixtures/memorias.json): a certa entra em 29 de 30, e 23 de 30 pedidos
# sem relação não trazem nenhuma.
MEMORY_ALL_TOKENS = 450  # até aqui (~30 memórias curtas) todas acompanham a mensagem
MEMORY_LIMIT = 5
MEMORY_CUT = -0.395
_ANCHORS = (
    "qual a capital da França?", "quanto é 7 vezes 8?", "explica como funciona um motor", "traduz essa frase para o inglês",
    "quem inventou o telefone?", "me conta uma curiosidade", "oi, bom dia", "o que é fotossíntese?",
    "me lembra de desligar o fogo em 10 minutos", "resume esse texto", "valeu", "qual a distância da Terra à Lua?",
)


@dataclass(frozen=True)
class Page:
    """Uma parte de um texto longo."""

    text: str
    part: int
    parts: int


@dataclass(frozen=True)
class Passage:
    """O que o modelo recebe de uma nota encontrada."""

    ref: str
    section: str
    text: str
    whole: bool = False


@dataclass(frozen=True)
class Linked:
    """Nota ligada a outra, com uma linha sobre ela."""

    ref: str
    about: str
    via: str = ""


@dataclass(frozen=True)
class Found:
    """Resultado de uma busca nas notas: os trechos, as notas ligadas a eles e as mais próximas da pergunta."""

    hits: list[Hit]
    linked: list[Linked]
    near: list[tuple[str, int]]  # [nota, 0 a 100], só com o modelo de busca


def paginate(text: str, part: int, tokens: int = PART_TOKENS) -> Page:
    """Parte `part` (a partir de 1) do texto, cortado em ~`tokens` por fim de linha."""
    total = estimate_tokens(text)
    if total <= tokens:
        return Page(text, 1, 1)
    limit = max(400, int(len(text) * tokens / total))
    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + limit)
        if end < len(text):
            cut = max(text.rfind("\n", start + limit // 2, end), 0) or text.rfind(" ", start + limit // 2, end)
            end = cut if cut > start else end
        pieces.append(text[start:end].strip())
        start = end
    pieces = [piece for piece in pieces if piece]
    index = min(max(part, 1), len(pieces))
    return Page(pieces[index - 1], index, len(pieces))


def snippet(text: str, query: str, limit: int = SNIPPET_CHARS) -> str:
    """Janela de `limit` caracteres em volta de onde as palavras da pergunta se concentram."""
    flat = re.sub(r"[ \t]+", " ", re.sub(r"\n{2,}", "\n", text)).strip()
    if len(flat) <= limit:
        return flat
    plain = normalize(flat)
    if len(plain) != len(flat):  # a normalização mudou o tamanho (ligaduras): sem posição confiável
        return flat[:limit].rstrip() + "…"
    found = sorted(match.start() for word in keywords(query) for match in re.finditer(re.escape(normalize(word)), plain))
    start = 0
    if found:
        best = max(found, key=lambda at: sum(1 for other in found if at <= other < at + limit - 80))
        start = max(0, min(best - 60, len(flat) - limit))
    if start:
        start = flat.find(" ", start) + 1 or start
    window = flat[start : start + limit]
    return ("…" if start else "") + window.strip() + ("…" if start + limit < len(flat) else "")


class Library:
    def __init__(
        self,
        settings: "Settings",
        vault: "ObsidianVault | None",
        audit: "AuditLog",
        *,
        embedder: "Embedder | None" = None,
        index: SearchIndex | None = None,
        graph: KnowledgeGraph | None = None,
    ) -> None:
        self.settings = settings
        self.vault = vault
        self.audit = audit
        self.embedder = embedder
        self.index = index or SearchIndex(settings.data_dir / "index.db")
        self.graph = graph
        if embedder is not None:
            self.index.use_model(embedder.model_id)
        self.index.format_changed("note", NOTE_FORMAT)
        self.busy: Callable[[], bool] = lambda: False  # o app liga ao agente: não disputar a CPU durante um turno
        self._scanned_at: float | None = None
        self._scan_lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._download_failed_at: float | None = None
        self._downloading = False
        self._anchors: Any = None
        self._error = ""
        self._graph_failed = ""

    @classmethod
    def from_settings(cls, settings: "Settings", vault: "ObsidianVault | None", audit: "AuditLog") -> "Library":
        from nickel.core.embedder import Embedder

        embedder = None
        if settings.semantic_search and not Embedder.missing_packages():
            embedder = Embedder(settings.data_dir / "models" / "e5-small")
        graph = KnowledgeGraph(settings.data_dir / "grafo") if settings.notes_graph and knowledge.installed() else None
        return cls(settings, vault, audit, embedder=embedder, graph=graph)

    # ---------------------------------------------------------------- estado
    @property
    def semantic(self) -> bool:
        return self.embedder is not None and self.embedder.ready

    @property
    def has_notes(self) -> bool:
        return self.vault is not None and self.vault.available

    def status(self) -> dict[str, Any]:
        counts = self.index.counts("note")
        if self._downloading:
            state = "downloading"
        elif not self.semantic:
            state = "words"
        else:
            state = "indexing" if counts["pending"] else "ready"
        links = self.graph.counts()["links"] if self.graph is not None else 0
        return {
            "state": state, "notes": counts["documents"], "chunks": counts["chunks"], "pending": counts["pending"],
            "links": links, "error": self._error,
        }

    # ---------------------------------------------------------------- vault → índice
    def _excluded(self, ref: str) -> bool:
        path = normalize(ref)
        return any(path == folder or path.startswith(folder + "/") for folder in self._excludes())

    def _excludes(self) -> list[str]:
        return [normalize(item.strip().replace("\\", "/").strip("/")) for item in self.settings.obsidian_search_exclude if item.strip(" /\\")]

    def _scan(self) -> dict[str, tuple[int, int]]:
        """{caminho relativo: (mtime_ns, tamanho)} das notas do vault."""
        from nickel.integrations.obsidian import SKIP_DIRS

        root = str(self.vault.vault_path)
        found: dict[str, tuple[int, int]] = {}
        stack = [""]
        while stack:
            folder = stack.pop()
            try:
                entries = list(os.scandir(os.path.join(root, folder) if folder else root))
            except OSError:
                if not folder:
                    raise
                continue
            for entry in entries:
                ref = f"{folder}/{entry.name}" if folder else entry.name
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name not in SKIP_DIRS and not self._excluded(ref):
                            stack.append(ref)
                    elif entry.name.lower().endswith(".md"):
                        info = entry.stat()
                        if info.st_size <= NOTE_MAX_BYTES:
                            found[ref] = (info.st_mtime_ns, info.st_size)
                except OSError:
                    continue
        return found

    def _sync(self) -> dict[str, int]:
        present = self._scan()
        known = self.index.documents("note")
        changed = 0
        for ref, stamp in present.items():
            if known.get(ref) == stamp:
                continue
            try:
                text = Path(self.vault.vault_path, ref).read_bytes().decode("utf-8-sig", errors="replace")
            except OSError:
                continue
            self.index.put("note", ref, Path(ref).stem, split_chunks(note_body(text)) or [Chunk("", Path(ref).stem)], mtime_ns=stamp[0], size=stamp[1])
            changed += 1
        removed = [ref for ref in known if ref not in present]
        for ref in removed:
            self.index.remove("note", ref)
        return {"changed": changed, "removed": len(removed)}

    async def sync_notes(self, *, max_age: float = 0.0) -> None:
        """Traz o índice para o estado atual do vault. Nada muda se a última varredura for recente."""
        if not self.has_notes:
            return  # vault fora do ar (HD externo, rede): o índice fica como está
        async with self._scan_lock:
            if self._scanned_at is not None and time.monotonic() - self._scanned_at < max_age:
                return
            result = await asyncio.to_thread(self._sync)
            self._scanned_at = time.monotonic()
        if result["changed"] or result["removed"]:
            self.audit.record("index", "notes", "updated", {**result, **self._counts()})
            self._wake.set()

    def _counts(self) -> dict[str, int]:
        counts = self.index.counts("note")
        return {"notes": counts["documents"], "chunks": counts["chunks"], "pending": counts["pending"]}

    def note_changed(self) -> None:
        """O próprio NICKEL criou uma nota: a próxima busca já a enxerga."""
        self._scanned_at = None
        self._wake.set()

    # ---------------------------------------------------------------- busca
    async def _query_vector(self, query: str) -> Any:
        if not self.semantic:
            return None
        try:
            return await asyncio.to_thread(self.embedder.query, query)
        except Exception as exc:  # modelo corrompido, falta de memória: segue só com palavras
            self._fail(exc)
            return None

    def _fail(self, exc: Exception) -> None:
        self._error = str(exc) or type(exc).__name__
        log.warning("Embeddings falharam: %s", self._error)
        self.audit.record("index", "embeddings", "error", {"detail": self._error[:300]})

    async def search_notes(self, query: str, *, limit: int = 5, folder: str | None = None) -> list[Hit]:
        return (await self.explore_notes(query, limit=limit, folder=folder)).hits

    async def explore_notes(self, query: str, *, question: str = "", limit: int = 5, folder: str | None = None) -> Found:
        """Busca e, em volta do que achou, as notas ligadas: perguntas sobre duas coisas costumam ter a outra metade ali.

        `question` é o que o usuário escreveu: o modelo resume em palavras-chave e perde parte do pedido.
        """
        question = " ".join(question.split())
        if question and len(question) <= QUESTION_CHARS:
            query = f"{query}. {question}"
        await self.sync_notes(max_age=RESCAN_SECONDS)
        prefix = normalize(folder.replace("\\", "/").strip("/")) + "/" if folder else None
        accept = (lambda ref: normalize(ref).startswith(prefix)) if prefix else None
        vector = await self._query_vector(query)
        hits = await asyncio.to_thread(self.index.search, "note", query, vector=vector, limit=limit, accept=accept)
        linked = await asyncio.to_thread(self._linked_to, hits, vector, accept) if hits else []
        return Found(hits, linked, await asyncio.to_thread(self._near, vector, accept))

    def _near(self, vector: Any, accept: Callable[[str], bool] | None) -> list[tuple[str, int]]:
        """As notas mais próximas da pergunta, de 0 (a mais distante do vault) a 100 (a mais próxima)."""
        if vector is None:
            return []
        scores = {ref: score for ref, score in self.index.closeness("note", vector).items() if accept is None or accept(ref)}
        if not scores:
            return []
        low, high = min(scores.values()), max(scores.values())
        top = sorted(scores, key=lambda ref: (-scores[ref], ref))[:NEAR_SHOWN]
        return [(ref, round(100 * (scores[ref] - low) / (high - low)) if high > low else 100) for ref in top]

    def map(self) -> dict[str, Any]:
        """Todas as notas da busca e as ligações entre elas (por posição na lista), para o desenho do Monitor."""
        sizes = self.index.sizes("note")
        refs = sorted(sizes)
        place = {ref: position for position, ref in enumerate(refs)}
        links = self.graph.links if self.graph is not None else {}
        pairs = {
            tuple(sorted((place[ref], place[target])))
            for ref, targets in links.items() if ref in place
            for target in targets if target in place
        }
        return {"notes": [{"ref": ref, "chunks": sizes[ref]} for ref in refs], "links": sorted(pairs)}

    async def passages(self, hits: list[Hit], query: str) -> list[Passage]:
        return await asyncio.to_thread(self._passages, hits, query)

    def _passages(self, hits: list[Hit], query: str) -> list[Passage]:
        out: list[Passage] = []
        used, covered, whole = 0, set(), set()
        for hit in hits:
            if hit.ref in whole or (hit.ref, hit.seq) in covered:
                continue
            chunks = self.index.chunks("note", hit.ref)
            if used >= PASSAGES_CHARS or hit.seq >= len(chunks):
                item = Passage(hit.ref, hit.heading, snippet(hit.text, query))
            elif len(text := _joined(chunks)) <= WHOLE_NOTE_CHARS:
                whole.add(hit.ref)
                item = Passage(hit.ref, "", text, whole=True)
            else:
                end, size = hit.seq, 0
                while end < len(chunks) and (end == hit.seq or size + len(chunks[end].text) <= WINDOW_CHARS):
                    size += len(chunks[end].text)
                    covered.add((hit.ref, end))
                    end += 1
                item = Passage(hit.ref, hit.heading, _joined(chunks[hit.seq : end], after=hit.heading))
            used += len(item.text)
            out.append(item)
        return out

    def _linked_to(self, hits: list[Hit], vector: Any, accept: Callable[[str], bool] | None) -> list[Linked]:
        if self.graph is None or not self.graph.ready:
            return []
        known = self.index.documents("note")  # o grafo vê o vault inteiro; a busca, só o que não foi excluído
        near = self.graph.neighbors(
            [hit.ref for hit in hits],
            closeness=self.index.closeness("note", vector) if vector is not None else None,
            accept=lambda ref: ref in known and (accept is None or accept(ref)),
        )
        return [self._linked(item.ref, item.via) for item in near]

    def _linked(self, ref: str, via: str = "") -> Linked:
        opening = "\n".join(chunk.text for chunk in self.index.chunks("note", ref)[:3])  # o primeiro pode ter só as tags
        return Linked(ref, self.graph.about(ref, opening), via)

    async def note_links(self, ref: str, *, limit: int = 20) -> tuple[list[Linked], int]:
        """(notas ligadas a esta, nos dois sentidos; quantas existem ao todo)."""
        return await asyncio.to_thread(self._note_links, ref, limit)

    def _note_links(self, ref: str, limit: int) -> tuple[list[Linked], int]:
        known = self.index.documents("note")
        total = sum(1 for other in self.graph.around.get(ref, ()) if other in known)
        near = self.graph.neighbors([ref], accept=known.__contains__, limit=limit)
        cited = self.graph.links.get(ref, set())
        return [self._linked(item.ref, "cita" if item.ref in cited else "citada por") for item in near], total

    async def note_path(self, start: str, end: str) -> list[Linked]:
        known = self.index.documents("note")
        refs = await asyncio.to_thread(self.graph.path, start, end, known.__contains__)
        return [self._linked(ref) for ref in refs]

    def find_note(self, name: str) -> tuple[str | None, list[str]]:
        """(caminho, sugestões). Aceita o caminho, o título ou `[[link]]`, sem diferenciar maiúsculas e acentos."""
        wanted = normalize(name.strip().strip("[]").split("|")[0].split("#")[0].replace("\\", "/").strip("/ "))
        if not wanted:
            return None, []
        wanted = wanted.removesuffix(".md")
        refs = sorted(self.index.documents("note"))
        paths = {ref: normalize(ref).removesuffix(".md") for ref in refs}
        exact = [ref for ref, path in paths.items() if path == wanted]
        if not exact:
            exact = [ref for ref, path in paths.items() if path.rsplit("/", 1)[-1] == wanted.rsplit("/", 1)[-1]]
        if len(exact) == 1:
            return exact[0], []
        return None, (exact or [ref for ref, path in paths.items() if wanted in path])[:5]

    async def read_note(self, ref: str, part: int = 1) -> Page:
        path = Path(self.vault.vault_path, ref)
        text = await asyncio.to_thread(lambda: path.read_bytes().decode("utf-8-sig", errors="replace"))
        return paginate(text.strip(), part)

    # ---------------------------------------------------------------- arquivos do chat
    async def index_file(self, file_id: str, name: str, text: str) -> None:
        chunks = split_chunks(text)
        await asyncio.to_thread(self.index.put, "file", file_id, name, chunks)
        self._wake.set()

    def forget_file(self, file_id: str) -> None:
        self.index.remove("file", file_id)

    async def search_file(self, file_id: str, query: str, *, limit: int = 5) -> list[Hit]:
        vector = await self._query_vector(query)
        return await asyncio.to_thread(
            self.index.search, "file", query, vector=vector, limit=limit, per_document=limit, accept=lambda ref: ref == file_id
        )

    # ---------------------------------------------------------------- memórias
    async def relevant_memories(self, items: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
        """As que acompanham este pedido: todas enquanto couberem; depois, as marcadas "sempre" e as mais ligadas."""
        if estimate_tokens("\n".join(f"{item['key']}: {item['value']}" for item in items)) <= MEMORY_ALL_TOKENS:
            return items
        pinned = [item for item in items if item.get("pinned")]
        others = {item["key"]: item for item in items if not item.get("pinned")}
        try:
            keys = await asyncio.to_thread(self._rank_memories, others, query)
        except Exception as exc:
            self._fail(exc)
            keys = self._memories_by_words(others, query)
        return [*pinned, *(others[key] for key in keys)]

    def _sync_memories(self, items: dict[str, dict[str, Any]]) -> None:
        import hashlib

        known = self.index.documents("memory")
        for key in known:
            if key not in items:
                self.index.remove("memory", key)
        for key, item in items.items():
            stamp = (int(hashlib.sha256(item["value"].encode()).hexdigest()[:15], 16), len(item["value"]))
            if known.get(key) != stamp:
                self.index.put("memory", key, key, split_chunks(item["value"])[:1], mtime_ns=stamp[0], size=stamp[1])

    def _memories_by_words(self, items: dict[str, dict[str, Any]], query: str) -> list[str]:
        self._sync_memories(items)
        return [hit.ref for hit in self.index.search("memory", query, limit=MEMORY_LIMIT)]

    def _rank_memories(self, items: dict[str, dict[str, Any]], query: str) -> list[str]:
        if not self.semantic:
            return self._memories_by_words(items, query)
        import numpy as np

        self._sync_memories(items)
        while pending := self.index.without_vector(EMBED_BATCH, "memory"):
            # Média de "chave" e "chave: valor": a chave sozinha acerta mais pedidos curtos.
            keys = [text.split("\n", 1)[0] for _, text in pending]
            full = [text.replace("\n", ": ", 1) for _, text in pending]
            pairs = zip(self.embedder.passages(keys), self.embedder.passages(full))
            vectors = [((np.frombuffer(a, np.float32) + np.frombuffer(b, np.float32)) / 2).tobytes() for a, b in pairs]
            self.index.set_vectors(zip((chunk_id for chunk_id, _ in pending), vectors))
        if self._anchors is None:
            self._anchors = np.stack([self.embedder.query(text) for text in _ANCHORS])
        vector = self.embedder.query(query)
        generic = float(np.sort(self._anchors @ vector)[-3:].mean())
        scored = []
        for key, memory in self.index.vectors_by_ref("memory").items():
            if key in items:
                scored.append((float(memory @ vector) - float((self._anchors @ memory).mean()) - 0.5 * generic, key))
        return [key for score, key in sorted(scored, reverse=True)[:MEMORY_LIMIT] if score > MEMORY_CUT]

    # ---------------------------------------------------------------- segundo plano
    async def ensure_model(self) -> bool:
        """Baixa o modelo de embeddings (~130 MB) na primeira vez."""
        if self.embedder is None or self.semantic:
            return self.semantic
        if self._download_failed_at is not None and time.monotonic() - self._download_failed_at < DOWNLOAD_RETRY:
            return False
        self._downloading = True
        self.audit.record("index", "embeddings", "downloading", {})
        try:
            await asyncio.to_thread(self.embedder.download)
        except Exception as exc:  # sem internet: tenta de novo em uma hora
            self._download_failed_at = time.monotonic()
            self._fail(exc)
            return False
        finally:
            self._downloading = False
        self._error = ""
        return self.semantic

    async def embed_pending(self, *, source: str | None = None, limit: int | None = None) -> int:
        """Calcula os vetores que faltam. Sem `limit` (segundo plano), espera o agente terminar e haver RAM livre."""
        done = 0
        while self.semantic and (limit is None or done < limit):
            if limit is None and (self.busy() or free_ram() < MIN_FREE_RAM):
                await asyncio.sleep(1 if self.busy() else 30)
                continue
            batch = await asyncio.to_thread(self._next_batch, source)
            if not batch:
                break
            vectors = await asyncio.to_thread(self.embedder.passages, [text for _, text in batch])
            await asyncio.to_thread(self.index.set_vectors, list(zip((chunk_id for chunk_id, _ in batch), vectors)))
            done += len(batch)
        return done

    def _next_batch(self, source: str | None) -> list[tuple[int, str]]:
        for name in (source,) if source else ("file", "note"):  # memória tem vetor próprio (_rank_memories)
            if batch := self.index.without_vector(EMBED_BATCH, name):
                return batch
        return []

    async def update_graph(self) -> bool:
        """Refaz o grafo se alguma nota mudou. Espera o agente terminar e haver RAM livre."""
        if self.graph is None or not self.has_notes:
            return False
        stamp = self.graph.stamp_of(self.index.documents("note"))
        if stamp == self.graph.stamp or stamp == self._graph_failed:
            return False
        while self.busy() or free_ram() < MIN_FREE_RAM:
            await asyncio.sleep(1 if self.busy() else 30)
        started = time.monotonic()
        try:
            await asyncio.to_thread(self.graph.build, self.vault.vault_path, stamp)
        except Exception as exc:  # a busca segue com o grafo anterior; tenta de novo quando uma nota mudar
            self._graph_failed = stamp
            log.warning("Grafo das notas falhou: %s", exc)
            self.audit.record("index", "graph", "error", {"detail": str(exc)[:300]})
            return False
        self.audit.record("index", "graph", "updated", self.graph.counts(), duration_ms=int((time.monotonic() - started) * 1000))
        return True

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            self._wake.clear()
            try:
                await self.sync_notes()
                await self.update_graph()
                if await self.ensure_model():
                    started = time.monotonic()
                    if done := await self.embed_pending():
                        self.audit.record(
                            "index", "embeddings", "ready", {"embedded": done, **self._counts()},
                            duration_ms=int((time.monotonic() - started) * 1000),
                        )
                    await asyncio.to_thread(self.embedder.release_if_idle, RELEASE_AFTER)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("Falha ao atualizar o índice")
                self._fail(exc)
            try:
                await asyncio.wait_for(self._wake.wait(), BACKGROUND_SCAN)
            except asyncio.TimeoutError:
                pass

    def close(self) -> None:
        self.index.close()


def _joined(chunks: list[Chunk], *, after: str = "") -> str:
    """Trechos seguidos num texto só, com o título de cada seção quando ela muda."""
    lines: list[str] = []
    for chunk in chunks:
        if chunk.heading and chunk.heading != after:
            lines.append(f"## {chunk.heading.rsplit(' › ', 1)[-1]}")
        after = chunk.heading
        lines.append(chunk.text.strip())
    return "\n".join(line for line in lines if line)


def free_ram() -> int:
    import psutil

    return psutil.virtual_memory().available


def note_body(text: str) -> str:
    """Nota sem o frontmatter; tags, apelidos e resumo abrem o texto, porque são palavras que se procuram."""
    meta, body = parse_frontmatter(text)
    labels: list[str] = []
    for key in ("tags", "aliases"):
        value = meta.get(key)
        labels += value if isinstance(value, list) else [value] if value else []
    summary = meta.get("summary")
    opening = [", ".join(labels), summary.strip() if isinstance(summary, str) else ""]
    return "\n\n".join([*(part for part in opening if part), body])


__all__ = ["Found", "Library", "Linked", "Page", "Passage", "note_body", "paginate", "passage", "snippet"]
