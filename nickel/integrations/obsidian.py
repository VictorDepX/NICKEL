"""Escrita de notas no vault do Obsidian.

Regra de sincronização (Syncthing): o NICKEL só cria arquivos novos e nunca edita
notas existentes, para não gerar conflito com edições feitas no outro computador.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path

KINDS = ("pensamento", "ideia", "tarefa", "referencia", "diario", "pergunta")
_INVALID = re.compile(r'[\\/:*?"<>|#^\[\]\n\r\t]')
SKIP_DIRS = {".obsidian", ".trash", ".git", ".stfolder", ".stversions"}


def safe_filename(title: str, max_length: int = 80) -> str:
    """Nome válido no Linux e no Windows (o vault é sincronizado entre os dois)."""
    name = _INVALID.sub(" ", title)
    name = re.sub(r"\s+", " ", name).strip().rstrip(". ")
    if len(name) > max_length:
        name = name[:max_length].rsplit(" ", 1)[0].rstrip(". ") or name[:max_length]
    return name or "Nota sem título"


def normalize_tag(tag: str) -> str:
    tag = tag.strip().lstrip("#").lower()
    tag = unicodedata.normalize("NFKD", tag)
    tag = "".join(ch for ch in tag if not unicodedata.combining(ch))
    tag = re.sub(r"[^a-z0-9/_-]+", "-", tag).strip("-")
    return tag


class ObsidianVault:
    def __init__(self, vault_path: Path | None, notes_dir: str) -> None:
        self.vault_path = vault_path
        self.notes_dir = notes_dir
        self._titles: set[str] = set()
        self._titles_at: float | None = None  # None = ainda não varreu (monotonic() pode ser < 60 s logo após o boot)

    @property
    def available(self) -> bool:
        return bool(self.vault_path and self.vault_path.is_dir())

    @property
    def notes_path(self) -> Path:
        assert self.vault_path is not None
        return self.vault_path / self.notes_dir

    def folder(self, notes_dir: str | None = None) -> Path:
        """Pasta de notas (a padrão ou a de um workspace). Nunca sai do vault."""
        assert self.vault_path is not None
        if not notes_dir:
            return self.notes_path
        base = self.vault_path.resolve()
        target = (base / notes_dir).resolve()
        if target != base and base not in target.parents:
            raise ValueError(f"Pasta fora do vault: {notes_dir}")
        return target

    def _iter_notes(self, root: Path):
        for path in root.rglob("*.md"):
            if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
                continue
            yield path

    def existing_titles(self) -> set[str]:
        if not self.available:
            return set()
        if self._titles_at is None or time.monotonic() - self._titles_at > 60:
            self._titles = {path.stem for path in self._iter_notes(self.vault_path)}
            self._titles_at = time.monotonic()
        return self._titles

    def create_note(
        self,
        *,
        title: str,
        content: str,
        kind: str,
        tags: list[str],
        links: list[str],
        source: str,
        original: str,
        now: datetime,
        notes_dir: str | None = None,
    ) -> tuple[Path, list[str]]:
        """Cria a nota e devolve (caminho, links aceitos). `notes_dir` troca a pasta (workspace)."""
        if not self.available:
            raise FileNotFoundError("Vault do Obsidian não encontrado (OBSIDIAN_VAULT_PATH).")
        folder = self.folder(notes_dir)
        folder.mkdir(parents=True, exist_ok=True)

        known = self.existing_titles()
        valid_links = [link for link in dict.fromkeys(l.strip() for l in links) if link and link in known]
        kind = kind if kind in KINDS else "pensamento"
        clean_tags = list(dict.fromkeys(t for t in ["pensamento", kind, *map(normalize_tag, tags)] if t))
        date = now.strftime("%Y-%m-%d")

        frontmatter = "\n".join(
            [
                "---",
                f"title: {json.dumps(title.strip(), ensure_ascii=False)}",
                f"tags: [{', '.join(clean_tags)}]",
                "type: pensamento",
                f"categoria: {kind}",
                f"fonte: {source}",
                "status: inbox",
                f"created: {date}",
                f"updated: {date}",
                f"capturado_em: {now.isoformat(timespec='minutes')}",
                "---",
            ]
        )
        body = [frontmatter, "", f"# {title.strip()}", "", content.strip(), ""]
        if valid_links:
            body += ["## Conexões", *[f"- [[{link}]]" for link in valid_links], ""]
        if original.strip() and original.strip() != content.strip():
            quoted = "\n".join(f"> {line}" if line.strip() else ">" for line in original.strip().splitlines())
            body += ["> [!quote]- Original", quoted, ""]
        body += ["---", f"Capturado pelo NICKEL ({source}) em {now.strftime('%d/%m/%Y %H:%M')}.", ""]

        base = safe_filename(title)
        path = folder / f"{base}.md"
        counter = 2
        while path.exists():
            path = folder / f"{base} ({counter}).md"
            counter += 1
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(body))
        self._titles.add(path.stem)
        return path, valid_links

    def import_file(self, source: Path, name: str, text: str) -> Path:
        """Copia um arquivo para `<pasta-mãe das notas>/Arquivos`. Markdown entra como nota; os outros ganham
        uma nota ao lado, com o link e o texto. Nunca sobrescreve. Devolve a nota."""
        if not self.available:
            raise FileNotFoundError("Vault do Obsidian não encontrado (OBSIDIAN_VAULT_PATH).")
        folder = self.notes_path.parent / "Arquivos"
        folder.mkdir(parents=True, exist_ok=True)
        suffix = Path(name).suffix.lower()
        base = safe_filename(Path(name).stem)
        label, counter = base, 2
        while (folder / f"{label}{suffix}").exists() or (folder / f"{label}.md").exists():
            label = f"{base} ({counter})"
            counter += 1
        copy = folder / f"{label}{suffix}"
        note = folder / f"{label}.md"
        with copy.open("xb") as handle:
            handle.write(source.read_bytes())
        if suffix != ".md":
            embed = "!" if suffix == ".pdf" else ""
            with note.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(f"---\ntype: arquivo\ntags: [arquivo]\n---\n\n{embed}[[{copy.name}]]\n\n{text.strip()}\n")
        self._titles.add(note.stem)
        return note
