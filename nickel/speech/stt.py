"""Speech-to-text com faster-whisper: carrega quando alguém começa a falar e sai da memória (~800 MB) depois de ocioso."""

from __future__ import annotations

import asyncio
import gc
import logging
import time
from pathlib import Path
from typing import Protocol

from nickel.config import Settings

log = logging.getLogger(__name__)

HOTWORDS = "NICKEL"  # sem a dica, o Whisper escreve "Níquel"


class Transcriber(Protocol):
    async def transcribe(self, path: Path) -> str: ...


class WhisperTranscriber:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._model = None
        self._lock = asyncio.Lock()
        self._used_at = 0.0

    def _load(self):
        from faster_whisper import WhisperModel

        log.info("Carregando faster-whisper %s em %s", self.settings.stt_model, self.settings.stt_device)
        return WhisperModel(
            self.settings.stt_model,
            device=self.settings.stt_device,
            compute_type=self.settings.stt_compute_type,
        )

    def _run(self, path: Path) -> str:
        if self._model is None:
            self._model = self._load()
        segments, _info = self._model.transcribe(
            str(path),
            language=self.settings.stt_language or None,
            vad_filter=True,
            beam_size=1,
            hotwords=HOTWORDS,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()

    async def transcribe(self, path: Path) -> str:
        async with self._lock:  # um modelo, uma transcrição por vez
            try:
                return await asyncio.to_thread(self._run, path)
            finally:
                self._used_at = time.monotonic()

    async def warm_up(self) -> None:
        async with self._lock:
            if self._model is None:
                self._model = await asyncio.to_thread(self._load)
            self._used_at = time.monotonic()

    async def release_if_idle(self, seconds: float) -> bool:
        async with self._lock:
            if self._model is None or time.monotonic() - self._used_at < seconds:
                return False
            self._model = None
            gc.collect()
            return True
