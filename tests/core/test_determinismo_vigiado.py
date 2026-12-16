# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Determinismo vigiado: `forbid_nondeterminism` e a marca `deterministico` do plugin."""
from __future__ import annotations

import random
import time

import numpy as np
import pytest

from ouroboros.core.memory.memory_manager import MemoryManager
from ouroboros.core.systems.base_system import ISystem
from ouroboros.core.world import World
from ouroboros.testing import NondeterminismError, forbid_nondeterminism


class _Chama(ISystem):
    def __init__(self, f):
        self.f = f

    def update(self, world, dt):
        self.f()


def _mundo(f):
    w = World(MemoryManager(entity_capacity=8))
    w.register_system(_Chama(f))
    return w


@pytest.mark.parametrize("chamada", [
    lambda: time.time(),
    lambda: time.perf_counter(),
    lambda: time.monotonic(),
    lambda: random.random(),  # noqa: TID251 -- de proposito: e o que o guarda pega
    lambda: random.choice([1, 2]),  # noqa: TID251
    lambda: np.random.rand(),  # noqa: NPY002
    lambda: np.random.randint(3),  # noqa: NPY002
    lambda: np.random.default_rng(),
])
def test_proibe_relogio_e_sorteio_global(chamada):
    with forbid_nondeterminism():
        with pytest.raises(NondeterminismError):
            chamada()
    chamada()  # restaurado na saida


def test_geradores_com_semente_passam():
    r = random.Random(3)
    g = np.random.default_rng(3)
    with forbid_nondeterminism():
        r.random()
        g.normal()
        np.random.default_rng(5).integers(10)


def test_perfil_do_world_continua_medindo():
    w = _mundo(lambda: None)
    w.enable_profiling()
    with forbid_nondeterminism():
        w.step(1 / 60)
    assert w.profiler.frame_count == 1


@pytest.mark.deterministico
def test_marca_vigia_so_o_world_step():
    time.perf_counter()  # o teste em si pode usar o relogio
    _mundo(lambda: None).step(1 / 60)
    with pytest.raises(NondeterminismError, match="time.perf_counter"):
        _mundo(lambda: time.perf_counter()).step(1 / 60)
    time.perf_counter()


def test_sem_a_marca_nada_muda():
    _mundo(lambda: time.perf_counter()).step(1 / 60)
