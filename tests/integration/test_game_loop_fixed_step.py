# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Passo fixo no GameLoop (`fixed_dt`, `FixedStep`): acumulador, tetos contra a espiral,
`alpha` para interpolar, `poll()` por passo -- e o padrao (sem passo fixo) igual a antes."""
from __future__ import annotations

import gc
import json

import pytest

import ouroboros.bootstrap.game_loop as game_loop_module
from ouroboros.bootstrap.engine_config import EngineConfig
from ouroboros.bootstrap.game_loop import (
    MAX_ACCUMULATED_SECONDS,
    MAX_DELTA_TIME_SECONDS,
    FixedStep,
    GameLoop,
)
from ouroboros.bootstrap.replay import ReplayInputProvider, ReplayRecorder
from ouroboros.bootstrap.scene import IScene
from ouroboros.interfaces.null.null_input_provider import NullInputProvider
from ouroboros.testing import sem_alocar

DT = 1 / 60


class _Cena(IScene):
    def __init__(self, inp=None) -> None:
        self.inp = inp
        self.dts = []
        self.apertos = []
        self.desenhos = 0

    def update(self, world, delta_time: float) -> None:
        self.dts.append(delta_time)
        if self.inp is not None:
            self.apertos.append(self.inp.is_action_pressed("pular"))

    def render(self, world, renderer) -> None:
        self.desenhos += 1


# --------------------------------------------------------------------- FixedStep


def test_fixed_step_acumula_e_devolve_os_passos_que_cabem():
    f = FixedStep(DT)
    assert f.advance(DT * 0.5) == 0
    assert f.alpha == pytest.approx(0.5)
    assert f.advance(DT * 0.75) == 1          # 1,25 passo -> 1, sobra 0,25
    assert f.alpha == pytest.approx(0.25)
    assert f.advance(DT * 2.0) == 2
    assert f.accumulated_seconds == pytest.approx(DT * 0.25)
    assert f.steps_last_frame == 2


def test_fixed_step_nao_perde_passo_por_arredondamento():
    f = FixedStep(DT)
    assert sum(f.advance(DT) for _ in range(6000)) == 6000
    g = FixedStep(1 / 120)
    assert sum(g.advance(1 / 60) for _ in range(600)) == 1200


def test_fixed_step_tempo_negativo_ou_zero_nao_anda():
    f = FixedStep(DT)
    assert f.advance(0.0) == 0 and f.advance(-1.0) == 0 and f.accumulated_seconds == 0.0


def test_fixed_step_teto_do_acumulador_descarta_o_pico():
    f = FixedStep(DT, max_steps_per_frame=1000)
    passos = f.advance(5.0)                   # janela arrastada por 5 s
    assert passos == int((MAX_ACCUMULATED_SECONDS + 1e-9) // DT)
    assert f.dropped_seconds == pytest.approx(5.0 - MAX_ACCUMULATED_SECONDS)
    assert f.accumulated_seconds < DT


def test_fixed_step_teto_de_passos_por_quadro_guarda_o_resto_ate_o_teto():
    f = FixedStep(DT, max_steps_per_frame=4)
    assert f.advance(0.2) == 4                # 12 passos de tempo, so 4 agora
    assert f.accumulated_seconds == pytest.approx(0.2 - 4 * DT)
    assert f.alpha == 1.0                     # ainda atrasado: desenhe o estado mais novo
    assert f.advance(0.0) == 4                # o resto sai nos quadros seguintes
    # maquina que nunca alcanca: o acumulador para no teto e os passos ficam no teto
    for _ in range(50):
        assert f.advance(0.2) == 4
        assert f.accumulated_seconds <= MAX_ACCUMULATED_SECONDS


def test_fixed_step_teto_padrao_e_o_mesmo_decimo_de_segundo_do_passo_variavel():
    assert FixedStep(1 / 60).max_steps_per_frame == 6
    assert FixedStep(1 / 120).max_steps_per_frame == 12
    assert FixedStep(0.1).max_steps_per_frame == 1
    assert FixedStep(0.25).max_steps_per_frame == 1
    assert FixedStep(1 / 60).max_steps_per_frame * (1 / 60) == pytest.approx(MAX_DELTA_TIME_SECONDS)


def test_fixed_step_valida_os_parametros():
    with pytest.raises(ValueError):
        FixedStep(0.0)
    with pytest.raises(ValueError):
        FixedStep(-DT)
    with pytest.raises(ValueError):
        FixedStep(DT, max_accumulated_seconds=DT / 2)
    with pytest.raises(ValueError):
        FixedStep(DT, max_steps_per_frame=0)


def test_fixed_step_reset():
    f = FixedStep(DT)
    f.advance(DT * 0.5)
    f.advance(10.0)
    f.reset()
    assert f.accumulated_seconds == 0.0 and f.dropped_seconds == 0.0 and f.steps_last_frame == 0


def test_fixed_step_advance_nao_dispara_o_coletor():
    f = FixedStep(1 / 120, max_steps_per_frame=3)
    coletas = []

    def sonda(fase, info):
        if fase == "start":
            coletas.append(info)

    gc.collect()
    gc.callbacks.append(sonda)
    try:
        for i in range(50000):
            f.advance(0.004 + (i % 13) * 0.003)
            f.alpha
    finally:
        gc.callbacks.remove(sonda)
    assert coletas == []


# --------------------------------------------------------------------- GameLoop


def test_padrao_continua_sem_passo_fixo(world, null_renderer, null_audio_engine):
    loop = GameLoop(world, null_renderer, NullInputProvider(), null_audio_engine)
    assert loop.fixed_step is None and loop.alpha == 1.0
    with pytest.raises(RuntimeError):
        loop.tick_fixed(DT)


def test_tick_fixed_roda_os_passos_e_desenha_uma_vez(world, null_renderer, null_audio_engine):
    loop = GameLoop(world, null_renderer, NullInputProvider(), null_audio_engine, fixed_dt=DT)
    cena = _Cena()
    loop.reset_scenes(cena)
    assert loop.tick_fixed(DT * 0.5) == 0     # tela mais rapida que o passo: so desenha
    assert cena.dts == [] and cena.desenhos == 1
    assert loop.alpha == pytest.approx(0.5)
    assert loop.tick_fixed(DT * 2.5) == 3     # 0,5 + 2,5 = 3 passos
    assert cena.dts == [DT, DT, DT] and cena.desenhos == 2
    assert loop.alpha == pytest.approx(0.0, abs=1e-9)


def test_poll_por_passo_aperto_vale_em_um_passo_so(world, null_renderer, null_audio_engine):
    inp = NullInputProvider()
    loop = GameLoop(world, null_renderer, inp, null_audio_engine, fixed_dt=1 / 120)
    cena = _Cena(inp)
    loop.reset_scenes(cena)
    inp.set_action_held("pular", True)
    assert loop.tick_fixed(1 / 60) == 2       # dois passos no mesmo quadro
    assert cena.apertos == [True, False]      # "apertou" no primeiro, segurando no segundo


def test_quadro_sem_passo_nao_perde_o_aperto(world, null_renderer, null_audio_engine):
    inp = NullInputProvider()
    loop = GameLoop(world, null_renderer, inp, null_audio_engine, fixed_dt=DT)
    cena = _Cena(inp)
    loop.reset_scenes(cena)
    inp.set_action_held("pular", True)
    assert loop.tick_fixed(DT * 0.4) == 0     # sem passo, sem poll: o aperto espera
    assert loop.tick_fixed(DT * 0.4) == 0
    assert loop.tick_fixed(DT * 0.4) == 1
    assert cena.apertos == [True]


def test_stop_dentro_de_um_passo_interrompe_o_quadro(world, null_renderer, null_audio_engine, monkeypatch):
    inp = NullInputProvider()
    loop = GameLoop(world, null_renderer, inp, null_audio_engine, target_fps=0, fixed_dt=DT,
                    max_steps_per_frame=10)

    class _Para(_Cena):
        def update(self, world, delta_time):
            super().update(world, delta_time)
            if len(self.dts) == 2:
                loop.stop()

    cena = _Para()
    loop.reset_scenes(cena)
    tempos = iter([0.0, 0.1, 0.1, 0.2, 0.2])
    monkeypatch.setattr(game_loop_module.time, "perf_counter", lambda: next(tempos))
    loop.run()
    assert cena.dts == [DT, DT] and cena.desenhos == 1


def test_run_com_passo_fixo_usa_o_tempo_real_inteiro_com_os_tetos(world, null_renderer, null_audio_engine,
                                                                    monkeypatch):
    inp = NullInputProvider()
    loop = GameLoop(world, null_renderer, inp, null_audio_engine, target_fps=0, fixed_dt=DT)
    cena = _Cena()
    loop.reset_scenes(cena)
    # 3 quadros: 1 passo, um pico de 50 s (teto: 6 passos, acumulador em 0,25 s), 0 s (mais 6)
    tempos = iter([0.0, DT, DT, 50.0 + DT, 50.0 + DT, 50.0 + DT, 50.0 + DT])
    monkeypatch.setattr(game_loop_module.time, "perf_counter", lambda: next(tempos))
    inp.wants_quit = lambda: cena.desenhos >= 3
    loop.run()
    assert len(cena.dts) == 1 + 6 + 6 and set(cena.dts) == {DT}
    assert loop.fixed_step.dropped_seconds == pytest.approx(50.0 - MAX_ACCUMULATED_SECONDS, abs=1e-6)


def test_set_fixed_step_liga_e_desliga(world, null_renderer, null_audio_engine):
    loop = GameLoop(world, null_renderer, NullInputProvider(), null_audio_engine)
    loop.set_fixed_step(1 / 120, max_steps_per_frame=3)
    assert loop.fixed_step.step_seconds == 1 / 120 and loop.fixed_step.max_steps_per_frame == 3
    loop.set_fixed_step(None)
    assert loop.fixed_step is None and loop.alpha == 1.0


def test_replay_com_passo_fixo_reproduz_em_outra_taxa_de_quadros(world, null_renderer, null_audio_engine):
    """Gravado a 144 quadros por segundo, reproduzido a 30: o mesmo numero de passos e as
    mesmas entradas em cada passo, porque o `poll` anda junto com o passo."""
    gravado = []
    inp = NullInputProvider()
    rec = ReplayRecorder(("pular",))
    rec.start(seed=1)

    class _Grava(IScene):
        def update(self, world, dt):
            rec.record(inp, dt)
            gravado.append(inp.is_action_pressed("pular"))

        def render(self, world, renderer):
            pass

    loop = GameLoop(world, null_renderer, inp, null_audio_engine, fixed_dt=DT)
    loop.reset_scenes(_Grava())
    for q in range(300):
        inp.set_action_held("pular", (q // 17) % 2 == 0)
        loop.tick_fixed(1 / 144)
    replay = rec.replay()
    assert set(replay.dts.tolist()) == {DT}

    ri = ReplayInputProvider(replay)
    tocado = []

    class _Toca(IScene):
        def update(self, world, dt):
            tocado.append(ri.is_action_pressed("pular"))

        def render(self, world, renderer):
            pass

    loop2 = GameLoop(world, null_renderer, ri, null_audio_engine, fixed_dt=DT)
    loop2.reset_scenes(_Toca())
    while len(tocado) < len(gravado):
        loop2.tick_fixed(1 / 30)
    assert tocado[:len(gravado)] == gravado


def test_tick_fixed_nao_dispara_o_coletor(world, null_renderer, null_audio_engine):
    inp = NullInputProvider()
    loop = GameLoop(world, null_renderer, inp, null_audio_engine, fixed_dt=1 / 120)

    class _Vazia(IScene):
        def update(self, world, dt):
            pass

        def render(self, world, renderer):
            pass

    loop.reset_scenes(_Vazia())
    coletas = []

    def sonda(fase, info):
        if fase == "start":
            coletas.append(info)

    gc.collect()
    gc.callbacks.append(sonda)
    try:
        for i in range(20000):
            loop.tick_fixed(0.004 + (i % 7) * 0.004)
            loop.alpha
    finally:
        gc.callbacks.remove(sonda)
    assert coletas == []


# --------------------------------------------------------------------- EngineConfig


def _config(tmp_path, **extra):
    dados = {"window_width": 64, "window_height": 48, "window_title": "t", "entity_capacity": 8,
             "difficulty_path": "d.json", "input_bindings_path": "i.json", **extra}
    caminho = tmp_path / "config.json"
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    return EngineConfig.from_json(str(caminho))


def test_engine_config_fixed_dt(tmp_path):
    assert _config(tmp_path).fixed_dt is None
    assert _config(tmp_path, fixed_dt=None).fixed_dt is None
    assert _config(tmp_path, fixed_dt=0.0083333).fixed_dt == pytest.approx(1 / 120, rel=1e-3)
    with pytest.raises(ValueError):
        _config(tmp_path, fixed_dt=0)
    with pytest.raises(ValueError):
        _config(tmp_path, fixed_dt=-0.01)


def test_fixed_step_e_tick_fixed_nao_alocam(world, null_renderer, null_audio_engine):
    """O mesmo caminho dos dois testes acima, medido pelo `tracemalloc` (`sem_alocar`): nem o
    objeto pequeno que nunca chega ao coletor."""
    f = FixedStep(1 / 120, max_steps_per_frame=3)
    sem_alocar(lambda: (f.advance(0.007), f.alpha))

    loop = GameLoop(world, null_renderer, NullInputProvider(), null_audio_engine, fixed_dt=1 / 120)

    class _Vazia(IScene):
        def update(self, world, dt):
            pass

        def render(self, world, renderer):
            pass

    loop.reset_scenes(_Vazia())
    sem_alocar(lambda: loop.tick_fixed(0.012))
