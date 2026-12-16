# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Perfil por sistema: `World.enable_profiling` e o `ProfileOverlay`."""
from __future__ import annotations

import gc
import time

import numpy as np

from ouroboros.bootstrap.profile_overlay import ProfileOverlay
from ouroboros.core.memory.memory_manager import MemoryManager
from ouroboros.core.profiler import FRAME_BUDGET_MS
from ouroboros.core.systems.base_system import ISystem
from ouroboros.core.world import World
from ouroboros.interfaces.null.null_renderer import NullRenderer


class _Rapido(ISystem):
    def update(self, world, dt):
        world.get_pool("p").active_view()["x"] += dt


class _Lento(ISystem):
    def update(self, world, dt):
        fim = time.perf_counter_ns() + 2_000_000  # 2 ms
        while time.perf_counter_ns() < fim:
            pass


def _mundo():
    mm = MemoryManager(entity_capacity=64)
    mm.create_pool("p", np.dtype([("x", np.float64)]))
    w = World(mm)
    w.register_archetype("a", ("p",))
    for _ in range(10):
        w.create_entity("a")
    w.register_system(_Rapido())
    return w


def test_desligado_por_padrao_e_mede_cada_sistema():
    w = _mundo()
    assert w.profiler is None
    perfil = w.enable_profiling(frames=8)
    w.register_system(_Lento())  # registrado depois de ligar tambem entra
    for _ in range(5):
        w.step(1 / 60)
    assert perfil.names == ("_Rapido", "_Lento") and perfil.frame_count == 5
    rapido, lento = perfil.stats()
    assert lento.mean_ms >= 1.9 and lento.worst_ms >= lento.mean_ms
    assert rapido.mean_ms < lento.mean_ms
    total = perfil.total()
    assert total.mean_ms >= lento.mean_ms
    for _ in range(20):  # da a volta no anel
        w.step(1 / 60)
    assert perfil.frame_count == 25 and len(perfil.stats()) == 2
    w.disable_profiling()
    w.step(1 / 60)
    assert w.profiler is None and perfil.frame_count == 25


def test_medir_nao_dispara_o_coletor():
    w = _mundo()
    w.enable_profiling()
    for _ in range(10):
        w.step(1 / 60)
    coletas = []

    def contar(fase, info):
        if fase == "start":
            coletas.append(info["generation"])

    gc.collect()
    gc.callbacks.append(contar)
    try:
        for _ in range(5000):
            w.step(1 / 60)
    finally:
        gc.callbacks.remove(contar)
    assert coletas == []


class _Gravador(NullRenderer):
    def __init__(self):
        super().__init__()
        self.textos = []
        self.retangulos = []

    def draw_text(self, x, y, text, size, rgba, anchor="topleft", font_id=None):
        self.textos.append(text)

    def draw_ui_rect(self, x, y, w, h, rgba):
        self.retangulos.append((w, rgba))


def test_painel_escondido_e_atualiza_poucas_vezes_por_segundo():
    w = _mundo()
    w.register_system(_Lento())
    perfil = w.enable_profiling()
    painel = ProfileOverlay(perfil, refresh_hz=4, width=200)
    r = _Gravador()
    painel.update(1 / 60)
    painel.draw(r)
    assert r.textos == []  # comeca escondido
    painel.toggle()
    w.step(1 / 60)
    painel.update(1 / 60)
    painel.draw(r)
    assert len(r.textos) == 3 and r.textos[0].startswith("total")
    linhas = painel.lines
    for _ in range(10):  # 10/60 s < 1/4 s: nao refaz
        w.step(1 / 60)
        painel.update(1 / 60)
    assert painel.lines is linhas
    for _ in range(10):
        painel.update(1 / 60)
    assert painel.lines is not linhas
    # a barra da media do sistema lento ocupa media/16,6 da largura util (o tempo medido, nao
    # os 2 ms pedidos: com a maquina carregada o laco de espera passa do alvo)
    r.retangulos.clear()
    painel.draw(r)
    larguras = [wd for wd, _ in r.retangulos[1:]]
    util = 200 - 16
    assert max(larguras) <= util
    media_lento = painel.lines[-1][1]
    assert any(abs(wd - min(media_lento * util / FRAME_BUDGET_MS, util)) < 0.5 for wd in larguras)
