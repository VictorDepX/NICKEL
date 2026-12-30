"""Grafo do conhecimento: as ligações entre as notas do vault, montadas pelo Graphify.

O Graphify (https://github.com/Graphify-Labs/graphify) roda num processo à parte, sem modelo e sem internet,
e grava só em `data/grafo`. Daqui para frente, o NICKEL usa apenas as notas e os `[[links]]` entre elas: a busca
acha as primeiras notas e o grafo traz as vizinhas, que muitas vezes guardam a outra metade da resposta.
"""

from __future__ import annotations

import hashlib
import heapq
import html
import importlib.util
import json
import logging
import math
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

BUILD_TIMEOUT = 600
NEIGHBORS = 6
ABOUT_CHARS = 160
MAX_HOPS = 6
_MEANING_WEIGHT = 0.25  # os links decidem; a proximidade com a pergunta só desempata
# Só o que um programa precisa para rodar no Windows e no Linux: as chaves do `.env` não vão para o Graphify.
_ENV_KEPT = (
    "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
    "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "LANG", "LC_ALL",
)


@dataclass(frozen=True)
class Neighbor:
    """Nota ligada a uma das encontradas."""

    ref: str
    via: str  # a nota encontrada que leva até ela


def installed() -> bool:
    return importlib.util.find_spec("graphify") is not None


class KnowledgeGraph:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.links: dict[str, set[str]] = {}  # quem a nota cita
        self.around: dict[str, set[str]] = {}  # vizinhas, sem direção
        self.summaries: dict[str, str] = {}
        self.labelled: set[str] = set()  # notas cujo texto indexado começa pela linha de tags e apelidos
        self.stamp = ""
        self._load()

    @property
    def ready(self) -> bool:
        return bool(self.around)

    def counts(self) -> dict[str, int]:
        return {"linked": len(self.around), "links": sum(len(items) for items in self.around.values()) // 2}

    # ---------------------------------------------------------------- montagem
    @staticmethod
    def stamp_of(documents: dict[str, tuple[int, int]]) -> str:
        """Muda quando uma nota entra, sai ou é editada."""
        text = "\n".join(f"{ref}|{mtime}|{size}" for ref, (mtime, size) in sorted(documents.items()))
        return hashlib.sha256(text.encode()).hexdigest()

    def build(self, vault: Path, stamp: str) -> None:
        """Atualiza o grafo (bloqueia; ~8 s na primeira vez, ~2 s depois). Falha com RuntimeError e mantém o anterior."""
        self.folder.mkdir(parents=True, exist_ok=True)
        env = {key: value for key, value in os.environ.items() if key.upper() in _ENV_KEPT}
        env |= {
            "GRAPHIFY_OUT": str(self.folder.resolve()),
            "GRAPHIFY_BACKEND": "none",
            "GRAPHIFY_NO_AUTO_REFRESH": "1",  # sem isto, ele reescreve a skill "graphify" do Claude Code do usuário
            "GRAPHIFY_QUERY_LOG_DISABLE": "1",
            "GRAPHIFY_NO_TIPS": "1",
            "GRAPHIFY_MAX_WORKERS": "1",
            "GRAPHIFY_FORCE": "1",  # apagar notas encolhe o grafo, e isso é esperado
            "PYTHONUTF8": "1",
        }
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name == "nt" else {}
        try:
            result = subprocess.run(
                [sys.executable, "-m", "graphify", "update", str(vault)], cwd=self.folder, env=env, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=BUILD_TIMEOUT, **flags,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"Graphify não terminou: {exc}") from exc
        if result.returncode:
            raise RuntimeError(f"Graphify saiu com {result.returncode}: {(result.stderr or result.stdout).strip()[-300:]}")
        graph = json.loads((self.folder / "graph.json").read_text(encoding="utf-8"))
        notes = {**_notes(graph, vault), "stamp": stamp}
        partial = self.folder / "notas.json.tmp"
        partial.write_text(json.dumps(notes, ensure_ascii=False), encoding="utf-8")
        partial.replace(self.folder / "notas.json")
        self._use(notes)

    def _load(self) -> None:
        try:
            self._use(json.loads((self.folder / "notas.json").read_text(encoding="utf-8")))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            log.warning("Grafo ilegível, será refeito: %s", exc)

    def _use(self, notes: dict[str, Any]) -> None:
        links = {ref: set(targets) for ref, targets in notes["links"].items()}
        around: dict[str, set[str]] = {}
        for ref, targets in links.items():
            for target in targets:
                around.setdefault(ref, set()).add(target)
                around.setdefault(target, set()).add(ref)
        self.links, self.around = links, around
        self.summaries, self.labelled = dict(notes["summaries"]), set(notes["labelled"])
        self.stamp = notes["stamp"]

    # ---------------------------------------------------------------- leitura
    def neighbors(
        self,
        found: Iterable[str],
        *,
        closeness: dict[str, float] | None = None,
        accept: Callable[[str], bool] | None = None,
        limit: int = NEIGHBORS,
    ) -> list[Neighbor]:
        """Notas ligadas às encontradas, das mais para as menos ligadas. Nota que liga tudo (um índice) pesa pouco."""
        found = list(dict.fromkeys(found))
        weight: dict[str, float] = {}
        best: dict[str, tuple[float, str]] = {}
        for position, ref in enumerate(found):
            around = self.around.get(ref, ())
            for other in around:
                if other in found or (accept and not accept(other)):
                    continue
                step = 1 / (1 + position / 2) / math.log(2 + len(around)) / math.sqrt(math.log(2 + len(self.around[other])))
                weight[other] = weight.get(other, 0.0) + step
                if step > best.get(other, (0.0, ""))[0]:
                    best[other] = (step, ref)
        if not weight:
            return []
        top = max(weight.values())
        near = {ref: (closeness or {}).get(ref) for ref in weight}
        known = [value for value in near.values() if value is not None]
        low, span = (min(known), max(known) - min(known)) if known else (0.0, 0.0)

        def score(ref: str) -> float:
            value = near[ref]
            meaning = (value - low) / span if value is not None and span else 0.0
            return weight[ref] / top + _MEANING_WEIGHT * meaning

        ranked = sorted(weight, key=lambda ref: (-score(ref), ref))[:limit]
        return [Neighbor(ref, best[ref][1]) for ref in ranked]

    def path(self, start: str, end: str, accept: Callable[[str], bool] | None = None) -> list[str]:
        """Caminho de links entre duas notas, evitando passar pelos índices, que ligam tudo a tudo."""
        queue: list[tuple[float, int, str, tuple[str, ...]]] = [(0.0, 0, start, (start,))]
        done: set[str] = set()
        while queue:
            cost, hops, ref, trail = heapq.heappop(queue)
            if ref == end:
                return list(trail)
            if ref in done or hops == MAX_HOPS:
                continue
            done.add(ref)
            for other in self.around.get(ref, ()):
                if other not in done and (accept is None or accept(other)):
                    toll = 1.0 if other == end else 1.0 + math.log2(1 + len(self.around[other])) / 2
                    heapq.heappush(queue, (cost + toll, hops + 1, other, (*trail, other)))
        return []

    def about(self, ref: str, text: str = "") -> str:
        """Uma linha sobre a nota: o `summary` dela ou a primeira frase do texto."""
        line = self.summaries.get(ref) or headline(text, skip_labels=ref in self.labelled)
        return line if len(line) <= ABOUT_CHARS else line[:ABOUT_CHARS].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def headline(text: str, *, skip_labels: bool = False) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines[1:] if skip_labels else lines:
        plain = line.lstrip(">#-*+ ").strip()
        if plain.startswith("[!"):  # cabeçalho de callout
            continue
        plain = re.sub(r"!?\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", plain)
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", plain)
        plain = re.sub(r"[*_`]{1,3}", "", plain).strip()
        if len(plain.split()) >= 4:
            return plain
    return ""


def _notes(graph: dict[str, Any], vault: Path) -> dict[str, Any]:
    """Do grafo do Graphify, só as notas (.md) e os links entre elas."""
    refs: dict[str, str] = {}
    summaries: dict[str, str] = {}
    labelled: list[str] = []
    for node in graph["nodes"]:
        if node.get("node_kind") != "page":
            continue
        ref = _relative(str(node.get("source_file") or ""), vault)
        refs[node["id"]] = ref
        meta = node.get("frontmatter") if isinstance(node.get("frontmatter"), dict) else {}
        if isinstance(meta.get("summary"), str) and meta["summary"].strip():
            summaries[ref] = html.unescape(meta["summary"]).strip()  # o Graphify escapa: "D&amp;D"
        if meta.get("tags") or meta.get("aliases"):
            labelled.append(ref)
    links: dict[str, set[str]] = {}
    for edge in graph.get("links") or graph.get("edges") or []:
        source, target = refs.get(edge["source"]), refs.get(edge["target"])
        if edge.get("relation") == "references" and source and target and source != target:
            links.setdefault(source, set()).add(target)
    return {"links": {ref: sorted(targets) for ref, targets in links.items()}, "summaries": summaries, "labelled": labelled}


def _relative(path: str, vault: Path) -> str:
    """Caminho da nota dentro do vault, com `/`, como o índice guarda."""
    text = path.replace("\\", "/")
    root = str(vault).replace("\\", "/").rstrip("/") + "/"
    return text[len(root) :] if text.lower().startswith(root.lower()) else text


__all__ = ["KnowledgeGraph", "NEIGHBORS", "Neighbor", "headline", "installed"]
