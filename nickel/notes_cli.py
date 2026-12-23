"""`nickel notes`: busca no vault pelo terminal, carga do índice e medição com perguntas suas.

O arquivo de `--check` tem uma pergunta por linha, no formato `pergunta ; título da nota certa`.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from nickel.config import Settings
from nickel.core.db import Database
from nickel.core.library import Library, snippet
from nickel.core.stores import AuditLog
from nickel.core.workspaces import normalize
from nickel.integrations.obsidian import ObsidianVault

GOAL = 0.8  # nota certa entre as 3 primeiras


async def _prepare(library: Library, *, full: bool) -> None:
    await library.sync_notes()
    if library.embedder is not None and not library.semantic:
        print("Baixando o modelo de busca (~130 MB)…", flush=True)
        await library.ensure_model()
    if not full or not library.semantic:
        return
    total = library.status()["pending"]
    started = time.monotonic()
    while pending := library.status()["pending"]:
        done = total - pending
        left = (time.monotonic() - started) / done * pending if done else None
        print(f"\rIndexando: {done} de {total} trechos" + (f", faltam ~{left / 60:.0f} min " if left else " "), end="", flush=True)
        await library.embed_pending(source="note", limit=64)
    if total:
        print()


def _read_questions(path: str) -> list[tuple[str, str]]:
    rows = []
    for number, raw in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        question, separator, note = line.rpartition(";")
        if not separator or not question.strip() or not note.strip():
            raise ValueError(f"linha {number}: use `pergunta ; título da nota`")
        rows.append((question.strip(), note.strip()))
    if not rows:
        raise ValueError("o arquivo não tem perguntas")
    return rows


async def _check(library: Library, questions: list[tuple[str, str]]) -> int:
    first = top = 0
    for question, note in questions:
        titles = [hit.title for hit in await library.search_notes(question, limit=8)]
        found = list(dict.fromkeys(titles))[:3]
        wanted = normalize(note).removesuffix(".md").rsplit("/", 1)[-1]
        position = next((i for i, title in enumerate(found) if normalize(title) == wanted), None)
        first += position == 0
        top += position is not None
        mark = "  1º" if position == 0 else f"  {position + 1}º" if position is not None else "  --"
        print(f"{mark}  {question}" + ("" if position is not None else f"\n        esperada: {note} · vieram: {', '.join(found) or 'nenhuma'}"))
    share = top / len(questions)
    print(f"\nNota certa em 1º: {first} de {len(questions)}. Entre as 3 primeiras: {top} de {len(questions)} ({share:.0%}; meta {GOAL:.0%}).")
    return 0 if share >= GOAL else 1


async def _run(settings: Settings, query: str, index: bool, check: str | None) -> int:
    vault = ObsidianVault(settings.obsidian_vault_path, settings.obsidian_notes_dir)
    if not vault.available:
        print("O vault não foi encontrado: ajuste OBSIDIAN_VAULT_PATH no .env.")
        return 1
    try:
        questions = _read_questions(check) if check else []
    except (OSError, ValueError) as exc:
        print(f"Não consegui ler {check}: {exc}")
        return 1
    library = Library.from_settings(settings, vault, AuditLog(Database(":memory:")))
    try:
        await _prepare(library, full=index or bool(check))
        status = library.status()
        if check:
            return await _check(library, questions)
        if query:
            for hit in await library.search_notes(query):
                place = f"{hit.ref.removesuffix('.md')}" + (f" › {hit.heading}" if hit.heading else "")
                print(f"\n{place}\n  {snippet(hit.text, query, 300)}")
            print()
        kind = "por significado e palavras" if library.semantic else "só por palavras"
        print(f"{status['notes']} notas, {status['chunks']} trechos, {status['pending']} sem vetor. Busca {kind}.")
        if status["error"]:
            print(f"Aviso: {status['error']}")
        return 0
    finally:
        library.close()


def main(settings: Settings, *, query: str, index: bool, check: str | None) -> int:
    return asyncio.run(_run(settings, query, index, check))
