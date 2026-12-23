# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Texto digitado (`IInputProvider.get_text_input`): o contrato com default, o backend nulo
e o pygame com eventos TEXTINPUT de mentira (sob o driver dummy ninguem digita)."""
from __future__ import annotations

import gc
import json

import pygame
import pytest

from ouroboros.adapters.pygame_backend.pygame_input_provider import PygameInputProvider
from ouroboros.interfaces.input_provider import IInputProvider
from ouroboros.interfaces.null.null_input_provider import NullInputProvider


class _SoOObrigatorio(IInputProvider):
    """Um backend escrito antes do texto existir: so os metodos abstratos."""

    def load_bindings(self, bindings_path): pass
    def poll(self): pass
    def is_action_pressed(self, action_name): return False
    def is_action_held(self, action_name): return False
    def is_action_released(self, action_name): return False
    def get_axis(self, axis_name): return 0.0
    def get_cursor_position(self): return (0.0, 0.0)
    def wants_quit(self): return False
    def set_rumble(self, low_freq, high_freq, duration_sec): pass


def test_o_contrato_tem_default_e_backend_antigo_continua_valido():
    assert not getattr(IInputProvider.get_text_input, "__isabstractmethod__", False)
    antigo = _SoOObrigatorio()
    antigo.poll()
    assert antigo.get_text_input() == ""


# --------------------------------------------------------------------- nulo


def test_nulo_entrega_o_texto_num_poll_so():
    inp = NullInputProvider()
    assert inp.get_text_input() == ""
    inp.type_text("ma")
    inp.type_text("çã")
    assert inp.get_text_input() == ""  # so depois do poll, como as acoes
    inp.poll()
    assert inp.get_text_input() == "maçã"
    inp.poll()
    assert inp.get_text_input() == ""  # texto e evento: nao fica "segurado"


def test_nulo_sem_texto_nao_dispara_o_coletor():
    inp = NullInputProvider()
    coletas = []

    def sonda(fase, info):
        if fase == "start":
            coletas.append(info)

    gc.collect()
    gc.callbacks.append(sonda)
    try:
        for _ in range(20000):
            inp.poll()
            inp.get_text_input()
    finally:
        gc.callbacks.remove(sonda)
    assert coletas == []


# --------------------------------------------------------------------- pygame


@pytest.fixture
def provider(tmp_path):
    pygame.init()
    pygame.display.set_mode((64, 64))
    caminho = tmp_path / "bindings.json"
    caminho.write_text(json.dumps({"apagar": "KEY_BACKSPACE"}), encoding="utf-8")
    p = PygameInputProvider()
    p.load_bindings(str(caminho))
    pygame.event.clear()
    yield p
    pygame.event.clear()


def _digitar(texto: str) -> None:
    pygame.event.post(pygame.event.Event(pygame.TEXTINPUT, text=texto))


def _tecla(key: int, mod: int = 0) -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod, unicode="", scancode=0))


def test_pygame_junta_o_textinput_do_quadro(provider):
    assert provider.get_text_input() == ""
    _digitar("é")
    _digitar("ç")
    _digitar("日本")
    provider.poll()
    assert provider.get_text_input() == "éç日本"
    provider.poll()
    assert provider.get_text_input() == ""


def test_pygame_ctrl_v_cola_so_o_imprimivel(provider, monkeypatch):
    monkeypatch.setattr(pygame.scrap, "get_text", lambda: "semente\r\n42\t!")
    _digitar("a")
    _tecla(pygame.K_v, pygame.KMOD_LCTRL)
    provider.poll()
    assert provider.get_text_input() == "asemente42!"


def test_pygame_v_sem_ctrl_nao_cola(provider, monkeypatch):
    monkeypatch.setattr(pygame.scrap, "get_text", lambda: "nao")
    _tecla(pygame.K_v)
    provider.poll()
    assert provider.get_text_input() == ""


def test_pygame_area_de_transferencia_que_falha_nao_derruba(provider, monkeypatch):
    def falha():
        raise pygame.error("sem area de transferencia")

    monkeypatch.setattr(pygame.scrap, "get_text", falha)
    _tecla(pygame.K_v, pygame.KMOD_LCTRL)
    provider.poll()
    assert provider.get_text_input() == ""
