"""Índice local de busca (`data/index.db`): notas do vault, arquivos do chat e memórias.

Cada documento vira trechos. A busca junta duas listas: palavras (FTS5, sem diferenciar acentos) e
significado (vetores do `Embedder`). Tudo aqui vem de outra fonte: o arquivo pode ser apagado e refeito.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1"
CHUNK_CHARS = 1500
_CANDIDATES = 60  # quantos trechos cada lista leva para a fusão
# Escolhidos em 50 perguntas reais em português (Quati, 1.896 trechos julgados): a 1ª resposta é boa em 28%
# só com palavras, 50% só com significado e 62% com a fusão; entre as 3 primeiras, 58%, 80% e 78%.
_RRF_K = 60
_MEANING_WEIGHT = 1.5

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
    source TEXT NOT NULL, ref TEXT NOT NULL, title TEXT NOT NULL,
    mtime_ns INTEGER NOT NULL, size INTEGER NOT NULL,
    PRIMARY KEY (source, ref)
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL, ref TEXT NOT NULL, seq INTEGER NOT NULL,
    heading TEXT NOT NULL, text TEXT NOT NULL, vector BLOB
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(source, ref, seq);
CREATE INDEX IF NOT EXISTS idx_chunks_pending ON chunks(source) WHERE vector IS NULL;
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(title, body, tokenize = 'unicode61 remove_diacritics 2');
"""

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_WORD = re.compile(r"\w+", re.UNICODE)
_STOPWORDS = frozenset(
    "a o e é as os um uma uns umas de do da dos das em no na nos nas por pelo pela pelos pelas para pra pro com sem "
    "que qual quais quem quando onde como quanto quanta quantos quantas porque porquê se ou mas mais menos já não sim "
    "eu me meu minha meus minhas você vc seu sua seus suas ele ela eles elas isso isto esse essa este esta aquele "
    "aquela ao aos à às foi ser são era está estão tem ter tinha há sobre entre até muito the of and to in is".split()
)


@dataclass(frozen=True)
class Chunk:
    heading: str
    text: str


@dataclass(frozen=True)
class Hit:
    ref: str
    title: str
    heading: str
    text: str
    seq: int
    score: float
    similarity: float | None  # cosseno com a pergunta; None sem o modelo de embeddings
    by_words: bool


def split_chunks(text: str, limit: int = CHUNK_CHARS) -> list[Chunk]:
    """Divide por título de Markdown e, dentro da seção, em blocos de até `limit` caracteres.

    O título de cada trecho traz o caminho ("Contrato › Multa"). Cercas de código não abrem seção."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    trail: list[tuple[int, str]] = []
    fenced = False
    for line in text.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        match = None if fenced else _HEADING.match(line)
        if match:
            level = len(match.group(1))
            trail = [item for item in trail if item[0] < level] + [(level, match.group(2))]
            sections.append((" › ".join(name for _, name in trail), []))
        else:
            sections[-1][1].append(line)
    chunks: list[Chunk] = []
    for index, (heading, lines) in enumerate(sections):
        pieces = _pack("\n".join(lines).strip(), limit)
        if not pieces and heading:
            follower = sections[index + 1][0] if index + 1 < len(sections) else ""
            if not follower.startswith(f"{heading} › "):  # título sem texto nem subtítulo: ele mesmo é o conteúdo
                pieces = [heading.rsplit(" › ", 1)[-1]]
        chunks.extend(Chunk(heading, piece) for piece in pieces)
    return chunks


def _pack(body: str, limit: int) -> list[str]:
    """Junta linhas até `limit`, preferindo quebrar em parágrafo; linha maior que o limite é partida em espaço."""
    if len(body) <= limit:
        return [body] if body else []
    pieces: list[str] = []
    current = ""
    for line in body.split("\n"):
        while len(line) > limit:
            cut = line.rfind(" ", limit // 2, limit)
            cut = cut if cut > 0 else limit
            if current.strip():
                pieces.append(current.strip())
                current = ""
            pieces.append(line[:cut].strip())
            line = line[cut:].lstrip()
        if len(current) + len(line) + 1 > limit:
            head, _, tail = current.rpartition("\n\n")
            if head.strip() and len(head) > limit // 2:  # fecha no parágrafo anterior e leva o resto adiante
                pieces.append(head.strip())
                current = tail
            else:
                pieces.append(current.strip())
                current = ""
        current = f"{current}\n{line}" if current else line
    if current.strip():
        pieces.append(current.strip())
    return [piece for piece in pieces if piece]


def keywords(query: str) -> list[str]:
    words = dict.fromkeys(word.lower() for word in _WORD.findall(query))
    return [word for word in words if word not in _STOPWORDS and (len(word) > 1 or word.isdigit())]


def match_expression(query: str) -> str | None:
    """Consulta FTS5: qualquer palavra serve; as longas casam também com plural e flexões ("multa" → "multas")."""
    parts = []
    for word in keywords(query):
        parts.append(f'"{word}"*' if len(word) >= 4 else f'"{word}"')
        if len(word) >= 7:
            parts.append(f'"{word[:-2]}"*')
    return " OR ".join(parts) or None


class SearchIndex:
    def __init__(self, path: Path | str) -> None:
        self.path = path
        self._lock = threading.RLock()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = self._open()
        self._revision: dict[str, int] = {}
        self._matrix: dict[str, tuple[int, list[int], Any]] = {}

    def _open(self) -> sqlite3.Connection:
        try:
            conn = self._connect()
            row = conn.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
            if row is None or row[0] == SCHEMA_VERSION:
                conn.execute("INSERT OR REPLACE INTO meta VALUES ('schema', ?)", (SCHEMA_VERSION,))
                return conn
            conn.close()
        except sqlite3.DatabaseError as exc:  # arquivo corrompido; travado ou sem permissão não é corrompido
            if str(self.path) == ":memory:" or isinstance(exc, sqlite3.OperationalError):
                raise
        for suffix in ("", "-wal", "-shm"):  # tudo é derivado: recomeça do zero
            Path(f"{self.path}{suffix}").unlink(missing_ok=True)
        conn = self._connect()
        conn.execute("INSERT INTO meta VALUES ('schema', ?)", (SCHEMA_VERSION,))
        return conn

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None, timeout=15)
        try:
            conn.row_factory = sqlite3.Row
            if str(self.path) != ":memory:":
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(_SCHEMA)
        except BaseException:
            conn.close()
            raise
        return conn

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------------------------------------------------------------- escrita
    def _changed(self, source: str) -> None:
        self._revision[source] = self._revision.get(source, 0) + 1

    def put(self, source: str, ref: str, title: str, chunks: list[Chunk], *, mtime_ns: int = 0, size: int = 0) -> None:
        """Grava (ou substitui) um documento. Trechos iguais aos antigos mantêm o vetor."""
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                old = {
                    (row["heading"], row["text"]): row["vector"]
                    for row in self._conn.execute(
                        "SELECT heading, text, vector FROM chunks WHERE source = ? AND ref = ? AND vector IS NOT NULL", (source, ref)
                    )
                }
                self._delete(source, ref)
                self._conn.execute(
                    "INSERT INTO documents (source, ref, title, mtime_ns, size) VALUES (?, ?, ?, ?, ?)",
                    (source, ref, title, mtime_ns, size),
                )
                for seq, chunk in enumerate(chunks):
                    cursor = self._conn.execute(
                        "INSERT INTO chunks (source, ref, seq, heading, text, vector) VALUES (?, ?, ?, ?, ?, ?)",
                        (source, ref, seq, chunk.heading, chunk.text, old.get((chunk.heading, chunk.text))),
                    )
                    self._conn.execute(
                        "INSERT INTO chunks_fts (rowid, title, body) VALUES (?, ?, ?)",
                        (cursor.lastrowid, f"{title} {chunk.heading}", chunk.text),
                    )
                self._conn.execute("COMMIT")
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._changed(source)

    def _delete(self, source: str, ref: str) -> None:
        self._conn.execute(
            "DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE source = ? AND ref = ?)", (source, ref)
        )
        self._conn.execute("DELETE FROM chunks WHERE source = ? AND ref = ?", (source, ref))
        self._conn.execute("DELETE FROM documents WHERE source = ? AND ref = ?", (source, ref))

    def remove(self, source: str, ref: str) -> None:
        with self._lock:
            self._conn.execute("BEGIN")
            self._delete(source, ref)
            self._conn.execute("COMMIT")
            self._changed(source)

    # ---------------------------------------------------------------- vetores
    def use_model(self, name: str) -> None:
        """Vetores de modelos diferentes não se comparam: trocar de modelo refaz todos."""
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = 'model'").fetchone()
            if row and row[0] == name:
                return
            self._conn.execute("UPDATE chunks SET vector = NULL")
            self._conn.execute("INSERT OR REPLACE INTO meta VALUES ('model', ?)", (name,))
            for source in list(self._revision) + list(self._matrix):
                self._changed(source)

    def without_vector(self, limit: int, source: str | None = None) -> list[tuple[int, str]]:
        """Próximos trechos sem vetor (memórias e arquivos antes; notas, das mais recentes para as antigas)."""
        where = "c.vector IS NULL" + (" AND c.source = ?" if source else "")
        with self._lock:
            rows = self._conn.execute(
                "SELECT c.id, c.heading, c.text, d.title FROM chunks c JOIN documents d ON d.source = c.source AND d.ref = c.ref"
                f" WHERE {where} ORDER BY c.source = 'note', d.mtime_ns DESC, c.id LIMIT ?",
                (*([source] if source else []), limit),
            ).fetchall()
        return [(row["id"], passage(row["title"], row["heading"], row["text"])) for row in rows]

    def set_vectors(self, vectors: Iterable[tuple[int, bytes]]) -> None:
        with self._lock:
            self._conn.execute("BEGIN")
            for chunk_id, blob in vectors:
                self._conn.execute("UPDATE chunks SET vector = ? WHERE id = ?", (blob, chunk_id))
            self._conn.execute("COMMIT")
            for source in ("note", "file", "memory"):
                self._changed(source)

    def _vectors(self, source: str) -> tuple[list[int], Any]:
        """(ids, matriz n×d) da fonte, em memória até a próxima escrita. ~1,5 KB por trecho."""
        import numpy as np

        with self._lock:
            revision = self._revision.get(source, 0)
            cached = self._matrix.get(source)
            if cached and cached[0] == revision:
                return cached[1], cached[2]
            rows = self._conn.execute(
                "SELECT id, vector FROM chunks WHERE source = ? AND vector IS NOT NULL ORDER BY id", (source,)
            ).fetchall()
            ids = [row["id"] for row in rows]
            matrix = np.frombuffer(b"".join(row["vector"] for row in rows), dtype=np.float32)
            matrix = matrix.reshape(len(ids), -1) if ids else None
            self._matrix[source] = (revision, ids, matrix)
            return ids, matrix

    def vectors_by_ref(self, source: str) -> dict[str, Any]:
        """Vetor do primeiro trecho de cada documento."""
        import numpy as np

        with self._lock:
            rows = self._conn.execute(
                "SELECT ref, vector FROM chunks WHERE source = ? AND seq = 0 AND vector IS NOT NULL", (source,)
            ).fetchall()
        return {row["ref"]: np.frombuffer(row["vector"], dtype=np.float32) for row in rows}

    def closeness(self, source: str, vector: Any) -> dict[str, float]:
        """Proximidade de cada documento com a pergunta: a do melhor trecho dele."""
        ids, matrix = self._vectors(source)
        if not ids:
            return {}
        with self._lock:
            refs = {row["id"]: row["ref"] for row in self._conn.execute("SELECT id, ref FROM chunks WHERE source = ?", (source,))}
        best: dict[str, float] = {}
        for chunk_id, score in zip(ids, matrix @ vector):
            ref = refs.get(chunk_id)
            if ref is not None and score > best.get(ref, -1.0):
                best[ref] = float(score)
        return best

    def format_changed(self, source: str, version: str) -> bool:
        """True uma vez quando o jeito de preparar o texto da fonte muda: os documentos precisam ser regravados."""
        key = f"format:{source}"
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            if row and row[0] == version:
                return False
            self._conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, version))
            self._conn.execute("UPDATE documents SET mtime_ns = -1 WHERE source = ?", (source,))
        return True

    # ---------------------------------------------------------------- leitura
    def documents(self, source: str) -> dict[str, tuple[int, int]]:
        with self._lock:
            rows = self._conn.execute("SELECT ref, mtime_ns, size FROM documents WHERE source = ?", (source,)).fetchall()
        return {row["ref"]: (row["mtime_ns"], row["size"]) for row in rows}

    def counts(self, source: str) -> dict[str, int]:
        with self._lock:
            documents = self._conn.execute("SELECT COUNT(*) FROM documents WHERE source = ?", (source,)).fetchone()[0]
            row = self._conn.execute(
                "SELECT COUNT(*) AS chunks, COUNT(vector) AS embedded FROM chunks WHERE source = ?", (source,)
            ).fetchone()
        return {"documents": documents, "chunks": row["chunks"], "pending": row["chunks"] - row["embedded"]}

    def sizes(self, source: str) -> dict[str, int]:
        """Quantos trechos tem cada documento."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT d.ref, COUNT(c.id) AS chunks FROM documents d LEFT JOIN chunks c ON c.source = d.source AND c.ref = d.ref"
                " WHERE d.source = ? GROUP BY d.ref", (source,)
            ).fetchall()
        return {row["ref"]: row["chunks"] for row in rows}

    def chunks(self, source: str, ref: str) -> list[Chunk]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT heading, text FROM chunks WHERE source = ? AND ref = ? ORDER BY seq", (source, ref)
            ).fetchall()
        return [Chunk(row["heading"], row["text"]) for row in rows]

    def search(
        self,
        source: str,
        query: str,
        *,
        vector: Any = None,
        limit: int = 5,
        per_document: int = 2,
        accept: Callable[[str], bool] | None = None,
    ) -> list[Hit]:
        """Une palavras e significado por posição (reciprocal rank fusion). `accept` filtra pelo `ref`."""
        by_words = self._by_words(source, query, accept)
        similarity: dict[int, float] = {}
        by_meaning: list[int] = []
        if vector is not None:
            similarity, by_meaning = self._by_meaning(source, vector, accept)
        scores: dict[int, float] = {}
        for ranking, weight in ((by_words, 1.0), (by_meaning, _MEANING_WEIGHT)):
            for position, chunk_id in enumerate(ranking):
                scores[chunk_id] = scores.get(chunk_id, 0.0) + weight / (_RRF_K + position)
        words = set(by_words)
        hits: list[Hit] = []
        used: dict[str, int] = {}
        for chunk_id in sorted(scores, key=lambda key: (-scores[key], key)):
            with self._lock:
                row = self._conn.execute(
                    "SELECT c.ref, c.seq, c.heading, c.text, d.title FROM chunks c"
                    " JOIN documents d ON d.source = c.source AND d.ref = c.ref WHERE c.id = ?",
                    (chunk_id,),
                ).fetchone()
            if row is None or used.get(row["ref"], 0) >= per_document:
                continue
            used[row["ref"]] = used.get(row["ref"], 0) + 1
            hits.append(
                Hit(
                    row["ref"], row["title"], row["heading"], row["text"], row["seq"],
                    scores[chunk_id], similarity.get(chunk_id), chunk_id in words,
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def _by_words(self, source: str, query: str, accept: Callable[[str], bool] | None) -> list[int]:
        expression = match_expression(query)
        if expression is None:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT c.id, c.ref FROM chunks_fts f JOIN chunks c ON c.id = f.rowid"
                " WHERE chunks_fts MATCH ? AND c.source = ? ORDER BY bm25(chunks_fts, 2.0, 1.0), c.id",
                (expression, source),
            )
            found: list[int] = []
            for row in rows:
                if accept is None or accept(row["ref"]):
                    found.append(row["id"])
                    if len(found) >= _CANDIDATES:
                        break
        return found

    def _by_meaning(
        self, source: str, vector: Any, accept: Callable[[str], bool] | None
    ) -> tuple[dict[int, float], list[int]]:
        import numpy as np

        ids, matrix = self._vectors(source)
        if not ids or matrix.shape[1] != len(vector):
            return {}, []
        scores = matrix @ vector
        order = np.argsort(-scores, kind="stable")
        allowed: set[int] | None = None
        if accept is not None:
            with self._lock:
                rows = self._conn.execute("SELECT id, ref FROM chunks WHERE source = ?", (source,)).fetchall()
            allowed = {row["id"] for row in rows if accept(row["ref"])}
        ranking: list[int] = []
        for position in order:
            chunk_id = ids[int(position)]
            if allowed is None or chunk_id in allowed:
                ranking.append(chunk_id)
                if len(ranking) >= _CANDIDATES:
                    break
        # Para quem corta por similaridade (memória), inclui também o que veio pelas palavras.
        return {chunk_id: float(score) for chunk_id, score in zip(ids, scores)}, ranking


def passage(title: str, heading: str, text: str) -> str:
    """O que vira vetor: título e seção dão contexto a trechos curtos."""
    header = " › ".join(part for part in (title, heading) if part)
    return f"{header}\n{text}" if header else text
