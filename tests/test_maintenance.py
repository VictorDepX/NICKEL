"""Cópia diária do banco e limite da auditoria."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from nickel.config import Settings
from nickel.core import maintenance
from nickel.core.db import Database, iso, utcnow
from nickel.core.stores import AuditLog, MemoryStore

DAY = datetime(2026, 12, 23, 9)


def _settings(tmp_path, **changes) -> Settings:
    return Settings(data_dir=tmp_path / "data", **changes)


def test_backup_is_a_working_copy_and_runs_once_a_day(tmp_path):
    db = Database(tmp_path / "nickel.db")
    MemoryStore(db).save("time", "Palmas")
    path = maintenance.backup(db, tmp_path / "copias", 7, DAY)
    assert path.name == "nickel-2026-12-23.db"
    copy = sqlite3.connect(path)
    assert copy.execute("SELECT value FROM memory").fetchall() == [("Palmas",)]
    copy.close()
    assert maintenance.backup(db, tmp_path / "copias", 7, DAY) is None


def test_backup_keeps_only_the_newest_and_ignores_other_files(tmp_path):
    db = Database(tmp_path / "nickel.db")
    folder = tmp_path / "copias"
    folder.mkdir()
    (folder / "meu-arquivo.db").write_text("não mexa")
    for day in range(5):
        maintenance.backup(db, folder, 3, DAY + timedelta(days=day))
    assert [p.name for p in maintenance.backups(folder)] == [f"nickel-2026-12-{d}.db" for d in (27, 26, 25)]
    assert (folder / "meu-arquivo.db").exists()


def _event(db: Database, days_ago: int) -> None:
    db.execute(
        "INSERT INTO audit (at, kind, name, status) VALUES (?, 'tool', 'x', 'ok')",
        (iso(utcnow() - timedelta(days=days_ago), ms=True),),
    )


def test_daily_prunes_old_audit_after_copying_it(tmp_path):
    settings = _settings(tmp_path, audit_days=30)
    db = Database(settings.db_path)
    for age in (0, 29, 31, 90):
        _event(db, age)
    maintenance.daily(db, settings)
    assert len(AuditLog(db).recent()) == 2
    copy = sqlite3.connect(maintenance.backups(settings.backup_dir)[0])
    assert copy.execute("SELECT COUNT(*) FROM audit").fetchone() == (4,)
    copy.close()


def test_daily_deletes_nothing_when_the_copy_fails(tmp_path):
    blocked = tmp_path / "arquivo"
    blocked.write_text("")
    settings = _settings(tmp_path, backup_path=blocked)
    db = Database(settings.db_path)
    _event(db, 90)
    maintenance.daily(db, settings)
    assert len(AuditLog(db).recent()) == 1
