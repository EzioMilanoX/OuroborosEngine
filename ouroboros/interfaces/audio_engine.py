# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Contrato de reproducao de audio/efeitos sonoros (IAudioEngine)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Dict

from ouroboros.interfaces.audio_clock import IAudioClock

AUDIO_CATEGORIES = ("master", "music", "sfx", "ui")
"""Categorias de volume: `master` multiplica todas; `music` vale para a faixa; todo som e
`sfx` ate o banco (ou `set_sound_category`) dizer que e `ui`."""
DEFAULT_SOUND_CATEGORY = "sfx"


class AudioMix:
    """Os volumes por categoria e a categoria de cada som -- a conta que todo backend faz
    igual, separada para nao repetir. Sem pygame: so numeros."""

    def __init__(self) -> None:
        self.volumes: Dict[str, float] = {c: 1.0 for c in AUDIO_CATEGORIES}
        self.sound_categories: Dict[str, str] = {}

    @staticmethod
    def check_category(category: str) -> str:
        if category not in AUDIO_CATEGORIES:
            raise ValueError(f"categoria de audio desconhecida {category!r} (validas: {list(AUDIO_CATEGORIES)})")
        return category

    def set_volume(self, category: str, volume: float) -> None:
        self.volumes[self.check_category(category)] = max(0.0, min(1.0, float(volume)))

    def set_sound_category(self, sound_id: str, category: str) -> None:
        self.sound_categories[sound_id] = self.check_category(category)

    def sound_gain(self, sound_id: str) -> float:
        """Quanto o som toca: geral x categoria dele."""
        v = self.volumes
        return v["master"] * v[self.sound_categories.get(sound_id, DEFAULT_SOUND_CATEGORY)]

    def music_gain(self) -> float:
        return self.volumes["master"] * self.volumes["music"]


class IAudioEngine(ABC):
    """
    Contrato de reproducao de audio/efeitos sonoros. Recebe apenas
    identificadores/caminhos e valores primitivos -- nunca objetos de
    jogo ou tipos de uma biblioteca de audio concreta.
    """

    @abstractmethod
    def load_track(self, track_id: str, file_path: str) -> None:
        """Carrega a faixa musical `file_path` sob o identificador `track_id`, fora do loop de gameplay."""
        ...

    @abstractmethod
    def play_track(self, track_id: str, start_offset_seconds: float = 0.0, loop: bool = False) -> None:
        """Inicia a reproducao de `track_id` e (re)inicializa o `IAudioClock` retornado por `get_clock()`."""
        ...

    @abstractmethod
    def stop_track(self, track_id: str) -> None:
        """Interrompe a reproducao de `track_id`, se estiver tocando."""
        ...

    @abstractmethod
    def pause_track(self, track_id: str) -> None:
        """Pausa a reproducao de `track_id` (se for a faixa atual) SEM resetar a
        posicao -- `get_clock().now_seconds()` congela no valor exato do momento
        da pausa ate `resume_track` (ROADMAP M2 -- pilha de cenas/pausa)."""
        ...

    @abstractmethod
    def resume_track(self, track_id: str) -> None:
        """Retoma `track_id` (se for a faixa atual e estiver pausada) exatamente de
        onde parou -- `get_clock().now_seconds()` volta a avancar a partir do valor
        congelado por `pause_track`, nunca de um reset."""
        ...

    @abstractmethod
    def load_sound(self, sound_id: str, file_path: str) -> None:
        """Pre-carrega e cacheia `file_path` como um efeito sonoro curto sob o
        nome `sound_id`, fora do loop de gameplay -- espelha `load_track`, mas
        para uma amostra ONE-SHOT (`play_one_shot`), nao uma faixa em stream.
        Da a uma amostra baseada em arquivo um nome amigavel, simetrico ao que
        `register_tone` ja permite para um som sintetizado."""
        ...

    @abstractmethod
    def play_one_shot(self, sound_id: str, volume: float = 1.0) -> None:
        """Dispara um efeito sonoro curto identificado por `sound_id`, sem afetar `get_clock()`."""
        ...

    def play_spatial(self, sound_id: str, volume: float = 1.0, pan: float = 0.0, abafar: float = 0.0) -> None:
        """Como `play_one_shot`, com o som vindo de um lado: `pan` -1 (todo na esquerda) a
        1 (todo na direita) -- a pista de onde algo esta, sem precisar ver (ROADMAP M21).
        `abafar` 0 (limpo) a 1 (atras da parede, debaixo d'agua): o som perde o agudo.

        O abafado e o atraso entre as orelhas so valem para som passado antes por
        `preparar_espacial` (as variantes saem prontas do carregamento; tocar nao calcula
        nada). Som nao preparado toca so com o `pan` de volume. Default: ignora `pan` e
        `abafar`."""
        self.play_one_shot(sound_id, volume)

    def preparar_espacial(self, sound_id: str) -> None:
        """Calcula, fora do loop de jogo, as variantes de `sound_id` (ja carregado por
        `load_sound`/`register_tone`) que `play_spatial` usa: os niveis de abafado e o atraso
        entre as orelhas. Custa memoria (varias copias do som): chame so para os sons que
        vem de um lugar do mundo. O banco JSON chama com `"spatial": true`. Recarregar o
        som refaz as variantes. Default: no-op."""

    @abstractmethod
    def get_clock(self) -> IAudioClock:
        """Retorna o `IAudioClock` associado a faixa musical atualmente em reproducao."""
        ...

    # ------------------------------------------------------------------
    # Volume da faixa (ROADMAP M17): NAO-abstrato com default no-op, como
    # `register_tone` — backends existentes continuam validos. O volume dos
    # efeitos ja e por disparo (`play_one_shot(volume=...)`); a faixa em
    # stream nao tinha como baixar.
    # ------------------------------------------------------------------

    def set_track_volume(self, volume: float) -> None:
        """Volume da faixa musical, de 0.0 (mudo) a 1.0 (cheio); vale para a
        faixa atual e para as proximas `play_track`. Valores fora do intervalo
        sao limitados. Default: no-op."""

    # ------------------------------------------------------------------
    # Volume por categoria (tela de opcoes): NAO-abstrato. `master`, `music`,
    # `sfx` e `ui` (`AUDIO_CATEGORIES`), multiplicados: o som toca com
    # volume do disparo x categoria x geral; a faixa com
    # `set_track_volume` x `music` x `master`.
    # ------------------------------------------------------------------

    def set_volume(self, category: str, volume: float) -> None:
        """Volume de uma categoria, de 0.0 a 1.0 (limitado); `ValueError` para categoria
        desconhecida. Vale para a faixa atual e para os proximos disparos. Default: no-op."""

    def get_volume(self, category: str) -> float:
        """O volume guardado da categoria. Default: 1.0."""
        return 1.0

    def set_sound_category(self, sound_id: str, category: str) -> None:
        """Em que categoria um som toca (sem isto, `sfx`). O banco JSON chama com o campo
        `"category"`. Default: no-op."""

    # ------------------------------------------------------------------
    # SFX procedural (ROADMAP M4): metodo NAO-abstrato com default no-op —
    # permite jogos sem assets de audio sintetizarem efeitos curtos.
    # Chamado na composicao/cena (fora do loop de gameplay).
    # ------------------------------------------------------------------

    def register_tone(self, sound_id: str, kind: str = "square",
                      freq: float = 440.0, duration: float = 0.12) -> None:
        """Sintetiza e registra um efeito curto sob `sound_id`, tocavel
        depois via `play_one_shot`. `kind`: square | noise | sweep | zap.
        Default: no-op (backends sem suporte ignoram)."""
