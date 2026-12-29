# Contexto para brainstorm: OuroborosEngine

Cole este texto no Gemini e peça: **"Faça um brainstorm de ideias para melhorar este projeto nas quatro frentes do final. Para cada ideia: o que é, por que ajuda, como implementar (APIs, arquivos, algoritmo), custo (P/M/G) e riscos. Seja concreto e cite APIs e formatos reais; diga quando um número ou limite é um chute."**

## O que é

Uma engine ECS em Python, orientada a dados, que serve de base a oito jogos pequenos de um mesmo autor (projetos pessoais, sem equipe). A promessa é "Zero-GC no gameplay": nada aloca no laço de jogo.

- **Stack:** Python 3.12, NumPy (componentes em SoA), pygame-ce (janela, 2D, áudio, entrada) e, opcional, ModernGL (OpenGL 3.3) para o 3D. pytest, ruff e import-linter. CI no GitHub Actions (Linux) com testes e contratos de importação.
- **Versão:** 0.5.0, com tags v0.3.0, v0.4.0 e v0.5.0. 67 commits. ~14.900 linhas em 129 arquivos.
- **Quem usa:** os oito jogos, cada um num repositório irmão. A engine não é publicada no PyPI.
- **Regras fixas ("constituição"):**
  1. O núcleo e as interfaces nunca importam pygame nem moderngl; só os adaptadores. O import-linter confere.
  2. Nada aloca no que roda por quadro. Os testes de colisão 3D e de replay conferem com `gc.callbacks` que o coletor não dispara.
  3. Dados estáticos em JSON, com ids por `zlib.crc32`.
  4. Método novo numa interface nunca é abstrato: tem um padrão (no-op, `None` ou `NotImplementedError`), para nenhum backend quebrar.

## Como funciona hoje

1. **Núcleo (~4.350 linhas):**
   - `World` com sparse-set e pools SoA em NumPy, `PackedEntityId` e destruição diferida;
   - sistemas 2D (movimento, colisão com grade uniforme, tiles, partículas, efeitos);
   - `grid2d` e `ModifierStack`;
   - colisão 3D (`AABB`, `Esfera`, `Capsula`, `Raio`, um `Relevo` por mapa de alturas e um mundo com grade em x/z e movimento de cápsula que desliza). Medido: ~30 µs por movimento de cápsula e ~40 µs por raio de 30 m entre 1.200 troncos;
   - projeções de câmera (de cima, 3/4, isométrica) com fila de profundidade;
   - um modo ASCII (tela de caracteres e um filtro que converte o quadro, 2 a 4 ms por quadro a 960×540).
2. **Interfaces (~1.430 linhas):**
   - `IRenderer` 2D, `IRenderer3D`, `IInputProvider`, `IAudioEngine` e `IAudioClock`;
   - backends nulos para testes sem janela;
   - construtores de malha 3D (caixa, cilindro, terreno, extrusão…).
3. **Adaptadores (~1.690 linhas):**
   - **pygame:** o `draw_batch` recebe arrays, mas desenha um sprite por vez num laço Python. Um jogo mediu 2,8 µs por entidade. Formas translúcidas criam uma superfície temporária por chamada.
   - **ModernGL:** malhas com cor por vértice, até 8 luzes e um "estilo" (resolução interna baixa, tremor de vértice, 15 bits com Bayer, neblina, grão, vinheta, fita VHS, espelho). Também recortes em pé (billboards) e leitura do quadro. Medido: ~88 mil triângulos numa malha estática em 2,3 ms por quadro numa GPU integrada. As primitivas 2D vão para uma camada RGBA de 960×540, enviada inteira à GPU a cada quadro (custo não medido).
4. **Bootstrap (~1.440 linhas):**
   - `GameLoop` com pilha de cenas. O passo é **variável**: dt de `perf_counter`, com teto, e `time.sleep` para limitar o FPS;
   - save atômico (`SaveFile`), raiz de recursos para funcionar empacotado, bancos de áudio e manifesto de texturas por JSON, tremor de tela;
   - replay genérico: bits de ação por quadro (até 64), dt e eixos opcionais, `save`/`load` em JSON com arrays zlib+base64 e conferência da versão do jogo; um hash de estado do mundo a cada N quadros acha o primeiro quadro que dessincroniza.
5. **Áudio:**
   - faixas (tocar, pausar, volume da faixa) e sons;
   - `play_spatial` com só pan de volume;
   - um relógio de áudio para jogos de ritmo, baseado na posição da música do mixer.
   - Não há volume por categoria (música, efeitos), filtro (abafar) nem atraso entre as orelhas.
6. **Módulos de gênero:** ritmo (~3.750 linhas: análise de áudio com librosa, juízes de acerto, modo osu), roguelite (~1.340), táticas (~520) e cartas (~390).
7. **Jogos de demonstração** dentro do repositório: roguelite, ritmo, platformer, táticas, cartas, uma vitrine de 6 estilos de arte e uma demo ASCII.
8. **Os oito jogos:** um bullet hell (milhares de balas, replay), um puzzle-platformer de luz com gravação de "eco" (usa o replay), um roguelite, um jogo de ritmo, um torneio por turnos, uma ação top-down, um terror 3D estilo PS1 e um jogo de evolução 3D com recortes.
   - Todos usam o `GameLoop`.
   - O de ritmo usa o módulo de ritmo. O roguelite e o platformer usam o de roguelite. Os dois 3D usam a colisão 3D e os construtores de malha.
   - **Nenhum jogo usa táticas, cartas, `ModifierStack`, projeções ou ASCII.**
9. **Testes:** 768 passando em 5 min 22 s nesta máquina (Python 3.14; o CI usa 3.12). Os de OpenGL pulam sem placa. Um script roda os testes dos oito jogos contra a engine local antes de cada mudança de comportamento.

## Limites conhecidos

- **Passo variável:** dois jogos contornaram isso sozinhos. Um acumula tempo e anda em ticks fixos para gravar o eco; o outro grava o dt de cada quadro no replay.
- **O replay não se corta:** um jogo quer "regravar a partir daqui" e outro quer "rever os últimos 5 s antes da morte". Hoje cada um monta um replay novo com fatias dos arrays.
- **O hash de estado cobre a pool inteira,** sem filtro por entidade ou campo.
- **Cada jogo fixa a engine de um jeito:**
  - instalação editável do repositório irmão;
  - `git+` sem tag (pega o que estiver na main);
  - `>=0.4.0`;
  - um wheel de um commit específico;
  - uma tag.
  
  Dois jogos estão fixados na 0.4.0 com a 0.5.0 já lançada. O script de testes roda todos contra a engine local, não contra a versão com que cada um é distribuído.
- **librosa é dependência obrigatória,** embora só o módulo de ritmo a use. Ela puxa scipy, numba e scikit-learn para jogos que nunca analisam áudio.
- **Sem benchmark fixo:** os números acima foram medidos uma vez, à mão, em marcos diferentes. Ninguém sabe se uma versão ficou mais lenta.
- **Sem captura de quadros 2D:** três jogos querem fazer trailer gravando o jogo, e hoje só o 3D lê o quadro.
- **Sem entrada de texto,** sem recarregar JSON com o jogo aberto e sem um registro de sessão comum. Quatro jogos planejam um registro em JSON Lines, cada um o seu.
- **O filtro ASCII não funciona no backend OpenGL.**
- **Colisão 3D sem degraus nem corpos que se empurram.**
- **Documentação:** um README de visão geral, um ROADMAP de 1.000 linhas com o histórico dos marcos e um CHANGELOG. Não há guia "do zero ao primeiro jogo" nem referência da API.

## As quatro frentes do brainstorm

1. **Correção e determinismo:** o que garante que um replay gravado hoje reproduz igual amanhã e em outro sistema operacional, que uma mudança na engine não quebra um jogo sem aviso, e que a regra "sem alocar no quadro" continua valendo.
2. **Desempenho:** o desenho 2D (laço por sprite, superfícies temporárias), a camada 2D sobre o 3D, como medir e acompanhar entre versões, e onde está o gargalo real para milhares de entidades.
3. **Ferramentas para fazer jogo:** o que encurta o ciclo de quem escreve um jogo sobre a engine: recarregar dados, painel de ajuste, perfil por sistema, captura para trailer, empacotamento conferido, um modelo de jogo novo, documentação.
4. **O que os jogos pediram:** passo fixo, cortar o replay, hash por entidade, volume por categoria, som abafado e atraso entre orelhas, entrada de texto, registro de sessão, fundo em gradiente no 3D, suavizar o relógio de áudio. Também o que fazer com os módulos que nenhum jogo usa e com a fixação de versão.
