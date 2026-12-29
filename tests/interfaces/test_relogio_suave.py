# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""O relogio de audio suavizado (`PygameAudioClock`): alfa-beta sobre `perf_counter` entre as
leituras de `music.get_pos()`, sem atrasar e sem voltar no tempo."""
from __future__ import annotations

import os
import time
import wave

import numpy as np
import pytest

from ouroboros.testing import sem_alocar


def _relogio():
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pytest.importorskip("pygame")
    from ouroboros.adapters.pygame_backend.pygame_audio_clock import PygameAudioClock

    return PygameAudioClock()


def _serrote(t: np.ndarray) -> np.ndarray:
    """O `get_pos()` medido: 1 ms de resolucao, interpolado por ms e corrigido a cada callback
    (~11,6 ms, com jitter) -- volta ate ~9 ms quando o callback chega atrasado na conta."""
    rng = np.random.default_rng(7)
    callbacks = np.sort(np.arange(2000) * 0.0116 + rng.normal(0.0, 0.003, 2000))  # grade do dispositivo
    idx = np.searchsorted(callbacks, t, side="right") - 1
    base = np.where(idx >= 0, np.arange(len(callbacks))[np.maximum(idx, 0)] * 0.0116, 0.0)
    desde = t - np.where(idx >= 0, callbacks[np.maximum(idx, 0)], 0.0)
    return np.floor((base + desde) * 1000.0) / 1000.0


def _rodar(relogio, ts, crus):
    return np.array([relogio._filtrar(float(c), float(t)) for t, c in zip(ts, crus)])


@pytest.mark.parametrize("hz", [60, 144])
def test_filtro_fica_liso_sem_atrasar_e_sem_voltar(hz):
    ts = np.arange(0.0, 10.0, 1.0 / hz)
    crus = _serrote(ts)
    saida = _rodar(_relogio(), ts, crus)
    k = ts > 0.5
    reta = np.polyval(np.polyfit(ts[k], crus[k], 1), ts[k])
    erro_cru, erro_filtro = crus[k] - reta, saida[k] - reta
    assert np.all(np.diff(saida) >= 0.0)  # nunca volta
    assert erro_filtro.std() < 0.5 * erro_cru.std()  # mais liso
    assert np.diff(saida[k]).std() < 0.5 * np.diff(crus[k]).std()
    assert abs(erro_filtro.mean() - erro_cru.mean()) < 0.001  # sem atraso (1 ms = resolucao)


def test_varias_leituras_no_mesmo_instante_nao_mudam_nada():
    r = _relogio()
    r._filtrar(1.000, 10.000)
    a = r._filtrar(1.017, 10.016)
    assert r._filtrar(1.030, 10.016) == a  # dt 0: alfa 0, a mesma resposta


def test_descontinuidade_pula_para_a_leitura_crua():
    r = _relogio()
    for i in range(30):
        r._filtrar(i / 60, i / 60)
    t = 30 / 60
    assert r._filtrar(t + 0.5, t) == pytest.approx(t + 0.5)  # engasgo: pula para frente
    assert r._filtrar(0.1, t + 1 / 60) == pytest.approx(0.1)  # laco da faixa: volta de verdade
    assert r._filtrar(0.1 - 0.008, t + 2 / 60) >= 0.1  # o serrote depois disso nao volta


def test_salto_pequeno_isolado_puxa_pouco():
    r = _relogio()
    for i in range(60):
        r._filtrar(i / 60, i / 60)
    t = 60 / 60
    assert r._filtrar(t + 0.06, t) - t < 0.006  # um valor estranho de 60 ms entra so ~4 ms


@pytest.fixture
def faixa(tmp_path):
    caminho = tmp_path / "silencio.wav"
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"\x00\x00" * 22050 * 3)
    return str(caminho)


@pytest.fixture
def motor():
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame = pytest.importorskip("pygame")
    from ouroboros.adapters.pygame_backend.pygame_audio_engine import PygameAudioEngine

    try:
        a = PygameAudioEngine()
    except pygame.error:
        pytest.skip("sem mixer neste ambiente")
    yield a
    pygame.mixer.music.stop()


def test_relogio_de_verdade_nunca_volta_nem_atravessando_a_pausa(motor, faixa):
    motor.load_track("m", faixa)
    motor.play_track("m")
    clock = motor.get_clock()
    leituras = []
    fim = time.perf_counter() + 0.4
    while time.perf_counter() < fim:
        leituras.append(clock.now_seconds())
        time.sleep(0.002)
    motor.pause_track("m")
    congelado = clock.now_seconds()
    time.sleep(0.05)
    assert clock.now_seconds() == congelado
    motor.resume_track("m")
    fim = time.perf_counter() + 0.2
    while time.perf_counter() < fim:
        leituras.append(clock.now_seconds())
        time.sleep(0.002)
    assert np.all(np.diff(leituras) >= 0.0)
    assert leituras[-1] >= congelado
    if clock.is_playing():
        assert leituras[-1] > 0.3  # andou de verdade (o dummy tambem consome a faixa)


def test_play_track_novo_recomeca_o_piso(motor, faixa):
    motor.load_track("m", faixa)
    motor.play_track("m", start_offset_seconds=1.0)
    clock = motor.get_clock()
    time.sleep(0.05)
    assert clock.now_seconds() >= 1.0
    motor.play_track("m")  # do comeco: o piso de 1 s da reproducao anterior nao vale mais
    assert clock.now_seconds() < 0.5


def test_ler_o_relogio_nao_aloca(motor, faixa):
    motor.load_track("m", faixa)
    motor.play_track("m")
    clock = motor.get_clock()
    sem_alocar(clock.now_seconds)
