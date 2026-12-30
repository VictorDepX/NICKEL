"""Escolhe o workspace de cada pedido, sem gastar uma chamada ao Gemma.

Cada arquivo de workspace traz pedidos de exemplo (`examples:`). Um classificador linear, treinado na hora sobre os
vetores do e5 que a busca nas notas já usa, compara o pedido com eles. Uma classe a mais, `FOLLOW_UPS`, reconhece as
continuações ("e o outro?", "faça mais curto"), que não dizem nada sobre o assunto. Na dúvida, fica onde está: um
workspace errado custa mais do que um genérico. Sem o e5, valem as palavras-chave.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from nickel.core.workspaces import Workspace, WorkspaceManager, normalize

if TYPE_CHECKING:  # pragma: no cover
    from nickel.core.embedder import Embedder
    from nickel.services import Services

log = logging.getLogger(__name__)

MARGIN = 0.1  # distância mínima entre o primeiro e o segundo; abaixo disso é dúvida
SPECIALIST_MARGIN = 0.15  # para um workspace especializado, mais certeza: o padrão atende qualquer assunto
_RIDGE = 0.1
_TEXT = 1200  # o assunto aparece no começo; o resto só atrasa
FOLLOW_UPS = (
    "e o outro?", "explique melhor", "faça mais curto", "sim", "não", "obrigado", "continue", "por quê?",
    "tente de novo", "não gostei", "e se fosse o contrário?", "pode ser", "detalhe isso", "resuma",
    "mais uma opção", "mude o final", "está certo", "qual deles é melhor?", "e depois?", "me dê um exemplo",
    "troque a segunda parte", "ok, segue", "não entendi", "e quanto a isso?",
)  # fmt: skip

# Pedidos que só existem com uma ferramenta: um workspace que não a tem não pode ficar com eles.
_ACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bme (?:lembr\w+|avis\w+)\b|\b(?:cri\w+|marc\w+|apag\w+|cancel\w+|list\w+|quais|meus?)\b.{0,20}\blembretes?\b"), "reminder_create"),
    (re.compile(r"\bspotify\b|\b(?:toca|toque|tocar|paus[ae]r?|bota|coloca|coloque)\b.{0,30}\b(?:musica|playlist|album|som|faixa)\b|\bproxima (?:musica|faixa)\b"), "spotify_play"),
    (re.compile(r"\b(?:na|da) minha agenda\b|\b(?:marc|agend|desmarc|cancel)\w*\b.{0,25}\b(?:reuniao|compromisso|consulta|evento)\b"), "calendar_create"),
    (re.compile(r"\b(?:envi|mand|respond|le|leia|ler|abr)\w*\b.{0,25}\be-?mails?\b|\bmeus? e-?mails?\b"), "email_send"),
)  # fmt: skip


@dataclass(frozen=True)
class Choice:
    workspace: Workspace
    reason: str  # "request": o pedido decidiu | "kept": continuou onde estava | "default": sem pista nenhuma


class Router:
    def __init__(self, services: "Services") -> None:
        self.services = services
        self._signature: Any = None
        self._model: Any = None

    @property
    def manager(self) -> WorkspaceManager:
        return self.services.workspaces

    async def pick(self, text: str, current: Workspace | None = None) -> Choice:
        """Workspace para `text`. `current` é o da conversa em andamento; None = conversa nova ou parada há tempo."""
        stay = Choice(current, "kept") if current is not None else Choice(self.manager.default, "default")
        spaces = self.manager.all()
        if len(spaces) < 2 or not text.strip():
            return stay
        missing = self._missing(text)
        fits = [space for space in spaces if not any(not space.allows(tool) for tool in missing)]
        if stay.workspace not in fits:
            stay = Choice(self.manager.default, "request")
        guess = await self._by_meaning(text, spaces) or self._by_words(text, fits)
        if guess is None:
            return stay
        if guess not in fits:  # assunto de um, ferramenta de outro: quem executa é quem tem a ferramenta
            return Choice(self.manager.default, "request")
        return Choice(guess, "request")

    @staticmethod
    def _missing(text: str) -> list[str]:
        plain = normalize(text[:_TEXT])
        return [tool for pattern, tool in _ACTIONS if pattern.search(plain)]

    # ------------------------------------------------------------ pelo sentido
    async def _by_meaning(self, text: str, spaces: list[Workspace]) -> Workspace | None:
        embedder = getattr(self.services.library, "embedder", None)
        if embedder is None or not embedder.ready:
            return None
        try:
            return await asyncio.to_thread(self._classify, embedder, text, spaces)
        except Exception:  # modelo corrompido, falta de memória: segue pelas palavras
            log.exception("Não consegui comparar o pedido com os workspaces")
            return None

    def _classify(self, embedder: "Embedder", text: str, spaces: list[Workspace]) -> Workspace | None:
        import numpy as np

        signature = tuple((space.id, samples(space)) for space in spaces)
        if signature != self._signature:
            self._model, self._signature = self._train(embedder, [list(found) for _, found in signature]), signature
        mean, points, weights = self._model
        vector = embedder.query(text[:_TEXT]) - mean
        scores = (vector / np.linalg.norm(vector)) @ points.T @ weights
        first, second = np.argsort(-scores)[:2]
        if first == len(spaces):
            return None
        needed = MARGIN if spaces[first].is_default else SPECIALIST_MARGIN
        return spaces[first] if scores[first] - scores[second] >= needed else None

    @staticmethod
    def _train(embedder: "Embedder", groups: list[list[str]]) -> tuple[Any, Any, Any]:
        """Regressão ridge de um contra todos, com peso igual para cada classe, tenha 3 ou 30 exemplos."""
        import numpy as np

        groups = [*groups, list(FOLLOW_UPS)]
        labels = np.array([index for index, group in enumerate(groups) for _ in group])
        points = np.stack([embedder.query(text) for group in groups for text in group])
        mean = points.mean(0)
        points = points - mean
        points /= np.linalg.norm(points, axis=1, keepdims=True)
        targets = np.eye(len(groups))[labels] - 1 / len(groups)
        spread = np.diag(np.bincount(labels)[labels] / len(groups))
        return mean, points, np.linalg.solve(points @ points.T + _RIDGE * spread, targets)

    # ------------------------------------------------------------ pelas palavras
    def _by_words(self, text: str, spaces: list[Workspace]) -> Workspace | None:
        plain = normalize(text)
        found = []
        for space in spaces:
            words = {normalize(word).strip() for word in space.keywords} - {""}
            hits = sum(1 for word in words if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", plain))
            if hits >= self.manager.auto_threshold:
                found.append((hits, space))
        found.sort(key=lambda item: item[0], reverse=True)
        if not found or (len(found) > 1 and found[0][0] == found[1][0]):
            return None
        return found[0][1]


def samples(space: Workspace) -> tuple[str, ...]:
    """Pedidos de exemplo do workspace. Sem `examples`, o nome, a descrição e as palavras-chave fazem as vezes."""
    if space.examples:
        return space.examples
    return tuple(dict.fromkeys(text for text in (space.name, space.description, *space.keywords) if text))
