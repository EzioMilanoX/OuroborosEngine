# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""`world_state_hash` com recorte por entidade e por campo: so o que importa entra no hash
(a Lumen do Penumbra, sem particulas nem camera), na ordem do id; sem recorte, o de sempre."""
from __future__ import annotations

import gc
import zlib

import numpy as np
import pytest

from ouroboros.bootstrap.replay import world_state_hash
from ouroboros.core.memory.memory_manager import MemoryManager
from ouroboros.core.world import World
from ouroboros.testing import sem_alocar

CORPO = np.dtype([("x", np.float64), ("y", np.float64), ("vida", np.int32), ("brilho", np.float32, (3,))])
FAISCA = np.dtype([("x", np.float64), ("t", np.float32)])


def _mundo(faiscas: int = 5):
    mm = MemoryManager(entity_capacity=64)
    mm.create_pool("corpo", CORPO)
    mm.create_pool("faisca", FAISCA)
    w = World(mm)
    w.register_archetype("heroi", ("corpo",))
    w.register_archetype("vulto", ("corpo", "faisca"))
    w.register_archetype("faisca", ("faisca",))
    ids = [w.create_entity("heroi") & 0xFFFFFFFF, w.create_entity("vulto") & 0xFFFFFFFF]
    for i in range(faiscas):
        w.create_entity("faisca")
    c = w.get_pool("corpo")
    for k, e in enumerate(ids):
        linha = c.dense_row_of(e)
        c.active_view()["x"][linha] = 10.0 * (k + 1)
        c.active_view()["y"][linha] = -3.5 * k
        c.active_view()["vida"][linha] = 3 + k
        c.active_view()["brilho"][linha] = (0.1, 0.2, 0.3 + k)
    f = w.get_pool("faisca")
    f.active_view()["x"] = np.arange(f.count, dtype=np.float64)
    f.active_view()["t"] = 0.5
    return w, ids


def _hash_antigo(world, pools, seed=0):
    """A formula de antes do recorte, copiada: o padrao nao pode mudar (replays gravados)."""
    h = seed & 0xFFFFFFFF
    for nome in pools:
        pool = world.get_pool(nome)
        h = zlib.crc32(pool.count.to_bytes(8, "little"), h)
        h = zlib.crc32(np.ascontiguousarray(pool.active_entity_indices()), h)
        h = zlib.crc32(np.ascontiguousarray(pool.active_view()), h)
    return h


def test_sem_recorte_e_o_hash_de_sempre():
    w, _ = _mundo()
    assert world_state_hash(w, ("corpo", "faisca")) == _hash_antigo(w, ("corpo", "faisca"))
    assert world_state_hash(w, ("corpo",), seed=77) == _hash_antigo(w, ("corpo",), seed=77)


def test_por_entidade_ignora_as_outras():
    w, (heroi, vulto) = _mundo()
    antes = world_state_hash(w, ("corpo", "faisca"), entities=[heroi])
    w.get_pool("faisca").active_view()["x"] += 1.0             # particulas andam
    linha = w.get_pool("corpo").dense_row_of(vulto)
    w.get_pool("corpo").active_view()["x"][linha] += 1.0       # outro corpo anda
    w.create_entity("faisca")                                   # nasce mais uma
    assert world_state_hash(w, ("corpo", "faisca"), entities=[heroi]) == antes
    linha = w.get_pool("corpo").dense_row_of(heroi)
    w.get_pool("corpo").active_view()["y"][linha] += 1e-9      # o heroi anda: muda
    assert world_state_hash(w, ("corpo", "faisca"), entities=[heroi]) != antes


def test_por_entidade_na_ordem_do_id_nao_da_linha_nem_da_lista():
    a, (ha, va) = _mundo()
    b, (hb, vb) = _mundo()
    assert (ha, va) == (hb, vb)
    # em `b`, o heroi sai e volta para a pool: mesma entidade, mesmos dados, outra linha
    c = b.get_pool("corpo")
    copia = c.active_view()[c.dense_row_of(hb)].copy()
    c.detach(hb)
    c.attach(hb)
    c.active_view()[c.dense_row_of(hb)] = copia
    assert c.dense_row_of(hb) != a.get_pool("corpo").dense_row_of(ha)
    assert world_state_hash(a, ("corpo",)) != world_state_hash(b, ("corpo",))   # o padrao ve a linha
    assert (world_state_hash(a, ("corpo",), entities=[ha, va])
            == world_state_hash(b, ("corpo",), entities=[vb, hb]))


def test_entidade_sem_o_componente_entra_como_ausente():
    w, (heroi, vulto) = _mundo()
    so_heroi = world_state_hash(w, ("faisca",), entities=[heroi])     # heroi nao tem faisca
    com_ausente = world_state_hash(w, ("faisca",), entities=[heroi, vulto])
    assert so_heroi != com_ausente
    w.get_pool("faisca").detach(vulto)
    assert world_state_hash(w, ("faisca",), entities=[heroi, vulto]) != com_ausente
    assert world_state_hash(w, ("faisca",), entities=[]) == 0


def test_um_indice_so_ou_inteiro_do_numpy():
    w, (heroi, _) = _mundo()
    lista = world_state_hash(w, ("corpo",), entities=[heroi])
    assert world_state_hash(w, ("corpo",), entities=heroi) == lista
    assert world_state_hash(w, ("corpo",), entities=np.int64(heroi)) == lista
    assert world_state_hash(w, ("corpo",), entities=np.array([heroi], dtype=np.uint32)) == lista


def test_por_campo_ignora_os_outros():
    w, (heroi, _) = _mundo()
    linha = w.get_pool("corpo").dense_row_of(heroi)
    v = w.get_pool("corpo").active_view()
    pos = world_state_hash(w, ("corpo",), fields=("x", "y"))
    pos_heroi = world_state_hash(w, ("corpo",), entities=[heroi], fields=("x", "y"))
    v["vida"][linha] -= 1
    v["brilho"][linha] = (1.0, 1.0, 1.0)
    assert world_state_hash(w, ("corpo",), fields=("x", "y")) == pos
    assert world_state_hash(w, ("corpo",), entities=[heroi], fields=("x", "y")) == pos_heroi
    assert world_state_hash(w, ("corpo",), fields=("brilho",)) != world_state_hash(w, ("corpo",))
    v["x"][linha] += 0.5
    assert world_state_hash(w, ("corpo",), fields=("x", "y")) != pos
    assert world_state_hash(w, ("corpo",), entities=[heroi], fields=("x", "y")) != pos_heroi
    # a ordem dos campos faz parte do hash
    assert world_state_hash(w, ("corpo",), fields=("y", "x")) != world_state_hash(w, ("corpo",), fields=("x", "y"))


def test_campos_por_pool_e_pool_fora_do_dicionario_entra_inteira():
    w, _ = _mundo()
    por_pool = world_state_hash(w, ("corpo", "faisca"), fields={"corpo": ("x",)})
    encadeado = world_state_hash(w, ("faisca",), seed=world_state_hash(w, ("corpo",), fields=("x",)))
    assert por_pool == encadeado
    assert world_state_hash(w, ("faisca",), fields={"corpo": ("x",)}) == world_state_hash(w, ("faisca",))


def test_campo_que_nao_existe_ou_nome_solto():
    w, _ = _mundo()
    with pytest.raises(KeyError):
        world_state_hash(w, ("corpo", "faisca"), fields=("y",))        # faisca nao tem y
    with pytest.raises(TypeError):
        world_state_hash(w, ("corpo",), fields="x")


def test_hash_por_entidade_nao_dispara_o_coletor():
    w, (heroi, vulto) = _mundo(faiscas=40)
    ids = (heroi, vulto)
    campos = ("x", "y")
    coletas = []

    def sonda(fase, info):
        if fase == "start":
            coletas.append(info)

    gc.collect()
    gc.callbacks.append(sonda)
    try:
        for _ in range(5000):
            world_state_hash(w, ("corpo", "faisca"), entities=heroi, fields={"corpo": campos})
            world_state_hash(w, ("corpo",), entities=ids)
    finally:
        gc.callbacks.remove(sonda)
    assert coletas == []


def test_hash_aloca_so_as_views_do_numpy():
    """Medido pelo `tracemalloc` (`sem_alocar`): o hash nao copia array; o que aloca sao os
    objetos de view do numpy (`active_view()`, a fatia de uma linha), ~100-400 B por chamada,
    feita a cada N quadros. O limite pega a copia de verdade (40 faiscas sao ~500 B)."""
    w, (heroi, vulto) = _mundo(faiscas=40)
    sem_alocar(lambda: world_state_hash(w, ("corpo", "faisca")), max_peak_bytes=1024)
    sem_alocar(lambda: world_state_hash(w, ("corpo", "faisca"), entities=(heroi, vulto),
                                        fields={"corpo": ("x", "y")}), max_peak_bytes=1024)
