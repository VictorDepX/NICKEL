"""Captura de pensamentos e busca de notas no Obsidian."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from nickel.core.library import RESCAN_SECONDS
from nickel.core.skills import ToolContext, ToolRegistry, ToolResult
from nickel.integrations.obsidian import KINDS

_SOURCES = {"whatsapp": "whatsapp", "voice": "voz", "ui": "ui", "claude": "claude"}


def _available(services) -> bool:
    return services.obsidian is not None and services.obsidian.available


def _searchable(services) -> bool:
    return services.library is not None and services.library.has_notes


def _title(ref: str) -> str:
    return ref.rsplit("/", 1)[-1].removesuffix(".md")


def _line(item) -> str:
    return f"{_title(item.ref)}: {item.about}" if item.about else _title(item.ref)


def _connected(services) -> bool:
    return _searchable(services) and services.library.graph is not None and services.library.graph.ready


def register(registry: ToolRegistry) -> None:
    @registry.add(
        "notes_capture",
        "Registra um pensamento avulso, ideia, tarefa solta ou reflexão como nota no Obsidian (pasta de pensamentos). "
        "Organize o conteúdo em markdown limpo sem inventar informação. O texto original é guardado automaticamente.",
        {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Título curto e específico (até ~8 palavras)"},
                "content": {"type": "string", "description": "Conteúdo organizado em markdown"},
                "kind": {"type": "string", "enum": list(KINDS)},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "1 a 4 tags temáticas"},
                "links": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Títulos de notas existentes citadas pelo usuário",
                },
            },
            "required": ["title", "content"],
        },
        available=_available,
    )
    async def notes_capture(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        vault = ctx.services.obsidian
        now = datetime.now(ZoneInfo(ctx.settings.timezone))
        path, links = vault.create_note(
            title=args["title"],
            content=args["content"],
            kind=args.get("kind") or "pensamento",
            tags=args.get("tags") or [],
            links=args.get("links") or [],
            source=_SOURCES.get(ctx.channel, ctx.channel),
            original=ctx.user_text,
            now=now,
            notes_dir=ctx.workspace.notes_dir if ctx.workspace else None,
        )
        if ctx.services.library is not None:
            ctx.services.library.note_changed()
        relative = path.relative_to(vault.vault_path)
        return ToolResult(True, f"Nota criada: {relative}.", {"path": str(relative), "links": links})

    @registry.add(
        "notes_search",
        "Procura por assunto nas notas pessoais do usuário no Obsidian (campanhas, projetos, ideias, referências). "
        "Chame antes de responder ou pedir detalhes quando ele perguntar de algo dele ('minha campanha', 'meu projeto', "
        "'o que eu anotei'). Em query, só as palavras do assunto. `linked` lista notas ligadas às encontradas: se a resposta "
        "depender de uma delas, abra com notes_read.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "folder": {"type": "string", "description": "Só dentro desta pasta do vault (opcional)"},
                "limit": {"type": "integer"},
            },
            "required": ["query"],
        },
        available=_searchable,
        private=True,
    )
    async def notes_search(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        limit = max(1, min(int(args.get("limit") or 5), 10))
        library = ctx.services.library
        # Só na primeira busca do turno: se o modelo procura de novo, é porque quer outra coisa.
        question = "" if ctx.question_searched else ctx.user_text
        ctx.question_searched = True
        found = await library.explore_notes(args["query"], question=question, limit=limit, folder=args.get("folder"))
        hits = found.hits
        audit = ctx.services.audit
        counts = library.index.counts("note")
        audit.record("notes", "search", "compared", {"query": args["query"], "notes": counts["documents"], "chunks": counts["chunks"], "near": found.near})
        if not hits:
            return ToolResult(True, f"Nenhuma nota sobre '{args['query']}'.", {"results": []})
        results = []
        delivered: dict[str, bool] = {}
        for item in await library.passages(hits, args["query"]):
            delivered[item.ref] = delivered.get(item.ref, False) or item.whole
            entry = {"note": item.ref.removesuffix(".md"), "section": item.section or None, "text": item.text}
            if item.whole:
                entry["section"] = "nota inteira"
                if item.ref in ctx.notes_sent:
                    entry["text"] = "(já enviada acima)"
                ctx.notes_sent.add(item.ref)
            results.append({key: value for key, value in entry.items() if value})
        audit.record(
            "notes", "search", "found",
            {"hits": [{"ref": ref, "whole": whole} for ref, whole in delivered.items()], "linked": [item.ref for item in found.linked]},
        )
        titles = ", ".join(dict.fromkeys(hit.title for hit in hits))
        data: dict[str, Any] = {"results": results}
        if found.linked:
            data["linked"] = [_line(item) + f" (ligada a {_title(item.via)})" for item in found.linked]
        return ToolResult(True, f"{len(results)} resultado(s) em: {titles}.", data, max_chars=12000)

    @registry.add(
        "notes_read",
        "Abre uma nota do Obsidian pelo título ou caminho, quando o trecho da busca não basta.",
        {
            "type": "object",
            "properties": {
                "note": {"type": "string", "description": "Título ou caminho da nota"},
                "part": {"type": "integer", "description": "Parte a ler, em notas longas (a partir de 1)"},
            },
            "required": ["note"],
        },
        available=_searchable,
        private=True,
    )
    async def notes_read(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        library = ctx.services.library
        await library.sync_notes(max_age=RESCAN_SECONDS)
        ref, options = library.find_note(args["note"])
        if ref is None:
            hint = f" Existem: {'; '.join(option.removesuffix('.md') for option in options)}." if options else " Procure com notes_search."
            return ToolResult.fail(f"Não achei uma nota única para '{args['note']}'.{hint}")
        page = await library.read_note(ref, args.get("part") or 1)
        ctx.services.audit.record("notes", "read", "read", {"ref": ref, "part": page.part, "parts": page.parts})
        where = f" (parte {page.part} de {page.parts})" if page.parts > 1 else ""
        data = {"text": page.text, "part": page.part, "parts": page.parts}
        return ToolResult(True, f"Nota lida: {ref.removesuffix('.md')}{where}.", data, max_chars=len(page.text) * 2 + 500)

    @registry.add(
        "notes_links",
        "Mostra as notas ligadas a uma nota do Obsidian, nos dois sentidos. Com `to`, o caminho de links entre as duas. "
        "Use para 'o que tem a ver com X', 'qual a relação entre X e Y'.",
        {
            "type": "object",
            "properties": {
                "note": {"type": "string", "description": "Título ou caminho da nota"},
                "to": {"type": "string", "description": "Outra nota, para achar o caminho entre elas (opcional)"},
            },
            "required": ["note"],
        },
        available=_connected,
        private=True,
    )
    async def notes_links(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        library = ctx.services.library
        await library.sync_notes(max_age=RESCAN_SECONDS)
        refs: list[str] = []
        for name in filter(None, (args["note"], args.get("to"))):
            ref, options = library.find_note(name)
            if ref is None:
                hint = f" Existem: {'; '.join(option.removesuffix('.md') for option in options)}." if options else " Procure com notes_search."
                return ToolResult.fail(f"Não achei uma nota única para '{name}'.{hint}")
            refs.append(ref)
        if len(refs) == 2:
            trail = await library.note_path(*refs)
            ctx.services.audit.record("notes", "links", "linked", {"ref": refs[0], "refs": [item.ref for item in trail]})
            if not trail:
                return ToolResult(True, f"Nenhum caminho de links entre {_title(refs[0])} e {_title(refs[1])}.", {"path": []})
            return ToolResult(True, " → ".join(_title(item.ref) for item in trail) + ".", {"path": [_line(item) for item in trail]})
        linked, total = await library.note_links(refs[0])
        ctx.services.audit.record("notes", "links", "linked", {"ref": refs[0], "refs": [item.ref for item in linked]})
        shown = f" Estas são as {len(linked)} mais próximas." if total > len(linked) else ""
        return ToolResult(
            True, f"{_title(refs[0])} tem {total} nota(s) ligada(s).{shown}", {"linked": [f"{item.via} {_line(item)}" for item in linked]}, max_chars=6000
        )
