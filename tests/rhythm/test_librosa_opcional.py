# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""A librosa e opcional: sem ela, a analise offline diz como instalar."""
import importlib
import sys

import pytest


def test_sem_librosa_a_analise_offline_diz_como_instalar(monkeypatch):
    monkeypatch.setitem(sys.modules, "librosa", None)  # import librosa passa a falhar
    monkeypatch.delitem(sys.modules, "ouroboros.rhythm.offline._librosa", raising=False)
    monkeypatch.delitem(sys.modules, "ouroboros.rhythm.offline.audio_loader", raising=False)
    with pytest.raises(ImportError, match=r"ouroboros-engine\[ritmo\]"):
        importlib.import_module("ouroboros.rhythm.offline.audio_loader")


def test_o_jogo_de_ritmo_em_tempo_real_nao_precisa_da_librosa(monkeypatch):
    import pkgutil

    import ouroboros.rhythm.runtime as runtime

    monkeypatch.setitem(sys.modules, "librosa", None)
    nomes = [f"{runtime.__name__}.{m.name}" for m in pkgutil.iter_modules(runtime.__path__)]
    assert nomes
    for nome in nomes:
        monkeypatch.delitem(sys.modules, nome, raising=False)
    for nome in nomes:
        importlib.import_module(nome)


def test_as_dependencias_obrigatorias_sao_so_numpy_e_pygame_ce():
    tomllib = pytest.importorskip("tomllib")
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[2]
    projeto = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    nomes = sorted(d.split(">")[0].split("=")[0].strip() for d in projeto["dependencies"])
    assert nomes == ["numpy", "pygame-ce"]
    assert any("librosa" in d for d in projeto["optional-dependencies"]["ritmo"])
