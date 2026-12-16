# -*- mode: python ; coding: utf-8 -*-
"""
Modelo de `.spec` do PyInstaller para um jogo da OuroborosEngine. Copie para a raiz do jogo,
troque NOME, ENTRADA e PACOTE e liste os dados em PACOTE.

    pyinstaller jogo.spec --clean
    dist\\Jogo\\Jogo.exe --conferir-pacote     # 0 = tudo la; 1 = imprime o que falta

O que ele resolve:
* Os `datas` saem da mesma lista de padroes que o executavel confere (`bundle_check`): um
  beatmap novo entra no padrao `data/beatmaps/*.json` sem ninguem lembrar de listar.
* Padrao que nao acha arquivo para o build na hora.
* `--onedir`: abre rapido toda vez (o `--onefile` descompacta o pacote a cada execucao).
* No jogo, os caminhos passam por `ResourceRoot` (`ouroboros.bootstrap.resources`), que acha
  os dados dentro do pacote; e o `main` chama, logo no comeco:

      from ouroboros.bootstrap.bundle_check import check_bundle_if_asked
      check_bundle_if_asked(RECURSOS)

Nao ponha no PACOTE save, configuracao local nem o que o jogador gera (beatmaps importados,
progresso): seria o progresso de quem fez o build indo para o jogador.
"""
from pathlib import Path

from ouroboros.bootstrap.bundle_check import BUNDLE_MANIFEST, bundle_datas, write_bundle_manifest

NOME = "Jogo"                      # nome do executavel e da pasta em dist/
ENTRADA = "jogo/__main__.py"       # o script que abre o jogo
CONSOLE = False                    # True para ver erros num terminal

# Os arquivos que o jogo le em tempo de execucao, relativos a raiz (glob aceito).
PACOTE = [
    "data/**/*.json",
    "assets/**/*.png",
    "assets/**/*.ogg",
]

RAIZ = Path(SPECPATH)  # noqa: F821 -- o PyInstaller define SPECPATH ao executar o .spec
manifesto = write_bundle_manifest(RAIZ, PACOTE, RAIZ / "build" / BUNDLE_MANIFEST)

a = Analysis(  # noqa: F821
    [str(RAIZ / ENTRADA)],
    pathex=[str(RAIZ)],
    datas=bundle_datas(RAIZ, PACOTE) + [(str(manifesto), ".")],
    hiddenimports=[],
    excludes=["librosa", "numba", "scipy", "sklearn"],  # so a analise offline de ritmo usa
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, [],
    exclude_binaries=True,
    name=NOME,
    console=CONSOLE,
)
coll = COLLECT(exe, a.binaries, a.datas, name=NOME)  # noqa: F821
