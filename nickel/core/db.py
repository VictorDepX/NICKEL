"""SQLite único do NICKEL. Uso single-user: chamadas curtas, serializadas por lock."""

from __future__ import annotations

import json
import sqlite3
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation TEXT NOT NULL,
    channel TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    attachments TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation, id);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    workspace TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pending_actions (
    id TEXT PRIMARY KEY,
    conversation TEXT NOT NULL,
    channel TEXT NOT NULL,
    tool TEXT NOT NULL,
    arguments TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL,
    result TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    due_at TEXT NOT NULL,
    repeat TEXT NOT NULL DEFAULT 'none',
    status TEXT NOT NULL DEFAULT 'scheduled',
    calendar_event_id TEXT,
    created_at TEXT NOT NULL,
    delivered_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(status, due_at);

CREATE TABLE IF NOT EXISTS routines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    prompt TEXT NOT NULL,
    time TEXT NOT NULL,
    days TEXT NOT NULL,
    speak INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    workspace TEXT NOT NULL,
    chat TEXT,
    last_run TEXT NOT NULL,
    last_status TEXT,
    last_detail TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    size INTEGER NOT NULL,
    tokens INTEGER NOT NULL,
    pages INTEGER,
    saved_path TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens (
    name TEXT PRIMARY KEY,
    payload BLOB NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}',
    run_id TEXT,
    duration_ms INTEGER
);

CREATE TABLE IF NOT EXISTS folders (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    mode TEXT NOT NULL,
    test_command TEXT NOT NULL DEFAULT '',
    snapshot TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS folder_jobs (
    id TEXT PRIMARY KEY,
    folder TEXT NOT NULL,
    kind TEXT NOT NULL,
    request TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    track TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    proposal TEXT NOT NULL DEFAULT '{}',
    view TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_folder_jobs ON folder_jobs(folder, created_at);
CREATE TABLE IF NOT EXISTS folder_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    folder TEXT NOT NULL,
    job TEXT NOT NULL,
    path TEXT NOT NULL,
    existed INTEGER NOT NULL,
    after_hash TEXT NOT NULL,
    added INTEGER NOT NULL,
    removed INTEGER NOT NULL,
    undone INTEGER NOT NULL DEFAULT 0,
    at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processed_inbound (
    message_id TEXT PRIMARY KEY,
    at TEXT NOT NULL
);
"""


def fold(text: str | None) -> str:
    """Minúsculas e sem acentos, para a busca no histórico."""
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime, *, ms: bool = False) -> str:
    """ISO 8601 em UTC; `ms=True` (só a auditoria) guarda milissegundos e ainda ordena junto com o formato antigo."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds" if ms else "seconds")


def parse_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.create_function("fold", 1, fold, deterministic=True)
        with self._lock:
            if str(path) != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)
            self._migrate()

    def _migrate(self) -> None:
        """Migrações aditivas: só ADD COLUMN / CREATE INDEX."""
        cols = {row["name"] for row in self._conn.execute("PRAGMA table_info(audit)").fetchall()}
        if "run_id" not in cols:
            self._conn.execute("ALTER TABLE audit ADD COLUMN run_id TEXT")
        if "duration_ms" not in cols:
            self._conn.execute("ALTER TABLE audit ADD COLUMN duration_ms INTEGER")
        cols = {row["name"] for row in self._conn.execute("PRAGMA table_info(memory)").fetchall()}
        if "pinned" not in cols:
            self._conn.execute("ALTER TABLE memory ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
        if "last_used_at" not in cols:
            self._conn.execute("ALTER TABLE memory ADD COLUMN last_used_at TEXT")
        cols = {row["name"] for row in self._conn.execute("PRAGMA table_info(messages)").fetchall()}
        if "hidden" not in cols:  # versões trocadas por "Repetir" ou "Editar": saem da tela e do contexto
            self._conn.execute("ALTER TABLE messages ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
        if "workspace" not in cols:  # quem respondeu; nas antigas, vale o workspace da conversa
            self._conn.execute("ALTER TABLE messages ADD COLUMN workspace TEXT")
        cols = {row["name"] for row in self._conn.execute("PRAGMA table_info(conversations)").fetchall()}
        if "fixed" not in cols:  # 1 = o workspace foi escolhido pelo usuário
            self._conn.execute("ALTER TABLE conversations ADD COLUMN fixed INTEGER NOT NULL DEFAULT 0")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_run ON audit(run_id)")

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            return cur.lastrowid if cur.lastrowid is not None else cur.rowcount

    def delete(self, sql: str, params: Iterable[Any] = ()) -> int:
        """Executa um DELETE/UPDATE e devolve as linhas afetadas (`execute` devolve o último rowid inserido)."""
        with self._lock:
            return self._conn.execute(sql, tuple(params)).rowcount

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [dict(row) for row in rows]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def backup_to(self, target: sqlite3.Connection) -> None:
        with self._lock:
            self._conn.backup(target)

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
