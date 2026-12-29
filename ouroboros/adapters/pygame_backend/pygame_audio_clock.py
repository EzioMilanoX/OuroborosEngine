# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Implementacao concreta de IAudioClock via pygame.mixer.music.get_pos()."""
from __future__ import annotations

from time import perf_counter

import pygame

from ouroboros.interfaces.audio_clock import IAudioClock

TAU_POSICAO_S = 0.08
"""Constante de tempo do alfa (posicao): `alfa = dt / TAU` por leitura. Maior = mais liso e
mais lento para acompanhar um salto de verdade (ver `CORRECAO_MAX_S`)."""
TAU_TAXA_S = 1.0
"""Constante de tempo do beta (velocidade): corrige devagar a taxa (relogio do dispositivo x
`perf_counter`), limitada a +-5%."""
CORRECAO_MAX_S = 0.020
"""Quanto do erro entra por leitura: o serrote do `get_pos()` fica em +-6 ms; um valor
estranho isolado puxa no maximo isto."""
DESCONTINUIDADE_S = 0.1
"""Erro acima disto nao e o serrote: e uma descontinuidade (engasgo do dispositivo, laco da
faixa). O filtro pula para a leitura crua -- para frente; para tras so passando disto."""


class PygameAudioClock(IAudioClock):
    """
    Implementacao de `IAudioClock` sobre `pygame.mixer.music.get_pos()`,
    com calibracao de latencia de saida.

    `pygame.mixer.music.get_pos()` retorna milissegundos desde a ultima
    chamada a `play()`, sempre reiniciando em 0 -- nao inclui um
    eventual `start_offset_seconds` passado a `play()`. Por isso
    `PygameAudioEngine.play_track` chama `_set_start_offset` nesta
    instancia para que `now_seconds()` reflita a posicao ABSOLUTA na
    faixa, nao apenas o tempo decorrido desde o inicio desta chamada de
    reproducao.

    `now_seconds()` so confia em `get_pos()` quando `is_playing()`
    (`get_busy()`) e verdadeiro. Isso NAO e defensivo por excesso de
    cautela: confirmado empiricamente que o driver "dummy" do SDL usado
    em testes headless deixa `get_pos()` com um valor positivo e
    crescente "sujo" mesmo depois de `stop()`/`pygame.quit()`/reinit do
    mixer, MESMO quando nada esta tocando (`get_busy()` volta
    corretamente a `False`, `get_pos()` nao). Sem esta guarda,
    `now_seconds()` de um clock que nunca tocou nada NESTA sessao mas
    roda no mesmo processo que ja tocou algo antes (comum em testes)
    reportaria um tempo de reproducao falso, positivo e crescente --
    quebrando o contrato de `IAudioClock` ("tempo REAL de reproducao,
    nunca um acumulador").

    PAUSA (ROADMAP M2): `now_seconds()` checa `self._is_paused` ANTES de
    consultar `is_playing()`/`get_pos()` -- confirmado empiricamente que,
    sob o driver dummy do SDL, `get_busy()` (logo `is_playing()`) volta
    `False` DURANTE uma pausa (`pygame.mixer.music.pause()`), embora
    `get_pos()` continue congelando corretamente no valor certo (nao e
    outro bug de driver como o do `stop()` acima -- so `get_busy()` que
    nao reflete "pausado" como "tocando"). Por isso `now_seconds()` nao
    pode depender de `is_playing()` continuar `True` durante a pausa;
    guarda o proprio valor congelado (`self._paused_at_seconds`) em vez
    disso.

    SUAVIZACAO: no pygame-ce o `get_pos()` e o audio ja misturado (contado a cada callback do
    dispositivo) mais os ms de `SDL_GetTicks` desde o ultimo callback. Medido nesta engine
    (WASAPI e DirectSound, 44,1 kHz, lendo a cada ~1,6 ms): resolucao de 1 ms, serrote de
    +-6 ms em volta da reta, e VOLTA no tempo ~14 vezes por segundo (media -7 ms, pior -9 ms)
    quando o callback chega e corrige a interpolacao. Lido a 60 Hz, o passo entre quadros varia
    com desvio de ~4,5 ms; a 144 Hz, volta para tras 10 vezes por segundo. Entre as leituras,
    um filtro alfa-beta sobre `perf_counter` (posicao + velocidade) segue a media do serrote
    (o mesmo atraso medio da leitura crua: a calibracao de latencia do jogo nao muda) e a saida
    nunca volta no tempo dentro de uma reproducao. A pausa congela no valor filtrado; ao
    retomar, a saida espera a leitura passar desse valor em vez de recuar.
    """

    def __init__(self) -> None:
        self._output_latency_seconds = 0.0
        self._playback_rate = 1.0
        self._start_offset_seconds = 0.0
        self._is_paused = False
        self._paused_at_seconds = 0.0
        self._rastreando = False   # o filtro tem estado valido (x, v, t)?
        self._x = 0.0              # posicao estimada (s)
        self._v = 1.0              # velocidade estimada (s de faixa por s de perf_counter)
        self._t = 0.0              # perf_counter da ultima leitura
        self._saida = float("-inf")  # a maior posicao ja devolvida: a saida nao volta abaixo dela

    def _set_start_offset(self, start_offset_seconds: float) -> None:
        """Chamado por `PygameAudioEngine.play_track` a cada novo `play()`: reproducao nova,
        o filtro e o piso recomecam."""
        self._start_offset_seconds = start_offset_seconds
        self._rastreando = False
        self._saida = float("-inf")

    def _pause(self) -> None:
        """Chamado por `PygameAudioEngine.pause_track`: congela `now_seconds()`
        no valor ATUAL (calculado antes de marcar como pausado)."""
        self._paused_at_seconds = self.now_seconds()
        self._is_paused = True

    def _resume(self) -> None:
        """Chamado por `PygameAudioEngine.resume_track`/`play_track`: limpa o
        estado de pausa -- `now_seconds()` volta a derivar de `get_pos()`, que
        ja continua corretamente de onde parou (confirmado empiricamente que
        `get_pos()` congela e retoma certo através de pause()/unpause()). O filtro recomeca
        da leitura crua; o piso (o valor congelado) fica."""
        self._is_paused = False
        self._rastreando = False

    def now_seconds(self) -> float:
        if self._is_paused:
            return self._paused_at_seconds
        if not self.is_playing():
            return 0.0
        pos_ms = pygame.mixer.music.get_pos()
        if pos_ms < 0:
            return 0.0
        return self._filtrar(self._start_offset_seconds + (pos_ms / 1000.0), perf_counter())

    def _filtrar(self, cru: float, agora: float) -> float:
        """Alfa-beta com ganhos proporcionais ao intervalo entre leituras (chamar varias vezes
        no mesmo quadro nao puxa mais forte) e saida que nunca volta. So floats: nao aloca."""
        if not self._rastreando:
            self._x = cru
            self._v = 1.0
            self._t = agora
            self._rastreando = True
        else:
            dt = agora - self._t
            self._t = agora
            previsto = self._x + self._v * dt
            erro = cru - previsto
            if erro > DESCONTINUIDADE_S or erro < -DESCONTINUIDADE_S:
                self._x, self._v = cru, 1.0
                if erro < 0.0:
                    self._saida = cru  # voltou de verdade (laco/troca): segue o cru
            else:
                if erro > CORRECAO_MAX_S:
                    erro = CORRECAO_MAX_S
                elif erro < -CORRECAO_MAX_S:
                    erro = -CORRECAO_MAX_S
                alfa = dt / TAU_POSICAO_S if dt < TAU_POSICAO_S else 1.0
                beta = dt / TAU_TAXA_S if dt < TAU_TAXA_S else 1.0
                self._x = previsto + alfa * erro
                v = self._v + beta * erro / TAU_POSICAO_S
                self._v = 0.95 if v < 0.95 else (1.05 if v > 1.05 else v)
        if self._x > self._saida:
            self._saida = self._x
        return self._saida

    def is_playing(self) -> bool:
        return bool(pygame.mixer.music.get_busy())

    def get_playback_rate(self) -> float:
        return self._playback_rate

    def get_output_latency_seconds(self) -> float:
        return self._output_latency_seconds

    def calibrate_latency(self, offset_seconds: float) -> None:
        self._output_latency_seconds = offset_seconds
