"""Atalho global do Windows para falar com o NICKEL (`RegisterHotKey`), sem dependência extra.

O atalho vive numa thread própria com fila de mensagens, como a API exige; cada toque chama
`callback` no laço asyncio do servidor.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

_MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
_KEYS = {"space": 0x20, "espaco": 0x20, "espaço": 0x20, "insert": 0x2D, "pause": 0x13, "home": 0x24, "end": 0x23}
_KEYS.update({f"f{n}": 0x6F + n for n in range(1, 25)})
_NO_REPEAT = 0x4000  # segurar as teclas não dispara de novo
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012
_HOTKEY_ID = 1


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """`"ctrl+alt+n"` → (modificadores, tecla). None para "none"/vazio; ValueError se não for reconhecido."""
    text = (text or "").strip().lower()
    if text in {"", "none", "off"}:
        return None
    modifiers, key = 0, None
    for part in (piece.strip() for piece in text.split("+")):
        if part in _MODIFIERS:
            modifiers |= _MODIFIERS[part]
        elif key is None and (part in _KEYS or (len(part) == 1 and part.isascii() and part.isalnum())):
            key = _KEYS.get(part) or ord(part.upper())
        else:
            raise ValueError(f"atalho inválido: {text!r} (ex.: ctrl+alt+n, ctrl+shift+space, f9)")
    if key is None:
        raise ValueError(f"atalho sem tecla: {text!r}")
    if not modifiers and not 0x70 <= key <= 0x87:  # uma letra sozinha sequestraria a digitação
        raise ValueError(f"atalho sem Ctrl, Alt, Shift ou Win: {text!r}")
    return modifiers, key


class GlobalHotkey:
    def __init__(self, combo: str, callback: Callable[[], None], *, api: Any = None) -> None:
        self.combo = combo
        self.callback = callback
        self.active = False
        self.error = ""
        self._api = api
        self._thread: threading.Thread | None = None
        self._thread_id = 0

    async def start(self) -> bool:
        """Registra o atalho. False (com `error`) se a combinação é inválida ou já tem dono."""
        try:
            parsed = parse_hotkey(self.combo)
        except ValueError as exc:
            self.error = str(exc)
            log.warning("Atalho de voz desligado: %s", exc)
            return False
        if parsed is None or (self._api is None and sys.platform != "win32"):
            return False
        api = self._api or _Win32()
        loop = asyncio.get_running_loop()
        registered: asyncio.Future[bool] = loop.create_future()
        self._api = api
        self._thread = threading.Thread(
            target=self._run, args=(api, parsed, loop, registered), name="nickel-hotkey", daemon=True
        )
        self._thread.start()
        self.active = await registered
        if not self.active:
            self.error = f"{self.combo} já está em uso por outro programa"
            log.warning("Atalho de voz desligado: %s", self.error)
        return self.active

    def stop(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._api.quit(self._thread_id)
            self._thread.join(timeout=2)
        self.active = False

    def _run(self, api: Any, parsed: tuple[int, int], loop: asyncio.AbstractEventLoop, registered: asyncio.Future) -> None:
        self._thread_id = api.thread_id()
        ok = api.register(parsed[0] | _NO_REPEAT, parsed[1])
        loop.call_soon_threadsafe(registered.set_result, ok)
        if not ok:
            return
        try:
            while (message := api.next_message()) is not None:
                if message == _WM_HOTKEY:
                    loop.call_soon_threadsafe(self.callback)
        except RuntimeError:  # laço encerrado antes da thread
            pass
        finally:
            api.unregister()


class _Win32:  # pragma: no cover - só roda no Windows
    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes, self._wintypes = ctypes, wintypes
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        self._user32.GetMessageW.restype = ctypes.c_int
        self._user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

    def thread_id(self) -> int:
        # Cria a fila de mensagens da thread antes de alguém poder postar nela.
        message = self._wintypes.MSG()
        self._user32.PeekMessageW(self._ctypes.byref(message), None, 0, 0, 0)
        return self._kernel32.GetCurrentThreadId()

    def register(self, modifiers: int, key: int) -> bool:
        return bool(self._user32.RegisterHotKey(None, _HOTKEY_ID, modifiers, key))

    def unregister(self) -> None:
        self._user32.UnregisterHotKey(None, _HOTKEY_ID)

    def next_message(self) -> int | None:
        message = self._wintypes.MSG()
        return message.message if self._user32.GetMessageW(self._ctypes.byref(message), None, 0, 0) > 0 else None

    def quit(self, thread_id: int) -> None:
        self._user32.PostThreadMessageW(thread_id, _WM_QUIT, 0, 0)
