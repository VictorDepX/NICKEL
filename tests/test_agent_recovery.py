"""A placa de vídeo caiu no meio da resposta: o NICKEL religa o modelo e refaz o pedido uma vez."""

from __future__ import annotations

import types

import pytest

from nickel.core.agent import Agent, Turn
from nickel.core.llm import LLMError
from nickel.skills import build_registry

from conftest import run, say


@pytest.fixture
def setup(services, llm, monkeypatch):
    calls = {"recover": 0, "answers": [], "works": True}

    async def nothing(*_args, **_kwargs):
        return "ready"

    async def recover():
        calls["recover"] += 1
        return calls["works"]

    services.llama = types.SimpleNamespace(ensure=nothing, recall=nothing, keep=nothing, state=nothing, recover=recover, vision=False)

    async def chat(*_args, on_delta=None, **_kwargs):
        answer = calls["answers"].pop(0)
        if on_delta is not None:
            on_delta("content", "Era uma v")
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(llm, "chat", chat)
    monkeypatch.setattr(llm, "supports_stream", True, raising=False)
    return Agent(services, build_registry()), calls


def ask(agent, text="conte uma história"):
    shown = []
    reply = run(agent.handle(Turn(text=text, channel="ui", on_text=lambda kind, part: shown.append((kind, part)))))
    return reply, shown


LOST = LLMError("decode() failed: vk::Queue::submit: ErrorDeviceLost")


def test_answers_after_the_card_comes_back(setup):
    agent, calls = setup
    calls["answers"] = [LOST, say("Era uma vez um farol.")]
    reply, shown = ask(agent)
    assert (reply.text, reply.failed, calls["recover"]) == ("Era uma vez um farol.", False, 1)
    assert [kind for kind, _ in shown] == ["reset", "delta", "reset", "delta"]  # o pedaço perdido sai da tela


def test_a_second_crash_is_reported(setup):
    agent, calls = setup
    calls["answers"] = [LOST, LOST]
    reply, _ = ask(agent)
    assert reply.failed and "ErrorDeviceLost" in reply.text and calls["recover"] == 1


def test_other_errors_do_not_repeat_the_request(setup):
    agent, calls = setup
    calls["works"], calls["answers"] = False, [LLMError("HTTP 400")]
    reply, _ = ask(agent)
    assert reply.failed and "HTTP 400" in reply.text
