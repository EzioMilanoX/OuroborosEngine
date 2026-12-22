# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Registro de sessao: o que aconteceu na partida, em JSON Lines, ao lado do save.

Quatro jogos iam escrever o seu (tempo por fase, mortes, escolhas, erros). As regras sao as
do `SaveFile`: **o registro nunca derruba o jogo** -- disco cheio ou pasta sem permissao
perdem as linhas, nao a partida.

    log = SessionLog(default_save_path("MeuJogo", "sessao.jsonl"), game_version=__version__)
    log.event("fase_inicio", fase=3)
    log.event("morte", fase=3, causa="espinho", t=12.5)
    log.critical("erro", onde="carregar_fase")    # grava na hora
    log.flush()                                   # fim da fase / ao sair

`event` so guarda os valores numa lista; o `json.dumps` acontece no `flush`. Mesmo assim,
evento e coisa de momento (morte, fase, menu), nao de todo quadro: `**campos` cria um dict.
Cada linha: `{"t": segundos desde o inicio da sessao, "sessao": id, "tipo": ..., campos...}`.
A primeira linha de cada sessao e `{"tipo": "sessao_inicio", "inicio": data ISO, ...}`.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_Evento = Tuple[float, str, Dict[str, Any]]

# Campos que a propria linha usa ("t" pode ser trocado de proposito; ver `SessionLog.event`).
RESERVED_FIELDS = frozenset({"tipo", "sessao"})


class SessionLog:
    """Eventos de uma sessao num arquivo `.jsonl` (acrescenta; nunca reescreve)."""

    def __init__(self, path, *, game_version: str = "", capacity: int = 256,
                 max_bytes: int = 5_000_000, meta: Optional[dict] = None) -> None:
        """`capacity`: eventos guardados antes de gravar sozinho. `max_bytes`: passou disso, o
        arquivo antigo vira `<nome>.1.jsonl` (um so) e a sessao comeca num arquivo novo."""
        self._path = Path(path)
        self._capacity = max(1, int(capacity))
        self._max_bytes = int(max_bytes)
        self._inicio = time.monotonic()
        self.session_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + f"-{os.getpid()}"
        self._pendentes: List[_Evento] = []
        self.lost_lines = 0
        """Linhas que nao conseguiram ser gravadas (disco, permissao, valor nao serializavel)."""
        self._pendentes.append((0.0, "sessao_inicio", {
            "inicio": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "versao": game_version, **(meta or {})}))

    @property
    def path(self) -> Path:
        return self._path

    @property
    def pending(self) -> int:
        return len(self._pendentes)

    def elapsed(self) -> float:
        """Segundos desde o inicio da sessao (relogio monotono, imune a mudar a hora do PC)."""
        return time.monotonic() - self._inicio

    def event(self, kind: str, **fields: Any) -> None:
        """Guarda um evento. `t=` nos campos troca o tempo (ex.: o tempo de jogo, nao o real).
        `tipo` e `sessao` sao da propria linha (o `kind` e o id da sessao): passa-los como campo
        levanta `ValueError`, em vez de sobrescrever em silencio."""
        reservados = RESERVED_FIELDS.intersection(fields)
        if reservados:
            raise ValueError(f"SessionLog.event: {sorted(reservados)} sao campos da propria linha "
                             "(use outro nome, ex.: 'sala_tipo')")
        t = fields.pop("t", None)
        self._pendentes.append((self.elapsed() if t is None else float(t), kind, fields))
        if len(self._pendentes) >= self._capacity:
            self.flush()

    def critical(self, kind: str, **fields: Any) -> bool:
        """Evento que nao pode se perder num travamento logo depois (erro, fim de jogo): grava
        na hora. Devolve se conseguiu."""
        self.event(kind, **fields)
        return self.flush()

    def flush(self) -> bool:
        """Grava o que esta guardado. Devolve se conseguiu; nunca levanta."""
        if not self._pendentes:
            return True
        linhas = []
        for t, kind, fields in self._pendentes:
            registro = {"t": round(t, 3), "sessao": self.session_id, "tipo": kind, **fields}
            try:
                linhas.append(json.dumps(registro, ensure_ascii=False, default=str))
            except (TypeError, ValueError):
                self.lost_lines += 1
        n = len(self._pendentes)
        self._pendentes.clear()
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._rodar_se_grande()
            with open(self._path, "a", encoding="utf-8", newline="\n") as arquivo:
                arquivo.write("\n".join(linhas) + "\n")
            return True
        except OSError:
            self.lost_lines += n
            return False

    def _rodar_se_grande(self) -> None:
        try:
            if self._path.stat().st_size < self._max_bytes:
                return
        except OSError:
            return
        os.replace(self._path, self._path.with_name(self._path.stem + ".1" + self._path.suffix))

    def close(self) -> bool:
        """`sessao_fim` com a duracao, e grava."""
        return self.critical("sessao_fim", duracao=round(self.elapsed(), 3))


def read_session_log(path) -> List[dict]:
    """As linhas de um registro (para ferramenta e teste). Linha quebrada e pulada."""
    eventos = []
    try:
        with open(path, encoding="utf-8") as arquivo:
            for linha in arquivo:
                linha = linha.strip()
                if not linha:
                    continue
                try:
                    valor = json.loads(linha)
                except ValueError:
                    continue
                if isinstance(valor, dict):
                    eventos.append(valor)
    except OSError:
        return []
    return eventos
