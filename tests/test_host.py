"""Processos do computador: encerrar sem tropeçar no Windows."""

import psutil
import pytest

from nickel.core import host


class _Closing:
    """Processo já encerrado que o Windows ainda lista: esperar por ele dá "acesso negado"."""

    pid = 4321

    def __init__(self, alive: bool) -> None:
        self.alive = alive

    def children(self, recursive: bool = False) -> list:
        return []

    def terminate(self) -> None: ...

    def kill(self) -> None: ...

    def wait(self, timeout: float | None = None) -> None:
        raise psutil.AccessDenied(self.pid)

    def is_running(self) -> bool:
        return self.alive

    def status(self) -> str:
        return psutil.STATUS_RUNNING


@pytest.mark.parametrize(("alive", "ended"), [(False, True), (True, False)])
def test_kill_tree_survives_access_denied_while_the_process_closes(monkeypatch, alive, ended):
    monkeypatch.setattr(host.psutil, "Process", lambda _pid: _Closing(alive))

    assert host.kill_tree(4321, timeout=0.2) is ended


def _get(tmp_path, host_header, user=None, **changes):
    from fastapi.testclient import TestClient

    from nickel.app import create_app
    from nickel.config import Settings

    app = create_app(settings=Settings(data_dir=tmp_path, **changes))
    headers = {"host": host_header} | ({"tailscale-user-login": user} if user else {})
    return TestClient(app).get("/health", headers=headers).status_code


REMOTE = {"remote_host": "pc.exemplo.ts.net", "remote_user": "victor@github"}


@pytest.mark.parametrize("name", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "nickel"])
def test_local_addresses_are_accepted(tmp_path, name):
    assert _get(tmp_path, name) == 200


def test_a_domain_pointed_at_this_pc_is_refused(tmp_path):
    assert _get(tmp_path, "site-malicioso.com:8000") == 403


@pytest.mark.parametrize(("user", "status"), [("Victor@GitHub", 200), ("outra@github", 403), (None, 403)])
def test_the_remote_address_opens_only_for_the_owner(tmp_path, user, status):
    assert _get(tmp_path, "pc.exemplo.ts.net", user, **REMOTE) == status


def test_the_remote_address_is_closed_without_an_owner(tmp_path):
    assert _get(tmp_path, "pc.exemplo.ts.net", "victor@github", remote_host="pc.exemplo.ts.net") == 403
