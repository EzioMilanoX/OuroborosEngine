# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""`IRenderer.ler_quadro`: o quadro apresentado como array (altura, largura, 3) RGB, de cima
para baixo, no nulo, no pygame (SDL dummy) e no GL (contexto sem janela; pula sem OpenGL)."""
from __future__ import annotations

import numpy as np
import pygame
import pytest

from ouroboros.adapters.pygame_backend.pygame_renderer import PygameRenderer
from ouroboros.core.ascii import FiltroAscii
from ouroboros.interfaces.null.null_renderer import NullRenderer
from ouroboros.interfaces.renderer import IRenderer
from ouroboros.testing import sem_alocar


def test_default_da_interface_e_none():
    class Minimo(NullRenderer):
        pass

    assert IRenderer.ler_quadro(Minimo()) is None


def test_nulo_devolve_preto_do_tamanho_da_tela():
    r = NullRenderer()
    assert r.ler_quadro() is None  # antes de initialize
    r.initialize(32, 20, "t")
    q = r.ler_quadro()
    assert q.shape == (20, 32, 3) and q.dtype == np.uint8 and not q.any()
    destino = np.full((20, 32, 3), 7, np.uint8)
    assert r.ler_quadro(destino) is destino and not destino.any()
    with pytest.raises(ValueError):
        r.ler_quadro(np.zeros((32, 20, 3), np.uint8))


@pytest.fixture
def pg():
    r = PygameRenderer()
    r.initialize(64, 48, "ler_quadro")
    yield r
    r.shutdown()


def test_pygame_le_a_tela_de_cima_para_baixo(pg):
    pg.begin_frame()
    pg.draw_ui_rect(2, 3, 10, 5, (255, 0, 0, 255))
    pg.draw_ui_rect(50, 40, 6, 6, (0, 0, 255, 255))
    pg.end_frame()
    q = pg.ler_quadro()
    assert q.shape == (48, 64, 3)
    assert tuple(q[4, 5]) == (255, 0, 0)
    assert tuple(q[42, 52]) == (0, 0, 255)
    assert tuple(q[30, 30]) == (8, 8, 14)  # o fundo do begin_frame


def test_pygame_reaproveita_o_destino_sem_alocar(pg):
    pg.begin_frame()
    pg.draw_ui_rect(0, 0, 4, 4, (0, 255, 0, 255))
    pg.end_frame()
    destino = np.zeros((48, 64, 3), np.uint8)
    assert pg.ler_quadro(destino) is destino
    assert tuple(destino[1, 1]) == (0, 255, 0)
    with pytest.raises(ValueError):
        pg.ler_quadro(np.zeros((48, 64, 4), np.uint8))
    # a vista do pygame e a transposicao custam objetos pequenos (~1 KB), nunca o quadro (9 KB)
    sem_alocar(lambda: pg.ler_quadro(destino), n=200, max_peak_bytes=4096)


def test_pygame_le_o_quadro_ja_com_o_filtro_ascii(pg):
    pg.set_ascii_filter(FiltroAscii(tamanho_fonte=8))
    pg.begin_frame()
    pg.draw_ui_rect(0, 0, 64, 48, (250, 250, 250, 255))
    pg.end_frame()
    q = pg.ler_quadro()
    assert len({tuple(p) for p in q.reshape(-1, 3)}) > 1  # virou caracteres, nao e mais um branco liso


# ------------------------------------------------------------------ GL (sem janela)


@pytest.fixture
def gl():
    moderngl = pytest.importorskip("moderngl")
    try:
        ctx = moderngl.create_standalone_context()
    except Exception as erro:  # sem driver OpenGL (ex.: CI sem GPU)
        pytest.skip(f"sem OpenGL: {erro}")
    from ouroboros.adapters.gl_backend.gl_renderer import GLRenderer

    pygame.init()
    r = GLRenderer()
    r._montar(ctx, 64, 48)
    tela = ctx.simple_framebuffer((64, 48))  # faz as vezes da janela
    yield r, tela
    r._liberar_gl()
    tela.release()
    ctx.release()


def _quadro_gl(r, tela, desenhar):
    """O `end_frame` sem janela: o que ele compoe na tela, sem o `flip`."""
    r.begin_frame()
    desenhar(r)
    tela.viewport = (0, 0, 64, 48)
    r._compor(tela, avancar=True)
    return r.ler_quadro()


def test_gl_compoe_a_camada_2d_na_orientacao_e_nas_cores_certas(gl):
    r, tela = gl

    def ui(rr):
        rr.draw_ui_rect(2, 3, 10, 5, (255, 0, 0, 255))
        rr.draw_ui_rect(50, 40, 6, 6, (0, 0, 255, 255))
        rr.draw_ui_rect(30, 20, 4, 4, (0, 255, 0, 128))

    q = _quadro_gl(r, tela, ui)
    assert q.shape == (48, 64, 3) and q.dtype == np.uint8
    assert tuple(q[4, 5]) == (255, 0, 0)
    assert tuple(q[42, 52]) == (0, 0, 255)
    assert tuple(q[10, 40]) == (8, 8, 14)  # sem 3D: o fundo
    meio = q[21, 31]
    assert 120 <= meio[1] <= 136 and meio[0] < 20  # verde a meio alfa sobre o fundo
    # o que esta na "janela" e o que ler_quadro devolve
    na_tela = np.frombuffer(tela.read(components=3), np.uint8).reshape(48, 64, 3)[::-1]
    assert np.array_equal(na_tela, q)


def test_gl_quadro_seguinte_limpa_a_camada(gl):
    r, tela = gl
    _quadro_gl(r, tela, lambda rr: rr.draw_ui_rect(2, 3, 10, 5, (255, 0, 0, 255)))
    q = _quadro_gl(r, tela, lambda rr: None)
    assert tuple(q[4, 5]) == (8, 8, 14)


def test_gl_compoe_o_3d_por_baixo_da_ui(gl):
    from ouroboros.interfaces.renderer3d import Estilo3D, Iluminacao3D

    r, tela = gl
    r3d = r.renderer_3d()
    lado = 3.0
    a, b, c, d = (-lado, -lado, 0.0), (lado, -lado, 0.0), (lado, lado, 0.0), (-lado, lado, 0.0)
    malha = r3d.criar_malha(np.array([a, b, c, a, c, d], np.float32), np.full((6, 3), (0, 200, 0)),
                            emissivo=np.ones(6, bool))
    r3d.definir_estilo(Estilo3D(fundo=(0.0, 0.0, 0.0)))
    r3d.definir_iluminacao(Iluminacao3D())
    r3d.definir_camera((0.0, 0.0, 5.0), (0.0, 0.0, 0.0), 60.0)

    def quadro(rr):
        r3d.desenhar(malha)
        rr.draw_ui_rect(0, 0, 8, 8, (255, 0, 0, 255))

    q = _quadro_gl(r, tela, quadro)
    assert tuple(q[24, 32]) == (0, 200, 0)  # o 3D
    assert tuple(q[2, 2]) == (255, 0, 0)  # a UI por cima
    # ler de novo repete o mesmo quadro (o grao nao anda)
    assert np.array_equal(r.ler_quadro(), q)
    destino = np.zeros_like(q)
    assert r.ler_quadro(destino) is destino and np.array_equal(destino, q)
    with pytest.raises(ValueError):
        r.ler_quadro(np.zeros((10, 10, 3), np.uint8))


def test_gl_a_camada_sobe_direto_da_memoria_do_pygame(gl):
    r, _tela = gl
    assert r._camada.direta and r._camada.invertida
