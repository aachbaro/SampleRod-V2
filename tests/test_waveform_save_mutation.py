from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from frontend.sample_gui.waveform.waveform_save import WaveformSaveController


class WaveformSaveMutationTests(unittest.TestCase):
    def test_overwrite_releases_waveform_and_global_preview_before_write(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "source.wav")
            open(path, "wb").close()
            calls = []
            player = SimpleNamespace(
                current_sample_id=-1,
                current_sample_path=path,
                clear_audio=lambda: calls.append("global"),
            )
            sample_store = SimpleNamespace(
                updateDurationFromFile=Mock(), add=Mock(),
            )
            widget = SimpleNamespace(
                audio_file_path=path,
                waveform_data=np.zeros(32, dtype=np.float32),
                sample_rate=44100,
                playback=SimpleNamespace(stop_audio=lambda: calls.append("waveform")),
                app_context=SimpleNamespace(
                    audio_player=player,
                    sample_store=sample_store,
                    notifications=SimpleNamespace(notify=Mock()),
                ),
            )
            with patch(
                "frontend.sample_gui.waveform.waveform_save.SaveWaveformDialog"
            ) as dialog, patch("backend.models.sample.Sample.get_next_id", return_value=1), patch(
                "soundfile.write", side_effect=lambda *_a, **_k: calls.append("write")
            ):
                dialog.return_value.choice.return_value = (True, "")
                WaveformSaveController(widget).on_save_clicked()
            self.assertEqual(calls, ["waveform", "global", "write"])
            sample_store.updateDurationFromFile.assert_called_once_with(path)

    def test_cancel_does_not_interrupt_playback(self):
        player = SimpleNamespace(
            current_sample_id=1, current_sample_path="C:/source.wav", clear_audio=Mock(),
        )
        local_stop = Mock()
        widget = SimpleNamespace(
            audio_file_path="C:/source.wav", waveform_data=np.zeros(2), sample_rate=44100,
            playback=SimpleNamespace(stop_audio=local_stop),
            app_context=SimpleNamespace(audio_player=player),
        )
        with patch("frontend.sample_gui.waveform.waveform_save.SaveWaveformDialog") as dialog, patch(
            "backend.models.sample.Sample.get_next_id", return_value=1
        ):
            dialog.return_value.choice.return_value = (None, "")
            WaveformSaveController(widget).on_save_clicked()
        local_stop.assert_not_called()
        player.clear_audio.assert_not_called()


if __name__ == "__main__":
    unittest.main()
