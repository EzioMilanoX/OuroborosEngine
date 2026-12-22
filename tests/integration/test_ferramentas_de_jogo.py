# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Registro de sessao, JSON que recarrega e a conferencia do pacote."""
from __future__ import annotations

import json
import os

import pytest

from ouroboros.bootstrap.bundle_check import (
    BUNDLE_MANIFEST,
    bundle_datas,
    bundle_files,
    check_bundle_if_asked,
    missing_from_bundle,
    write_bundle_manifest,
)
from ouroboros.bootstrap.live_data import LiveData
from ouroboros.bootstrap.resources import ResourceRoot
from ouroboros.bootstrap.session_log import SessionLog, read_session_log

# ------------------------------------------------------------------ registro de sessao


def test_sessao_guarda_e_grava_no_flush(tmp_path):
    caminho = tmp_path / "MeuJogo" / "sessao.jsonl"
    log = SessionLog(caminho, game_version="1.0", meta={"modo": "normal"})
    log.event("fase_inicio", fase=3)
    log.event("morte", fase=3, causa="espinho", t=12.5)
    assert not caminho.exists() and log.pending == 3
    assert log.flush() and log.pending == 0
    eventos = read_session_log(caminho)
    assert [e["tipo"] for e in eventos] == ["sessao_inicio", "fase_inicio", "morte"]
    assert eventos[0]["versao"] == "1.0" and eventos[0]["modo"] == "normal"
    assert eventos[2]["t"] == 12.5 and eventos[2]["causa"] == "espinho"
    assert len({e["sessao"] for e in eventos}) == 1
    log.critical("erro", onde="carregar")  # grava na hora
    assert read_session_log(caminho)[-1]["tipo"] == "erro"
    assert log.close()
    assert read_session_log(caminho)[-1]["tipo"] == "sessao_fim"
    outra = SessionLog(caminho)  # outra sessao acrescenta, nao apaga
    outra.close()
    assert len(read_session_log(caminho)) == 7


def test_sessao_recusa_os_campos_da_propria_linha(tmp_path):
    log = SessionLog(tmp_path / "s.jsonl")
    with pytest.raises(ValueError, match="sala_tipo"):
        log.event("sala", tipo="chefe")
    with pytest.raises(ValueError):
        log.critical("fim", sessao="x")
    assert log.pending == 1  # so o sessao_inicio


def test_sessao_grava_sozinha_quando_enche_e_roda_o_arquivo(tmp_path):
    caminho = tmp_path / "s.jsonl"
    log = SessionLog(caminho, capacity=4, max_bytes=300)
    for i in range(3):
        log.event("x", i=i)
    assert caminho.exists() and log.pending == 0
    for i in range(20):
        log.event("y", i=i, texto="a" * 20)
    log.flush()
    assert (tmp_path / "s.1.jsonl").exists()


def test_sessao_nunca_derruba_o_jogo(tmp_path):
    pasta_no_lugar_do_arquivo = tmp_path / "s.jsonl"
    pasta_no_lugar_do_arquivo.mkdir()
    log = SessionLog(pasta_no_lugar_do_arquivo)
    log.event("x", valor=object())  # nao serializavel vira texto
    assert log.flush() is False and log.lost_lines == 2
    assert read_session_log(tmp_path / "nao_existe.jsonl") == []


# ------------------------------------------------------------------ JSON que recarrega


def _escrever(caminho, dados, passo):
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    t = 1_700_000_000_000_000_000 + passo * 1_000_000_000
    os.utime(caminho, ns=(t, t))  # mtime diferente mesmo no mesmo instante


def test_recarrega_quando_o_arquivo_muda(tmp_path):
    f = tmp_path / "feel.json"
    _escrever(f, {"pulo": 5}, 0)
    vistos = []
    vivos = LiveData(interval=0.5)
    vivos.watch(f, vistos.append)
    assert vistos == [{"pulo": 5}]
    _escrever(f, {"pulo": 7}, 1)
    assert vivos.update(0.2) == 0  # ainda nao deu o intervalo
    assert vivos.update(0.4) == 1 and vistos[-1] == {"pulo": 7}
    assert vivos.update(0.6) == 0  # sem mudanca, sem callback
    assert vivos.reloads == 2


def test_arquivo_salvando_ou_com_erro_tenta_de_novo(tmp_path):
    f = tmp_path / "feel.json"
    _escrever(f, {"pulo": 5}, 0)
    vistos = []
    vivos = LiveData()
    vivos.watch(f, vistos.append, load_now=False)
    assert vistos == []
    f.unlink()  # editor trocando o arquivo
    assert vivos.check() == 0
    f.write_text("", encoding="utf-8")
    os.utime(f, ns=(1_800_000_000_000_000_000,) * 2)
    assert vivos.check() == 0 and str(f) in vivos.errors
    _escrever(f, {"pulo": 9}, 5)
    assert vivos.check() == 1 and vistos == [{"pulo": 9}] and vivos.errors == {}


# ------------------------------------------------------------------ conferir o pacote


def _projeto(tmp_path):
    raiz = tmp_path / "jogo"
    for rel in ("data/beatmaps/a.json", "data/beatmaps/b.json", "data/stages.json", "assets/x.png"):
        (raiz / rel).parent.mkdir(parents=True, exist_ok=True)
        (raiz / rel).write_text("{}", encoding="utf-8")
    return raiz


def test_padroes_viram_datas_e_manifesto(tmp_path):
    raiz = _projeto(tmp_path)
    padroes = ["data/beatmaps/*.json", "data/stages.json", "data/**/*.json"]
    assert bundle_files(raiz, padroes) == ["data/beatmaps/a.json", "data/beatmaps/b.json", "data/stages.json"]
    datas = bundle_datas(raiz, ["data/stages.json", "assets/*.png"])
    assert datas == [(str(raiz / "data/stages.json"), "data"), (str(raiz / "assets/x.png"), "assets")]
    with pytest.raises(FileNotFoundError):
        bundle_files(raiz, ["data/musicas/*.ogg"])  # padrao que nao acha nada para o build
    manifesto = write_bundle_manifest(raiz, padroes, tmp_path / "build" / BUNDLE_MANIFEST)
    assert json.loads(manifesto.read_text(encoding="utf-8"))["files"][0] == "data/beatmaps/a.json"


def test_executavel_confere_o_pacote(tmp_path):
    raiz = _projeto(tmp_path)
    write_bundle_manifest(raiz, ["data/**/*.json"], raiz / BUNDLE_MANIFEST)
    saida = []
    check_bundle_if_asked(ResourceRoot(raiz), argv=["--outra"], out=saida.append)  # sem a flag: nada
    assert saida == []
    with pytest.raises(SystemExit) as fim:
        check_bundle_if_asked(ResourceRoot(raiz), argv=["--conferir-pacote"], out=saida.append)
    assert fim.value.code == 0
    (raiz / "data/beatmaps/b.json").unlink()
    saida.clear()
    with pytest.raises(SystemExit) as fim:
        check_bundle_if_asked(raiz, argv=["--conferir-pacote"], out=saida.append)
    assert fim.value.code == 1 and any("data/beatmaps/b.json" in s for s in saida)
    assert missing_from_bundle(tmp_path) == [BUNDLE_MANIFEST]
