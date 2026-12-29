# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Implementacao concreta de IAudioEngine sobre pygame.mixer."""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np
import pygame

from ouroboros.adapters.pygame_backend.pygame_audio_clock import PygameAudioClock
from ouroboros.interfaces.audio_clock import IAudioClock
from ouroboros.interfaces.audio_engine import AudioMix, IAudioEngine


CANAIS_PADRAO = 32
"""Canais de efeito simultaneos. O pygame abre com 8: com muitos sons ao mesmo tempo, o nono
corta um dos que estao tocando (ou nao toca)."""

CORTES_ABAFAR_HZ = (4000.0, 1600.0, 700.0)
"""Os niveis de `play_spatial(abafar=...)`, do menos ao mais abafado: frequencia de corte de
um passa-baixa de dois polos. Chute: 4 kHz e uma porta entreaberta ou mato; 1,6 kHz uma parede
fina; 700 Hz a parede grossa ou debaixo d'agua (o mesmo filtro do abafado do TerrorPS1, k=0,18
duas vezes a 22050 Hz). `abafar` vai ao nivel mais perto: 0 limpo, 1/3, 2/3 e 1."""

ATRASO_MAX_ORELHAS_S = 0.00065
"""Diferenca maxima de chegada entre as orelhas (som todo de um lado): ~0,65 ms, 29 amostras
a 44,1 kHz. A orelha do lado oposto ao som ouve atrasado."""

DEGRAUS_ATRASO_PADRAO = 2
"""Degraus do atraso por lado (0 = sem atraso entre orelhas). Com 2: |pan| ate 0,25 sem atraso,
ate 0,75 meio atraso, acima disso o atraso todo. Cada degrau a mais custa mais uma copia do som
por nivel de abafado e por lado."""


def nucleo_passa_baixa(corte_hz: float, taxa: int, polos: int = 2) -> np.ndarray:
    """O nucleo (FIR) de `polos` filtros de um polo em serie, `y += k * (x - y)`, com
    `k = 1 - exp(-2 pi corte / taxa)`: a resposta ao impulso `k (1-k)^n`, cortada quando cai
    abaixo de 1e-4 e normalizada para ganho 1 no grave. Convolucao em vez do laco amostra a
    amostra: o mesmo som, em C (o laco em Python levaria segundos por som)."""
    k = 1.0 - math.exp(-2.0 * math.pi * min(corte_hz, 0.45 * taxa) / taxa)
    n = min(4096, int(math.ceil(math.log(1e-4) / math.log(1.0 - k))) + 1) if k < 1.0 else 1
    h = k * (1.0 - k) ** np.arange(n, dtype=np.float64)
    h /= h.sum()
    nucleo = h
    for _ in range(polos - 1):
        nucleo = np.convolve(nucleo, h)
    return nucleo


def passa_baixa(amostras: np.ndarray, corte_hz: float, taxa: int, polos: int = 2) -> np.ndarray:
    """`amostras` (n,) ou (n, canais) filtradas, em float64, com a cauda do filtro no fim
    (n + len(nucleo) - 1 amostras). So NumPy, sem scipy. Fora do loop de jogo: aloca."""
    nucleo = nucleo_passa_baixa(corte_hz, taxa, polos)
    x = np.asarray(amostras, dtype=np.float64)
    if x.ndim == 1:
        return np.convolve(x, nucleo)
    return np.stack([np.convolve(x[:, c], nucleo) for c in range(x.shape[1])], axis=1)


def atrasar_orelha(amostras: np.ndarray, atraso: int, canal: int) -> np.ndarray:
    """Copia estereo de `amostras` (n, canais) com o `canal` (0 esquerda, 1 direita) atrasado
    `atraso` amostras; o resultado tem n + atraso amostras (nenhuma cauda cortada)."""
    n = amostras.shape[0]
    saida = np.zeros((n + atraso,) + amostras.shape[1:], dtype=amostras.dtype)
    saida[:n] = amostras
    if atraso > 0:
        saida[:, canal] = 0
        saida[atraso:atraso + n, canal] = amostras[:, canal]
    return saida


def _para_formato(amostras: np.ndarray, dtype: np.dtype) -> np.ndarray:
    """Float de volta ao formato do mixer, saturando nos inteiros."""
    if np.issubdtype(dtype, np.integer):
        info = np.iinfo(dtype)
        amostras = np.clip(np.rint(amostras), info.min, info.max)
    return np.ascontiguousarray(amostras.astype(dtype))


class PygameAudioEngine(IAudioEngine):
    """
    Implementacao de `IAudioEngine` sobre `pygame.mixer`/`pygame.mixer.music`.

    `play_one_shot` trata `sound_id` como o CAMINHO do arquivo de efeito
    sonoro (a ABC `IAudioEngine` nao define um `load_sound` separado de
    `load_track`); sons carregados sao cacheados por `sound_id` para
    nao recarregar o arquivo a cada disparo.

    SOM ESPACIAL: as variantes de `preparar_espacial` sao `Sound`s prontos, uma copia por
    (nivel de abafado, degrau de atraso); `play_spatial` so escolhe uma. Limites:
    * memoria: com o padrao (3 niveis, 2 degraus por lado) sao 19 copias novas por som
      preparado -- 1 s de efeito a 44,1 kHz estereo (176 KB) vira ~3,3 MB. Prepare so o que
      vem de um lugar do mundo;
    * canais: cada disparo, espacial ou nao, ocupa UM canal do mixer enquanto toca (as
      variantes nao gastam canal a mais). Com os `CANAIS_PADRAO` (32) ocupados, o disparo
      seguinte nao toca (nao corta ninguem). Um jogo com muitos sons espaciais longos sobe
      `canais` (ou `EngineConfig.audio_channels`);
    * mixer mono: sem orelhas, so os niveis de abafado.
    Os disparos procuram canal livre na lista de `Channel`s guardada (sem criar objeto por
    disparo) e nao respeitam `pygame.mixer.set_reserved`.
    """

    def __init__(self, canais: int = CANAIS_PADRAO, niveis_abafar: Tuple[float, ...] = CORTES_ABAFAR_HZ,
                 degraus_atraso: int = DEGRAUS_ATRASO_PADRAO) -> None:
        """Cria o `PygameAudioClock` interno retornado por `get_clock()` e garante pelo menos
        `canais` canais de efeito (nunca diminui: se o jogo ja abriu mais, ficam os dele).
        `niveis_abafar` (cortes em Hz, do menos ao mais abafado) e `degraus_atraso` (por lado)
        dizem quantas variantes `preparar_espacial` calcula: (niveis + 1) x (2 x degraus + 1)
        copias de cada som preparado, contando o original."""
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        if pygame.mixer.get_num_channels() < canais:
            pygame.mixer.set_num_channels(canais)
        self._clock = PygameAudioClock()
        self._loaded_tracks = {}
        self._current_track_id = None
        self._sounds = {}
        self._track_volume = 1.0
        self.mix = AudioMix()
        self._cortes_abafar = tuple(float(c) for c in niveis_abafar)
        self._niveis = len(self._cortes_abafar)
        self._degraus = max(0, int(degraus_atraso))
        self._espaciais: Dict[str, Tuple[Tuple[pygame.mixer.Sound, ...], ...]] = {}
        self._canais: List[pygame.mixer.Channel] = []
        self._canais_do_mixer()

    def load_track(self, track_id: str, file_path: str) -> None:
        self._loaded_tracks[track_id] = file_path

    def play_track(self, track_id: str, start_offset_seconds: float = 0.0, loop: bool = False) -> None:
        file_path = self._loaded_tracks[track_id]
        pygame.mixer.music.load(file_path)
        pygame.mixer.music.set_volume(self._track_volume * self.mix.music_gain())  # carregar outra faixa pode resetar
        pygame.mixer.music.play(loops=-1 if loop else 0, start=start_offset_seconds)
        self._clock._set_start_offset(start_offset_seconds)
        self._clock._resume()  # limpa qualquer estado de pausa remanescente de uma reproducao anterior
        self._current_track_id = track_id

    def stop_track(self, track_id: str) -> None:
        if self._current_track_id == track_id:
            pygame.mixer.music.stop()
            self._current_track_id = None

    def pause_track(self, track_id: str) -> None:
        if self._current_track_id == track_id:
            pygame.mixer.music.pause()
            self._clock._pause()

    def resume_track(self, track_id: str) -> None:
        if self._current_track_id == track_id:
            pygame.mixer.music.unpause()
            self._clock._resume()

    def set_track_volume(self, volume: float) -> None:
        self._track_volume = max(0.0, min(1.0, float(volume)))
        pygame.mixer.music.set_volume(self._track_volume * self.mix.music_gain())

    def set_volume(self, category: str, volume: float) -> None:
        self.mix.set_volume(category, volume)
        if category in ("master", "music"):
            pygame.mixer.music.set_volume(self._track_volume * self.mix.music_gain())

    def get_volume(self, category: str) -> float:
        return self.mix.volumes[AudioMix.check_category(category)]

    def set_sound_category(self, sound_id: str, category: str) -> None:
        self.mix.set_sound_category(sound_id, category)

    def load_sound(self, sound_id: str, file_path: str) -> None:
        self._sounds[sound_id] = pygame.mixer.Sound(file_path)
        self._refazer_espacial(sound_id)

    # ------------------------------------------------------------------ canais

    def _canais_do_mixer(self) -> List[pygame.mixer.Channel]:
        """Os objetos `Channel` criados uma vez: `Sound.play()` cria um objeto novo a cada
        disparo; tocar num canal guardado nao aloca. Refaz a lista se o jogo mudou o numero
        de canais (uma vez, fora do caminho normal)."""
        n = pygame.mixer.get_num_channels()
        if len(self._canais) != n:
            self._canais = [pygame.mixer.Channel(i) for i in range(n)]
        return self._canais

    def _canal_livre(self) -> Optional[pygame.mixer.Channel]:
        """O primeiro canal parado (o mesmo criterio do `Sound.play()`); None se todos tocam.
        Nao respeita `set_reserved`: canal reservado pelo jogo precisa estar tocando."""
        for canal in self._canais_do_mixer():
            if not canal.get_busy():
                return canal
        return None

    def play_one_shot(self, sound_id: str, volume: float = 1.0) -> None:
        sound = self._sounds.get(sound_id)
        if sound is None:
            sound = pygame.mixer.Sound(sound_id)
            self._sounds[sound_id] = sound
        sound.set_volume(volume * self.mix.sound_gain(sound_id))
        canal = self._canal_livre()
        if canal is not None:  # sem canal livre, o som so nao toca
            canal.play(sound)
            canal.set_volume(1.0)  # tira o pan que um play_spatial anterior deixou neste canal

    def play_spatial(self, sound_id: str, volume: float = 1.0, pan: float = 0.0, abafar: float = 0.0) -> None:
        """O lado vem do volume por orelha (`pan`) e, nos sons preparados, tambem do atraso da
        orelha oposta; `abafar` escolhe o nivel de abafado mais perto. So escolhe uma variante
        ja pronta e toca num canal guardado: nao aloca."""
        pan = -1.0 if pan < -1.0 else (1.0 if pan > 1.0 else pan)
        variantes = self._espaciais.get(sound_id)
        if variantes is None:
            sound = self._sounds.get(sound_id)
            if sound is None:
                return
        else:
            nivel = int(abafar * self._niveis + 0.5)
            nivel = 0 if nivel < 0 else (self._niveis if nivel > self._niveis else nivel)
            degraus = (len(variantes[0]) - 1) // 2  # 0 no mixer mono
            passo = int((pan if pan >= 0.0 else -pan) * degraus + 0.5)
            sound = variantes[nivel][degraus + passo if pan > 0.0 else degraus - passo]
        canal = self._canal_livre()
        if canal is None:  # sem canal livre, o som so nao toca
            return
        sound.set_volume(1.0)  # o volume do play_one_shot fica no Sound; aqui vale o do canal
        canal.play(sound)
        volume *= self.mix.sound_gain(sound_id)
        canal.set_volume(volume * min(1.0, 1.0 - pan), volume * min(1.0, 1.0 + pan))

    # ------------------------------------------------------------------ variantes espaciais

    def preparar_espacial(self, sound_id: str) -> None:
        """Calcula e guarda as variantes de `sound_id`: `[nivel][lado]`, com nivel 0 (limpo)
        a `len(niveis_abafar)` e lado de `-degraus` (som a esquerda: orelha direita atrasada)
        a `+degraus`. A variante (0, 0) e o proprio som. Aloca: so no carregamento."""
        if sound_id not in self._sounds:
            raise KeyError(f"som {sound_id!r} nao carregado: chame load_sound/register_tone antes")
        self._espaciais[sound_id] = self._variantes(self._sounds[sound_id])

    def _refazer_espacial(self, sound_id: str) -> None:
        if sound_id in self._espaciais:
            self.preparar_espacial(sound_id)

    def _variantes(self, sound: pygame.mixer.Sound) -> Tuple[Tuple[pygame.mixer.Sound, ...], ...]:
        taxa, _fmt, canais = pygame.mixer.get_init()
        original = pygame.sndarray.array(sound)
        degraus = self._degraus if canais >= 2 and original.ndim == 2 else 0  # mono: sem orelhas
        atraso_max = int(round(ATRASO_MAX_ORELHAS_S * taxa))
        tabela = []
        for nivel in range(self._niveis + 1):
            base = original if nivel == 0 else _para_formato(
                passa_baixa(original, self._cortes_abafar[nivel - 1], taxa), original.dtype)
            linha = []
            for lado in range(-degraus, degraus + 1):
                if nivel == 0 and lado == 0:
                    linha.append(sound)
                    continue
                atraso = int(round(abs(lado) * atraso_max / degraus)) if degraus else 0
                # som a direita (lado > 0) chega antes na direita: atrasa a esquerda (canal 0)
                amostras = atrasar_orelha(base, atraso, 0 if lado > 0 else 1) if atraso else base
                linha.append(pygame.sndarray.make_sound(np.ascontiguousarray(amostras)))
            tabela.append(tuple(linha))
        return tuple(tabela)

    def get_clock(self) -> IAudioClock:
        return self._clock

    def register_tone(self, sound_id: str, kind: str = "square",
                      freq: float = 440.0, duration: float = 0.12) -> None:
        """SFX procedural (ROADMAP M4): sintetiza a forma de onda com
        NumPy e registra como Sound — nenhum arquivo de audio necessario.
        Chamar na composicao (aloca), nunca no loop de gameplay."""
        init = pygame.mixer.get_init()
        if init is None:
            pygame.mixer.init()
            init = pygame.mixer.get_init()
        sample_rate, _fmt, channels = init
        n = max(1, int(sample_rate * duration))
        t = np.arange(n, dtype=np.float32) / sample_rate
        env = np.exp(-t * (5.0 / max(duration, 1e-3)))     # decaimento
        if kind == "noise":
            base = np.random.default_rng(hash(sound_id) & 0xFFFF).uniform(
                -1.0, 1.0, n).astype(np.float32)
        elif kind == "sweep":                              # desce (explosao)
            f = freq * (1.0 - 0.7 * t / max(duration, 1e-3))
            base = np.sign(np.sin(2 * np.pi * np.cumsum(f) / sample_rate))
        elif kind == "zap":                                # sobe (EMP)
            f = freq * (1.0 + 2.5 * t / max(duration, 1e-3))
            base = np.sin(2 * np.pi * np.cumsum(f) / sample_rate)
        else:                                              # square
            base = np.sign(np.sin(2 * np.pi * freq * t))
        wave = (base * env * 0.5 * 32767).astype(np.int16)
        if channels > 1:
            wave = np.repeat(wave[:, None], channels, axis=1)
        self._sounds[sound_id] = pygame.sndarray.make_sound(
            np.ascontiguousarray(wave))
        self._refazer_espacial(sound_id)
