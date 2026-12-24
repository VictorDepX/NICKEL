"""Criar rotinas pela conversa. O resto (ver, mudar, pausar, apagar) fica na tela Rotinas."""

from __future__ import annotations

from typing import Any

from nickel.core.routines import EVERY_DAY, RoutineError
from nickel.core.skills import ToolContext, ToolRegistry, ToolResult

_DAYS = {"todos": EVERY_DAY, "dias_uteis": "01234", "fim_de_semana": "56"} | {
    name: str(index) for index, name in enumerate(("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"))
}
_LABELS = {"todos": "todo dia", "dias_uteis": "nos dias úteis", "fim_de_semana": "no fim de semana"}


def _describe(args: dict[str, Any]) -> str:
    days = args.get("days") or "todos"
    return f"criar a rotina '{args['title']}', {_LABELS.get(days, days)} às {args['time']}: {args['prompt']}"


def register(registry: ToolRegistry) -> None:
    @registry.add(
        "routine_create",
        "Cria uma rotina: um pedido que o NICKEL executa sozinho em horário fixo (ex.: 'todo dia às 8h me dê um resumo "
        "dos lembretes'). Para só avisar de algo, use reminder_create.",
        {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Nome curto"},
                "prompt": {"type": "string", "description": "O pedido completo, como o usuário faria"},
                "time": {"type": "string", "description": "HH:MM"},
                "days": {"type": "string", "enum": list(_DAYS)},
            },
            "required": ["title", "prompt", "time"],
        },
        confirm=True,
        describe=_describe,
        available=lambda services: services.routines is not None,
    )
    async def routine_create(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        workspace = ctx.workspace.id if ctx.workspace else "geral"
        try:
            row = ctx.services.routines.create({**args, "days": _DAYS[args.get("days") or "todos"]}, workspace)
        except RoutineError as exc:
            return ToolResult.fail(str(exc))
        return ToolResult(True, f"Rotina '{row['title']}' criada para as {row['time']}.", {"id": row["id"]})
