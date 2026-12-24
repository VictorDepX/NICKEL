from conftest import run
from nickel.config import Settings
from nickel.speech.stt import WhisperTranscriber


def test_whisper_leaves_memory_when_idle(monkeypatch):
    stt = WhisperTranscriber(Settings())
    loads = []
    monkeypatch.setattr(stt, "_load", lambda: loads.append(1) or object())

    async def scenario():
        assert not await stt.release_if_idle(0)  # nada carregado
        await stt.warm_up()
        assert not await stt.release_if_idle(600)
        assert await stt.release_if_idle(0)
        await stt.warm_up()

    run(scenario())
    assert len(loads) == 2
