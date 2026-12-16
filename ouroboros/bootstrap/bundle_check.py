# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Conferir o pacote: o executavel leva todos os arquivos que o jogo precisa?

Um executavel ja saiu sem 4 dos 8 beatmaps: o `.spec` listava arquivo por arquivo, a lista
ficou para tras e nada reclamou -- o jogo abria e a fase so faltava. A conferencia tem duas
metades, e as duas leem a MESMA lista de padroes que o jogo declara uma vez:

* **No build** (`.spec`): `bundle_datas(raiz, PADROES)` vira o `datas=` do PyInstaller, e
  `write_bundle_manifest` grava a lista exata de arquivos em `bundle_manifest.json`, que entra
  no pacote. Padrao que nao acha arquivo nenhum para o build (erro de digitacao, pasta movida).
* **No executavel**: `check_bundle_if_asked(recursos)` no comeco do `main`. Com a flag
  `--conferir-pacote` na linha de comando, confere cada arquivo do manifesto dentro do pacote,
  imprime o que falta e sai com 1 (0 se esta tudo la). Sem a flag, nao faz nada.

Depois do build: `dist\\Jogo\\Jogo.exe --conferir-pacote` e olhar o codigo de saida (num `.exe`
sem console, `Start-Process -Wait -PassThru` no PowerShell). O modelo em
`tooling/modelo_pyinstaller.spec` ja faz as duas metades.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from ouroboros.bootstrap.resources import ResourceRoot

BUNDLE_FLAG = "--conferir-pacote"
BUNDLE_MANIFEST = "bundle_manifest.json"


def bundle_files(root, patterns: Sequence[str]) -> List[str]:
    """Os arquivos (caminhos relativos, com `/`) que os padroes acham sob `root`, sem repetir e
    em ordem. Aceita glob (`data/beatmaps/*.json`, `assets/**/*.png`) e caminho exato. Padrao
    sem nenhum arquivo levanta `FileNotFoundError` -- no build e a hora de descobrir."""
    base = Path(root)
    achados: List[str] = []
    vistos = set()
    for padrao in patterns:
        caminhos = [p for p in base.glob(padrao) if p.is_file()]
        if not caminhos:
            raise FileNotFoundError(f"o padrao {padrao!r} nao acha nenhum arquivo em {base}")
        for caminho in sorted(caminhos):
            rel = caminho.relative_to(base).as_posix()
            if rel not in vistos:
                vistos.add(rel)
                achados.append(rel)
    return achados


def bundle_datas(root, patterns: Sequence[str]) -> List[Tuple[str, str]]:
    """O `datas=` do PyInstaller para os padroes: `(origem absoluta, pasta de destino)`."""
    base = Path(root)
    return [(str(base / rel), Path(rel).parent.as_posix()) for rel in bundle_files(base, patterns)]


def write_bundle_manifest(root, patterns: Sequence[str], dest) -> Path:
    """Grava a lista exata de arquivos em `dest` (um `bundle_manifest.json`) e devolve o
    caminho. No `.spec`, ponha `(str(dest), ".")` nos `datas`."""
    destino = Path(dest)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps({"files": bundle_files(root, patterns)}, indent=1, ensure_ascii=False) + "\n",
                       encoding="utf-8")
    return destino


def missing_from_bundle(root, files: Optional[Sequence[str]] = None) -> List[str]:
    """O que falta sob `root`. Sem `files`, le o `bundle_manifest.json` de `root`; sem o
    manifesto, a resposta e ele mesmo."""
    base = Path(root)
    if files is None:
        try:
            files = json.loads((base / BUNDLE_MANIFEST).read_text(encoding="utf-8"))["files"]
        except (OSError, ValueError, KeyError, TypeError):
            return [BUNDLE_MANIFEST]
    return [rel for rel in files if not (base / rel).is_file()]


def check_bundle_if_asked(resources, argv: Optional[Sequence[str]] = None,
                          out: Callable[[str], None] = print) -> None:
    """Com `--conferir-pacote` em `argv` (padrao: `sys.argv`), confere o pacote e sai: codigo 0
    se esta tudo la, 1 se falta algo. Sem a flag, volta sem fazer nada.

    `resources`: um `ResourceRoot` (ou a pasta raiz dos dados)."""
    args = sys.argv[1:] if argv is None else argv
    if BUNDLE_FLAG not in args:
        return
    raiz = resources.root if isinstance(resources, ResourceRoot) else Path(resources)  # Path tem `.root` (o drive)
    faltando = missing_from_bundle(raiz)
    if faltando:
        out(f"pacote INCOMPLETO em {raiz}: faltam {len(faltando)} arquivo(s)")
        for rel in faltando:
            out(f"  - {rel}")
        raise SystemExit(1)
    out(f"pacote completo em {raiz}")
    raise SystemExit(0)
