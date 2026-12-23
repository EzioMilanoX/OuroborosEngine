# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Nao alocar, medido de verdade: `assert_no_allocations(fn, n=1000)` (alias `sem_alocar`).

O `gc.callbacks` sozinho so ve o que passa do limiar do coletor: objetos pequenos criados e
soltos a cada quadro (um escalar numpy, um `enumerate`, uma fatia de array) nunca disparam
uma coleta e passam. Aqui a medida e a do `tracemalloc`, que ve toda alocacao do Python:

* chama `fn` `warmup` vezes antes de medir (cache preguicoso, primeiro quadro); a ultima
  ja com o `tracemalloc` ligado, para o estado que `fn` substitui a cada chamada ser medido
  dos dois lados;
* roda `fn` `n` vezes (duas rodadas, fica a menor: efeito de uma vez so nao conta) e mede
  o **pico** acima do comeco (a maior alocacao temporaria de uma
  chamada, mesmo que solta antes de voltar), o **saldo** (o que ficou alocado no fim: lista
  que cresce, cache que enche) e as **coletas** do `gc` (por `gc.callbacks`);
* desconta o custo da propria medida rodando o mesmo laco com uma funcao vazia antes.

Passou do limite, levanta `AllocationError` dizendo onde: as linhas que alocaram numa chamada
(por `sys.monitoring`, Python 3.12+) e o topo do `tracemalloc.Snapshot` para o saldo.

    from ouroboros.testing import assert_no_allocations

    def test_colisao_nao_aloca():
        assert_no_allocations(lambda: sistema.update(world, 1 / 60))

Limites: pico `DEFAULT_MAX_PEAK_BYTES` (0 no Python 3.14+: nenhuma alocacao temporaria; 512 B
antes dele, porque o interpretador do 3.12 aloca objetos proprios por chamada -- o iterador do
`for`, um int acima de 256, o quadro da funcao -- que o 3.14 reaproveita; o CI roda no 3.12), saldo ate 256 bytes (ruido de cache interno
do numpy/Python na primeira medida; um objeto vazado por chamada em 1000 chamadas passa de
16 KB) e nenhuma coleta. Pico 0 e o Python puro: uma ufunc do numpy, mesmo com `out=`, cria
~100-200 B de argumentos por chamada (varia com a versao), e uma fatia cria o objeto da view.
Caminho assim passa um `max_peak_bytes` folgado (1 KB) com um comentario dizendo por que: o
limite ainda pega o array temporario de verdade (1000 floats sao 8 KB). `measure_allocations` so mede, sem
afirmar nada (para imprimir num benchmark, por exemplo).

Nao e reentrante: o `tracemalloc` e o `sys.monitoring` sao do processo inteiro. Se o
`tracemalloc` ja estiver ligado (`-X tracemalloc`), ele continua ligado no fim.
"""
from __future__ import annotations

import gc
import itertools
import linecache
import os
import sys
import tracemalloc
from dataclasses import dataclass
from typing import Callable, Dict, List, Tuple

__all__ = [
    "AllocationError",
    "AllocationReport",
    "assert_no_allocations",
    "measure_allocations",
    "sem_alocar",
]

DEFAULT_CALLS = 1000
# Folga do interpretador no pico: 0 no 3.14+, 512 B antes (iterador, int, quadro de funcao que o
# 3.12 aloca e solta por chamada). Um temporario de verdade passa disso: 1000 floats sao 8 KB.
DEFAULT_MAX_PEAK_BYTES = 0 if sys.version_info >= (3, 14) else 512
DEFAULT_MAX_NET_BYTES = 256


class AllocationError(AssertionError):
    """`fn` alocou (ou disparou o coletor) num caminho que deveria ser Zero-GC."""


@dataclass(frozen=True)
class AllocationReport:
    """O que `n` chamadas de uma funcao alocaram, ja descontado o custo da medida."""

    calls: int
    peak_bytes: int
    """A maior alocacao acima do comeco em algum momento das `n` chamadas (temporaria ou nao)."""
    net_bytes: int
    """O que ficou alocado depois das `n` chamadas (pode ser negativo: `fn` soltou memoria)."""
    collections: int
    """Coletas do `gc` que comecaram durante as `n` chamadas."""

    def __str__(self) -> str:
        return (f"{self.calls} chamadas: pico {self.peak_bytes} B, saldo {self.net_bytes} B, "
                f"{self.collections} coleta(s) do gc")


def _vazia() -> None:
    return None


def _laco(fn: Callable[[], object], n: int) -> Tuple[int, int, int]:
    """(saldo, pico, coletas) de `n` chamadas de `fn`, com o `tracemalloc` ja ligado. O laco
    nao cria objeto por volta (`itertools.repeat`, sem int de contador)."""
    get = tracemalloc.get_traced_memory
    reset = tracemalloc.reset_peak
    coletas = [0]

    def sonda(fase, _info) -> None:
        if fase == "start":
            coletas[0] += 1

    voltas = itertools.repeat(None, n)
    gc.callbacks.append(sonda)
    try:
        inicio = get()[0]
        reset()
        for _ in voltas:
            fn()
        fim, pico = get()
    finally:
        gc.callbacks.remove(sonda)
    return fim - inicio, pico - inicio, coletas[0]


def measure_allocations(fn: Callable[[], object], n: int = DEFAULT_CALLS, *, warmup: int = 1) -> AllocationReport:
    """Mede `n` chamadas de `fn` (sem argumentos; use um `lambda` ou `functools.partial`)."""
    if n < 1:
        raise ValueError(f"measure_allocations: n deve ser >= 1, nao {n!r}")
    aquecer = max(0, int(warmup))
    for _ in range(aquecer - 1):
        fn()
    gc.collect()
    ja_ligado = tracemalloc.is_tracing()
    if not ja_ligado:
        tracemalloc.start(1)
    try:
        if aquecer:
            fn()  # a ultima ja medida: o estado que fn troca a cada chamada fica dos dois lados
        saldo0, pico0, _ = _laco(_vazia, n)
        saldo, pico, coletas = _laco(fn, n)
        if aquecer:
            # duas rodadas, fica a menor: o que acontece uma vez so (a lista livre de floats do
            # Python enchendo, um dicionario interno crescendo) nao e alocacao por chamada.
            # Com warmup=0 vale a primeira rodada inteira, primeira chamada incluida.
            saldo2, pico2, coletas2 = _laco(fn, n)
            saldo, pico, coletas = min(saldo, saldo2), min(pico, pico2), min(coletas, coletas2)
    finally:
        if not ja_ligado:
            tracemalloc.stop()
    return AllocationReport(calls=n, peak_bytes=max(0, pico - pico0), net_bytes=saldo - saldo0,
                            collections=coletas)


def assert_no_allocations(
    fn: Callable[[], object],
    n: int = DEFAULT_CALLS,
    *,
    warmup: int = 1,
    max_peak_bytes: int = DEFAULT_MAX_PEAK_BYTES,
    max_net_bytes: int = DEFAULT_MAX_NET_BYTES,
    max_collections: int = 0,
    top: int = 8,
) -> AllocationReport:
    """Afirma que `n` chamadas de `fn` nao alocam: pico ate `max_peak_bytes`, saldo ate
    `max_net_bytes` e no maximo `max_collections` coletas. Devolve o `AllocationReport`;
    falhando, levanta `AllocationError` com as `top` linhas que alocaram."""
    rel = measure_allocations(fn, n, warmup=warmup)
    estouros = []
    if rel.peak_bytes > max_peak_bytes:
        estouros.append(f"pico {rel.peak_bytes} B acima do comeco (limite {max_peak_bytes})")
    if rel.net_bytes > max_net_bytes:
        estouros.append(f"saldo {rel.net_bytes} B depois das chamadas (limite {max_net_bytes})")
    if rel.collections > max_collections:
        estouros.append(f"{rel.collections} coleta(s) do gc (limite {max_collections})")
    if not estouros:
        return rel
    nome = getattr(fn, "__qualname__", repr(fn))
    codigo = getattr(fn, "__code__", None)
    if codigo is not None:
        nome += f" ({_curto(codigo.co_filename)}:{codigo.co_firstlineno})"
    partes = [f"{nome} alocou em {n} chamadas: " + "; ".join(estouros) + "."]
    linhas = _linhas_que_alocam(fn, top)
    if linhas:
        partes.append("Onde (bytes por linha, numa chamada):")
        partes.extend(linhas)
    elif sys.version_info < (3, 12):
        partes.append("(as linhas que alocam precisam do sys.monitoring, Python 3.12+)")
    if rel.net_bytes > max_net_bytes:
        partes.append("Saldo (topo do tracemalloc.Snapshot):")
        partes.extend(_topo_do_saldo(fn, n, top))
    raise AllocationError("\n".join(partes))


sem_alocar = assert_no_allocations
"""Alias em portugues de `assert_no_allocations` (o nome da ideia no plano da engine)."""


# --------------------------------------------------------------------- onde


def _fonte(arquivo: str, linha: int) -> str:
    return linecache.getline(arquivo, linha).strip()


def _curto(arquivo: str) -> str:
    """O caminho relativo ao diretorio atual, quando da (sem expor a pasta de quem roda)."""
    try:
        rel = os.path.relpath(arquivo)
    except ValueError:  # outro disco, no Windows
        return os.path.basename(arquivo)
    return os.path.basename(arquivo) if rel.startswith("..") else rel.replace(os.sep, "/")


def _linhas_que_alocam(fn: Callable[[], object], top: int) -> List[str]:
    """Roda `fn` uma vez com um evento por linha (`sys.monitoring`, sem criar objeto de
    quadro) e soma, a cada linha, o pico de memoria que ela causou. Lista vazia antes do
    Python 3.12 ou se outra ferramenta ja ocupa o id de profiler."""
    monitoring = getattr(sys, "monitoring", None)
    if monitoring is None:
        return []
    ferramenta = monitoring.PROFILER_ID
    try:
        monitoring.use_tool_id(ferramenta, "ouroboros.testing")
    except ValueError:
        return []
    get = tracemalloc.get_traced_memory
    reset = tracemalloc.reset_peak
    contas: Dict[Tuple[str, int], int] = {}
    estado: list = [None, 0]  # (arquivo, linha) em curso; memoria no comeco dela

    def fechar() -> None:
        pico = get()[1]
        atual = estado[0]
        if atual is not None and pico > estado[1]:
            contas[atual] = contas.get(atual, 0) + (pico - estado[1])

    def abrir(chave) -> None:
        estado[0] = chave
        reset()
        estado[1] = get()[1]

    def na_linha(code, linha) -> None:
        fechar()
        abrir((code.co_filename, linha))

    def no_fim(_code, _offset, _valor) -> None:
        fechar()
        abrir(None)

    def no_comeco(_code, _offset) -> None:
        abrir(None)

    eventos = monitoring.events
    ja_ligado = tracemalloc.is_tracing()
    if not ja_ligado:
        tracemalloc.start(1)
    try:
        monitoring.register_callback(ferramenta, eventos.LINE, na_linha)
        monitoring.register_callback(ferramenta, eventos.PY_RETURN, no_fim)
        monitoring.register_callback(ferramenta, eventos.PY_START, no_comeco)
        for _ in range(2):  # a primeira volta aquece o que o proprio monitoramento cria
            contas.clear()
            monitoring.set_events(ferramenta, eventos.LINE | eventos.PY_RETURN | eventos.PY_START)
            try:
                fn()
            finally:
                monitoring.set_events(ferramenta, 0)
    finally:
        for evento in (eventos.LINE, eventos.PY_RETURN, eventos.PY_START):
            monitoring.register_callback(ferramenta, evento, None)
        monitoring.free_tool_id(ferramenta)
        if not ja_ligado:
            tracemalloc.stop()
    proprio = os.path.normcase(os.path.abspath(__file__))
    itens = sorted(((b, a, n) for (a, n), b in contas.items()
                    if os.path.normcase(os.path.abspath(a)) != proprio), reverse=True)
    return [f"  {b:>7} B  {_curto(a)}:{n}  {_fonte(a, n)}" for b, a, n in itens[:top]]


def _topo_do_saldo(fn: Callable[[], object], n: int, top: int) -> List[str]:
    """As linhas onde ficou memoria depois de `n` chamadas (diferenca de dois snapshots)."""
    ja_ligado = tracemalloc.is_tracing()
    if not ja_ligado:
        tracemalloc.start(1)
    try:
        fn()
        antes = tracemalloc.take_snapshot()
        for _ in itertools.repeat(None, n):
            fn()
        depois = tracemalloc.take_snapshot()
    finally:
        if not ja_ligado:
            tracemalloc.stop()
    # filtrar depois de desligar: o fnmatch do filtro compila regex, que nao deve entrar na conta
    filtros = (tracemalloc.Filter(False, tracemalloc.__file__), tracemalloc.Filter(False, __file__))
    antes, depois = antes.filter_traces(filtros), depois.filter_traces(filtros)
    linhas = []
    for dif in depois.compare_to(antes, "lineno"):
        if dif.size_diff <= 0:
            continue
        quadro = dif.traceback[0]
        linhas.append(f"  {dif.size_diff:>7} B em {dif.count_diff:>5} bloco(s)  "
                      f"{_curto(quadro.filename)}:{quadro.lineno}  {_fonte(quadro.filename, quadro.lineno)}")
        if len(linhas) >= top:
            break
    return linhas
