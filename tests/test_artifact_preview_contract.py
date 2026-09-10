from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtWidgets import QApplication

from frontend.labo.artifact_store import LabArtifactStore
from frontend.labo.artifact_tray import ArtifactTrayWidget
from frontend.labo.lab_artifact import LabArtifact


class _Signal:
    def connect(self, callback): self.callback = callback


class _Player:
    def __init__(self):
        self.is_playing = False
        self.is_paused = False
        self.current_sample_path = ""
        self.toggle_play = Mock(side_effect=self._toggle)
        self.seek_position = Mock()
        self.clear_audio = Mock(side_effect=self._clear)

    def _toggle(self, _sample_id, path, _duration):
        self.is_playing = True
        self.current_sample_path = path

    def _clear(self):
        self.is_playing = False
        self.current_sample_path = ""

    def get_position(self): return 250.0


def _context(player):
    return SimpleNamespace(
        sample_store=SimpleNamespace(sampleRenamed=_Signal(), get_cached=lambda: []),
        audio_player=player, settings=SimpleNamespace(libraries=[]),
    )


class ArtifactPreviewContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_preview_is_exclusive_across_two_artifacts(self):
        with tempfile.TemporaryDirectory() as folder:
            one = os.path.join(folder, "one.wav"); two = os.path.join(folder, "two.wav")
            open(one, "wb").close(); open(two, "wb").close()
            player = _Player(); context = _context(player)
            tray = ArtifactTrayWidget(context)
            tray.upsert_artifact(LabArtifact("one", "slice", "One", one, duration=1))
            tray.upsert_artifact(LabArtifact("two", "stem", "Two", two, duration=1))
            tray._toggle_preview("one")
            tray._toggle_preview("two")
            self.assertEqual(player.clear_audio.call_count, 1)
            self.assertEqual(player.current_sample_path, two)
            tray.deleteLater()

    def test_seek_delegates_to_global_player(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "one.wav"); open(path, "wb").close()
            player = _Player(); tray = ArtifactTrayWidget(_context(player))
            tray.upsert_artifact(LabArtifact("one", "slice", "One", path, duration=2.5))
            tray._on_seek_requested("one", 1250)
            args = player.seek_position.call_args.args
            self.assertEqual(args[1:], (path, 2.5, 1250))
            tray.deleteLater()

    def test_two_trays_recognize_same_global_path_as_active(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "one.wav"); open(path, "wb").close()
            player = _Player()
            context = _context(player)
            first = ArtifactTrayWidget(context); second = ArtifactTrayWidget(context)
            artifact = LabArtifact("same", "slice", "One", path, duration=1)
            first.upsert_artifact(artifact); second.upsert_artifact(artifact)
            first._toggle_preview("same")
            self.assertTrue(first._is_playing(artifact))
            self.assertTrue(second._is_playing(artifact))
            first.deleteLater(); second.deleteLater()

    def test_destroyed_renderer_does_not_stop_global_preview(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "one.wav"); open(path, "wb").close()
            player = _Player(); context = _context(player)
            tray = ArtifactTrayWidget(context)
            tray.upsert_artifact(LabArtifact("one", "slice", "One", path, duration=1))
            tray._toggle_preview("one")
            tray.deleteLater(); self.app.processEvents()
            self.assertTrue(player.is_playing)
            self.assertEqual(player.current_sample_path, path)

    def test_store_mutation_stops_only_matching_preview_path(self):
        with tempfile.TemporaryDirectory() as folder:
            one = os.path.join(folder, "one.wav"); two = os.path.join(folder, "two.wav")
            open(one, "wb").close(); open(two, "wb").close()
            player = _Player(); player.is_playing = True; player.current_sample_path = one
            context = _context(player); store = LabArtifactStore(context)
            store.upsert(LabArtifact("two", "slice", "Two", two)); store.remove("two")
            self.assertEqual(player.clear_audio.call_count, 0)
            store.upsert(LabArtifact("one", "slice", "One", one)); store.remove("one")
            self.assertEqual(player.clear_audio.call_count, 1)


if __name__ == "__main__":
    unittest.main()
