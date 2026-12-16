# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
O painel do perfil por sistema: uma barra por sistema contra o quadro de 16,6 ms.

    perfil = world.enable_profiling()          # so no modo de desenvolvedor
    painel = ProfileOverlay(perfil)
    # numa tecla de desenvolvedor: painel.toggle()
    # a cada quadro, na camada de UI (fora dos sistemas):
    painel.update(dt)
    painel.draw(renderer)

O resumo (`SystemProfiler.stats`, que aloca) e o texto das linhas so sao refeitos
`refresh_hz` vezes por segundo; entre uma atualizacao e outra o painel redesenha o que ja
tem. Assim ele nao pesa no que mede.
"""
from __future__ import annotations

from typing import List, Tuple

from ouroboros.core.profiler import FRAME_BUDGET_MS, SystemProfiler
from ouroboros.interfaces.renderer import IRenderer

_FUNDO = (0, 0, 0, 170)
_TEXTO = (235, 235, 235, 255)
_BARRA_MEDIA = (90, 200, 120, 255)
_BARRA_PIOR = (230, 170, 60, 160)
_ESTOURO = (235, 80, 70, 255)


class ProfileOverlay:
    """Mostra media e pior de cada sistema. Comeca escondido."""

    def __init__(self, profiler: SystemProfiler, *, refresh_hz: float = 4.0, budget_ms: float = FRAME_BUDGET_MS,
                 width: float = 360.0, line_height: float = 16.0, text_size: int = 14) -> None:
        self.profiler = profiler
        self.visible = False
        self.budget_ms = float(budget_ms)
        self.width = float(width)
        self.line_height = float(line_height)
        self.text_size = int(text_size)
        self._intervalo = 1.0 / max(0.1, float(refresh_hz))
        self._acumulado = self._intervalo  # a primeira chamada ja monta as linhas
        self.lines: List[Tuple[str, float, float]] = []  # (texto, media_ms, pior_ms)

    def toggle(self) -> None:
        self.visible = not self.visible
        self._acumulado = self._intervalo

    def update(self, dt: float) -> None:
        """Conta o tempo; a cada 1/`refresh_hz` s refaz o resumo (so se estiver visivel)."""
        if not self.visible:
            return
        self._acumulado += dt
        if self._acumulado >= self._intervalo:
            self._acumulado = 0.0
            self.refresh()

    def refresh(self) -> None:
        total = self.profiler.total()
        linhas = [(f"total  {total.mean_ms:6.2f} ms  (pior {total.worst_ms:6.2f})", total.mean_ms, total.worst_ms)]
        for s in self.profiler.stats():
            linhas.append((f"{s.name[:22]:<22} {s.mean_ms:6.2f}  {s.worst_ms:6.2f}", s.mean_ms, s.worst_ms))
        self.lines = linhas

    def draw(self, renderer: IRenderer, x: float = 8.0, y: float = 8.0) -> None:
        if not self.visible or not self.lines:
            return
        alto = self.line_height * 2 * len(self.lines) + 8
        renderer.draw_ui_rect(x, y, self.width, alto, _FUNDO)
        escala = (self.width - 16) / self.budget_ms  # largura inteira = o quadro todo
        cy = y + 4
        for texto, media, pior in self.lines:
            renderer.draw_text(x + 8, cy, texto, self.text_size, _TEXTO)
            cy += self.line_height
            barra_y, barra_h = cy + 2, self.line_height - 6
            renderer.draw_ui_rect(x + 8, barra_y, min(pior * escala, self.width - 16), barra_h, _BARRA_PIOR)
            cor = _ESTOURO if media > self.budget_ms else _BARRA_MEDIA
            renderer.draw_ui_rect(x + 8, barra_y, min(media * escala, self.width - 16), barra_h, cor)
            cy += self.line_height
