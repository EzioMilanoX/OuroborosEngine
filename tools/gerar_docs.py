# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Referencia da API pelas docstrings (pdoc): uma pagina HTML por modulo, com busca.

    pip install -e ".[docs]"                  # so o pdoc; nao entra nas dependencias do jogo
    python tools/gerar_docs.py                # gera em docs/api/ (ignorada pelo git)
    python tools/gerar_docs.py --saida pasta  # em outro lugar (o CI usa)
    python -m pdoc ouroboros                  # servidor local que recarrega ao editar

Modulo que depende de extra nao instalado (o 3D sem `moderngl`, a analise de audio sem
`librosa`) fica de fora com um aviso, em vez de quebrar a geracao. Qualquer outro erro de
import sai com codigo 1: e o mesmo erro que o jogo veria.

O guia "do zero ao primeiro jogo" esta em `docs/guia.md`.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import sys
import warnings
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SAIDA_PADRAO = RAIZ / "docs" / "api"

# Modulo -> o pacote opcional sem o qual ele nao importa.
OPCIONAIS = {
    "ouroboros.adapters.gl_backend": "moderngl",
    "ouroboros.rhythm.offline": "librosa",
}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Gera a referencia da API da engine com o pdoc.")
    parser.add_argument("--saida", type=Path, default=SAIDA_PADRAO, help=f"pasta de saida (padrao: {SAIDA_PADRAO})")
    args = parser.parse_args(argv)

    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    sys.path.insert(0, str(RAIZ))

    try:
        import pdoc
        import pdoc.render
    except ImportError:
        print('pdoc nao instalado: pip install -e ".[docs]"', file=sys.stderr)
        return 2

    import ouroboros

    modulos = ["ouroboros"]
    for modulo, pacote in OPCIONAIS.items():
        if importlib.util.find_spec(pacote) is None:
            print(f"aviso: {modulo} fica de fora (falta o pacote opcional {pacote!r})")
            modulos.append(f"!{modulo}")

    pdoc.render.configure(
        docformat="markdown",
        footer_text=f"OuroborosEngine {ouroboros.__version__}",
        search=True,
        show_source=True,
    )
    with warnings.catch_warnings(record=True) as avisos:
        warnings.simplefilter("always")
        pdoc.pdoc(*modulos, output_directory=args.saida)
    erros = [str(a.message) for a in avisos if "import" in str(a.message).lower()]
    for erro in erros:
        print(f"erro: {erro}", file=sys.stderr)
    if erros:
        return 1
    print(f"referencia gerada em {args.saida / 'index.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
