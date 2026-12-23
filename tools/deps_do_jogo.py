# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Lista o que um jogo precisa instalar para rodar os testes, no formato do `pip install -r`.

    python tools/deps_do_jogo.py ../Penumbra                  # contra ESTA engine (editavel)
    python tools/deps_do_jogo.py ../Penumbra --engine fixada  # contra a tag que o jogo fixa

Le as dependencias do `pyproject.toml` (`[project].dependencies` e o extra `dev`), do
`requirements.txt` e, para a engine fixada, do `requirements-engine.txt` (BulletHell). Com
`--engine pr` (o padrao) troca a engine do jogo por esta pasta, editavel e com os mesmos
extras que o jogo pede (o `[ritmo]` do Hertz & Beats); com `--engine fixada` mantem a tag do
jogo. Garante o `pytest`. E o que o workflow `jogos.yml` usa para testar os jogos publicos
contra a engine de um PR -- o `tools/testar_jogos.ps1` no CI.
"""
from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path
from typing import List, Optional, Set

ENGINE = Path(__file__).resolve().parent.parent
_DA_ENGINE = re.compile(r"ouroboros[-_]engine|OuroborosEngine", re.IGNORECASE)
_EXTRAS = re.compile(r"ouroboros[-_]engine\s*\[([^\]]+)\]", re.IGNORECASE)


def _do_pyproject(pasta: Path) -> List[str]:
    arquivo = pasta / "pyproject.toml"
    if not arquivo.exists():
        return []
    projeto = tomllib.loads(arquivo.read_text(encoding="utf-8")).get("project", {})
    return list(projeto.get("dependencies", [])) + list(projeto.get("optional-dependencies", {}).get("dev", []))


def _do_requirements(arquivo: Path) -> List[str]:
    if not arquivo.exists():
        return []
    linhas = []
    for linha in arquivo.read_text(encoding="utf-8").splitlines():
        linha = linha.split(" #", 1)[0].strip()
        if linha and not linha.startswith("#"):
            linhas.append(linha)
    return linhas


def _nome(req: str) -> str:
    return re.split(r"[\s\[<>=!~;@]", req, maxsplit=1)[0].lower().replace("_", "-")


def dependencias(pasta: Path, engine: str = "pr") -> List[str]:
    pyproject = _do_pyproject(pasta)
    requirements = _do_requirements(pasta / "requirements.txt")
    extras: Set[str] = set()
    for req in pyproject + requirements:
        m = _EXTRAS.search(req)
        if m:
            extras.update(e.strip() for e in m.group(1).split(","))

    saida: List[str] = []
    nomes: Set[str] = set()
    for req in pyproject + requirements:
        if _DA_ENGINE.search(req):
            continue
        nome = _nome(req)
        if nome not in nomes:  # o pyproject manda; requirements.txt so completa
            nomes.add(nome)
            saida.append(req)
    if "pytest" not in nomes:
        saida.append("pytest>=8")

    if engine == "pr":
        sufixo = f"[{','.join(sorted(extras))}]" if extras else ""
        saida.append(f'-e "{ENGINE.as_posix()}{sufixo}"')  # aspas: caminho com espaco
    else:
        fixada: Optional[str] = next((r for r in pyproject if _DA_ENGINE.search(r)), None)
        if fixada is None:
            fixada = next((r for r in _do_requirements(pasta / "requirements-engine.txt") if _DA_ENGINE.search(r)), None)
        if fixada is None or fixada.startswith("-e"):
            raise SystemExit(f"{pasta.name}: nao achei a tag da engine (pyproject.toml ou requirements-engine.txt)")
        saida.append(fixada)
    return saida


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pasta", type=Path, help="a pasta do jogo")
    ap.add_argument("--engine", choices=("pr", "fixada"), default="pr",
                    help="pr: esta engine, editavel (padrao); fixada: a tag que o jogo fixa")
    args = ap.parse_args(argv)
    if not args.pasta.is_dir():
        ap.error(f"pasta nao existe: {args.pasta}")
    sys.stdout.write("\n".join(dependencias(args.pasta.resolve(), args.engine)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
