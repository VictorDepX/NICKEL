"""Manutenção diária do banco: cópia de segurança e limite da auditoria."""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from nickel.core.db import Database, iso, utcnow

if TYPE_CHECKING:  # pragma: no cover
    from nickel.config import Settings

log = logging.getLogger(__name__)

_BACKUP_NAME = re.compile(r"^nickel-\d{4}-\d{2}-\d{2}\.db$")


def backups(directory: Path) -> list[Path]:
    """Cópias existentes, da mais nova para a mais antiga."""
    if not directory.is_dir():
        return []
    return sorted((p for p in directory.iterdir() if _BACKUP_NAME.match(p.name)), reverse=True)


def backup(db: Database, directory: Path, keep: int, now: datetime | None = None) -> Path | None:
    """Copia o banco uma vez por dia, com o NICKEL em uso. Só troca a cópia do dia depois de conferir a nova."""
    if keep <= 0:
        return None
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"nickel-{(now or datetime.now()).date().isoformat()}.db"
    if target.exists():
        return None
    partial = target.with_suffix(".tmp")
    partial.unlink(missing_ok=True)
    copy = sqlite3.connect(partial)
    try:
        db.backup_to(copy)
        result = copy.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        copy.close()
    if result != "ok":
        partial.unlink(missing_ok=True)
        raise sqlite3.DatabaseError(f"a cópia do banco não passou na verificação: {result}")
    partial.replace(target)
    for old in backups(directory)[keep:]:
        old.unlink(missing_ok=True)
    return target


def prune_audit(db: Database, days: int) -> int:
    """Apaga eventos de auditoria mais velhos que `days` dias (0 = guarda tudo)."""
    if days <= 0:
        return 0
    return db.delete("DELETE FROM audit WHERE at < ?", (iso(utcnow() - timedelta(days=days), ms=True),))


def daily(db: Database, settings: "Settings") -> None:
    """A cópia vem antes da limpeza: o que a limpeza apaga ainda fica na cópia do dia."""
    try:
        if path := backup(db, settings.backup_dir, settings.backup_keep):
            log.info("Banco copiado para %s", path)
    except (OSError, sqlite3.Error):
        log.exception("falha ao copiar o banco")
        return  # sem cópia, não apaga nada
    if removed := prune_audit(db, settings.audit_days):
        log.info("%s evento(s) antigo(s) de auditoria removido(s)", removed)
