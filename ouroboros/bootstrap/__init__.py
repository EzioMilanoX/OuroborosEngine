# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Composicao do motor: unico ponto (alem de ouroboros.adapters) que conhece World + backends concretos.

Nada e importado aqui de proposito: `composition_root` puxa o pygame, e quem so quer o save ou o
replay nao precisa dele. Importe do modulo:

* `composition_root` -- `CompositionRoot`: monta o `World` (`build_world`, sem janela) e o
  `GameLoop` com os backends (`build`).
* `engine_config` -- `EngineConfig`, lida de JSON.
* `game_loop` -- `GameLoop` (pilha de cenas, passo fixo opcional) e `FixedStep`.
* `scene` -- `IScene` e a `GameplayScene` padrao.
* `resources` -- `ResourceRoot`: os dados do repositorio ou de dentro do executavel.
* `save_file` -- `SaveFile` (ler nunca levanta, escrever e atomico) e `default_save_path`.
* `replay` -- gravar e reproduzir entradas, `world_state_hash`, corte e regravacao.
* `session_log` -- registro de sessao em JSON Lines ao lado do save.
* `live_data` -- `LiveData`: JSON que recarrega com o jogo aberto.
* `ajustes` -- `Ajustes`, `PainelAjustes` e `CenaAjustes`: o painel de ajuste.
* `profile_overlay` -- o painel do perfil por sistema.
* `bundle_check` -- conferir o pacote do PyInstaller (`--conferir-pacote`).
* `audio_bank_loader`, `texture_manifest_loader` -- bancos de som e texturas de JSON.
* `screen_shake` -- tremor de tela.

O guia "do zero ao primeiro jogo" esta em `docs/guia.md`.
"""
