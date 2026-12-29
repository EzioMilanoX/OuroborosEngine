# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Som abafado e atraso entre as orelhas (`play_spatial(..., abafar=)` e `preparar_espacial`)."""
from __future__ import annotations

import json
import os

import numpy as np
import pytest

from ouroboros.bootstrap.audio_bank_loader import AudioBankDefinitionError, load_audio_bank
from ouroboros.interfaces.audio_engine import IAudioEngine
from ouroboros.interfaces.null.null_audio_engine import NullAudioEngine
from ouroboros.testing import sem_alocar

# --------------------------------------------------------------------- interface e nulo


def test_default_da_interface_ignora_abafar_e_preparar():
    """Backend antigo (sem nada disto) segue valido: o default toca como one-shot."""
    class Antigo(NullAudioEngine):
        pass

    a = Antigo()
    IAudioEngine.play_spatial(a, "x", 0.5, pan=0.3, abafar=1.0)
    assert a._one_shots_played == [("x", 0.5)]
    assert IAudioEngine.preparar_espacial(a, "nao_existe") is None


def test_nulo_registra_espacial_e_continua_contando_o_disparo():
    a = NullAudioEngine()
    a.register_tone("galho")
    a.preparar_espacial("galho")
    a.play_spatial("galho", 0.7, -0.4, 0.5)
    a.play_spatial("galho", 0.2)  # chamada antiga, sem abafar
    assert a._espaciais == {"galho"}
    assert a._spatial_played == [("galho", 0.7, -0.4, 0.5), ("galho", 0.2, 0.0, 0.0)]
    assert a._one_shots_played == [("galho", 0.7), ("galho", 0.2)]
    with pytest.raises(KeyError):
        a.preparar_espacial("nunca_carregado")


def test_banco_prepara_os_sons_marcados_spatial(tmp_path):
    banco = tmp_path / "banco.json"
    banco.write_text(json.dumps({
        "galho": {"type": "tone", "kind": "noise", "freq": 1, "duration": 0.1, "spatial": True},
        "clique": {"type": "tone", "kind": "zap", "freq": 900, "duration": 0.05, "spatial": False},
        "tiro": {"type": "tone", "kind": "square", "freq": 440, "duration": 0.1},
    }), encoding="utf-8")
    a = NullAudioEngine()
    load_audio_bank(a, str(banco))
    assert a._espaciais == {"galho"}

    banco.write_text(json.dumps({
        "ok": {"type": "tone", "freq": 1, "duration": 1},
        "ruim": {"type": "tone", "freq": 1, "duration": 1, "spatial": "sim"},
    }), encoding="utf-8")
    b = NullAudioEngine()
    with pytest.raises(AudioBankDefinitionError):
        load_audio_bank(b, str(banco))
    assert b._registered_tones == {} and b._espaciais == set()  # valida tudo antes


# --------------------------------------------------------------------- o filtro (so numpy)


def _pygame_backend():
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame = pytest.importorskip("pygame")
    from ouroboros.adapters.pygame_backend import pygame_audio_engine as modulo

    return pygame, modulo


def _um_polo(x, k):
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc += k * (v - acc)
        y[i] = acc
    return y


def test_passa_baixa_e_o_filtro_de_um_polo_duas_vezes():
    """O nucleo FIR reproduz o laco amostra a amostra (o `_passa_baixa` do TerrorPS1) duas vezes."""
    _pygame, m = _pygame_backend()
    rng = np.random.default_rng(3)
    x = rng.uniform(-1, 1, 3000)
    taxa, corte = 22050, 700.0
    k = 1.0 - np.exp(-2 * np.pi * corte / taxa)
    esperado = _um_polo(_um_polo(x, k), k)
    obtido = m.passa_baixa(x, corte, taxa)[:len(x)]
    assert np.max(np.abs(obtido - esperado)) < 2e-3
    assert abs(k - 0.18) < 0.005  # o 700 Hz e o k=0,18 do TerrorPS1 a 22050 Hz


def test_passa_baixa_guarda_o_grave_e_corta_mais_o_agudo_quanto_menor_o_corte():
    _pygame, m = _pygame_backend()
    taxa = 44100
    t = np.arange(taxa // 2) / taxa
    grave, agudo = np.sin(2 * np.pi * 100 * t), np.sin(2 * np.pi * 8000 * t)
    meio = slice(2000, len(t) - 2000)
    ganhos = []
    for corte in (4000.0, 1600.0, 700.0):
        assert np.std(m.passa_baixa(grave, corte, taxa)[meio]) == pytest.approx(np.std(grave[meio]), rel=0.03)
        ganhos.append(np.std(m.passa_baixa(agudo, corte, taxa)[meio]) / np.std(agudo[meio]))
    assert ganhos[0] > ganhos[1] > ganhos[2]
    assert ganhos[2] < 0.01
    estereo = np.stack([grave, agudo], axis=1)
    assert m.passa_baixa(estereo, 700.0, taxa).shape[1] == 2


def test_atrasar_orelha_atrasa_so_um_canal_sem_cortar_a_cauda():
    _pygame, m = _pygame_backend()
    x = np.arange(20, dtype=np.int16).reshape(10, 2) + 1
    y = m.atrasar_orelha(x, 3, 0)
    assert y.shape == (13, 2) and y.dtype == np.int16
    assert np.array_equal(y[:3, 0], [0, 0, 0]) and np.array_equal(y[3:, 0], x[:, 0])
    assert np.array_equal(y[:10, 1], x[:, 1]) and np.array_equal(y[10:, 1], [0, 0, 0])


# --------------------------------------------------------------------- o backend pygame


@pytest.fixture
def audio():
    pygame, m = _pygame_backend()
    try:
        a = m.PygameAudioEngine()
    except pygame.error:
        pytest.skip("sem mixer neste ambiente")
    a.register_tone("galho", "noise", 440.0, 0.2)
    yield a
    pygame.mixer.stop()


def test_preparar_espacial_monta_a_tabela_de_variantes(audio):
    import pygame

    audio.preparar_espacial("galho")
    tabela = audio._espaciais["galho"]
    taxa, _fmt, canais = pygame.mixer.get_init()
    degraus = audio._degraus if canais >= 2 else 0
    assert len(tabela) == len(audio._cortes_abafar) + 1
    assert all(len(linha) == 2 * degraus + 1 for linha in tabela)
    assert tabela[0][degraus] is audio._sounds["galho"]  # o limpo do centro e o proprio som
    if degraus == 0:
        pytest.skip("mixer mono: sem atraso entre as orelhas")

    original = pygame.sndarray.array(tabela[0][degraus])
    atraso = round(0.00065 * taxa)
    direita = pygame.sndarray.array(tabela[0][-1])  # som todo a direita: a esquerda ouve depois
    assert len(direita) == len(original) + atraso
    assert np.array_equal(direita[atraso:, 0], original[:, 0])
    assert np.array_equal(direita[:len(original), 1], original[:, 1])
    esquerda = pygame.sndarray.array(tabela[0][0])
    assert np.array_equal(esquerda[atraso:, 1], original[:, 1])

    def agudo(som):
        a = pygame.sndarray.array(som).astype(np.float64)[:, 0]
        espectro = np.abs(np.fft.rfft(a)) ** 2
        f = np.fft.rfftfreq(len(a), 1.0 / taxa)
        return espectro[f > 3000].sum() / espectro.sum()

    fracoes = [agudo(tabela[n][degraus]) for n in range(len(tabela))]
    assert fracoes == sorted(fracoes, reverse=True) and fracoes[-1] < 0.05


def test_play_spatial_escolhe_o_nivel_e_o_lado(audio, monkeypatch):
    audio.preparar_espacial("galho")
    tabela = audio._espaciais["galho"]
    d = (len(tabela[0]) - 1) // 2
    tocados = []

    class Canal:
        def play(self, som):
            tocados.append(som)

        def set_volume(self, *v):
            pass

    monkeypatch.setattr(audio, "_canal_livre", lambda: Canal())
    audio.play_spatial("galho", 1.0, pan=0.0, abafar=0.0)
    audio.play_spatial("galho", 1.0, pan=1.0, abafar=1.0)
    audio.play_spatial("galho", 1.0, pan=-0.9, abafar=0.4)
    audio.play_spatial("galho", 1.0, pan=0.1, abafar=0.1)  # perto do centro e do limpo
    audio.play_spatial("galho", 1.0, pan=-5.0, abafar=7.0)  # fora do intervalo: limitado
    assert tocados[0] is tabela[0][d]
    assert tocados[1] is tabela[-1][2 * d]
    assert tocados[2] is tabela[1][0]
    assert tocados[3] is tabela[0][d]
    assert tocados[4] is tabela[-1][0]


def test_recarregar_o_som_refaz_as_variantes(audio):
    audio.preparar_espacial("galho")
    antes = audio._espaciais["galho"]
    audio.register_tone("galho", "square", 220.0, 0.1)
    assert audio._espaciais["galho"] is not antes
    assert audio._espaciais["galho"][0][(len(antes[0]) - 1) // 2] is audio._sounds["galho"]
    with pytest.raises(KeyError):
        audio.preparar_espacial("nunca_carregado")


def test_som_nao_preparado_toca_so_com_o_pan(audio):
    audio.play_spatial("galho", 0.5, pan=0.8, abafar=1.0)
    assert any(c.get_busy() for c in audio._canais)
    audio.play_spatial("nao_carregado", 0.5)  # sem som: nao toca, nao explode


def test_tocar_nao_aloca(audio):
    """Escolher a variante e tocar num canal guardado: nem array, nem objeto `Channel` novo."""
    import pygame

    audio.preparar_espacial("galho")

    def espacial():
        audio.play_spatial("galho", 0.7, 0.6, 0.5)
        pygame.mixer.stop()  # sempre ha canal livre: mede o caminho que toca de verdade

    def one_shot():
        audio.play_one_shot("galho", 0.7)
        pygame.mixer.stop()

    def sem_canal():
        audio.play_spatial("galho", 0.7, -0.6, 1.0)

    sem_alocar(espacial)
    sem_alocar(one_shot)
    audio.register_tone("longo", "square", 220.0, 5.0)
    for _ in range(len(audio._canais)):  # enche todos os canais (5 s cada: nao acabam no teste)
        audio.play_one_shot("longo", 0.0)
    assert audio._canal_livre() is None
    sem_alocar(sem_canal)
