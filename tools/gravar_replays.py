# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Grava de novo os replays de referencia das demos (`tests/replays/*.replay.json`).

    python tools/gravar_replays.py                     # todas as demos
    python tools/gravar_replays.py roguelite tactics   # so algumas
    python tools/gravar_replays.py --conferir          # so diz quais mudariam, sem gravar

O teste `tests/replays/test_replays_de_referencia.py` toca cada replay e confere o hash do
mundo a cada 60 quadros. Quando ele quebra porque a mudanca de comportamento foi DE PROPOSITO
(um sistema novo numa demo, uma regra de fisica corrigida), regrave aqui e commite os JSON
junto com a mudanca. Quando nao foi de proposito, o replay achou um bug: nao regrave.

O roteiro de entrada de cada demo esta em `tests/replays/demos.py`. Roda sem janela.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
sys.path.insert(0, str(RAIZ))
os.chdir(RAIZ)  # as configs das demos apontam os bindings relativos a raiz

from ouroboros.bootstrap.replay import Replay, ReplayError  # noqa: E402
from tests.replays.demos import DEMOS, gravar  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("demos", nargs="*", help=f"quais (padrao: todas): {', '.join(DEMOS)}")
    ap.add_argument("--conferir", action="store_true", help="so compara com os gravados, sem gravar")
    args = ap.parse_args(argv)
    desconhecidas = [d for d in args.demos if d not in DEMOS]
    if desconhecidas:
        ap.error(f"demo desconhecida: {', '.join(desconhecidas)} (ha: {', '.join(DEMOS)})")
    mudaram = 0
    for nome in args.demos or DEMOS:
        demo = DEMOS[nome]
        novo = gravar(demo)
        try:
            antigo = Replay.load(demo.arquivo).hashes()
        except ReplayError:
            antigo = None
        if antigo is None:
            estado = "novo"
        elif antigo == novo.hashes():
            estado = "igual"
        else:
            primeiro = min(q for q in set(antigo) | set(novo.hashes()) if antigo.get(q) != novo.hashes().get(q))
            estado = f"MUDOU a partir do quadro {primeiro}"
        mudaram += estado != "igual"
        print(f"{nome:<12} {len(novo)} quadros, {len(novo.hash_frames)} hashes: {estado}")
        if not args.conferir and estado != "igual":
            if not novo.save(demo.arquivo):
                print(f"   nao consegui gravar {demo.arquivo}", file=sys.stderr)
                return 1
            print(f"   gravado em {demo.arquivo.relative_to(RAIZ).as_posix()}")
    return 1 if args.conferir and mudaram else 0


if __name__ == "__main__":
    raise SystemExit(main())
