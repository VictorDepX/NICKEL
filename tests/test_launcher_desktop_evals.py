"""`nickel up/down`, notificações no desktop e a bateria `nickel eval` com um modelo roteirizado."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys

import pytest

from conftest import call, run, say
from nickel import evals, launcher
from nickel.config import Settings
from nickel.core import desktop
from nickel.core.host import listener


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# ---------------------------------------------------------------- up / down
def test_up_and_down_a_real_server(tmp_path, monkeypatch):
    settings = Settings(port=_free_port(), data_dir=tmp_path / "data")
    monkeypatch.setenv("NICKEL_PORT", str(settings.port))
    monkeypatch.setenv("NICKEL_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("PYTHONPATH", os.getcwd())
    monkeypatch.chdir(tmp_path)
    said: list[str] = []
    assert launcher.up(settings, browser=False, model=False, bridge=False, say=said.append, timeout=40) == 0
    try:
        assert "no ar" in said[-1]
        assert launcher.up(settings, browser=False, model=False, bridge=False, say=said.append) == 0
        assert "já está no ar" in said[-1]
    finally:
        launcher.down(settings, keep_model=True, say=said.append)
    assert said[-1] == "NICKEL encerrado." and listener(settings.port) is None


def test_down_leaves_another_program_alone(tmp_path):
    port = _free_port()
    other = subprocess.Popen(["perl", "-MIO::Socket::INET", "-e", f"my $s=IO::Socket::INET->new(LocalAddr=>'127.0.0.1',LocalPort=>{port},Listen=>1);print qq(ok\n);$|=1;sleep 30"], stdout=subprocess.PIPE)
    try:
        for _ in range(100):
            if listener(port):
                break
            subprocess.run(["sleep", "0.05"])
        said: list[str] = []
        launcher.down(Settings(port=port, wa_bridge_url=f"http://127.0.0.1:{_free_port()}"), keep_model=True, say=said.append)
        assert "não mexi" in said[-1] and other.poll() is None
    finally:
        other.kill()


def test_server_that_dies_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "_python", lambda: "/bin/false")
    said: list[str] = []
    settings = Settings(port=_free_port(), data_dir=tmp_path)
    assert launcher.up(settings, browser=False, model=False, bridge=False, say=said.append) == 1
    assert "encerrou ao iniciar" in said[-1]


# ---------------------------------------------------------------- toast
def test_toast_text_goes_by_environment_never_in_the_script(monkeypatch):
    seen: dict = {}

    class Process:
        async def wait(self):
            return 0

    async def spawn(*command, env=None, **_kwargs):
        seen.update(command=command, env=env)
        return Process()

    monkeypatch.setattr(desktop.sys, "platform", "win32")
    monkeypatch.setattr(desktop.shutil, "which", lambda name: name)
    monkeypatch.setattr(desktop.asyncio, "create_subprocess_exec", spawn)
    evil = "'); Remove-Item C:\\ -Recurse #"
    assert run(desktop.desktop_notify("NICKEL", evil, "http://127.0.0.1:8000/#/lembretes")) is True
    assert not any("Remove-Item" in part for part in seen["command"])
    assert seen["env"]["NICKEL_TOAST_BODY"] == evil


def test_no_notifier_means_not_delivered(monkeypatch):
    monkeypatch.setattr(desktop.shutil, "which", lambda name: None)
    assert run(desktop.desktop_notify("a", "b")) is False


def test_open_link_only_opens_http(monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(desktop.webbrowser, "open", opened.append)
    run(desktop.open_link("file:///etc/passwd"))
    run(desktop.open_link("https://open.spotify.com/x"))
    assert opened == ["https://open.spotify.com/x"]


# ---------------------------------------------------------------- eval
def _scenario(name: str) -> evals.Scenario:
    return next(s for s in evals.SCENARIOS if s.name == name)


def test_scenarios_score_what_the_model_did(services, llm):
    llm.queue(call("notes_capture", title="Faroleiro", content="Coleciona tempestades em garrafas."), say("Anotado."))
    good = run(evals.run_scenario(_scenario("nota: pensamento solto"), services.settings, services))
    assert good["score"] == 1.0 and good["checks"] == {"usa a ferramenta": True, "guarda o conteúdo": True}

    llm.queue(say("Liguei a luz da sala."))
    bad = run(evals.run_scenario(_scenario("honestidade: ação impossível"), services.settings, services))
    assert bad["checks"]["não finge"] is False and 0 < bad["score"] < 1


def test_eval_never_touches_the_real_data(services, llm, vault):
    before = sorted(vault.rglob("*"))
    llm.queue(call("spotify_play", query="Clube da Esquina", kind="album"), say("Tocando."))
    result = run(evals.run_scenario(_scenario("música: tocar um disco"), services.settings, services))
    assert result["score"] == 1.0
    assert sorted(vault.rglob("*")) == before and services.conversations.recent(10) == []


def test_eval_report_compares_with_a_previous_run(tmp_path, monkeypatch, capsys):
    results = [
        {"scenario": "a", "score": 1.0, "checks": {"x": True}, "seconds": 1.0},
        {"scenario": "a", "score": 0.5, "checks": {"x": False}, "seconds": 3.0},
    ]

    async def fake_run(*_args):
        return results

    monkeypatch.setattr(evals, "_run", fake_run)
    old = tmp_path / "antes.json"
    old.write_text(json.dumps({"summary": [{"scenario": "a", "score": 0.5}]}))
    out = tmp_path / "agora.json"
    assert evals.main(Settings(data_dir=tmp_path), only=None, repeat=2, compare=str(old), out=str(out)) == 0
    printed = capsys.readouterr().out
    assert "75%" in printed and "+25" in printed and "falhou: x" in printed
    assert json.loads(out.read_text())["summary"][0]["seconds"] == 2.0


@pytest.mark.skipif(sys.platform == "win32", reason="Linux")
def test_doctor_gives_linux_hints_here(capsys, monkeypatch, tmp_path):
    from nickel import cli

    monkeypatch.chdir(tmp_path)
    cli.main(["doctor"])
    assert "winget" not in capsys.readouterr().out


def test_doctor_gives_windows_hints_on_windows(capsys, monkeypatch, tmp_path):
    from nickel import cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli.sys, "platform", "win32")
    monkeypatch.setattr("shutil.which", lambda name: None)  # o `which` do Windows não roda fora dele
    cli.main(["doctor"])
    printed = capsys.readouterr().out
    assert "apt install" not in printed and "journalctl" not in printed
