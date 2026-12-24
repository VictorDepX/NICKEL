"""Leitura dos arquivos enviados na Conversa."""

from __future__ import annotations

from typing import Any

from nickel.core.files import KEEP_DAYS, page_text
from nickel.core.library import paginate, snippet
from nickel.core.skills import ToolContext, ToolRegistry, ToolResult

_FILE = {"type": "string", "description": "Id ou nome do arquivo anexado"}


def _available(services) -> bool:
    return services.files is not None and services.files.any()


def _missing(name: str) -> ToolResult:
    return ToolResult.fail(f"Não achei o arquivo '{name}' (anexos são apagados depois de {KEEP_DAYS} dias).")


def register(registry: ToolRegistry) -> None:
    @registry.add(
        "file_search",
        "Procura um assunto dentro de um arquivo anexado na conversa. Devolve trechos com a página ou seção.",
        {"type": "object", "properties": {"file": _FILE, "query": {"type": "string"}}, "required": ["file", "query"]},
        available=_available,
        attachment=True,
    )
    async def file_search(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        files = ctx.services.files
        row = files.find(args["file"])
        if row is None:
            return _missing(args["file"])
        hits = await files.library.search_file(row["id"], args["query"])
        if not hits:
            return ToolResult(True, f"Nada sobre '{args['query']}' em {row['name']}.", {"results": []})
        results = [{"section": hit.heading, "text": snippet(hit.text, args["query"], 900)} for hit in hits]
        return ToolResult(True, f"{len(results)} trecho(s) de {row['name']}.", {"results": results}, max_chars=7000)

    @registry.add(
        "file_read",
        "Lê uma parte de um arquivo anexado na conversa.",
        {
            "type": "object",
            "properties": {
                "file": _FILE,
                "part": {"type": "integer", "description": "Parte a ler, a partir de 1"},
                "page": {"type": "integer", "description": "Em PDF: página em que a leitura começa"},
            },
            "required": ["file"],
        },
        available=_available,
        attachment=True,
    )
    async def file_read(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        files = ctx.services.files
        row = files.find(args["file"])
        text = files.text(row["id"]) if row else None
        if text is None:
            return _missing(args["file"])
        if args.get("page"):
            start = page_text(text, args["page"])
            if start is None:
                return ToolResult.fail(f"{row['name']} não tem a página {args['page']} (vai até {row['pages'] or 1}).")
            page = paginate(start, args.get("part") or 1)
            where = f"a partir da página {args['page']}"
        else:
            page = paginate(text, args.get("part") or 1)
            where = f"parte {page.part} de {page.parts}"
        data = {"text": page.text, "part": page.part, "parts": page.parts}
        return ToolResult(True, f"{row['name']}, {where}.", data, max_chars=len(page.text) * 2 + 500)
