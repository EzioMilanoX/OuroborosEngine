# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Replays de referencia das demos: cada `*.replay.json` desta pasta e tocado sem janela, com
passo fixo, conferindo o `world_state_hash` a cada 60 quadros contra o gravado.

Quebrou? A engine (ou a demo) mudou o que acontece numa partida. Se foi de proposito, regrave
com `python tools/gravar_replays.py <demo>` e commite o JSON junto; se nao foi, o primeiro
quadro diferente diz onde procurar. No CI isto roda em Linux e Windows: diferenca de ponto
flutuante entre sistemas aparece aqui, e nao num jogo.

Marcado `deterministico`: todo `World.step` roda sem relogio nem sorteio global.
"""
from __future__ import annotations

import pytest

from ouroboros.bootstrap.replay import Replay
from tests.replays.demos import DEMOS, HASH_A_CADA, REGRAVAR, tocar


@pytest.mark.deterministico
@pytest.mark.parametrize("nome", sorted(DEMOS))
def test_replay_de_referencia_toca_igual(nome):
    demo = DEMOS[nome]
    regravar = REGRAVAR.format(nome=nome)
    assert demo.arquivo.exists(), f"sem replay gravado para '{nome}': rode `{regravar}`"
    gravado = Replay.load(demo.arquivo)
    esperados = gravado.hashes()
    assert len(gravado) == demo.quadros and sorted(esperados) == list(range(0, demo.quadros, HASH_A_CADA)), (
        f"o roteiro de '{nome}' mudou de tamanho desde a gravacao: rode `{regravar}`"
    )
    assert len(set(esperados.values())) > 1, f"o replay de '{nome}' nao muda o mundo: o roteiro nao faz nada"

    obtidos = tocar(demo, gravado)

    for quadro in sorted(esperados):
        if obtidos[quadro] != esperados[quadro]:
            anterior = quadro - HASH_A_CADA
            desde = f"entre o quadro {anterior} (ainda igual) e o {quadro}" if anterior >= 0 else "ja no quadro 0"
            pytest.fail(
                f"replay '{nome}' divergiu {desde}: hash {obtidos[quadro]:#010x}, gravado "
                f"{esperados[quadro]:#010x} ({quadro / 60:.1f} s de jogo). A engine ou a demo mudou o que "
                f"acontece na partida. Se foi de proposito, regrave com `{regravar}` e commite o JSON; "
                f"se nao foi, e bug de comportamento (ou de determinismo, se so um sistema operacional diverge).",
                pytrace=False,
            )


def test_toda_demo_com_replay_tem_roteiro():
    """Um `.replay.json` sem demo em `DEMOS` (demo renomeada, roteiro apagado) e lixo."""
    pasta = next(iter(DEMOS.values())).arquivo.parent
    soltos = sorted(p.name for p in pasta.glob("*.replay.json") if p.name.split(".")[0] not in DEMOS)
    assert not soltos, f"replays sem roteiro em tests/replays/demos.py: {soltos}"
