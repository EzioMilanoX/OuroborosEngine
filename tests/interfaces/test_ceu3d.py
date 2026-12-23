# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Ceu em gradiente: o contrato sem placa de video (o desenho esta em
tests/integration/test_gl_renderer3d.py, que pula sem OpenGL)."""
from __future__ import annotations

import dataclasses

import pytest

from ouroboros.interfaces.renderer3d import Ceu3D, IRenderer3D


class _SoOObrigatorio(IRenderer3D):
    """Um backend 3D escrito antes do ceu existir: so os metodos abstratos."""

    def criar_malha(self, posicoes, cores, emissivo=None, dinamica=False): return 1
    def atualizar_malha(self, malha_id, posicoes, cores, emissivo=None): pass
    def remover_malha(self, malha_id): pass
    def definir_camera(self, posicao, alvo, fov_vertical_graus=60.0, perto=0.1, longe=200.0): pass
    def definir_iluminacao(self, iluminacao): pass
    def definir_estilo(self, estilo): pass
    def desenhar(self, malha_id, modelo=None): pass


def test_definir_ceu_nao_e_abstrato_e_o_default_nao_faz_nada():
    assert not getattr(IRenderer3D.definir_ceu, "__isabstractmethod__", False)
    antigo = _SoOObrigatorio()
    assert antigo.definir_ceu(Ceu3D((0, 0, 0), (0.5, 0.5, 0.5), (1, 1, 1))) is None
    assert antigo.definir_ceu(None) is None


def test_ceu3d_e_imutavel_e_a_faixa_tem_default():
    ceu = Ceu3D(baixo=(0.1, 0.1, 0.1), horizonte=(0.5, 0.4, 0.3), alto=(0.0, 0.0, 0.2))
    assert ceu.faixa_neblina == pytest.approx(0.15)
    with pytest.raises(dataclasses.FrozenInstanceError):
        ceu.alto = (1.0, 1.0, 1.0)
