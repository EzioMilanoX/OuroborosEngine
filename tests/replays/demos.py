# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Replays de referencia das demos de `games/`: o roteiro de entrada de cada uma, como monta-la
sem janela e como tocar um replay nela conferindo o `world_state_hash` a cada 60 quadros.

Usado por `tests/replays/test_replays_de_referencia.py` (toca os gravados) e por
`tools/gravar_replays.py` (grava de novo, quando a mudanca de comportamento e de proposito).

Como toca: a demo e montada como o jogo de verdade (`build_game`, backends pygame com SDL
dummy), com passo fixo de 1/60 s; o `PygameInputProvider` da demo passa a responder com o
`ReplayInputProvider` (os sistemas guardaram a referencia dele na montagem, entao a troca e
nos metodos da instancia). Cada quadro e um `GameLoop.tick_fixed(1/60)`: um `poll` + um
`update` + um desenho, como no `run()`.

A demo de ritmo segue o relogio do audio, que um replay nao reproduz (o mixer anda com o tempo
real). Aqui a musica e simulada: o relogio comeca no `play_track`, anda 1/60 s por passo e
para na pausa, sem tocar nada no mixer (`_RelogioSimulado`).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Sequence, Tuple

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import numpy as np  # noqa: E402

import ouroboros  # noqa: E402
from ouroboros.bootstrap.engine_config import EngineConfig  # noqa: E402
from ouroboros.bootstrap.game_loop import GameLoop  # noqa: E402
from ouroboros.bootstrap.replay import ActionMask, Replay, ReplayInputProvider, world_state_hash  # noqa: E402

PASTA = Path(__file__).resolve().parent
RAIZ = PASTA.parent.parent
DT = 1 / 60
HASH_A_CADA = 60
"""Quadros entre dois hashes (0, 60, 120...), como o `ReplayRecorder(hash_every=60)`."""

REGRAVAR = "python tools/gravar_replays.py {nome}"


@dataclass(frozen=True)
class Demo:
    nome: str
    montar: Callable[[], GameLoop]
    acoes: Tuple[str, ...]
    roteiro: Callable[[int], Iterable[str]]
    """As acoes seguradas no quadro i (apertar = segurar num quadro e soltar no seguinte)."""
    quadros: int
    hash: Callable[[GameLoop], int]
    relogio_simulado: bool = False

    @property
    def arquivo(self) -> Path:
        return PASTA / f"{self.nome}.replay.json"


def _config(jogo: str) -> EngineConfig:
    return EngineConfig.from_json(str(RAIZ / "games" / jogo / "config.json"))


def _hash_pools(nomes: Sequence[str]) -> Callable[[GameLoop], int]:
    def h(loop: GameLoop) -> int:
        world = loop.world
        return world_state_hash(world, tuple(n for n in nomes if world.has_pool(n)))
    return h


def _janelas(*trechos: Tuple[int, int, Sequence[str]]) -> Callable[[int], List[str]]:
    """Roteiro por trechos `(de, ate, acoes)`, ate exclusivo; trechos podem se sobrepor."""
    def roteiro(i: int) -> List[str]:
        return [a for de, ate, acoes in trechos if de <= i < ate for a in acoes]
    return roteiro


def _apertos(acao: str, quadros: Iterable[int]) -> Tuple[Tuple[int, int, Sequence[str]], ...]:
    return tuple((q, q + 1, (acao,)) for q in quadros)


# --------------------------------------------------------------------- as demos


def _roguelite() -> GameLoop:
    from games.roguelite.composition import build_game

    return build_game(_config("roguelite"))


def _platformer() -> GameLoop:
    from games.platformer.composition import build_game

    return build_game(_config("platformer"))


def _ritmo() -> GameLoop:
    from games.rhythm_game.composition import build_menu_game

    return build_menu_game(_config("rhythm_game"))  # comeca no menu: o replay aperta "confirm"


def _tactics() -> GameLoop:
    from games.tactics.composition import build_game

    return build_game(_config("tactics"))


def _roteiro_ritmo() -> Callable[[int], List[str]]:
    """Confirma a primeira musica no quadro 1 (ela comeca nesse passo, relogio em 0) e toca as
    notas do `demo_track`: umas na hora, umas atrasadas, umas esquecidas; pausa e volta no
    meio (o relogio simulado para junto)."""
    import json

    beatmap = json.loads((RAIZ / "data" / "beatmaps" / "demo_track.beatmap.json").read_text(encoding="utf-8"))
    trechos: List[Tuple[int, int, Sequence[str]]] = [(1, 2, ("confirm",))]
    pausa_de, pausa_ate = 200, 230  # quadros com a pausa em cima (o relogio nao anda)
    for k, nota in enumerate(beatmap["threats"]):
        if k % 5 == 4:
            continue  # esquecida: vira erro sozinha
        quadro = 2 + round((nota["timestamp_seconds"] + 0.06) / DT) + (6 if k % 3 == 2 else 0)
        if quadro >= pausa_de:
            quadro += pausa_ate - pausa_de + 2
        trechos.append((quadro, quadro + 3, (f"lane_{nota['lane']}",)))
    trechos += [(pausa_de, pausa_de + 1, ("pause",)), (pausa_ate, pausa_ate + 1, ("pause",))]
    return _janelas(*trechos)


DEMOS: Dict[str, Demo] = {d.nome: d for d in (
    Demo(
        "roguelite", _roguelite,
        ("move_left", "move_right", "move_up", "move_down", "fire"),
        _janelas((0, 60, ("move_right",)), (60, 120, ("move_down",)), (120, 180, ("move_left",)),
                 (180, 240, ("move_up",)), (240, 300, ("move_right", "move_down")),
                 *_apertos("fire", range(30, 300, 12))),
        300, _hash_pools(("transform", "velocity", "hitbox", "health", "facing", "sprite")),
    ),
    Demo(
        "platformer", _platformer,
        ("move_left", "move_right", "jump"),
        _janelas((0, 100, ("move_right",)), (100, 180, ("move_left",)), (220, 300, ("move_right",)),
                 (20, 32, ("jump",)), (130, 150, ("jump",)), (240, 245, ("jump",))),
        300, _hash_pools(("transform", "velocity")),
    ),
    Demo(
        "rhythm_game", _ritmo,
        ("confirm", "pause", "lane_0", "lane_1", "lane_2", "lane_3"),
        _roteiro_ritmo(),
        480, _hash_pools(("transform", "note_state", "lane")), relogio_simulado=True,
    ),
    Demo(
        "tactics", _tactics,
        ("move_left", "move_right", "move_up", "move_down", "attack", "end_turn"),
        _janelas(*_apertos("move_right", (5, 15, 25)), *_apertos("move_down", (35,)), *_apertos("attack", (45,)),
                 *_apertos("end_turn", (55, 70, 85, 100)), *_apertos("move_right", (115, 125)),
                 *_apertos("attack", (135,)), *_apertos("end_turn", (150, 165, 180, 195)),
                 *_apertos("move_up", (210,)), *_apertos("move_right", (220,)), *_apertos("attack", (230,)),
                 *_apertos("end_turn", (240, 255, 270))),
        300, _hash_pools(("tactics_unit", "transform")),
    ),
)}


# --------------------------------------------------------------------- tocar


_METODOS_DE_ENTRADA = ("is_action_pressed", "is_action_held", "is_action_released", "get_axis",
                       "get_cursor_position", "get_mouse_delta", "get_text_input", "wants_quit")


class _RelogioSimulado:
    """A musica do replay e simulada: o relogio do audio zera no `play_track`, anda `dt` por
    passo enquanto toca e para na pausa. O mixer nao toca nada (ninguem ouve um teste, e o
    `pygame.mixer.music.unpause` trava as vezes com o driver de audio dummy)."""

    def __init__(self, audio_engine) -> None:
        self.segundos = 0.0
        self.faixa = None
        self.pausado = False
        relogio = audio_engine.get_clock()
        relogio.now_seconds = lambda: self.segundos
        relogio.is_playing = lambda: self.faixa is not None and not self.pausado

        def play_track(track_id, start_offset_seconds=0.0, loop=False):
            self.segundos, self.faixa, self.pausado = float(start_offset_seconds), track_id, False

        def stop_track(track_id):
            if self.faixa == track_id:
                self.faixa = None

        def pause_track(track_id):
            if self.faixa == track_id:
                self.pausado = True

        def resume_track(track_id):
            if self.faixa == track_id:
                self.pausado = False

        for nome, f in (("play_track", play_track), ("stop_track", stop_track), ("pause_track", pause_track),
                        ("resume_track", resume_track)):
            setattr(audio_engine, nome, f)

    def avancar(self, dt: float) -> None:
        if self.faixa is not None and not self.pausado:
            self.segundos += dt


def montar(demo: Demo, replay: Replay) -> Tuple[GameLoop, ReplayInputProvider]:
    """A demo montada, com passo fixo do replay e a entrada vindo dele."""
    loop = demo.montar()
    fonte = ReplayInputProvider(replay)
    entrada = loop.input_provider
    for nome in _METODOS_DE_ENTRADA:
        setattr(entrada, nome, getattr(fonte, nome))
    relogio = _RelogioSimulado(loop.audio_engine) if demo.relogio_simulado else None
    dt = float(replay.dts[0]) if len(replay) else DT

    def poll() -> None:
        fonte.poll()
        if relogio is not None:
            relogio.avancar(fonte.current_dt())

    entrada.poll = poll
    loop.set_fixed_step(dt)
    return loop, fonte


def tocar(demo: Demo, replay: Replay, a_cada: int = HASH_A_CADA) -> Dict[int, int]:
    """Toca o replay inteiro e devolve `{quadro: hash}` dos quadros 0, `a_cada`, 2*`a_cada`...
    (o hash depois do passo do quadro)."""
    loop, fonte = montar(demo, replay)
    hashes: Dict[int, int] = {}
    try:
        for quadro in range(len(replay)):
            passos = loop.tick_fixed(float(replay.dts[quadro]))
            if passos != 1 or fonte.frame != quadro:
                raise RuntimeError(f"{demo.nome}: o quadro {quadro} rodou {passos} passos (esperado 1)")
            if quadro % a_cada == 0:
                hashes[quadro] = demo.hash(loop)
    finally:
        loop.renderer.shutdown()
        import pygame

        if pygame.mixer.get_init():
            pygame.mixer.quit()
    return hashes


def gravar(demo: Demo) -> Replay:
    """Roda o roteiro da demo e devolve o replay com os hashes de referencia."""
    mascara = ActionMask(demo.acoes)
    bits = np.zeros(demo.quadros, dtype=np.uint64)
    for i in range(demo.quadros):
        for acao in demo.roteiro(i):
            bits[i] |= np.uint64(mascara.bit(acao))
    meta = {"demo": demo.nome, "hash_every": HASH_A_CADA,
            "regravar": REGRAVAR.format(nome=demo.nome)}
    dts = np.full(demo.quadros, DT)
    roteiro = Replay(demo.acoes, bits, dts, game_version=ouroboros.__version__, meta=meta)
    hashes = tocar(demo, roteiro)
    quadros = np.array(sorted(hashes), dtype=np.int64)
    return Replay(demo.acoes, bits, dts, game_version=ouroboros.__version__, meta=meta,
                  hash_frames=quadros, hash_values=np.array([hashes[q] for q in quadros], dtype=np.uint32))
