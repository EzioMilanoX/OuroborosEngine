# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""`ouroboros.testing.assert_no_allocations` (`sem_alocar`): o Zero-GC medido pelo
`tracemalloc`, nao so pelo limiar do coletor."""
from __future__ import annotations

import sys
import tracemalloc

import numpy as np
import pytest

from ouroboros.testing import (
    AllocationError,
    AllocationReport,
    assert_no_allocations,
    measure_allocations,
    sem_alocar,
)
from ouroboros.testing.allocations import DEFAULT_MAX_PEAK_BYTES


def test_funcao_que_nao_aloca_passa_e_devolve_o_relatorio():
    caixa = [0.0]

    def passo():
        caixa[0] = caixa[0] * 0.5 + 1.0  # float novo vem da lista livre do Python, sem malloc

    rel = assert_no_allocations(passo, n=500)
    assert isinstance(rel, AllocationReport)
    assert rel.calls == 500 and rel.peak_bytes == 0 and rel.collections == 0
    assert "500 chamadas" in str(rel)


def test_ufunc_com_out_cabe_num_limite_folgado():
    """Escrever num array pre-alocado nao cria array, mas a ufunc ainda monta os argumentos
    (~100-200 B, varia com o numpy): 1 KB de folga passa, um temporario de verdade nao."""
    buf = np.zeros(1000, dtype=np.float64)
    assert_no_allocations(lambda: np.multiply(buf, 0.5, out=buf), max_peak_bytes=1024)
    with pytest.raises(AllocationError):
        assert_no_allocations(lambda: np.multiply(buf, 0.5), max_peak_bytes=1024)


def test_temporario_solto_na_mesma_chamada_e_pego_pelo_pico():
    """O caso que o `gc.callbacks` nao ve: o array nasce e morre dentro da chamada e nunca
    chega ao coletor."""
    buf = np.zeros(1000, dtype=np.float64)

    def passo():
        buf[:] = buf + 1.0  # `buf + 1.0` cria 8 KB e solta em seguida

    rel = measure_allocations(passo, n=200)
    assert rel.peak_bytes >= 7000 and rel.net_bytes < 1000 and rel.collections == 0
    with pytest.raises(AllocationError) as erro:
        assert_no_allocations(passo, n=200)
    msg = str(erro.value)
    assert "pico" in msg and f"limite {DEFAULT_MAX_PEAK_BYTES}" in msg
    if sys.version_info >= (3, 12):  # as linhas vem do sys.monitoring
        assert "test_sem_alocar.py" in msg and "buf[:] = buf + 1.0" in msg


def test_lista_que_cresce_e_pega_pelo_saldo_com_o_topo_do_snapshot():
    lixo = []

    def passo():
        lixo.append([1.0])

    with pytest.raises(AllocationError) as erro:
        assert_no_allocations(passo, n=1000)
    msg = str(erro.value)
    assert "saldo" in msg and "Saldo (topo do tracemalloc.Snapshot)" in msg
    assert "lixo.append([1.0])" in msg


def test_coleta_do_gc_conta_mesmo_com_limite_de_memoria_folgado():
    lixo = []

    def passo():
        lixo.extend([k] for k in range(50))  # containers suficientes para o coletor rodar

    rel = measure_allocations(passo, n=500)
    assert rel.collections > 0
    with pytest.raises(AllocationError, match="coleta"):
        assert_no_allocations(passo, n=500, max_peak_bytes=10**9, max_net_bytes=10**9)


def test_limites_explicitos_deixam_passar_o_que_foi_medido():
    buf = np.zeros(16, dtype=np.float64)

    def passo():
        buf[0] = buf.sum()  # a reducao monta argumentos e um escalar por chamada

    assert measure_allocations(passo, n=300).peak_bytes > 0
    with pytest.raises(AllocationError):
        assert_no_allocations(passo, n=300, max_peak_bytes=0)
    assert assert_no_allocations(passo, n=300, max_peak_bytes=4096).peak_bytes <= 4096


def test_alias_em_portugues_e_o_mesmo():
    assert sem_alocar is assert_no_allocations


def test_aquece_antes_de_medir():
    cache = {}

    def passo():
        if "tabela" not in cache:  # nasce na primeira chamada, como um cache preguicoso
            cache["tabela"] = np.zeros(4096)

    assert_no_allocations(passo, n=100)
    cache.clear()
    with pytest.raises(AllocationError):
        assert_no_allocations(passo, n=100, warmup=0)


def test_devolve_o_tracemalloc_como_encontrou():
    assert not tracemalloc.is_tracing()
    assert_no_allocations(lambda: None, n=10)
    assert not tracemalloc.is_tracing()
    tracemalloc.start()
    try:
        assert_no_allocations(lambda: None, n=10)
        assert tracemalloc.is_tracing()
    finally:
        tracemalloc.stop()


def test_n_invalido():
    with pytest.raises(ValueError):
        measure_allocations(lambda: None, n=0)
