# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Plugin de pytest da engine. Ligue no `conftest.py` da raiz do jogo:

    pytest_plugins = ["ouroboros.testing.pytest_plugin"]

Marca `deterministico`: num teste marcado, cada `World.step` roda dentro de
`forbid_nondeterminism()`. Um sistema que leia o relogio ou o sorteio global faz o teste
falhar com `NondeterminismError`, apontando a linha; o resto do teste (montar o mundo,
medir, comparar) fica livre.

    @pytest.mark.deterministico
    def test_uma_partida_inteira():
        mundo = montar_mundo(semente=7)
        for _ in range(600):
            mundo.step(1 / 60)
"""
from __future__ import annotations

import pytest

from ouroboros.core.world import World
from ouroboros.testing import forbid_nondeterminism


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "markers",
        "deterministico: World.step proibe relogio e sorteio global (ouroboros.testing)",
    )


@pytest.fixture(autouse=True)
def _ouroboros_passo_vigiado(request, monkeypatch):
    if request.node.get_closest_marker("deterministico") is None:
        yield
        return
    original = World.step

    def step_vigiado(self, delta_time):
        with forbid_nondeterminism():
            return original(self, delta_time)

    monkeypatch.setattr(World, "step", step_vigiado)
    yield
