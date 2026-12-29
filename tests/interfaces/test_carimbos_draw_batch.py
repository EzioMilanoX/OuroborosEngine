# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""`PygameRenderer.draw_batch` com carimbos: cada (forma, tamanho, cor) pronta uma vez e tudo
em `fblits`, na ordem estavel das camadas, sem disparar o coletor de lixo."""
from __future__ import annotations

import gc

import numpy as np
import pygame
import pytest

from ouroboros.adapters.pygame_backend.pygame_renderer import PygameRenderer
from ouroboros.interfaces.renderer import SHAPE_CIRCLE, SHAPE_RECT, SHAPE_RING


@pytest.fixture
def r():
    rr = PygameRenderer()
    rr.initialize(160, 120, "carimbos")
    yield rr
    rr.shutdown()


def _lote(pos, tex, tinta, camada, escala=1.0):
    n = len(pos)
    return (np.asarray(pos, np.float32), np.zeros(n, np.float32), np.full((n, 2), escala, np.float32),
            np.asarray(tex, np.uint32), np.asarray(tinta, np.uint8), np.asarray(camada, np.int16), n)


def _px(r, x, y):
    return tuple(r._surface.get_at((x, y)))[:3]


def test_camada_maior_fica_por_cima_e_empate_segue_o_indice(r):
    r.begin_frame()
    r.draw_batch(*_lote([[50, 50], [50, 50], [80, 50], [80, 50]], [SHAPE_RECT] * 4,
                        [[255, 0, 0, 255], [0, 255, 0, 255], [0, 0, 255, 255], [255, 255, 0, 255]],
                        [3, 1, 2, 2], escala=2.0))
    assert _px(r, 50, 50) == (255, 0, 0)  # camada 3 vence a 1, mesmo vindo antes
    assert _px(r, 80, 50) == (255, 255, 0)  # mesma camada: o de indice maior por cima


def test_camadas_negativas_e_contagem_menor_que_o_array(r):
    r.begin_frame()
    pos, rot, esc, tex, tinta, camada, _n = _lote([[20, 20], [20, 20], [100, 100]], [SHAPE_RECT] * 3,
                                                  [[255, 0, 0, 255], [0, 255, 0, 255], [0, 0, 255, 255]],
                                                  [0, -5, 9])
    r.draw_batch(pos, rot, esc, tex, tinta, camada, 2)
    assert _px(r, 20, 20) == (255, 0, 0)
    assert _px(r, 100, 100) == (8, 8, 14)  # fora do count: nao desenha


def test_formas_tamanho_e_posicao(r):
    r.begin_frame()
    r.draw_batch(*_lote([[30, 30], [80, 30], [130, 30]], [SHAPE_RECT, SHAPE_CIRCLE, SHAPE_RING],
                        [[200, 10, 10, 255]] * 3, [0, 0, 0], escala=4.0))
    # retangulo 32x32 centrado em (30, 30): de 14 a 45
    assert _px(r, 14, 14) == (200, 10, 10) and _px(r, 45, 45) == (200, 10, 10)
    assert _px(r, 13, 30) == (8, 8, 14) and _px(r, 46, 30) == (8, 8, 14)
    assert _px(r, 80, 30) == (200, 10, 10)  # circulo cheio
    assert _px(r, 66, 16) == (8, 8, 14)  # canto da caixa do circulo: fora
    assert _px(r, 130, 30) == (8, 8, 14)  # anel: oco no meio
    assert _px(r, 115, 30) == (200, 10, 10)


def test_alfa_zero_nao_desenha_e_translucido_mistura(r):
    r.begin_frame()
    r.draw_batch(*_lote([[40, 40], [100, 40]], [SHAPE_RECT] * 2, [[255, 255, 255, 0], [255, 255, 255, 128]],
                        [0, 0], escala=2.0))
    assert _px(r, 40, 40) == (8, 8, 14)
    meio = _px(r, 100, 40)
    assert 120 <= meio[0] <= 140


def test_textura_tingida_e_recarregar_troca_o_carimbo(r, tmp_path):
    caminho = tmp_path / "branca.png"
    s = pygame.Surface((4, 4), pygame.SRCALPHA)
    s.fill((255, 255, 255, 255))
    pygame.image.save(s, str(caminho))
    r.load_texture(777, str(caminho))
    lote = _lote([[60, 60]], [777], [[255, 0, 0, 255]], [0], escala=2.0)
    r.begin_frame()
    r.draw_batch(*lote)
    assert _px(r, 60, 60) == (255, 0, 0)  # branca tingida de vermelho
    s.fill((0, 0, 255, 255))
    pygame.image.save(s, str(caminho))
    r.load_texture(777, str(caminho))
    r.begin_frame()
    r.draw_batch(*lote)
    assert _px(r, 60, 60) == (0, 0, 0)  # azul x vermelho: a textura nova, nao o carimbo velho


def test_lote_maior_que_a_capacidade_cresce(r):
    n = 3000
    rng = np.random.default_rng(5)
    pos = rng.uniform(0, 160, (n, 2))
    r.begin_frame()
    r.draw_batch(*_lote(pos[:10], [SHAPE_CIRCLE] * 10, [[9, 9, 9, 255]] * 10, [0] * 10))
    r.draw_batch(*_lote(pos, [SHAPE_CIRCLE] * n, [[9, 9, 9, 255]] * n, rng.integers(0, 3, n)))
    assert r._lote.cap >= n


def test_milhares_de_entidades_nao_disparam_o_coletor(r):
    n = 5000
    rng = np.random.default_rng(1)
    tinta = np.zeros((n, 4), np.uint8)
    tinta[:] = (255, 80, 120, 128)
    lote = _lote(rng.uniform(0, 160, (n, 2)), rng.choice([SHAPE_RECT, SHAPE_CIRCLE, SHAPE_RING], n), tinta,
                 rng.integers(0, 4, n))
    for _ in range(3):  # aquece os carimbos
        r.begin_frame()
        r.draw_batch(*lote)
    coletas = [0]

    def contar(fase, _info):
        if fase == "start":
            coletas[0] += 1

    gc.collect()
    gc.callbacks.append(contar)
    try:
        for _ in range(10):
            r.begin_frame()
            r.draw_batch(*lote)
    finally:
        gc.callbacks.remove(contar)
    assert coletas[0] == 0


def test_lote_de_uma_view_de_pool_estruturada(r):
    """As pools passam views com passo (campos de um array estruturado), nao arrays contiguos."""
    dt = np.dtype([("pos", "f4", (2,)), ("esc", "f4", (2,)), ("tex", "u4"), ("cor", "u1", (4,)), ("z", "i2")])
    pool = np.zeros(4, dt)
    pool["pos"] = [[20, 20], [60, 60], [0, 0], [0, 0]]
    pool["esc"] = 2.0
    pool["tex"] = SHAPE_RECT
    pool["cor"] = [[255, 0, 0, 255], [0, 255, 0, 255], [0, 0, 0, 0], [0, 0, 0, 0]]
    r.begin_frame()
    r.draw_batch(pool["pos"], np.zeros(4, np.float32), pool["esc"], pool["tex"], pool["cor"], pool["z"], 2)
    assert _px(r, 20, 20) == (255, 0, 0) and _px(r, 60, 60) == (0, 255, 0)
