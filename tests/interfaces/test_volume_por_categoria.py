# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Volume por categoria (`IAudioEngine.set_volume`): geral, musica, efeitos e interface."""
from __future__ import annotations

import json
import os
import wave

import pytest

from ouroboros.bootstrap.audio_bank_loader import AudioBankDefinitionError, load_audio_bank
from ouroboros.interfaces.audio_engine import AUDIO_CATEGORIES, IAudioEngine
from ouroboros.interfaces.null.null_audio_engine import NullAudioEngine


def test_default_da_interface_nao_quebra_backend_antigo():
    class Antigo(NullAudioEngine):
        pass

    a = Antigo()
    IAudioEngine.set_volume(a, "sfx", 0.2)
    IAudioEngine.set_sound_category(a, "x", "ui")
    assert IAudioEngine.get_volume(a, "sfx") == 1.0


def test_categorias_multiplicam():
    a = NullAudioEngine()
    assert AUDIO_CATEGORIES == ("master", "music", "sfx", "ui")
    a.set_sound_category("clique", "ui")
    a.set_volume("master", 0.5)
    a.set_volume("sfx", 0.4)
    a.set_volume("ui", 2.0)  # limitado
    assert a.get_volume("ui") == 1.0
    assert a.effective_volume("tiro", 0.5) == pytest.approx(0.5 * 0.4 * 0.5)
    assert a.effective_volume("clique") == pytest.approx(0.5)
    a.set_track_volume(0.8)
    a.set_volume("music", 0.5)
    assert a.effective_track_volume() == pytest.approx(0.8 * 0.5 * 0.5)
    with pytest.raises(ValueError):
        a.set_volume("vozes", 0.3)
    with pytest.raises(ValueError):
        a.set_sound_category("x", "vozes")


def test_banco_declara_a_categoria(tmp_path):
    banco = tmp_path / "banco.json"
    banco.write_text(json.dumps({
        "tiro": {"type": "tone", "kind": "square", "freq": 440, "duration": 0.1},
        "clique": {"type": "tone", "kind": "zap", "freq": 900, "duration": 0.05, "category": "ui"},
    }), encoding="utf-8")
    a = NullAudioEngine()
    load_audio_bank(a, str(banco))
    assert a.mix.sound_categories == {"clique": "ui"}
    banco.write_text(json.dumps({"x": {"type": "tone", "freq": 1, "duration": 1, "category": "voz"}}),
                     encoding="utf-8")
    b = NullAudioEngine()
    with pytest.raises(AudioBankDefinitionError):
        load_audio_bank(b, str(banco))
    assert b._registered_tones == {}  # valida tudo antes de registrar


@pytest.fixture
def faixa(tmp_path):
    caminho = tmp_path / "silencio.wav"
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"\x00\x00" * 2205)
    return str(caminho)


def test_pygame_aplica_as_categorias(faixa):
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame = pytest.importorskip("pygame")
    from ouroboros.adapters.pygame_backend.pygame_audio_engine import PygameAudioEngine

    try:
        a = PygameAudioEngine()
    except pygame.error:
        pytest.skip("sem mixer neste ambiente")
    a.register_tone("tiro", "square", 440, 0.05)
    a.register_tone("clique", "zap", 900, 0.05)
    a.set_sound_category("clique", "ui")
    a.set_volume("master", 0.5)
    a.set_volume("sfx", 0.5)
    a.play_one_shot("tiro", 0.8)
    assert a._sounds["tiro"].get_volume() == pytest.approx(0.8 * 0.25, abs=0.01)
    a.play_one_shot("clique")
    assert a._sounds["clique"].get_volume() == pytest.approx(0.5, abs=0.01)
    a.load_track("m", faixa)
    a.set_track_volume(0.8)
    a.play_track("m", loop=True)
    a.set_volume("music", 0.5)  # muda a faixa que ja esta tocando
    assert pygame.mixer.music.get_volume() == pytest.approx(0.8 * 0.5 * 0.5, abs=0.01)
    a.stop_track("m")
    a.set_volume("master", 1.0)
    a.set_volume("sfx", 1.0)
    a.set_volume("music", 1.0)
