"""Estimativa de tokens sem carregar o tokenizador do modelo.

"4 caracteres por token" vale para prosa, mas erra por 3x em planilhas: o Gemma gasta um token por
algarismo. Calibrado com o tokenizador do Gemma 3 em prosa, Markdown, código, CSV e tabelas (0,9x a 1,2x).
"""

from __future__ import annotations

import math
import re

_DIGIT = re.compile(r"\d")
_LETTER = re.compile(r"[^\W\d]")
_SYMBOL = re.compile(r"[^\w\s]")


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    digits, letters, symbols = (sum(1 for _ in regex.finditer(text)) for regex in (_DIGIT, _LETTER, _SYMBOL))
    return math.ceil(1.15 * (digits + 0.7 * symbols + letters / 4 + 0.5 * text.count("\n")))
