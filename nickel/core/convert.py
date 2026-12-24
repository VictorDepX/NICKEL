"""Converte um arquivo em Markdown num processo à parte: `python -m nickel.core.convert ENTRADA SAIDA`.

Separado do servidor de propósito: um arquivo defeituoso ou enorme derruba só este processo, que
tem prazo (`files.CONVERT_TIMEOUT`). PDF usa o pdfium (preserva as linhas das tabelas e dá o número
da página); DOCX, XLSX e PPTX usam o MarkItDown.
"""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

MAX_CHARS = 2_000_000
MAX_UNZIPPED = 300 * 1024 * 1024
FAILED = 3  # código de saída com mensagem para o usuário em stderr

_MAIN_PART = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".pptx": "ppt/presentation.xml"}
_NAN_CELL = re.compile(r"(?<=\| )(?:NaN|Unnamed: \d+(?:_level_\d+)?)(?= \|)")


class ConvertError(Exception):
    """A mensagem é para o usuário."""


def convert_pdf(path: Path) -> str:
    import pypdfium2

    try:
        document = pypdfium2.PdfDocument(path)
    except pypdfium2.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise ConvertError("o PDF tem senha; envie uma cópia sem senha") from exc
        raise ConvertError("o PDF está corrompido ou não é um PDF") from exc
    parts: list[str] = []
    size = 0
    empty = True
    for number in range(len(document)):
        page = document[number]
        textpage = page.get_textpage()
        text = textpage.get_text_bounded().replace("\r\n", "\n").replace("\r", "\n").strip()
        textpage.close()
        page.close()
        empty = empty and len(text) < 20
        parts.append(f"## Página {number + 1}\n\n{_plain_lines(text)}")
        size += len(text)
        if size > MAX_CHARS:
            break
    if empty:
        raise ConvertError("o PDF não tem texto, só imagem (escaneado); envie fotos das páginas ou um PDF com texto")
    return "\n\n".join(parts)


def _plain_lines(text: str) -> str:
    """Linha de PDF que começa com `#` não é título de Markdown."""
    return re.sub(r"(?m)^(#{1,6}\s)", r"\\\1", text)


def convert_office(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNZIPPED:
                raise ConvertError("o conteúdo descompactado é grande demais")
            if _MAIN_PART[path.suffix.lower()] not in archive.namelist():
                raise ConvertError(f"o conteúdo não é de um {path.suffix.lower()}")
    except zipfile.BadZipFile as exc:
        raise ConvertError("o arquivo está corrompido, tem senha ou é de um formato antigo (.doc, .xls)") from exc
    from markitdown import MarkItDown

    try:
        text = MarkItDown().convert(str(path)).text_content
    except Exception as exc:
        raise ConvertError("não consegui ler o conteúdo do arquivo") from exc
    if path.suffix.lower() == ".xlsx":
        text = _NAN_CELL.sub("", text)
    return text


def convert(path: Path) -> str:
    text = convert_pdf(path) if path.suffix.lower() == ".pdf" else convert_office(path)
    if not text.strip():
        raise ConvertError("o arquivo está vazio")
    return text[:MAX_CHARS]


def main(argv: list[str]) -> int:
    source, target = Path(argv[0]), Path(argv[1])
    try:
        text = convert(source)
    except ConvertError as exc:
        sys.stderr.buffer.write(str(exc).encode("utf-8"))
        return FAILED
    target.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
