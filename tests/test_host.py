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
