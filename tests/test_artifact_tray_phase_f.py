from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from frontend.labo.artifact_store import LabArtifactStore
from frontend.labo.artifact_tray import ArtifactTrayRow, ArtifactTrayWidget
from frontend.labo.artifacts.formatters import (
    format_artifact_kind,
    format_artifact_secondary_line,
    format_artifact_tooltip,
)
from frontend.labo.lab_artifact import ArtifactFileDurability, LabArtifact


class _Signal:
    def connect(self, callback): self.callback = callback


class _Player:
    is_playing = False
    is_paused = False
    current_sample_path = ""
    current_sample_id = -1

    def toggle_play(self, _sample_id, path, _duration):
        self.is_playing = True; self.is_paused = False; self.current_sample_path = path
        return True

    def seek_position(self, *_args): return True
    def clear_audio(self):
        self.is_playing = False; self.is_paused = False; self.current_sample_path = ""
    def get_position(self): return 0


def _context():
    return SimpleNamespace(
        sample_store=SimpleNamespace(sampleRenamed=_Signal(), get_cached=lambda: [], add=Mock()),
        audio_player=_Player(), settings=SimpleNamespace(libraries=[]),
    )


def _artifact(path: str, *, artifact_id="a", kind="stem", **kwargs):
    return LabArtifact(
        artifact_id, kind, kwargs.pop("display_name", "snare métal"),
        kwargs.pop("source_path", path), temp_path=kwargs.pop("temp_path", None),
        duration=kwargs.pop("duration", 0.43), metadata=kwargs.pop("metadata", {"stem_name": "drums"}),
        file_durability=kwargs.pop("file_durability", ArtifactFileDurability.DURABLE),
        **kwargs,
    )


class ArtifactTrayPhaseFTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_five_kinds_have_human_labels(self):
        self.assertEqual(
            [format_artifact_kind(kind) for kind in
             ("slice", "current_file", "stem", "break_preview", "break_pattern")],
            ["Sélection", "Fichier", "Stem", "Break quantifié", "Pattern"],
        )

    def test_card_prioritizes_display_name_play_menu_and_has_no_technical_badges(self):
        row = ArtifactTrayRow(_artifact("missing.wav"), _context())
        self.assertTrue(hasattr(row, "play_button"))
        self.assertTrue(hasattr(row, "menu_button"))
        self.assertFalse(hasattr(row, "kind_label"))
        self.assertFalse(hasattr(row, "delete_button"))
        visible_text = " ".join((row.name_label.text(), row.secondary_label.text()))
        self.assertNotIn("ARTIFACT", visible_text)
        self.assertNotIn("Persiste", visible_text)
        self.assertIn("snare métal", row.toolTip())

    def test_contextual_secondary_lines_and_tooltip_are_readable(self):
        slice_artifact = _artifact(
            "missing.wav", kind="slice", start_time=1.2, end_time=2.04,
            metadata={}, duration=.84,
        )
        self.assertEqual(
            format_artifact_secondary_line(slice_artifact),
            "Sélection · 1.20–2.04 s · 0.8 s",
        )
        tooltip = format_artifact_tooltip(slice_artifact)
        self.assertIn("Fichier durable", tooltip)
        self.assertNotIn("{}", tooltip)

    def test_responsive_regimes_keep_primary_controls_and_do_not_change_height(self):
        row = ArtifactTrayRow(_artifact("missing.wav"), _context())
        heights = []
        for width, regime, slider, time in (
            (560, "large", True, True),
            (400, "medium", True, True),
            (260, "narrow", True, False),
        ):
            row.resize(width, row.height()); self.app.processEvents()
            row._update_compact_layout()
            self.assertEqual(row.property("layoutRegime"), regime)
            self.assertEqual(row.slider.isVisibleTo(row), slider)
            self.assertEqual(row.time_label.isVisibleTo(row), time)
            self.assertTrue(row.play_button.isVisibleTo(row))
            self.assertTrue(row.name_label.isVisibleTo(row))
            self.assertTrue(row.menu_button.isVisibleTo(row))
            self.assertLessEqual(row.sizeHint().width(), width)
            heights.append(row.height())
        self.assertEqual(len(set(heights)), 1)

    def test_menu_contains_required_actions_and_missing_disables_file_actions(self):
        row = ArtifactTrayRow(_artifact("missing.wav"), _context())
        menu = row._build_actions_menu()
        actions = {action.text(): action for action in menu.actions() if not action.isSeparator()}
        self.assertTrue({
            "Ouvrir dans Waveform", "Renommer l'artefact", "Sauvegarder sous…",
            "Révéler dans le dossier", "Retirer du plateau",
        }.issubset(actions))
        self.assertFalse(actions["Ouvrir dans Waveform"].isEnabled())
        self.assertFalse(actions["Sauvegarder sous…"].isEnabled())
        self.assertTrue(actions["Retirer du plateau"].isEnabled())

    def test_menu_actions_preserve_save_open_remove_contracts(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.wav"); open(path, "wb").close()
            row = ArtifactTrayRow(_artifact(path), _context())
            saved, opened, removed = [], [], []
            row.saveRequested.connect(saved.append)
            row.openRequested.connect(opened.append)
            row.removeRequested.connect(lambda key, cleanup: removed.append((key, cleanup)))
            menu = row._build_actions_menu()
            by_text = {action.text(): action for action in menu.actions()}
            by_text["Sauvegarder sous…"].trigger()
            by_text["Ouvrir dans Waveform"].trigger()
            by_text["Retirer du plateau"].trigger()
            self.assertEqual(saved, ["a"]); self.assertEqual(opened, ["a"])
            self.assertEqual(removed, [("a", True)])

    def test_rename_display_refreshes_two_trays_through_store(self):
        context = _context(); store = LabArtifactStore(context)
        first = ArtifactTrayWidget(context); second = ArtifactTrayWidget(context)
        store.artifactUpserted.connect(first.upsert_artifact)
        store.artifactUpserted.connect(second.upsert_artifact)
        artifact = _artifact("missing.wav"); store.upsert(artifact)
        store.rename_artifact("a", "nom humain")
        self.assertIn("nom humain", first._rows["a"][1].toolTip())
        self.assertIn("nom humain", second._rows["a"][1].toolTip())

    def test_preview_state_is_synchronized_between_two_trays(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.wav"); open(path, "wb").close()
            context = _context(); artifact = _artifact(path)
            first = ArtifactTrayWidget(context); second = ArtifactTrayWidget(context)
            first.upsert_artifact(artifact); second.upsert_artifact(artifact)
            first._toggle_preview("a"); self.app.processEvents()
            self.assertTrue(first._rows["a"][1].property("previewActive"))
            self.assertTrue(second._rows["a"][1].property("previewActive"))
            self.assertEqual(first._rows["a"][1].play_button.text(), "⏸")

    def test_empty_state_and_count_describe_a_session_tray(self):
        tray = ArtifactTrayWidget(_context())
        self.assertTrue(tray.empty_label.isVisibleTo(tray))
        self.assertIn("Aucun artefact", tray.empty_label.text())
        self.assertEqual(tray.count_label.text(), "0 artefacts")
        tray.upsert_artifact(_artifact("missing.wav"))
        self.assertFalse(tray.empty_label.isVisibleTo(tray))
        self.assertEqual(tray.count_label.text(), "1 artefact")

    def test_list_item_reserves_full_card_height_without_overlap(self):
        tray = ArtifactTrayWidget(_context())
        tray.upsert_artifact(_artifact("missing.wav", artifact_id="a"))
        tray.upsert_artifact(_artifact("missing.wav", artifact_id="b"))
        tray.resize(520, 220); tray.show(); self.app.processEvents()
        first = tray.list_widget.visualItemRect(tray.list_widget.item(0))
        second = tray.list_widget.visualItemRect(tray.list_widget.item(1))
        self.assertEqual(first.height(), ArtifactTrayRow.CARD_HEIGHT)
        self.assertGreaterEqual(second.top(), first.bottom())

    def test_drag_builder_remains_only_drag_payload_authority(self):
        row = ArtifactTrayRow(_artifact("missing.wav"), _context())
        with patch("frontend.labo.artifact_tray.ArtifactDragBuilder") as builder:
            builder.return_value.build.return_value = None
            row._start_drag()
        builder.assert_called_once_with()

    def test_interactive_children_do_not_start_card_drag(self):
        row = ArtifactTrayRow(_artifact("missing.wav"), _context())
        row.resize(560, row.height()); row.show(); self.app.processEvents()
        with patch.object(row, "_start_drag") as start_drag:
            for child in (row.play_button, row.slider, row.menu_button):
                child.blockSignals(True)
                QTest.mousePress(child, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
                QTest.mouseMove(child, QPoint(child.width() - 2, 2), delay=1)
                QTest.mouseRelease(child, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
                child.blockSignals(False)
            start_drag.assert_not_called()


if __name__ == "__main__":
    unittest.main()
