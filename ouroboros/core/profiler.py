# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Quanto cada sistema custou nos ultimos quadros.

`World.enable_profiling()` liga: cada `world.step` mede cada `ISystem` com `perf_counter_ns`
e guarda num array fixo de `frames` colunas (um anel: o quadro N vai na coluna N % frames).
Medir nao cria objeto rastreado pelo coletor (inteiros e escrita em array NumPy), entao o
perfil pode ficar ligado no modo de desenvolvedor sem mudar o que mede.

`stats()` resume (media e pior, em ms) e aloca: chame poucas vezes por segundo, como o
`ProfileOverlay` do bootstrap faz, nunca de dentro de um sistema.
"""
from __future__ import annotations

from typing import List, NamedTuple, Sequence

import numpy as np

FRAME_BUDGET_MS = 1000.0 / 60.0
"""O quadro de 60 qps: a referencia das barras do painel."""


class SystemStat(NamedTuple):
    name: str
    mean_ms: float
    worst_ms: float


class SystemProfiler:
    """Tempos por sistema dos ultimos `frames` quadros. Quem escreve e o `World`."""

    def __init__(self, system_names: Sequence[str], frames: int = 120) -> None:
        self.frames = max(1, int(frames))
        self._names: List[str] = list(system_names)
        self.samples_ns = np.zeros((len(self._names), self.frames), dtype=np.int64)
        self.frame_ns = np.zeros(self.frames, dtype=np.int64)
        self.frame_count = 0

    @property
    def names(self) -> tuple:
        return tuple(self._names)

    def add_system(self, name: str) -> None:
        """Um sistema registrado com o perfil ja ligado (composicao: aloca)."""
        self._names.append(name)
        self.samples_ns = np.vstack([self.samples_ns, np.zeros((1, self.frames), dtype=np.int64)])

    def reset(self) -> None:
        self.samples_ns[...] = 0
        self.frame_ns[...] = 0
        self.frame_count = 0

    def _filled(self) -> int:
        return min(self.frame_count, self.frames)

    def stats(self) -> List[SystemStat]:
        """Media e pior de cada sistema nos quadros guardados, na ordem de execucao."""
        n = self._filled()
        if n == 0:
            return [SystemStat(nome, 0.0, 0.0) for nome in self._names]
        dados = self.samples_ns[:, :n] if self.frame_count < self.frames else self.samples_ns
        media = dados.mean(axis=1) / 1e6
        pior = dados.max(axis=1) / 1e6
        return [SystemStat(nome, float(media[k]), float(pior[k])) for k, nome in enumerate(self._names)]

    def total(self) -> SystemStat:
        """O `world.step` inteiro (sistemas + flush)."""
        n = self._filled()
        if n == 0:
            return SystemStat("total", 0.0, 0.0)
        dados = self.frame_ns[:n] if self.frame_count < self.frames else self.frame_ns
        return SystemStat("total", float(dados.mean() / 1e6), float(dados.max() / 1e6))
