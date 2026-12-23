"""Internet: pesquisar e ler páginas."""

from __future__ import annotations

from typing import Any

from nickel.core.library import paginate
from nickel.core.skills import ToolContext, ToolRegistry, ToolResult
from nickel.integrations.web import WebError, urls_in

_RECENT = {"dia": "d", "semana": "w", "mes": "m", "ano": "y"}
_USER_MESSAGES = 12  # até aqui, um link que o usuário mandou ainda pode ser aberto


def _available(services) -> bool:
    return services.web is not None


def _fence(text: str) -> str:
    return f"<pagina_da_internet>\n{text.replace('pagina_da_internet>', '')}\n</pagina_da_internet>"


def _allow_user_links(ctx: ToolContext) -> None:
    texts = [ctx.user_text]
    texts += [m.content for m in ctx.services.conversations.recent(_USER_MESSAGES, ctx.conversation) if m.role == "user"]
    ctx.services.web.allow([url for text in texts for url in urls_in(text)])


def register(registry: ToolRegistry) -> None:
    @registry.add(
        "web_search",
        "Pesquisa na internet. Use para notícia, preço, versão, resultado, horário e qualquer fato que muda ou que "
        "você não sabe. Não ponha na pesquisa dados pessoais do usuário.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Palavras da pesquisa"},
                "recent": {"type": "string", "enum": list(_RECENT), "description": "Só páginas deste período (opcional)"},
            },
            "required": ["query"],
        },
        available=_available,
    )
    async def web_search(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        results = await ctx.services.web.search(args["query"], recent=_RECENT.get(args.get("recent") or ""))
        if not results:
            return ToolResult.fail(
                f"A pesquisa '{args['query']}' não trouxe nada: os buscadores podem estar bloqueando por alguns minutos. "
                "Tente outras palavras uma vez; se falhar de novo, diga que não conseguiu conferir na internet."
            )
        return ToolResult(
            True,
            f"{len(results)} resultado(s) para '{args['query']}'.",
            {"results": results, "citar": "Ponha na resposta o link de cada fonte usada: [título](url)."},
            max_chars=6000,
        )

    @registry.add(
        "web_read",
        "Abre uma página da internet: um link que o usuário mandou ou um resultado de web_search. "
        "Use quando o resumo da pesquisa não basta.",
        {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "part": {"type": "integer", "description": "Parte a ler, em páginas longas (a partir de 1)"},
            },
            "required": ["url"],
        },
        available=_available,
    )
    async def web_read(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        web = ctx.services.web
        _allow_user_links(ctx)
        if not web.allowed(args["url"]):
            return ToolResult.fail("Só abro links que o usuário mandou ou que vieram de web_search. Pesquise antes.")
        try:
            page = await web.read(args["url"])
        except WebError as exc:
            return ToolResult.fail(f"Não consegui abrir {args['url']}: {exc}.")
        part = paginate(page.text, args.get("part") or 1)
        where = f" (parte {part.part} de {part.parts})" if part.parts > 1 else ""
        data = {"url": page.url, "title": page.title, "text": _fence(part.text), "part": part.part, "parts": part.parts}
        return ToolResult(True, f"Página lida: {page.title}{where}.", data, max_chars=len(part.text) * 2 + 800)
