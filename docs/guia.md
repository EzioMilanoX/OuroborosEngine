# Do zero ao primeiro jogo

Um quadrado que anda com as setas, com teste sem janela. São seis arquivos e uns dez minutos;
no fim, uma tabela leva ao resto da engine (cenas, save, replay, painel de ajuste, executável).

> Este guia é conferido pela suíte da engine: `tests/test_guia.py` monta os arquivos abaixo
> numa pasta temporária, roda o jogo por 10 quadros sem janela e roda o teste dele. Se um
> trecho daqui parar de funcionar, o CI quebra.

## 1. A pasta

A engine fica num repositório irmão do jogo, instalada em modo editável (o jogo não leva uma
cópia dela):

```
projetos/
├── OuroborosEngine/        git clone https://github.com/<usuario>/OuroborosEngine.git
└── meu-jogo/
    ├── jogo.py
    ├── conftest.py
    ├── data/
    │   ├── config.json
    │   ├── bindings.json
    │   └── regras.json
    └── tests/
        └── test_jogo.py
```

```bash
cd meu-jogo
pip install -e ../OuroborosEngine    # numpy e pygame-ce vêm junto
```

Quando o jogo tiver um `pyproject.toml`, ele fixa a engine por tag
(`ouroboros-engine @ git+https://github.com/<usuario>/OuroborosEngine.git@vX.Y.Z`) e o
`pip install -e ../OuroborosEngine` fica por cima, só no desenvolvimento.

## 2. Os dados

A regra 3 da engine: número de jogo mora em JSON, não no código. O `EngineConfig` lê a janela,
a capacidade de entidades e onde estão os outros arquivos:

<!-- arquivo: data/config.json -->
```json
{
  "window_width": 960,
  "window_height": 540,
  "window_title": "Meu jogo",
  "entity_capacity": 256,
  "difficulty_path": "data/regras.json",
  "input_bindings_path": "data/bindings.json"
}
```

As teclas viram **ações** com nome; o código só pergunta pela ação. Uma lista vale como "ou":

<!-- arquivo: data/bindings.json -->
```json
{
  "esquerda": ["KEY_LEFT", "KEY_A"],
  "direita": ["KEY_RIGHT", "KEY_D"],
  "cima": ["KEY_UP", "KEY_W"],
  "baixo": ["KEY_DOWN", "KEY_S"]
}
```

E os números do jogo:

<!-- arquivo: data/regras.json -->
```json
{
  "velocidade": 220.0
}
```

## 3. O jogo

O `World` guarda os componentes em **pools** (um array NumPy por campo: `transform`,
`velocity`, `sprite`...). Uma entidade é um índice nessas pools, e um **arquétipo** diz quais
pools ela tem. O comportamento mora em **sistemas** (`ISystem`): o `World.step(dt)` chama o
`update` de cada um, na ordem em que foram registrados.

<!-- arquivo: jogo.py -->
```python
"""Meu primeiro jogo na OuroborosEngine: um quadrado que anda com as setas."""
import json
from dataclasses import replace
from pathlib import Path

from ouroboros.bootstrap.composition_root import CompositionRoot
from ouroboros.bootstrap.engine_config import EngineConfig
from ouroboros.bootstrap.resources import ResourceRoot
from ouroboros.core.memory.handles import unpack_index
from ouroboros.core.systems.base_system import ISystem
from ouroboros.interfaces.renderer import SHAPE_RECT

# Os dados ao lado deste arquivo (ou dentro do executavel), nunca no diretorio atual.
RECURSOS = ResourceRoot(Path(__file__).resolve().parent)


class Andar(ISystem):
    """Poe na velocidade do jogador a direcao das setas."""

    def __init__(self, entrada, jogador, velocidade):
        self.entrada = entrada
        self.jogador = jogador
        self.velocidade = velocidade

    def update(self, world, delta_time):
        e = self.entrada
        dx = e.is_action_held("direita") - e.is_action_held("esquerda")
        dy = e.is_action_held("baixo") - e.is_action_held("cima")
        pool = world.get_pool("velocity")
        linha = pool.dense_row_of(self.jogador)
        pool.active_view()["linear_x"][linha] = dx * self.velocidade
        pool.active_view()["linear_y"][linha] = dy * self.velocidade


def criar_jogador(world, x, y):
    jogador = unpack_index(world.create_entity("jogador", clear=True))
    t = world.get_pool("transform")
    tv, linha = t.active_view(), t.dense_row_of(jogador)
    tv["position_x"][linha], tv["position_y"][linha] = x, y
    tv["scale_x"][linha] = tv["scale_y"][linha] = 3.0  # as formas basicas tem 8 px
    s = world.get_pool("sprite")
    sv, linha = s.active_view(), s.dense_row_of(jogador)
    sv["texture_id"][linha] = SHAPE_RECT
    sv["tint_r"][linha], sv["tint_g"][linha], sv["tint_b"][linha], sv["tint_a"][linha] = 90, 160, 255, 255
    return jogador


def carregar_config():
    config = EngineConfig.from_json(str(RECURSOS("data", "config.json")))
    return replace(config, input_bindings_path=RECURSOS.resolve(config.input_bindings_path),
                   difficulty_path=RECURSOS.resolve(config.difficulty_path))


def montar_mundo(config, entrada):
    """O mundo sem janela nem som: o jogo e o teste montam por aqui."""
    world = CompositionRoot(config).build_world()  # pools e sistemas da engine (fisica, colisao)
    world.register_archetype("jogador", ("transform", "velocity", "sprite"))
    jogador = criar_jogador(world, config.window_width / 2, config.window_height / 2)
    regras = json.loads(Path(config.difficulty_path).read_text(encoding="utf-8"))
    world.register_system(Andar(entrada, jogador, regras["velocidade"]))
    return world, jogador


def montar():
    """O jogo inteiro: janela, teclado e som (pygame), e o mundo."""
    config = carregar_config()
    loop = CompositionRoot(config).build()
    world, _ = montar_mundo(config, loop.input_provider)
    loop.replace_world(world)
    return loop


if __name__ == "__main__":
    montar().run()
```

Três coisas para notar:

- **`build_world` e `build`.** O primeiro monta só o `World` (pools + física + colisão), sem
  janela: é o que o teste usa. O segundo monta também renderer, input e áudio (pygame) e devolve
  o `GameLoop`. O sistema recebe a entrada como `IInputProvider`, uma interface: no jogo é o
  teclado, no teste um `NullInputProvider`, num replay o que foi gravado.
- **Nada de objeto novo por quadro.** Sistema lê e escreve nas pools (`active_view()`), sem
  criar lista, dict ou objeto em `update`. É o "Zero-GC no gameplay" da engine.
- **Sem relógio e sem sorteio global dentro do `step`.** Tempo é o `delta_time`; sorteio é um
  `random.Random(semente)` da partida. Assim a mesma entrada dá sempre a mesma partida.

## 4. Rodar

```bash
python jogo.py
```

Feche a janela para sair. O `GameLoop.run()` faz, a cada quadro: ler o input, `update` da cena
do topo (a padrão chama `world.step(dt)`) e desenhar as entidades com `transform` + `sprite`.

## 5. Testar sem janela

O `conftest.py` na raiz põe o SDL em modo "dummy" antes de qualquer import do pygame e liga o
plugin de pytest da engine:

<!-- arquivo: conftest.py -->
```python
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

pytest_plugins = ["ouroboros.testing.pytest_plugin"]
```

No teste marcado `deterministico`, o `World.step` falha se algum sistema ler o relógio ou o
sorteio global. O `world_state_hash` resume o estado das pools num número: a mesma entrada tem
que dar o mesmo hash.

<!-- arquivo: tests/test_jogo.py -->
```python
import pytest
from ouroboros.bootstrap.replay import world_state_hash
from ouroboros.interfaces.null.null_input_provider import NullInputProvider

from jogo import carregar_config, montar_mundo


def andar_um_segundo(acao):
    entrada = NullInputProvider()
    world, jogador = montar_mundo(carregar_config(), entrada)
    entrada.set_action_held(acao, True)
    for _ in range(60):
        entrada.poll()
        world.step(1 / 60)
    t = world.get_pool("transform")
    x = float(t.active_view()["position_x"][t.dense_row_of(jogador)])
    return x, world_state_hash(world, ("transform",))


@pytest.mark.deterministico
def test_direita_anda_para_a_direita():
    x, _ = andar_um_segundo("direita")
    assert x > 480 + 150  # ~220 px/s por quase um segundo


@pytest.mark.deterministico
def test_mesma_entrada_mesmo_estado():
    assert andar_um_segundo("cima") == andar_um_segundo("cima")
```

```bash
pytest
```

## 6. Daqui para a frente

| Para | Use | Onde |
|---|---|---|
| Menu, pausa, telas | `IScene` + `game_loop.push_scene` / `pop_scene` | `ouroboros.bootstrap.scene` |
| Física igual em qualquer máquina | `"fixed_dt": 0.016667` no `config.json` | `bootstrap.game_loop` (`FixedStep`, `alpha`) |
| Save que nunca derruba o jogo | `SaveFile(default_save_path("MeuJogo"))` | `bootstrap.save_file` |
| Replay e "rever a morte" | `ReplayRecorder`, `ReplayInputProvider`, `world_state_hash` | `bootstrap.replay` |
| Mexer nos números com o jogo aberto | `Ajustes.registrar(...)`, `PainelAjustes`, `CenaAjustes` | `bootstrap.ajustes` |
| JSON que recarrega ao salvar | `LiveData().watch(caminho, callback)` | `bootstrap.live_data` |
| Quanto cada sistema custa | `world.enable_profiling()` + `ProfileOverlay` | `bootstrap.profile_overlay` |
| Volume de música, efeitos, interface | `audio.set_volume("music", 0.5)` | `interfaces.audio_engine` |
| Executável | `tooling/modelo_pyinstaller.spec` + `--conferir-pacote` | `bootstrap.bundle_check` |
| 3D | `"renderer": "gl"` no `config.json` (extra `[gl]`) | `interfaces.renderer3d` |

Um jogo novo já com cena, save, replay gravando, opções de volume, painel de ajuste, `.spec` e
testes de pacote e de determinismo sai do modelo `python-ouroboros` do gerador de projetos
(`_templates/novo-ouroboros.ps1`, ou `novo.ps1 -Ouroboros`).

A referência de cada classe e função sai das docstrings:

```bash
pip install -e "../OuroborosEngine[docs]"
python ../OuroborosEngine/tools/gerar_docs.py    # gera docs/api/index.html na engine
```
