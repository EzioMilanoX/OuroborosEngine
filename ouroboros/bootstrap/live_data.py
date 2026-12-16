# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
JSON que recarrega com o jogo aberto: salvou o arquivo, o jogo ve a mudanca.

So no modo de desenvolvedor -- quem decide e o jogo, criando ou nao o `LiveData`:

    vivos = LiveData()
    vivos.watch(recursos("data/feel.json"), aplicar_feel)   # chama aplicar_feel(dict) ja
    # a cada quadro, fora dos sistemas:
    vivos.update(dt)

A cada `interval` segundos (0,5 por padrao) confere o `st_mtime_ns` de cada arquivo; mudou,
le e chama o callback com o dict novo. Entre uma conferencia e outra, `update` so soma o dt.

Editor que salva trocando o arquivo (escreve um temporario e renomeia) deixa um instante sem
arquivo, ou com ele vazio: a leitura falha em silencio e tenta de novo na proxima
conferencia. Um JSON com erro de digitacao fica em `errors` ate ser corrigido, e o jogo segue
com os valores anteriores.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


class _Vigiado:
    __slots__ = ("path", "callback", "mtime_ns")

    def __init__(self, path: Path, callback: Callable[[Any], None]) -> None:
        self.path = path
        self.callback = callback
        self.mtime_ns: Optional[int] = None


class LiveData:
    """Arquivos JSON vigiados e o callback de cada um."""

    def __init__(self, interval: float = 0.5) -> None:
        self.interval = float(interval)
        self._vigiados: List[_Vigiado] = []
        self._acumulado = 0.0
        self.errors: Dict[str, str] = {}
        """Caminho -> o ultimo erro de leitura (some quando o arquivo volta a ler)."""
        self.reloads = 0

    def watch(self, path, callback: Callable[[Any], None], *, load_now: bool = True) -> None:
        """Vigia `path`. Com `load_now`, ja le e chama o callback (se o arquivo ler)."""
        vigiado = _Vigiado(Path(path), callback)
        self._vigiados.append(vigiado)
        if load_now:
            self._conferir(vigiado)
        else:
            vigiado.mtime_ns = self._mtime(vigiado.path)

    def update(self, dt: float) -> int:
        """Soma `dt`; a cada `interval`, confere os arquivos. Devolve quantos recarregaram."""
        self._acumulado += dt
        if self._acumulado < self.interval:
            return 0
        self._acumulado = 0.0
        return self.check()

    def check(self) -> int:
        """Confere agora todos os arquivos. Devolve quantos recarregaram."""
        n = 0
        for vigiado in self._vigiados:
            if self._conferir(vigiado):
                n += 1
        return n

    @staticmethod
    def _mtime(path: Path) -> Optional[int]:
        try:
            return os.stat(path).st_mtime_ns
        except OSError:
            return None

    def _conferir(self, vigiado: _Vigiado) -> bool:
        mtime = self._mtime(vigiado.path)
        if mtime is None or mtime == vigiado.mtime_ns:
            return False
        try:
            dados = json.loads(vigiado.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as erro:
            # Nao guarda o mtime: tenta de novo na proxima conferencia (salvando no meio, ou
            # um erro que a pessoa ainda vai corrigir).
            self.errors[str(vigiado.path)] = str(erro)
            return False
        vigiado.mtime_ns = mtime
        self.errors.pop(str(vigiado.path), None)
        vigiado.callback(dados)
        self.reloads += 1
        return True
