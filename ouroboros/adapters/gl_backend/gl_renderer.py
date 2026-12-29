# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""`GLRenderer` (ROADMAP M21): o `IRenderer` com placa de video.

A janela e do pygame (com OpenGL), a entrada continua no `PygameInputProvider` e todas as
primitivas 2D do `PygameRenderer` continuam valendo: elas sao desenhadas numa camada
transparente que vai para a GPU como textura e e composta POR CIMA do 3D. O 3D e o
`ModernGLRenderer3D`, devolvido em `renderer_3d()`.

Escolhido no `EngineConfig` com `"renderer": "gl"`; precisa de `pip install moderngl`
(o extra `gl` do pacote) e de OpenGL 3.3.

Modo ASCII: `draw_ascii` funciona (desenha na camada 2D); o filtro ASCII
(`set_ascii_filter`) ainda nao -- o quadro 3D nao passa pela superficie do pygame.
"""
from __future__ import annotations

import sys
from typing import Optional

import moderngl
import numpy as np
import pygame

from ouroboros.adapters.gl_backend.gl_renderer3d import ModernGLRenderer3D
from ouroboros.adapters.pygame_backend.pygame_renderer import PygameRenderer
from ouroboros.interfaces.renderer3d import IRenderer3D

FUNDO = (8 / 255, 8 / 255, 14 / 255)


def _swizzle(superficie: pygame.Surface) -> Optional[str]:
    """Como ler os bytes da `superficie` (na ordem da memoria) como RGBA na placa, ou None se
    o formato nao for de 4 bytes por pixel com os quatro canais."""
    if superficie.get_bytesize() != 4:
        return None
    letras = ["", "", "", ""]
    for canal, mascara in zip("RGBA", superficie.get_masks()):
        if mascara == 0:
            return None
        byte = (mascara.bit_length() - 1) // 8
        if sys.byteorder == "big":
            byte = 3 - byte
        letras["RGBA".index(canal)] = "RGBA"[byte]
    return "".join(letras)


class CamadaUI:
    """A camada da UI 2D: uma superficie SRCALPHA do pygame e a textura dela na placa.

    A cada quadro a superficie e limpa (`limpar`, no `begin_frame`) e sobe inteira (`subir`, no
    `end_frame`) direto da memoria do pygame, sem copia: a textura le os bytes na ordem em que o
    pygame guarda (o `swizzle` acerta os canais) e de cima para baixo (a composicao inverte o y,
    `invertida`). Antes subia por `pygame.image.tobytes(..., flipped=True)`, que copiava e
    invertia os 2 MB da camada a cada quadro. Superficie sem 4 bytes por pixel com os quatro
    canais (nao acontece com SRCALPHA) cai nesse caminho antigo.

    Medido em 960x540 (cena `camada_2d` do `tools/bench.py`: o `end_frame` sem o `flip`, com um
    HUD): 2,1 ms antes, 0,8 ms agora. Subir so o retangulo sujo foi tentado e descartado: o HUD
    tipico tem pecas em cantos opostos, o retangulo que junta as duas e quase a tela inteira, e
    acha-lo (um `np.any` na camada) custa mais do que sobra -- 2,2 contra 0,9 ms com HUD; so
    ganhava (0,6 contra 0,9 ms) em quadro sem nada 2D.
    """

    def __init__(self, ctx: "moderngl.Context", largura: int, altura: int) -> None:
        self.superficie = pygame.Surface((largura, altura), pygame.SRCALPHA)
        self.textura = ctx.texture((largura, altura), 4)
        self.textura.filter = (moderngl.NEAREST, moderngl.NEAREST)
        swizzle = _swizzle(self.superficie)
        self.direta = swizzle is not None and self.superficie.get_pitch() == largura * 4
        if self.direta:
            self.textura.swizzle = swizzle
        self.invertida = self.direta

    def limpar(self) -> None:
        self.superficie.fill((0, 0, 0, 0))

    def subir(self) -> None:
        if self.direta:
            self.textura.write(self.superficie.get_buffer())
        else:
            self.textura.write(pygame.image.tobytes(self.superficie, "RGBA", True))

    def liberar(self) -> None:
        self.textura.release()


class GLRenderer(PygameRenderer):
    def initialize(self, width: int, height: int, title: str) -> None:
        pygame.init()
        pygame.font.init()
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MAJOR_VERSION, 3)
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MINOR_VERSION, 3)
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_PROFILE_MASK, pygame.GL_CONTEXT_PROFILE_CORE)
        pygame.display.set_mode((width, height), pygame.OPENGL | pygame.DOUBLEBUF)
        pygame.display.set_caption(title)
        self._montar(moderngl.create_context(), width, height)

    def _montar(self, ctx: "moderngl.Context", width: int, height: int) -> None:
        """Tudo o que nao depende da janela: o 3D, a camada 2D e a captura. Os testes e o
        benchmark montam com um contexto sem janela (`moderngl.create_standalone_context()`)."""
        self._width, self._height = width, height
        self._is_fullscreen = False
        self._ctx = ctx
        self._camada = CamadaUI(ctx, width, height)
        self._surface = self._camada.superficie  # a camada da UI 2D
        self._r3d = ModernGLRenderer3D(ctx, width, height)
        self._com_3d = False  # o ultimo quadro apresentado tinha 3D (para `ler_quadro`)
        self._fbo_quadro: Optional["moderngl.Framebuffer"] = None
        self._bruto: Optional[np.ndarray] = None

    def renderer_3d(self) -> IRenderer3D:
        return self._r3d

    def begin_frame(self) -> None:
        self._camada.limpar()

    def _area(self):
        """Onde a imagem cabe na janela sem distorcer (tarjas pretas no que sobra)."""
        ww, wh = pygame.display.get_window_size()
        k = min(ww / self._width, wh / self._height)
        vw, vh = int(self._width * k), int(self._height * k)
        return ww, wh, ((ww - vw) // 2, (wh - vh) // 2, vw, vh)

    def end_frame(self) -> None:
        tela = self._ctx.screen
        ww, wh, area = self._area()
        if area[2:] != (ww, wh):
            tela.viewport = (0, 0, ww, wh)
            tela.use()
            tela.clear(0.0, 0.0, 0.0, 1.0)
        tela.viewport = area
        tela.use()
        self._compor(tela, avancar=True)
        pygame.display.flip()

    def _compor(self, destino: "moderngl.Framebuffer", avancar: bool) -> None:
        """O 3D (ou o fundo) e a camada 2D por cima, em `destino`. `avancar`: e um quadro novo
        (sobe a camada e anda o grao); falso repete o ultimo para a captura."""
        if avancar:
            self._com_3d = self._r3d.desenhou
        if self._com_3d:
            self._r3d.compor(destino, avancar=avancar)
        else:
            destino.use()
            destino.clear(*FUNDO, 1.0, viewport=destino.viewport)
        if avancar:
            self._camada.subir()
        self._r3d.compor_textura(self._camada.textura, inverter_y=self._camada.invertida)

    def ler_quadro(self, destino: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
        """Compoe de novo o ultimo quadro (3D + camada 2D) num framebuffer fora da tela, na
        resolucao logica, e le. Chame depois do `end_frame`: o que esta na janela depois do
        `flip` nao e confiavel no OpenGL."""
        w, h = self._width, self._height
        if self._fbo_quadro is None:
            self._fbo_quadro = self._ctx.framebuffer([self._ctx.renderbuffer((w, h), 3)])
            self._bruto = np.empty((h, w, 3), np.uint8)
        if destino is None:
            destino = np.empty((h, w, 3), np.uint8)
        elif destino.shape != (h, w, 3) or destino.dtype != np.uint8:
            raise ValueError(f"ler_quadro: destino deve ser ({h}, {w}, 3) uint8, nao {destino.shape} {destino.dtype}")
        fbo = self._fbo_quadro
        fbo.viewport = (0, 0, w, h)
        self._compor(fbo, avancar=False)
        fbo.read_into(self._bruto, components=3)
        np.copyto(destino, self._bruto[::-1])  # o GL le de baixo para cima
        return destino

    def set_fullscreen(self, enabled: bool) -> None:
        """Alterna a tela cheia sem recriar o contexto GL (o SDL so troca o modo da
        janela); a imagem e ampliada mantendo a proporcao, com tarjas pretas."""
        if enabled != self._is_fullscreen:
            pygame.display.toggle_fullscreen()
            self._is_fullscreen = enabled

    def _liberar_gl(self) -> None:
        self._r3d.liberar()
        self._camada.liberar()
        if self._fbo_quadro is not None:
            self._fbo_quadro.release()
            self._fbo_quadro = None

    def shutdown(self) -> None:
        self._liberar_gl()
        pygame.quit()
