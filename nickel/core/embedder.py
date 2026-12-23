"""Embeddings na CPU: multilingual-e5-small int8 (~130 MB) pelo onnxruntime, que já vem com o faster-whisper.

O modelo só é carregado quando há o que calcular e sai da memória depois de alguns minutos sem uso.
"""

from __future__ import annotations

import ctypes
import gc
import importlib.util
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

REPO = "Xenova/multilingual-e5-small"
REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
MODEL_FILE = "onnx/model_quantized.onnx"
TOKENIZER_FILE = "tokenizer.json"
MODEL_ID = f"e5-small-int8@{REVISION[:8]}"
_PACKAGES = ("onnxruntime", "tokenizers", "numpy", "huggingface_hub")
_MAX_TOKENS = 512
BATCH = 8


class Embedder:
    model_id = MODEL_ID

    def __init__(self, directory: Path, *, threads: int | None = None) -> None:
        self.directory = directory
        # Metade dos núcleos físicos, no máximo 4: o Gemma também usa a CPU.
        self.threads = threads or max(1, min(4, (os.cpu_count() or 2) // 4))
        self._session: Any = None
        self._tokenizer: Any = None
        self._inputs: set[str] = set()
        self._lock = threading.Lock()
        self._used_at = 0.0

    @staticmethod
    def missing_packages() -> list[str]:
        return [name for name in _PACKAGES if importlib.util.find_spec(name) is None]

    @property
    def downloaded(self) -> bool:
        return (self.directory / MODEL_FILE).is_file() and (self.directory / TOKENIZER_FILE).is_file()

    @property
    def ready(self) -> bool:
        return self.downloaded and not self.missing_packages()

    @property
    def loaded(self) -> bool:
        return self._session is not None

    def download(self) -> None:
        """Baixa os dois arquivos numa revisão fixa. Pode ser chamado de novo: retoma e confere."""
        from huggingface_hub import hf_hub_download

        for name in (TOKENIZER_FILE, MODEL_FILE):
            hf_hub_download(REPO, name, revision=REVISION, local_dir=self.directory)

    def _load(self) -> None:
        if self._session is not None:
            return
        import onnxruntime
        from tokenizers import Tokenizer

        tokenizer = Tokenizer.from_file(str(self.directory / TOKENIZER_FILE))
        tokenizer.enable_truncation(_MAX_TOKENS)
        tokenizer.enable_padding()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = self.threads
        options.enable_cpu_mem_arena = False  # sem isto, a RAM do maior lote nunca volta
        session = onnxruntime.InferenceSession(
            str(self.directory / MODEL_FILE), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {item.name for item in session.get_inputs()}
        self._tokenizer, self._session = tokenizer, session

    def _encode(self, texts: list[str]) -> Any:
        import numpy as np

        with self._lock:
            self._load()
            order = sorted(range(len(texts)), key=lambda i: len(texts[i]))  # lotes de tamanho parecido
            rows: list[Any] = [None] * len(texts)
            for start in range(0, len(order), BATCH):
                picked = order[start : start + BATCH]
                encoded = self._tokenizer.encode_batch([texts[i] for i in picked])
                ids = np.array([item.ids for item in encoded], dtype=np.int64)
                mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)
                feed = {"input_ids": ids, "attention_mask": mask}
                if "token_type_ids" in self._inputs:
                    feed["token_type_ids"] = np.zeros_like(ids)
                hidden = self._session.run(None, feed)[0]
                pooled = (hidden * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
                pooled /= np.linalg.norm(pooled, axis=1, keepdims=True)
                for index, vector in zip(picked, pooled.astype(np.float32)):
                    rows[index] = vector
            self._used_at = time.monotonic()
            return np.stack(rows)

    def query(self, text: str) -> Any:
        return self._encode([f"query: {text}"])[0]

    def passages(self, texts: list[str]) -> list[bytes]:
        return [vector.tobytes() for vector in self._encode([f"passage: {text}" for text in texts])]

    def release_if_idle(self, seconds: float) -> bool:
        with self._lock:
            if self._session is None or time.monotonic() - self._used_at < seconds:
                return False
            self._session = self._tokenizer = None
        _trim()
        return True


def _trim() -> None:
    """A glibc segura ~400 MB livres depois do modelo; pede para devolver ao sistema."""
    gc.collect()
    if sys.platform.startswith("linux"):
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):  # musl não tem
            pass
