import sys
import time
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

from asciiamp import lyrics, panels  # noqa: E402
from asciiamp.engine import AudioEngine  # noqa: E402


class PulledEngine(AudioEngine):
    """An engine with no sound card: tests pull the audio out by hand."""

    def __init__(self) -> None:
        super().__init__(open_device=False)

    def pull(self, frames: int, block: int = 512) -> np.ndarray:
        blocks = []
        while frames > 0:
            self.wait_for_audio()
            out = np.empty((min(block, frames), 2), np.float32)
            self.render(out)
            blocks.append(out)
            frames -= len(out)
        return np.concatenate(blocks)

    def pull_to_end(self, limit_seconds: float = 120) -> np.ndarray:
        blocks = []
        for _ in range(int(limit_seconds * self.samplerate / 4096)):
            if self.ended:
                break
            blocks.append(self.pull(4096, 4096))
        assert self.ended, "track never ended"
        return np.concatenate(blocks)

    def wait_for_audio(self) -> None:
        deadline = time.monotonic() + 5
        while len(self._chunks) < 4 and not self._decoded_all:
            assert time.monotonic() < deadline, "decoder is stuck"
            time.sleep(0.001)


@pytest.fixture(autouse=True)
def own_settings(tmp_path_factory, monkeypatch):
    """Never read or change the settings of the person running the tests."""
    monkeypatch.delenv("NO_COLOR", raising=False)  # would turn everything gray
    monkeypatch.setenv("APPDATA", str(tmp_path_factory.mktemp("appdata")))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path_factory.mktemp("localappdata")))
    monkeypatch.setattr(lyrics, "ask", offline)
    monkeypatch.setattr(panels, "window_minimized", lambda: False)  # that of the tests


def offline(question):
    raise ConnectionError("tests do not use the internet")


@pytest.fixture
def engine():
    eng = PulledEngine()
    yield eng
    eng.close()


@pytest.fixture(scope="session")
def music(tmp_path_factory):
    from make_demo_music import build

    folder = tmp_path_factory.mktemp("music")
    build(folder, seconds=6.0)
    return folder
