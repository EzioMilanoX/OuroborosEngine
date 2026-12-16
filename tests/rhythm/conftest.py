# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Sem a librosa (extra `ritmo`), os testes da analise de audio offline nem sao coletados."""
import importlib.util

collect_ignore = []
if importlib.util.find_spec("librosa") is None:
    collect_ignore = [
        "test_audio_ai_processor_offline.py",
        "test_audio_loader.py",
        "test_bpm_extractor.py",
        "test_extraction_profiles.py",
        "test_onset_extractor.py",
    ]
