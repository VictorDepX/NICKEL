"""Microfone que aparece depois, ou que não existe."""

from __future__ import annotations

import pytest

from nickel.speech.recorder import NoMicrophone, open_input


class FakeSoundDevice:
    class PortAudioError(Exception):
        pass

    def __init__(self, failures: int) -> None:
        self.failures, self.restarts = failures, 0

    def InputStream(self, **options):  # noqa: N802 - nome da biblioteca
        if self.failures:
            self.failures -= 1
            raise self.PortAudioError("Error querying device -1")
        return options

    def _terminate(self) -> None:
        self.restarts += 1

    def _initialize(self) -> None:
        pass


def test_headset_connected_after_start_is_found():
    sd = FakeSoundDevice(failures=1)
    assert open_input(sd, channels=1) == {"channels": 1} and sd.restarts == 1


def test_no_microphone_explains_itself():
    with pytest.raises(NoMicrophone, match="Nenhum microfone"):
        open_input(FakeSoundDevice(failures=2))
