from __future__ import annotations

import importlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

import numpy as np
import pyqtgraph as pg
import soundfile as sf
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from backend.services.drum_analysis_service import (
    DEFAULT_SPLIT_DENSITY, DrumAnalysisResult, DrumAnalysisService, DrumSlice,
)

hit_row = importlib.import_module("frontend.labo.break.hit_row")
HitRow = hit_row._HitRow
BreakWidget = importlib.import_module("frontend.labo.break.break_widget").BreakWidget


def _slice(i, start, end, label):
    return DrumSlice(index=i, start_s=start, end_s=end, label=label,
                     confidence=0.5, role="groove", rhythmic_position="subdivision",
                     secondary_labels=(), layer_score=0.0)


class _Context:
    def __init__(self):
        self.drum_analysis = DrumAnalysisService(None)
        self.audio_player = Mock(current_sample_path="")
        self.settings = None
        self.sample_store = None


class RealBreakHitMarkingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for name in ("_manual_labels_dir", "_cache_dir"):
            p = patch.object(DrumAnalysisService, name, new_callable=PropertyMock,
                             return_value=root / name)
            p.start()
            self.addCleanup(p.stop)
        self.source = str(root / "test.wav")
        # No musical material and no audio hardware needed for UI tests.
        sf.write(self.source, np.zeros(44100, dtype=np.float32), 44100)
        self.result = DrumAnalysisResult(
            source_path=self.source, label="break", family="drum", form="loop",
            confidence=.8, duration_s=1., sample_rate=44100, tempo_bpm=120.,
            pulse_score=.5, regularity=.5, onset_count=3,
            split_density=DEFAULT_SPLIT_DENSITY, candidates=(),
            slices=(_slice(1, 0., .3, "kick"), _slice(2, .3, .6, "closed_hat"),
                    _slice(3, .6, 1., "perc")),
        )

    def _row(self, label="kick"):
        row = HitRow(_slice(1, 0., .3, label), self.source)
        row.resize(400, 40)
        row.show()
        self.addCleanup(row.close)
        self.addCleanup(row.deleteLater)
        QApplication.processEvents()
        return row

    def _break(self):
        widget = BreakWidget(_Context())
        self.addCleanup(widget.close)
        self.addCleanup(widget.deleteLater)
        plot = pg.PlotWidget()
        plot.resize(800, 200)
        plot.show()
        self.addCleanup(plot.close)
        self.addCleanup(plot.deleteLater)
        marker_lines = {}
        for ds in self.result.slices:
            line = pg.InfiniteLine(pos=ds.start_s, angle=90, movable=True)
            plot.addItem(line, ignoreBounds=True)
            marker_lines[ds.start_s] = line
        widget._current_path = self.source
        widget._working_path = self.source
        widget._analysis_result = self.result
        widget._waveform_widget = SimpleNamespace(
            marker_lines=marker_lines, plot=plot, region=None, duration=1.,
            play_audio=Mock(), read_head=Mock(), on_region_changed=lambda: None,
            waveform_data=None, sample_rate=44100,
        )
        widget._rebuild_hits_table(self.result)
        return widget

    def test_row_keyboard_and_both_selectors_share_original_labels(self):
        row = self._row()
        events = []
        row.labelChanged.connect(lambda index, label: events.append((index, label)))
        QTest.keyClick(row, Qt.Key.Key_Z)
        self.assertEqual(row.get_label(), "snare")
        self.assertEqual(row.combo.currentData(), "snare")
        self.assertEqual(row.badge.text(), "S")
        self.assertTrue(row._class_buttons["snare"].isChecked())
        QTest.keyClick(row, Qt.Key.Key_Right)
        self.assertEqual(row.get_label(), "snare_ghost")
        QTest.keyClick(row, Qt.Key.Key_Left)
        self.assertEqual(row.get_label(), "snare")
        QTest.keyClick(row, Qt.Key.Key_E)
        self.assertEqual(row.get_label(), "closed_hat")
        QTest.keyClick(row, Qt.Key.Key_R)
        self.assertEqual(row.get_label(), "snare_ghost")
        QTest.keyClick(row, Qt.Key.Key_A)
        self.assertEqual(row.get_label(), "kick")
        QTest.keyClick(row, Qt.Key.Key_Left)
        self.assertEqual(row.get_label(), "perc")
        row.combo.setCurrentIndex(row.combo.findData("open_hat"))
        row.combo.activated.emit(row.combo.currentIndex())
        self.assertEqual(row.badge.text(), "HO")
        row._class_buttons["clap"].click()
        self.assertEqual(row.combo.currentData(), "clap")
        count = len(events)
        row._class_buttons["clap"].click()
        self.assertEqual(len(events), count + 1, "Explicit reaffirmation persists a manual label")
        self.assertTrue(row._class_buttons["clap"].isChecked())

    def test_responsive_controls_and_automatic_class_preservation(self):
        row = self._row("other")
        self.assertEqual(row.combo.currentData(), "other")
        self.assertEqual(row.get_label(), "other")
        self.assertTrue(row._classes.isHidden())
        row.resize(900, 45)
        QApplication.processEvents()
        self.assertFalse(row._classes.isHidden())
        row.resize(360, 40)
        QApplication.processEvents()
        self.assertTrue(row._classes.isHidden())
        QTest.keyClick(row.combo, Qt.Key.Key_A)
        self.assertEqual(row.combo.currentData(), "kick")
        self.assertEqual(len(hit_row.MANUAL_HIT_LABEL_OPTIONS), 12)

    def test_real_controller_keyboard_preview_uses_native_slice_bounds(self):
        widget = self._break()
        rows = widget._hit_rows
        wave = widget._waveform_widget
        QTest.keyClick(rows[0], Qt.Key.Key_Down)
        self.assertEqual(widget._selected_hit_index, 2)
        wave.play_audio.assert_called_once_with(.3)
        self.assertEqual(wave.play_start, .3)
        self.assertEqual(wave.play_end, .6)
        QTest.keyClick(rows[1], Qt.Key.Key_Space)
        self.assertEqual(wave.play_audio.call_count, 2)
        QTest.keyClick(rows[1], Qt.Key.Key_Up)
        wave.play_audio.assert_called_with(0.)
        QTest.keyClick(rows[0], Qt.Key.Key_Up)
        self.assertEqual(wave.play_audio.call_count, 3, "No wrap at list boundary")

    def test_manual_changes_reach_analysis_cache_and_badge(self):
        widget = self._break()
        wave = widget._waveform_widget
        row = widget._hit_rows[1]
        QTest.keyClick(row, Qt.Key.Key_Z)
        self.assertEqual(widget._analysis_result.slices[1].label, "snare")
        self.assertEqual(widget._break_service.load_manual_labels(self.source), {.3: "snare"})
        restored = widget._break_service.load_cached(self.source)
        self.assertIsNotNone(restored)
        self.assertEqual(restored.slices[1].label, "snare")
        self.assertEqual(wave.marker_lines[.3]._break_hit_badge.format, "S")
        self.assertIsNotNone(widget.generator_panel)
        wave.plot.setXRange(0., 1., padding=0)
        QApplication.processEvents()
        self.assertTrue(wave.marker_lines[.3]._break_hit_badge.isVisible())
        wave.plot.setXRange(0., 100., padding=0)
        QApplication.processEvents()
        self.assertFalse(wave.marker_lines[.3]._break_hit_badge.isVisible())
        wave.plot.setXRange(0., 1., padding=0)
        QApplication.processEvents()
        widget._on_hit_selected(2)
        self.assertEqual(wave.marker_lines[.3]._break_hit_badge.fill.color().name(), "#f8d96e")
        # Slow offscreen rendering can delay delivery of the single-shot timer.
        for _ in range(60):
            if wave.marker_lines[.3]._break_hit_badge.fill.color().name() == hit_row.HIT_LABEL_COLOR["snare"]:
                break
            QTest.qWait(20)
        self.assertEqual(wave.marker_lines[.3]._break_hit_badge.fill.color().name(),
                         hit_row.HIT_LABEL_COLOR["snare"])

    def test_entering_decoupage_focuses_hits_without_playing(self):
        widget = self._break()
        widget.show()
        widget._tab_btns[2].click()
        widget._tab_btns[0].click()
        QTest.qWait(20)
        self.assertEqual(widget._selected_hit_index, 1)
        self.assertTrue(widget._hit_rows[0].hasFocus())
        widget._waveform_widget.play_audio.assert_not_called()

    def test_badge_flash_survives_deleted_marker_label(self):
        widget = self._break()
        controller = widget.hits_table
        line = widget._waveform_widget.marker_lines[.3]
        controller._flash_badge(.3)
        line._break_hit_badge.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        # Native module/marker disposal can precede the single-shot timeout.
        controller._finish_badge_flash()
        controller._refresh_badge_visibility()
        controller._sync_hit_badges(widget._analysis_result)
        from shiboken6 import isValid
        self.assertTrue(isValid(line._break_hit_badge))


if __name__ == "__main__":
    unittest.main()
