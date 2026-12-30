"""Isolated document host tests; no production settings, store, or audio device."""
import json
import os
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
import unittest
import wave

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtWidgets import QApplication, QWidget
from frontend.modular.waveform_module import WaveformModule
from frontend.modular.break_module import BreakModule
from frontend.modular.stem_module import StemModule


def write_wav(path, channels=2):
    with wave.open(str(path), "wb") as file:
        file.setnchannels(channels)
        file.setsampwidth(2)
        file.setframerate(8000)
        file.writeframes(b"\0\0" * 8000 * channels)


class SampleStoreStub(QObject):
    sampleRenamed = Signal(str, str)


class FakeEditor(QWidget):
    artifactCreated = Signal(object)
    separationRequested = Signal(list)

    def __init__(self):
        super().__init__()
        self.path = None
        self.markers = []
        self.cleaned = 0
        self.paused = 0
        self._waveform_widget = SimpleNamespace(stop_audio=self.stop)
        self._working_path = None

    def stop(self):
        self.paused += 1

    def open_file(self, path):
        self.path = path
        return True

    def current_path(self):
        return self.path

    def cleanup(self):
        self.cleaned += 1

    def _waveform_ready(self):
        return True

    def _get_current_markers(self):
        return self.markers

    def set_markers(self, values):
        self.markers = values


class StemService(QObject):
    statusChanged = Signal(str)
    initialized = Signal(bool, str)
    fileStarted = Signal(str)
    fileFinished = Signal(str, str)
    fileFailed = Signal(str, str)
    queueIdle = Signal()

    def __init__(self):
        super().__init__()
        self.available_models = ["test"]
        self.model_name = "test"
        self.output_dir = ""
        self.pending = []
        self.active = None
        self.requests = []
        self.cancelled = 0

    def prepare_metadata(self): pass
    def set_output_dir(self, path): self.output_dir = path
    def set_model(self, model): self.model_name = model
    def is_available(self): return True
    def availability_error(self): return ""
    def cancel_current(self): self.cancelled += 1
    def queued_paths(self): return list(self.pending)
    def current_path(self): return self.active
    def enqueue_paths(self, paths):
        self.requests.extend(paths)
        self.pending.extend(paths)
        return len(paths)

    def start(self):
        self.active = self.pending.pop(0)
        self.fileStarted.emit(self.active)

    def finish(self, directory):
        path = self.active
        self.active = None
        self.fileFinished.emit(path, str(directory))
        self.queueIdle.emit()


class IntegratedDocumentsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, cls.tmp.name)
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.SystemScope, cls.tmp.name)
        cls.root = Path(cls.tmp.name)
        cls.paths = [str(cls.root / ("source%d.wav" % i)) for i in range(2)]
        for path in cls.paths:
            write_wav(path)
        QSettings("SampleRod", "Main").setValue("labo_stem_workspace_dir", cls.tmp.name)

    def test_waveform_keep_document_is_opt_in(self):
        for keep in (False, True):
            host = WaveformModule(SimpleNamespace(), editor_factory=FakeEditor, keep_documents=keep)
            self.assertTrue(host.open_file(self.paths[0]))
            editor = host._tabs.currentWidget()
            self.assertTrue(host.open_file(self.paths[1]))
            host._close_editor(editor)
            self.assertEqual(editor.cleaned, 0 if keep else 1)
            host.open_file(self.paths[0])
            self.assertEqual(host._tabs.currentWidget() is editor, keep)
            if keep:
                self.assertGreater(editor.paused, 0)
            host.cleanup()
            host.deleteLater()

    def test_native_mono_waveform_uses_one_channel(self):
        path = str(self.root / "mono.wav")
        write_wav(path, channels=1)
        context = SimpleNamespace(sample_store=SampleStoreStub())
        host = WaveformModule(context, keep_documents=True)
        self.assertTrue(host.open_file(path))
        editor = host._tabs.currentWidget()
        self.wait_ready(editor)
        widget = editor._waveform_widget
        self.assertFalse(widget.is_stereo)
        self.assertEqual(widget.waveform_data.ndim, 1)
        widget.renderer.draw_waveform()
        _, envelope = widget.curve.getData()
        self.assertGreater(len(envelope), 0)
        host.cleanup()

    def test_native_waveform_metadata_roundtrip(self):
        context = SimpleNamespace(sample_store=SampleStoreStub())
        host = WaveformModule(context, keep_documents=True)
        self.assertTrue(host.open_file(self.paths[0]))
        editor = host._tabs.currentWidget()
        self.wait_ready(editor)
        wave_widget = editor._waveform_widget
        wave_widget.marker_manager.add_marker(0.25)
        wave_widget._set_play_start_cursor(0.1)
        wave_widget.loop_button.setChecked(True)
        state = json.loads(json.dumps(host.save_state()))
        self.assertEqual(len(state["documents"]), 1)
        self.assertIn(0.25, state["documents"][0]["markers"])
        restored = WaveformModule(context, keep_documents=True)
        restored.restore_state(state)
        reopened = restored._tabs.currentWidget()
        self.wait_ready(reopened)
        deadline = time.monotonic() + 5
        while 0.25 not in reopened._waveform_widget.markers and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertIn(0.25, reopened._waveform_widget.markers)
        self.assertTrue(reopened._waveform_widget.loop_button.isChecked())
        host.cleanup()
        restored.cleanup()

    def wait_ready(self, editor):
        deadline = time.monotonic() + 8
        while not editor._waveform_ready() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        self.assertTrue(editor._waveform_ready())

    def test_break_marker_snapshot_and_live_editor_lifetime(self):
        host = BreakModule(SimpleNamespace(), editor_factory=FakeEditor, keep_documents=True)
        host.open_file(self.paths[0])
        editor = host._tabs.currentWidget()
        editor.markers = [0.2, 0.6]
        host._close_editor(editor)
        self.assertEqual(editor.cleaned, 0)
        snapshot = json.loads(json.dumps(host.save_state()))
        host.open_file(self.paths[0])
        self.assertIs(host._tabs.currentWidget(), editor)
        restored = BreakModule(SimpleNamespace(), editor_factory=FakeEditor, keep_documents=True)
        restored.restore_state(snapshot)
        self.assertEqual(restored._tabs.count(), 0)
        restored.open_file(self.paths[0])
        self.assertEqual(restored._tabs.currentWidget().markers, [0.2, 0.6])
        host.cleanup()
        self.assertEqual(editor.cleaned, 1)
        restored.cleanup()

    def test_stem_hidden_session_completion_and_no_reprocessing(self):
        service = StemService()
        context = SimpleNamespace(stem_separator=service, audio_player=SimpleNamespace(current_sample_path=None), sample_store=None)
        host = StemModule(context)
        self.assertEqual(host.open_files(self.paths), 2)
        session = host._sessions[self.paths[0]]
        host._close_session(session)
        self.assertEqual(host.tabs.count(), 1)
        service.start()
        outputs = self.root / "stems"
        outputs.mkdir(exist_ok=True)
        for name in ("drums.wav", "vocals.wav"):
            write_wav(outputs / name)
        service.finish(outputs)
        self.assertFalse(session._sync_timer.isActive())
        self.assertTrue(host.open_file(self.paths[0]))
        self.assertIs(host.tabs.currentWidget(), session)
        self.assertEqual(len(service.requests), 2)
        self.assertEqual(session._stems_box.count(), 2)
        state = json.loads(json.dumps(host.save_state()))
        other_service = StemService()
        other = StemModule(SimpleNamespace(stem_separator=other_service, audio_player=SimpleNamespace(current_sample_path=None), sample_store=None))
        other.restore_state(state)
        self.assertEqual(other.tabs.count(), 1)
        self.assertEqual(other_service.requests, [])
        self.assertEqual(other.tabs.currentWidget()._stems_box.count(), 2)
        host.cleanup()
        other.cleanup()
        self.assertEqual(service.cancelled, 0)


if __name__ == "__main__":
    unittest.main()
