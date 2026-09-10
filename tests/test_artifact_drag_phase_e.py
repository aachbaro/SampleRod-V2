from __future__ import annotations

import os
import tempfile
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from frontend.dragdrop import MaterialStatus, payload_from_mime
from frontend.labo.artifact_store import ARTIFACT_MIME, LabArtifactStore
from frontend.labo.artifact_tray import ArtifactTrayRow
from frontend.labo.artifacts.drag import ArtifactDragBuilder
from frontend.labo.lab_artifact import ArtifactFileDurability, LabArtifact


class _Signal:
    def connect(self, callback): self.callback = callback


class _Drag:
    result = Qt.DropAction.IgnoreAction
    def __init__(self, parent): pass
    def setMimeData(self, mime): self.mime = mime
    def setPixmap(self, pixmap): pass
    def exec(self, actions): return self.result


def _context():
    return SimpleNamespace(
        sample_store=SimpleNamespace(sampleRenamed=_Signal(), get_cached=lambda: []),
        audio_player=SimpleNamespace(is_playing=False, is_paused=False,
                                     current_sample_path="", get_position=lambda: -1),
        settings=SimpleNamespace(libraries=[]),
    )


class ArtifactDragPhaseETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def test_builder_preserves_legacy_url_modern_payload_and_phase_b_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.wav"); open(path, "wb").close()
            artifact = LabArtifact(
                "a", "slice", "Selection", "C:/source.wav", temp_path=path,
                start_time=1.25, end_time=2.75, sample_rate=48000,
                operation="slice_selection", origin="waveform_selection",
                metadata={"target_bpm": 120, "opaque": object()},
                file_durability=ArtifactFileDurability.TEMPORARY,
            )
            built = ArtifactDragBuilder().build(artifact)
            self.assertTrue(built.mime.hasFormat(ARTIFACT_MIME))
            self.assertEqual(os.path.normpath(built.mime.urls()[0].toLocalFile()), os.path.normpath(path))
            payload = payload_from_mime(built.mime)
            self.assertEqual(payload.status, MaterialStatus.ARTIFACT)
            self.assertEqual(payload.source_module, "artifacts")
            self.assertEqual(payload.selection.start_seconds, 1.25)
            self.assertEqual(payload.selection.end_seconds, 2.75)
            metadata = payload.items[0].metadata
            self.assertEqual(metadata["artifact_kind"], "slice")
            self.assertEqual(metadata["artifact_operation"], "slice_selection")
            self.assertEqual(metadata["artifact_origin"], "waveform_selection")
            self.assertEqual(metadata["artifact_file_durability"], "temporary")
            self.assertEqual(metadata["artifact_metadata"], {"target_bpm": 120})

    def test_every_qt_result_is_non_destructive_for_temporary_and_durable(self):
        with tempfile.TemporaryDirectory() as folder:
            for durability in (ArtifactFileDurability.TEMPORARY, ArtifactFileDurability.DURABLE):
                path = os.path.join(folder, f"{durability.value}.wav"); open(path, "wb").close()
                context = _context(); context.lab_artifact_store = LabArtifactStore(context)
                artifact = LabArtifact(durability.value, "current_file", "A", path,
                                       metadata={"saved_path": path}, file_durability=durability)
                row = ArtifactTrayRow(artifact, context); removals = []
                row.removeRequested.connect(lambda *args: removals.append(args))
                for result in (Qt.DropAction.CopyAction, Qt.DropAction.MoveAction,
                               Qt.DropAction.IgnoreAction):
                    with self.subTest(durability=durability, result=result), \
                         patch("frontend.labo.artifact_tray.QDrag", _Drag), \
                         patch("frontend.labo.artifact_tray.drag_preview_pixmap", return_value=None), \
                         patch("frontend.labo.artifact_tray.drag_session", return_value=nullcontext()):
                        _Drag.result = result; row._start_drag()
                        self.assertEqual(removals, [])
                        self.assertTrue(os.path.isfile(path))
                        self.assertEqual(artifact.metadata["saved_path"], path)
                row.deleteLater()

    def test_same_temp_can_visit_all_work_targets_repeatedly(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "temp.wav"); open(path, "wb").close()
            context = _context(); store = LabArtifactStore(context); context.lab_artifact_store = store
            artifact = LabArtifact("a", "slice", "A", "C:/source.wav", temp_path=path,
                                   file_durability=ArtifactFileDurability.TEMPORARY)
            store.upsert(artifact); row = ArtifactTrayRow(artifact, context)
            with patch("frontend.labo.artifact_tray.QDrag", _Drag), \
                 patch("frontend.labo.artifact_tray.drag_preview_pixmap", return_value=None), \
                 patch("frontend.labo.artifact_tray.drag_session", return_value=nullcontext()):
                for target in ("Waveform", "Stem", "Break", "Composer", "Mixer", "Reserve"):
                    with self.subTest(target=target):
                        _Drag.result = Qt.DropAction.CopyAction; row._start_drag()
                        self.assertIs(store.artifact("a"), artifact)
                        self.assertTrue(os.path.isfile(path))
            row.deleteLater()


if __name__ == "__main__": unittest.main()
