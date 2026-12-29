# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Gravar quadros (`ouroboros.bootstrap.gravar_quadros`): PNGs sem FFmpeg, o pipe para o
FFmpeg (com um FFmpeg de mentira, um script Python que conta os bytes) e o replay tocado em
passo fixo com o renderizador nulo. Nenhum teste exige FFmpeg instalado; o unico que usa o de
verdade pula sem ele."""
from __future__ import annotations

import shutil
import sys
import zlib

import numpy as np
import pytest

from ouroboros.bootstrap import gravar_quadros as gq
from ouroboros.bootstrap.game_loop import GameLoop
from ouroboros.bootstrap.gravar_quadros import ErroDeGravacao, GravadorDeQuadros, escrever_png, gravar_replay
from ouroboros.bootstrap.replay import Replay, ReplayInputProvider
from ouroboros.bootstrap.scene import IScene
from ouroboros.interfaces.null.null_renderer import NullRenderer

DT = 1 / 60

_FFMPEG_FALSO = """
import sys
saida = sys.argv[-1]
total = 0
while True:
    bloco = sys.stdin.buffer.read(65536)
    if not bloco:
        break
    total += len(bloco)
with open(saida, "w") as f:
    f.write(str(total))
"""

_FFMPEG_QUE_MORRE = """
import sys
sys.stderr.write("codec nenhum\\n")
sys.exit(3)
"""


def _ler_png(caminho) -> np.ndarray:
    """Decodifica o PNG que `escrever_png` grava (filtro 0, RGB 8 bits) sem pygame."""
    dados = caminho.read_bytes()
    assert dados[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, w, h = 8, b"", 0, 0
    while pos < len(dados):
        n = int.from_bytes(dados[pos:pos + 4], "big")
        tipo, corpo = dados[pos + 4:pos + 8], dados[pos + 8:pos + 8 + n]
        assert int.from_bytes(dados[pos + 8 + n:pos + 12 + n], "big") == zlib.crc32(tipo + corpo)
        if tipo == b"IHDR":
            w, h = int.from_bytes(corpo[:4], "big"), int.from_bytes(corpo[4:8], "big")
        elif tipo == b"IDAT":
            idat += corpo
        pos += 12 + n
    linhas = np.frombuffer(zlib.decompress(idat), np.uint8).reshape(h, w * 3 + 1)
    assert (linhas[:, 0] == 0).all()
    return linhas[:, 1:].reshape(h, w, 3)


def _quadro(valor: int, w: int = 8, h: int = 6) -> np.ndarray:
    q = np.zeros((h, w, 3), np.uint8)
    q[..., 0] = valor
    q[1, 2] = (10, 20, 30)
    return q


def _ffmpeg_falso(monkeypatch, tmp_path, script: str = _FFMPEG_FALSO) -> None:
    """Troca o executavel do FFmpeg por `python script.py` mantendo o resto da linha de comando."""
    arquivo = tmp_path / "ffmpeg_falso.py"
    arquivo.write_text(script, encoding="utf-8")
    original = GravadorDeQuadros._comando

    def comando(self, largura, altura):
        return [sys.executable, str(arquivo)] + original(self, largura, altura)[1:]

    monkeypatch.setattr(GravadorDeQuadros, "_comando", comando)


# ------------------------------------------------------------------ PNG


def test_escrever_png_e_um_png_valido(tmp_path):
    q = _quadro(200, 5, 3)
    escrever_png(tmp_path / "a.png", q)
    assert np.array_equal(_ler_png(tmp_path / "a.png"), q)


def test_sem_ffmpeg_grava_pngs_numerados(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _nome: None)  # simula a maquina sem FFmpeg
    g = GravadorDeQuadros(tmp_path / "trailer.mp4", fps=30)
    assert not g.usando_ffmpeg
    assert g.saida == tmp_path / "trailer"
    with g:
        for i in range(3):
            g.adicionar(_quadro(40 * i))
    assert g.quadros == 3
    arquivos = sorted(p.name for p in g.saida.iterdir())
    assert arquivos == ["000000.png", "000001.png", "000002.png"]
    assert np.array_equal(_ler_png(g.saida / "000002.png"), _quadro(80))
    assert "-framerate 30" in g.comando_para_juntar and "%06d.png" in g.comando_para_juntar
    assert not (tmp_path / "trailer.mp4").exists()


def test_ffmpeg_none_forca_png_mesmo_com_ffmpeg_no_path(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _nome: "/bin/ffmpeg")
    g = GravadorDeQuadros(tmp_path / "x.mp4", ffmpeg=None)
    assert not g.usando_ffmpeg


def test_quadro_de_outro_tamanho_levanta(tmp_path):
    with GravadorDeQuadros(tmp_path / "v.mp4", ffmpeg=None) as g:
        g.adicionar(_quadro(1))
        with pytest.raises(ErroDeGravacao, match="comecou em 8x6"):
            g.adicionar(_quadro(1, w=10))


def test_fechar_duas_vezes_e_enviar_depois_de_fechado(tmp_path):
    g = GravadorDeQuadros(tmp_path / "v.mp4", ffmpeg=None)
    g.fechar()
    g.fechar()
    with pytest.raises(ErroDeGravacao, match="fechado"):
        g.adicionar(_quadro(1))


# ------------------------------------------------------------------ FFmpeg por pipe


def test_com_ffmpeg_os_quadros_vao_crus_pelo_pipe(tmp_path, monkeypatch):
    _ffmpeg_falso(monkeypatch, tmp_path)
    saida = tmp_path / "video.mp4"
    with GravadorDeQuadros(saida, fps=60, ffmpeg="ffmpeg-de-teste", fila=2) as g:
        assert g.usando_ffmpeg and g.saida == saida and g.comando_para_juntar is None
        for i in range(20):  # mais quadros que a fila: quem envia espera a thread
            g.adicionar(_quadro(i))
    assert int(saida.read_text()) == 20 * 8 * 6 * 3


def test_linha_de_comando_do_ffmpeg():
    g = GravadorDeQuadros("saida/clipe.mp4", fps=50, ffmpeg="ffmpeg", crf=20)
    cmd = g._comando(961, 541)
    assert cmd[0] == "ffmpeg" and cmd[-1].endswith("clipe.mp4")
    assert cmd[cmd.index("-s") + 1] == "961x541" and cmd[cmd.index("-r") + 1] == "50"
    assert "rgb24" in cmd and "libx264" in cmd and "yuv420p" in cmd
    assert any("pad=" in a for a in cmd)  # lados impares: o yuv420p pede pares
    gif = GravadorDeQuadros("clipe.gif", ffmpeg="ffmpeg")._comando(10, 10)
    assert "libx264" not in gif
    proprio = GravadorDeQuadros("c.webm", ffmpeg="ffmpeg", args_saida=["-c:v", "libvpx-vp9"])._comando(10, 10)
    assert proprio[-3:] == ["-c:v", "libvpx-vp9", "c.webm"]


def test_ffmpeg_que_morre_vira_erro_de_gravacao(tmp_path, monkeypatch):
    _ffmpeg_falso(monkeypatch, tmp_path, _FFMPEG_QUE_MORRE)
    g = GravadorDeQuadros(tmp_path / "v.mp4", ffmpeg="ffmpeg-de-teste", fila=1)
    with pytest.raises(ErroDeGravacao):
        for i in range(200):  # o pipe quebra em algum envio, ou no fechar
            g.adicionar(_quadro(i, 64, 64))
        g.fechar()
    with pytest.raises(ErroDeGravacao, match="codec nenhum"):  # o fechar devolve o erro (e o log do FFmpeg)
        g.fechar()
    g.fechar()  # fechado: chamar de novo nao levanta outra vez


@pytest.mark.lento
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="sem FFmpeg instalado")
def test_ffmpeg_de_verdade_grava_um_mp4(tmp_path):
    saida = tmp_path / "de_verdade.mp4"
    with GravadorDeQuadros(saida, fps=30) as g:
        for i in range(15):
            g.adicionar(_quadro(i * 15, 33, 21))  # lados impares de proposito
    assert saida.stat().st_size > 0


# ------------------------------------------------------------------ renderer e replay


def test_gravar_de_le_o_quadro_do_renderer_nulo(tmp_path):
    r = NullRenderer()
    r.initialize(16, 12, "teste")
    with GravadorDeQuadros(tmp_path / "v.mp4", ffmpeg=None) as g:
        assert g.gravar_de(r)
    assert r.ler_quadro_calls == 1
    assert _ler_png(g.saida / "000000.png").shape == (12, 16, 3)


class _SemLeitura(NullRenderer):
    def ler_quadro(self, destino=None):
        return None


def test_backend_que_nao_le_quadro_nao_grava(tmp_path):
    r = _SemLeitura()
    r.initialize(16, 12, "teste")
    with GravadorDeQuadros(tmp_path / "v.mp4", ffmpeg=None) as g:
        assert not g.gravar_de(r)
    assert g.quadros == 0


class _Cena(IScene):
    def __init__(self, fonte: ReplayInputProvider) -> None:
        self.fonte = fonte
        self.passos = []
        self.desenhos = 0

    def update(self, world, delta_time: float) -> None:
        self.passos.append((self.fonte.frame, delta_time, self.fonte.is_action_held("fogo")))

    def render(self, world, renderer) -> None:
        self.desenhos += 1


def _montar(world, null_audio_engine, replay: Replay, fixed_dt=DT, renderer=None):
    fonte = ReplayInputProvider(replay)
    if renderer is None:
        renderer = NullRenderer()
        renderer.initialize(20, 10, "replay")
    loop = GameLoop(world, renderer, fonte, null_audio_engine, fixed_dt=fixed_dt)
    cena = _Cena(fonte)
    loop.push_scene(cena)
    return loop, fonte, cena


def _replay(n: int = 10, dt: float = DT) -> Replay:
    return Replay(("fogo",), np.array([i % 2 for i in range(n)], np.uint64), np.full(n, dt))


def test_gravar_replay_um_quadro_por_passo_sem_ffmpeg(tmp_path, monkeypatch, world, null_audio_engine):
    monkeypatch.setattr(shutil, "which", lambda _nome: None)
    loop, fonte, cena = _montar(world, null_audio_engine, _replay(10))
    vistos = []
    g = gravar_replay(loop, fonte, tmp_path / "replay.mp4", ao_passo=vistos.append)
    assert g.quadros == 10 and not g.usando_ffmpeg and g.fps == pytest.approx(60)
    assert len(list(g.saida.glob("*.png"))) == 10
    assert vistos == list(range(10))
    assert [p[0] for p in cena.passos] == list(range(10))  # nenhum passo alem do replay
    assert [p[2] for p in cena.passos] == [bool(i % 2) for i in range(10)]
    assert all(p[1] == DT for p in cena.passos)


def test_gravar_replay_pula_o_trecho_antes_da_janela_e_grava_a_cada_n(tmp_path, world, null_audio_engine):
    replay = _replay(12).window(4)  # simula 0..3 sem gravar
    loop, fonte, cena = _montar(world, null_audio_engine, replay, fixed_dt=1 / 120)
    g = gravar_replay(loop, fonte, tmp_path / "janela.mp4", a_cada=2, ffmpeg=None)
    assert len(cena.passos) == 12
    assert g.quadros == 4  # quadros 4, 6, 8, 10
    assert g.fps == pytest.approx(60)  # 120 Hz de simulacao, um a cada 2


def test_gravar_replay_no_passo_variavel_usa_o_dt_gravado(tmp_path, world, null_audio_engine):
    loop, fonte, cena = _montar(world, null_audio_engine, _replay(5, dt=1 / 30), fixed_dt=None)
    g = gravar_replay(loop, fonte, tmp_path / "v.mp4", ffmpeg=None)
    assert g.quadros == 5 and g.fps == pytest.approx(30)
    assert [p[1] for p in cena.passos] == [1 / 30] * 5


def test_gravar_replay_com_ffmpeg_falso(tmp_path, monkeypatch, world, null_audio_engine):
    _ffmpeg_falso(monkeypatch, tmp_path)
    loop, fonte, _cena = _montar(world, null_audio_engine, _replay(7))
    g = gravar_replay(loop, fonte, tmp_path / "v.mp4", ffmpeg="ffmpeg-de-teste")
    assert g.usando_ffmpeg
    assert int((tmp_path / "v.mp4").read_text()) == 7 * 20 * 10 * 3


def test_gravar_replay_com_backend_sem_leitura_avisa(tmp_path, world, null_audio_engine):
    r = _SemLeitura()
    r.initialize(20, 10, "x")
    loop, fonte, _cena = _montar(world, null_audio_engine, _replay(3), renderer=r)
    with pytest.raises(ErroDeGravacao, match="nao sabe ler"):
        gravar_replay(loop, fonte, tmp_path / "v.mp4", ffmpeg=None)


def test_gravador_reaproveita_os_buffers_da_fila(tmp_path):
    """Ler e enviar nao aloca quadro novo: os buffers giram entre a fila e a thread."""
    r = NullRenderer()
    r.initialize(16, 12, "teste")
    vistos = set()
    original = r.ler_quadro

    def espiao(destino=None):
        vistos.add(id(destino))
        return original(destino)

    r.ler_quadro = espiao
    with GravadorDeQuadros(tmp_path / "v.mp4", ffmpeg=None, fila=2) as g:
        for _ in range(12):
            g.gravar_de(r)
    assert len(vistos) <= 3  # fila + 1


def test_modulo_nao_importa_pygame():
    assert "pygame" not in gq.__dict__
