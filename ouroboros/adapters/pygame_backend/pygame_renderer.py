# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Implementacao concreta de IRenderer sobre pygame (formas, alpha, texto)."""
from __future__ import annotations

import math
from typing import Dict, Optional, Sequence, Tuple

import numpy as np
import pygame

from ouroboros.adapters.pygame_backend.ascii_pygame import DesenhistaAscii
from ouroboros.core.ascii import FiltroAscii, TelaAscii
from ouroboros.interfaces.renderer import IRenderer, SHAPE_CIRCLE, SHAPE_RING

_TEXT_CACHE_MAX = 512
_TEXTURE_SCALE_CACHE_MAX = 512
_CARIMBOS_MAX = 4096
"""Teto do cache de carimbos de `draw_batch` (cheio, limpa tudo, como os outros caches)."""
_CARIMBO_LADO_MAX = 32767
"""Maior lado de um carimbo, em pixels (cabe nos 16 bits da chave)."""
_BLOCO_FBLITS = 256
"""Pares (superficie, posicao) por `fblits`. Medido: 5 mil numa lista so disparam ~3 coletas
do `gc` por quadro; em blocos de 256, nenhuma, e o quadro fica um pouco mais rapido."""
_INVISIVEL = object()
"""Carimbo de alfa 0: nao desenha nada."""


class _BuffersDoLote:
    """Os arrays de trabalho de `draw_batch`, alocados uma vez e reaproveitados ate um lote
    maior que `cap` aparecer (ai dobram)."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.indices = np.arange(cap, dtype=np.int64)
        self.ordem = np.empty(cap, np.int64)
        self.chave = np.empty(cap, np.int64)
        self.cor = np.empty(cap, np.int64)
        self.w = np.empty(cap, np.int64)
        self.h = np.empty(cap, np.int64)
        self.x = np.empty(cap, np.int64)
        self.y = np.empty(cap, np.int64)
        self.f = np.empty(cap, np.float64)
        self.meio = np.empty(cap, np.float64)
        self._juntados: Dict[tuple, np.ndarray] = {}

    def juntar(self, nome: str, origem: np.ndarray, ordem: np.ndarray) -> np.ndarray:
        """`origem[ordem]` num buffer reaproveitado (o `np.take` com `out` exige o mesmo
        tipo da origem, entao ha um buffer por nome e tipo)."""
        chave = (nome, origem.dtype)
        buf = self._juntados.get(chave)
        if buf is None:
            buf = self._juntados[chave] = np.empty(self.cap, origem.dtype)
        destino = buf[:len(ordem)]
        np.take(origem, ordem, out=destino)
        return destino


class PygameRenderer(IRenderer):
    """
    Implementacao de `IRenderer` sobre `pygame.display`/`pygame.draw`.

    Nota sobre "batch": `draw_batch` cruza a fronteira core->adapter em
    UMA UNICA chamada por frame e desenha com carimbos: cada (forma ou
    textura, tamanho, cor) e renderizada uma vez numa superficie em
    cache e o lote sai em `fblits`, com as contas por entidade em numpy
    sobre arrays pre-alocados. Medido em 5 mil balas 960x540: ~7,0 ms
    antes e ~1,4 ms depois (opacas); ~11,4 e ~1,6 ms (alfa 128).
    `draw_effects` ainda desenha uma forma por vez.

    Formas (ROADMAP M1): sem pipeline de texturas ainda, `texture_ids`/
    `kinds` resolve formas primitivas (SHAPE_RECT/SHAPE_CIRCLE/SHAPE_RING)
    via `_draw_shape`, compartilhado por `draw_batch` (sprites) e
    `draw_effects` (pool `fx`). `tint_rgba[3]` (alpha) e respeitado:
    formas translucidas passam por uma superficie SRCALPHA temporaria
    (custo pago so por quem usa alpha).

    Texto (ROADMAP M2): `draw_text` cacheia fontes por (fonte, tamanho) e
    superficies por (texto, tamanho, cor, fonte), com teto de cache --
    chamavel apenas da camada de cenas/UI, nunca de ISystem.update().
    `load_font` (ROADMAP M16) so registra o caminho; o `pygame.font.Font`
    de cada tamanho e aberto no primeiro uso.

    Primitivas vetoriais de UI (ROADMAP M16): `draw_ui_line/circle/arc/
    polygon` desenham direto na tela quando opacas e passam por uma
    superficie SRCALPHA do tamanho da caixa da forma quando translucidas,
    o mesmo trato de `draw_ui_rect`. Usam antialiasing onde o pygame-ce
    oferece (linha fina, circulo, contorno de poligono).

    Texturas (ROADMAP M3): `load_texture` cacheia a imagem crua por
    `texture_id`; `_draw_shape` resolve um `texture_id`/`kind` carregado
    ANTES de cair no fallback de forma primitiva. A superficie ESCALADA
    (por `(texture_id, width, height)`) tambem e cacheada, com o mesmo
    teto-e-limpa de `_text_cache` -- reescalar do zero em todo desenho,
    mesmo opaco/sem tint, seria um gargalo real na escala que o ROADMAP
    pede (milhares de sprites/frame).
    """

    def __init__(self) -> None:
        self._surface = None
        self._width = 0
        self._height = 0
        self._cam_dx = 0.0
        self._cam_dy = 0.0
        self._fonts: Dict[tuple, pygame.font.Font] = {}
        self._font_paths: Dict[int, str] = {}
        self._text_cache: Dict[tuple, pygame.Surface] = {}
        self._textures: Dict[int, pygame.Surface] = {}
        self._texture_scale_cache: Dict[tuple, pygame.Surface] = {}
        # Superficies de trabalho de `draw_field`, por tamanho. Um campo e
        # desenhado todo frame; aloca-las por chamada seria trocar o laco de
        # `draw_batch` por pressao de GC.
        self._field_masks: Dict[tuple, pygame.Surface] = {}
        self._field_surfaces: Dict[tuple, pygame.Surface] = {}
        # Modo ASCII (ROADMAP M22): criado no primeiro uso; filtro desligado por padrao.
        self._ascii: Optional[DesenhistaAscii] = None
        self._filtro_ascii: Optional[FiltroAscii] = None
        # Carimbos de `draw_batch`: {forma ou textura: {chave: superficie}}.
        self._lote: Optional[_BuffersDoLote] = None
        self._carimbos: Dict[int, Dict[int, object]] = {}
        self._n_carimbos = 0
        self._lista_blits: list = []

    def initialize(self, width: int, height: int, title: str) -> None:
        pygame.init()
        pygame.font.init()
        self._surface = pygame.display.set_mode((width, height))
        pygame.display.set_caption(title)
        self._width = width
        self._height = height
        self._is_fullscreen = False

    def begin_frame(self) -> None:
        self._surface.fill((8, 8, 14))

    def load_texture(self, texture_id: int, file_path: str) -> None:
        self._textures[texture_id] = pygame.image.load(file_path).convert_alpha()
        # recarregar um id ja usado (ex.: uma foto nova no mesmo slot) invalida as versoes
        # escaladas/espelhadas guardadas da imagem antiga -- senao a tela mostra a velha para sempre
        self._texture_scale_cache = {k: v for k, v in self._texture_scale_cache.items()
                                     if not (k[0] == texture_id or (k[0] == "ui" and k[1] == texture_id))}
        self._carimbos.pop(texture_id, None)

    def set_camera_offset(self, dx: float, dy: float) -> None:
        self._cam_dx = dx
        self._cam_dy = dy

    def set_fullscreen(self, enabled: bool) -> None:
        # FULLSCREEN sozinho troca a resolucao real pra nativa da tela (ex.:
        # 1024x768 sob o driver dummy mesmo pedindo 800x600) -- SCALED mantem
        # a resolucao logica (self._width/self._height) intacta nos dois
        # modos, escalando a apresentacao em vez de mudar get_viewport_size().
        flags = (pygame.FULLSCREEN | pygame.SCALED) if enabled else 0
        self._surface = pygame.display.set_mode((self._width, self._height), flags)
        self._is_fullscreen = enabled

    def draw_batch(
        self,
        positions_xy: np.ndarray,
        rotations_rad: np.ndarray,
        scales_xy: np.ndarray,
        texture_ids: np.ndarray,
        tint_rgba: np.ndarray,
        layer_z: np.ndarray,
        count: int,
    ) -> None:
        """Carimbos: cada (forma ou textura, largura, altura, cor) vira uma superficie
        pronta uma vez so (`_carimbo`), e o lote inteiro sai em `fblits` na ordem das camadas.
        As contas por entidade (ordem, tamanho, canto, chave do carimbo) sao feitas em numpy,
        em arrays pre-alocados que so crescem; sobra em Python so a busca do carimbo no
        dicionario. A ordem e a do `argsort` estavel por `layer_z`: chave `camada * cap +
        indice`, ordenada no lugar. Rotacao continua ignorada, como sempre foi aqui."""
        if count <= 0:
            return
        b = self._lote
        if b is None or b.cap < count:
            b = self._lote = _BuffersDoLote(max(count, 2 * (b.cap if b else 0), 1024))
        n, cap = count, b.cap
        ordem, chave = b.ordem[:n], b.chave[:n]
        f, meio, w, h, x, y = b.f[:n], b.meio[:n], b.w[:n], b.h[:n], b.x[:n], b.y[:n]
        # ordem por camada, estavel: chave unica camada * cap + indice, ordenada no lugar
        np.copyto(chave, layer_z[:n], casting="unsafe")
        chave *= cap
        chave += b.indices[:n]
        chave.sort()
        np.remainder(chave, cap, out=ordem)
        # tamanho: max(1, int(8 * max(escala, 0.01))), como no desenho de uma forma so
        for eixo, inteiro in ((0, w), (1, h)):
            np.copyto(f, b.juntar("escala", scales_xy[:, eixo], ordem), casting="unsafe")
            np.maximum(f, 0.01, out=f)
            f *= 8.0
            np.minimum(f, _CARIMBO_LADO_MAX, out=f)
            np.copyto(inteiro, f, casting="unsafe")
            np.maximum(inteiro, 1, out=inteiro)
        # canto superior esquerdo: int(x + camera - largura / 2)
        for eixo, desloc, lado, canto in ((0, self._cam_dx, w, x), (1, self._cam_dy, h, y)):
            np.copyto(f, b.juntar("pos", positions_xy[:, eixo], ordem), casting="unsafe")
            f += desloc
            np.copyto(meio, lado, casting="unsafe")
            meio *= 0.5
            f -= meio
            np.copyto(canto, f, casting="unsafe")
        # chave do carimbo: largura << 48 | altura << 32 | a << 24 | b << 16 | g << 8 | r
        np.copyto(chave, w, casting="unsafe")
        chave <<= 16
        chave |= h
        cor = b.cor[:n]
        for canal in (3, 2, 1, 0):
            chave <<= 8
            np.copyto(cor, b.juntar("cor", tint_rgba[:, canal], ordem), casting="unsafe")
            chave |= cor
        np.copyto(cor, b.juntar("tex", texture_ids, ordem), casting="unsafe")
        self._desenhar_carimbos(chave.tolist(), cor.tolist(), x.tolist(), y.tolist())

    def _desenhar_carimbos(self, chaves, formas, xs, ys) -> None:
        """O laco que sobra em Python: achar (ou criar) o carimbo e juntar os pares para o
        `fblits`, que vai em blocos de `_BLOCO_FBLITS` -- uma lista de milhares de tuplas
        vivas ao mesmo tempo dispara o coletor de lixo; blocos pequenos, nao."""
        carimbos = self._carimbos
        invisivel = _INVISIVEL
        fblits = self._surface.fblits
        lista = self._lista_blits
        anexar = lista.append
        bloco = _BLOCO_FBLITS
        por_forma = None
        forma_atual = None
        for k, forma, px, py in zip(chaves, formas, xs, ys):
            if forma != forma_atual:
                forma_atual = forma
                por_forma = carimbos.get(forma)
                if por_forma is None:
                    por_forma = carimbos[forma] = {}
            s = por_forma.get(k)
            if s is None:
                s = por_forma[k] = self._carimbo(forma, k)
            if s is not invisivel:
                anexar((s, (px, py)))
                if len(lista) >= bloco:
                    fblits(lista)
                    lista.clear()
        if lista:
            fblits(lista)
            lista.clear()

    def _carimbo(self, forma: int, chave: int):
        """A superficie pronta de uma forma/textura num tamanho e numa cor (a `chave` de
        `draw_batch`). Alfa 0 devolve `_INVISIVEL`. O cache tem teto: cheio, limpa tudo."""
        self._n_carimbos += 1
        if self._n_carimbos > _CARIMBOS_MAX:
            self._carimbos.clear()
            self._n_carimbos = 1
        largura, altura = (chave >> 48) & 0xFFFF, (chave >> 32) & 0xFFFF
        r, g, b, a = chave & 255, (chave >> 8) & 255, (chave >> 16) & 255, (chave >> 24) & 255
        if a <= 0:
            return _INVISIVEL
        textura = self._textures.get(forma)
        if textura is not None:
            s = pygame.transform.scale(textura, (largura, altura))
            if (r, g, b) != (255, 255, 255):
                s.fill((r, g, b, 255), special_flags=pygame.BLEND_RGBA_MULT)
            if a < 255:
                s.set_alpha(a)
            return s
        redonda = forma in (SHAPE_CIRCLE, SHAPE_RING)
        if a >= 255 and not redonda:              # retangulo opaco: copia direta
            s = pygame.Surface((largura, altura))
            s.fill((r, g, b))
            return s
        if a >= 255:                              # redonda opaca: chave de cor, sem alfa por pixel
            s = pygame.Surface((largura, altura))
            fundo = (255, 0, 255) if (r, g, b) != (255, 0, 255) else (0, 255, 0)
            s.fill(fundo)
            s.set_colorkey(fundo, pygame.RLEACCEL)
            cor = (r, g, b)
        else:                                     # translucida: alfa por pixel
            s = pygame.Surface((largura, altura), pygame.SRCALPHA)
            cor = (r, g, b, a)
        if not redonda:
            s.fill(cor)
        elif forma == SHAPE_CIRCLE:
            pygame.draw.circle(s, cor, (largura // 2, altura // 2), max(1, largura // 2))
        else:
            raio = max(1, largura // 2)
            pygame.draw.circle(s, cor, (largura // 2, altura // 2), raio, max(2, raio // 6))
        return s

    def draw_effects(
        self,
        kinds: np.ndarray,
        positions_xy: np.ndarray,
        sizes_wh: np.ndarray,
        tint_rgba: np.ndarray,
        count: int,
    ) -> None:
        cam_dx, cam_dy = self._cam_dx, self._cam_dy
        for i in range(count):
            x = float(positions_xy[i, 0]) + cam_dx
            y = float(positions_xy[i, 1]) + cam_dy
            width = max(1, int(sizes_wh[i, 0]))
            height = max(1, int(sizes_wh[i, 1]))
            self._draw_shape(
                int(kinds[i]), x, y, width, height,
                int(tint_rgba[i, 0]), int(tint_rgba[i, 1]), int(tint_rgba[i, 2]), int(tint_rgba[i, 3]),
            )

    def _draw_shape(
        self, shape: int, x: float, y: float, width: int, height: int, r: int, g: int, b: int, a: int
    ) -> None:
        """Desenha UMA forma em `(x, y)` -- textura real se `shape` tiver uma
        carregada via `load_texture` (ROADMAP M3), senao a forma primitiva
        RECT/CIRCLE/RING (ROADMAP M1, fallback). Compartilhado por `draw_batch`
        e `draw_effects` (o mesmo leque de formas/texturas serve sprites e
        efeitos)."""
        if a <= 0:
            return
        texture = self._textures.get(shape)
        if texture is not None:
            self._draw_texture(shape, texture, x, y, width, height, r, g, b, a)
            return
        surf = self._surface
        if a >= 255:                              # opaco: direto
            if shape == SHAPE_CIRCLE:
                pygame.draw.circle(surf, (r, g, b), (int(x), int(y)), max(1, width // 2))
            elif shape == SHAPE_RING:
                radius = max(1, width // 2)
                thickness = max(2, radius // 6)
                pygame.draw.circle(surf, (r, g, b), (int(x), int(y)), radius, thickness)
            else:
                pygame.draw.rect(surf, (r, g, b),
                                 (int(x - width / 2), int(y - height / 2), width, height))
        else:                                     # translucido
            tmp = pygame.Surface((width, height), pygame.SRCALPHA)
            if shape == SHAPE_CIRCLE:
                pygame.draw.circle(tmp, (r, g, b, a), (width // 2, height // 2), max(1, width // 2))
            elif shape == SHAPE_RING:
                radius = max(1, width // 2)
                thickness = max(2, radius // 6)
                pygame.draw.circle(tmp, (r, g, b, a), (width // 2, height // 2), radius, thickness)
            else:
                tmp.fill((r, g, b, a))
            surf.blit(tmp, (int(x - width / 2), int(y - height / 2)))

    def _draw_texture(
        self, shape: int, texture: pygame.Surface, x: float, y: float,
        width: int, height: int, r: int, g: int, b: int, a: int,
    ) -> None:
        """Desenha a textura `texture` (ja carregada por `load_texture` sob `shape`)
        escalada para `width`/`height`, com tint/alpha. A superficie ESCALADA (sem
        tint/alpha aplicado) e cacheada por `(shape, width, height)` -- mesmo idioma
        de tamanho-limitado-e-limpa-quando-cheio de `_text_cache` em `draw_text` --
        e NUNCA mutada em si; tint/alpha sempre operam sobre uma `.copy()` fresca,
        so quando de fato precisam ajustar algo (sprite opaco/sem tint reusa a
        superficie cacheada direto, sem nenhuma copia)."""
        cache_key = (shape, width, height)
        scaled = self._texture_scale_cache.get(cache_key)
        if scaled is None:
            if len(self._texture_scale_cache) >= _TEXTURE_SCALE_CACHE_MAX:
                self._texture_scale_cache.clear()
            scaled = pygame.transform.scale(texture, (width, height))
            self._texture_scale_cache[cache_key] = scaled

        needs_tint = (r, g, b) != (255, 255, 255)
        needs_alpha = a < 255
        if needs_tint or needs_alpha:
            scaled = scaled.copy()
            if needs_tint:
                scaled.fill((r, g, b, 255), special_flags=pygame.BLEND_RGBA_MULT)
            if needs_alpha:
                scaled.set_alpha(a)

        self._surface.blit(scaled, (int(x - width / 2), int(y - height / 2)))

    def draw_particles(
        self,
        positions_xy: np.ndarray,
        sizes: np.ndarray,
        tint_rgba: np.ndarray,
        count: int,
    ) -> None:
        """Desenha `count` particulas como circulos pequenos cheios, com blend
        ADITIVO (`pygame.BLEND_RGBA_ADD`) -- visualmente diferente do alpha-blend
        de `draw_batch`/`draw_effects`, tipico de faisca/explosao."""
        cam_dx, cam_dy = self._cam_dx, self._cam_dy
        surf = self._surface
        for i in range(count):
            a = int(tint_rgba[i, 3])
            if a <= 0:
                continue
            x = float(positions_xy[i, 0]) + cam_dx
            y = float(positions_xy[i, 1]) + cam_dy
            radius = max(1, int(sizes[i]) // 2)
            r, g, b = int(tint_rgba[i, 0]), int(tint_rgba[i, 1]), int(tint_rgba[i, 2])
            tmp = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
            pygame.draw.circle(tmp, (r, g, b, a), (radius, radius), radius)
            surf.blit(tmp, (int(x - radius), int(y - radius)), special_flags=pygame.BLEND_RGBA_ADD)

    def draw_field(
        self,
        rgb: np.ndarray,
        x: float,
        y: float,
        width: float,
        height: float,
        alpha: np.ndarray = None,
    ) -> None:
        """Um campo: cor interpolada, forma nao.

        `smoothscale` faz a bilinear da cor; a mascara de `alpha` sobe por
        `scale`, que e vizinho mais proximo -- e e essa diferenca que deixa a
        parede com aresta reta enquanto a luz sobre ela e lisa.

        As duas superficies de trabalho sao cacheadas por tamanho: um campo e
        desenhado todo frame, e alocar dois `Surface` por frame seria trocar o
        laco de `draw_batch` por pressao de GC.
        """
        target_w = max(1, int(width))
        target_h = max(1, int(height))
        left = int(float(x) + self._cam_dx)
        top = int(float(y) + self._cam_dy)

        colour = pygame.transform.smoothscale(
            pygame.surfarray.make_surface(rgb), (target_w, target_h))
        if alpha is None:
            self._surface.blit(colour, (left, top))
            return

        small = self._field_mask(alpha.shape)
        view = pygame.surfarray.pixels_alpha(small)
        view[:] = alpha
        del view                                  # `pixels_alpha` tranca a surface
        mask = pygame.transform.scale(small, (target_w, target_h))

        field = self._field_surface(target_w, target_h)
        field.fill((0, 0, 0, 0))
        field.blit(colour, (0, 0))
        target = pygame.surfarray.pixels_alpha(field)
        source = pygame.surfarray.pixels_alpha(mask)
        target[:] = source
        del target, source
        self._surface.blit(field, (left, top))

    def _field_mask(self, shape) -> pygame.Surface:
        cols, rows = int(shape[0]), int(shape[1])
        cached = self._field_masks.get((cols, rows))
        if cached is None:
            cached = pygame.Surface((cols, rows), pygame.SRCALPHA)
            self._field_masks[(cols, rows)] = cached
        return cached

    def _field_surface(self, width: int, height: int) -> pygame.Surface:
        cached = self._field_surfaces.get((width, height))
        if cached is None:
            cached = pygame.Surface((width, height), pygame.SRCALPHA)
            self._field_surfaces[(width, height)] = cached
        return cached

    def draw_ui_rect(self, x: float, y: float, w: float, h: float,
                     rgba: Tuple[int, int, int, int]) -> None:
        if rgba[3] >= 255:
            pygame.draw.rect(self._surface, rgba[:3],
                             (int(x), int(y), int(w), int(h)))
            return
        tmp = pygame.Surface((max(1, int(w)), max(1, int(h))), pygame.SRCALPHA)
        tmp.fill(rgba)
        self._surface.blit(tmp, (int(x), int(y)))

    def load_font(self, font_id: int, file_path: str) -> None:
        # O pygame-ce aceita abrir um arquivo que nao e fonte e so falha no
        # primeiro render; renderizar aqui faz o erro aparecer no carregamento.
        pygame.font.Font(file_path, 12).render("A", True, (0, 0, 0))
        self._font_paths[font_id] = file_path
        self._fonts = {k: f for k, f in self._fonts.items() if k[0] != font_id}
        self._text_cache = {k: s for k, s in self._text_cache.items() if k[3] != font_id}

    def _font(self, font_id: Optional[int], size: int) -> pygame.font.Font:
        if font_id not in self._font_paths:
            font_id = None  # id nunca carregado: fonte padrao, como em load_texture
        font = self._fonts.get((font_id, size))
        if font is None:
            if font_id is None:
                font = pygame.font.SysFont("consolas", size, bold=True)
            else:
                font = pygame.font.Font(self._font_paths[font_id], size)
            self._fonts[(font_id, size)] = font
        return font

    def draw_text(self, x: float, y: float, text: str, size: int,
                  rgba: Tuple[int, int, int, int],
                  anchor: str = "topleft",
                  font_id: Optional[int] = None) -> None:
        if not text:
            return
        if font_id not in self._font_paths:
            font_id = None
        font = self._font(font_id, size)
        key = (text, size, rgba[:3], font_id)
        rendered = self._text_cache.get(key)
        if rendered is None:
            if len(self._text_cache) >= _TEXT_CACHE_MAX:
                self._text_cache.clear()
            rendered = font.render(text, True, rgba[:3])
            self._text_cache[key] = rendered
        if rgba[3] < 255:
            rendered = rendered.copy()
            rendered.set_alpha(rgba[3])
        rect = rendered.get_rect()
        if anchor == "center":
            rect.center = (int(x), int(y))
        elif anchor == "topright":
            rect.topright = (int(x), int(y))
        else:
            rect.topleft = (int(x), int(y))
        self._surface.blit(rendered, rect)

    def _ui_target(self, rgba, left: float, top: float, right: float, bottom: float):
        """Superficie onde desenhar uma primitiva de UI e o deslocamento a
        subtrair das coordenadas. Opaca: a propria tela, sem deslocamento.
        Translucida: uma SRCALPHA do tamanho da caixa, composta por
        `_ui_commit`."""
        if rgba[3] >= 255:
            return self._surface, 0, 0
        ox, oy = int(math.floor(left)) - 1, int(math.floor(top)) - 1
        w = int(math.ceil(right)) - ox + 2
        h = int(math.ceil(bottom)) - oy + 2
        return pygame.Surface((max(1, w), max(1, h)), pygame.SRCALPHA), ox, oy

    def _ui_commit(self, target: pygame.Surface, ox: int, oy: int) -> None:
        if target is not self._surface:
            self._surface.blit(target, (ox, oy))

    def draw_ui_line(self, x1: float, y1: float, x2: float, y2: float,
                     rgba: Tuple[int, int, int, int], width: int = 1) -> None:
        pad = width / 2
        target, ox, oy = self._ui_target(rgba, min(x1, x2) - pad, min(y1, y2) - pad,
                                         max(x1, x2) + pad, max(y1, y2) + pad)
        a, b = (x1 - ox, y1 - oy), (x2 - ox, y2 - oy)
        if width <= 1:
            pygame.draw.aaline(target, rgba, a, b)
        else:
            pygame.draw.line(target, rgba, a, b, width)
        self._ui_commit(target, ox, oy)

    def draw_ui_circle(self, x: float, y: float, radius: float,
                       rgba: Tuple[int, int, int, int], width: int = 0) -> None:
        if radius <= 0:
            return
        target, ox, oy = self._ui_target(rgba, x - radius, y - radius, x + radius, y + radius)
        aacircle = getattr(pygame.draw, "aacircle", pygame.draw.circle)
        aacircle(target, rgba, (x - ox, y - oy), radius, width)
        self._ui_commit(target, ox, oy)

    def draw_ui_arc(self, x: float, y: float, radius: float,
                    start_rad: float, end_rad: float,
                    rgba: Tuple[int, int, int, int], width: int = 1) -> None:
        if radius <= 0:
            return
        target, ox, oy = self._ui_target(rgba, x - radius, y - radius, x + radius, y + radius)
        rect = pygame.Rect(0, 0, int(radius * 2), int(radius * 2))
        rect.center = (round(x - ox), round(y - oy))
        pygame.draw.arc(target, rgba, rect, start_rad, end_rad, max(1, width))
        self._ui_commit(target, ox, oy)

    def draw_ui_polygon(self, points: Sequence[Tuple[float, float]],
                        rgba: Tuple[int, int, int, int], width: int = 0) -> None:
        if len(points) < 3:
            return
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        target, ox, oy = self._ui_target(rgba, min(xs), min(ys), max(xs), max(ys))
        local = [(px - ox, py - oy) for px, py in points]
        if width == 0:
            pygame.draw.polygon(target, rgba, local)
            pygame.draw.aalines(target, rgba, True, local)  # borda lisa
        elif width == 1:
            pygame.draw.aalines(target, rgba, True, local)
        else:
            pygame.draw.polygon(target, rgba, local, width)
        self._ui_commit(target, ox, oy)

    def draw_ui_image(self, texture_id: int, x: float, y: float, *,
                      anchor: Tuple[float, float] = (0.5, 0.5), flip_x: bool = False,
                      alpha: int = 255, scale: float = 1.0) -> None:
        base = self._textures.get(texture_id)
        if base is None or alpha <= 0:
            return
        chave = ("ui", texture_id, flip_x, round(scale, 3))
        img = self._texture_scale_cache.get(chave)
        if img is None:  # espelhar e escalar uma vez so por variacao
            img = base
            if scale != 1.0:
                w = max(1, int(round(base.get_width() * scale)))
                h = max(1, int(round(base.get_height() * scale)))
                img = pygame.transform.smoothscale(img, (w, h))
            if flip_x:
                img = pygame.transform.flip(img, True, False)
            self._texture_scale_cache[chave] = img
        px = int(round(x - img.get_width() * anchor[0]))
        py = int(round(y - img.get_height() * anchor[1]))
        if alpha >= 255:
            self._surface.blit(img, (px, py))
        else:
            tmp = img.copy()
            tmp.set_alpha(int(alpha))
            self._surface.blit(tmp, (px, py))

    def _desenhista_ascii(self) -> DesenhistaAscii:
        if self._ascii is None:
            self._ascii = DesenhistaAscii()
        return self._ascii

    def draw_ascii(self, tela: TelaAscii, x: float = 0.0, y: float = 0.0,
                   tamanho: int = 16) -> None:
        self._desenhista_ascii().desenhar(self._surface, tela, x, y, tamanho)

    def ascii_cell_size(self, tamanho: int = 16) -> Optional[Tuple[int, int]]:
        return self._desenhista_ascii().celula(tamanho)

    def set_ascii_filter(self, filtro: Optional[FiltroAscii]) -> None:
        self._filtro_ascii = filtro

    def _aplicar_filtro_ascii(self) -> None:
        if self._filtro_ascii is not None:
            self._desenhista_ascii().filtrar(self._surface, self._filtro_ascii)

    def end_frame(self) -> None:
        self._aplicar_filtro_ascii()
        pygame.display.flip()

    def ler_quadro(self, destino: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
        """Copia a tela (a superficie de desenho, que no pygame continua com o quadro depois
        do `flip`, ja com o filtro ASCII se ligado). None antes de `initialize`."""
        superficie = self._surface
        if superficie is None:
            return None
        w, h = superficie.get_size()
        if destino is None:
            destino = np.empty((h, w, 3), np.uint8)
        elif destino.shape != (h, w, 3) or destino.dtype != np.uint8:
            raise ValueError(f"ler_quadro: destino deve ser ({h}, {w}, 3) uint8, nao {destino.shape} {destino.dtype}")
        if superficie.get_bytesize() in (3, 4):
            pixels = pygame.surfarray.pixels3d(superficie)  # vista (largura, altura, 3), sem copia
            try:
                np.copyto(destino, pixels.transpose(1, 0, 2))
            finally:
                del pixels  # destrava a superficie
        else:  # 8/16 bits: o pygame converte
            np.copyto(destino, pygame.surfarray.array3d(superficie).transpose(1, 0, 2))
        return destino

    def get_viewport_size(self) -> Tuple[int, int]:
        return (self._width, self._height)

    def shutdown(self) -> None:
        pygame.quit()
