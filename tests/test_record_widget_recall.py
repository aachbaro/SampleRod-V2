"""Recorder recall and state rendering without opening a real audio device."""
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


class RecordWidgetRecallTests(unittest.TestCase):
    def test_existing_widget_returned_to_screen_without_touching_recording(self):
        code = textwrap.dedent(r"""
            from tempfile import TemporaryDirectory
            from types import SimpleNamespace
            from PySide6.QtCore import QObject, QPoint, QRect, QSettings, Qt, Signal
            from PySide6.QtTest import QTest
            from PySide6.QtWidgets import QApplication, QWidget

            with TemporaryDirectory() as temp:
                QSettings.setDefaultFormat(QSettings.Format.IniFormat)
                QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, temp)
                QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.SystemScope, temp)
                from frontend.record_widget import RecordWidgetWindow
                from frontend.styles import theme

                class Settings(QObject):
                    librariesChanged = Signal()
                    retroToggled = Signal()
                    preSecondsChanged = Signal()
                    libraries = [SimpleNamespace(position=1, path="synthetic/library")]
                    def getPreSeconds(self): return 10
                    def isRetroEnabled(self): return True

                class Recorder(QObject):
                    recordingStateChanged = Signal(bool)
                    is_recording = True
                    def __init__(self):
                        super().__init__()
                        self.calls = []
                    def record_button_clicked(self, path, seconds):
                        self.calls.append((path, seconds))
                        self.is_recording = not self.is_recording
                        self.recordingStateChanged.emit(self.is_recording)
                    def poll(self): return []

                app = QApplication([])
                recorder = Recorder()
                window = RecordWidgetWindow(SimpleNamespace(settings=Settings(), recorder=recorder))
                anchor = QWidget()
                anchor.show()
                app.processEvents()
                available = anchor.screen().availableGeometry()
                window.move(available.right() + 2000, available.bottom() + 2000)
                window.hide()
                window.recall_to_screen(anchor)
                app.processEvents()
                assert window.isVisible()
                assert available.contains(window.frameGeometry())
                assert window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
                assert window.windowFlags() & Qt.WindowType.Tool
                assert not recorder.calls and recorder.is_recording
                assert window.keep_top_timer.isActive() and window.poll_timer.isActive()
                pos = window.pos()
                window.recall_to_screen(anchor)
                assert window.pos() == pos

                # Explicit close only stops polling; recalling reuses the recorder.
                window.close()
                assert not window.poll_timer.isActive()
                window.recall_to_screen()
                assert window.poll_timer.isActive() and window.isVisible()
                assert not recorder.calls and recorder.is_recording

                # Normal recording interaction still delegates to the existing service.
                QTest.mouseClick(window.recordButton, Qt.MouseButton.LeftButton)
                assert len(recorder.calls) == 1 and not recorder.is_recording
                window.retro_time_selected = 3
                for name in ("light", "dark"):
                    theme.manager.set_theme(name)
                    window.updateRecordButtonDisplay()
                    assert window.recordButton.text() == "3"
                    assert f"color: {theme.manager.p.TEXT};" in window.recordButton.styleSheet()
                QTest.mouseClick(window.recordButton, Qt.MouseButton.LeftButton)
                assert len(recorder.calls) == 2 and recorder.is_recording
                assert recorder.calls[-1] == ("synthetic/library", 3)
                assert f"background-color: {theme.manager.p.RECORDING};" in window.recordButton.styleSheet()
                assert "color: #ffffff;" in window.recordButton.styleSheet()

                # Geometry math works for a secondary monitor with negative coordinates.
                secondary = QRect(-1920, 40, 1920, 1000)
                original = QRect(-800, 200, 143, 71)
                assert window._visible_position(original, secondary) == original.topLeft()
                partial = QRect(-1970, 1000, 143, 71)
                pos = window._visible_position(partial, secondary)
                assert secondary.contains(QRect(pos, partial.size()))
                disconnected = QRect(3000, 200, 143, 71)
                pos = window._visible_position(disconnected, secondary)
                assert secondary.contains(QRect(pos, disconnected.size()))
                window.close()
                anchor.close()
        """)
        result = subprocess.run(
            [sys.executable, "-X", "faulthandler", "-c", code],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
