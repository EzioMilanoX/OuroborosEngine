# CLAUDE.md — OuroborosEngine

Guia para o Claude Code neste projeto. Idioma: PT-BR (docstrings e comentários sem acento,
como o resto do código; docs `.md` com acento).

## O que é
Engine ECS compartilhada, orientada a dados (SoA em NumPy) e **Zero-GC no gameplay**. Jogos
irmãos em `../` a consomem: BulletHell, Penumbra, ImpureBloodline, Hertz & Beats, Karmabound,
Ryoiki, TerrorPS1, Biogenia. Visão geral em [README.md](README.md); marcos e decisões em
[ROADMAP.md](ROADMAP.md); o que mudou para quem usa em [CHANGELOG.md](CHANGELOG.md).

## Rodar / verificar
```bash
pip install -e ".[dev,ritmo]"      # [ritmo]: librosa (analise offline); [gl]: o 3D (moderngl)
pytest                             # ~1 min, sem os marcados `lento`; testes de GL pulam sem OpenGL
pytest -m ""                       # tudo (~5 min): antes de commitar, e o que o CI roda
python tools/bench.py              # benchmark fixo; compara com o JSON anterior em bench/
python tools/gravar_replays.py     # regrava os replays de referencia das demos (so mudanca de proposito)
ruff check .                       # regras fixadas em [tool.ruff] (E4/E7/E9/F)
lint-imports --config tooling/import_linter_contracts.ini
powershell -File tools/testar_jogos.ps1   # todos os jogos; antes de commitar mudança de comportamento
```
`lint-imports` não vem instalado nesta máquina: `pip install --target <pasta temporária>
import-linter` e rode com `PYTHONPATH` apontando para ela (sem mexer no Python global).

O CI (`.github/workflows/ci.yml`) roda a suíte em Linux e Windows; o `jogos.yml` clona os jogos
públicos e roda o pytest de cada um contra a engine do commit (e, só informando, contra a tag
que cada um fixa), com `tools/deps_do_jogo.py` montando a instalação. Os privados (ImpureBloodline,
Biogenia) ficam só no `testar_jogos.ps1`.

## Constituição (não quebrar)
1. `ouroboros.core`/`interfaces`/produtos nunca importam pygame nem moderngl — só
   `adapters` e o `composition_root`. Módulo novo em `bootstrap` entra na lista do contrato 2.
2. Zero-GC no que roda por quadro: buffers pré-alocados, resultado em objeto reaproveitável.
   Os testes de colisão e de replay conferem com `ouroboros.testing.sem_alocar` (o
   `tracemalloc`: pico, saldo e coletas) que o caminho quente não aloca — faça o mesmo para API
   nova de quadro. Numpy com ufunc/fatia aloca ~100-200 B de argumentos: passe um
   `max_peak_bytes` folgado com comentário, nunca um temporário de verdade.
3. Dados em `data/*.json`, ids por `zlib.crc32`.
4. API nova em interface: método **não abstrato** com default (no-op/`None`/
   `NotImplementedError`), para nenhum backend existente quebrar. O teste de contrato das
   interfaces congela os abstratos de hoje e quebra se aparecer um novo.

## Mapa rápido
- `core/` — World, pools, sistemas 2D, `grid2d`, **`colisao3d/`** (primitivas, `Relevo`,
  `MundoColisao3D` com grade em x/z e movimento que desliza), **`projecao`** (`Projecao` de
  cima/3/4/isométrica, `FilaProfundidade`) e **`ascii`** (`TelaAscii`, `SpriteAscii`,
  `FiltroAscii`).
- `interfaces/` — ABCs (renderer 2D, `renderer3d` com céu em gradiente em `definir_ceu`, input
  com texto digitado em `get_text_input`, áudio com volume por categoria em `AudioMix`), backends
  nulos e **`malhas3d`** (construtores de malha para `IRenderer3D.criar_malha`).
- `adapters/` — pygame (com `ascii_pygame`: glifos em cache e o filtro ASCII) e `gl_backend`
  (ModernGL, OpenGL 3.3).
- `bootstrap/` — composição, game loop (passo fixo opcional: `fixed_dt`, `FixedStep`, `alpha`),
  cenas, save atômico, **`replay`** (com corte, regravação e `world_state_hash` por
  entidade/campo), **`session_log`** (JSON Lines ao lado do save), **`live_data`** (JSON que
  recarrega), **`bundle_check`** (`--conferir-pacote`; modelo em `tooling/modelo_pyinstaller.spec`)
  e **`profile_overlay`** (o painel do `World.enable_profiling`).
- `testing/` — `forbid_nondeterminism` e o plugin de pytest com a marca `deterministico`
  (`World.step` sem relógio nem sorteio global), ligado em `tests/conftest.py`; e
  **`assert_no_allocations`/`sem_alocar`** (o Zero-GC medido pelo `tracemalloc`, com as linhas que
  alocaram na mensagem).
- `tests/replays/` — replays de referência das demos (roteiros em `demos.py`), tocados sem janela
  conferindo o hash a cada 60 quadros. `tests/interfaces/test_contrato_das_interfaces.py` congela os
  36 métodos abstratos (regra 4) e chama cada método de interface em cada backend.
- `games/` — vertical slices, a vitrine de estilos (o 3D de CPU em `tres_d.py` ainda tem
  os construtores antigos) e o `ascii_knight` (demo de projeções e do modo ASCII).

## Convenções da API 3D
y para cima; triângulos soltos (sem índice), virados para fora (anti-horário visto de fora).
Nomes em português no 3D (`criar_malha`, `mover_capsula`), como o `renderer3d`; o resto da
engine é em inglês. O `terreno` e o `Relevo` dividem a célula pela mesma diagonal — não mude
uma sem a outra.

## Versão e release
`pyproject.toml` e `ouroboros/__init__.py` em **0.7.0**. Não suba a versão por conta própria:
o que entrar sem release vai em "Ainda sem versão" no CHANGELOG.

Os oito jogos fixam a engine do mesmo jeito, por tag:
`ouroboros-engine @ git+https://github.com/EzioMilanoX/OuroborosEngine.git@vX.Y.Z` no
`pyproject.toml` (BulletHell e ImpureBloodline, sem pyproject, num `requirements-engine.txt`);
em desenvolvimento, `-e ../OuroborosEngine` por cima. O `testar_jogos.ps1` mostra a tag de cada
um e avisa quem está atrás. A cada release, suba a tag em todos. Jogo que precisa de algo ainda
sem release fica no desenvolvimento editável até a tag sair.

Antes de mexer na performance, rode `python tools/bench.py` (o número de antes) e depois de
novo: ele compara com o JSON anterior da mesma máquina em `bench/`.

## Regras de trabalho
- Mudança de comportamento compartilhado começa aqui, não no jogo; depois `testar_jogos.ps1`.
- Só commitar/push quando o Enzo pedir.
