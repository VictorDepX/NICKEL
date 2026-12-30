"""Pastas conectadas: o que o NICKEL pode ler e escrever nos projetos do usuário, com cópia e desfazer.

Aqui não há modelo. Tudo o que o modelo pede em `core/workshop.py` passa por `FolderFiles`, que decide o caminho:
nada fora da pasta, nada de segredos (`.env`, chaves), nada em `.git` ou dependências instaladas.
"""

from __future__ import annotations

import difflib
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import tomllib
import uuid
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from nickel.core.db import Database, dumps, iso, utcnow
from nickel.core.host import NO_WINDOW

CONTEXT_DIR = "conductor"
CONTEXT_FILES = ("product.md", "tech-stack.md", "workflow.md", "tracks.md")
MODES = ("read", "write")
MAX_FILE_BYTES = 200_000
MAX_LISTED = 4000
KEEP_BACKUPS_DAYS = 30

SKIP_DIRS = {
    "node_modules", "__pycache__", "venv", "env", "dist", "build", "out", "target", "coverage", "vendor", "bin", "obj",
    "site-packages", "$recycle.bin", "system volume information",
}
_SECRETS = (
    ".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.kdbx", "*.keystore", "*.jks", "id_rsa*", "id_ed25519*", "id_ecdsa*",
    ".npmrc", ".pypirc", ".netrc", "credentials*", "secrets.*", "secret.*", "service-account*.json", "token.json", "*_token.json", "*-token.json",
    "google-services.json", "googleservice-info.plist", "*.db", "*.sqlite", "*.sqlite3",
)
_NOT_SECRET = (".env.example", ".env.sample", ".env.template", ".env.exemplo")
_NOISE = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "cargo.lock", "composer.lock", "bun.lockb"}
_TEXT = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json", ".md", ".mdx", ".txt", ".css", ".scss", ".html", ".vue", ".svelte", ".sql",
    ".toml", ".yaml", ".yml", ".ini", ".cfg", ".sh", ".ps1", ".bat", ".java", ".kt", ".swift", ".go", ".rs", ".rb", ".php", ".c", ".h", ".cpp",
    ".hpp", ".cs", ".dart", ".lua", ".r", ".graphql", ".prisma", ".xml", ".csv", ".example", ".gradle", ".astro",
}
_TEXT_NAMES = {"dockerfile", "makefile", "readme", "license", ".gitignore", ".editorconfig", "procfile"}
MANIFESTS = ("package.json", "pyproject.toml", "requirements.txt", "app.json", "go.mod", "cargo.toml", "pubspec.yaml", "composer.json", "pom.xml")
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?$", re.IGNORECASE)


class FolderError(ValueError):
    """Pedido recusado; a mensagem vai para o usuário ou para o modelo."""


# ------------------------------------------------------------------ que pastas podem ser conectadas
def check_root(raw: str, *, vault: Path | None = None, data_dir: Path | None = None) -> Path:
    """Pasta existente e específica: nem disco inteiro, nem pasta do sistema, nem o vault (que tem caminho próprio)."""
    text = (raw or "").strip().strip('"')
    if not text or not Path(text).is_absolute():
        raise FolderError("Informe o caminho completo da pasta.")
    try:
        root = Path(text).resolve(strict=True)
    except OSError:
        raise FolderError("Esta pasta não existe.") from None
    if not root.is_dir():
        raise FolderError("Este caminho não é uma pasta.")
    home = Path.home().resolve()
    if root.parent == root or root == home or home.is_relative_to(root):
        raise FolderError("Escolha a pasta de um projeto, e não o disco ou a pasta de usuário inteira.")
    for forbidden in _system_dirs():
        if root.is_relative_to(forbidden):
            raise FolderError("Esta é uma pasta do sistema.")
    if vault is not None and (root.is_relative_to(vault.resolve()) or vault.resolve().is_relative_to(root)):
        raise FolderError("O vault do Obsidian já está conectado pelas notas.")
    if data_dir is not None and root.is_relative_to(data_dir.resolve()):
        raise FolderError("Esta pasta guarda os dados do próprio NICKEL.")
    return root


def _system_dirs() -> list[Path]:
    names = ("SYSTEMROOT", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "APPDATA", "LOCALAPPDATA")
    found = [Path(os.environ[name]) for name in names if os.environ.get(name)]
    return found if os.name == "nt" else [Path(p) for p in ("/etc", "/usr", "/bin", "/sbin", "/boot", "/proc", "/sys", "/dev", "/var")]


def browse(raw: str) -> dict[str, Any]:
    """Subpastas de um caminho, para escolher na tela. Vazio = discos (Windows) ou a pasta do usuário."""
    if not raw and os.name == "nt":
        drives = [f"{letter}:\\" for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.isdir(f"{letter}:\\")]
        return {"path": "", "parent": None, "dirs": [{"name": drive, "path": drive} for drive in drives]}
    here = Path(raw) if raw else Path.home()
    if not here.is_absolute() or not here.is_dir():
        raise FolderError("Esta pasta não existe.")
    dirs = []
    try:
        for entry in os.scandir(here):
            try:
                if entry.is_dir(follow_symlinks=False) and not entry.name.startswith((".", "$")) and entry.name.lower() not in SKIP_DIRS:
                    dirs.append({"name": entry.name, "path": entry.path})
            except OSError:
                continue
    except OSError:
        raise FolderError("O Windows não deixou abrir esta pasta.") from None
    parent = str(here.parent) if here.parent != here else ("" if os.name == "nt" else None)
    return {"path": str(here), "parent": parent, "dirs": sorted(dirs, key=lambda item: item["name"].lower())}


# ------------------------------------------------------------------ arquivos
def is_secret(name: str) -> bool:
    low = name.lower()
    return low not in _NOT_SECRET and any(fnmatch.fnmatchcase(low, pattern) for pattern in _SECRETS)


def _skipped_dir(name: str) -> bool:
    return name.lower() in SKIP_DIRS or (name.startswith(".") and name != ".github")


@dataclass(frozen=True)
class Diff:
    added: int
    removed: int
    lines: list[dict[str, str]]  # {"sign": "+"|"−"|"", "text": …}


def diff(before: str | None, after: str, *, context: int = 2, limit: int = 160) -> Diff:
    """Linhas mudadas, com um pouco do que está em volta. `before` None = arquivo novo."""
    if before is None:
        new = after.splitlines()
        return Diff(len(new), 0, [{"sign": "+", "text": line} for line in new[:limit]])
    lines: list[dict[str, str]] = []
    added = removed = 0
    for raw in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=context):
        if raw.startswith(("---", "+++")) and not lines:
            continue
        if raw.startswith("@@"):
            if lines:
                lines.append({"sign": "", "text": "⋯"})
            continue
        added += raw.startswith("+")
        removed += raw.startswith("-")
        lines.append({"sign": {"+": "+", "-": "−"}.get(raw[:1], ""), "text": raw[1:]})
    return Diff(added, removed, lines[:limit])


class FolderFiles:
    """Leitura e escrita dentro de uma pasta conectada. Caminhos sempre relativos, com `/`."""

    def __init__(self, root: Path, blocked: tuple[Path, ...] = ()) -> None:
        self.root = root.resolve()
        self.blocked = tuple(path.resolve() for path in blocked)

    def resolve(self, relative: str) -> tuple[str, Path]:
        """(caminho limpo, caminho real) ou FolderError. Vale para ler e para escrever."""
        text = str(relative or "").strip().strip("`\"'").replace("\\", "/")
        text = text[2:] if text.startswith("./") else text
        parts = PurePosixPath(text).parts
        if not parts or text.startswith("/") or ":" in text or ".." in parts or "\0" in text:
            raise FolderError(f"Caminho inválido: {relative!r}. Use um caminho dentro da pasta, como src/app.ts.")
        if any(_RESERVED.match(part) or part != part.rstrip(". ") for part in parts):
            raise FolderError(f"Nome que o Windows não aceita: {relative!r}.")
        if any(_skipped_dir(part) for part in parts[:-1]):
            raise FolderError(f"{text} fica numa pasta que o NICKEL não abre (dependências, build ou controle de versão).")
        if is_secret(parts[-1]):
            raise FolderError(f"{text} pode guardar segredos. O NICKEL não lê nem escreve esse tipo de arquivo.")
        clean = "/".join(parts)
        real = (self.root / clean).resolve()  # segue links e junções: o destino também precisa estar dentro
        if not real.is_relative_to(self.root) or any(real.is_relative_to(path) for path in self.blocked) or is_secret(real.name):
            raise FolderError(f"{text} está fora da pasta conectada.")
        return clean, real

    def exists(self, relative: str) -> bool:
        try:
            return self.resolve(relative)[1].is_file()
        except FolderError:
            return False

    def read(self, relative: str) -> str:
        clean, path = self.resolve(relative)
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise FolderError(f"{clean} é grande demais para ler ({path.stat().st_size // 1024} KB).")
            data = path.read_bytes()
        except FileNotFoundError:
            raise FolderError(f"{clean} não existe.") from None
        except OSError as exc:
            raise FolderError(f"Não consegui abrir {clean}: {exc.strerror or exc}.") from None
        if b"\0" in data:
            raise FolderError(f"{clean} não é um arquivo de texto.")
        return data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")

    def write(self, relative: str, text: str) -> None:
        """Grava inteiro, por troca de arquivo. Mantém o fim de linha e a marca UTF-8 que o arquivo já usava."""
        clean, path = self.resolve(relative)
        if clean.lower().startswith(".github/"):
            raise FolderError(f"{clean} define o que roda no GitHub, com as chaves do repositório. O NICKEL só lê essa pasta.")
        if len(text.encode()) > MAX_FILE_BYTES:
            raise FolderError(f"{clean} ficaria grande demais.")
        old = path.read_bytes() if path.is_file() else b""
        data = text.replace("\r\n", "\n")
        if b"\r\n" in old:
            data = data.replace("\n", "\r\n")
        payload = (b"\xef\xbb\xbf" if old.startswith(b"\xef\xbb\xbf") else b"") + data.encode()
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f".{path.name}.nickel-tmp")
        try:
            partial.write_bytes(payload)
            if old:
                shutil.copymode(path, partial)
            os.replace(partial, path)
        except OSError as exc:
            partial.unlink(missing_ok=True)
            raise FolderError(f"Não consegui gravar {clean}: {exc.strerror or exc}.") from None

    def files(self) -> list[str]:
        """Arquivos de texto do projeto, em ordem. Com Git, respeita o `.gitignore`."""
        found = self._from_git()
        if found is None:
            found = self._walk()
        return sorted(ref for ref in found if self._shown(ref))[:MAX_LISTED]

    def _shown(self, ref: str) -> bool:
        parts = ref.split("/")
        name = parts[-1].lower()
        if any(_skipped_dir(part) for part in parts[:-1]) or is_secret(name) or name in _NOISE:
            return False
        if any((self.root / ref).is_relative_to(path) for path in self.blocked):
            return False
        return name in _TEXT_NAMES or os.path.splitext(name)[1] in _TEXT

    def _from_git(self) -> list[str] | None:
        git = shutil.which("git")
        if git is None or not (self.root / ".git").exists():
            return None
        try:  # `fsmonitor` e hooks podem rodar programas do próprio repositório
            result = subprocess.run(
                [git, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=", "ls-files", "-co", "--exclude-standard", "-z"],
                cwd=self.root, capture_output=True, stdin=subprocess.DEVNULL, timeout=20, creationflags=NO_WINDOW,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode:
            return None
        listed = result.stdout.decode("utf-8", "replace").split("\0")
        return [ref for ref in listed if ref and (self.root / ref).is_file()]

    def _walk(self) -> list[str]:
        found: list[str] = []
        stack = [""]
        while stack and len(found) < MAX_LISTED * 2:
            folder = stack.pop()
            try:
                entries = list(os.scandir(self.root / folder if folder else self.root))
            except OSError:
                continue
            for entry in entries:
                ref = f"{folder}/{entry.name}" if folder else entry.name
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if not _skipped_dir(entry.name):
                            stack.append(ref)
                    elif entry.is_file(follow_symlinks=False):
                        found.append(ref)
                except OSError:
                    continue
        return found

    def tree(self, limit: int = 120) -> str:
        """Lista curta dos arquivos: pastas cheias viram uma linha com a contagem."""
        files = self.files()
        if len(files) <= limit:
            return "\n".join(files)
        groups: dict[str, list[str]] = {}
        for ref in files:
            groups.setdefault(ref.rsplit("/", 1)[0] if "/" in ref else "", []).append(ref)
        room = max(3, limit // max(1, len(groups)))
        lines: list[str] = []
        for folder, refs in sorted(groups.items()):
            lines += refs[:room]
            if len(refs) > room:
                lines.append(f"{folder or '.'}/… mais {len(refs) - room} arquivo(s)")
        return "\n".join(lines[: limit * 2])

    def search(self, text: str, limit: int = 25) -> list[str]:
        """Linhas que contêm `text`, como `caminho:linha: conteúdo`."""
        needle = text.lower().strip()
        found: list[str] = []
        if not needle:
            return found
        for ref in self.files():
            try:
                content = self.read(ref)
            except FolderError:
                continue
            for number, line in enumerate(content.splitlines(), 1):
                if needle in line.lower():
                    found.append(f"{ref}:{number}: {line.strip()[:160]}")
                    if len(found) >= limit:
                        return found
        return found

    # -------------------------------------------------------------- dependências
    def manifests(self) -> list[str]:
        refs = [ref for ref in self.files() if ref.rsplit("/", 1)[-1].lower() in MANIFESTS and ref.count("/") <= 2]
        return sorted(refs, key=lambda ref: (ref.count("/"), MANIFESTS.index(ref.rsplit("/", 1)[-1].lower()), ref))[:6]

    def dependencies(self) -> dict[str, dict[str, str]]:
        """{manifesto: {pacote: versão}}. O que não dá para interpretar vira uma assinatura do conteúdo."""
        found: dict[str, dict[str, str]] = {}
        for ref in self.manifests():
            try:
                found[ref] = parse_manifest(ref, self.read(ref))
            except FolderError:
                continue
        return found


def parse_manifest(ref: str, text: str) -> dict[str, str]:
    name = ref.rsplit("/", 1)[-1].lower()
    try:
        if name in ("package.json", "composer.json"):
            data = json.loads(text)
            keys = ("dependencies", "devDependencies", "require", "require-dev", "engines")
            return {str(k): str(v) for key in keys if isinstance(data.get(key), dict) for k, v in data[key].items()}
        if name == "pyproject.toml":
            project = tomllib.loads(text).get("project") or {}
            out = {"python": project["requires-python"]} if project.get("requires-python") else {}
            groups = [project.get("dependencies") or [], *(project.get("optional-dependencies") or {}).values()]
            return out | dict(_requirement(item) for group in groups for item in group)
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    if name == "requirements.txt":
        lines = (line.split("#")[0].strip() for line in text.splitlines())
        return dict(_requirement(line) for line in lines if line and not line.startswith("-"))
    return {"conteúdo": hashlib.sha256(text.encode()).hexdigest()[:12]}


def _requirement(line: str) -> tuple[str, str]:
    match = re.match(r"^([\w.\-]+(?:\[[^\]]*\])?)\s*(.*)$", line)
    return (match.group(1), match.group(2).strip()) if match else (line, "")


def dependency_changes(before: dict[str, dict[str, str]], after: dict[str, dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    """{manifesto: linhas do que mudou} desde que o contexto foi escrito."""
    out: dict[str, list[dict[str, str]]] = {}
    for ref in sorted(set(before) | set(after)):
        old, new = before.get(ref, {}), after.get(ref, {})
        lines: list[dict[str, str]] = []
        for name in sorted(set(old) | set(new)):
            if old.get(name) == new.get(name):
                continue
            if name in old:
                lines.append({"sign": "−", "text": f"{name} {old[name]}".strip()})
            if name in new:
                lines.append({"sign": "+", "text": f"{name} {new[name]}".strip()})
        if lines:
            out[ref] = lines
    return out


# ------------------------------------------------------------------ banco
def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class FolderStore:
    """Pastas conectadas, trabalhos e mudanças. As cópias ficam em `data/pastas/<pasta>/<mudança>.txt`."""

    def __init__(self, db: Database, data_dir: Path, vault: Path | None = None) -> None:
        self.db, self.data_dir, self.vault = db, Path(data_dir), vault
        # Um trabalho que estava rodando quando o NICKEL fechou espera o usuário retomar.
        db.execute(
            "UPDATE folder_jobs SET status = CASE WHEN kind = 'work' AND track != '' THEN 'paused' ELSE 'failed' END,"
            " note = 'O NICKEL foi fechado no meio do trabalho.' WHERE status = 'working'"
        )

    # -- pastas
    def all(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM folders ORDER BY created_at, name")

    def get(self, folder: str) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM folders WHERE id = ?", (folder,))

    def connect(self, path: str, mode: str = "read") -> dict[str, Any]:
        if mode not in MODES:
            raise FolderError("Permissão desconhecida.")
        root = check_root(path, vault=self.vault, data_dir=self.data_dir)
        if any(Path(row["path"]) == root for row in self.all()):
            raise FolderError("Esta pasta já está conectada.")
        row = {"id": uuid.uuid4().hex[:10], "path": str(root), "name": root.name, "mode": mode}
        self.db.execute("INSERT INTO folders (id, path, name, mode, created_at) VALUES (?, ?, ?, ?, ?)", (*row.values(), iso(utcnow())))
        return self.get(row["id"])

    def update(self, folder: str, *, mode: str | None = None, test_command: str | None = None) -> dict[str, Any]:
        if mode is not None:
            if mode not in MODES:
                raise FolderError("Permissão desconhecida.")
            self.db.execute("UPDATE folders SET mode = ? WHERE id = ?", (mode, folder))
        if test_command is not None:
            if len(test_command) > 300 or "\n" in test_command:
                raise FolderError("O comando de teste precisa caber em uma linha.")
            self.db.execute("UPDATE folders SET test_command = ? WHERE id = ?", (test_command.strip(), folder))
        return self.get(folder)

    def disconnect(self, folder: str) -> None:
        """Esquece a pasta. Os arquivos dela ficam como estão; as cópias daqui somem depois de 30 dias."""
        self.db.execute("DELETE FROM folders WHERE id = ?", (folder,))
        self.db.execute("DELETE FROM folder_jobs WHERE folder = ?", (folder,))
        self.db.execute("DELETE FROM folder_changes WHERE folder = ?", (folder,))

    def files(self, row: dict[str, Any]) -> FolderFiles:
        blocked = [self.data_dir, *([self.vault] if self.vault else [])]
        return FolderFiles(Path(row["path"]), tuple(blocked))

    def save_snapshot(self, folder: str, dependencies: dict[str, dict[str, str]]) -> None:
        self.db.execute("UPDATE folders SET snapshot = ? WHERE id = ?", (dumps(dependencies), folder))

    # -- trabalhos
    def job(self, job: str) -> dict[str, Any] | None:
        return self._job(self.db.query_one("SELECT * FROM folder_jobs WHERE id = ?", (job,)))

    def last_job(self, folder: str) -> dict[str, Any] | None:
        return self._job(self.db.query_one("SELECT * FROM folder_jobs WHERE folder = ? ORDER BY created_at DESC, rowid DESC LIMIT 1", (folder,)))

    @staticmethod
    def _job(row: dict[str, Any] | None) -> dict[str, Any] | None:
        return {**row, "proposal": json.loads(row["proposal"]), "view": json.loads(row["view"])} if row else None

    def create_job(self, folder: str, kind: str, request: str) -> dict[str, Any]:
        job, now = uuid.uuid4().hex[:10], iso(utcnow(), ms=True)
        self.db.execute(
            "INSERT INTO folder_jobs (id, folder, kind, request, status, created_at, updated_at) VALUES (?, ?, ?, ?, 'working', ?, ?)",
            (job, folder, kind, request, now, now),
        )
        return self.job(job)

    def update_job(self, job: str, **fields: Any) -> dict[str, Any]:
        names = {"title", "track", "status", "note", "proposal", "view"}
        assert set(fields) <= names
        values = [dumps(value) if isinstance(value, dict) else value for value in fields.values()]
        columns = ", ".join(f"{name} = ?" for name in fields)
        self.db.execute(f"UPDATE folder_jobs SET {columns}, updated_at = ? WHERE id = ?", (*values, iso(utcnow(), ms=True), job))
        return self.job(job)

    # -- mudanças
    def _backup(self, folder: str, change: int) -> Path:
        return self.data_dir / "pastas" / folder / f"{change}.txt"

    def write(self, row: dict[str, Any], job: str, relative: str, text: str) -> tuple[str, Diff]:
        """Grava com cópia do que havia antes. Devolve o caminho limpo e a diferença."""
        files = self.files(row)
        clean, path = files.resolve(relative)
        before = files.read(clean) if path.is_file() else None
        text = text.replace("\r\n", "\n")
        if before == text:
            return clean, Diff(0, 0, [])
        change = diff(before, text)
        number = self.db.execute(
            "INSERT INTO folder_changes (folder, job, path, existed, after_hash, added, removed, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (row["id"], job, clean, int(before is not None), _hash(text), change.added, change.removed, iso(utcnow(), ms=True)),
        )
        try:
            if before is not None:
                backup = self._backup(row["id"], number)
                backup.parent.mkdir(parents=True, exist_ok=True)
                backup.write_bytes(path.read_bytes())
            files.write(clean, text)
        except (OSError, FolderError):
            self.db.execute("DELETE FROM folder_changes WHERE id = ?", (number,))
            raise
        return clean, change

    def changes(self, job: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM folder_changes WHERE job = ? ORDER BY id", (job,))

    def undo(self, row: dict[str, Any], job: str, relative: str | None = None) -> list[str]:
        """Volta os arquivos do trabalho (ou só um) ao que eram antes dele. Recusa se alguém mexeu depois."""
        pending = [c for c in self.changes(job) if not c["undone"] and relative in (None, c["path"])]
        if not pending:
            raise FolderError("Não há nada para desfazer.")
        files = self.files(row)
        first: dict[str, dict[str, Any]] = {}
        last: dict[str, dict[str, Any]] = {}
        for change in pending:
            first.setdefault(change["path"], change)
            last[change["path"]] = change
        for path, change in last.items():
            if not files.exists(path) or _hash(files.read(path)) != change["after_hash"]:
                raise FolderError(f"{path} mudou depois que o NICKEL escreveu. Nada foi desfeito.")
        for path, change in first.items():
            if change["existed"] and not self._backup(row["id"], change["id"]).is_file():
                raise FolderError(f"A cópia de {path} já foi apagada (elas duram {KEEP_BACKUPS_DAYS} dias). Nada foi desfeito.")
        for path, change in first.items():
            real = files.resolve(path)[1]
            if change["existed"]:
                real.write_bytes(self._backup(row["id"], change["id"]).read_bytes())
            else:
                real.unlink()
        ids = [change["id"] for change in pending]
        self.db.execute(f"UPDATE folder_changes SET undone = 1 WHERE id IN ({','.join('?' * len(ids))})", ids)
        return sorted(first)

    def prune(self) -> None:
        """Apaga cópias com mais de 30 dias."""
        limit = (utcnow() - timedelta(days=KEEP_BACKUPS_DAYS)).timestamp()
        for path in (self.data_dir / "pastas").glob("*/*.txt"):
            if path.stat().st_mtime < limit:
                path.unlink(missing_ok=True)


__all__ = [
    "CONTEXT_DIR", "CONTEXT_FILES", "Diff", "FolderError", "FolderFiles", "FolderStore", "browse", "check_root", "dependency_changes", "diff", "is_secret",
]
