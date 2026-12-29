# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Painel de ajuste: o registro (sem janela), o painel e a cena de desenvolvedor."""
from __future__ import annotations

import json

import pytest

from ouroboros.bootstrap.ajustes import (
    ACOES,
    BINDINGS_SUGERIDOS,
    Ajustes,
    CenaAjustes,
    PainelAjustes,
    disponivel,
)
from ouroboros.bootstrap.game_loop import GameLoop
from ouroboros.bootstrap.live_data import LiveData
from ouroboros.interfaces.null.null_audio_engine import NullAudioEngine
from ouroboros.interfaces.null.null_input_provider import NullInputProvider
from ouroboros.interfaces.null.null_renderer import NullRenderer

# ------------------------------------------------------------------ registro


def test_registrar_le_por_nome_e_limita():
    a = Ajustes()
    a.registrar("dano", 0, 100, passo=1)
    a.registrar("vida", 1, 10, passo=1, valor=50)  # valor fora dos limites e limitado
    assert a["dano"] == 0 and a["vida"] == 10
    assert len(a) == 2 and "dano" in a and a.nomes() == ("dano", "vida")
    assert a.get("nada", 7) == 7
    assert a.mudar("dano", 3) == 3
    assert a.mudar("dano", -10) == 0
    assert a.definir("dano", 250) == 100
    assert isinstance(a["dano"], int)


def test_float_nao_acumula_erro_e_volta_ao_mesmo_valor():
    a = Ajustes()
    a.registrar("vel", 0.0, None, passo=0.1, valor=0.2)
    assert not a.ajuste("vel").inteiro
    assert a.mudar("vel", 1) == 0.3  # e nao 0.30000000000000004
    for _ in range(7):
        a.mudar("vel", 1)
    for _ in range(8):
        a.mudar("vel", -1)
    assert a["vel"] == 0.2
    assert a.definir("vel", 1e9) == 1e9  # sem maximo


def test_registrar_recusa_o_que_nao_faz_sentido():
    a = Ajustes()
    a.registrar("x", 0, 1)
    with pytest.raises(ValueError, match="ja registrado"):
        a.registrar("x", 0, 1)
    with pytest.raises(ValueError, match="passo"):
        a.registrar("y", 0, 1, passo=0)
    with pytest.raises(ValueError, match="maior"):
        a.registrar("z", 5, 1)
    with pytest.raises(ValueError):
        a.registrar("w", 0, 1, valor="alto")
    with pytest.raises(ValueError):
        a.definir("x", True)


def test_ao_mudar_so_quando_o_valor_muda():
    vistos, global_ = [], []
    a = Ajustes(ao_mudar=lambda aj: global_.append(aj.nome))
    a.registrar("dano", 0, 10, valor=5, ao_mudar=lambda aj: vistos.append(aj.valor))
    assert vistos == [] and global_ == []  # registrar nao avisa
    a.mudar("dano", 1)
    a.definir("dano", 6)  # igual: nao avisa
    a.definir("dano", 99)  # limitado a 10
    a.definir("dano", 10)  # ja era 10
    assert vistos == [6, 10] and global_ == ["dano", "dano"]


def test_salvar_e_carregar_com_secoes_mantendo_o_resto(tmp_path):
    caminho = tmp_path / "ajustes.json"
    caminho.write_text(json.dumps({"_nota": "nao mexer", "jogador": {"cor": [1, 2, 3], "pulo": 300}}),
                       encoding="utf-8")
    a = Ajustes(caminho)
    a.registrar("dano", 0, 100, valor=10)
    a.registrar("jogador.pulo", 0, 1000, passo=10)
    a.registrar("jogador.vel", 0.0, 600.0, passo=10.0, valor=180.0)
    assert a.carregar()
    assert a["jogador.pulo"] == 300 and a["dano"] == 10  # o arquivo vence; ausente fica
    assert not a.mudados
    a.mudar("jogador.pulo", 2)
    assert [aj.nome for aj in a.mudados] == ["jogador.pulo"]
    assert a.para_dict(apenas_mudados=True) == {"jogador": {"pulo": 320}}
    assert a.salvar()
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    assert dados == {"_nota": "nao mexer", "jogador": {"cor": [1, 2, 3], "pulo": 320, "vel": 180.0}, "dano": 10}
    assert not a.mudados and not (tmp_path / "ajustes.tmp").exists()

    b = Ajustes(caminho)
    b.registrar("jogador.pulo", 0, 1000, passo=10)
    b.registrar("dano", 0, 5)  # o arquivo tem 10: limitado
    assert b.carregar() and b["jogador.pulo"] == 320 and b["dano"] == 5


def test_carregar_nunca_levanta_e_salvar_nao_estraga_arquivo_quebrado(tmp_path):
    a = Ajustes(tmp_path / "nao_existe.json")
    a.registrar("dano", 0, 100, valor=10)
    assert not a.carregar() and a["dano"] == 10
    quebrado = tmp_path / "quebrado.json"
    quebrado.write_text("{ isto nao e json", encoding="utf-8")
    assert not a.carregar(quebrado)
    assert not a.salvar(quebrado)
    assert quebrado.read_text(encoding="utf-8") == "{ isto nao e json"
    lista = tmp_path / "lista.json"
    lista.write_text("[1, 2]", encoding="utf-8")
    assert not a.carregar(lista) and not a.salvar(lista)
    assert a.carregar_dict({"dano": "muito"}) == 0 and a["dano"] == 10
    assert a.salvar(tmp_path / "pasta" / "nova.json")  # cria a pasta
    with pytest.raises(ValueError, match="caminho"):
        Ajustes().salvar()


def test_voltar_ao_valor_do_arquivo():
    a = Ajustes()
    a.registrar("x", 0, 10, valor=4)
    a.registrar("y", 0, 10, valor=4)
    a.mudar("x", 3)
    a.mudar("y", -3)
    a.voltar("x")
    assert a["x"] == 4 and a["y"] == 1
    a.voltar()
    assert a["y"] == 4 and not a.mudados


def test_vigiar_recarrega_quando_o_arquivo_muda(tmp_path):
    caminho = tmp_path / "ajustes.json"
    caminho.write_text('{"dano": 3}', encoding="utf-8")
    vistos = []
    a = Ajustes(caminho)
    a.registrar("dano", 0, 100, ao_mudar=lambda aj: vistos.append(aj.valor))
    vivos = LiveData()
    a.vigiar(vivos)
    assert a["dano"] == 3
    caminho.write_text('{"dano": 42}', encoding="utf-8")
    import os
    st = os.stat(caminho)
    os.utime(caminho, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))  # mtime diferente sem esperar
    assert vivos.check() == 1
    assert a["dano"] == 42 and vistos == [3, 42] and not a.mudados


def test_disponivel_fora_do_executavel(monkeypatch):
    import sys
    assert disponivel()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert not disponivel()


def test_bindings_sugeridos_cobrem_todas_as_acoes():
    assert set(ACOES.values()) == set(BINDINGS_SUGERIDOS)


# ------------------------------------------------------------------ painel


def _apertar(entrada: NullInputProvider, acao: str) -> None:
    entrada.set_action_held(acao, True)
    entrada.poll()


def _soltar(entrada: NullInputProvider, acao: str) -> None:
    entrada.set_action_held(acao, False)
    entrada.poll()


def _tocar(painel: PainelAjustes, entrada: NullInputProvider, acao: str) -> None:
    _apertar(entrada, acao)
    painel.update(1 / 60)
    _soltar(entrada, acao)
    painel.update(1 / 60)


class _RendererQueGuarda(NullRenderer):
    def __init__(self):
        super().__init__()
        self.textos = []

    def begin_frame(self):
        super().begin_frame()
        self.textos.clear()

    def draw_text(self, x, y, text, size, rgba, anchor="topleft", font_id=None):
        self.textos.append(text)


def test_painel_escolhe_muda_e_salva(tmp_path):
    caminho = tmp_path / "ajustes.json"
    a = Ajustes(caminho)
    a.registrar("dano", 0, 100, valor=10)
    a.registrar("vel", 0.0, 10.0, passo=0.5, valor=1.0)
    entrada = NullInputProvider()
    painel = PainelAjustes(a, entrada)
    r = _RendererQueGuarda()
    r.initialize(640, 360, "t")

    _tocar(painel, entrada, "ajustes_mais")  # fechado: nao muda nada
    assert a["dano"] == 10 and not painel.visible
    painel.draw(r)
    assert r.textos == []

    _tocar(painel, entrada, "ajustes_abrir")
    assert painel.visible
    _tocar(painel, entrada, "ajustes_mais")
    _tocar(painel, entrada, "ajustes_mais")
    assert a["dano"] == 12
    _tocar(painel, entrada, "ajustes_baixo")
    _tocar(painel, entrada, "ajustes_menos")
    assert a["vel"] == 0.5
    _tocar(painel, entrada, "ajustes_baixo")  # da a volta
    assert painel.atual.nome == "dano"
    _tocar(painel, entrada, "ajustes_cima")
    assert painel.atual.nome == "vel"

    r.begin_frame()
    painel.draw(r)
    assert "* dano" in r.textos and "12" in r.textos and "0.5" in r.textos

    _tocar(painel, entrada, "ajustes_salvar")
    assert json.loads(caminho.read_text(encoding="utf-8")) == {"dano": 12, "vel": 0.5}
    assert painel.aviso.startswith("salvo")
    r.begin_frame()
    painel.draw(r)
    assert "  dano" in r.textos  # sem a marca de mudado
    for _ in range(120):
        painel.update(1 / 60)
    assert painel.aviso == ""


def test_painel_rola_para_manter_a_escolhida_a_vista():
    a = Ajustes()
    for i in range(30):
        a.registrar(f"n{i:02d}", 0, 9)
    entrada = NullInputProvider()
    painel = PainelAjustes(a, entrada, linhas=5)
    painel.visible = True
    painel.indice = 20
    painel.refresh()
    rotulos = [linha[0].strip() for linha in painel.lines]
    assert len(rotulos) == 5 and "n20" in rotulos
    assert [linha[2] for linha in painel.lines].count(True) == 1


def test_painel_com_outros_nomes_de_acao():
    a = Ajustes()
    a.registrar("x", 0, 9)
    entrada = NullInputProvider()
    painel = PainelAjustes(a, entrada, acoes={"abrir": "dev", "mais": "direita"})
    _tocar(painel, entrada, "dev")
    _tocar(painel, entrada, "direita")
    assert a["x"] == 1


def test_painel_sem_ajustes_nao_quebra():
    entrada = NullInputProvider()
    painel = PainelAjustes(Ajustes(), entrada)
    _tocar(painel, entrada, "ajustes_abrir")
    _tocar(painel, entrada, "ajustes_mais")
    r = _RendererQueGuarda()
    painel.draw(r)
    assert painel.atual is None and any("nenhum" in t for t in r.textos)


def test_draw_nao_refaz_o_texto_sem_mudanca():
    a = Ajustes()
    a.registrar("x", 0, 9)
    painel = PainelAjustes(a, NullInputProvider())
    painel.visible = True
    r = NullRenderer()
    painel.draw(r)
    linhas = painel.lines
    painel.draw(r)
    assert painel.lines is linhas  # mesmo objeto: nada refeito
    a.mudar("x", 1)
    painel.draw(r)
    assert painel.lines is not linhas


# ------------------------------------------------------------------ cena


def test_cena_de_ajustes_pausa_o_jogo_e_fecha(world):
    entrada = NullInputProvider()
    loop = GameLoop(world, NullRenderer(), entrada, NullAudioEngine())
    passos = []

    class _Jogo:
        def on_enter(self, w, r):
            pass

        def on_exit(self, w, r):
            pass

        def update(self, w, dt):
            passos.append(dt)

        def render(self, w, r):
            r.draw_text(0, 0, "jogo", 12, (255, 255, 255, 255))

    jogo = _Jogo()
    loop.reset_scenes(jogo)
    a = Ajustes()
    a.registrar("dano", 0, 100, valor=1)
    cena = CenaAjustes(a, entrada, ao_fechar=loop.pop_scene, fundo=jogo)
    loop.push_scene(cena)
    assert cena.painel.visible and loop.current_scene is cena

    r = _RendererQueGuarda()
    loop._renderer = r  # para ver o que foi desenhado
    _apertar(entrada, "ajustes_mais")
    loop.tick_once(1 / 60)
    assert a["dano"] == 2 and passos == []  # o jogo parado
    assert "jogo" in r.textos and "dano" in " ".join(r.textos)
    _soltar(entrada, "ajustes_mais")
    loop.tick_once(1 / 60)
    _apertar(entrada, "ajustes_abrir")
    loop.tick_once(1 / 60)
    assert loop.current_scene is jogo
    loop.tick_once(1 / 60)
    assert len(passos) == 1


def test_painel_aberto_sem_mudanca_nao_aloca():
    from ouroboros.testing import sem_alocar

    a = Ajustes()
    for i in range(20):
        a.registrar(f"n{i:02d}", 0.0, 9.0, passo=0.5)
    entrada = NullInputProvider()
    painel = PainelAjustes(a, entrada, linhas=8)
    painel.visible = True
    r = NullRenderer()
    r.initialize(640, 360, "t")

    def quadro():
        entrada.poll()
        painel.update(1 / 60)
        painel.draw(r)

    sem_alocar(quadro)  # o texto das linhas so e refeito quando um valor ou a escolha muda
