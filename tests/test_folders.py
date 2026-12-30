"""Pastas conectadas: acesso, cópia e desfazer (sem modelo) e o trabalho guiado por contexto (com modelo roteirizado)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time

import pytest
from fastapi.testclient import TestClient

from nickel.app import create_app
from nickel.core.agent import Agent, Turn
from nickel.core.folders import FolderError, FolderFiles, FolderStore, browse, check_root, dependency_changes, diff, is_secret
from nickel.core.llm import LLMReply, ToolCall
from nickel.core.workshop import Workshop, check_task, clean_text, parse_tasks, partial_argument, run_command, suggest_test_command
from nickel.skills import build_registry

from conftest import FakeLLM, StreamingFakeLLM, call, run, say


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "projetos" / "sulco"
    (root / "src").mkdir(parents=True)
    (root / "node_modules" / "x").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / "src" / "app.ts").write_text("export const nome = 'Sulco';\n", encoding="utf-8")
    (root / "README.md").write_text("# Sulco\nEstante de playlists.\n", encoding="utf-8")
    (root / "package.json").write_text(json.dumps({"dependencies": {"expo": "~54.0.0"}, "scripts": {"test": "vitest"}}), encoding="utf-8")
    (root / "node_modules" / "x" / "index.js").write_text("x", encoding="utf-8")
    (root / ".env").write_text("CHAVE=segredo", encoding="utf-8")
    (root / "package-lock.json").write_text("{}", encoding="utf-8")
    return root


@pytest.fixture
def files(project):
    return FolderFiles(project)


# ------------------------------------------------------------------ o que pode ser conectado
def test_only_a_specific_folder_can_be_connected(tmp_path, project, vault, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    assert check_root(f' "{project}" ') == project.resolve()
    for bad in ("", "relativo/pasta", str(project / "nada"), str(project / "README.md"), "/", str(tmp_path), "/etc" if os.name != "nt" else "C:\\Windows"):
        with pytest.raises(FolderError):
            check_root(bad)
    for bad in (vault, vault / "00 Processos", tmp_path / "data" / "x"):
        bad.mkdir(parents=True, exist_ok=True)
        with pytest.raises(FolderError):
            check_root(str(bad), vault=vault, data_dir=tmp_path / "data")


def test_browse_lists_subfolders_without_hidden_ones(project):
    found = browse(str(project))
    assert [item["name"] for item in found["dirs"]] == ["src"] and found["parent"] == str(project.parent)
    with pytest.raises(FolderError):
        browse("relativo")


# ------------------------------------------------------------------ caminhos
@pytest.mark.parametrize("path", [
    "../fora.txt", "src/../../fora.txt", "/etc/passwd", "C:\\Windows\\win.ini", "src/app.ts:fluxo", "", ".", ".env", "src/.env.local", "chave.pem",
    ".git/hooks/pre-commit", ".vscode/tasks.json", "node_modules/x/index.js", "src/con.ts", "src/nome. ", "config/credentials.json", "a\0b",
])
def test_paths_outside_the_rules_are_refused_for_reading_and_writing(files, path):
    with pytest.raises(FolderError):
        files.read(path)
    with pytest.raises(FolderError):
        files.write(path, "x")


@pytest.mark.skipif(os.name == "nt", reason="criar link exige privilégio no Windows")
def test_a_link_cannot_lead_out_of_the_folder_or_into_a_secret(files, project, tmp_path):
    (tmp_path / "fora.txt").write_text("fora")
    (project / "atalho.txt").symlink_to(tmp_path / "fora.txt")
    (project / "pasta").symlink_to(tmp_path)
    (project / "config.txt").symlink_to(project / ".env")
    for path in ("atalho.txt", "pasta/fora.txt", "config.txt"):
        with pytest.raises(FolderError):
            files.read(path)


def test_the_data_folder_stays_closed_even_inside_a_connected_folder(project):
    (project / "data").mkdir()
    (project / "data" / "notas.txt").write_text("privado")
    files = FolderFiles(project, (project / "data",))
    with pytest.raises(FolderError):
        files.read("data/notas.txt")
    assert "data/notas.txt" not in files.files()


def test_listing_skips_dependencies_secrets_and_locks(files):
    assert files.files() == ["README.md", "package.json", "src/app.ts"]
    assert is_secret(".ENV") and is_secret("id_rsa") and not is_secret(".env.example") and not is_secret("tokens.json")


def test_reading_and_writing_keep_the_file_style(files, project):
    (project / "windows.txt").write_bytes(b"\xef\xbb\xbfa\r\nb\r\n")
    assert files.read("windows.txt") == "a\nb\n"
    files.write("windows.txt", "a\nc\n")
    assert (project / "windows.txt").read_bytes() == b"\xef\xbb\xbfa\r\nc\r\n"
    files.write("src/novo/item.ts", "x\n")
    assert files.read("./src/novo/item.ts") == "x\n" and files.read("src\\novo\\item.ts") == "x\n"
    (project / ".github").mkdir()
    (project / ".github" / "ci.yml").write_text("on: push\n")
    assert files.read(".github/ci.yml") == "on: push\n"
    with pytest.raises(FolderError, match="só lê"):
        files.write(".github/ci.yml", "x")
    (project / "foto.txt").write_bytes(b"\0\1")
    with pytest.raises(FolderError, match="não é um arquivo de texto"):
        files.read("foto.txt")
    assert files.search("SULCO") == ["README.md:1: # Sulco", "src/app.ts:1: export const nome = 'Sulco';"]
    assert not [path.name for path in project.rglob("*nickel-tmp")]


def test_diff_and_dependency_changes():
    change = diff("a\nb\nc\n", "a\nB\nc\n")
    assert (change.added, change.removed) == (1, 1)
    assert change.lines == [{"sign": "", "text": "a"}, {"sign": "−", "text": "b"}, {"sign": "+", "text": "B"}, {"sign": "", "text": "c"}]
    assert diff(None, "x\ny\n").added == 2
    assert dependency_changes({"package.json": {"expo": "~54", "a": "1"}}, {"package.json": {"expo": "~55", "a": "1", "b": "2"}}) == {
        "package.json": [{"sign": "+", "text": "b 2"}, {"sign": "−", "text": "expo ~54"}, {"sign": "+", "text": "expo ~55"}]
    }


def test_manifests_are_understood(files, project):
    (project / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.11"\ndependencies = ["httpx>=0.27", "fastapi[all]"]\n')
    (project / "requirements.txt").write_text("# comentário\nhttpx==0.27\n-r outro.txt\n")
    found = files.dependencies()
    assert found["package.json"] == {"expo": "~54.0.0"}
    assert found["pyproject.toml"] == {"python": ">=3.11", "httpx": ">=0.27", "fastapi[all]": ""}
    assert found["requirements.txt"] == {"httpx": "==0.27"}


# ------------------------------------------------------------------ cópia e desfazer
@pytest.fixture
def connected(services, project):
    row = services.folders.connect(str(project), "write")
    return services, services.folders, row


def test_undo_restores_the_whole_job_and_deletes_what_was_created(connected, project):
    _, store, row = connected
    job = store.create_job(row["id"], "work", "x")["id"]
    original = (project / "src" / "app.ts").read_bytes()
    store.write(row, job, "src/app.ts", "um\n")
    store.write(row, job, "src/app.ts", "dois\n")
    store.write(row, job, "src/novo.ts", "novo\n")
    assert store.write(row, job, "src/novo.ts", "novo\n")[1].lines == []  # igual ao que já estava: não conta como mudança
    assert store.undo(row, job) == ["src/app.ts", "src/novo.ts"]
    assert (project / "src" / "app.ts").read_bytes() == original and not (project / "src" / "novo.ts").exists()
    with pytest.raises(FolderError):
        store.undo(row, job)


def test_undo_refuses_when_the_user_changed_the_file_later(connected, project):
    _, store, row = connected
    job = store.create_job(row["id"], "work", "x")["id"]
    store.write(row, job, "src/app.ts", "nickel\n")
    store.write(row, job, "src/novo.ts", "novo\n")
    (project / "src" / "app.ts").write_text("meu\n")
    with pytest.raises(FolderError, match="mudou depois"):
        store.undo(row, job)
    assert (project / "src" / "novo.ts").exists()  # nada pela metade
    assert store.undo(row, job, "src/novo.ts") == ["src/novo.ts"]


def test_disconnecting_leaves_the_files_and_a_folder_connects_once(connected, project):
    _, store, row = connected
    with pytest.raises(FolderError, match="já está conectada"):
        store.connect(str(project))
    store.disconnect(row["id"])
    assert store.all() == [] and (project / "src" / "app.ts").exists()


def test_a_restart_pauses_the_work_that_was_running(connected, settings):
    services, store, row = connected
    job = store.create_job(row["id"], "work", "x")["id"]
    store.update_job(job, track="conductor/tracks/x")
    again = FolderStore(services.db, settings.data_dir)
    assert again.job(job)["status"] == "paused"


# ------------------------------------------------------------------ peças do trabalho
def test_plan_helpers():
    plan = "# Plano\n\n- [x] Feita\n- [ ] Criar src/a.ts\n* [ ] Outra\ntexto\n"
    tasks = parse_tasks(plan)
    assert [(t["text"], t["done"]) for t in tasks] == [("Feita", True), ("Criar src/a.ts", False), ("Outra", False)]
    assert parse_tasks(check_task(plan, tasks[1]["line"]))[1]["done"]
    assert clean_text("```markdown\n# A\n```") == "# A\n" and clean_text("# A\n```js\nx\n```") == "# A\n```js\nx\n```\n"


def test_partial_arguments_show_the_file_while_it_is_written():
    raw = '{"path": "src/a.ts", "content": "linha 1\\nlin'
    assert partial_argument(raw, "path") == "src/a.ts"
    assert partial_argument(raw, "content") == "linha 1\nlin"
    assert partial_argument(raw + "\\", "content") == "linha 1\nlin"  # escape cortado no meio
    assert partial_argument('{"pa', "path") is None


def test_command_runs_in_the_folder_without_the_secrets(project, monkeypatch):
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "segredo")
    code, output = run(run_command(f'"{sys.executable}" -c "import os; print(os.getcwd()); print(os.environ.get(\'SPOTIFY_CLIENT_SECRET\'))"', project))
    assert code == 0 and output.splitlines() == [str(project), "None"]
    started = time.monotonic()
    code, output = run(run_command(f'"{sys.executable}" -c "import time; time.sleep(30)"', project, timeout=0.5))
    assert code == 1 and "não terminaram" in output and time.monotonic() - started < 10


def test_test_command_is_suggested_from_the_project(files, project):
    assert suggest_test_command(files) == "npm test"
    (project / "package.json").write_text("{}")
    assert suggest_test_command(files) == ""


# ------------------------------------------------------------------ trabalho
CONTEXT = {"product.md": "# Sulco\n", "tech-stack.md": "# Tecnologias\nExpo 54\n", "workflow.md": "# Como trabalhar\n", "tracks.md": "# Trilhas\n\nNenhum trabalho ainda.\n"}
SPEC = "# Mostrar versão\n\n## Objetivo\nMostrar a versão.\n"
PLAN = "- [ ] Criar src/versao.ts\n- [ ] Usar a versão em src/app.ts"


def write_context(project):
    (project / "conductor").mkdir()
    for name, text in CONTEXT.items():
        (project / "conductor" / name).write_text(text, encoding="utf-8")


@pytest.fixture
def shop(connected):
    services, _, row = connected
    workshop = Workshop(services, Agent(services, build_registry()), services.folders)
    return workshop, row, services.llm


async def finish(workshop):
    while workshop._task is not None and not workshop._task.done():
        await asyncio.sleep(0.005)


def folder_events(services):
    return [event["status"] for event in reversed(services.audit.recent(300)) if event["kind"] == "folder"]


def test_context_is_proposed_and_written_only_after_approval(shop, project):
    workshop, row, llm = shop
    llm.queue(say("```markdown\n# Sulco\nEstante.\n```"), say("# Tecnologias\nExpo ~54.0.0"), say("# Como trabalhar\nnpm test"))

    async def scenario():
        workshop.propose_context(row)
        with pytest.raises(FolderError, match="já está trabalhando"):
            workshop.propose_context(row)
        await finish(workshop)
        state = workshop.state(row)
        assert state["job"]["status"] == "proposal" and not state["has_context"] and not (project / "conductor").exists()
        assert list(state["job"]["proposal"]) == [f"conductor/{name}" for name in CONTEXT]
        assert state["job"]["proposal"]["conductor/product.md"] == "# Sulco\nEstante.\n"
        workshop.approve(row, {"conductor/product.md": "# Sulco\nCorrigido por mim.", "../fora.md": "x"})

    run(scenario())
    assert (project / "conductor" / "product.md").read_text(encoding="utf-8") == "# Sulco\nCorrigido por mim.\n"
    assert not (project.parent / "fora.md").exists()
    prompt = llm.calls[0]["messages"][-1]["content"]
    assert "src/app.ts" in prompt and "Estante de playlists" in prompt and "segredo" not in prompt
    state = workshop.state(workshop.store.get(row["id"]))
    assert state["has_context"] and state["stale"] is None and state["job"]["status"] == "done"


def test_changed_dependencies_mark_the_context_as_stale(shop, project):
    workshop, row, llm = shop
    write_context(project)
    workshop.store.save_snapshot(row["id"], workshop.store.files(row).dependencies())
    (project / "package.json").write_text(json.dumps({"dependencies": {"expo": "~55.0.0"}}))
    row = workshop.store.get(row["id"])
    stale = workshop.state(row)["stale"]
    assert stale["path"] == "conductor/tech-stack.md"
    assert stale["lines"][1:] == [{"sign": "−", "text": "expo ~54.0.0"}, {"sign": "+", "text": "expo ~55.0.0"}]
    llm.queue(say("# Tecnologias\nExpo 55"))

    async def update():
        workshop.propose_context(row)
        await finish(workshop)
        assert list(workshop.state(row)["job"]["proposal"]) == ["conductor/tech-stack.md"]
        workshop.approve(row)

    run(update())
    assert workshop.state(workshop.store.get(row["id"]))["stale"] is None


def test_work_goes_from_request_to_reviewed_code(shop, project):
    workshop, row, llm = shop
    write_context(project)
    row = workshop.store.update(row["id"], test_command=f'"{sys.executable}" -c "print(1)"')
    llm.queue(
        call("read_file", path="src/app.ts"), say(SPEC), say(PLAN),
        call("write_file", path="src/versao.ts", content="export const versao = '1';"), call("finish", summary="criado"),
        call("edit_file", path="src/app.ts", old="nada disso", new="x"),
        call("edit_file", path="src/app.ts", old="'Sulco'", new="'Sulco 1'"), say("Pronto."),
    )

    async def scenario():
        workshop.propose_work(row, "Mostre a versão")
        await finish(workshop)
        state = workshop.state(row)
        assert state["job"]["status"] == "proposal" and state["job"]["title"] == "Mostrar versão" and state["job"]["stage"] == 2
        assert not (project / "conductor" / "tracks").exists() and not (project / "src" / "versao.ts").exists()
        workshop.approve(row)
        await finish(workshop)

    run(scenario())
    state = workshop.state(row)
    assert (state["job"]["status"], state["job"]["stage"]) == ("done", 4) and "testes passando" in state["job"]["note"]
    assert (project / "src" / "versao.ts").read_text() == "export const versao = '1';\n"
    assert "Sulco 1" in (project / "src" / "app.ts").read_text()
    assert [task["done"] for task in state["job"]["tasks"]] == [True, True]
    assert "- mostrar-versao: Mostrar versão · pronta" in (project / "conductor" / "tracks.md").read_text(encoding="utf-8")
    code = {item["path"]: item for item in state["groups"][2]["files"]}
    assert (code["src/versao.ts"]["state"], code["src/app.ts"]["state"]) == ("new", "changed") and code["src/app.ts"]["added"] == 1
    refusal = [m for m in llm.calls[-2]["messages"] if m["role"] == "tool"][0]["content"]
    assert "não aparece no arquivo" in refusal  # o erro volta para o modelo, que corrige
    assert folder_events(workshop.services) == ["started", "proposed", "approved", "started", "done"]
    # Cada tarefa começa numa conversa nova, sem o que foi lido na anterior.
    assert len(llm.calls[5]["messages"]) == 2 and "Usar a versão" in llm.calls[5]["messages"][1]["content"].split("Tarefa de agora")[1]

    workshop.undo(row)
    assert not (project / "src" / "versao.ts").exists() and "Sulco 1" not in (project / "src" / "app.ts").read_text()
    assert "Nenhum trabalho ainda" in (project / "conductor" / "tracks.md").read_text(encoding="utf-8")


def approve_plan(workshop, row, project, llm, plan="- [ ] Mudar src/app.ts"):
    write_context(project)
    llm.queue(say(SPEC), say(plan))

    async def scenario():
        workshop.propose_work(row, "Mostre a versão")
        await finish(workshop)

    run(scenario())


def test_failing_tests_go_back_to_the_model_and_then_stop_the_work(shop, project):
    workshop, row, llm = shop
    row = workshop.store.update(row["id"], test_command=f'"{sys.executable}" -c "print(\'quebrou aqui\'); raise SystemExit(1)"')
    approve_plan(workshop, row, project, llm)
    for text in ("a", "b", "c"):
        llm.queue(call("write_file", path="src/app.ts", content=text), call("finish", summary=text))

    async def scenario():
        workshop.approve(row)
        await finish(workshop)

    run(scenario())
    job = workshop.state(row)["job"]
    assert job["status"] == "paused" and "continuam falhando" in job["note"] and not job["tasks"][0]["done"] and job["can_undo"]
    assert "quebrou aqui" in llm.calls[-1]["messages"][-3]["content"]


def test_a_task_that_changes_nothing_is_questioned_once(shop, project):
    workshop, row, llm = shop
    approve_plan(workshop, row, project, llm)
    llm.queue(say("Já está pronto."), call("finish", summary="já existia em src/app.ts"))

    async def scenario():
        workshop.approve(row)
        await finish(workshop)

    run(scenario())
    assert "Nenhum arquivo mudou" in llm.calls[-1]["messages"][-1]["content"]
    assert workshop.state(row)["job"]["status"] == "done"


class SlowLLM(FakeLLM):
    async def chat(self, *args, **kwargs):
        if not self.replies:
            await asyncio.sleep(60)
        return await super().chat(*args, **kwargs)


def test_pause_stops_at_once_and_resume_redoes_the_task(shop, project):
    workshop, row, _ = shop
    llm = workshop.services.llm = SlowLLM()
    approve_plan(workshop, row, project, llm)

    async def scenario():
        workshop.approve(row)
        await asyncio.sleep(0.05)
        assert workshop.summary(row)["status"] == "working"
        with pytest.raises(FolderError, match="Pause o trabalho"):
            workshop.undo(row)
        workshop.pause(row)
        await asyncio.wait_for(finish(workshop), 3)
        assert workshop.state(row)["job"]["status"] == "paused"
        llm.queue(call("write_file", path="src/app.ts", content="feito"), call("finish", summary="ok"))
        workshop.resume(row)
        await finish(workshop)

    run(scenario())
    assert workshop.state(row)["job"]["status"] == "done"
    assert not [e for e in workshop.services.audit.recent(300) if e["kind"] == "turn" and e["status"] == "error"]  # pausar não é erro


def test_a_chat_message_gets_its_turn_between_steps(shop, project):
    workshop, row, llm = shop
    approve_plan(workshop, row, project, llm)
    llm.queue(call("read_file", path="README.md"), say("Oi!"), call("write_file", path="src/app.ts", content="x"), call("finish", summary="ok"))

    async def scenario():
        workshop.approve(row)
        await asyncio.sleep(0)
        reply = await workshop.agent.handle(Turn(channel="ui", text="oi"))
        await finish(workshop)
        return reply

    reply = run(scenario())
    assert workshop.state(row)["job"]["status"] in {"done", "paused"} and reply.text


def test_read_only_folder_refuses_work_and_secrets_never_reach_the_model(shop, project):
    workshop, row, llm = shop
    write_context(project)
    row = workshop.store.update(row["id"], mode="read")
    with pytest.raises(FolderError, match="só para leitura"):
        workshop.propose_work(row, "x")
    row = workshop.store.update(row["id"], mode="write")
    llm.queue(call("read_file", path=".env"), call("write_file", path="src/x.ts", content="x"), say(SPEC), say("sem formato"))

    async def scenario():
        workshop.propose_work(row, "x")
        await finish(workshop)

    run(scenario())
    tools = [m["content"] for m in llm.calls[2]["messages"] if m["role"] == "tool"]
    assert "segredos" in tools[0] and "Agora só dá para ler" in tools[1] and not (project / "src" / "x.ts").exists()
    assert "- [ ] x" in workshop.state(row)["job"]["proposal"]["conductor/tracks/mostrar-versao/plan.md"]  # plano sem tarefas vira uma só


def test_the_file_appears_while_the_model_writes_it(shop, project):
    workshop, row, _ = shop
    views = []
    llm = workshop.services.llm = StreamingFakeLLM(deltas=[("tool", "write_file"), ("arguments", '{"path": "src/a.ts", "content": "um\\ndo'), ("arguments", 'is"}')])
    show = workshop._show
    workshop._show = lambda *a, **k: (show(*a, **k), views.append(dict(workshop._view["now"])))
    approve_plan(workshop, row, project, llm)
    llm.queue(call("write_file", path="src/a.ts", content="um\ndois"), call("finish", summary="ok"))

    async def scenario():
        workshop.approve(row)
        await finish(workshop)

    run(scenario())
    partial = [view for view in views if view["path"] == "src/a.ts" and view["busy"]]
    assert [line["text"] for line in partial[0]["lines"]] == ["um", "do"] and [line["text"] for line in partial[1]["lines"]] == ["um", "dois"]


def test_context_fits_the_model_after_many_reads(shop, project):
    workshop, _, _ = shop
    big = "palavra " * 6000
    messages = [{"role": "system", "content": "r"}, {"role": "user", "content": "t"}]
    for number in range(8):
        reply = LLMReply(content="", tool_calls=[ToolCall(name="write_file", arguments={"path": "a.ts", "content": big}, id=str(number))])
        messages += [workshop._called(reply), workshop._result(reply.tool_calls[0], big)]
    workshop._fit(messages)
    assert messages[-1]["content"] == big and "encurtado" in messages[3]["content"]
    assert messages[2]["tool_calls"][0]["function"]["arguments"]["path"] == "a.ts" and len(json.dumps(messages[2])) < 500


# ------------------------------------------------------------------ rotas
def test_routes(services, settings, project):
    with TestClient(create_app(settings, services, background=False)) as client:
        assert client.get("/api/folders").json() == []
        assert client.post("/api/folders", json={"path": str(project / "nada")}).status_code == 409
        created = client.post("/api/folders", json={"path": str(project), "mode": "read"}).json()
        assert created["name"] == "sulco" and created["test_suggestion"] == "npm test" and created["job"] is None
        url = f"/api/folders/{created['id']}"
        assert client.get("/api/folders").json()[0]["status"] == "idle"
        assert client.patch(url, json={"mode": "write", "test_command": "npm test"}).json()["test_command"] == "npm test"
        assert client.patch(url, json={"mode": "tudo"}).status_code == 409
        assert client.post(f"{url}/work", json={"request": "x"}).status_code == 409  # sem contexto
        assert client.post(f"{url}/approve", json={}).status_code == 409
        assert client.post(f"{url}/pause").status_code == 409
        assert client.get("/api/folders/nada").status_code == 404
        assert client.get("/api/folders/browse", params={"path": str(project)}).json()["dirs"][0]["name"] == "src"
        assert client.delete(url).json() == {"disconnected": True}


def test_giving_access_is_only_possible_at_the_pc(services, settings, project):
    remote = settings.with_overrides(remote_host="pc.rede.ts.net", remote_user="eu@exemplo.com")
    services.settings = remote
    with TestClient(create_app(remote, services, background=False), base_url="https://pc.rede.ts.net") as client:
        client.headers["tailscale-user-login"] = "eu@exemplo.com"
        assert client.get("/api/folders").status_code == 200
        assert client.get("/api/folders/browse").status_code == 403
        assert client.post("/api/folders", json={"path": str(project)}).status_code == 403
        row = services.folders.connect(str(project), "write")
        assert client.patch(f"/api/folders/{row['id']}", json={"test_command": "calc"}).status_code == 403
