"""Relatório em Markdown de uma execução (run) a partir dos eventos de auditoria."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from nickel.core.db import parse_iso

if TYPE_CHECKING:  # pragma: no cover
    from nickel.core.stores import StoredMessage


def fmt_ms(ms: int | float | None) -> str:
    if ms is None:
        return "-"
    ms = int(ms)
    if ms < 1000:
        return f"{ms} ms"
    return f"{ms / 1000:.1f}".replace(".", ",") + " s"


def run_duration(events: list[dict[str, Any]]) -> int:
    """Duração do run: a do `turn/done|error` quando existe; senão a soma das durações (igual a `AuditLog.runs`)."""
    for e in sorted(events, key=lambda e: e["id"], reverse=True):
        if e["kind"] == "turn" and e["status"] in ("done", "error") and e.get("duration_ms") is not None:
            return int(e["duration_ms"])
    return sum(e.get("duration_ms") or 0 for e in events)


def _cell(value: Any) -> str:
    return str(value if value is not None else "-").replace("|", "\\|").replace("\n", " ")


def _hour(at: str) -> str:
    return at[11:19] if len(at) >= 19 else at


def render_conversation(row: dict[str, Any], messages: "list[StoredMessage]", timezone: str) -> str:
    """Conversa avulsa em Markdown, com data e hora locais."""
    tz = ZoneInfo(timezone)
    parts = [f"# {row['title'] or 'Conversa'}"]
    for message in messages:
        who = "Você" if message.role == "user" else "NICKEL"
        when = parse_iso(message.created_at).astimezone(tz).strftime("%d/%m/%Y %H:%M")
        files = [str(item.get("name") or "imagem") for item in message.attachments if item.get("type") in {"image", "file"}]
        attached = f"\n\n*Anexos: {', '.join(files)}*" if files else ""
        parts.append(f"**{who}** · {when}{attached}\n\n{message.content}")
    return "\n\n".join(parts) + "\n"


def render_run_report(events: list[dict[str, Any]]) -> str:
    if not events:
        return "# Execução sem eventos\n"
    events = sorted(events, key=lambda e: e["id"])
    run_id = events[0].get("run_id") or "-"
    total = run_duration(events)
    lines = [
        f"# Execução {run_id}",
        "",
        f"- Data: {events[0]['at']}",
        f"- Duração: {fmt_ms(total)}",
        f"- Eventos: {len(events)}",
        "",
        "## Etapas",
        "",
        "| hora | tipo | nome | status | ms |",
        "| --- | --- | --- | --- | --- |",
    ]
    for e in events:
        if e["kind"] == "reasoning" and e["status"] == "progress":
            continue  # parciais do raciocínio: o `final` do passo resume tudo
        ms = e.get("duration_ms")
        lines.append(
            f"| {_hour(e['at'])} | {_cell(e['kind'])} | {_cell(e['name'])} | {_cell(e['status'])} | "
            f"{'' if ms is None else ms} |"
        )

    lines += ["", "## Ferramentas", ""]
    tools = [e for e in events if e["kind"] == "tool" and e["status"] in ("ok", "error")]
    if tools:
        for e in tools:
            summary = (e.get("detail") or {}).get("summary") or ""
            extra = f": {summary}" if summary else ""
            lines.append(f"- {e['name']} ({e['status']}, {fmt_ms(e.get('duration_ms'))}){extra}")
    else:
        lines.append("Nenhuma ferramenta executada.")

    lines += ["", "## Raciocínio", ""]
    reasoning = [e for e in events if e["kind"] == "reasoning"]
    final = next((e for e in reversed(reasoning) if e["status"] == "final"), None)
    if final:
        detail = final.get("detail") or {}
        headline = detail.get("headline")
        conclusion = detail.get("conclusion") or detail.get("text")
        if headline:
            lines.append(f"**{headline}**")
            lines.append("")
        lines.append(str(conclusion) if conclusion else "sem raciocínio expandido")
    else:
        lines.append("sem raciocínio expandido")

    lines += ["", "## Erros", ""]
    errors = [e for e in events if e["status"] == "error"]
    if errors:
        for e in errors:
            detail = (e.get("detail") or {}).get("detail") or (e.get("detail") or {}).get("summary") or ""
            lines.append(f"- {e['kind']}/{e['name']}: {detail}".rstrip(": "))
    else:
        lines.append("Nenhum erro.")
    return "\n".join(lines) + "\n"
