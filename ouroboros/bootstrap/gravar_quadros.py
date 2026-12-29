# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Gravar quadros em video: o trailer, o clipe do bug, a comparacao antes/depois.

* `GravadorDeQuadros(destino, fps)` recebe quadros `(altura, largura, 3)` uint8 RGB e os manda,
  numa thread, para o FFmpeg por pipe (`shutil.which("ffmpeg")`). Sem FFmpeg, grava PNGs
  numerados numa pasta com o nome do video (`trailer.mp4` -> `trailer/000000.png`) e guarda em
  `comando_para_juntar` o comando que os junta depois. Os quadros vao para buffers de uma fila
  pre-alocada: ler e enviar um quadro nao aloca (`gravar_de(renderer)` le direto no buffer com
  `IRenderer.ler_quadro(destino)`); se a thread ficar para tras, quem envia espera.
* `gravar_replay(loop, fonte, destino)` toca um replay inteiro, um passo por quadro, e grava
  cada quadro desenhado. Nao e tempo real: um quadro pesado so demora mais para gravar, e o
  video sai a `fps` cravados, sem engasgo -- o replay e deterministico, a imagem e a mesma de
  quando foi jogado.

No jogo (uma opcao `--gravar-quadros replay.json saida.mp4`, por exemplo):

    replay = Replay.load(caminho_replay, expected_game_version=__version__)
    fonte = ReplayInputProvider(replay)
    loop = montar_jogo(input_provider=fonte, semente=replay.seed, fixed_dt=1 / 60)
    gravador = gravar_replay(loop, fonte, "saida.mp4")
    print(gravador.saida, gravador.quadros)

Sem pygame aqui: os pixels vem do `IRenderer.ler_quadro` e o PNG e escrito com `zlib`.
"""
from __future__ import annotations

import queue
import shutil
import struct
import subprocess
import tempfile
import threading
import zlib
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Union

import numpy as np

from ouroboros.bootstrap.replay import DEFAULT_DT, ReplayInputProvider
from ouroboros.interfaces.renderer import IRenderer

_FIM = object()
_SAIDAS_H264 = (".mp4", ".mkv", ".mov", ".m4v")
CaminhoFFmpeg = Union[str, None]


class ErroDeGravacao(RuntimeError):
    """O FFmpeg saiu no meio, o disco encheu, ou os quadros mudaram de tamanho."""


def escrever_png(caminho: Union[str, Path], rgb: np.ndarray, nivel: int = 3) -> None:
    """Grava `rgb` (`(altura, largura, 3)` uint8) como PNG de 8 bits por canal, sem pygame."""
    h, w = int(rgb.shape[0]), int(rgb.shape[1])
    linhas = np.empty((h, w * 3 + 1), np.uint8)
    linhas[:, 0] = 0  # filtro "nenhum" em cada linha
    linhas[:, 1:] = rgb.reshape(h, w * 3)

    def bloco(tipo: bytes, dados: bytes) -> bytes:
        return struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados))

    with open(caminho, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(bloco(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)))
        f.write(bloco(b"IDAT", zlib.compress(linhas.tobytes(), nivel)))
        f.write(bloco(b"IEND", b""))


class GravadorDeQuadros:
    """
    Grava quadros num video (FFmpeg) ou em PNGs numerados (sem FFmpeg).

    `destino`: o video (`trailer.mp4`; `.mp4/.mkv/.mov/.m4v` saem em H.264 yuv420p, outras
    extensoes ficam com o padrao do FFmpeg para elas). `fps`: a taxa do video. `ffmpeg`: "auto"
    (procura no PATH), None (sempre PNG) ou o caminho do executavel. `fila`: quantos quadros
    podem esperar a thread (cada um ocupa largura*altura*3 bytes). `crf`: qualidade do H.264
    (menor = melhor; 18 e quase sem perda visivel). `args_saida`: troca os argumentos de saida
    do FFmpeg (codec, qualidade) pelos seus.

    O tamanho vem do primeiro quadro; quadro de outro tamanho depois levanta `ErroDeGravacao`.
    Use como `with GravadorDeQuadros(...) as g:` ou chame `fechar()` no fim: e ele que espera a
    thread terminar e devolve o erro dela, se houve.
    """

    def __init__(self, destino: Union[str, Path], fps: float = 60.0, *, ffmpeg: CaminhoFFmpeg = "auto",
                 fila: int = 8, crf: int = 18, args_saida: Optional[Sequence[str]] = None,
                 nivel_png: int = 3) -> None:
        if not fps > 0:
            raise ValueError(f"fps deve ser positivo, nao {fps!r}")
        if fila < 1:
            raise ValueError(f"fila deve ser >= 1, nao {fila!r}")
        self.destino = Path(destino)
        self.fps = float(fps)
        self._ffmpeg = shutil.which("ffmpeg") if ffmpeg == "auto" else ffmpeg
        self._tamanho_fila = int(fila)
        self._crf = int(crf)
        self._args_saida = None if args_saida is None else list(args_saida)
        self._nivel_png = int(nivel_png)
        self.quadros = 0
        """Quadros recebidos ate agora."""
        self._forma: Optional[tuple] = None
        self._livres: "queue.Queue[np.ndarray]" = queue.Queue()
        self._fila: "queue.Queue[object]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._processo: Optional[subprocess.Popen] = None
        self._log_ffmpeg = None
        self._erro: Optional[BaseException] = None
        self._fechado = False

    # ------------------------------------------------------------------ estado
    @property
    def usando_ffmpeg(self) -> bool:
        """Vai (ou foi) para o FFmpeg; falso: PNGs numerados."""
        return bool(self._ffmpeg)

    @property
    def saida(self) -> Path:
        """O video, ou a pasta dos PNGs sem FFmpeg."""
        return self.destino if self.usando_ffmpeg else self.destino.with_suffix("")

    @property
    def comando_para_juntar(self) -> Optional[str]:
        """Sem FFmpeg: o comando que junta os PNGs no video (quando o FFmpeg estiver
        instalado). Com FFmpeg: None."""
        if self.usando_ffmpeg:
            return None
        fps = f"{self.fps:g}"
        return (f'ffmpeg -framerate {fps} -i "{self.saida / "%06d.png"}" -c:v libx264 -pix_fmt yuv420p '
                f'-crf {self._crf} "{self.destino}"')

    # ------------------------------------------------------------------ enviar
    def quadro_livre(self, largura: int, altura: int) -> np.ndarray:
        """Um buffer `(altura, largura, 3)` uint8 da fila para preencher e mandar com
        `enviar`. Espera, se todos estiverem com a thread. O primeiro pedido fixa o tamanho e
        abre a saida."""
        self._conferir()
        forma = (int(altura), int(largura), 3)
        if self._forma is None:
            self._comecar(forma)
        elif forma != self._forma:
            raise ErroDeGravacao(f"quadro de {forma[1]}x{forma[0]}, mas a gravacao comecou em "
                                 f"{self._forma[1]}x{self._forma[0]}")
        while True:
            try:
                return self._livres.get(timeout=0.5)
            except queue.Empty:
                self._conferir()  # a thread morreu e nao vai devolver o buffer

    def enviar(self, buffer: np.ndarray) -> None:
        """Manda para a thread um buffer de `quadro_livre`, ja preenchido."""
        self._conferir()
        self.quadros += 1
        self._fila.put(buffer)

    def adicionar(self, quadro: np.ndarray) -> None:
        """Copia `quadro` (`(altura, largura, 3)` uint8) para a fila e manda."""
        if quadro.ndim != 3 or quadro.shape[2] != 3:
            raise ValueError(f"quadro deve ser (altura, largura, 3), nao {quadro.shape}")
        buffer = self.quadro_livre(quadro.shape[1], quadro.shape[0])
        np.copyto(buffer, quadro, casting="unsafe")
        self.enviar(buffer)

    def gravar_de(self, renderer: IRenderer) -> bool:
        """Le o ultimo quadro de `renderer` (`ler_quadro`) direto num buffer da fila e manda.
        Devolve False (e nao grava nada) se o backend nao sabe ler o quadro."""
        largura, altura = renderer.get_viewport_size()
        buffer = self.quadro_livre(largura, altura)
        if renderer.ler_quadro(buffer) is None:
            self._livres.put(buffer)
            return False
        self.enviar(buffer)
        return True

    # ------------------------------------------------------------------ fim
    def fechar(self) -> None:
        """Espera a thread gravar o que falta, fecha o FFmpeg e levanta `ErroDeGravacao` se
        algo deu errado no caminho. Chamar de novo nao faz nada."""
        if self._fechado:
            return
        self._fechado = True
        if self._thread is not None:
            self._fila.put(_FIM)
            self._thread.join()
        self._fechar_ffmpeg()
        if self._erro is not None:
            raise ErroDeGravacao(str(self._erro)) from self._erro

    def __enter__(self) -> "GravadorDeQuadros":
        return self

    def __exit__(self, tipo, valor, rastro) -> None:
        if tipo is None:
            self.fechar()
        else:  # ja ha um erro subindo: fecha sem esconder o original
            try:
                self.fechar()
            except ErroDeGravacao:
                pass

    # ------------------------------------------------------------------ por dentro
    def _conferir(self) -> None:
        if self._fechado:
            raise ErroDeGravacao("gravador ja fechado")
        if self._erro is not None:
            raise ErroDeGravacao(str(self._erro)) from self._erro

    def _comando(self, largura: int, altura: int) -> List[str]:
        """A linha de comando do FFmpeg: video cru RGB pela entrada padrao."""
        cmd = [str(self._ffmpeg), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{largura}x{altura}", "-r", f"{self.fps:g}", "-i", "-", "-an"]
        if self._args_saida is not None:
            cmd += self._args_saida
        elif self.destino.suffix.lower() in _SAIDAS_H264:
            # yuv420p pede lados pares: completa com uma linha/coluna se precisar
            cmd += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-crf", str(self._crf)]
        return cmd + [str(self.destino)]

    def _comecar(self, forma: tuple) -> None:
        self._forma = forma
        for _ in range(self._tamanho_fila + 1):
            self._livres.put(np.empty(forma, np.uint8))
        if self.usando_ffmpeg:
            self.destino.parent.mkdir(parents=True, exist_ok=True)
            self._log_ffmpeg = tempfile.TemporaryFile()
            self._processo = subprocess.Popen(
                self._comando(forma[1], forma[0]), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=self._log_ffmpeg, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            alvo: Callable[[np.ndarray, int], None] = self._escrever_ffmpeg
        else:
            self.saida.mkdir(parents=True, exist_ok=True)
            alvo = self._escrever_png
        self._thread = threading.Thread(target=self._trabalhar, args=(alvo,), name="gravar-quadros", daemon=True)
        self._thread.start()

    def _trabalhar(self, alvo: Callable[[np.ndarray, int], None]) -> None:
        indice = 0
        while True:
            item = self._fila.get()
            if item is _FIM:
                return
            try:
                if self._erro is None:
                    alvo(item, indice)
                    indice += 1
            except BaseException as erro:  # guarda para levantar na thread de quem grava
                self._erro = self._descrever(erro)
            finally:
                self._livres.put(item)

    def _escrever_ffmpeg(self, quadro: np.ndarray, _indice: int) -> None:
        self._processo.stdin.write(memoryview(quadro).cast("B"))

    def _escrever_png(self, quadro: np.ndarray, indice: int) -> None:
        escrever_png(self.saida / f"{indice:06d}.png", quadro, self._nivel_png)

    def _descrever(self, erro: BaseException) -> BaseException:
        if self._processo is not None and isinstance(erro, OSError):
            return ErroDeGravacao(f"o FFmpeg parou de receber quadros ({erro}). {self._ler_log()}".strip())
        return erro

    def _ler_log(self) -> str:
        if self._log_ffmpeg is None:
            return ""
        try:
            self._log_ffmpeg.flush()
            self._log_ffmpeg.seek(0)
            return self._log_ffmpeg.read().decode("utf-8", "replace").strip()[-2000:]
        except (OSError, ValueError):
            return ""

    def _fechar_ffmpeg(self) -> None:
        processo = self._processo
        if processo is None:
            return
        try:
            processo.stdin.close()
        except OSError:
            pass
        codigo = processo.wait()
        if codigo != 0 and self._erro is None:
            self._erro = ErroDeGravacao(f"o FFmpeg terminou com codigo {codigo}. {self._ler_log()}".strip())
        if self._log_ffmpeg is not None:
            self._log_ffmpeg.close()
            self._log_ffmpeg = None
        self._processo = None


def gravar_replay(loop, fonte: ReplayInputProvider, destino: Union[str, Path], *,
                  fps: Optional[float] = None, a_cada: int = 1, ffmpeg: CaminhoFFmpeg = "auto",
                  ao_passo: Optional[Callable[[int], None]] = None,
                  gravador: Optional[GravadorDeQuadros] = None) -> GravadorDeQuadros:
    """
    Toca o replay de `fonte` do comeco ao fim no `loop` (um `GameLoop` montado com `fonte`
    como entrada e a semente do replay) e grava os quadros desenhados em `destino`.

    Com passo fixo no `loop`, cada quadro e um `tick_fixed(fixed_dt)`: um `poll`, um passo e um
    desenho. Sem passo fixo, `poll` + `tick_once(dt gravado)`. Os quadros antes do
    `start_frame` (um `Replay.window`) sao simulados mas nao gravados. `a_cada`: grava um a cada
    N passos (simulacao a 120 Hz, video a 60: `a_cada=2`). `fps`: padrao, `1 / (dt * a_cada)`.
    `ao_passo(quadro)`: chamado depois de cada passo (conferir o hash, por exemplo).
    `gravador`: um ja montado, no lugar de `destino`/`fps`/`ffmpeg`.

    Devolve o gravador ja fechado (`saida`, `quadros`, `usando_ffmpeg`, `comando_para_juntar`).
    """
    if a_cada < 1:
        raise ValueError(f"a_cada deve ser >= 1, nao {a_cada!r}")
    fixo = loop.fixed_step
    replay = fonte.replay
    if fixo is not None:
        dt = fixo.step_seconds
    else:
        dt = float(np.median(replay.dts)) if replay.frame_count else DEFAULT_DT
    if gravador is None:
        gravador = GravadorDeQuadros(destino, fps if fps is not None else 1.0 / (dt * a_cada), ffmpeg=ffmpeg)
    renderer = loop.renderer
    total = replay.frame_count
    with gravador:
        while fonte.frame + 1 < total:
            if fixo is not None:
                passos = loop.tick_fixed(dt)
                if passos != 1:
                    raise RuntimeError(f"gravar_replay: o quadro {fonte.frame} rodou {passos} passos (esperado 1)")
            else:
                fonte.poll()
                loop.tick_once(fonte.current_dt())
            quadro = fonte.frame
            if ao_passo is not None:
                ao_passo(quadro)
            if not fonte.before_start() and (quadro - replay.start_frame) % a_cada == 0:
                if not gravador.gravar_de(renderer):
                    raise ErroDeGravacao(f"{type(renderer).__name__} nao sabe ler o quadro (ler_quadro devolveu None)")
    return gravador


__all__ = ["ErroDeGravacao", "GravadorDeQuadros", "escrever_png", "gravar_replay"]
