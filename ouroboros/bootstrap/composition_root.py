# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""CompositionRoot: unico ponto (alem de ouroboros.adapters) que conhece World + backends concretos."""
from __future__ import annotations

from typing import Optional

from ouroboros.adapters.pygame_backend.pygame_audio_engine import PygameAudioEngine
from ouroboros.adapters.pygame_backend.pygame_input_provider import PygameInputProvider
from ouroboros.adapters.pygame_backend.pygame_renderer import PygameRenderer
from ouroboros.bootstrap.engine_config import EngineConfig
from ouroboros.bootstrap.game_loop import GameLoop
from ouroboros.core.components.schemas import COMPONENT_SCHEMAS
from ouroboros.core.grid2d import Grid2D
from ouroboros.core.memory.memory_manager import MemoryManager
from ouroboros.core.systems.collision_system import CollisionSystem
from ouroboros.core.systems.gravity_system import GravitySystem
from ouroboros.core.systems.physics_system import PhysicsSystem
from ouroboros.core.systems.spatial_grid import UniformGrid
from ouroboros.core.systems.tile_collision_system import TileCollisionSystem
from ouroboros.core.world import World

DEFAULT_MAX_COLLISION_PAIRS: int = 4096
"""Teto padrao de pares de colisao por frame -- dimensionamento de
infraestrutura (analogo a `DEFAULT_ENTITY_CAPACITY` do Pilar 1), nao um
valor de balanceamento de gameplay."""


class CompositionRoot:
    """
    Monta o `World` (Pilar 1), registra as pools genericas e os sistemas
    genericos do nucleo, e escolhe as implementacoes concretas de
    `IRenderer`/`IInputProvider`/`IAudioEngine` (Pygame hoje, importadas
    de `ouroboros.adapters.pygame_backend`; outro backend no futuro) a
    partir de `EngineConfig`. Este e o UNICO ponto do projeto -- alem
    do proprio pacote `ouroboros.adapters` -- que importa um backend
    concreto, mantendo a Regra 2 da Constituicao verificavel por
    `tooling/import_linter_contracts.ini`.

    Arquetipos/sistemas ESPECIFICOS de um produto (Roguelite ou Rhythm)
    nao sao registrados aqui -- isso e responsabilidade de um script de
    composicao proprio do produto, que usa este `CompositionRoot` como
    base e registra por cima (`world.register_archetype`/
    `world.register_system`) antes de chamar `game_loop.run()`.
    """

    def __init__(self, config: EngineConfig) -> None:
        """Guarda `config`; nao constroi nada pesado ainda (ver `build`)."""
        self._config = config

    def build_world(
        self,
        spatial_grid: Optional[UniformGrid] = None,
        tile_grid: Optional[Grid2D] = None,
        gravity_y: Optional[float] = None,
    ) -> World:
        """
        Constroi `MemoryManager` + `World`, registra as pools genericas
        (Pilar 1) e os sistemas do nucleo (`PhysicsSystem`/
        `CollisionSystem`, opcionalmente `TileCollisionSystem`/
        `GravitySystem`) -- SEM tocar nenhum backend concreto. Extraido
        de `build()` (que continua a unica forma de montar um `GameLoop`
        completo) para um produto que precisa de mais de um `World` ao
        longo do processo (ex.: um menu antes de qualquer partida, com
        cada partida trocando o `World` via `GameLoop.replace_world` --
        ver docstring de `replace_world`) poder montar um `World` novo,
        completo no Pilar 1, sem reconstruir renderer/input/audio (que
        devem sobreviver a essa troca).

        `spatial_grid`/`tile_grid`/`gravity_y`: ver docstring de `build`.
        """
        memory_manager = MemoryManager(entity_capacity=self._config.entity_capacity)
        for pool_name, dtype in COMPONENT_SCHEMAS.items():
            memory_manager.create_pool(pool_name, dtype)

        world = World(memory_manager)
        world.register_system(PhysicsSystem(memory_manager))
        world.register_system(
            CollisionSystem(
                memory_manager,
                transform_pool_name="transform",
                hitbox_pool_name="hitbox",
                max_pairs=DEFAULT_MAX_COLLISION_PAIRS,
                spatial_grid=spatial_grid,
            )
        )
        # Ordem exigida por TileCollisionSystem/GravitySystem (ver suas
        # docstrings): PhysicsSystem (ja registrado acima) -> TileCollisionSystem
        # -> GravitySystem, sempre nesta ordem relativa entre os tres.
        if tile_grid is not None:
            world.register_system(TileCollisionSystem(memory_manager, tile_grid, self._config.entity_capacity))
        if gravity_y is not None:
            world.register_system(GravitySystem(memory_manager, gravity_y))
        return world

    def build(
        self,
        spatial_grid: Optional[UniformGrid] = None,
        tile_grid: Optional[Grid2D] = None,
        gravity_y: Optional[float] = None,
    ) -> GameLoop:
        """
        Constroi um `World` completo (via `build_world`, Pilar 1),
        instancia os backends concretos escolhidos (Pilar 2 via
        `ouroboros.adapters`), e monta um `GameLoop` pronto para `run()`.

        `spatial_grid`: opcional, repassado direto pro `CollisionSystem`
        (Pilar 1) que `build_world` ja constroi -- sem ele, a deteccao de
        colisao roda em forca-bruta O(n^2) (default, preserva o
        comportamento de sempre). Um produto que ja sabe os limites do seu
        mundo (ex.: o Roguelite, a partir de uma `DungeonLayout` ja gerada)
        pode montar seu proprio `UniformGrid` e passar aqui -- `CompositionRoot`
        continua agnostico de QUALQUER conceito especifico de produto
        (nao sabe o que e uma "masmorra"), so aceita um objeto ja pronto do
        Pilar 1.

        `tile_grid`/`gravity_y` (ROADMAP M12): mesmo espirito de
        `spatial_grid` -- opcionais, `None` preserva 100% o comportamento
        de sempre (nenhum produto atual os passa). Um produto tipo
        Platformer monta sua propria `Grid2D` (Pilar 1, agnostica de
        genero) e passa aqui pra `CompositionRoot` construir/registrar
        `TileCollisionSystem`/`GravitySystem` na ordem certa -- assim
        `CompositionRoot` continua o UNICO ponto que constroi um sistema a
        partir de `MemoryManager` bruto (nenhum script de composicao de
        produto precisa de acesso direto a ele, so a `world.get_pool(...)`).
        """
        world = self.build_world(spatial_grid, tile_grid, gravity_y)

        if self._config.renderer == "gl":
            # importado so aqui: a ModernGL e opcional (extra `gl`) e jogos 2D nao precisam dela
            from ouroboros.adapters.gl_backend.gl_renderer import GLRenderer

            renderer = GLRenderer()
        else:
            renderer = PygameRenderer()
        renderer.initialize(self._config.window_width, self._config.window_height, self._config.window_title)
        if self._config.ascii_filter is not None:
            renderer.set_ascii_filter(self._config.ascii_filter)

        input_provider = PygameInputProvider()
        input_provider.load_bindings(self._config.input_bindings_path)

        audio_engine = PygameAudioEngine(canais=self._config.audio_channels)

        return GameLoop(world, renderer, input_provider, audio_engine, fixed_dt=self._config.fixed_dt)
