# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
A mesma suite para todos os backends.

1. A lista dos metodos abstratos de cada interface de `ouroboros.interfaces` fica congelada
   aqui: metodo abstrato novo quebra este teste. E a regra 4 da constituicao -- API nova em
   interface e metodo NAO abstrato com default --, porque um abstrato novo quebra todo backend
   de jogo que ja existe (o nulo de teste de um jogo, um backend proprio).
2. Cada metodo publico de cada interface e chamado contra cada backend (o nulo, o pygame com
   SDL dummy, o GL quando ha OpenGL e o `ReplayInputProvider`), conferindo que nao explode e
   que devolve o tipo do contrato. Metodo novo na interface sem chamada aqui tambem quebra
   (`test_toda_api_publica_tem_chamada_no_contrato`).

O `GLRenderer` (2D por cima do 3D) precisa de janela com OpenGL, que o SDL dummy nao da: pula
aqui e roda numa maquina com tela (`SDL_VIDEODRIVER` normal). O `IRenderer3D` do GL roda num
contexto sem janela e pula so sem OpenGL 3.3.
"""
from __future__ import annotations

import abc
import importlib
import inspect
import os
import pkgutil
import wave
from dataclasses import dataclass
from numbers import Real
from pathlib import Path
from typing import Any, Callable, Dict, Tuple

import numpy as np
import pytest

import ouroboros.interfaces as pacote_interfaces
from ouroboros.bootstrap.replay import Replay, ReplayInputProvider
from ouroboros.core.ascii import FiltroAscii, TelaAscii
from ouroboros.interfaces.audio_clock import IAudioClock
from ouroboros.interfaces.audio_engine import IAudioEngine
from ouroboros.interfaces.input_provider import IInputProvider
from ouroboros.interfaces.null.null_audio_engine import NullAudioEngine
from ouroboros.interfaces.null.null_input_provider import NullInputProvider
from ouroboros.interfaces.null.null_renderer import NullRenderer
from ouroboros.interfaces.renderer import SHAPE_CIRCLE, SHAPE_RECT, IRenderer
from ouroboros.interfaces.renderer3d import Ceu3D, Estilo3D, Iluminacao3D, IRenderer3D

_RAIZ = Path(__file__).resolve().parents[2]
_TEXTURA = _RAIZ / "games" / "rhythm_game" / "assets" / "textures" / "note.png"
_MUSICA = _RAIZ / "games" / "rhythm_game" / "assets" / "audio" / "demo_track.wav"
_BINDINGS = _RAIZ / "data" / "input_bindings" / "default_keyboard.json"
_LARGURA, _ALTURA = 64, 48

# ===================================================================== 1. os abstratos congelados

ABSTRATOS: Dict[str, frozenset] = {
    "IAudioClock": frozenset({
        "calibrate_latency", "get_output_latency_seconds", "get_playback_rate", "is_playing", "now_seconds",
    }),
    "IAudioEngine": frozenset({
        "get_clock", "load_sound", "load_track", "pause_track", "play_one_shot", "play_track", "resume_track",
        "stop_track",
    }),
    "IInputProvider": frozenset({
        "get_axis", "get_cursor_position", "is_action_held", "is_action_pressed", "is_action_released",
        "load_bindings", "poll", "set_rumble", "wants_quit",
    }),
    "IRenderer": frozenset({
        "begin_frame", "draw_batch", "end_frame", "get_viewport_size", "initialize", "load_texture", "shutdown",
    }),
    "IRenderer3D": frozenset({
        "atualizar_malha", "criar_malha", "definir_camera", "definir_estilo", "definir_iluminacao", "desenhar",
        "remover_malha",
    }),
}
"""Os 36 metodos abstratos de hoje. Nao acrescente: metodo novo entra com default (regra 4)."""

INTERFACES = {c.__name__: c for c in (IAudioClock, IAudioEngine, IInputProvider, IRenderer, IRenderer3D)}


def _interfaces_do_pacote() -> Dict[str, type]:
    achadas = {}
    for info in pkgutil.walk_packages(pacote_interfaces.__path__, pacote_interfaces.__name__ + "."):
        modulo = importlib.import_module(info.name)
        for nome, cls in inspect.getmembers(modulo, inspect.isclass):
            if cls.__module__ == modulo.__name__ and abc.ABC in cls.__bases__:
                achadas[nome] = cls
    return achadas


def test_toda_interface_do_pacote_esta_congelada_aqui():
    """Uma interface nova (classe que herda de `ABC` em `ouroboros.interfaces`) entra em
    `ABSTRATOS`, `INTERFACES` e nas chamadas do contrato abaixo."""
    assert set(_interfaces_do_pacote()) == set(ABSTRATOS) == set(INTERFACES)


@pytest.mark.parametrize("nome", sorted(ABSTRATOS))
def test_metodos_abstratos_congelados(nome):
    atuais = frozenset(INTERFACES[nome].__abstractmethods__)
    novos, sumidos = sorted(atuais - ABSTRATOS[nome]), sorted(ABSTRATOS[nome] - atuais)
    assert not novos, (
        f"{nome} ganhou metodo abstrato {novos}: isso quebra todo backend de jogo que ja existe. "
        "Regra 4 da constituicao: API nova em interface e metodo NAO abstrato, com default "
        "(no-op, None ou NotImplementedError)."
    )
    assert not sumidos, (
        f"{nome} deixou de ter {sumidos} abstrato(s). Se foi de proposito (virou metodo com "
        "default), tire da lista ABSTRATOS deste teste."
    )


def test_sao_36_abstratos_hoje():
    assert sum(len(v) for v in ABSTRATOS.values()) == 36


# ===================================================================== 2. o contrato por backend


def _nada(r) -> bool:
    return r is None


def _booleano(r) -> bool:
    return isinstance(r, (bool, np.bool_))


def _numero(r) -> bool:
    return isinstance(r, Real) and not isinstance(r, (bool, np.bool_))


def _inteiro(r) -> bool:
    return isinstance(r, (int, np.integer)) and not isinstance(r, (bool, np.bool_))


def _par_de_numeros(r) -> bool:
    return isinstance(r, tuple) and len(r) == 2 and all(_numero(v) for v in r)


def _par_de_inteiros(r) -> bool:
    return isinstance(r, tuple) and len(r) == 2 and all(_inteiro(v) for v in r)


def _texto(r) -> bool:
    return isinstance(r, str)


@dataclass(frozen=True)
class Chamada:
    """Como chamar um metodo da interface (`args(backend, ctx)` monta os argumentos, criando o
    que precisar antes, como uma malha para `desenhar`) e o que ele tem que devolver.
    `levanta`: excecao aceita no lugar do retorno (o default `NotImplementedError` dos metodos
    opcionais do 3D)."""

    args: Callable[[Any, dict], Tuple[tuple, dict]]
    devolve: Callable[[Any], bool]
    levanta: Tuple[type, ...] = ()


def _sem_args(_b, _ctx):
    return (), {}


def _lote(n: int = 2):
    pos = np.array([[10, 10], [30, 20]], dtype=np.float32)[:n]
    return (pos, np.zeros(n, np.float32), np.ones((n, 2), np.float32),
            np.array([SHAPE_RECT, SHAPE_CIRCLE], np.int64)[:n], np.full((n, 4), 200, np.uint8),
            np.zeros(n, np.int64), n)


def _efeitos(_b, _ctx):
    return (np.array([SHAPE_RECT, SHAPE_CIRCLE], np.int64), np.array([[5, 5], [20, 20]], np.float32),
            np.full((2, 2), 4, np.float32), np.full((2, 4), 255, np.uint8), 2), {}


def _particulas(_b, _ctx):
    return (np.array([[5, 5], [20, 20]], np.float32), np.full(2, 3, np.float32),
            np.full((2, 4), 255, np.uint8), 2), {}


def _imagem(b, _ctx):
    b.load_texture(7, str(_TEXTURA))
    return (7, 20.0, 20.0), {"anchor": (0.5, 0.5), "alpha": 200, "scale": 0.5}


def _fonte(_b, _ctx):
    import pygame  # so o caminho do arquivo de fonte que vem com o pygame

    return (3, os.path.join(os.path.dirname(pygame.__file__), pygame.font.get_default_font())), {}


def _ascii_cell(r) -> bool:
    return r is None or _par_de_inteiros(r)


def _r3d(r) -> bool:
    return r is None or isinstance(r, IRenderer3D)


CHAMADAS_RENDERER: Dict[str, Chamada] = {
    "initialize": Chamada(lambda b, c: ((_LARGURA, _ALTURA, "contrato"), {}), _nada),
    "begin_frame": Chamada(_sem_args, _nada),
    "draw_batch": Chamada(lambda b, c: (_lote(), {}), _nada),
    "end_frame": Chamada(_sem_args, _nada),
    "get_viewport_size": Chamada(_sem_args, lambda r: _par_de_inteiros(r) and r == (_LARGURA, _ALTURA)),
    "load_texture": Chamada(lambda b, c: ((7, str(_TEXTURA)), {}), _nada),
    "shutdown": Chamada(_sem_args, _nada),
    "ascii_cell_size": Chamada(lambda b, c: ((12,), {}), _ascii_cell),
    "draw_ascii": Chamada(lambda b, c: ((TelaAscii(6, 3), 2.0, 2.0, 8), {}), _nada),
    "draw_effects": Chamada(_efeitos, _nada),
    "draw_field": Chamada(lambda b, c: ((np.full((4, 3, 3), 90, np.uint8), 0.0, 0.0, 32.0, 24.0),
                                        {"alpha": np.full((4, 3), 128, np.uint8)}), _nada),
    "draw_particles": Chamada(_particulas, _nada),
    "draw_text": Chamada(lambda b, c: ((4.0, 4.0, "Oi, ção", 12, (255, 255, 255, 255)), {"anchor": "center"}), _nada),
    "draw_ui_arc": Chamada(lambda b, c: ((30.0, 20.0, 10.0, 0.0, 3.0, (255, 0, 0, 255)), {"width": 2}), _nada),
    "draw_ui_circle": Chamada(lambda b, c: ((30.0, 20.0, 8.0, (0, 255, 0, 128)), {}), _nada),
    "draw_ui_image": Chamada(_imagem, _nada),
    "draw_ui_line": Chamada(lambda b, c: ((0.0, 0.0, 60.0, 40.0, (255, 255, 0, 255)), {"width": 2}), _nada),
    "draw_ui_polygon": Chamada(lambda b, c: ((((1.0, 1.0), (20.0, 2.0), (10.0, 15.0)), (9, 9, 9, 255)), {}),
                               _nada),
    "draw_ui_rect": Chamada(lambda b, c: ((2.0, 2.0, 10.0, 6.0, (0, 0, 255, 100)), {}), _nada),
    "load_font": Chamada(_fonte, _nada),
    "ler_quadro": Chamada(_sem_args, lambda r: r is None or (isinstance(r, np.ndarray) and r.dtype == np.uint8
                                                             and r.shape == (_ALTURA, _LARGURA, 3))),
    "renderer_3d": Chamada(_sem_args, _r3d),
    "set_ascii_filter": Chamada(lambda b, c: ((FiltroAscii(tamanho_fonte=8),), {}), _nada),
    "set_camera_offset": Chamada(lambda b, c: ((3.0, -2.0), {}), _nada),
    "set_fullscreen": Chamada(lambda b, c: ((False,), {}), _nada),
}

CHAMADAS_INPUT: Dict[str, Chamada] = {
    "load_bindings": Chamada(lambda b, c: ((str(_BINDINGS),), {}), _nada),
    "poll": Chamada(_sem_args, _nada),
    "is_action_pressed": Chamada(lambda b, c: (("fire",), {}), _booleano),
    "is_action_held": Chamada(lambda b, c: (("move_left",), {}), _booleano),
    "is_action_released": Chamada(lambda b, c: (("acao_que_nao_existe",), {}), _booleano),
    "get_axis": Chamada(lambda b, c: (("move_x",), {}), _numero),
    "get_cursor_position": Chamada(_sem_args, _par_de_numeros),
    "wants_quit": Chamada(_sem_args, _booleano),
    "set_rumble": Chamada(lambda b, c: ((0.2, 0.4, 0.1), {}), _nada),
    "connected_pads": Chamada(_sem_args, lambda r: _inteiro(r) and r >= 0),
    "get_mouse_delta": Chamada(_sem_args, _par_de_numeros),
    "set_mouse_captured": Chamada(lambda b, c: ((False,), {}), _nada),
    "get_text_input": Chamada(_sem_args, _texto),
}


def _som(_b, ctx):
    return (("contrato_som", ctx["wav"]), {})


def _com_som(b, ctx):
    b.load_sound("contrato_som", ctx["wav"])
    return (("contrato_som",), {"volume": 0.5})


def _com_musica(b, _ctx):
    b.load_track("contrato_musica", str(_MUSICA))
    b.play_track("contrato_musica")
    return (("contrato_musica",), {})


def _carregada(b, _ctx):
    b.load_track("contrato_musica", str(_MUSICA))
    return (("contrato_musica",), {"start_offset_seconds": 0.0})


def _pausada(b, ctx):
    args = _com_musica(b, ctx)
    b.pause_track("contrato_musica")
    return args


CHAMADAS_AUDIO: Dict[str, Chamada] = {
    "load_track": Chamada(lambda b, c: (("contrato_musica", str(_MUSICA)), {}), _nada),
    "play_track": Chamada(_carregada, _nada),
    "stop_track": Chamada(_com_musica, _nada),
    "pause_track": Chamada(_com_musica, _nada),
    "resume_track": Chamada(_pausada, _nada),
    "load_sound": Chamada(_som, _nada),
    "play_one_shot": Chamada(_com_som, _nada),
    "play_spatial": Chamada(lambda b, c: (_com_som(b, c)[0], {"volume": 0.5, "pan": -0.5, "abafar": 0.6}), _nada),
    "preparar_espacial": Chamada(lambda b, c: (_com_som(b, c)[0], {}), _nada),
    "get_clock": Chamada(_sem_args, lambda r: isinstance(r, IAudioClock)),
    "get_volume": Chamada(lambda b, c: (("sfx",), {}), _numero),
    "set_volume": Chamada(lambda b, c: (("music", 0.5), {}), _nada),
    "set_sound_category": Chamada(lambda b, c: (("contrato_som", "ui"), {}), _nada),
    "set_track_volume": Chamada(lambda b, c: ((0.8,), {}), _nada),
    "register_tone": Chamada(lambda b, c: (("contrato_tom",), {"kind": "square", "freq": 440.0, "duration": 0.05}),
                             _nada),
}

CHAMADAS_RELOGIO: Dict[str, Chamada] = {
    "now_seconds": Chamada(_sem_args, _numero),
    "is_playing": Chamada(_sem_args, _booleano),
    "get_playback_rate": Chamada(_sem_args, _numero),
    "get_output_latency_seconds": Chamada(_sem_args, _numero),
    "calibrate_latency": Chamada(lambda b, c: ((0.03,), {}), _nada),
}

_TRI = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=np.float32)
_CORES = np.full((3, 3), 200, dtype=np.uint8)


def _malha(b, _ctx):
    return b.criar_malha(_TRI, _CORES)


def _recorte(b, _ctx):
    return b.criar_recorte(np.full((4, 4, 4), 255, np.uint8), (0.5, 1.0))


CHAMADAS_3D: Dict[str, Chamada] = {
    "criar_malha": Chamada(lambda b, c: ((_TRI, _CORES), {"dinamica": True}), _inteiro),
    "atualizar_malha": Chamada(lambda b, c: ((_malha(b, c), _TRI * 2, _CORES), {}), _nada),
    "remover_malha": Chamada(lambda b, c: ((_malha(b, c),), {}), _nada),
    "definir_camera": Chamada(lambda b, c: (((0.0, 1.0, 5.0), (0.0, 0.0, 0.0)), {"fov_vertical_graus": 50.0}), _nada),
    "definir_iluminacao": Chamada(lambda b, c: ((Iluminacao3D(),), {}), _nada),
    "definir_estilo": Chamada(lambda b, c: ((Estilo3D(),), {}), _nada),
    "definir_ceu": Chamada(lambda b, c: ((Ceu3D((40, 30, 20), (200, 180, 150), (20, 40, 120)),), {}), _nada),
    "desenhar": Chamada(lambda b, c: ((_malha(b, c),), {"modelo": np.eye(4, dtype=np.float32)}), _nada),
    "ler_pixels": Chamada(_sem_args, lambda r: r is None or isinstance(r, np.ndarray)),
    "criar_recorte": Chamada(lambda b, c: ((np.full((4, 4, 4), 255, np.uint8), (0.5, 1.0)), {}), _inteiro,
                             (NotImplementedError,)),
    "atualizar_recorte": Chamada(lambda b, c: ((_recorte(b, c), np.zeros((4, 4, 4), np.uint8), (0.5, 1.0)), {}),
                                 _nada, (NotImplementedError,)),
    "remover_recorte": Chamada(lambda b, c: ((_recorte(b, c),), {}), _nada, (NotImplementedError,)),
    "desenhar_recorte": Chamada(lambda b, c: ((_recorte(b, c), (0.0, 0.0, 0.0), 1.5), {"espelhar": True}), _nada,
                                (NotImplementedError,)),
}

CONTRATO: Dict[str, Dict[str, Chamada]] = {
    "IRenderer": CHAMADAS_RENDERER,
    "IInputProvider": CHAMADAS_INPUT,
    "IAudioEngine": CHAMADAS_AUDIO,
    "IAudioClock": CHAMADAS_RELOGIO,
    "IRenderer3D": CHAMADAS_3D,
}


def _publicos(cls) -> set:
    return {n for n, _ in inspect.getmembers(cls, inspect.isfunction) if not n.startswith("_")}


@pytest.mark.parametrize("nome", sorted(INTERFACES))
def test_toda_api_publica_tem_chamada_no_contrato(nome):
    faltam = sorted(_publicos(INTERFACES[nome]) - set(CONTRATO[nome]))
    sobram = sorted(set(CONTRATO[nome]) - _publicos(INTERFACES[nome]))
    assert not faltam, f"{nome}: metodo(s) {faltam} sem chamada em CONTRATO -- acrescente uma"
    assert not sobram, f"{nome}: CONTRATO chama {sobram}, que a interface nao tem mais"


# --------------------------------------------------------------------- backends


def _renderer_nulo():
    r = NullRenderer()
    r.initialize(_LARGURA, _ALTURA, "contrato")
    return r


def _renderer_pygame():
    from ouroboros.adapters.pygame_backend.pygame_renderer import PygameRenderer

    r = PygameRenderer()
    r.initialize(_LARGURA, _ALTURA, "contrato")
    return r


def _renderer_gl():
    pytest.importorskip("moderngl")
    import pygame

    from ouroboros.adapters.gl_backend.gl_renderer import GLRenderer

    r = GLRenderer()
    try:
        r.initialize(_LARGURA, _ALTURA, "contrato")
    except Exception as erro:  # SDL dummy (os testes) ou maquina sem OpenGL 3.3
        pygame.quit()
        pytest.skip(f"GLRenderer precisa de janela com OpenGL: {erro}")
    return r


def _encerrar_renderer(r) -> None:
    r.shutdown()


def _input_nulo():
    return NullInputProvider()


def _input_pygame():
    import pygame

    from ouroboros.adapters.pygame_backend.pygame_input_provider import PygameInputProvider

    pygame.display.init()
    pygame.display.set_mode((_LARGURA, _ALTURA))  # a fila de eventos precisa de janela
    return PygameInputProvider()


def _input_replay():
    replay = Replay(("fire", "move_left"), np.array([1, 3, 2], np.uint64), np.full(3, 1 / 60), axis_names=("move_x",),
                    axes=np.array([[0.0], [0.5], [-1.0]]), cursor=np.zeros((3, 2)), text={1: "ok"})
    ri = ReplayInputProvider(replay)
    ri.poll()
    return ri


def _audio_nulo():
    return NullAudioEngine()


def _audio_pygame():
    from ouroboros.adapters.pygame_backend.pygame_audio_engine import PygameAudioEngine

    return PygameAudioEngine()


def _encerrar_audio(_a) -> None:
    import pygame

    if pygame.mixer.get_init():
        pygame.mixer.quit()


def _3d_gl():
    moderngl = pytest.importorskip("moderngl")
    try:
        ctx = moderngl.create_standalone_context()
    except Exception as erro:  # sem driver OpenGL (ex.: CI sem GPU)
        pytest.skip(f"sem OpenGL: {erro}")
    from ouroboros.adapters.gl_backend.gl_renderer3d import ModernGLRenderer3D

    r = ModernGLRenderer3D(ctx, _LARGURA, _ALTURA)
    r._ctx_do_teste = ctx
    return r


def _encerrar_3d(r) -> None:
    r.liberar()
    r._ctx_do_teste.release()


def _nada_a_encerrar(_x) -> None:
    pass


def _quit_pygame(_x) -> None:
    import pygame

    pygame.quit()


# interface -> {backend: (criar, encerrar)}
BACKENDS: Dict[str, Dict[str, Tuple[Callable, Callable]]] = {
    "IRenderer": {
        "nulo": (_renderer_nulo, _encerrar_renderer),
        "pygame": (_renderer_pygame, _encerrar_renderer),
        "gl": (_renderer_gl, _encerrar_renderer),
    },
    "IInputProvider": {
        "nulo": (_input_nulo, _nada_a_encerrar),
        "pygame": (_input_pygame, _quit_pygame),
        "replay": (_input_replay, _nada_a_encerrar),
    },
    "IAudioEngine": {
        "nulo": (_audio_nulo, _nada_a_encerrar),
        "pygame": (_audio_pygame, _encerrar_audio),
    },
    "IAudioClock": {
        "nulo": (lambda: NullAudioEngine().get_clock(), _nada_a_encerrar),
        "pygame": (lambda: _audio_pygame().get_clock(), _encerrar_audio),
    },
    "IRenderer3D": {
        "gl": (_3d_gl, _encerrar_3d),
    },
}

_CASOS = [
    pytest.param(interface, backend, metodo, id=f"{interface}-{backend}-{metodo}")
    for interface in sorted(CONTRATO)
    for backend in BACKENDS[interface]
    for metodo in sorted(CONTRATO[interface])
]


@pytest.fixture(scope="module")
def ctx(tmp_path_factory) -> dict:
    caminho = tmp_path_factory.mktemp("contrato") / "som.wav"
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes((np.sin(np.arange(2205) * 0.2) * 8000).astype("<i2").tobytes())
    return {"wav": str(caminho)}


@pytest.mark.parametrize("interface,backend,metodo", _CASOS)
def test_contrato(interface, backend, metodo, ctx):
    criar, encerrar = BACKENDS[interface][backend]
    alvo = criar()
    assert isinstance(alvo, INTERFACES[interface])
    try:
        chamada = CONTRATO[interface][metodo]
        args, kwargs = chamada.args(alvo, ctx)
        try:
            resultado = getattr(alvo, metodo)(*args, **kwargs)
        except chamada.levanta:
            return  # o default documentado de um metodo opcional
        assert chamada.devolve(resultado), (
            f"{type(alvo).__name__}.{metodo} devolveu {resultado!r} ({type(resultado).__name__}), "
            f"fora do contrato de {interface}"
        )
    finally:
        if metodo != "shutdown":  # o shutdown testado ja encerrou
            encerrar(alvo)
