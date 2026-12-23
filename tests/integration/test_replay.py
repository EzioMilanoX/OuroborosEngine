# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Replay generico (ouroboros.bootstrap.replay): gravar, salvar, carregar, reproduzir
bit a bit e pegar a dessincronizacao no quadro em que acontece."""
from __future__ import annotations

import gc
import json

import numpy as np
import pytest

from ouroboros.bootstrap.replay import (
    REPLAY_FORMAT_VERSION,
    ActionMask,
    Replay,
    ReplayError,
    ReplayInputProvider,
    ReplayRecorder,
    world_state_hash,
)
from ouroboros.core.memory.memory_manager import MemoryManager
from ouroboros.core.systems.base_system import ISystem
from ouroboros.core.world import World
from ouroboros.testing import sem_alocar
from ouroboros.interfaces.null.null_input_provider import NullInputProvider

ACOES = ("esquerda", "direita", "pular", "atirar")
CORPO = np.dtype([("x", np.float64), ("y", np.float64), ("vy", np.float64)])
TIRO = np.dtype([("x", np.float64), ("dx", np.float64)])


class _Jogo(ISystem):
    """Um joguinho deterministico: anda, pula, mira com eixo e cursor e atira com espalhamento
    sorteado por uma RNG com semente (a do replay)."""

    def __init__(self, inp, seed: int, trapaca: int = -1) -> None:
        self.inp = inp
        self.rng = np.random.default_rng(seed)
        self.quadro = 0
        self.trapaca = trapaca  # quadro em que o jogo "dessincroniza" (para o teste)

    def update(self, world, dt):
        c = world.get_pool("corpo").active_view()
        andar = float(self.inp.is_action_held("direita")) - float(self.inp.is_action_held("esquerda"))
        c["x"][0] += (andar * 3.0 + self.inp.get_axis("mira")) * dt
        if self.inp.is_action_pressed("pular") and c["y"][0] <= 0.0:
            c["vy"][0] = 5.0
        c["vy"][0] -= 9.8 * dt
        c["y"][0] = max(0.0, c["y"][0] + c["vy"][0] * dt)
        if self.inp.is_action_pressed("atirar"):
            e = world.create_entity("tiro")
            t = world.get_pool("tiro")
            v = t.active_view()
            row = t.dense_row_of(e & 0xFFFFFFFF)
            v["x"][row] = c["x"][0] + self.inp.get_cursor_position()[0] * 0.01
            v["dx"][row] = 4.0 + self.rng.normal()
        t = world.get_pool("tiro")
        t.active_view()["x"] += t.active_view()["dx"] * dt
        if self.quadro == self.trapaca:
            c["x"][0] += 1e-9
        self.quadro += 1


def _mundo(inp, seed: int, trapaca: int = -1):
    mm = MemoryManager(entity_capacity=256)
    mm.create_pool("corpo", CORPO)
    mm.create_pool("tiro", TIRO)
    w = World(mm)
    w.register_archetype("jogador", ("corpo",))
    w.register_archetype("tiro", ("tiro",))
    w.create_entity("jogador")
    w.register_system(_Jogo(inp, seed, trapaca))
    return w


def _dt(f: int) -> float:
    return 1 / 60 + (f % 7) * 1e-4  # dt variavel: o replay tem que usar o gravado, nao 1/60


def _entrada(inp: NullInputProvider, f: int) -> None:
    inp.set_action_held("direita", (f // 20) % 2 == 0)
    inp.set_action_held("esquerda", (f // 20) % 2 == 1)
    inp.set_action_held("pular", f % 45 < 3)
    inp.set_action_held("atirar", f % 11 == 0)
    inp.set_axis("mira", ((f * 37) % 100) / 100 - 0.5)
    inp.set_cursor_position(f % 640, 100)


def _gravar(frames: int = 300, seed: int = 1234, hash_every: int = 10):
    inp = NullInputProvider()
    w = _mundo(inp, seed)
    rec = ReplayRecorder(ACOES, axes=("mira",), cursor=True, capacity=64, hash_every=hash_every,
                         game_version="1.2.3")
    rec.start(seed=seed, meta={"fase": "teste"})
    estados = []
    for f in range(frames):
        _entrada(inp, f)
        inp.poll()
        rec.record(inp, _dt(f))
        w.step(_dt(f))
        if rec.wants_hash():
            rec.record_hash(world_state_hash(w, ("corpo", "tiro")))
        estados.append(world_state_hash(w, ("corpo", "tiro")))
    return rec, estados


def _reproduzir(replay: Replay, trapaca: int = -1):
    ri = ReplayInputProvider(replay)
    w = _mundo(ri, replay.seed, trapaca)
    estados = []
    while True:
        ri.poll()
        if not ri.has_more():
            break
        w.step(ri.current_dt())
        h = world_state_hash(w, ("corpo", "tiro"))
        if ri.wants_hash():
            ri.verify(h)
        estados.append(h)
    return ri, estados


def test_action_mask():
    m = ActionMask(ACOES)
    assert m.bit("pular") == 4 and m.bit("nada") == 0
    inp = NullInputProvider()
    inp.set_action_held("atirar", True)
    inp.set_action_held("esquerda", True)
    inp.poll()
    assert m.encode(inp) == 0b1001
    with pytest.raises(ValueError):
        ActionMask(["a", "a"])
    with pytest.raises(ValueError):
        ActionMask([str(i) for i in range(65)])


def test_reproduz_bit_a_bit_e_cresce_alem_da_capacidade():
    rec, original = _gravar()
    assert rec.capacity >= 300 and len(rec) == 300  # comecou com 64 e dobrou
    ri, reproduzido = _reproduzir(rec.replay())
    assert reproduzido == original
    assert not ri.desynced


def test_salva_e_carrega(tmp_path):
    rec, original = _gravar()
    caminho = tmp_path / "replays" / "ultima.json"
    assert rec.replay().save(caminho)
    r = Replay.load(caminho, expected_game_version="1.2.3")
    assert (r.seed, r.game_version, r.meta, r.actions, r.axis_names) == (1234, "1.2.3", {"fase": "teste"}, ACOES,
                                                                         ("mira",))
    assert r.frame_count == 300 and r.duration == pytest.approx(sum(_dt(f) for f in range(300)))
    assert len(r.hashes()) == 30
    assert _reproduzir(r)[1] == original
    assert json.loads(caminho.read_text(encoding="utf-8"))["format_version"] == REPLAY_FORMAT_VERSION


def test_dessincronizacao_aparece_no_primeiro_quadro_com_hash_depois_do_erro():
    rec, _ = _gravar(hash_every=10)
    ri, _ = _reproduzir(rec.replay(), trapaca=123)
    assert ri.desynced and ri.desync_frame == 130


def test_sem_hash_nada_para_conferir():
    rec, _ = _gravar(hash_every=0)
    r = rec.replay()
    assert len(r.hash_frames) == 0
    ri, _ = _reproduzir(r, trapaca=5)
    assert not ri.desynced


def test_provider_bordas_fim_e_dt():
    rec = ReplayRecorder(ACOES)
    for bits, dt in ((0, 0.01), (4, 0.02), (4, 0.03), (0, 0.04)):
        rec.record_bits(bits, dt)
    rp = ReplayInputProvider(rec.replay())
    assert not rp.has_more() and rp.frame == -1
    rp.poll()
    assert not rp.is_action_held("pular")
    rp.poll()
    assert rp.is_action_pressed("pular") and rp.is_action_held("pular") and rp.current_dt() == 0.02
    rp.poll()
    assert rp.is_action_held("pular") and not rp.is_action_pressed("pular")
    rp.poll()
    assert rp.is_action_released("pular") and not rp.is_action_held("inexistente")
    rp.poll()
    assert not rp.has_more() and rp.current_dt() == pytest.approx(1 / 60)
    assert rp.get_axis("mira") == 0.0 and rp.get_cursor_position() == (0.0, 0.0)
    assert rp.wants_quit() is False and rp.verify(123)
    rp.set_rumble(1, 1, 1)
    rp.load_bindings("x.json")


@pytest.mark.parametrize("conteudo,erro", [
    (None, "ausente"),
    ("{nao e json", "ausente"),
    ('{"format": "outra coisa"}', "nao e um arquivo"),
    ('{"format": "ouroboros-replay", "format_version": 99}', "mais novo"),
    ('{"format": "ouroboros-replay", "format_version": 1, "frames": 2}', "incompleto"),
    ('{"format": "ouroboros-replay", "format_version": 1, "frames": 2, "actions": [], "bits": "!!", "dt": ""}',
     "corrompido"),
])
def test_carregar_arquivo_ruim_levanta_replay_error(tmp_path, conteudo, erro):
    caminho = tmp_path / "r.json"
    if conteudo is not None:
        caminho.write_text(conteudo, encoding="utf-8")
    with pytest.raises(ReplayError, match=erro):
        Replay.load(caminho)


def test_versao_do_jogo_diferente(tmp_path):
    rec, _ = _gravar(frames=5)
    rec.replay().save(tmp_path / "r.json")
    with pytest.raises(ReplayError, match="versao"):
        Replay.load(tmp_path / "r.json", expected_game_version="2.0.0")
    assert Replay.load(tmp_path / "r.json").game_version == "1.2.3"


def test_start_recomeca_e_replay_e_copia():
    rec, _ = _gravar(frames=20)
    r = rec.replay()
    rec.start(seed=9)
    assert len(rec) == 0 and not rec and rec.seed == 9 and rec.meta == {"fase": "teste"}
    assert r.frame_count == 20
    with pytest.raises(RuntimeError):
        rec.record_hash(1)


def test_gravar_quadro_nao_dispara_o_coletor():
    rec = ReplayRecorder(ACOES, axes=("mira",), capacity=20000)
    inp = NullInputProvider()
    inp.set_action_held("pular", True)
    inp.poll()
    coletas = []

    def sonda(fase, info):
        if fase == "start":
            coletas.append(info)

    gc.collect()
    gc.callbacks.append(sonda)
    try:
        for _ in range(20000):
            rec.record(inp, 1 / 60)
    finally:
        gc.callbacks.remove(sonda)
    assert coletas == []


# --------------------------------------------------------------------- cortar


def test_truncated_guarda_o_comeco_e_os_hashes_de_antes():
    rec, original = _gravar(frames=120, hash_every=10)
    r = rec.replay()
    c = r.truncated(55)
    assert c.frame_count == 55 and c.seed == r.seed and c.meta == r.meta and c.game_version == r.game_version
    assert np.array_equal(c.bits, r.bits[:55]) and np.array_equal(c.axes, r.axes[:55])
    assert np.array_equal(c.cursor, r.cursor[:55])
    assert sorted(c.hashes()) == [0, 10, 20, 30, 40, 50]
    _, estados = _reproduzir(c)
    assert estados == original[:55]
    assert r.truncated(10_000).frame_count == 120 and r.truncated(-3).frame_count == 0
    c.bits[0] = 99  # copia independente
    assert r.bits[0] != 99


def test_window_mostra_so_o_trecho_e_resimula_o_comeco(tmp_path):
    rec, original = _gravar(frames=200)
    w = rec.replay().window(150)
    assert w.frame_count == 200 and w.start_frame == 150
    assert w.save(tmp_path / "morte.json")
    w2 = Replay.load(tmp_path / "morte.json")
    assert w2.start_frame == 150
    ri = ReplayInputProvider(w2)
    mundo = _mundo(ri, w2.seed)
    mostrados = []
    while True:
        ri.poll()
        if not ri.has_more():
            break
        mundo.step(ri.current_dt())
        if not ri.before_start():
            mostrados.append(world_state_hash(mundo, ("corpo", "tiro")))
    assert mostrados == original[150:]
    assert rec.replay().window(20, 60).frame_count == 60
    with pytest.raises(ReplayError):
        Replay(ACOES, np.zeros(3, np.uint64), np.zeros(3), start_frame=4)


def test_resume_from_regrava_a_partir_do_quadro():
    rec, original = _gravar(frames=100, hash_every=10)
    antigo = rec.replay()
    novo = ReplayRecorder(ACOES, axes=("mira",), cursor=True, capacity=8, hash_every=10, game_version="1.2.3")
    novo.resume_from(antigo, 40)
    assert novo.frame_count == 40 and novo.seed == antigo.seed and novo.meta == antigo.meta
    prefixo = novo.replay()
    assert sorted(prefixo.hashes()) == [0, 10, 20, 30]
    # re-simula o prefixo e segue gravando ao vivo, com outra entrada
    ri = ReplayInputProvider(prefixo)
    mundo = _mundo(ri, prefixo.seed)
    for _ in range(40):
        ri.poll()
        mundo.step(ri.current_dt())
    assert world_state_hash(mundo, ("corpo", "tiro")) == original[39]
    vivo = NullInputProvider()
    mundo.systems[0].inp = vivo
    for f in range(40, 70):
        vivo.set_action_held("pular", True)
        vivo.poll()
        novo.record(vivo, 1 / 60)
        mundo.step(1 / 60)
    final = novo.replay()
    assert final.frame_count == 70 and np.array_equal(final.bits[:40], antigo.bits[:40])
    assert final.bits[60] == ActionMask(ACOES).bit("pular")


def test_resume_from_recusa_outro_formato():
    rec, _ = _gravar(frames=10)
    with pytest.raises(ValueError):
        ReplayRecorder(("outra",), axes=("mira",), cursor=True).resume_from(rec.replay(), 5)
    with pytest.raises(ValueError):
        ReplayRecorder(ACOES, axes=("mira",), cursor=False).resume_from(rec.replay(), 5)


# --------------------------------------------------------------------- texto digitado


def _gravar_texto(frames: int = 60, **kw):
    """Grava so o texto: digita uma letra a cada 10 quadros (e um acento no 30)."""
    inp = NullInputProvider()
    rec = ReplayRecorder(ACOES, text=True, capacity=8, **kw)
    rec.start(seed=7)
    for f in range(frames):
        if f % 10 == 0:
            inp.type_text("ã" if f == 30 else chr(ord("a") + f // 10))
        inp.poll()
        rec.record(inp, 1 / 60)
    return rec


def test_texto_so_e_gravado_quando_pedido(tmp_path):
    rec, _ = _gravar(frames=20)
    r = rec.replay()
    assert r.text is None
    assert "text" not in r.to_dict()  # o arquivo sem texto e o de antes
    ri = ReplayInputProvider(r)
    ri.poll()
    assert ri.get_text_input() == ""


def test_texto_gravado_volta_no_mesmo_quadro(tmp_path):
    r = _gravar_texto().replay()
    assert r.text == {0: "a", 10: "b", 20: "c", 30: "ã", 40: "e", 50: "f"}
    assert r.save(tmp_path / "texto.json")
    r2 = Replay.load(tmp_path / "texto.json")
    assert r2.text == r.text
    ri = ReplayInputProvider(r2)
    lido = {}
    while True:
        ri.poll()
        if not ri.has_more():
            break
        if ri.get_text_input():
            lido[ri.frame] = ri.get_text_input()
    assert lido == r.text
    assert ri.get_text_input() == ""  # depois do fim, nada


def test_texto_acompanha_o_corte_e_a_regravacao():
    r = _gravar_texto().replay()
    assert r.truncated(25).text == {0: "a", 10: "b", 20: "c"}
    assert r.window(35).text == r.text  # a janela re-simula desde o 0: o texto todo vem junto
    novo = ReplayRecorder(ACOES, text=True)
    novo.resume_from(r, 15)
    vivo = NullInputProvider()
    vivo.type_text("z")
    vivo.poll()
    novo.record(vivo, 1 / 60)
    assert novo.replay().text == {0: "a", 10: "b", 15: "z"}
    with pytest.raises(ValueError):
        ReplayRecorder(ACOES).resume_from(r, 5)  # um grava texto e o outro nao
    novo.start()
    assert novo.replay().text == {}


@pytest.mark.parametrize("texto", ["nao e lista", [[0]], [["0", "a"]], [[0, 5]], [[99, "a"]]])
def test_texto_ruim_no_arquivo_levanta_replay_error(texto):
    d = _gravar_texto(frames=20).replay().to_dict()
    d["text"] = texto
    with pytest.raises(ReplayError):
        Replay.from_dict(d)


def test_gravar_quadro_sem_texto_nao_dispara_o_coletor():
    rec = ReplayRecorder(ACOES, capacity=20000, text=True)
    inp = NullInputProvider()
    inp.poll()
    coletas = []

    def sonda(fase, info):
        if fase == "start":
            coletas.append(info)

    gc.collect()
    gc.callbacks.append(sonda)
    try:
        for _ in range(20000):
            rec.record(inp, 1 / 60)
    finally:
        gc.callbacks.remove(sonda)
    assert coletas == [] and rec.replay().text == {}


def test_gravar_e_tocar_quadro_nao_alocam():
    """Medido pelo `tracemalloc` (`sem_alocar`), nao so pelo coletor: gravar com eixo e cursor
    nao cria objeto (antes, cada quadro criava um `enumerate` e uma fatia de array), e tocar
    tambem nao."""
    rec = ReplayRecorder(ACOES, axes=("mira", "gatilho"), cursor=True, capacity=20000, hash_every=60)
    inp = NullInputProvider()
    inp.set_action_held("pular", True)
    inp.set_axis("mira", 0.5)
    inp.poll()
    sem_alocar(lambda: rec.record(inp, 1 / 60), n=2000)

    ri = ReplayInputProvider(rec.replay())

    def tocar():
        ri.poll()
        ri.is_action_pressed("pular")
        ri.is_action_held("atirar")
        ri.current_dt()
        ri.wants_hash()

    sem_alocar(tocar, n=1000)
