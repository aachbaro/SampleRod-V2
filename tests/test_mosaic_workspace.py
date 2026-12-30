"""Synthetic integration tests; no recorder, library, or network access."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QPoint, QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame, QStackedWidget, QTabWidget, QVBoxLayout, QWidget


class Reserve(QWidget):
    sendToLaboRequested = Signal(list)
    def __init__(self):
        super().__init__(); self.events = []
    def open_directory_in_folders(self, path): self.events.append(("directory", path))
    def refresh_current_view(self): self.events.append(("refresh",))
    def remove_paths_from_folders_view(self, paths): self.events.append(("remove", paths))


class Bins(QWidget):
    openInReserveRequested = Signal(str)
    reserveRefreshRequested = Signal()
    sourcePathsMoved = Signal(list)


class Module(QWidget):
    separationRequested = Signal(list)
    openPathsRequested = Signal(list)
    artifactCreated = Signal(object)
    stateChanged = Signal()
    def __init__(self):
        super().__init__()
        self.paths = []; self.stops = 0; self.cleanups = 0
        self.setLayout(QVBoxLayout())
    def open_file(self, path): self.paths.append(path)
    def enqueue_paths(self, paths): self.paths.extend(paths)
    def save_state(self): return {"paths": self.paths.copy()}
    def restore_state(self, state): self.paths = state["paths"].copy()
    def suspend(self): self.stops += 1
    def cleanup(self): self.cleanups += 1


class ArtifactStore:
    def __init__(self): self.entries = []
    def upsert(self, artifact): self.entries.append(artifact)
    def resolve_path(self, _): return None


class MosaicWorkspaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.previous_format = QSettings.defaultFormat()
        cls.previous_paths = {}
        for scope in (QSettings.Scope.UserScope, QSettings.Scope.SystemScope):
            probe = QSettings(QSettings.Format.IniFormat, scope, "MosaicPathProbe", "Probe")
            cls.previous_paths[scope] = str(Path(probe.fileName()).parent.parent)
            QSettings.setPath(QSettings.Format.IniFormat, scope, cls.tmp.name)
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        for scope, path in cls.previous_paths.items():
            QSettings.setPath(QSettings.Format.IniFormat, scope, path)
        QSettings.setDefaultFormat(cls.previous_format)
        cls.tmp.cleanup()

    def setUp(self):
        from frontend.workspace.mosaic_workspace import MosaicWorkspace
        from frontend.workspace.mosaic_layout import MODULES
        self.dir = tempfile.TemporaryDirectory(dir=self.tmp.name)
        self.path = str(Path(self.dir.name) / "synthetic.wav")
        Path(self.path).write_bytes(b"RIFF synthetic fixture")
        self.settings = QSettings(str(Path(self.dir.name) / "test.ini"), QSettings.Format.IniFormat)
        self.artifacts = ArtifactStore(); self.preview = SimpleNamespace(stops=0)
        self.preview.stop = lambda: setattr(self.preview, "stops", self.preview.stops + 1)
        self.context = SimpleNamespace(reserve_preview=self.preview)
        self.factories = {k: Module for k in MODULES}
        self.cls = MosaicWorkspace; self.hosts = []
        self.store_patch = patch("frontend.labo.artifact_store.ensure_lab_artifact_store", return_value=self.artifacts)
        self.store_patch.start()
        self.motion_patch = patch.dict(os.environ, {"SAMPLEROD_REDUCE_MOTION": "1"})
        self.motion_patch.start()

    def tearDown(self):
        for host in reversed(self.hosts):
            host.shutdown(); host.close(); host.deleteLater()
        self.app.processEvents()
        self.motion_patch.stop(); self.store_patch.stop()
        self.dir.cleanup()

    def make_host(self):
        host = self.cls(None, self.context, settings=self.settings, module_factories=self.factories,
                        reserve_factory=Reserve, bins_factory=Bins)
        self.hosts.append(host); host.resize(1200, 700); host.show(); self.app.processEvents()
        return host

    def test_lazy_tiles_persist_and_keep_live_widget(self):
        from frontend.workspace.mosaic_layout import keys
        host = self.make_host(); self.assertEqual(list(host.modules), ["waveform"])
        wave = host.modules["waveform"]; wave.open_file(self.path)
        host.open_module("break"); stem = host.open_module("stems")
        self.app.processEvents()
        host.mosaic.place("break", "stems", "top")
        self.app.processEvents()
        self.assertIn("stems", keys(host.mosaic.tree)); self.assertIs(host.modules["stems"], stem)
        host.mosaic.remove("waveform"); self.app.processEvents()
        self.assertNotIn("waveform", keys(host.mosaic.tree)); self.assertFalse(wave.isWindow())
        self.assertEqual(wave.cleanups, 0); self.assertGreater(wave.stops, 0)
        host.open_module("waveform"); self.app.processEvents(); self.assertIs(wave, host.modules["waveform"])
        self.assertEqual(wave.paths, [self.path])
        host.mosaic.remove("waveform"); host.persist_session(); self.settings.sync()
        host.shutdown(); self.assertEqual(wave.cleanups, 1)
        second = self.make_host(); self.assertNotIn("waveform", second.modules)
        restored = second.open_module("waveform")
        self.assertEqual(restored.paths, [self.path])
        self.assertEqual(wave.cleanups, 1)

    def test_production_signal_routing_and_global_buttons(self):
        host = self.make_host(); wave = host.modules["waveform"]
        host.reserve_pane.sendToLaboRequested.emit([self.path]); self.assertEqual(wave.paths, [self.path])
        wave.separationRequested.emit([self.path]); stem = host.modules["stems"]
        self.assertEqual(stem.paths, [self.path]); stem.artifactCreated.emit({"id": "fixture"})
        self.assertEqual(self.artifacts.entries, [{"id": "fixture"}])
        host.modules["artifacts"].openPathsRequested.emit([self.path]); self.assertEqual(wave.paths, [self.path]*2)
        host.bins_panel.openInReserveRequested.emit(self.dir.name)
        host.bins_panel.sourcePathsMoved.emit([self.path]); host.bins_panel.reserveRefreshRequested.emit()
        self.assertEqual(host.reserve_pane.events, [("directory",self.dir.name),("remove",[self.path]),("refresh",)])
        card = host.findChild(QFrame,"MosaicBins"); self.assertFalse(card.isAncestorOf(host.settings_button))
        self.assertFalse(card.isAncestorOf(host.recorder_button)); fired = []
        host.settingsRequested.connect(lambda: fired.append("settings")); host.recorderRequested.connect(lambda: fired.append("recorder"))
        host.settings_button.click(); host.recorder_button.click(); self.assertEqual(fired,["settings","recorder"])
        host.suspend(); self.assertEqual(self.preview.stops,1); self.assertEqual(stem.cleanups,0)
        host.resume(); self.assertFalse(host._suspended)

    def test_native_mime_and_empty_mosaic(self):
        from frontend.workspace.mosaic_layout import keys, module_mime
        host = self.make_host(); wave = host.modules["waveform"]
        host.mosaic.remove("waveform"); self.app.processEvents(); self.assertEqual(keys(host.mosaic.tree),[])
        mime = QMimeData(); mime.setUrls([QUrl.fromLocalFile(self.path)])
        self.assertTrue(host._can_accept_audio(mime)); self.assertFalse(host._can_accept_audio(module_mime("break")))
        drag = QDragEnterEvent(QPoint(2,2), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        host.mosaic.dragEnterEvent(drag); self.assertTrue(drag.isAccepted())
        drop = QDropEvent(QPoint(2,2), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        host.mosaic.dropEvent(drop); self.assertTrue(drop.isAccepted()); self.assertEqual(wave.paths,[self.path])

    def test_responsive_scroll_and_animated_layout(self):
        host = self.make_host();
        for key in ("break","stems","composer","artifacts"): host.open_module(key)
        for width,height in ((800,500),(1024,600),(1440,820),(1920,1080)):
            host.resize(width,height); self.app.processEvents()
            self.assertLessEqual(host.width(), width)
            self.assertGreater(host.mosaic_scroll.viewport().width(),0)
            self.assertGreaterEqual(host.palette_scroll.viewport().height(), 26)
            for chip in host.chips.values():
                self.assertGreaterEqual(chip.height(), 26)
                self.assertFalse(chip.icon().isNull())
            if width >= 1440:
                self.assertEqual(host.palette_scroll.horizontalScrollBar().maximum(), 0)
            self.assertEqual(host.settings_button.size().width(), host.settings_button.size().height())
            for tile in host.mosaic.tiles.values(): self.assertFalse(tile.isWindow())
        with patch.dict(os.environ,{"SAMPLEROD_REDUCE_MOTION":"0","SAMPLEROD_LAB_REDUCE_MOTION":"0"}):
            host.mosaic.remove("artifacts"); QTest.qWait(350)
            for _ in range(12):
                if host.mosaic.motion is None: break
                QTest.qWait(30)
            host.open_module("artifacts"); QTest.qWait(350)
            for _ in range(12):
                if host.mosaic.motion is None: break
                QTest.qWait(30)
            self.assertIsNone(host.mosaic.motion)
            self.assertTrue(host.mosaic.tiles["artifacts"].isVisible())
            host.suspend(); self.assertIsNone(host.mosaic.motion)

    def test_break_page_minimum_follows_current_native_page(self):
        host = self.make_host()
        editor = QWidget(); editor._stack = QStackedWidget(editor)
        small = QWidget(); small.setMinimumSize(250, 140)
        large = QWidget(); large.setMinimumSize(700, 600)
        editor._stack.addWidget(small); editor._stack.addWidget(large)
        module = QWidget(); module._tabs = QTabWidget(module)
        module._tabs.addTab(editor, "fixture")
        host._fit_break_page(module)
        self.assertEqual(editor._stack.minimumSize(), small.minimumSize())
        editor._stack.setCurrentIndex(1)
        self.assertEqual(editor._stack.minimumSize(), large.minimumSize())
        editor._stack.setCurrentIndex(0)
        self.assertEqual(editor._stack.minimumSize(), small.minimumSize())
        module.deleteLater()

    def test_invalid_settings_preserves_legacy(self):
        self.settings.setValue("mosaic_workspace/v1", json.dumps({"schema":1,"tree":{"axis":"h","ratio":float("nan"),"parts":[{"module":"waveform"},{"module":"break"}]}}))
        self.settings.setValue("legacy/test", "unchanged")
        host = self.make_host(); self.assertEqual(list(host.modules),["waveform"])
        host.persist_session(); self.assertEqual(self.settings.value("legacy/test"),"unchanged")


if __name__ == "__main__": unittest.main()