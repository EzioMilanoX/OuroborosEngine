# Brainstorm do Claude: OuroborosEngine (2026-12-15)

Base:
- o código (~14.900 linhas em 129 arquivos), o CLAUDE.md, o README, o ROADMAP e o CHANGELOG;
- os testes: 768 passando em 5 min 22 s (o CLAUDE.md diz ~2 min; o Python local é o 3.14, o CI usa o 3.12);
- o git: 67 commits, tags v0.3.0 a v0.5.0;
- os planos dos lotes 2 e 3, e o que cada um pediu à engine (a atenção do `planejamento.json`).

Custo em P/M/G e impacto de 1 a 5, estimativas minhas. "Chute" marca número que precisa ser medido. Escrito antes de ler o Gemini.

**Frentes:** as padrão de engine (correção e determinismo, desempenho, ferramentas para fazer jogo, o que os jogos pediram). Servem como estão: a quarta é exatamente a atenção registrada.

**Os achados:**
- **Os pedidos dos jogos se repetem.**
  - Passo fixo, cortar o replay e hash por entidade: Penumbra e BulletHell.
  - Registro de sessão: Biogenia, ImpureBloodline, Hertz & Beats e TerrorPS1, cada um planejando o seu.
  - Captura para trailer: BulletHell, Hertz & Beats e Karmabound.
- **Cinco módulos não são usados por nenhum jogo:** táticas, cartas, `ModifierStack`, projeções e ASCII. O Karmabound é por turnos e não usa táticas nem cartas.
- **Cada jogo fixa a engine de um jeito,** e dois estão na 0.4.0 com a 0.5.0 lançada. O `testar_jogos.ps1` testa todos contra a engine local: ele não vê o que cada um distribui.
- **librosa é dependência obrigatória** para os oito jogos, e só o Hertz & Beats a usa.

## Frente 1: o que os jogos pediram

1. **Passo fixo no `GameLoop` (M, 5).**
   - `EngineConfig.fixed_dt` (ex.: 1/120). O laço acumula tempo e chama `world.step(fixed_dt)` quantas vezes couber, com um teto de passos por quadro.
   - O render recebe `alpha` (o resto do acumulador) para interpolar.
   - Sem `fixed_dt`, tudo como hoje.
   - O Penumbra apaga a `TapeSession` caseira; o replay deixa de gravar dt.
2. **Cortar o replay (P, 4).**
   - `Replay.cortar(ate_quadro)` e `Replay.fatia(a, b)` devolvem um `Replay` novo, com os mesmos metadados.
   - `ReplayRecorder.continuar_de(replay, quadro)` regrava a partir dali.
   - É o "regravar" do Penumbra e o "rever a morte" do BulletHell.
3. **Hash por entidade ou campo (P, 3).** `world_state_hash(world, pools, entidades=, campos=)`. O paradoxo do Penumbra compara a Lumen sozinha.
4. **Volume por categoria (P, 4).**
   - `IAudioEngine.set_volume(categoria, v)` com música, efeitos e voz. O som declara a categoria no banco JSON.
   - Uma tela de opções do BulletHell fica de graça.
   - Hoje só existe `set_track_volume`.
5. **Som abafado e atraso entre as orelhas (M, 3).**
   - `play_spatial(id, volume, pan, abafar=0..1)`. A variante abafada é pré-calculada no carregamento: passa-baixa de 1 polo, 3 níveis (chute) em cache. O TerrorPS1 já tem o `_passa_baixa` dele para subir.
   - Atraso entre as orelhas de até ~0,65 ms: o som vira estéreo com uma orelha atrasada, também pré-calculado.
   - Tudo sem alocar ao tocar.
6. **Registro de sessão (P, 4).**
   - `SessionLog(nome)`: JSON Lines ao lado do save (mesmo caminho do `SaveFile`, que funciona empacotado).
   - `evento(tipo, **campos)` guarda num buffer; grava no fim da fase ou ao sair.
   - Quatro jogos param de escrever o seu.
7. **Captura de quadros (M, 4).**
   - `IRenderer.ler_quadro()` também no 2D: o pygame copia a superfície da tela, e o GL compõe o 3D e a camada 2D.
   - Um modo `--gravar-quadros pasta` que toca um replay em passo fixo e grava PNGs numerados, ou manda direto para o FFmpeg por um pipe. 60 FPS sem engasgo, porque não é tempo real.
   - Serve aos trailers de três jogos. Depende do passo fixo (1).
8. **Recarregar JSON com o jogo aberto (P, 4).**
   - `DadosVivos(caminho, ao_mudar)`: confere o `st_mtime_ns` a cada 0,5 s (chute), fora do laço quente.
   - O `feel.json` do Ryoiki e os charts do Hertz & Beats são os primeiros clientes.
   - Só no modo de desenvolvedor.
9. **Entrada de texto (P, 2).** `IInputProvider.texto_digitado()`, com os eventos `TEXTINPUT` do pygame (acento e colar funcionam). Nome no recorde, busca, painel.
10. **Fundo em gradiente no 3D (P, 2).** `Estilo3D.ceu = (cor_baixo, cor_alto, altura)`, desenhado antes das malhas e misturado com a neblina. É a silhueta do horizonte do TerrorPS1.
11. **Suavizar o relógio de áudio (P, 3).**
    - O `PygameAudioClock` lê `music.get_pos()`, que anda aos saltos do buffer.
    - Primeiro medir o salto; depois um filtro alfa-beta com `perf_counter` entre as leituras, que nunca volta no tempo.
    - Pedido do Hertz & Beats, nos experimentos dele.
12. **Uma forma só de fixar a engine (P, 4).**
    - Todos os jogos com `ouroboros-engine @ git+...@v0.5.0` no `pyproject` e a instalação editável só no desenvolvimento.
    - O `testar_jogos.ps1` imprime a versão fixada de cada jogo, avisa quem está atrás e, com `-Versao`, testa contra a tag que o jogo distribui.
    - O wheel do BulletHell some se o CI dele puder instalar por tag.

## Frente 2: correção e determinismo

13. **Determinismo vigiado (P, 4).**
    - Um plugin de pytest da engine (`ouroboros.testing`) que, num teste marcado, troca `time.time`, `time.perf_counter` e o `random` global por versões que falham se um sistema os chamar.
    - O BulletHell já planejou o dele: fazer uma vez, para todos.
14. **Replays de referência das demos (M, 4).**
    - Gravar um replay curto de cada demo (roguelite, platformer, ritmo) e um teste que os toca sem janela, conferindo o hash a cada 60 quadros.
    - O CI roda em Linux e Windows: diferença de ponto flutuante entre sistemas aparece aqui, não num jogo.
15. **CI que roda os jogos públicos (M, 4).**
    - Num PR da engine, um job clona os jogos públicos e roda os testes deles contra a engine do PR. É o `testar_jogos.ps1` no CI.
    - O Biogenia é privado: fica no script local.
16. **Ajudante de "não aloca" (P, 3).** `ouroboros.testing.sem_coletor(fn, n=1000)`, que conta as coletas por `gc.callbacks`. Os testes da engine já fazem isso à mão; os jogos passam a poder.
17. **A mesma suíte para todos os backends (P, 3).** Um teste por método de interface rodando contra o nulo, o pygame e o GL (quando há placa). Pega o método novo que um backend esqueceu, antes do jogo.
18. **librosa opcional (P, 3).**
    - Um extra `[ritmo]` com librosa; o import dentro do módulo de ritmo dá uma mensagem clara se faltar.
    - Os outros sete jogos instalam mais rápido, e o CI também.
    - Os testes que usam librosa ganham a marca `lento`, para a suíte do dia a dia rodar sem eles (medir com `--durations` quanto dos 5 min eles somam).

## Frente 3: desempenho

19. **Benchmark fixo (P, 5).**
    - `tools/bench.py` com cenas padrão, sem janela onde der: 5 mil balas 2D, a floresta de 88 mil triângulos, o filtro ASCII, mil movimentos de cápsula, `World.step` com 10 mil entidades.
    - Grava um JSON por versão em `bench/`, e uma comparação com a anterior aponta o que ficou mais de 15% (chute) mais lento.
    - Sem isso, as ideias abaixo não se decidem.
20. **Carimbos no `draw_batch` (M, 4).**
    - Pré-renderizar cada (forma, tamanho, cor) numa superfície em cache e desenhar tudo com um `fblits` só (o ASCII já faz assim).
    - A ordem por camada em array pré-alocado: hoje o `argsort` aloca a cada quadro.
    - Medir antes e depois no benchmark: hoje ~2,8 µs por entidade.
21. **Sprites 2D na GPU (G, 4).**
    - No `GLRenderer`, o `draw_batch` vira um desenho instanciado: posição, escala, rotação, cor e id de textura num buffer, uma chamada.
    - A camada 2D de 960×540 só sobe quando mudou (o roadmap já pede para medir).
    - Milhares de balas sem laço Python.
22. **Perfil por sistema (P, 4).**
    - `World.step` mede cada `ISystem` com `perf_counter` em arrays fixos (média e pior dos últimos 120 quadros).
    - Uma tecla de desenvolvedor mostra a tabela na tela.
    - Mostra onde está o gargalo de cada jogo sem abrir um profiler.
23. **Filtro ASCII no GL (P, 2).** Um passe de shader com a mesma rampa de luminância. Só se algum jogo pedir: hoje nenhum usa o ASCII.

## Frente 4: ferramentas para fazer jogo

24. **Painel de ajuste (M, 4).**
    - `Ajustes.registrar("dano", 0, 100, passo=1)` e uma cena de desenvolvedor que mostra a lista. Setas mudam o valor, uma tecla salva de volta no JSON.
    - Junto com o recarregar (8), é o "painel do feel" do Ryoiki para todos.
25. **Empacotamento conferido (P, 4).**
    - O Hertz & Beats publicou um executável sem 4 dos 8 beatmaps. Uma função da engine, `conferir_pacote(lista_de_dados)`, roda dentro do executável congelado (flag `--conferir-pacote`) e sai com erro se faltar um arquivo.
    - Também um `.spec` modelo do PyInstaller com a raiz de recursos e os dados.
26. **Modelo de jogo novo (M, 3).** O `_templates/novo.ps1` já existe; uma variante "sobre a engine" com cena, save, replay gravando, opções com volume, `.spec`, teste de pacote e teste de determinismo. Cada jogo novo começa com o que os antigos aprenderam.
27. **Guia e referência (M, 3).**
    - Um guia "do zero ao primeiro jogo" de uma página, com o mínimo que roda.
    - A referência da API gerada pelas docstrings (pdoc) no CI.
    - O ROADMAP de 1.000 linhas vira histórico; o README aponta para o guia.
28. **Decidir o que fazer com os módulos sem jogo (P, 3).**
    - Táticas, cartas, `ModifierStack`, projeções e ASCII: nenhum jogo importa.
    - Para cada um: fica (com uma demo que prova), vira "experimental" no README, ou sai para um pacote à parte.
    - Projeções e ASCII são de 2026-11-25 e o Ryoiki é candidato a usar a `Projecao`; táticas e cartas são as mais antigas sem cliente.

## O que eu faria primeiro

1. **Arrumar a base que todos os jogos já usam:**
   - a fixação de versão (12) e a librosa opcional (18);
   - o benchmark (19), para ter o número de antes;
   - o determinismo vigiado (13).
2. **Os três pedidos de replay:**
   - passo fixo (1), cortar (2) e hash por entidade (3), com o Penumbra apagando os contornos como prova;
   - depois o registro de sessão (6) e o volume por categoria (4), que destravam vários jogos de uma vez.
3. **A captura de quadros (7),** para os trailers do lote 2.
