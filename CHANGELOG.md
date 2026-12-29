# Changelog

O que mudou na engine, do ponto de vista de quem escreve um jogo sobre ela. O porquê
de cada marco e os detalhes técnicos ficam no [ROADMAP.md](ROADMAP.md).

## Ainda sem versão

Ferramentas, som e desempenho (onda 2, 2026-12-28): captura de quadros, som abafado com atraso entre as orelhas, relógio de áudio suavizado, painel de ajuste, guia e referência da API, e dois ganhos medidos no desenho. Tudo acréscimo; nenhum jogo precisa mudar.

### Novo: captura de quadros

- `IRenderer.ler_quadro(destino=None)` (não abstrato, padrão `None`): o último quadro apresentado em `(altura, largura, 3)` uint8 RGB, de cima para baixo; com `destino`, reaproveita o array e não aloca. O nulo devolve preto; o pygame copia a tela (com o filtro ASCII, se ligado); o GL compõe de novo o 3D e a camada 2D fora da tela.
- `ouroboros.bootstrap.gravar_quadros`: `GravadorDeQuadros` manda os quadros ao FFmpeg por pipe numa thread (buffers pré-alocados girando numa fila); sem FFmpeg, PNGs numerados e o comando para juntá-los depois. `gravar_replay(loop, fonte, destino, a_cada=1)` toca um replay em passo fixo e grava cada quadro, sem engasgo porque não é tempo real. A flag `--gravar-quadros` fica com cada jogo (exemplo no docstring).

### Novo: som abafado e atraso entre as orelhas

- `play_spatial(id, volume, pan, abafar=0.0)` e `IAudioEngine.preparar_espacial(id)` (no banco JSON, `"spatial": true`). Só o som preparado ganha variantes, calculadas no carregamento: 3 níveis de passa-baixa (4000, 1600 e 700 Hz, chute; o de 700 Hz é o filtro do TerrorPS1) e atraso de até 29 amostras (~0,65 ms) na orelha do outro lado, em 2 degraus. Tocar não aloca. Custo: 19 cópias por som preparado (1 s estéreo ≈ 3,3 MB).
- `PygameAudioEngine(niveis_abafar=..., degraus_atraso=...)`.
- **Corrigido:** `play_one_shot` herdava o pan deixado no canal por um `play_spatial`; `play_spatial` saía multiplicado pelo volume do último `play_one_shot` do mesmo som; cada disparo criava um objeto `Channel`.

### Mudou: o relógio de áudio do pygame é suavizado

- Medido com WASAPI e DirectSound: o `get_pos()` tem serrote de ±6 ms e volta no tempo ~14 vezes por segundo. Um filtro alfa-beta sobre `perf_counter` deixa o relógio 3 a 5 vezes mais liso, nunca volta dentro de uma reprodução e tem atraso médio abaixo de 1 ms (a calibração de latência dos jogos não muda). Salto acima de 100 ms (engasgo, laço da faixa) é seguido direto.

### Novo: painel de ajuste

- `ouroboros.bootstrap.ajustes`: `Ajustes.registrar("dano", 0, 100, passo=1)`, leitura por `ajustes["dano"]`, nome com ponto vira seção no JSON, `salvar` atômico mantendo o resto do arquivo, `vigiar(live_data)` para o arquivo editado à mão. `PainelAjustes` (F1 abre, setas escolhem e mudam, F5 salva; sem alocar no quadro parado), `CenaAjustes`, `BINDINGS_SUGERIDOS` e `disponivel()` (falso no executável).

### Novo: guia, referência e modelo de jogo

- `docs/guia.md`, "do zero ao primeiro jogo", conferido pela suíte (`tests/integration/test_guia.py` roda o código do guia).
- `python tools/gerar_docs.py` gera a referência da API pelo pdoc em `docs/api/` (extra opcional `[docs]`); o CI sobe a referência como artefato.
- O modelo de jogo sobre a engine fica em `PersonalProjects/_templates/python-ouroboros` (fora deste repositório).

### Mais rápido

- `PygameRenderer.draw_batch` com carimbos em cache e `fblits` em blocos, e a ordem por camada sem `argsort`: `balas` 7375 → 1541 µs, `balas_translucidas` 12013 → 1827 µs, sem coletas de lixo. Opacos de tamanho ímpar podem deslocar 1 px; rotação continua ignorada, como antes.
- A camada 2D do `GLRenderer` sobe direto da memória do pygame (sem `tobytes`; o y é invertido no shader): 2112 → 818 µs no fim de quadro. O retângulo sujo foi medido e descartado (achar o retângulo custava mais do que economizava com HUD nos cantos).
- `tools/bench.py`: cena nova `camada_2d`, e o bench tira o processo do modo de eficiência do Windows 11, que jogava as medidas para os núcleos lentos (saltos de 7 para 45 ms).

### Proteger os jogos (fase 4)

Proteger os jogos (fase 4 do plano): replays de referência, CI em Linux e Windows rodando também os jogos públicos, "não alocar" medido de verdade e a mesma suíte de contrato para todos os backends. Tudo acréscimo; nenhum jogo precisa mudar.

### Novo: `ouroboros.testing.assert_no_allocations` (alias `sem_alocar`)

- `assert_no_allocations(fn, n=1000, *, warmup=1, max_peak_bytes=0, max_net_bytes=256, max_collections=0, top=8)`:
  aquece, roda `fn` `n` vezes com o `tracemalloc` ligado e falha se passar do **pico**
  (a maior alocação temporária, mesmo solta na mesma chamada), do **saldo** (o que ficou alocado)
  ou das **coletas** do `gc`. Desconta o custo da própria medida e mede duas rodadas, ficando com a
  menor (o que acontece uma vez só não conta). A mensagem de erro diz as linhas que alocaram numa
  chamada (por `sys.monitoring`, Python 3.12+) e o topo do `tracemalloc.Snapshot` para o saldo.
- `measure_allocations(fn, n)` só mede (`AllocationReport`: `peak_bytes`, `net_bytes`, `collections`).
- O `gc.callbacks` sozinho só via o que passa do limiar do coletor; isto pega o objeto pequeno criado e
  solto a cada quadro. O pico padrão é 0 no Python 3.14+ e 512 B antes dele
  (`DEFAULT_MAX_PEAK_BYTES`): o 3.12 aloca por chamada objetos do interpretador (o iterador do `for`, um
  int acima de 256) que o 3.14 reaproveita. Pico 0 é Python puro: uma ufunc do numpy, mesmo com `out=`, monta ~100-200 B de
  argumentos por chamada, e uma fatia cria o objeto da view. Caminho assim passa um `max_peak_bytes`
  folgado (1 KB) com um comentário; o limite ainda pega o array temporário de verdade.
- Medido nos caminhos quentes: a colisão 3D (`mover_capsula`, `raycast`, `sobrepoe_esfera`), o
  `FixedStep`, o `tick_fixed`, gravar e tocar replay não alocam nada; o `world_state_hash` aloca só as
  views do numpy (~200 B por chamada, a cada N quadros).
- **Corrigido:** `ReplayRecorder.record` com eixos criava um `enumerate` e uma fatia de array por quadro
  (~140 B); `NullInputProvider.poll` copiava dois dicionários por quadro. Os dois não alocam mais.
- **Achado, não corrigido:** a colisão 2D (`CollisionSystem`) aloca arrays temporários do numpy a cada
  quadro: ~5 MB de pico com 300 entidades na força bruta, ~90 KB com a `UniformGrid` (o laço por célula
  cria views e inteiros). Não dispara o coletor (array do numpy não é rastreado pelo `gc`), mas aloca.

### Novo: replays de referência das demos

- `tests/replays/`: um replay curto (5 a 8 s, passo fixo de 1/60) do roguelite, do platformer, do jogo
  de ritmo (do menu à música, com pausa no meio) e do tactics. O teste toca cada um sem janela e confere
  o `world_state_hash` a cada 60 quadros contra o gravado, dizendo entre quais quadros divergiu e como
  regravar. Roda com a marca `deterministico`.
- `python tools/gravar_replays.py [demo...]` regrava (quando a mudança é de propósito);
  `--conferir` só diz quais mudariam. O roteiro de entrada de cada demo está em `tests/replays/demos.py`.
- A demo de ritmo segue o relógio do áudio; no replay, a música é simulada (o relógio anda 1/60 s por
  passo e para na pausa).
- **Corrigido na demo de ritmo:** o tremor de tela usava o sorteio global e as partículas um gerador sem
  semente; agora os dois têm semente (`SEMENTE_DO_ENFEITE`), no modo de lanes e no Osu!.

### Novo: a mesma suíte para todos os backends

- `tests/interfaces/test_contrato_das_interfaces.py` congela a lista dos 36 métodos abstratos de cada
  interface (`IRenderer`, `IRenderer3D`, `IInputProvider`, `IAudioEngine`, `IAudioClock`): método abstrato
  novo quebra o teste, com a regra 4 na mensagem. E chama cada método público de cada interface contra o
  nulo, o pygame (SDL dummy), o `ReplayInputProvider` e o GL, conferindo que não explode e devolve o tipo
  do contrato. Método novo na interface sem chamada no contrato também quebra.
- O `GLRenderer` precisa de janela com OpenGL e pula com o SDL dummy (passa com
  `SDL_VIDEODRIVER=windows`); o `IRenderer3D` do GL roda num contexto sem janela e pula só sem OpenGL.
- **Corrigido:** `ModernGLRenderer3D.ler_pixels()` antes do primeiro quadro levantava `AttributeError`;
  agora devolve `None`, como o contrato diz.

### CI

- `.github/workflows/ci.yml`: a suíte em `ubuntu-latest` e `windows-latest` (Python 3.12).
- `.github/workflows/jogos.yml` (novo): em PR e push no main, clona os jogos públicos (BulletHell,
  Penumbra, Hertz & Beats, Karmabound, Ryoiki, TerrorPS1) e roda o pytest de cada um sem janela, contra
  a engine do commit (editável por cima) e, só para informar, contra a tag que cada um fixa. Os privados
  (ImpureBloodline, Biogenia) continuam só no `tools/testar_jogos.ps1`.
- `tools/deps_do_jogo.py <pasta> [--engine pr|fixada]`: o que um jogo precisa instalar para rodar os
  testes (do `pyproject.toml` e dos `requirements*.txt`), trocando a engine dele por esta pasta.

## 0.7.0 (2026-12-23)

Passo fixo, hash recortado, texto digitado e céu no 3D. Tudo é acréscimo: um jogo que não usa nada disso funciona como na 0.6.1. O Penumbra já roda a fita do eco no `FixedStep`.

### Novo: passo fixo opcional no `GameLoop`

- `GameLoop(..., fixed_dt=1/120, max_steps_per_frame=None)`, `loop.set_fixed_step(dt)` (ou
  `None` para desligar) ou `"fixed_dt": 0.008333` no JSON da configuração
  (`EngineConfig.fixed_dt`, levado pelo `CompositionRoot`). Cada quadro acumula o tempo real e
  roda `update(world, fixed_dt)` da cena do topo quantas vezes couber, depois desenha uma vez.
- `loop.alpha`: a fração do próximo passo já decorrida (0 a 1), para interpolar o desenho entre
  o estado anterior e o atual. Sem passo fixo é sempre 1.0.
- Tetos para máquina lenta não entrar em espiral: o acumulador para em 0,25 s
  (`MAX_ACCUMULATED_SECONDS`; o excesso é descartado) e um quadro roda no máximo
  `max_steps_per_frame` passos (padrão: os que cabem em 0,1 s, 6 a 1/60 e 12 a 1/120).
- **O `poll()` da entrada vai junto com o passo** (um por passo, nenhum em quadro sem passo):
  `is_action_pressed` vale em exatamente um passo e o `ReplayInputProvider` anda um quadro
  gravado por passo. Grave o replay dentro do `update` da cena.
- `loop.tick_fixed(segundos)`: um quadro do passo fixo, para dirigir o laço à mão (como o
  `tick_once`). `FixedStep(step_seconds, max_accumulated_seconds=0.25, max_steps_per_frame=None)`
  é o acumulador sozinho (`advance(segundos) -> passos`, `alpha`, `reset()`, `dropped_seconds`),
  para usar dentro de uma cena, como a fita do eco do Penumbra.
- **Sem `fixed_dt` nada muda:** `run()` e `tick_once` são os de antes.

### Novo: `world_state_hash` por entidade ou campo

- `world_state_hash(world, pools, seed=0, *, entities=None, fields=None)`. `entities`: só essas
  entidades (um índice global ou vários), na ordem do id; a contagem da pool fica de fora e a
  entidade sem o componente entra como ausente. `fields`: só esses campos, numa lista para todas
  as pools ou num dicionário por pool (`{"transform": ("position_x", "position_y")}`; a pool fora
  do dicionário entra inteira). Campo que não existe levanta `KeyError`.
- Sem `entities` nem `fields`, o hash é o mesmo de antes, bit a bit: replays já gravados
  continuam batendo.

### Novo: texto digitado na entrada

- `IInputProvider.get_text_input() -> str`: o texto digitado desde o `poll()` anterior, já
  composto pelo sistema (acento, layout do teclado, IME). Vazio na maioria dos quadros. Para
  campo de texto: nome no recorde, semente digitada, busca, painel. Apagar e confirmar continuam
  sendo ações do arquivo de bindings (`"KEY_BACKSPACE"`, `"KEY_RETURN"`).
- Não é abstrato: o default devolve `""`, e backend escrito antes continua valendo.
- `PygameInputProvider`: junta os eventos `TEXTINPUT` do quadro; Ctrl+V (Cmd+V no Mac) cola o
  texto da área de transferência, só com os caracteres imprimíveis.
- `NullInputProvider.type_text(texto)`: para testes; chega no próximo `poll()` e só nele.
- Replay: `ReplayRecorder(..., text=True)` grava o texto, só nos quadros em que houve texto, e o
  `ReplayInputProvider` devolve no mesmo quadro. Acompanha `truncated`, `window` e
  `resume_from`. Sem `text=True`, o arquivo é o de antes, e o `ReplayInputProvider` devolve `""`.

### Novo: céu em gradiente no 3D

- `IRenderer3D.definir_ceu(Ceu3D(baixo, horizonte, alto, faixa_neblina=0.15))`; `None` volta ao
  fundo liso de `Estilo3D.fundo`. Cores em 0..1. Não é abstrato: o default não faz nada.
- No `gl_backend`: pintado na tela inteira antes das malhas, sem entrar no z-buffer. A cor vem
  da direção do olhar, então o horizonte fica no lugar quando a câmera olha para cima ou para
  baixo. Passa pelos mesmos bits de cor e pontilhado do estilo.
- Neblina: a faixa em volta do horizonte (`faixa_neblina`, no seno do ângulo) se mistura com a
  `neblina_cor` na proporção em que a neblina chega ao `longe` da câmera. O cenário que some na
  neblina encosta num horizonte da mesma cor, e o céu de cima continua aparecendo. Sem neblina no
  estilo, o céu é só o gradiente.
- **Sem `definir_ceu` nada muda:** o quadro limpa com `Estilo3D.fundo`, como antes.

## 0.6.1 (2026-12-22)

### Corrigido: som de arquivo no jogo empacotado

- `load_audio_bank`: o `path` relativo de uma entrada `"type": "file"` agora é relativo à pasta
  do banco JSON, não à pasta de onde o jogo foi aberto (no executável, a pasta atual é outra e
  o som não carregava). Se o arquivo não estiver ao lado do banco, o caminho fica como veio,
  como até a 0.6.0. Caminho absoluto não muda.

### Mudou: `SessionLog.event` recusa `tipo` e `sessao`

- Os dois são campos da própria linha (o `kind` e o id da sessão). Passados como campo, antes
  sobrescreviam o valor em silêncio; agora levantam `ValueError` com o nome sugerido
  (`sala_tipo`). `t=` continua trocando o tempo de propósito. Lista em
  `session_log.RESERVED_FIELDS`.

## 0.6.0 (2026-12-16)

### Mudou: a librosa é opcional (extra `[ritmo]`)

- As dependências obrigatórias agora são só `numpy` e `pygame-ce`. A librosa (que traz scipy,
  numba e scikit-learn) só é usada pela análise de áudio offline (`ouroboros.rhythm.offline`)
  e foi para o extra `ritmo`: `pip install "ouroboros-engine[ritmo]"`. Sem ela, importar a
  análise offline dá um `ImportError` que diz como instalar; o jogo de ritmo em tempo real
  (`ouroboros.rhythm.runtime`) nunca precisou dela.
- **Quem gera beatmap** (Hertz & Beats) precisa pedir o extra ao fixar a engine.

### Mudou: o mixer abre com 32 canais de efeito

- `PygameAudioEngine(canais=32)` garante pelo menos 32 canais (o pygame abre com 8, e o nono
  som simultâneo cortava um dos outros). Nunca diminui: se o jogo já abriu mais, ficam os
  dele. Pelo JSON da configuração: `"audio_channels": 48` (`EngineConfig.audio_channels`).

### Novo: benchmark fixo (`tools/bench.py`)

- Sete cenas sem janela: 5 mil balas 2D (opacas e translúcidas), `World.step` com 10 mil
  entidades (com e sem a colisão 2D), o filtro ASCII em 960×540, mil movimentos de cápsula e
  uma floresta de ~88 mil triângulos na ModernGL. Mediana, p95, p99 e quantas vezes o coletor
  de lixo rodou; um JSON por versão e sistema em `bench/`, comparado com o anterior (aponta o
  que ficou mais de 15% mais lento). Só compare medições da mesma máquina.

### Novo: cortar o replay

- `Replay.truncated(n)`: os `n` primeiros quadros, com os mesmos metadados e os hashes de antes
  do corte. `Replay.window(a, b=None)`: para mostrar só de `a` a `b` (o "rever a morte":
  `replay.window(len(replay) - 300)`). Sem foto do mundo, o trecho re-simula desde o quadro 0:
  o jogo roda sem desenhar enquanto `ReplayInputProvider.before_start()` for verdadeiro.
  `start_frame` vai no arquivo; um leitor antigo o ignora e mostra tudo.
- `ReplayRecorder.resume_from(replay, n)`: a gravação começa com os `n` primeiros quadros de
  outro replay (semente, `meta` e hashes junto). O jogo toca esse trecho e segue gravando ao
  vivo: o "regravar a partir daqui" do Penumbra.

### Novo: perfil por sistema

- `world.enable_profiling(frames=120)` devolve um `SystemProfiler`: cada `world.step` mede
  cada sistema com `perf_counter_ns` num anel fixo, sem acionar o coletor. `stats()` dá média
  e pior em ms por sistema, `total()` o passo inteiro. `disable_profiling()` desliga.
- `ProfileOverlay(perfil)` (`ouroboros.bootstrap.profile_overlay`): o painel, numa tecla de
  desenvolvedor (`toggle()`), com uma barra por sistema contra os 16,6 ms do quadro. Refaz o
  texto 4 vezes por segundo.

### Novo: volume por categoria

- `IAudioEngine.set_volume(categoria, v)`, `get_volume` e `set_sound_category(som, categoria)`,
  com as categorias `master`, `music`, `sfx` e `ui` (`AUDIO_CATEGORIES`). Multiplicam: o som
  toca com volume do disparo × categoria × geral; a faixa com `set_track_volume` × `music` ×
  `master`. Todo som é `sfx` até dizer outra coisa. Métodos não abstratos: backend antigo
  continua válido.
- No banco de SFX (JSON), `"category": "ui"` numa entrada. Categoria desconhecida é erro na
  carga, antes de registrar qualquer som.

### Novo: registro de sessão (`ouroboros.bootstrap.session_log`)

- `SessionLog(caminho, game_version=)`: eventos em JSON Lines, ao lado do save
  (`default_save_path("Jogo", "sessao.jsonl")`). `event(tipo, **campos)` só guarda; `flush()`
  grava (no fim da fase, ao sair); `critical(...)` grava na hora; `close()` fecha com a
  duração. Como o `SaveFile`, nunca levanta: o que não grava conta em `lost_lines`. Passou de
  5 MB, o arquivo antigo vira `.1.jsonl`. `read_session_log` lê de volta.

### Novo: JSON que recarrega com o jogo aberto (`ouroboros.bootstrap.live_data`)

- `LiveData().watch(caminho, callback)` e `update(dt)` a cada quadro: a cada 0,5 s confere o
  `st_mtime_ns` e, se mudou, chama o callback com o JSON novo. Arquivo sumindo ou vazio no
  meio de um salvamento, ou com erro de digitação (fica em `errors`), não derruba nada:
  tenta de novo na próxima conferência. Só para o modo de desenvolvedor.

### Novo: conferir o pacote (`ouroboros.bootstrap.bundle_check`)

- Uma lista de padrões (`"data/beatmaps/*.json"`) gera os `datas` do PyInstaller
  (`bundle_datas`) e o `bundle_manifest.json` com a lista exata (`write_bundle_manifest`).
  Padrão que não acha arquivo para o build.
- `check_bundle_if_asked(recursos)` no começo do `main`: com `--conferir-pacote`, o
  executável confere o manifesto, imprime o que falta e sai com 1 (0 se está tudo lá).
- Modelo de `.spec` em `tooling/modelo_pyinstaller.spec`.

### Novo: determinismo vigiado (`ouroboros.testing`)

- `forbid_nondeterminism()`: enquanto dura, o relógio (`time.time`, `perf_counter`,
  `monotonic`...), o `random` global, o `numpy.random` global e `default_rng()` sem semente
  levantam `NondeterminismError`. Geradores com semente passam.
- Plugin de pytest: `pytest_plugins = ["ouroboros.testing.pytest_plugin"]` no `conftest.py` da
  raiz e `@pytest.mark.deterministico` no teste; cada `World.step` roda vigiado, o resto do
  teste não.
- No ruff da engine, `NPY002` e uma lista de `banned-api` pegam o sorteio global no código.
  O `S311` ficou de fora porque também acusa `random.Random(semente)`. Os jogos podem copiar
  o bloco `[tool.ruff.lint]` do `pyproject.toml`.

### Testes

- Os testes que levam segundos (a vitrine de estilos e a força bruta da colisão 3D, ~4 dos
  ~5 minutos) estão marcados `lento` e ficam fora do `pytest` do dia a dia; `pytest -m ""`
  roda tudo, como o CI.

## 0.5.0 (2026-11-26)

### Novo: projeções de câmera (`ouroboros.core.projecao`) — M20

- `Projecao(modo, centro=, tela=, zoom=, escala_y=0.62, escala_iso=0.5, escala_z=1.0)` com três
  modos: `DE_CIMA`, `TRES_QUARTOS` (o chão achatado por `escala_y` e a altura z subindo na
  tela, as mesmas contas do Ryoiki) e `ISOMETRICA` (chão girado 45° e achatado, o losango 2:1).
- `tela_de(x, y, z)` / `mundo_de(sx, sy, z=0)` (a inversa no plano da altura z), `tela_x`/
  `tela_y` (escalar sem tupla), `profundidade(x, y)` (a chave de ordem de desenho, que não
  depende da câmera) e `centralizar`.
- Em lote, escrevendo em arrays já alocados: `tela_de_lote`, `mundo_de_lote`,
  `profundidade_lote` (`reservar(n)` no carregamento e não aloca mais).
- No chão: `eixos_elipse_chao(raio)`, `pontos_elipse_chao(x, y, raio, out=)` e
  `sombra(x, y, z, raio)` (encolhe e clareia com a altura).
- `FilaProfundidade(capacidade)`: `adicionar(id, profundidade, z, camada)` por quadro e
  `ordenar()` devolve os ids de trás para a frente (profundidade, depois z, depois camada),
  ordenando no lugar, sem alocar.

### Novo: modo ASCII (`ouroboros.core.ascii` + adapter pygame) — M22

- `TelaAscii(colunas, linhas, cor=, fundo=)`: caracteres, cor de frente e fundo opcional em
  arrays NumPy; `limpar`, `por`, `texto`, `linha` (escolhe `-|/\` pela inclinação),
  `retangulo`, `elipse` (cheia ou só a borda) e `sprite`.
- `SpriteAscii(arte, cor=, cor_por_caractere=, mapa_cores=, paleta=, transparente=" ",
  ancora=)`: arte de várias linhas, caractere transparente, âncora nos pés e espelho pronto
  (troca `/`↔`\`, `(`↔`)`, `<`↔`>`, `[`↔`]`…); `AnimacaoAscii(quadros, fps, laco)`.
- `IRenderer.draw_ascii(tela, x, y, tamanho)` e `ascii_cell_size(tamanho)`: no pygame, fonte
  monoespaçada com cache de glifos por caractere + cor (nada é renderizado de novo a cada
  quadro).
- Filtro ASCII: `IRenderer.set_ascii_filter(FiltroAscii(...))` converte o quadro já desenhado
  em caracteres pela luminância de cada célula (rampa `" .:-=+*#%@"`), com a cor média da
  célula, realce, fundo e `area` (deixe o HUD de fora). Desligado por padrão; também liga pelo
  JSON da configuração (`"ascii_filter": true` ou um objeto com os campos). Ainda não vale no
  `GLRenderer` (`draw_ascii` vale).
- Novos métodos da interface não são abstratos (no-op/`None`): nenhum backend quebra.

### Demo: ASCII Knight (`games/ascii_knight/`)

- Cavaleiro em arte ASCII (parado, andando, golpe de espada, pulo; vira para os dois lados) numa
  arena 3/4 com pilares, árvores, duas gosmas e um morcego, ordenados pela fila de
  profundidade, com sombra elíptica e pulo. F troca ASCII nativo / filtro ASCII / render
  normal; P troca a projeção. `python -m games.ascii_knight.main`.

### Ferramentas

- Zero-GC conferido com `gc.callbacks` nos testes de projeção, fila e primitivas ASCII.

## 0.4.0 (2026-11-24)

### Novo: colisão 3D (`ouroboros.core.colisao3d`) — M21, passo 1

- Primitivas `AABB`, `Esfera`, `Capsula` (com `Capsula.em_pe(pe, altura, raio)` para
  personagens) e `Raio`; `sobrepoe`, `contato` (normal + profundidade para empurrar para
  fora), `raycast` e `raio_triangulo`, puros e testados contra força bruta.
- `Relevo`: chão por mapa de alturas (`Relevo.de_funcao(altura, x0, x1, z0, z1, passo)`),
  com `altura`, `normal` e `raycast` exatos — a mesma superfície que o `terreno` desenha.
- `MundoColisao3D`: o cenário sólido em arrays pré-alocados, grade espacial em x/z
  (broadphase), camadas/máscara, `consultar`, `sobrepoe_esfera/capsula`, `raycast`
  (percorre a grade célula a célula) e `tem_visao`.
- Movimento que desliza: `mover_capsula`/`mover_esfera` em passos de meio raio (não
  atravessa parede fina), assenta no chão, rampa até `rampa_max_graus` é chão e mais
  íngreme é parede; `ResultadoMovimento.no_chao`/`bateu`/`ajustar_velocidade`.
- Zero-GC no caminho quente: mover e lançar raio não disparam o coletor (há teste).

### Novo: construtores de malha (`ouroboros.interfaces.malhas3d`) — M21, passo 1

- `caixa`, `bloco` (mesma assinatura da vitrine/TerrorPS1), `plano`, `terreno(relevo)`,
  `disco`, `cilindro` (afinando, ou `cone`), `esfera` (icosfera) e `extrusao` (polígono em
  x/z levantado, convexo ou não; `triangular_poligono` por corte de orelhas).
- Tudo devolve `Malha` (os arrays de `IRenderer3D.criar_malha`), com os triângulos virados
  para fora; `+`/`juntar`, `transformada`, `girada`, `com_cor`, `aabb`, `criar_em(r3d)` e
  `Malha.de_triangulos` (lê o formato antigo de lista de triângulos).

### Novo: replay (`ouroboros.bootstrap.replay`)

- Subiu do BulletHell e ficou genérico: `ReplayRecorder` (entradas por quadro em bits, dt,
  eixos e cursor opcionais, semente, versão do jogo, `meta`; arrays pré-alocados),
  `ReplayInputProvider` (um `IInputProvider` que toca a gravação), `Replay.save`/`load`
  (JSON com arrays comprimidos, escrita atômica pelo `SaveFile`, `ReplayError` para
  arquivo ruim, formato novo demais ou outra versão do jogo).
- Dessincronização opcional: `hash_every=N` + `world_state_hash(world, pools)` grava um
  CRC32 do estado a cada N quadros; `ReplayInputProvider.verify` aponta o primeiro quadro
  diferente (`desync_frame`).

### Ferramentas

- `ruff check .` volta a passar: regras fixadas em `[tool.ruff]` (as antigas regras padrão,
  E4/E7/E9/F — o ruff 0.16 ampliou o padrão) e 16 imports/variáveis sem uso removidos.
- Contrato do import-linter: `ouroboros.bootstrap.replay` também não pode importar pygame.
