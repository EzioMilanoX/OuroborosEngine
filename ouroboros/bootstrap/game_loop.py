# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Laco principal do jogo: input -> simulacao -> renderizacao, sem logica de gameplay propria."""
from __future__ import annotations

import math
import time
from typing import Callable, List, Optional

from ouroboros.bootstrap.scene import GameplayScene, IScene
from ouroboros.core.world import World
from ouroboros.interfaces.audio_engine import IAudioEngine
from ouroboros.interfaces.input_provider import IInputProvider
from ouroboros.interfaces.renderer import IRenderer


MAX_DELTA_TIME_SECONDS: float = 0.1
"""Teto absoluto pro `delta_time` computado por `run()` (ROADMAP M12 --
achado da critica: um pico de tempo real entre dois frames -- janela
arrastada, pausa de GC, stall de disco, tudo rotineiro no Windows -- geraria
um `delta_time` gigante sem isso, e qualquer entidade com `PhysicsSystem`
poderia atravessar geometria solida num unico passo de integracao, sem
`TileCollisionSystem` nunca ver a sobreposicao intermediaria. Antes do M12
(colisao real contra tiles) isso so degradava deteccao de um frame; a partir
dele vira "atravessar o chao pra sempre" -- um bug de correcao dura, nao so
cosmetico. 0.1s (chao de ~10fps) e generoso o bastante pra nao truncar um
frame real lento, mas pequeno o bastante pra nunca mover uma entidade mais
de uma fracao de celula tipica num unico passo."""

MAX_ACCUMULATED_SECONDS: float = 0.25
"""Teto do acumulador no passo fixo (`FixedStep`). Um pico de tempo real (janela arrastada,
disco) entra no acumulador so ate aqui: o resto e descartado, e o jogo "pula" esse tempo em
vez de tentar simular segundos de uma vez."""


class FixedStep:
    """
    Acumulador de passo fixo: converte o tempo real de cada quadro em zero ou mais passos de
    `step_seconds` (o "Fix Your Timestep" de sempre). Aritmetica pura, sem relogio e sem
    alocar: serve ao `GameLoop` (com `fixed_dt`) e a quem precisa do mesmo acumulador dentro
    de uma cena (a fita do eco do Penumbra, por exemplo).

    Dois tetos para uma maquina lenta nao entrar em espiral (cada passo custa tempo, que vira
    mais passos no quadro seguinte, que custam mais tempo...):

    * o acumulador nunca passa de `max_accumulated_seconds` (padrao 0,25 s): o que sobrar de
      um pico e descartado (`dropped_seconds` conta quanto);
    * um quadro roda no maximo `max_steps_per_frame` passos (padrao: os que cabem em
      `MAX_DELTA_TIME_SECONDS`, o mesmo teto de 0,1 s por quadro do passo variavel). O que nao
      coube fica no acumulador para os quadros seguintes -- ainda limitado pelo teto acima --
      e uma maquina que nao da conta so deixa o jogo mais lento, sem travar.

    Uso, a cada quadro:

        passos = fixo.advance(tempo_real_do_quadro)
        for _ in range(passos):
            world.step(fixo.step_seconds)
        desenhar(alpha=fixo.alpha)   # fracao de passo ainda no acumulador, de 0 a 1
    """

    def __init__(
        self,
        step_seconds: float,
        max_accumulated_seconds: float = MAX_ACCUMULATED_SECONDS,
        max_steps_per_frame: Optional[int] = None,
    ) -> None:
        if not step_seconds > 0.0:
            raise ValueError(f"FixedStep: step_seconds deve ser positivo, nao {step_seconds!r}")
        if not max_accumulated_seconds >= step_seconds:
            raise ValueError("FixedStep: max_accumulated_seconds deve caber pelo menos um passo")
        if max_steps_per_frame is None:
            max_steps_per_frame = max(1, math.ceil(MAX_DELTA_TIME_SECONDS / step_seconds - 1e-9))
        if max_steps_per_frame < 1:
            raise ValueError(f"FixedStep: max_steps_per_frame deve ser >= 1, nao {max_steps_per_frame!r}")
        self._step = float(step_seconds)
        self._max_accumulated = float(max_accumulated_seconds)
        self._max_steps = int(max_steps_per_frame)
        # tolerancia de arredondamento: 1/60 somado 60 vezes nao da 1.0 exato
        self._epsilon = self._step * 1e-6
        self._accumulator = 0.0
        self._steps_last_frame = 0
        self.dropped_seconds = 0.0
        """Tempo real descartado pelo teto do acumulador, desde a criacao ou o ultimo `reset()`."""

    @property
    def step_seconds(self) -> float:
        """A duracao de um passo (o `delta_time` que a simulacao recebe)."""
        return self._step

    @property
    def max_steps_per_frame(self) -> int:
        return self._max_steps

    @property
    def max_accumulated_seconds(self) -> float:
        return self._max_accumulated

    @property
    def accumulated_seconds(self) -> float:
        """Tempo real ainda nao simulado (o que sobrou do ultimo `advance`)."""
        return self._accumulator

    @property
    def steps_last_frame(self) -> int:
        """Quantos passos o ultimo `advance` mandou rodar."""
        return self._steps_last_frame

    @property
    def alpha(self) -> float:
        """Quanto do proximo passo ja passou, de 0 a 1: para desenhar entre o estado anterior e
        o atual (`anterior + (atual - anterior) * alpha`). Fica em 1 quando o teto de passos
        deixou tempo acumulado (desenhar o estado mais novo)."""
        a = self._accumulator / self._step
        return 1.0 if a > 1.0 else a

    def advance(self, frame_seconds: float) -> int:
        """Soma o tempo real do quadro e devolve quantos passos rodar agora (ja descontados do
        acumulador). Tempo negativo conta como zero."""
        if frame_seconds > 0.0:
            acc = self._accumulator + frame_seconds
            if acc > self._max_accumulated:
                self.dropped_seconds += acc - self._max_accumulated
                acc = self._max_accumulated
        else:
            acc = self._accumulator
        steps = int((acc + self._epsilon) // self._step)
        if steps > self._max_steps:
            steps = self._max_steps
        acc -= steps * self._step
        self._accumulator = acc if acc > 0.0 else 0.0
        self._steps_last_frame = steps
        return steps

    def reset(self) -> None:
        """Zera o acumulador (ao trocar de fase, ao voltar de uma pausa longa)."""
        self._accumulator = 0.0
        self._steps_last_frame = 0
        self.dropped_seconds = 0.0


class GameLoop:
    """
    Laco de frame que conecta `IInputProvider`, `World` e `IRenderer` --
    a unica classe que "conhece" os tres ao mesmo tempo fora de
    `CompositionRoot`. Nao contem regra de gameplay: isso vive nos
    `ISystem` registrados no `World` (via a `GameplayScene` padrao) ou
    em `IScene`s adicionais empilhadas por um produto (ROADMAP M2).
    """

    def __init__(
        self,
        world: World,
        renderer: IRenderer,
        input_provider: IInputProvider,
        audio_engine: IAudioEngine,
        target_fps: int = 60,
        fixed_dt: Optional[float] = None,
        max_steps_per_frame: Optional[int] = None,
    ) -> None:
        """Guarda as dependencias ja construidas por `CompositionRoot` e empilha
        uma `GameplayScene` como base da pilha de cenas -- a pilha nunca fica vazia.

        `fixed_dt` (ex.: `1 / 120`): liga o passo fixo (ver `set_fixed_step`). `None`, o padrao:
        um `update` por quadro com o tempo real, como sempre foi."""
        self._world = world
        self._renderer = renderer
        self._input_provider = input_provider
        self._audio_engine = audio_engine
        self._target_fps = target_fps
        self._running = False
        self._on_draw_ui: Optional[Callable[[IRenderer], None]] = None
        self._scenes: List[IScene] = [GameplayScene()]
        self._fixed_step: Optional[FixedStep] = None
        if fixed_dt is not None:
            self.set_fixed_step(fixed_dt, max_steps_per_frame=max_steps_per_frame)

    def set_fixed_step(
        self,
        fixed_dt: Optional[float],
        max_accumulated_seconds: float = MAX_ACCUMULATED_SECONDS,
        max_steps_per_frame: Optional[int] = None,
    ) -> None:
        """
        Liga (ou desliga, com `None`) o passo fixo. Ligado, cada quadro de `run()` soma o tempo
        real num `FixedStep` e roda `update(world, fixed_dt)` da cena do topo quantas vezes
        couber (zero, uma ou varias), e depois desenha uma vez; `alpha` diz quanto do proximo
        passo ja passou, para interpolar o desenho. A simulacao fica igual em qualquer maquina
        e em qualquer taxa de quadros: o replay grava sempre o mesmo dt.

        O `input_provider.poll()` acompanha os passos: um por passo, logo antes do `update`.
        Assim "apertou" (`is_action_pressed`) vale em exatamente um passo, mesmo num quadro de
        varios passos, e o `ReplayInputProvider` anda um quadro gravado por passo. Num quadro
        sem passo (tela mais rapida que `fixed_dt`) nao ha `poll`: a entrada espera o proximo.

        Os tetos de `FixedStep` valem aqui: acumulador em `max_accumulated_seconds` (0,25 s) e
        no maximo `max_steps_per_frame` passos por quadro. O `MAX_DELTA_TIME_SECONDS` nao se
        aplica ao quadro: nenhum passo e maior que `fixed_dt`.
        """
        if fixed_dt is None:
            self._fixed_step = None
            return
        self._fixed_step = FixedStep(fixed_dt, max_accumulated_seconds, max_steps_per_frame)

    @property
    def fixed_step(self) -> Optional[FixedStep]:
        """O acumulador do passo fixo, ou `None` no passo variavel (o padrao)."""
        return self._fixed_step

    @property
    def alpha(self) -> float:
        """Fracao do proximo passo fixo ja decorrida (0 a 1), para a cena interpolar o desenho
        entre o estado anterior e o atual. No passo variavel e sempre 1.0 (desenhe o atual)."""
        fixed = self._fixed_step
        return 1.0 if fixed is None else fixed.alpha

    @property
    def world(self) -> World:
        """Acesso somente-leitura ao `World` montado por `CompositionRoot`, para um script de
        composicao de produto registrar arquetipos/sistemas por cima antes de `run()`."""
        return self._world

    def replace_world(self, new_world: World) -> None:
        """
        Troca o `World` associado a este `GameLoop`, mais nada -- cenas,
        renderer, input e audio continuam os mesmos. Mutacao pos-construcao
        via metodo explicito (mesmo idioma de `stop()`/`set_on_draw_ui`).

        Existe pra um produto cujo `World` nao vive pela vida inteira do
        processo (ex.: um menu antes de qualquer partida, com uma nova
        partida = um `World` novo a cada `start_game()`/retry) -- diferente
        de todo produto atual (Jogo Musical, Roguelite), que constroi um
        `World` so, uma vez, pra sempre. `GameLoop` continua sem saber POR
        QUE o produto precisa disso -- so guarda a referencia nova.
        """
        self._world = new_world

    @property
    def renderer(self) -> IRenderer:
        """Acesso somente-leitura ao `IRenderer` montado por `CompositionRoot`."""
        return self._renderer

    @property
    def input_provider(self) -> IInputProvider:
        """Acesso somente-leitura ao `IInputProvider` montado por `CompositionRoot`."""
        return self._input_provider

    @property
    def audio_engine(self) -> IAudioEngine:
        """Acesso somente-leitura ao `IAudioEngine` montado por `CompositionRoot`."""
        return self._audio_engine

    @property
    def current_scene(self) -> IScene:
        """Cena atualmente no topo da pilha (a `GameplayScene` padrao, se nada mais foi empilhado)."""
        return self._scenes[-1]

    def push_scene(self, scene: IScene) -> None:
        """
        Empilha `scene` como a nova cena ativa (ROADMAP M2): chama
        `on_exit` da cena que estava no topo (encoberta, nao removida)
        e `on_enter` da nova cena. A partir daqui, `run()` chama
        `update()`/`render()` de `scene`, nao mais da anterior.
        """
        if self._scenes:
            self._scenes[-1].on_exit(self._world, self._renderer)
        self._scenes.append(scene)
        scene.on_enter(self._world, self._renderer)

    def pop_scene(self) -> IScene:
        """
        Remove a cena no topo da pilha e revela a anterior: chama
        `on_exit` da cena removida e `on_enter` da cena revelada.
        Levanta `RuntimeError` se so restar a `GameplayScene` base --
        ela nunca pode ser removida (a pilha nao pode ficar vazia).
        """
        if len(self._scenes) <= 1:
            raise RuntimeError("GameLoop.pop_scene: nao e possivel remover a cena base (pilha ficaria vazia)")
        popped = self._scenes.pop()
        popped.on_exit(self._world, self._renderer)
        self._scenes[-1].on_enter(self._world, self._renderer)
        return popped

    def reset_scenes(self, scene: IScene) -> None:
        """
        Substitui a pilha INTEIRA por `[scene]` -- reset completo e
        deliberado, diferente de `push_scene`/`pop_scene` (que so
        empilham/desempilham incrementalmente e nunca esvaziam a pilha:
        `pop_scene()` levanta `RuntimeError` se so restar 1 cena). Chama
        `on_exit` de quem estava no topo antes de trocar, e `on_enter` na
        cena nova -- mesma simetria de `push_scene`/`pop_scene`.

        Existe pra transicoes de "modo" inteiro, nao de overlay temporario:
        um produto que alterna entre "menu" e "uma partida" (cada partida
        podendo vir com um `World` novo via `replace_world`) usa isto pra
        voltar a um estado limpo sem herdar cenas antigas empilhadas por
        baixo (que `pop_scene` incremental nunca teria como remover de
        uma vez, e simplesmente empilhar por cima cresceria sem limite ao
        longo de uma sessao longa).
        """
        self._scenes[-1].on_exit(self._world, self._renderer)
        self._scenes = [scene]
        scene.on_enter(self._world, self._renderer)

    def tick_once(self, delta_time: float) -> None:
        """
        Roda UM frame do corpo interno de `run()` -- `update()` da cena no
        topo da pilha seguido de `_render_frame()` -- SEM o `while`, sem
        chamar `input_provider.poll()` (fica a cargo do chamador) e sem o
        limitador de framerate por `time.sleep`. Existe pra quem precisa de
        controle frame-a-frame sem bloquear em `run()` (ex.: um harness de
        teste que dirige o loop manualmente, decidindo seu proprio
        `delta_time` a cada chamada).
        """
        self._scenes[-1].update(self._world, delta_time)
        self._render_frame()

    def tick_fixed(self, frame_seconds: float) -> int:
        """
        Roda UM quadro do passo fixo: soma `frame_seconds` (tempo real) ao acumulador, faz
        `poll()` + `update(world, fixed_dt)` da cena do topo para cada passo que couber e desenha
        uma vez. Devolve quantos passos rodaram. E o corpo de `run()` com `fixed_dt`, exposto
        como o `tick_once` (sem `while` e sem o limitador de quadros), para quem dirige o laco a
        mao. Para no meio se um passo chamar `stop()` (dentro de `run()`) ou pedir para sair.
        Levanta `RuntimeError` sem passo fixo ligado.
        """
        fixed = self._fixed_step
        if fixed is None:
            raise RuntimeError("GameLoop.tick_fixed: passo fixo desligado (use set_fixed_step ou tick_once)")
        steps = fixed.advance(frame_seconds)
        step_seconds = fixed.step_seconds
        was_running = self._running
        input_provider = self._input_provider
        done = 0
        while done < steps:
            input_provider.poll()
            self._scenes[-1].update(self._world, step_seconds)
            done += 1
            if (was_running and not self._running) or input_provider.wants_quit():
                break
        self._render_frame()
        return done

    def set_on_draw_ui(self, callback: Optional[Callable[[IRenderer], None]]) -> None:
        """
        Registra (ou remove, passando `None`) um callback de HUD/UI chamado uma vez por
        frame, depois do `render()` da cena ativa e antes de `end_frame()`. GLOBAL --
        roda independente de qual cena esta no topo (decisao consciente do SceneStack:
        um HUD de score continuar visivel sob uma cena de pausa, por exemplo, e aceitavel
        e evita a superficie nova de callbacks por-cena).

        Mutacao pos-construcao via metodo explicito (mesmo idioma de `stop()`), nao um
        parametro de construtor: o callback tipicamente fecha sobre objetos (ex.: um
        sistema de julgamento) que so existem depois que o script de composicao do
        produto registra seus proprios sistemas em cima do `GameLoop` ja construido por
        `CompositionRoot.build()` -- construir o callback ANTES disso nao seria possivel.

        `GameLoop` continua sem saber nada sobre o conteudo do callback (nenhuma logica
        de gameplay aqui) -- so invoca o que foi passado.
        """
        self._on_draw_ui = callback

    def run(self) -> None:
        """
        Laco principal: enquanto nao `input_provider.wants_quit()`,
        chama `input_provider.poll()`, `update()` da cena no topo da
        pilha (ROADMAP M2 -- a `GameplayScene` padrao so chama
        `world.step(delta_time)`, mesmo comportamento de antes do
        SceneStack existir) e `_render_frame()`. `delta_time` nunca e
        usado para decidir eventos sincronizados a audio -- isso e
        responsabilidade dos Systems que consultam `IAudioClock`
        diretamente (ver Pilar 4).

        Timing via `time.perf_counter()` (stdlib) -- nunca
        `pygame.time.Clock`, para que `ouroboros.bootstrap` continue sem
        importar `pygame` diretamente (Regra 2 da Constituicao).
        `delta_time` e sempre limitado a `MAX_DELTA_TIME_SECONDS` (ver
        docstring do modulo).

        Com passo fixo (`fixed_dt`/`set_fixed_step`), cada quadro e um `tick_fixed(tempo
        real)`: zero ou mais `poll()` + `update(world, fixed_dt)` e um desenho.
        """
        if self._fixed_step is not None:
            self._run_fixed()
            return
        self._running = True
        min_frame_seconds = 1.0 / self._target_fps if self._target_fps > 0 else 0.0
        last_time = time.perf_counter()

        while self._running and not self._input_provider.wants_quit():
            self._input_provider.poll()

            now = time.perf_counter()
            delta_time = min(now - last_time, MAX_DELTA_TIME_SECONDS)
            last_time = now

            self.tick_once(delta_time)

            elapsed = time.perf_counter() - now
            if min_frame_seconds > elapsed:
                time.sleep(min_frame_seconds - elapsed)

    def _run_fixed(self) -> None:
        """O `run()` com passo fixo: mesmo limitador de quadros, mas o tempo real vai inteiro
        para o acumulador (os tetos sao os do `FixedStep`) e o `poll()` fica por passo."""
        self._running = True
        min_frame_seconds = 1.0 / self._target_fps if self._target_fps > 0 else 0.0
        last_time = time.perf_counter()

        while self._running and not self._input_provider.wants_quit():
            now = time.perf_counter()
            frame_seconds = now - last_time
            last_time = now

            self.tick_fixed(frame_seconds)

            elapsed = time.perf_counter() - now
            if min_frame_seconds > elapsed:
                time.sleep(min_frame_seconds - elapsed)

    def stop(self) -> None:
        """Sinaliza para `run()` encerrar o laco no inicio do proximo frame."""
        self._running = False

    def _render_frame(self) -> None:
        """`begin_frame()` -> `render()` da cena no topo da pilha -> callback global de
        UI (se registrado) -> `end_frame()`. A logica de desenho em si (gather de pools,
        `draw_batch`/`draw_effects`) vive em `GameplayScene.render` (ou em qualquer outra
        `IScene` empilhada), nao aqui."""
        self._renderer.begin_frame()
        self._scenes[-1].render(self._world, self._renderer)
        if self._on_draw_ui is not None:
            self._on_draw_ui(self._renderer)
        self._renderer.end_frame()
