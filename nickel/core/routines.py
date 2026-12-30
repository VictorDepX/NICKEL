"""Rotinas: pedidos que o NICKEL faz a si mesmo em horários marcados (ex.: briefing diário).

Cada rotina escreve na própria conversa. Se o modelo estava desligado, a rotina o liga e o desliga ao terminar.
Quando ele não pode ligar (vídeo renderizando, pouca RAM), ela tenta de novo a cada `RETRY` até `WINDOW` depois
do horário; a mesma janela vale para o PC que ligou tarde.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from nickel.core.agent import Turn
from nickel.core.db import Database, iso, parse_iso, utcnow

if TYPE_CHECKING:  # pragma: no cover
    from nickel.core.agent import Agent
    from nickel.services import Services

log = logging.getLogger(__name__)

POLL_SECONDS = 20
WINDOW = timedelta(hours=3)
RETRY = timedelta(minutes=10)
MAX_ROUTINES = 30
EVERY_DAY = "0123456"  # segunda = 0, como em `datetime.weekday()`
_CLOCK = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_FIELDS = ("title", "prompt", "time", "days", "speak", "enabled")


class RoutineError(ValueError):
    """Rotina inválida; a mensagem é para o usuário."""


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    """Valida só os campos presentes em `data`."""
    clean: dict[str, Any] = {}
    for key, label, limit in (("title", "um nome", 80), ("prompt", "o pedido", 2000)):
        if key in data:
            clean[key] = str(data[key] or "").strip()[:limit]
            if not clean[key]:
                raise RoutineError(f"Escreva {label}.")
    if "time" in data:
        match = _CLOCK.match(str(data["time"] or "").strip())
        if not match:
            raise RoutineError("Horário inválido: use HH:MM.")
        clean["time"] = f"{int(match[1]):02d}:{match[2]}"
    if "days" in data:
        clean["days"] = "".join(sorted(set(str(data["days"])) & set(EVERY_DAY)))
        if not clean["days"]:
            raise RoutineError("Escolha pelo menos um dia.")
    for key in ("speak", "enabled"):
        if key in data:
            clean[key] = int(bool(data[key]))
    return clean


def last_slot(routine: dict[str, Any], now: datetime) -> datetime | None:
    """Último horário marcado até `now` (com fuso), no máximo uma semana atrás."""
    hour, minute = (int(part) for part in routine["time"].split(":"))
    for back in range(8):
        slot = (now - timedelta(days=back)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        if slot <= now and str(slot.weekday()) in routine["days"]:
            return slot
    return None


def next_slot(routine: dict[str, Any], now: datetime) -> datetime | None:
    if not routine["enabled"]:
        return None
    hour, minute = (int(part) for part in routine["time"].split(":"))
    for ahead in range(8):
        slot = (now + timedelta(days=ahead)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        if slot > now and str(slot.weekday()) in routine["days"]:
            return slot
    return None


class RoutineStore:
    def __init__(self, db: Database, timezone: str) -> None:
        self.db = db
        self.tz = ZoneInfo(timezone)

    def now(self) -> datetime:
        return utcnow().astimezone(self.tz)

    def all(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM routines ORDER BY time, id")
        now = self.now()
        for row in rows:
            upcoming = next_slot(row, now)
            row.update(speak=bool(row["speak"]), enabled=bool(row["enabled"]), next_run=iso(upcoming) if upcoming else None)
        return rows

    def get(self, routine_id: int) -> dict[str, Any] | None:
        return next((row for row in self.all() if row["id"] == routine_id), None)

    def create(self, data: dict[str, Any], workspace: str) -> dict[str, Any]:
        clean = _clean({"days": EVERY_DAY, "speak": False, "enabled": True, **{k: data.get(k, "") for k in ("title", "prompt", "time")}, **data})
        if len(self.all()) >= MAX_ROUTINES:
            raise RoutineError(f"O limite é de {MAX_ROUTINES} rotinas.")
        now = iso(utcnow())  # `last_run` = agora: um horário que já passou hoje só vale a partir do próximo
        routine_id = self.db.execute(
            "INSERT INTO routines (title, prompt, time, days, speak, enabled, workspace, last_run, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*(clean[key] for key in _FIELDS), workspace, now, now),
        )
        return self.get(routine_id)

    def update(self, routine_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        clean = _clean({key: value for key, value in data.items() if key in _FIELDS})
        if {"time", "days", "enabled"} & clean.keys():
            clean["last_run"] = iso(utcnow())
        for key, value in clean.items():
            self.db.execute(f"UPDATE routines SET {key} = ? WHERE id = ?", (value, routine_id))
        return self.get(routine_id)

    def delete(self, routine_id: int) -> bool:
        return bool(self.db.delete("DELETE FROM routines WHERE id = ?", (routine_id,)))

    def mark(self, routine_id: int, *, status: str, detail: str = "", chat: str | None = None, ran: bool = True) -> None:
        self.db.execute(
            "UPDATE routines SET last_status = ?, last_detail = ?, chat = COALESCE(?, chat),"
            " last_run = CASE WHEN ? THEN ? ELSE last_run END WHERE id = ?",
            (status, detail[:300], chat, ran, iso(utcnow()), routine_id),
        )


class RoutineRunner:
    def __init__(self, services: "Services", agent: "Agent") -> None:
        self.services = services
        self.agent = agent
        self.store: RoutineStore = services.routines
        self._retry_at: dict[int, datetime] = {}
        self._running: set[int] = set()

    def due(self, now: datetime) -> list[tuple[dict[str, Any], datetime]]:
        found = []
        for routine in self.store.all():
            slot = last_slot(routine, now) if routine["enabled"] else None
            if slot is None or now - slot > WINDOW or parse_iso(routine["last_run"]) >= slot:
                continue
            if self._retry_at.get(routine["id"], now) <= now:
                found.append((routine, slot))
        return found

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                for routine, slot in self.due(self.store.now()):
                    await self.execute(routine, slot)
            except Exception:
                log.exception("ciclo de rotinas falhou")
            try:
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
            except asyncio.TimeoutError:
                pass

    async def execute(self, routine: dict[str, Any], slot: datetime | None = None) -> bool:
        """Roda uma rotina. Sem `slot` (botão "Rodar agora"), não há nova tentativa."""
        if routine["id"] in self._running:
            return False
        self._running.add(routine["id"])
        try:
            return await self._execute(routine, slot)
        finally:
            self._running.discard(routine["id"])

    async def _execute(self, routine: dict[str, Any], slot: datetime | None) -> bool:
        services, store = self.services, self.store
        llama = services.llama
        was_off = llama is not None and await llama.state() in {"off", "sleeping"}
        chat = routine["chat"]
        if not chat or services.conversations.get(chat) is None:
            chat = services.conversations.create(routine["workspace"], routine["title"], fixed=True)["id"]
        before = services.conversations.recent(1, chat)
        services.audit.record("routine", routine["title"], "start", {"id": routine["id"], "chat": chat})
        try:
            reply = await self.agent.handle(Turn(channel="rotina", text=routine["prompt"], chat=chat))
            failed = reply.text if reply.failed else ""
        except Exception as exc:
            log.exception("rotina %s falhou", routine["title"])
            reply, failed = None, str(exc) or type(exc).__name__
        finally:
            if was_off and not self.agent.busy:
                await llama.stop()
        if failed:
            again = slot is not None and store.now() + RETRY <= slot + WINDOW
            if again:
                self._retry_at[routine["id"]] = store.now() + RETRY
                services.conversations.hide_from(before[0].id + 1 if before else 0, chat)  # só a última tentativa fica
            store.mark(routine["id"], status="retry" if again else "error", detail=failed, chat=chat, ran=not again)
            services.audit.record("routine", routine["title"], "retry" if again else "error", {"id": routine["id"], "detail": failed})
            if not again:
                await self._notify(f"{routine['title']}: não rodou. {failed}", chat)
            return False
        self._retry_at.pop(routine["id"], None)
        store.mark(routine["id"], status="done", chat=chat)
        services.audit.record("routine", routine["title"], "done", {"id": routine["id"], "chat": chat, "text": reply.text})
        await self._notify(f"{routine['title']}: {reply.text}", chat)
        if routine["speak"] and services.tts is not None and not services.speaking():
            await services.speak(reply.text, source="routine")
        return True

    async def _notify(self, text: str, chat: str) -> None:
        if self.services.outbound is not None:
            await self.services.outbound.notify(text, channel="rotina", page=f"conversa/{chat}", record=False)
