from __future__ import annotations

import os
import tempfile
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtWidgets import QApplication

from frontend.dragdrop import DragItem, DragKind, DragPayload, MaterialStatus, attach_payload
from frontend.dragdrop.codec import payload_from_mime
from frontend.labo.artifact_store import ARTIFACT_MIME, LabArtifactStore
from frontend.labo.artifact_tray import ArtifactTrayRow, _payload_is_existing_artifact
from frontend.labo.lab_artifact import LabArtifact


class _Signal:
    def connect(self, callback):
        self.callback = callback


class _FakeDrag:
    result = Qt.DropAction.IgnoreAction
    mime = None

    def __init__(self, _parent): pass
    def setMimeData(self, mime):
        type(self).mime = mime
    def setPixmap(self, _pixmap): pass
    def exec(self, _actions): return type(self).result


def _context():
    sample_store = SimpleNamespace(sampleRenamed=_Signal(), get_cached=lambda: [])
    return SimpleNamespace(sample_store=sample_store, audio_player=SimpleNamespace(
        is_playing=False, is_paused=False, current_sample_path="", get_position=lambda: -1,
    ), settings=SimpleNamespace(libraries=[]))


class ArtifactDragContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_legacy_artifact_mime_resolves_artifact_id(self):
        context = _context()
        store = LabArtifactStore(context)
        mime = QMimeData()
        mime.setData(ARTIFACT_MIME, b"legacy-id")
        self.assertEqual(store.artifact_ids_from_mime(mime), ["legacy-id"])

    def test_local_url_is_adapted_to_source_payload(self):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(os.path.abspath("kick.wav"))])
        payload = payload_from_mime(mime)
        self.assertEqual(payload.kind, DragKind.AUDIO_FILE)
        self.assertEqual(payload.status, MaterialStatus.SOURCE)

    def test_modern_drag_payload_round_trips(self):
        original = DragPayload(DragKind.ARTIFACT, (DragItem("a", "C:/a.wav", "A"),),
                               status=MaterialStatus.ARTIFACT)
        mime = QMimeData()
        attach_payload(mime, original)
        restored = payload_from_mime(mime)
        self.assertEqual(restored.to_dict(), original.to_dict())

    def test_auto_drop_of_existing_artifact_is_rejected(self):
        payload = DragPayload(DragKind.ARTIFACT, (DragItem(item_id="a"),),
                              status=MaterialStatus.ARTIFACT)
        self.assertTrue(_payload_is_existing_artifact(payload, {"a": object()}))

    def test_copy_contract_keeps_card_and_file_for_all_generic_targets(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "artifact.wav")
            open(path, "wb").close()
            context = _context()
            context.lab_artifact_store = LabArtifactStore(context)
            artifact = LabArtifact("a", "slice", "A", path, temp_path=path)
            row = ArtifactTrayRow(artifact, context)
            removals = []
            row.removeRequested.connect(lambda artifact_id, delete: removals.append((artifact_id, delete)))
            for target in ("Waveform", "Stem Lab", "Break", "Compositeur", "Réserve"):
                with self.subTest(target=target), patch("frontend.labo.artifact_tray.QDrag", _FakeDrag), \
                     patch("frontend.labo.artifact_tray.drag_preview_pixmap", return_value=None), \
                     patch("frontend.labo.artifact_tray.drag_session", return_value=nullcontext()):
                    _FakeDrag.result = Qt.DropAction.CopyAction
                    row._start_drag()
                    self.assertEqual(removals, [])
                    self.assertTrue(os.path.isfile(path))
            self.assertTrue(_FakeDrag.mime.hasFormat(ARTIFACT_MIME))
            self.assertIsNotNone(payload_from_mime(_FakeDrag.mime))
            row.deleteLater()

    def test_unknown_move_action_keeps_card_and_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "artifact.wav")
            open(path, "wb").close()
            context = _context()
            context.lab_artifact_store = LabArtifactStore(context)
            row = ArtifactTrayRow(LabArtifact("a", "slice", "A", path), context)
            removals = []
            row.removeRequested.connect(lambda artifact_id, delete: removals.append((artifact_id, delete)))
            with patch("frontend.labo.artifact_tray.QDrag", _FakeDrag), \
                 patch("frontend.labo.artifact_tray.drag_preview_pixmap", return_value=None), \
                 patch("frontend.labo.artifact_tray.drag_session", return_value=nullcontext()):
                _FakeDrag.result = Qt.DropAction.MoveAction
                row._start_drag()
            self.assertEqual(removals, [])
            self.assertTrue(os.path.isfile(path))
            row.deleteLater()


if __name__ == "__main__":
    unittest.main()
