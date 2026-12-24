"""Captura de pensamentos e busca de notas no Obsidian."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from nickel.core.library import RESCAN_SECONDS, snippet
from nickel.core.skills import ToolContext, ToolRegistry, ToolResult
from nickel.integrations.obsidian import KINDS

_SOURCES = {"whatsapp": "whatsapp", "voice": "voz", "ui": "ui", "claude": "claude"}


def _available(services) -> bool:
    return services.obsidian is not None and services.obsidian.available


def _searchable(services) -> bool:
    return services.library is not None and services.library.has_notes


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
        "'o que eu anotei'). Em query, só as palavras do assunto.",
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
        hits = await ctx.services.library.search_notes(args["query"], limit=limit, folder=args.get("folder"))
        if not hits:
            return ToolResult(True, f"Nenhuma nota sobre '{args['query']}'.", {"results": []})
        results = [
            {"note": hit.ref.removesuffix(".md"), "section": hit.heading, "text": snippet(hit.text, args["query"])}
            for hit in hits
        ]
        titles = ", ".join(dict.fromkeys(hit.title for hit in hits))
        return ToolResult(True, f"{len(results)} trecho(s) em: {titles}.", {"results": results}, max_chars=8000)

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
        where = f" (parte {page.part} de {page.parts})" if page.parts > 1 else ""
        data = {"text": page.text, "part": page.part, "parts": page.parts}
        return ToolResult(True, f"Nota lida: {ref.removesuffix('.md')}{where}.", data, max_chars=len(page.text) * 2 + 500)
