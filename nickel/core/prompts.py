"""Prompts salvos: textos que o usuário reaproveita, escolhidos com `/` no campo de mensagem."""

from __future__ import annotations

from typing import Any

from nickel.core.db import Database, iso, utcnow

TITLE_MAX = 80
TEXT_MAX = 4000


class PromptError(ValueError):
    """Pedido recusado, com o motivo pronto para a tela."""


class PromptStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def all(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT id, title, text FROM prompts ORDER BY fold(title), id")

    def get(self, prompt_id: int) -> dict[str, Any] | None:
        return self.db.query_one("SELECT id, title, text FROM prompts WHERE id = ?", (prompt_id,))

    def save(self, title: Any, text: Any, prompt_id: int | None = None) -> dict[str, Any]:
        title, text = " ".join(str(title or "").split()), str(text or "").strip()
        if not title or not text:
            raise PromptError("Escreva o nome e o texto do prompt.")
        if len(title) > TITLE_MAX or len(text) > TEXT_MAX:
            raise PromptError(f"Use até {TITLE_MAX} caracteres no nome e {TEXT_MAX} no texto.")
        same = self.db.query_one("SELECT id FROM prompts WHERE fold(title) = fold(?) AND id IS NOT ?", (title, prompt_id))
        if same:
            raise PromptError(f"Já existe um prompt chamado “{title}”.")
        if prompt_id is None:
            now = iso(utcnow())
            prompt_id = self.db.execute("INSERT INTO prompts (title, text, created_at) VALUES (?, ?, ?)", (title, text, now))
        else:
            self.db.execute("UPDATE prompts SET title = ?, text = ? WHERE id = ?", (title, text, prompt_id))
        return self.get(prompt_id)

    def delete(self, prompt_id: int) -> bool:
        return bool(self.db.delete("DELETE FROM prompts WHERE id = ?", (prompt_id,)))
