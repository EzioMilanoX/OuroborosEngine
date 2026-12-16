# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""A librosa e opcional (extra `ritmo`): so a analise de audio offline precisa dela. Os
modulos que a usam importam daqui, para quem nao instalou receber o caminho em vez de um
`ModuleNotFoundError` seco."""
from __future__ import annotations

MENSAGEM = (
    "a analise de audio offline (ouroboros.rhythm.offline) precisa da librosa, que e opcional: "
    'pip install "ouroboros-engine[ritmo]" (ou so pip install librosa)'
)

try:
    import librosa
except ImportError as erro:
    raise ImportError(MENSAGEM) from erro

__all__ = ["librosa", "MENSAGEM"]
