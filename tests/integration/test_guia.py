# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""O guia `docs/guia.md` funciona: os arquivos dele, montados numa pasta, rodam 10 quadros sem
janela e o teste que o guia ensina passa. Cada bloco precedido de `<!-- arquivo: caminho -->`
vira um arquivo."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

GUIA = Path(__file__).resolve().parents[2] / "docs" / "guia.md"
_BLOCO = re.compile(r"<!-- arquivo: (\S+) -->\s*```[a-z]*\n(.*?)```", re.DOTALL)


def _arquivos() -> dict:
    return {caminho: corpo for caminho, corpo in _BLOCO.findall(GUIA.read_text(encoding="utf-8"))}


def test_o_guia_tem_os_arquivos_do_jogo():
    arquivos = _arquivos()
    assert {"jogo.py", "conftest.py", "tests/test_jogo.py", "data/config.json", "data/bindings.json",
            "data/regras.json"} <= set(arquivos)
    for caminho, corpo in arquivos.items():
        if caminho.endswith(".json"):
            json.loads(corpo)
        else:
            compile(corpo, caminho, "exec")


@pytest.fixture
def pasta_do_guia(tmp_path, monkeypatch):
    for caminho, corpo in _arquivos().items():
        destino = tmp_path / caminho
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(corpo, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "jogo", raising=False)
    yield tmp_path
    sys.modules.pop("jogo", None)


def test_o_jogo_do_guia_roda_10_quadros(pasta_do_guia):
    import jogo

    loop = jogo.montar()
    try:
        for _ in range(10):
            loop.input_provider.poll()
            loop.tick_once(1 / 60)
    finally:
        loop.renderer.shutdown()


@pytest.mark.deterministico
def test_o_teste_do_guia_passa(pasta_do_guia):
    spec = importlib.util.spec_from_file_location("guia_test_jogo", pasta_do_guia / "tests" / "test_jogo.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    testes = [nome for nome in dir(modulo) if nome.startswith("test_")]
    assert testes
    for nome in testes:
        getattr(modulo, nome)()
