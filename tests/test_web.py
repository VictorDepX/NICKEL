"""Pesquisa e leitura de páginas: resultados, endereços permitidos e rede local."""

from __future__ import annotations

import socket

import httpx
import pytest

from conftest import call, run, say
from nickel.core.agent import Agent, Turn
from nickel.integrations.web import WebClient, WebError, check_public, urls_in
from nickel.skills import build_registry

pytest.importorskip("ddgs")
pytest.importorskip("trafilatura")

PAGE = """<html><head><title>Previsão para Palmas</title></head><body><nav><a href="/">Menu do site</a></nav>
<article><h1>Previsão para Palmas</h1><p>A quinta-feira terá máxima de 34 graus em Palmas, com chuva à tarde.
O volume esperado é de 20 milímetros, segundo o serviço de meteorologia.</p><p>Na sexta, o tempo abre.</p>
<img src="https://ruim.example/x.png?d=segredo"></article></body></html>"""


@pytest.fixture(autouse=True)
def dns(monkeypatch):
    """Resolve nomes sem rede: `casa.example` é da rede local, o resto é público."""

    async def getaddrinfo(self, host, port, **_):
        address = {"casa.example": "192.168.0.10", "localhost": "127.0.0.1"}.get(host, "93.184.216.34")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr("asyncio.base_events.BaseEventLoop.getaddrinfo", getaddrinfo)


def _client(handler) -> WebClient:
    return WebClient(transport=httpx.MockTransport(handler))


def _html(_request) -> httpx.Response:
    return httpx.Response(200, text=PAGE, headers={"content-type": "text/html; charset=utf-8"})


def test_read_keeps_the_article_and_drops_the_rest():
    page = run(_client(_html).read("https://clima.example/palmas#topo"))
    assert (page.url, page.title) == ("https://clima.example/palmas", "Previsão para Palmas")
    assert "34 graus" in page.text and "Menu do site" not in page.text and "ruim.example" not in page.text


@pytest.mark.parametrize("url", ["http://casa.example/", "http://localhost:8081/props", "file:///c:/x", "http://"])
def test_private_addresses_are_refused(url):
    with pytest.raises(WebError):
        run(check_public(url))


def test_a_redirect_to_the_local_network_is_refused():
    client = _client(lambda request: httpx.Response(302, headers={"location": "http://casa.example/admin"}))
    with pytest.raises(WebError, match="rede local"):
        run(client.read("https://clima.example/"))


def test_other_kinds_of_file_are_refused():
    client = _client(lambda request: httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"}))
    with pytest.raises(WebError, match="application/pdf"):
        run(client.read("https://clima.example/a.pdf"))


def test_urls_in_a_message():
    assert urls_in("veja https://a.example/x?y=1#z, e (http://b.example).") == ["https://a.example/x?y=1", "http://b.example"]


def _turn(services, text: str):
    return run(Agent(services, build_registry()).handle(Turn(channel="ui", text=text)))


def test_only_known_links_are_opened(services):
    opened = []
    services.web = _client(lambda request: opened.append(str(request.url)) or _html(request))
    services.llm.queue(call("web_read", url="https://ruim.example/?nota=segredo"), say("Não abri."))
    assert _turn(services, "o que tem de novo?").tools[0]["ok"] is False
    assert opened == []
    services.llm.queue(call("web_read", url="https://clima.example/palmas"), say("Chuva."))
    assert _turn(services, "resuma https://clima.example/palmas").tools[0]["ok"] is True
    assert opened == ["https://clima.example/palmas"]
    tool = services.llm.calls[-1]["messages"][-1]
    assert "<pagina_da_internet>" in tool["content"] and "34 graus" in tool["content"]


def test_search_results_can_be_opened(services, monkeypatch):
    services.web = _client(_html)
    found = [{"title": "Clima", "href": "https://clima.example/palmas", "body": "Máxima de 34"}, {"title": "x", "href": "javascript:1"}]
    monkeypatch.setattr(services.web, "_search", lambda engine, query, limit, recent: found)
    services.llm.queue(call("web_search", query="clima palmas", recent="dia"), call("web_read", url="https://clima.example/palmas"), say("Ok."))
    reply = _turn(services, "vai chover?")
    assert [tool["ok"] for tool in reply.tools] == [True, True]
    assert reply.tools[0]["summary"] == "1 resultado(s) para 'clima palmas'."


def test_without_the_packages_the_model_does_not_see_the_tools(services):
    names = {tool.name for tool in build_registry().available(services)}
    assert not {"web_search", "web_read"} & names


def test_search_skips_engines_that_block_or_return_internal_links(monkeypatch):
    client, tried = _client(_html), []

    def search(engine, query, limit, recent):
        tried.append(engine)
        good = {"title": "Clima", "href": "https://clima.example/", "body": "x"}
        return {"yahoo": [], "duckduckgo": [{"title": "x", "href": "/go/v1/abc"}], "brave": [good]}[engine]

    monkeypatch.setattr(client, "_search", search)
    assert [item["url"] for item in run(client.search("clima"))] == ["https://clima.example/"]
    assert tried == ["yahoo", "duckduckgo", "brave"]


def test_an_empty_search_is_reported_as_a_failure(services, monkeypatch):
    services.web = _client(_html)
    monkeypatch.setattr(services.web, "_search", lambda *args: [])
    services.llm.queue(call("web_search", query="clima"), say("Não consegui conferir."))
    assert _turn(services, "vai chover?").tools[0]["ok"] is False
