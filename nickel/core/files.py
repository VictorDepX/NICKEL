"""Arquivos enviados na Conversa: gravação, conversão em texto e o bloco que vai para o modelo.

Arquivo curto entra inteiro na mensagem. Longo entra como resumo de estrutura + trechos ligados à
pergunta, e o modelo lê o resto com `file_search` e `file_read`. Tudo é apagado depois de `KEEP_DAYS`.
"""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import sys
import time
import uuid
from datetime import timedelta
from importlib.util import find_spec
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING, Any

from nickel.core.convert import FAILED, MAX_CHARS
from nickel.core.db import Database, iso, utcnow
from nickel.core.host import NO_WINDOW
from nickel.core.index import split_chunks
from nickel.core.library import Library, paginate, snippet
from nickel.core.tokens import estimate_tokens

if TYPE_CHECKING:  # pragma: no cover
    from nickel.config import Settings

log = logging.getLogger(__name__)

MAX_BYTES = 20 * 1024 * 1024
MAX_FILES = 3  # por mensagem
KEEP_DAYS = 30
CONVERT_TIMEOUT = 60.0
INLINE_TOKENS = 6000
OUTLINE_LINES = 40
PASSAGES = 5

TEXT_TYPES = {".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv"}
_PACKAGE = {".pdf": "pypdfium2", ".docx": "markitdown", ".xlsx": "markitdown", ".pptx": "markitdown"}
MIMES = {
    **TEXT_TYPES,
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
_PAGE_HEADING = re.compile(r"^Página \d+$")
_ID = re.compile(r"^[0-9a-f]{8}$")


class FileError(ValueError):
    """Arquivo recusado; a mensagem é para o usuário."""


def missing_packages() -> list[str]:
    return sorted({name for name in _PACKAGE.values() if find_spec(name) is None})


def clean_name(name: str) -> str:
    """Só o nome, sem caminho nem caracteres de controle."""
    base = PureWindowsPath(name.replace("\x00", "")).name
    base = re.sub(r"[\x00-\x1f\x7f]", " ", base).strip()
    stem, dot, suffix = base.rpartition(".")
    return f"{stem[:120]}{dot}{suffix}" if dot else base[:120]


def decode_text(data: bytes) -> str:
    if data[:2] in {b"\xff\xfe", b"\xfe\xff"}:
        return data.decode("utf-16", errors="replace")
    if b"\x00" in data[:4096]:
        raise FileError("O arquivo não é de texto.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # CSV exportado pelo Excel em português


class FileStore:
    def __init__(self, settings: "Settings", db: Database, library: Library) -> None:
        self.settings = settings
        self.dir = settings.files_dir
        self.db = db
        self.library = library
        self._outlines: dict[str, str] = {}  # montar relê o arquivo inteiro: uma vez por arquivo

    # ---------------------------------------------------------------- entrada
    async def add(self, name: str, data: bytes) -> dict[str, Any]:
        name = clean_name(name)
        extension = Path(name).suffix.lower()
        if extension not in MIMES:
            old = " Salve no formato novo (.docx, .xlsx, .pptx)." if extension in {".doc", ".xls", ".ppt"} else ""
            raise FileError(f"Formato não suportado: envie PDF, DOCX, XLSX, PPTX, CSV, TXT ou MD.{old}")
        if not data:
            raise FileError("O arquivo está vazio.")
        if len(data) > MAX_BYTES:
            raise FileError(f"Arquivo grande demais: o limite é {MAX_BYTES // 1024 // 1024} MB.")
        package = _PACKAGE.get(extension)
        if package and find_spec(package) is None:
            raise FileError(f'Falta um pacote para ler {extension}: rode pip install -e ".[files]" na pasta do NICKEL.')
        file_id = uuid.uuid4().hex[:8]
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"{file_id}{extension}"
        await asyncio.to_thread(path.write_bytes, data)
        try:
            if extension in TEXT_TYPES:
                text = decode_text(data)[:MAX_CHARS]
                if not text.strip():
                    raise FileError("O arquivo está vazio.")
                await asyncio.to_thread(self._text_path(file_id).write_text, text, encoding="utf-8", newline="\n")
            else:
                await asyncio.to_thread(self._convert, path, self._text_path(file_id))
                text = await asyncio.to_thread(self._text_path(file_id).read_text, encoding="utf-8")
        except BaseException:
            path.unlink(missing_ok=True)
            self._text_path(file_id).unlink(missing_ok=True)
            raise
        pages = len(re.findall(r"(?m)^## Página \d+$", text)) if extension == ".pdf" else None
        self.db.execute(
            "INSERT INTO files (id, name, size, tokens, pages, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (file_id, name, len(data), estimate_tokens(text), pages, iso(utcnow())),
        )
        await self.library.index_file(file_id, name, text)
        return self.get(file_id)

    def _text_path(self, file_id: str) -> Path:
        return self.dir / f"{file_id}.texto.md"

    def _convert(self, source: Path, target: Path) -> None:
        try:
            result = subprocess.run(
                [sys.executable, "-m", "nickel.core.convert", str(source), str(target)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                timeout=CONVERT_TIMEOUT, creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired as exc:
            raise FileError(f"A leitura do arquivo passou de {CONVERT_TIMEOUT:.0f} s e foi interrompida.") from exc
        message = result.stderr.decode("utf-8", errors="replace").strip()
        if result.returncode == FAILED:
            raise FileError(f"Não consegui ler: {message}.")
        if result.returncode != 0 or not target.exists():
            log.error("Conversão de %s falhou (%s): %s", source.name, result.returncode, message[-2000:])
            raise FileError("Não consegui ler o arquivo.")

    # ---------------------------------------------------------------- leitura
    def get(self, file_id: str) -> dict[str, Any] | None:
        if not _ID.match(file_id or ""):
            return None
        return self.db.query_one("SELECT * FROM files WHERE id = ?", (file_id,))

    def text(self, file_id: str) -> str | None:
        try:
            return self._text_path(file_id).read_text(encoding="utf-8")
        except OSError:
            return None

    def original(self, row: dict[str, Any]) -> Path | None:
        path = self.dir / f"{row['id']}{Path(row['name']).suffix.lower()}"
        return path if path.is_file() else None

    def any(self) -> bool:
        return self.db.query_one("SELECT 1 FROM files LIMIT 1") is not None

    def find(self, name: str) -> dict[str, Any] | None:
        """Pelo id, pelo nome ou por parte do nome; em empate, o mais recente. Vazio = o último enviado."""
        name = (name or "").strip()
        if row := self.get(name.lower()):
            return row
        rows = self.db.query("SELECT * FROM files ORDER BY created_at DESC, rowid DESC")
        wanted = name.lower()
        for test in (lambda item: item["name"].lower() == wanted, lambda item: wanted in item["name"].lower()):
            for row in rows:
                if test(row):
                    return row
        return None

    # ---------------------------------------------------------------- saída
    def remove(self, file_id: str) -> bool:
        row = self.get(file_id)
        if row is None:
            return False
        for path in self.dir.glob(f"{file_id}.*"):
            path.unlink(missing_ok=True)
        self.library.forget_file(file_id)
        self._outlines.pop(file_id, None)
        self.db.delete("DELETE FROM files WHERE id = ?", (file_id,))
        return True

    def prune(self, days: int = KEEP_DAYS) -> int:
        cutoff = iso(utcnow() - timedelta(days=days))
        old = self.db.query("SELECT id FROM files WHERE created_at < ?", (cutoff,))
        for row in old:
            self.remove(row["id"])
        # Sobras no índice (banco restaurado de cópia) e no disco (queda no meio do envio).
        known = {row["id"] for row in self.db.query("SELECT id FROM files")}
        for ref in self.library.index.documents("file"):
            if ref not in known:
                self.library.forget_file(ref)
        if self.dir.exists():
            for path in self.dir.iterdir():
                if path.is_file() and path.name.split(".", 1)[0] not in known and path.stat().st_mtime < time.time() - 3600:
                    path.unlink(missing_ok=True)
        return len(old)

    def save_to_vault(self, file_id: str) -> str:
        """Copia o arquivo para o vault, com uma nota ao lado que traz o texto (para a busca). Devolve a nota."""
        row = self.get(file_id)
        vault = self.library.vault
        if row is None:
            raise FileError(f"O arquivo não existe mais (anexos são apagados depois de {KEEP_DAYS} dias).")
        if vault is None or not vault.available:
            raise FileError("O vault do Obsidian não está disponível.")
        if row["saved_path"] and (vault.vault_path / row["saved_path"]).exists():
            return row["saved_path"]
        original = self.original(row)
        text = self.text(file_id)
        if original is None or text is None:
            raise FileError("O arquivo não está mais no disco.")
        saved = vault.import_file(original, row["name"], text)
        relative = saved.relative_to(vault.vault_path).as_posix()
        self.db.execute("UPDATE files SET saved_path = ? WHERE id = ?", (relative, file_id))
        self.library.note_changed()
        return relative

    # ---------------------------------------------------------------- bloco para o modelo
    def inline_limit(self) -> int:
        """Metade do contexto que sobra depois da resposta, no máximo `INLINE_TOKENS`."""
        settings = self.settings
        return max(500, min(INLINE_TOKENS, (settings.llm_num_ctx - settings.llm_max_tokens) // 2))

    def _header(self, row: dict[str, Any]) -> str:
        pages = f" · {row['pages']} página(s)" if row["pages"] else ""
        return f"[arquivo anexado: {row['name']} · id {row['id']}{pages}]"

    def block(self, file_id: str, name: str, budget: int) -> tuple[str, int]:
        """(texto, tokens). Sempre igual para o mesmo arquivo e orçamento: o cache de prompt é reaproveitado."""
        row = self.get(file_id)
        text = self.text(file_id) if row else None
        if row is None or text is None:
            block = f"[arquivo anexado: {name} · já apagado (anexos ficam {KEEP_DAYS} dias)]"
        elif row["tokens"] <= budget:
            block = f"{self._header(row)}\n{fence(text)}"
        else:
            if file_id not in self._outlines:
                self._outlines[file_id] = self._outline(row, text)
            block = f"{self._header(row)}\n{self._outlines[file_id]}"
        return block, estimate_tokens(block)

    def _outline(self, row: dict[str, Any], text: str) -> str:
        parts = paginate(text, 1).parts
        headings = [h for h in dict.fromkeys(chunk.heading for chunk in split_chunks(text)) if h and not _PAGE_HEADING.match(h)]
        lines = ["O arquivo é longo e não veio inteiro."]
        if headings:
            shown = [f"- {heading[:90]}" for heading in headings[:OUTLINE_LINES]]
            more = len(headings) - len(shown)
            lines += ["Seções:", *shown, *([f"- … e mais {more}"] if more else [])]
        page = ", ou page para abrir uma página" if row["pages"] else ""
        lines.append(f"Use file_search para achar algo nele e file_read para ler (part de 1 a {parts}{page}).")
        return "\n".join(lines)

    async def passages(self, file_id: str, query: str) -> str:
        """Trechos do arquivo longo ligados à pergunta, para acompanhar a mensagem em que ele chegou."""
        if self.library.index.counts("file")["pending"] <= 64:  # até ~4 s; acima disso, só palavras até o índice terminar
            await self.library.embed_pending(source="file", limit=64)
        hits = await self.library.search_file(file_id, query, limit=PASSAGES)
        if not hits:
            return ""
        body = "\n\n".join(f"[{hit.heading or 'início'}]\n{snippet(hit.text, query, 900)}" for hit in hits)
        return f"Trechos ligados à pergunta:\n{fence(body)}"


def fence(text: str) -> str:
    """Marca o que é conteúdo do arquivo; a própria marca, se vier no texto, é neutralizada."""
    clean = re.sub(r"</?conteudo_do_arquivo", "conteudo_do_arquivo", text.strip())
    return f"<conteudo_do_arquivo>\n{clean}\n</conteudo_do_arquivo>"


def page_text(text: str, page: int) -> str | None:
    """Do começo da página `page` de um PDF convertido em diante."""
    match = re.search(rf"(?m)^## Página {page}$", text)
    return text[match.start():] if match else None


__all__ = ["FileError", "FileStore", "MAX_BYTES", "MAX_FILES", "MIMES", "fence", "missing_packages", "page_text"]
