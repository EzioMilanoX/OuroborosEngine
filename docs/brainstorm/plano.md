# Plano: uma engine que os oito jogos usam do mesmo jeito (Claude + Gemini)

Fontes: [brainstorm-claude.md](brainstorm-claude.md), os pedidos de engine dos planos dos lotes 2 e 3, e 1 resposta do Gemini ([gemini-1.md](gemini-1.md)) ao [contexto-para-gemini.md](contexto-para-gemini.md), recebida em 2026-12-15. Custo em P/M/G.

## Andamento

Todas as ideias e a situação de cada uma: aba Planejamento do visualizador dos blueprints (dados em `ideias.json`, `situacao.json` e `log.json`).

- **2026-12-15, brainstorm do Claude:** 28 ideias nas quatro frentes, com os pedidos dos jogos. 768 testes passando (5 min 22 s).
- **2026-12-15, Gemini recebido e juntado:** 33 ideias vivas e 3 descartadas. Nada implementado ainda.
- **2026-12-15, fase 1 quase toda:** os oito jogos fixam a v0.5.0 por tag e o `testar_jogos.ps1 -SoVersoes` mostra a de cada um; o BulletHell e o ImpureBloodline instalam pela tag em vez do wheel. A librosa foi para o extra `[ritmo]`; o mixer abre com 32 canais; `tools/bench.py` gravou a referência da 0.5.0 em `bench/`. Os testes lentos não eram os de áudio (~3 s), e sim a vitrine de estilos (~226 s) e a força bruta da colisão 3D (19 s): marcados `lento`, o `pytest` do dia a dia caiu de 4 min 51 s para 1 min 20 s (`pytest -m ""` roda tudo, como o CI). O benchmark já mostrou duas coisas: o filtro ASCII dispara o coletor de lixo ~5 vezes por quadro, e a colisão 2D com 10 mil entidades leva 29 ms. Falta decidir os módulos sem jogo. Sem commit.
- **2026-12-15, fase 1 concluída:** os módulos sem jogo ficam onde estão. Táticas e cartas congeladas (só correção até um jogo adotar), marcadas no README e no ROADMAP; `ModifierStack`, projeções e ASCII seguem no núcleo. Sem commit.
- **2026-12-15, as sete baratas de efeito 4:** cortar o replay, determinismo vigiado, volume por categoria, registro de sessão, JSON que recarrega, perfil por sistema e empacotamento conferido estão na engine, com testes; nenhum jogo usa ainda (as fases 2, 3 e 5 só fecham quando o jogo que pediu adotar). O `S311` ficou de fora do ruff porque acusa `random.Random(semente)`; no lugar, uma lista de `banned-api` só com o sorteio global. Sem commit.
- **2026-12-15, sobra da fase 1:** o build do executável do Hertz & Beats ainda gerava um wheel da engine a partir da pasta irmã; agora instala pela tag, como o BulletHell e o ImpureBloodline. Os três builds não dependem mais da pasta `../OuroborosEngine`. Sem commit.
- **2026-12-16, v0.6.0 publicada:** PR #2 e tag `v0.6.0` com tudo da fase 1 e as sete baratas (registro de sessão, JSON que recarrega, conferir o pacote, perfil, corte do replay, volume por categoria, determinismo vigiado). Os 8 jogos fixam a v0.6.0; os registros de sessão que eles tinham bloqueados podem ser feitos agora.
- **2026-12-22, v0.6.1 publicada:** PR #3 e tag `v0.6.1` com duas correções que os jogos acharam ao adotar a 0.6.0: o banco de áudio procura o arquivo ao lado do próprio JSON (antes dependia da pasta de onde o jogo abria e falhava no executável) e o `SessionLog.event` recusa `tipo` e `sessao` (sobrescreviam a linha em silêncio; o ImpureBloodline já usa `sala_tipo`). 805 testes com `pytest -m ""`. Os 8 jogos fixam a v0.6.1, os testes de todos passam e o trabalho de cada um foi commitado no branch `trabalho-2026-12` (sem push).
- **2026-12-22, fase 2: passo fixo e hash por recorte:** `GameLoop(..., fixed_dt=1/120)` (ou `set_fixed_step`, ou `"fixed_dt"` no JSON) acumula o tempo real num `FixedStep` e roda o `update` da cena quantas vezes couber, com `alpha` para interpolar o desenho; o acumulador para em 0,25 s e um quadro roda no máximo os passos de 0,1 s, como pediu a ressalva. O `poll()` da entrada vai junto com o passo, e isso resolveu duas coisas de uma vez: o aperto vale num passo só e o replay gravado a 144 Hz toca igual a 30 Hz. `world_state_hash` ganhou `entities=` e `fields=` (na ordem do id); sem eles, o hash é o de antes, bit a bit. Sem `fixed_dt` nada muda nos jogos. 833 testes com `pytest -m ""` (eram 805). Nenhum jogo adotou ainda: o Penumbra é o primeiro candidato (o acumulador da `TapeSession` e o paradoxo pela Lumen). Sem versão nova e sem commit.
- **2026-12-23, fase 3: entrada de texto e céu no 3D:** `IInputProvider.get_text_input()` devolve o texto digitado desde o `poll` anterior (default `""`, então nenhum backend quebra; o nome segue o resto do input, em inglês, e não o `texto_digitado()` da ideia). O pygame junta os `TEXTINPUT` do quadro, com acento, layout e IME resolvidos pelo sistema, e o Ctrl+V cola da área de transferência só o imprimível. Apagar e confirmar continuam sendo ações dos bindings. O nulo ganhou `type_text` para testes, e o replay grava o texto se pedir (`text=True`), só nos quadros com texto, sem mudar o arquivo de quem não pede. O céu é `IRenderer3D.definir_ceu(Ceu3D(baixo, horizonte, alto))` (default no-op): no GL, um passe de tela cheia antes das malhas, com a cor pela direção do olhar e a faixa do horizonte indo para a cor da neblina na medida em que a neblina chega ao `longe`. Sem céu e sem texto, nada muda nos jogos. 857 testes com `pytest -m ""` (eram 833). Nenhum jogo adotou ainda: o TerrorPS1 é quem pediu o céu. Sem versão nova e sem commit.
- **2026-12-23, v0.7.0 publicada:** PR #4 e tag `v0.7.0` com o passo fixo, o hash recortado, o texto digitado e o céu em gradiente (857 testes). O Penumbra já usa o `FixedStep` e o corte do replay; os 8 jogos fixam a v0.7.0 e passam.
- **2026-12-23, fase 4: proteger os jogos (PR #5, sem versão nova):** replays de referência de quatro demos (roguelite, platformer, ritmo, tactics), tocados sem janela com o hash conferido a cada 60 quadros; `python tools/gravar_replays.py` regrava. O CI roda a suíte em Linux e Windows (os replays dão o mesmo hash nos dois) e o `jogos.yml` roda o pytest dos 6 jogos públicos contra a engine do commit e, só informando, contra a tag de cada um; ImpureBloodline e Biogenia, privados, ficam no `testar_jogos.ps1`. `ouroboros.testing.assert_no_allocations` (`sem_alocar`) mede pelo `tracemalloc`; no Python 3.12 o pico tem 512 B de folga para objetos do interpretador que o 3.14 reaproveita. O contrato das interfaces congela os 36 abstratos e chama cada método em cada backend. Na primeira rodada, o CI pegou um teste do Hertz & Beats com hash de áudio que só vale no Windows (agora pula fora dele). Achado e não corrigido: a colisão 2D cria temporários numpy por quadro (~90 KB com a `UniformGrid`). 1050 testes.
- **2026-12-28, onda 2 sem o dono (sem versão nova, sem commit):** captura de quadros (`IRenderer.ler_quadro` nos três backends e `bootstrap.gravar_quadros`, FFmpeg por pipe numa thread ou PNGs numerados, com `gravar_replay` em passo fixo); `play_spatial(..., abafar=)` com 3 níveis de passa-baixa e atraso entre as orelhas, calculados no carregamento só para o som preparado (`preparar_espacial`); o relógio do pygame suavizado por um alfa-beta (medido: o `get_pos` voltava no tempo ~14 vezes por segundo; o filtrado fica 3 a 5 vezes mais liso, nunca volta, atraso médio abaixo de 1 ms); painel de ajuste (`bootstrap.ajustes`); modelo de jogo em `_templates/python-ouroboros`; `docs/guia.md` conferido pela suíte e referência pelo pdoc. Dos experimentos, os carimbos no `draw_batch` ficaram (balas 7375 → 1541 µs) e o retângulo sujo da camada 2D foi descartado: o upload direto da memória do pygame ganhou mais (2112 → 818 µs). 1129 testes.

## Onde concordamos

As duas listas chegaram sozinhas às mesmas ideias:
- passo fixo com interpolação;
- cortar o replay e o hash por entidade ou campo;
- determinismo vigiado;
- CI com os jogos;
- conferir que nada aloca;
- a suíte contra todos os backends;
- benchmark fixo;
- carimbos no `draw_batch`;
- a camada 2D subindo só quando muda;
- sprites 2D na GPU;
- recarregar JSON;
- captura de quadros pelo FFmpeg;
- perfil por sistema e painel de ajuste;
- guia e pdoc;
- modelo de jogo;
- volume por categoria;
- som abafado e atraso entre as orelhas;
- suavizar o relógio de áudio;
- texto digitado e registro de sessão;
- céu em gradiente;
- librosa opcional;
- decidir os módulos sem jogo;
- uma forma só de fixar a engine.

O Gemini acrescentou detalhes concretos que entram:
- o teto de 0,25 s no acumulador;
- as regras do ruff que pegam sorteio global (NPY002, S311);
- o `tracemalloc` para ver o que o `gc.callbacks` não vê;
- a lista congelada dos métodos abstratos;
- os percentis no benchmark e comparar só na mesma máquina;
- o FFmpeg numa thread, com PNG quando ele não existe;
- o painel atualizado 4 vezes por segundo;
- o exemplo do guia rodando no CI;
- falhar em silêncio quando o editor troca o arquivo;
- gravar na hora os eventos críticos do registro;
- `ouroboros.contrib` com aviso de obsoleto para os módulos sem jogo.

## O que só o Gemini trouxe

- **32 canais de som por padrão:** o mixer abre com 8 e só o TerrorPS1 pede 32. Fase 1.
- **Degraus e corpos que se empurram:** backlog, porque nenhum jogo pediu.
- **Guardar o mundo no corte do replay:** backlog. Re-simular basta por enquanto.

## Onde eu discordo

- **Superfícies translúcidas reaproveitadas:** descartada. Foi medido em 2026-11-11: reaproveitar ficou ~45% mais lento que criar, e foi revertido. Os carimbos resolvem por outro caminho.
- **PCG64 e float64 (ou ponto fixo) obrigatórios no `World`:** descartado. Os jogos já têm política própria (hash de contador no BulletHell, `StrictRandom` no roguelite), e forçar quebraria replays gravados. Fica a proibição do sorteio global.
- **Buffer circular de vídeo na memória:** descartado. 5 s ocupam ~470 MB, e o replay já guarda os últimos segundos.
- **"Teste de que nenhum método de interface é abstrato":** não serve como escrito, porque há 41 abstratos originais. Vira a lista congelada.
- **Tornar o moderngl opcional e importar a librosa só onde precisa:** já é assim. Falta só tirar a librosa das dependências obrigatórias.
- **O filtro ASCII mais rápido na CPU:** o filtro já escolhe o glifo pela luminância da célula com cache, e nenhum jogo usa o ASCII. O shader no GL fica no backlog.
- **Os saltos de 20 a 40 ms no relógio de áudio:** é chute. Medir antes de suavizar.

## Fases

1. **A base de todos.** Fecha com os oito jogos fixados na mesma tag, a librosa opcional, o primeiro benchmark e a decisão sobre os módulos sem jogo.
   - Uma forma só de fixar a engine e a librosa opcional.
   - Benchmark fixo.
   - 32 canais de som e testes lentos marcados.
   - Decidir os módulos sem jogo.
2. **O replay e o tempo.** Fecha quando o Penumbra apaga os três contornos.
   - Passo fixo no `GameLoop`.
   - Cortar o replay e o hash por entidade.
   - Determinismo vigiado.
3. **O resto dos pedidos.** Fecha com a v0.6.0, cada peça usada por um jogo.
   - Volume por categoria e registro de sessão.
   - Recarregar JSON e entrada de texto.
   - Som abafado com atraso entre as orelhas e céu no 3D.
4. **Proteger os jogos.** Fecha com o CI em Linux e Windows tocando replays e rodando os jogos públicos.
   - Replays de referência das demos.
   - CI que roda os jogos.
   - Não alocar, medido de verdade, e a mesma suíte para todos os backends.
5. **Ferramentas para fazer jogo.** Fecha com um trailer gravado de um replay e um jogo novo começando do modelo.
   - Captura de quadros.
   - Perfil por sistema e painel de ajuste.
   - Empacotamento conferido.
   - Modelo de jogo novo e o guia.
6. **Experimentos:** carimbos no `draw_batch`, a camada 2D só quando muda, sprites 2D na GPU e suavizar o relógio de áudio, cada um medido no benchmark.

Backlog: filtro ASCII no GL, degraus e corpos que se empurram, guardar o mundo no corte do replay. Descartadas: superfícies reaproveitadas, sorteio obrigatório no `World`, vídeo na memória (motivos no `ideias.json`).
