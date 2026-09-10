from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QMimeData, QSettings
from PySide6.QtWidgets import QApplication

from frontend.labo.artifact_store import LabArtifactStore
from frontend.labo.bins_panel import LaboBin, LaboBinsPanel
from frontend.labo.lab_artifact import LabArtifact


class _Signal:
    def connect(self, callback): self.callback = callback


def _context(sample_store=None):
    sample_store = sample_store or SimpleNamespace(
        sampleRenamed=_Signal(), get_cached=lambda: [], move=Mock(), add=Mock())
    return SimpleNamespace(sample_store=sample_store, settings=SimpleNamespace(libraries=[]),
                           audio_player=SimpleNamespace(current_sample_path="", clear_audio=Mock()))


class ArtifactBinContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _panel(self, context, folder):
        settings = QSettings(os.path.join(folder, "bins.ini"), QSettings.Format.IniFormat)
        panel = LaboBinsPanel(context, settings)
        panel._bins = [LaboBin("bin", "Bin", os.path.join(folder, "target"))]
        os.makedirs(panel._bins[0].path, exist_ok=True)
        return panel

    def test_artifact_move_success_moves_file_and_reports_original_path(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.wav")
            with open(source, "wb") as handle: handle.write(b"x")
            context = _context(); store = LabArtifactStore(context); context.lab_artifact_store = store
            artifact = LabArtifact("a", "slice", "A", source)
            store.upsert(artifact)
            mime = QMimeData(); store.attach_mime_data(mime, "a")
            panel = self._panel(context, folder); moved = []
            panel.sourcePathsMoved.connect(lambda paths: moved.extend(paths))
            panel._on_move_here_requested("bin", mime)
            self.assertFalse(os.path.exists(source))
            self.assertTrue(os.path.exists(os.path.join(folder, "target", "a.wav")))
            self.assertEqual(moved, [source])

    def test_collision_uses_suffix_without_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.wav")
            with open(source, "wb") as handle: handle.write(b"new")
            context = _context(); store = LabArtifactStore(context); context.lab_artifact_store = store
            store.upsert(LabArtifact("a", "slice", "A", source))
            panel = self._panel(context, folder)
            existing = os.path.join(folder, "target", "a.wav")
            with open(existing, "wb") as handle: handle.write(b"old")
            mime = QMimeData(); store.attach_mime_data(mime, "a")
            panel._on_move_here_requested("bin", mime)
            with open(existing, "rb") as handle: self.assertEqual(handle.read(), b"old")
            with open(os.path.join(folder, "target", "a_2.wav"), "rb") as handle:
                self.assertEqual(handle.read(), b"new")

    def test_missing_artifact_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            context = _context(); store = LabArtifactStore(context); context.lab_artifact_store = store
            store.upsert(LabArtifact("a", "slice", "A", os.path.join(folder, "missing.wav")))
            panel = self._panel(context, folder); mime = QMimeData(); store.attach_mime_data(mime, "a")
            panel._on_move_here_requested("bin", mime)
            self.assertEqual(os.listdir(os.path.join(folder, "target")), [])

    def test_move_failure_is_structured_and_source_remains(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.wav"); open(source, "wb").close()
            context = _context(); store = LabArtifactStore(context); context.lab_artifact_store = store
            artifact = LabArtifact("a", "slice", "A", source)
            store.upsert(artifact)
            panel = self._panel(context, folder); moved = []; results = []
            panel.sourcePathsMoved.connect(lambda paths: moved.extend(paths))
            panel.artifactMoveCompleted.connect(results.append)
            mime = QMimeData(); store.attach_mime_data(mime, "a")
            with patch("frontend.labo.bins_panel.shutil.move", side_effect=OSError("locked")):
                panel._on_move_here_requested("bin", mime)
            self.assertTrue(os.path.isfile(source))
            self.assertEqual(moved, [])
            self.assertEqual(results[-1].status.value, "failed")
            self.assertIs(store.artifact("a"), artifact)

    def test_indexed_url_delegates_move_to_sample_store(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.wav"); open(source, "wb").close()
            tracked = SimpleNamespace(id=42, path=source)
            sample_store = SimpleNamespace(sampleRenamed=_Signal(), get_cached=lambda: [tracked],
                                           move=Mock(), add=Mock())
            context = _context(sample_store); panel = self._panel(context, folder)
            mime = QMimeData()
            from PySide6.QtCore import QUrl
            mime.setUrls([QUrl.fromLocalFile(source)])
            panel._on_move_here_requested("bin", mime)
            sample_store.move.assert_called_once_with(42, os.path.join(folder, "target"))


if __name__ == "__main__":
    unittest.main()
