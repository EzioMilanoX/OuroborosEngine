# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Benchmark fixo da engine: as mesmas cenas, sem janela, um JSON por versao e sistema.

    python tools/bench.py                       # todas as cenas; grava bench/<versao>-<sistema>.json
    python tools/bench.py --cenas balas,mundo   # so algumas
    python tools/bench.py --comparar bench/0.5.0-windows.json
    python tools/bench.py --nao-gravar          # so mostra

Cada cena aquece e depois mede um quadro de cada vez com `perf_counter_ns`: mediana, p95 e
p99 em microssegundos, e quantas vezes o coletor de lixo rodou durante a medicao (o
caminho quente da engine nao deveria disparar nenhuma). Sem argumento `--comparar`, compara
com o JSON mais recente do mesmo sistema que ja estiver em `bench/`; o que ficar mais de 15%
mais lento na mediana sai marcado.

Compare so medicoes da mesma maquina: de uma maquina para outra (ou no CI compartilhado) o
ruido e maior que a diferenca que se quer ver. Rode com a maquina parada. No Windows 11 o
benchmark desliga o "modo de eficiencia" do processo (EcoQoS, `_sem_economia_de_energia`): um
processo de console sem janela em primeiro plano e sem audio aberto cai nos nucleos lentos, e
TUDO saia ~5x mais lento de uma vez, ate um laco Python puro -- era isso, e nao uma bateria de
testes rodando antes, que fazia as cenas de CPU saltarem de 7 para 45 ms entre uma rodada e
outra. Se tudo piorar junto mesmo assim, espere e rode de novo antes de acreditar. As cenas de GL (floresta e
camada_2d) precisam da ModernGL e de OpenGL 3.3; sem eles sao puladas.
"""
from __future__ import annotations

import argparse
import gc
import json
import math
import os
import platform
import sys
import time
from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import numpy as np  # noqa: E402

LIMITE_MAIS_LENTO = 1.15  # mediana 15% maior que a anterior: aponta (chute; ajustar com o uso)
LARGURA, ALTURA = 960, 540

Quadro = Callable[[], None]
Cena = Tuple[str, str, Callable[[], Tuple[Quadro, Callable[[], None]]], int, int]


# ----------------------------------------------------------------------------- cenas

def _cena_balas(alfa: int) -> Tuple[Quadro, Callable[[], None]]:
    """5 mil balas 2D no `PygameRenderer.draw_batch` (circulos 8x8, como num bullet hell)."""
    from ouroboros.adapters.pygame_backend.pygame_renderer import PygameRenderer

    n = 5000
    rng = np.random.default_rng(1)
    r = PygameRenderer()
    r.initialize(width=LARGURA, height=ALTURA, title="bench")
    pos = np.column_stack([rng.uniform(0, LARGURA, n), rng.uniform(0, ALTURA, n)]).astype(np.float32)
    rot = np.zeros(n, np.float32)
    escala = np.ones((n, 2), np.float32)
    texturas = np.full(n, 1, np.uint32)  # SHAPE_CIRCLE
    tinta = np.zeros((n, 4), np.uint8)
    tinta[:] = (255, 80, 120, alfa)
    camada = rng.integers(0, 4, n).astype(np.int16)

    def quadro() -> None:
        r.begin_frame()
        r.draw_batch(pos, rot, escala, texturas, tinta, camada, n)

    return quadro, r.shutdown


def _cena_mundo(colisao: bool) -> Tuple[Quadro, Callable[[], None]]:
    """`World.step` com 10 mil entidades: fisica e gravidade; com `colisao`, tambem a colisao
    2D com grade."""
    from ouroboros.core.components.schemas import COMPONENT_SCHEMAS
    from ouroboros.core.memory.memory_manager import MemoryManager
    from ouroboros.core.systems.collision_system import CollisionSystem
    from ouroboros.core.systems.gravity_system import GravitySystem
    from ouroboros.core.systems.physics_system import PhysicsSystem
    from ouroboros.core.systems.spatial_grid import UniformGrid
    from ouroboros.core.world import World

    n = 10_000
    mm = MemoryManager(entity_capacity=n + 16)
    for nome, dtype in COMPONENT_SCHEMAS.items():
        mm.create_pool(nome, dtype)
    mundo = World(mm)
    mundo.register_archetype("corpo", ("transform", "velocity", "hitbox"))
    grade = UniformGrid((0.0, 0.0, 4000.0, 4000.0), 32.0, n + 16, 50_000)
    mundo.register_system(GravitySystem(mm, gravity_y=0.0))
    mundo.register_system(PhysicsSystem(mm))
    if colisao:
        mundo.register_system(CollisionSystem(mm, "transform", "hitbox", 50_000, spatial_grid=grade))
    for _ in range(n):
        mundo.create_entity("corpo", clear=True)
    mundo.flush()
    rng = np.random.default_rng(2)
    t = mm.get_pool("transform").active_view()
    t["position_x"] = rng.uniform(0, 4000, len(t))
    t["position_y"] = rng.uniform(0, 4000, len(t))
    t["scale_x"] = 1.0
    t["scale_y"] = 1.0
    v = mm.get_pool("velocity").active_view()
    v["linear_x"] = rng.uniform(-30, 30, len(v))
    v["linear_y"] = rng.uniform(-30, 30, len(v))
    h = mm.get_pool("hitbox").active_view()
    h["half_width"] = 4.0
    h["half_height"] = 4.0
    h["collision_layer"] = 1
    h["collision_mask"] = 1

    def quadro() -> None:
        mundo.step(1.0 / 60.0)

    return quadro, lambda: None


def _cena_ascii() -> Tuple[Quadro, Callable[[], None]]:
    """O filtro ASCII na tela inteira (960x540), com faixas de cor para ter o que converter."""
    from ouroboros.adapters.pygame_backend.pygame_renderer import PygameRenderer
    from ouroboros.core.ascii import FiltroAscii

    r = PygameRenderer()
    r.initialize(width=LARGURA, height=ALTURA, title="bench")
    r.set_ascii_filter(FiltroAscii())
    faixas = [(i * 60, (40 + 13 * i) % 256, (200 - 11 * i) % 256, (90 + 7 * i) % 256) for i in range(16)]

    def quadro() -> None:
        r.begin_frame()
        for x, cr, cg, cb in faixas:
            r.draw_ui_rect(x, 0, 60, ALTURA, (cr, cg, cb, 255))
        r.end_frame()

    return quadro, r.shutdown


def _cena_capsula() -> Tuple[Quadro, Callable[[], None]]:
    """Mil movimentos de capsula num mundo com relevo e 400 caixas (personagens andando)."""
    from ouroboros.core.colisao3d import AABB, MundoColisao3D, Relevo
    from ouroboros.core.colisao3d.mundo import ResultadoMovimento

    m = MundoColisao3D((-60.0, -60.0, 60.0, 60.0))
    m.definir_relevo(Relevo.de_funcao(lambda x, z: 0.8 * math.sin(x * 0.2) * math.cos(z * 0.2),
                                      -60, 60, -60, 60, 1.0))
    rng = np.random.default_rng(3)
    for _ in range(400):
        x, z = rng.uniform(-55, 55, 2)
        m.adicionar(AABB((float(x), -1.0, float(z)), (float(x) + 1.5, 3.0, float(z) + 1.5)))
    m.construir()
    pes = [(float(x), 2.0, float(z)) for x, z in rng.uniform(-50, 50, (1000, 2))]
    passos = [(float(dx), -0.1, float(dz)) for dx, dz in rng.uniform(-0.3, 0.3, (1000, 2))]
    res = ResultadoMovimento()

    def quadro() -> None:
        for pe, passo in zip(pes, passos):
            m.mover_capsula(pe, 1.8, 0.35, passo, resultado=res)

    return quadro, lambda: None


def _cena_floresta() -> Tuple[Quadro, Callable[[], None]]:
    """Uma floresta de ~88 mil triangulos na placa de video (contexto ModernGL sem janela),
    960x540, uma chamada de desenho por arvore."""
    import moderngl

    from ouroboros.adapters.gl_backend.gl_renderer3d import ModernGLRenderer3D
    from ouroboros.interfaces import malhas3d
    from ouroboros.interfaces.renderer3d import translacao_e_giro_y

    ctx = moderngl.create_standalone_context()
    r = ModernGLRenderer3D(ctx, LARGURA, ALTURA)
    arvore = malhas3d.juntar(
        malhas3d.cilindro((0, 0, 0), 0.25, 2.0, (90, 60, 40), lados=8),
        malhas3d.cone((0, 1.5, 0), 1.4, 3.0, (40, 120, 60), lados=16),
        malhas3d.esfera((0, 4.2, 0), 0.9, (60, 140, 70), subdivisoes=1),
    )
    malha = arvore.criar_em(r)
    alvo = 88_000
    n = max(1, alvo // arvore.triangulos)
    rng = np.random.default_rng(4)
    modelos = [translacao_e_giro_y(float(x), 0.0, float(z), float(g))
               for x, z, g in zip(rng.uniform(-80, 80, n), rng.uniform(-160, -5, n), rng.uniform(0, 6.28, n))]
    chao = malhas3d.plano(-100, 100, -200, 10, (70, 90, 50)).criar_em(r)
    r.definir_camera((0.0, 6.0, 12.0), (0.0, 2.0, -40.0), 60.0)

    def quadro() -> None:
        r.desenhar(chao)
        for modelo in modelos:
            r.desenhar(malha, modelo)
        ctx.finish()
        r.desenhou = False

    def fim() -> None:
        r.liberar()
        ctx.release()

    quadro.triangulos = n * arvore.triangulos  # type: ignore[attr-defined]
    return quadro, fim


def _cena_camada_2d() -> Tuple[Quadro, Callable[[], None]]:
    """O fim de quadro do `GLRenderer` com um HUD (dois paineis em cantos opostos e texto): a
    camada 2D de 960x540 subindo para a placa e composta, sem 3D (contexto ModernGL sem janela;
    o `flip` da janela fica de fora)."""
    import moderngl
    import pygame

    from ouroboros.adapters.gl_backend.gl_renderer import GLRenderer

    pygame.init()
    ctx = moderngl.create_standalone_context()
    r = GLRenderer()
    r._montar(ctx, LARGURA, ALTURA)
    tela = ctx.simple_framebuffer((LARGURA, ALTURA))

    def quadro() -> None:
        r.begin_frame()
        r.draw_ui_rect(10, 10, 220, 40, (20, 20, 20, 200))
        r.draw_text(16, 16, "PONTOS 123456", 20, (255, 255, 255, 255))
        r.draw_ui_rect(LARGURA - 120, ALTURA - 40, 110, 30, (200, 40, 40, 255))
        r._compor(tela, avancar=True)
        ctx.finish()

    def fim() -> None:
        r._liberar_gl()
        tela.release()
        ctx.release()

    return quadro, fim


CENAS: List[Cena] = [
    # nome, descricao, montagem, aquecimento, medidas
    ("balas", "5 mil balas 2D opacas (draw_batch, pygame)", lambda: _cena_balas(255), 20, 200),
    ("balas_translucidas", "5 mil balas 2D com alfa 128 (draw_batch, pygame)", lambda: _cena_balas(128), 10, 100),
    ("mundo", "World.step com 10 mil entidades (fisica e gravidade)", lambda: _cena_mundo(False), 20, 300),
    ("colisao_2d", "World.step com 10 mil entidades e colisao 2D com grade", lambda: _cena_mundo(True), 10, 100),
    ("ascii", "filtro ASCII na tela inteira, 960x540 (pygame)", _cena_ascii, 10, 150),
    ("capsula", "mil movimentos de capsula com relevo e 400 caixas", _cena_capsula, 5, 100),
    ("floresta", "floresta de ~88 mil triangulos, 960x540 (ModernGL sem janela)", _cena_floresta, 20, 300),
    ("camada_2d", "fim de quadro do GLRenderer com HUD, camada 2D 960x540 (sem janela)", _cena_camada_2d, 20, 300),
]


# ----------------------------------------------------------------------------- medicao

def _sem_economia_de_energia() -> bool:
    """No Windows, tira o processo do modo de eficiencia (EcoQoS): sem isso, o sistema pode
    rodar o benchmark nos nucleos de economia, em frequencia baixa, e o numero sai ~5x pior
    conforme a janela em foco. Devolve se conseguiu (fora do Windows, False sem fazer nada)."""
    if sys.platform != "win32":
        return False
    import ctypes

    class _Estado(ctypes.Structure):
        _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong), ("StateMask", ctypes.c_ulong)]

    processo_power_throttling = 4  # PROCESS_INFORMATION_CLASS.ProcessPowerThrottling
    velocidade = 1  # PROCESS_POWER_THROTTLING_EXECUTION_SPEED: controlar, e deixar desligado
    try:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
        estado = _Estado(1, velocidade, 0)
        return bool(k32.SetProcessInformation(k32.GetCurrentProcess(), processo_power_throttling,
                                              ctypes.byref(estado), ctypes.sizeof(estado)))
    except (AttributeError, OSError):  # Windows antigo sem a chamada
        return False


def _medir(quadro: Quadro, aquecimento: int, medidas: int) -> Dict[str, float]:
    for _ in range(aquecimento):
        quadro()
    coletas = [0]

    def contar(fase: str, _info: dict) -> None:
        if fase == "start":
            coletas[0] += 1

    tempos = np.empty(medidas, np.int64)
    gc.collect()
    gc.callbacks.append(contar)
    try:
        for i in range(medidas):
            t0 = time.perf_counter_ns()
            quadro()
            tempos[i] = time.perf_counter_ns() - t0
    finally:
        gc.callbacks.remove(contar)
    us = tempos / 1000.0
    return {
        "mediana_us": round(float(np.median(us)), 1),
        "p95_us": round(float(np.percentile(us, 95)), 1),
        "p99_us": round(float(np.percentile(us, 99)), 1),
        "medidas": medidas,
        "coletas_gc": coletas[0],
    }


def _versao() -> str:
    import ouroboros
    return getattr(ouroboros, "__version__", "sem-versao")


def _sistema() -> str:
    return platform.system().lower() or "desconhecido"


def _ambiente() -> Dict[str, str]:
    import pygame
    amb = {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "pygame": pygame.version.ver,
        "processador": platform.processor() or platform.machine(),
    }
    try:
        import moderngl
        amb["moderngl"] = moderngl.__version__
    except ImportError:
        pass
    return amb


def _anterior(pasta: Path, saida: Path) -> Optional[Path]:
    candidatos = [p for p in pasta.glob(f"*-{_sistema()}.json") if p.resolve() != saida.resolve()]
    return max(candidatos, key=lambda p: p.stat().st_mtime) if candidatos else None


def _comparar(atual: dict, anterior: dict, nome_anterior: str) -> int:
    print(f"\nComparado com {nome_anterior} (engine {anterior.get('versao')}, {anterior.get('data')}):")
    if anterior.get("ambiente", {}).get("processador") != atual["ambiente"].get("processador"):
        print("  atencao: outro processador -- a comparacao vale pouco")
    piores = 0
    for nome, res in atual["cenas"].items():
        antes = anterior.get("cenas", {}).get(nome)
        if not antes or "mediana_us" not in antes or "mediana_us" not in res:
            continue
        razao = res["mediana_us"] / max(antes["mediana_us"], 1e-9)
        marca = ""
        if razao > LIMITE_MAIS_LENTO:
            marca = "  <-- MAIS LENTO"
            piores += 1
        elif razao < 1 / LIMITE_MAIS_LENTO:
            marca = "  (mais rapido)"
        print(f"  {nome:20s} {antes['mediana_us']:>10.1f} -> {res['mediana_us']:>10.1f} us  x{razao:.2f}{marca}")
    return piores


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cenas", help="nomes separados por virgula (padrao: todas)")
    ap.add_argument("--comparar", type=Path, help="JSON de outra medicao para comparar")
    ap.add_argument("--nao-gravar", action="store_true", help="nao grava o JSON em bench/")
    ap.add_argument("--saida", type=Path, help="caminho do JSON (padrao: bench/<versao>-<sistema>.json)")
    args = ap.parse_args(argv)

    _sem_economia_de_energia()
    escolhidas = {c.strip() for c in args.cenas.split(",")} if args.cenas else None
    nomes = {c[0] for c in CENAS}
    if escolhidas and escolhidas - nomes:
        ap.error(f"cena desconhecida: {', '.join(sorted(escolhidas - nomes))} (ha: {', '.join(c[0] for c in CENAS)})")

    resultado = {
        "versao": _versao(),
        "data": date.today().isoformat(),
        "sistema": _sistema(),
        "ambiente": _ambiente(),
        "cenas": {},
    }
    print(f"OuroborosEngine {resultado['versao']} -- {resultado['sistema']}, Python {resultado['ambiente']['python']}")
    for nome, descricao, montar, aquecimento, medidas in CENAS:
        if escolhidas and nome not in escolhidas:
            continue
        try:
            quadro, fim = montar()
        except Exception as erro:  # sem ModernGL/OpenGL, por exemplo
            print(f"  {nome:20s} pulada: {erro}")
            resultado["cenas"][nome] = {"descricao": descricao, "pulada": str(erro)}
            continue
        try:
            res = _medir(quadro, aquecimento, medidas)
        finally:
            fim()
        res["descricao"] = descricao
        if hasattr(quadro, "triangulos"):
            res["triangulos"] = quadro.triangulos
        resultado["cenas"][nome] = res
        gc_txt = f"  gc x{res['coletas_gc']}" if res["coletas_gc"] else ""
        print(f"  {nome:20s} mediana {res['mediana_us']:>10.1f} us   p95 {res['p95_us']:>10.1f}   "
              f"p99 {res['p99_us']:>10.1f}{gc_txt}")

    pasta = RAIZ / "bench"
    saida = args.saida or pasta / f"{resultado['versao']}-{resultado['sistema']}.json"
    anterior = args.comparar or (_anterior(pasta, saida) if pasta.exists() else None)
    piores = 0
    if anterior is not None:
        piores = _comparar(resultado, json.loads(Path(anterior).read_text(encoding="utf-8")), Path(anterior).name)
    if not args.nao_gravar:
        saida.parent.mkdir(parents=True, exist_ok=True)
        saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"\nGravado em {saida.relative_to(RAIZ) if saida.is_relative_to(RAIZ) else saida}")
    return 1 if piores else 0


if __name__ == "__main__":
    sys.exit(main())
