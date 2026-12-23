# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Ferramentas de teste para os jogos da engine (sem pygame).

`forbid_nondeterminism()` troca, enquanto dura, o relogio (`time.time`, `perf_counter`,
`monotonic`...) e o sorteio global (`random.random`, `numpy.random.rand`...) por funcoes que
levantam `NondeterminismError`. `numpy.random.default_rng()` sem semente tambem levanta; com
semente, passa. Um `random.Random(semente)` ou um `Generator` criado antes continuam valendo:
o que se proibe e o estado global, que um replay nao consegue reproduzir.

Com o plugin de pytest (`pytest_plugins = ["ouroboros.testing.pytest_plugin"]` no
`conftest.py` da raiz), um teste marcado `@pytest.mark.deterministico` roda cada
`World.step` dentro do guarda: o teste em si pode usar relogio, os sistemas nao.

Limite: a troca e no atributo do modulo. Codigo que fez `from time import perf_counter`
antes guardou a funcao original e passa (o perfil do `World` faz isso de proposito).

`assert_no_allocations(fn, n=1000)` (alias `sem_alocar`, em `allocations`): o Zero-GC medido
pelo `tracemalloc` (pico, saldo e coletas do `gc` em `n` chamadas), com as linhas que alocaram
na mensagem de erro.
"""
from __future__ import annotations

import random
import time
from contextlib import contextmanager
from typing import Iterator, List, Tuple

import numpy as np

from ouroboros.testing.allocations import (
    AllocationError,
    AllocationReport,
    assert_no_allocations,
    measure_allocations,
    sem_alocar,
)

__all__ = [
    "AllocationError",
    "AllocationReport",
    "NondeterminismError",
    "assert_no_allocations",
    "forbid_nondeterminism",
    "measure_allocations",
    "sem_alocar",
]


class NondeterminismError(AssertionError):
    """Um sistema leu o relogio ou o sorteio global durante um passo vigiado."""


_RELOGIO = ("time", "time_ns", "perf_counter", "perf_counter_ns", "monotonic", "monotonic_ns",
            "process_time", "process_time_ns")
_RANDOM = ("random", "randint", "randrange", "choice", "choices", "shuffle", "sample", "uniform",
           "triangular", "gauss", "normalvariate", "lognormvariate", "expovariate", "betavariate",
           "gammavariate", "vonmisesvariate", "paretovariate", "weibullvariate", "getrandbits",
           "randbytes", "seed")
_NUMPY = ("rand", "randn", "randint", "random", "random_sample", "ranf", "sample", "choice", "shuffle",
          "permutation", "uniform", "normal", "standard_normal", "exponential", "poisson", "binomial",
          "integers", "bytes", "seed")


def _proibida(nome: str, motivo: str):
    def proibida(*_args, **_kwargs):
        raise NondeterminismError(f"{nome}() num passo vigiado: {motivo}")
    proibida.__name__ = nome.rsplit(".", 1)[-1]
    return proibida


@contextmanager
def forbid_nondeterminism() -> Iterator[None]:
    """Proibe relogio e sorteio global ate sair do bloco (e restaura tudo na saida)."""
    trocas: List[Tuple[object, str, object]] = []

    def trocar(modulo, nome: str, nova) -> None:
        if hasattr(modulo, nome):
            trocas.append((modulo, nome, getattr(modulo, nome)))
            setattr(modulo, nome, nova)

    for nome in _RELOGIO:
        trocar(time, nome, _proibida(f"time.{nome}", "use o dt recebido em update(), nao o relogio"))
    for nome in _RANDOM:
        trocar(random, nome, _proibida(f"random.{nome}", "use um random.Random(semente) da partida"))
    for nome in _NUMPY:
        trocar(np.random, nome, _proibida(f"numpy.random.{nome}",
                                          "use um numpy.random.default_rng(semente) da partida"))
    default_rng = np.random.default_rng

    def default_rng_com_semente(seed=None, *args, **kwargs):
        if seed is None:
            raise NondeterminismError("numpy.random.default_rng() sem semente num passo vigiado")
        return default_rng(seed, *args, **kwargs)

    trocar(np.random, "default_rng", default_rng_com_semente)
    try:
        yield
    finally:
        for modulo, nome, original in reversed(trocas):
            setattr(modulo, nome, original)
