# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Implementacao nula de IRenderer, para testes headless e para o pipeline offline do Pilar 4."""
from __future__ import annotations

from typing import Optional, Tuple

import numpy as np

from ouroboros.interfaces.renderer import IRenderer


class NullRenderer(IRenderer):
    """
    Implementacao nula de `IRenderer` para testes headless (Pilar 5) e
    para o pipeline offline do Pilar 4, que nunca deve depender de
    video real. Nenhum metodo produz efeito colateral de janela/GPU.
    """

    def __init__(self) -> None:
        self._width = 0
        self._height = 0
        self.begin_frame_count = 0
        self.end_frame_count = 0
        self.draw_batch_calls = []
        self.draw_effects_calls = []
        self.draw_particles_calls = []
        self._loaded_textures = {}
        self._loaded_fonts = {}
        self._is_fullscreen = False
        self.camera_offset = (0.0, 0.0)
        self.ler_quadro_calls = 0

    def initialize(self, width: int, height: int, title: str) -> None:
        self._width = width
        self._height = height

    def set_fullscreen(self, enabled: bool) -> None:
        self._is_fullscreen = enabled

    def set_camera_offset(self, dx: float, dy: float) -> None:
        self.camera_offset = (dx, dy)

    def begin_frame(self) -> None:
        self.begin_frame_count += 1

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
        self.draw_batch_calls.append(count)

    def draw_effects(
        self,
        kinds: np.ndarray,
        positions_xy: np.ndarray,
        sizes_wh: np.ndarray,
        tint_rgba: np.ndarray,
        count: int,
    ) -> None:
        self.draw_effects_calls.append(count)

    def draw_particles(
        self,
        positions_xy: np.ndarray,
        sizes: np.ndarray,
        tint_rgba: np.ndarray,
        count: int,
    ) -> None:
        self.draw_particles_calls.append(count)

    def load_texture(self, texture_id: int, file_path: str) -> None:
        self._loaded_textures[texture_id] = file_path

    def load_font(self, font_id: int, file_path: str) -> None:
        self._loaded_fonts[font_id] = file_path

    def end_frame(self) -> None:
        self.end_frame_count += 1

    def ler_quadro(self, destino: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
        """Um quadro preto do tamanho de `initialize` (nada e desenhado de verdade); None antes
        de `initialize`. Serve para testar a gravacao de quadros sem janela."""
        self.ler_quadro_calls += 1
        w, h = self._width, self._height
        if w <= 0 or h <= 0:
            return None
        if destino is None:
            return np.zeros((h, w, 3), np.uint8)
        if destino.shape != (h, w, 3) or destino.dtype != np.uint8:
            raise ValueError(f"ler_quadro: destino deve ser ({h}, {w}, 3) uint8, nao {destino.shape} {destino.dtype}")
        destino.fill(0)
        return destino

    def get_viewport_size(self) -> Tuple[int, int]:
        return (self._width, self._height)

    def shutdown(self) -> None:
        pass
