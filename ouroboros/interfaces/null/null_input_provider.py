# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Implementacao nula de IInputProvider: nunca captura input real do SO."""
from __future__ import annotations

from ouroboros.interfaces.input_provider import IInputProvider


class NullInputProvider(IInputProvider):
    """
    Implementacao nula de `IInputProvider`: nunca captura input real do
    SO. Testes (Pilar 5) injetam estado controlado atraves de metodos
    auxiliares de teste (fora do contrato desta ABC).
    """

    def __init__(self) -> None:
        self._staged_held = {}
        self._current_held = {}
        self._previous_held = {}
        self._axes = {}
        self._wants_quit = False
        self._last_rumble = None
        self._cursor_x = 0.0
        self._cursor_y = 0.0
        self._staged_text = ""
        self._text = ""

    def load_bindings(self, bindings_path: str) -> None:
        pass

    def poll(self) -> None:
        # troca os dois dicionarios em vez de copiar: poll() nao aloca (testes de Zero-GC)
        self._previous_held, self._current_held = self._current_held, self._previous_held
        atual, programado = self._current_held, self._staged_held
        atual.update(programado)
        if len(atual) != len(programado):  # sobrou chave que nao esta mais programada
            atual.clear()
            atual.update(programado)
        # texto e evento, nao estado: vale num poll so (como no backend de verdade)
        self._text = self._staged_text
        self._staged_text = ""

    def get_text_input(self) -> str:
        return self._text

    def is_action_pressed(self, action_name: str) -> bool:
        return self._current_held.get(action_name, False) and not self._previous_held.get(action_name, False)

    def is_action_held(self, action_name: str) -> bool:
        return self._current_held.get(action_name, False)

    def is_action_released(self, action_name: str) -> bool:
        return self._previous_held.get(action_name, False) and not self._current_held.get(action_name, False)

    def get_axis(self, axis_name: str) -> float:
        return self._axes.get(axis_name, 0.0)

    def get_cursor_position(self):
        return (self._cursor_x, self._cursor_y)

    def wants_quit(self) -> bool:
        return self._wants_quit

    def set_rumble(self, low_freq: float, high_freq: float, duration_sec: float) -> None:
        """Nunca vibra de verdade (nao ha hardware); apenas GRAVA a
        ultima chamada em `self._last_rumble` para testes inspecionarem
        (mesmo criterio de `_staged_held`/`_axes` -- estado primitivo,
        sem callback nem objeto de evento)."""
        self._last_rumble = (float(low_freq), float(high_freq), float(duration_sec))

    # -- metodos auxiliares de teste, fora do contrato de IInputProvider --

    def set_action_held(self, action_name: str, held: bool) -> None:
        """Programa `action_name` para ficar `held` a partir do proximo `poll()`."""
        self._staged_held[action_name] = held

    def set_axis(self, axis_name: str, value: float) -> None:
        """Define imediatamente o valor de `axis_name` (sem esperar `poll()`)."""
        self._axes[axis_name] = value

    def set_cursor_position(self, x: float, y: float) -> None:
        """Define imediatamente a posicao de cursor (sem esperar `poll()`) -- mesmo espirito de `set_axis`."""
        self._cursor_x = float(x)
        self._cursor_y = float(y)

    def type_text(self, text: str) -> None:
        """Programa `text` para chegar em `get_text_input()` no proximo `poll()` -- e so nele
        (o seguinte volta a ""). Varias chamadas antes do mesmo `poll()` se juntam."""
        self._staged_text += str(text)

    def set_wants_quit(self, value: bool) -> None:
        """Programa `wants_quit()` para retornar `value`."""
        self._wants_quit = value
