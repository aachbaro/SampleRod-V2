from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from backend.services.playback_mutation_guard import release_playback_for_mutation


class PlaybackMutationGuardTests(unittest.TestCase):
    def test_matching_path_is_unloaded_before_mutation(self):
        player = SimpleNamespace(
            current_sample_id=-12,
            current_sample_path=os.path.join("C:/", "audio", "sample.wav"),
            clear_audio=Mock(),
        )
        context = SimpleNamespace(audio_player=player)
        self.assertTrue(release_playback_for_mutation(
            context, path="C:/audio/../audio/sample.wav",
        ))
        player.clear_audio.assert_called_once_with()

    def test_matching_id_is_unloaded_even_if_path_changed(self):
        player = SimpleNamespace(
            current_sample_id=42, current_sample_path="C:/old.wav", clear_audio=Mock(),
        )
        context = SimpleNamespace(audio_player=player)
        release_playback_for_mutation(context, path="C:/new.wav", sample_id=42)
        player.clear_audio.assert_called_once_with()

    def test_mutating_another_sample_does_not_stop_active_preview(self):
        player = SimpleNamespace(
            current_sample_id=1, current_sample_path="C:/a.wav", clear_audio=Mock(),
        )
        context = SimpleNamespace(audio_player=player)
        self.assertFalse(release_playback_for_mutation(
            context, path="C:/b.wav", sample_id=2,
        ))
        player.clear_audio.assert_not_called()

    def test_local_waveform_stream_is_stopped_before_global_player(self):
        calls = []
        player = SimpleNamespace(
            current_sample_id=1,
            current_sample_path="C:/a.wav",
            clear_audio=lambda: calls.append("global"),
        )
        context = SimpleNamespace(audio_player=player)
        release_playback_for_mutation(
            context, path="C:/a.wav", local_stop=lambda: calls.append("waveform"),
        )
        self.assertEqual(calls, ["waveform", "global"])


if __name__ == "__main__":
    unittest.main()
