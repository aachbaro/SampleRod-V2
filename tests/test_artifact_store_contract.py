from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from frontend.labo.artifact_store import LabArtifactStore
from frontend.labo.artifact_tray import ArtifactTrayWidget
from frontend.labo.lab_artifact import LabArtifact


class _Signal:
    def connect(self, callback):
        self.callback = callback


class _SampleStore:
    sampleRenamed = _Signal()

    def get_cached(self):
        return []


class _Player:
    is_playing = False
    is_paused = False
    current_sample_path = ""

    def get_position(self):
        return -1


def _context():
    return SimpleNamespace(
        sample_store=_SampleStore(), audio_player=_Player(),
        settings=SimpleNamespace(libraries=[]),
    )


def _artifact(artifact_id="a", path="C:/missing.wav"):
    return LabArtifact(artifact_id, "slice", artifact_id, path)


class ArtifactStoreContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_upsert_replaces_by_id_and_emits_each_call(self):
        store = LabArtifactStore(_context())
        seen = []
        store.artifactUpserted.connect(seen.append)
        first = _artifact("same")
        replacement = LabArtifact("same", "stem", "replacement", "C:/b.wav")

        store.upsert(first)
        store.upsert(replacement)

        self.assertEqual(store.all_artifacts(), [replacement])
        self.assertEqual(seen, [first, replacement])

    def test_remove_emits_once_and_missing_remove_is_noop(self):
        store = LabArtifactStore(_context())
        removed = []
        store.artifactRemoved.connect(removed.append)
        store.upsert(_artifact("a"))

        self.assertTrue(store.remove("a"))
        self.assertFalse(store.remove("a"))
        self.assertEqual(removed, ["a"])

    def test_two_trays_can_observe_the_same_store(self):
        context = _context()
        store = LabArtifactStore(context)
        context.lab_artifact_store = store
        first = ArtifactTrayWidget(context)
        second = ArtifactTrayWidget(context)
        store.artifactUpserted.connect(first.upsert_artifact)
        store.artifactUpserted.connect(second.upsert_artifact)
        store.artifactRemoved.connect(first.remove_artifact)
        store.artifactRemoved.connect(second.remove_artifact)

        store.upsert(_artifact("shared"))
        self.assertIsNotNone(first.artifact("shared"))
        self.assertIsNotNone(second.artifact("shared"))
        store.remove("shared")
        self.assertIsNone(first.artifact("shared"))
        self.assertIsNone(second.artifact("shared"))
        first.deleteLater()
        second.deleteLater()

    def test_import_path_deduplicates_by_active_path(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "one.wav")
            open(path, "wb").close()
            store = LabArtifactStore(_context())
            with patch("frontend.labo.artifacts.creation.get_audio_duration", return_value=1.0):
                first = store.import_paths([path])[0]
                second = store.import_paths([path])[0]
            self.assertIs(first, second)
            self.assertEqual(len(store.all_artifacts()), 1)


if __name__ == "__main__":
    unittest.main()
