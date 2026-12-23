"""Atalho global de voz: leitura da combinação e laço de mensagens com uma API de mentira."""

from __future__ import annotations

import asyncio
import queue

import pytest

from conftest import run
from nickel.channels.hotkey import GlobalHotkey, parse_hotkey


@pytest.mark.parametrize(
    ("text", "expected"),
    [("ctrl+alt+n", (0x3, 0x4E)), (" Ctrl + Shift + Space ", (0x6, 0x20)), ("f9", (0, 0x78)), ("win+1", (0x8, 0x31)), ("none", None), ("", None)],
)
def test_parse(text, expected):
    assert parse_hotkey(text) == expected


@pytest.mark.parametrize("text", ["n", "ctrl+alt", "ctrl+n+m", "ctrl+ç", "ctrl+qualquer"])
def test_parse_rejects(text):
    with pytest.raises(ValueError):
        parse_hotkey(text)


class FakeApi:
    def __init__(self, free: bool = True) -> None:
        self.free, self.messages, self.registered, self.released = free, queue.Queue(), None, False

    def thread_id(self) -> int:
        return 7

    def register(self, modifiers: int, key: int) -> bool:
        self.registered = (modifiers, key)
        return self.free

    def unregister(self) -> None:
        self.released = True

    def next_message(self) -> int | None:
        return self.messages.get(timeout=5)

    def quit(self, thread_id: int) -> None:
        assert thread_id == 7
        self.messages.put(None)


def test_each_press_calls_back_and_stop_releases():
    async def scenario():
        api, presses = FakeApi(), []
        hotkey = GlobalHotkey("ctrl+alt+n", lambda: presses.append(1), api=api)
        assert await hotkey.start() is True
        assert api.registered == (0x4003, 0x4E)  # MOD_NOREPEAT: segurar não alterna sem parar
        api.messages.put(0x0312)
        api.messages.put(0x0001)  # outra mensagem da fila: ignorada
        api.messages.put(0x0312)
        await asyncio.sleep(0.1)
        hotkey.stop()
        assert presses == [1, 1] and api.released and not hotkey.active

    run(scenario())


def test_taken_or_invalid_combination_does_not_raise():
    async def scenario():
        taken = GlobalHotkey("ctrl+alt+n", lambda: None, api=FakeApi(free=False))
        assert await taken.start() is False and "em uso" in taken.error
        taken.stop()
        broken = GlobalHotkey("ctrl+", lambda: None, api=FakeApi())
        assert await broken.start() is False and broken.error

    run(scenario())
