"""Pesquisa na internet (ddgs, sem chave) e leitura de páginas públicas.

O modelo só abre endereços que o usuário mandou ou que a pesquisa trouxe (`WebClient.allowed`): assim, uma página
maliciosa não consegue fazê-lo montar um endereço com dados das notas dentro. Endereços da rede local são recusados.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx

log = logging.getLogger(__name__)

MAX_BYTES = 3 * 1024 * 1024
MAX_HOPS = 5
MAX_ALLOWED = 300
TIMEOUT = 15.0
ENGINES = ("yahoo", "yahoo", "auto", "auto")  # o Yahoo falha às vezes e acerta em seguida; `auto` sorteia entre todos
_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
_URL = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)


class WebError(RuntimeError):
    """Pesquisa ou leitura que falhou; a mensagem vai para o modelo e para o usuário."""


@dataclass(frozen=True)
class WebPage:
    url: str
    title: str
    text: str


def urls_in(text: str) -> list[str]:
    return [clean_url(match.rstrip(".,;:!?)]}*_")) for match in _URL.findall(text or "")]


def clean_url(url: str) -> str:
    return urldefrag(url.strip())[0]


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def check_public(url: str) -> None:
    """Recusa o que não é http(s) ou aponta para este PC ou para a rede de casa."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise WebError("só abro endereços http ou https")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        found = await asyncio.get_running_loop().getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    except (OSError, ValueError) as exc:
        raise WebError(f"não achei o endereço {parts.hostname}") from exc
    if not found or not all(_public(item[4][0]) for item in found):
        raise WebError("esse endereço é da rede local")


def extract(html: str, url: str) -> WebPage:
    """Título e texto principal, sem menus nem anúncios."""
    import trafilatura

    metadata = trafilatura.extract_metadata(html, default_url=url)
    text = trafilatura.extract(html, url=url, output_format="markdown", include_comments=False, include_tables=True)
    if not text:
        raise WebError("a página não tem texto legível (pode depender de JavaScript ou de login)")
    return WebPage(url, (metadata.title if metadata else None) or urlsplit(url).hostname or url, text)


class WebClient:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None, region: str = "br-pt") -> None:
        self.region = region
        self._transport = transport
        self._allowed: OrderedDict[str, None] = OrderedDict()

    def allow(self, urls: list[str]) -> None:
        for url in urls:
            self._allowed[clean_url(url)] = None
            self._allowed.move_to_end(clean_url(url))
        while len(self._allowed) > MAX_ALLOWED:
            self._allowed.popitem(last=False)

    def allowed(self, url: str) -> bool:
        return clean_url(url) in self._allowed

    async def search(self, query: str, *, limit: int = 5, recent: str | None = None) -> list[dict[str, str]]:
        """Insiste até um buscador trazer links de verdade.

        Medido no PC em 23/12/2026: DuckDuckGo, Brave, Mojeek e Startpage sempre vazios (bloqueio), e um dos
        buscadores do modo automático devolve endereços internos em vez dos sites. "Vazio" e "bloqueado" chegam iguais.
        """
        for engine in ENGINES:
            found = await asyncio.to_thread(self._search, engine, query, limit, recent)
            results = [
                {
                    "title": str(item.get("title") or ""),
                    "url": clean_url(str(item["href"])),
                    "text": str(item.get("body") or "")[:400],
                }
                for item in found
                if str(item.get("href") or "").startswith(("http://", "https://"))
            ][:limit]
            if results:
                self.allow([item["url"] for item in results])
                return results
        return []

    def _search(self, engine: str, query: str, limit: int, recent: str | None) -> list[dict[str, Any]]:
        from ddgs import DDGS
        from ddgs.exceptions import DDGSException

        try:
            return DDGS(timeout=8).text(query, region=self.region, max_results=limit, timelimit=recent, backend=engine)
        except DDGSException as exc:
            log.info("pesquisa em %s sem resultado: %s", engine, exc)
            return []

    async def read(self, url: str) -> WebPage:
        current = clean_url(url)
        async with httpx.AsyncClient(
            timeout=TIMEOUT, transport=self._transport, headers={"User-Agent": _AGENT, "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.7"}
        ) as client:
            for _hop in range(MAX_HOPS):
                await check_public(current)
                try:
                    async with client.stream("GET", current) as response:
                        if response.is_redirect:
                            current = urljoin(current, response.headers.get("location", ""))
                            continue
                        return await asyncio.to_thread(extract, await self._body(response), current)
                except httpx.HTTPError as exc:
                    raise WebError(f"a página não respondeu ({type(exc).__name__})") from exc
        raise WebError("a página redireciona demais")

    @staticmethod
    async def _body(response: httpx.Response) -> str:
        if response.status_code >= 400:
            raise WebError(f"a página respondeu com erro {response.status_code}")
        kind = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if kind and kind not in {"text/html", "application/xhtml+xml", "text/plain"}:
            raise WebError(f"é um arquivo ({kind}), não uma página. Peça ao usuário para baixar e anexar")
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                break
        return bytes(body[:MAX_BYTES]).decode(response.charset_encoding or "utf-8", errors="replace")
