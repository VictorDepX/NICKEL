"""Imagens enviadas pela GUI: validação, gravação em `data/media` e leitura de volta."""

from __future__ import annotations

import base64
import binascii
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_IMAGES = 4
MAX_BYTES = 8 * 1024 * 1024
MIMES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}
_DATA_URL = re.compile(r"^data:[\w.+/-]+;base64,", re.IGNORECASE)


class ImageError(ValueError):
    """Imagem recusada; a mensagem é para o usuário."""


@dataclass(frozen=True)
class SavedImage:
    path: Path
    mime: str
    b64: str


def _extension(data: bytes) -> str | None:
    """Tipo pelo conteúdo: o MIME declarado pelo navegador não é confiável."""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:6] in {b"GIF87a", b"GIF89a"}:
        return ".gif"
    return None


def decode(value: object) -> tuple[bytes, str]:
    if not isinstance(value, str):
        raise ImageError("Imagem inválida.")
    raw = _DATA_URL.sub("", value, count=1)
    if len(raw) > MAX_BYTES * 4 // 3 + 4:
        raise ImageError(f"Imagem grande demais: o limite é {MAX_BYTES // 1024 // 1024} MB.")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageError("Imagem inválida.") from exc
    extension = _extension(data)
    if extension is None:
        raise ImageError("Formato não suportado: envie JPEG, PNG, WebP ou GIF.")
    return data, extension


def save_images(values: object, media_dir: Path) -> list[SavedImage]:
    if values is None:
        return []
    if not isinstance(values, list):
        raise ImageError("Imagem inválida.")
    if len(values) > MAX_IMAGES:
        raise ImageError(f"Envie no máximo {MAX_IMAGES} imagens por mensagem.")
    decoded = [decode(value) for value in values]  # valida todas antes de gravar a primeira
    saved: list[SavedImage] = []
    for data, extension in decoded:
        media_dir.mkdir(parents=True, exist_ok=True)
        path = media_dir / f"ui-{uuid.uuid4().hex}{extension}"
        path.write_bytes(data)
        saved.append(SavedImage(path, MIMES[extension], base64.b64encode(data).decode()))
    return saved


def media_file(name: str, media_dir: Path) -> Path | None:
    """Imagem de `media_dir` pelo nome, ou None. Nunca sai da pasta nem serve outro tipo de arquivo."""
    if Path(name).name != name or "\\" in name or Path(name).suffix.lower() not in MIMES:
        return None
    path = media_dir / name
    return path if path.is_file() else None


def read_images(attachments: list[dict[str, Any]]) -> list[str]:
    """Base64 das imagens de uma mensagem gravada. As apagadas (30 dias) ficam de fora."""
    found = []
    for item in attachments:
        if item.get("type") == "image" and item.get("path"):
            try:
                found.append(base64.b64encode(Path(item["path"]).read_bytes()).decode())
            except OSError:
                continue
    return found
