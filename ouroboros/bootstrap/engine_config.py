# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""EngineConfig: configuracao imutavel de composicao, carregada de fontes externas (JSON/CLI)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional

from ouroboros.core.ascii import FiltroAscii


@dataclass(frozen=True)
class EngineConfig:
    """
    Configuracao de composicao do motor, lida de fora do codigo (ex.:
    arquivo JSON de configuracao ou argumentos de linha de comando)
    antes de `CompositionRoot` construir o `World` e os backends.
    Instanciada uma unica vez, fora do loop de gameplay.
    """

    window_width: int
    window_height: int
    window_title: str
    entity_capacity: int
    difficulty_path: str
    input_bindings_path: str
    renderer: str = "pygame"  # "pygame" (2D, CPU) ou "gl" (placa de video + 3D, ROADMAP M21)
    # Filtro ASCII ligado desde o inicio (ROADMAP M22). No JSON, `"ascii_filter": true` usa o
    # padrao e um objeto escolhe os campos de `FiltroAscii` (ex.: `{"tamanho_fonte": 10}`).
    # Ausente/false: desligado (como sempre foi).
    ascii_filter: Optional[FiltroAscii] = None
    # Canais de efeito simultaneos do mixer (no JSON, `"audio_channels": 48`). O pygame abre
    # com 8; a engine pede 32 para um nono som nao cortar os outros.
    audio_channels: int = 32
    # Passo fixo do `GameLoop` em segundos (no JSON, `"fixed_dt": 0.008333` para 120 passos por
    # segundo). Ausente/null: passo variavel, um `update` por quadro com o tempo real (como
    # sempre foi). Ver `GameLoop.set_fixed_step`.
    fixed_dt: Optional[float] = None

    @staticmethod
    def from_json(config_path: str) -> "EngineConfig":
        """Carrega e valida uma `EngineConfig` a partir de um arquivo JSON."""
        with open(config_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return EngineConfig(
            window_width=raw["window_width"],
            window_height=raw["window_height"],
            window_title=raw["window_title"],
            entity_capacity=raw["entity_capacity"],
            difficulty_path=raw["difficulty_path"],
            input_bindings_path=raw["input_bindings_path"],
            renderer=raw.get("renderer", "pygame"),
            ascii_filter=_filtro_ascii(raw.get("ascii_filter")),
            audio_channels=int(raw.get("audio_channels", 32)),
            fixed_dt=_fixed_dt(raw.get("fixed_dt")),
        )


def _fixed_dt(valor: Any) -> Optional[float]:
    if valor is None:
        return None
    dt = float(valor)
    if not dt > 0.0:
        raise ValueError(f"fixed_dt deve ser um numero positivo (segundos por passo), nao {valor!r}")
    return dt


def _filtro_ascii(valor: Any) -> Optional[FiltroAscii]:
    if not valor:
        return None
    if valor is True:
        return FiltroAscii()
    if isinstance(valor, dict):
        campos = dict(valor)
        if campos.get("area") is not None:
            campos["area"] = tuple(int(v) for v in campos["area"])
        return FiltroAscii(**campos)
    raise ValueError(f"ascii_filter deve ser true/false ou um objeto, nao {valor!r}")
