"""Production widget smoke in a fresh subprocess with an isolated user profile."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class PreferencesContentTests(unittest.TestCase):
    def test_actual_preferences_contents(self):
        self._run_child("mosaic")

    def _run_child(self, mode):
        with tempfile.TemporaryDirectory(prefix="samplerod-real-smoke-") as tmp:
            root = Path(tmp)
            env = dict(os.environ, PYTHONPATH=str(REPO), QT_QPA_PLATFORM="offscreen",
                       SDL_AUDIODRIVER="dummy", REMOTE_CONTROL_ENABLED="0",
                       SAMPLEROD_DISABLE_UPDATE="1", SAMPLEROD_WORKSPACE_MODE="mosaic",
                       APPDATA=tmp, LOCALAPPDATA=tmp, HOME=tmp, USERPROFILE=tmp,
                       TEMP=tmp, TMP=tmp, SAMPLEROD_REAL_SMOKE_ROOT=tmp, SAMPLEROD_REAL_SMOKE_MODE=mode)
            result = subprocess.run([sys.executable, "-u", __file__, "--child"],
                                    cwd=root, env=env, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=180)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("SMOKE PASSED", result.stdout)
            self.assertNotIn("Traceback (most recent call last)", result.stderr, result.stderr)


def child():
    # This guard runs before ANY imports that may construct a global QSettings
    # or derive a SQLite file path from cwd. Never use an existing directory.
    root = Path(os.environ["SAMPLEROD_REAL_SMOKE_ROOT"]).resolve()
    assert root == Path.cwd() and root.name.startswith("samplerod-real-smoke-")
    assert not list(root.iterdir()), "Smoke directory must be newly created"
    from unittest.mock import patch
    from PySide6.QtCore import QSettings, QObject, Signal, QThread, Qt
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    import wave
    import time
    import logging
    import threading
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(root))
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.SystemScope, str(root))
    # The explicit organization/application constructor on Windows can still
    # use NativeFormat regardless of setDefaultFormat. Force the test profile.
    import PySide6.QtCore as QtCore
    class IsolatedSettings(QSettings):
        def __init__(self, *args, **kwargs):
            if len(args) == 2 and all(isinstance(arg, str) for arg in args):
                super().__init__(QSettings.Format.IniFormat, QSettings.Scope.UserScope, *args, **kwargs)
            elif not args:
                super().__init__(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "SampleRod", "Main")
            else:
                super().__init__(*args, **kwargs)
            assert Path(self.fileName()).resolve().is_relative_to(root), self.fileName()
    QtCore.QSettings = IsolatedSettings
    qs = IsolatedSettings("SampleRod", "Main")
    assert Path(qs.fileName()).resolve().is_relative_to(root)
    qs.setValue("ui/theme", "light")
    qs.setValue("remote_control/enabled", False)
    qs.setValue("screenshot/enabled", False)
    qs.sync()
    from backend.db import Base, engine
    assert Path(engine.url.database).resolve().is_relative_to(root)
    from backend.models import AppContext as context_module
    from frontend.main_window import MainWindow
    from frontend.styles import theme
    from frontend.workspace.workspace_mode import MODE_ENV
    from frontend.workspace.mosaic_layout import keys
    from backend.services.stem_separator_service import StemSeparatorService
    import soundcard
    import pygame
    import soundfile as sf
    import numpy as np
    from backend.models.sample import Sample
    from backend.models.SampleLibrary import SampleBank
    from backend.models import screenshot
    mode = os.environ.get("SAMPLEROD_REAL_SMOKE_MODE", "mosaic")
    os.environ[MODE_ENV] = mode
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    theme.manager.apply()
    Base.metadata.create_all(engine)
    library = root / "library"
    library.mkdir()
    bin_dir = library / "bin"
    bin_dir.mkdir()
    SampleBank(str(library))
    a, b = [str(library / name) for name in ("silence-a.wav", "silence-b.wav")]
    for i, path in enumerate((a,b)):
        data = np.zeros((44100 * 2, 2) if i else (44100 * 2,), dtype=np.float32)
        # Single short non-musical test transients.
        data[1000 + i * 500:1200 + i * 500] = .2
        sf.write(path, data, 44100)
        Sample(path)

    class Recorder(QObject):
        recordingStateChanged = Signal(bool)
        is_recording = False
        def __init__(self, *args, **kwargs):
            super().__init__()
            self.closed = False
        def poll(self): return []
        def shutdown(self): self.closed = True
        def record_button_clicked(self, *args): raise AssertionError("Recording forbidden")
        def stop(self): raise AssertionError("Recording forbidden")

    def until(predicate, description, ms=10000):
        deadline = time.monotonic() + ms/1000
        while time.monotonic() < deadline:
            QTest.qWait(40)
            if predicate(): return
        raise AssertionError(description)

    def unavailable(stem):
        stem._metadata_loaded = True
        stem._module = None
        stem._module_error = "Smoke: external engine disabled"

    baseline = set(threading.enumerate())
    with patch.object(context_module, "RecorderService", Recorder), \
         patch.object(soundcard, "all_microphones", return_value=[]), \
         patch.object(context_module, "RemoteControlService", side_effect=AssertionError("remote forbidden")), \
         patch.object(StemSeparatorService, "prepare_metadata", unavailable), \
         patch.object(StemSeparatorService, "enqueue_paths", side_effect=AssertionError("stems forbidden")):
        ctx = context_module.AppContext()
        assert ctx.remote_control is None
        win = MainWindow(ctx)
        try:
            from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QScrollArea, QSlider
            from frontend.settings_gui.remote_control_settings import RemoteControlSettingsWidget
            win.start()
            until(lambda: getattr(win, "_mosaic_workspace", None) is not None, "No mosaic")
            ws = win._mosaic_workspace
            assert win._settings_host.isHidden(), "Initial classic settings tab should be hidden in mosaic"
            ws.settings_button.click()
            until(lambda: win._preferences_dialog is not None and win.settings_panel is not None, "Settings dialog did not open")
            dialog = win._preferences_dialog
            host = win._settings_host
            panel = win.settings_panel
            until(lambda: host.isVisibleTo(dialog) and panel.isVisibleTo(dialog), "Borrowed settings panel is blank")
            assert host.geometry().width() > 350 and host.geometry().height() > 250, host.geometry()
            assert not panel.tabs.tabBar().isVisible()
            assert len(dialog._buttons) == 4
            pages = []
            scrollable = 0
            # This tests the real native category factories and controls. The
            # local IP probe is substituted, and no mutations/buttons are clicked.
            with patch.object(RemoteControlSettingsWidget, "_get_lan_ip", return_value="127.0.0.1"):
                for idx in range(4):
                    dialog._buttons[idx].click()
                    lazy = panel.tabs.currentWidget()
                    assert panel.tabs.currentIndex() == idx and dialog._buttons[idx].isChecked()
                    until(lambda: lazy.loaded_widget is not None, f"Category {idx} failed to load")
                    area = lazy.loaded_widget
                    assert isinstance(area, QScrollArea)
                    until(lambda: lazy.isVisibleTo(dialog) and area.isVisibleTo(dialog), f"Category {idx} content remains hidden")
                    assert area.viewport().width() > 250 and area.viewport().height() > 120, (idx, area.viewport().geometry())
                    controls = []
                    for cls in (QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QSlider):
                        controls.extend(w for w in area.findChildren(cls) if w.isVisibleTo(dialog) and w.width() > 0 and w.height() > 0)
                    assert len(controls) >= 1, (idx, "No usable native controls")
                    assert not area.widget().grab().isNull()
                    dialog.resize(640, 420)
                    QTest.qWait(120)
                    bar = area.verticalScrollBar()
                    if bar.maximum() > 0:
                        scrollable += 1
                        bar.setValue(bar.maximum())
                        QTest.qWait(20)
                        assert bar.value() == bar.maximum()
                        bar.setValue(0)
                    assert area.viewport().width() > 150 and area.viewport().height() > 100
                    capture_dir = os.environ.get("SAMPLEROD_PREFERENCES_CAPTURE_DIR")
                    if capture_dir:
                        dialog.resize(880, 620)
                        QTest.qWait(80)
                        assert dialog.grab().save(str(Path(capture_dir) / f"samplerod-preferences-{idx}.png"))
                    pages.append(area)
                    dialog.resize(880, 620)
                    QTest.qWait(50)
            assert scrollable >= 1, "There should be scrollable content at compact height"
            assert len(set(map(id, pages))) == 4
            # Close/reopen borrows the same real panel/pages, preserving the
            # original native tabbar when the host returns to the fallback tab.
            dialog.close()
            until(lambda: win._preferences_dialog is None, "Dialog did not close")
            assert win.tab_widget.indexOf(host) >= 0
            assert not panel.tabs.tabBar().isHidden()
            index = win.tab_widget.indexOf(host)
            win.tab_widget.setTabVisible(index, True)
            win.tab_widget.setCurrentIndex(index)
            QTest.qWait(80)
            assert host.isVisible() and panel.tabs.tabBar().isVisible()
            assert panel.tabs.currentWidget().loaded_widget is pages[3]
            win.tab_widget.setCurrentWidget(win._atelier_host)
            win.tab_widget.setTabVisible(index, False)
            ws.settings_button.click()
            until(lambda: win._preferences_dialog is not None and host.isVisibleTo(win._preferences_dialog), "Reopened blank host")
            reopened = win._preferences_dialog
            assert win.settings_panel is panel and panel.tabs.currentWidget().loaded_widget is pages[3]
            for idx in range(4):
                reopened._buttons[idx].click()
                QTest.qWait(60)
                assert panel.tabs.currentWidget().loaded_widget is pages[idx] and pages[idx].isVisibleTo(reopened)
            reopened.close()
            assert win._preferences_dialog is None
            assert len(ctx.sample_store.get_cached()) == 2
        finally:
            win.close()
            QTest.qWait(350)
        assert ctx.recorder.closed
        assert not ctx.sample_store._integrity_worker.isRunning()
        assert not ctx.sample_store._scale_analysis._worker.isRunning()
        assert ctx.stem_separator._thread is None
        engine.dispose()
        pygame.mixer.quit()
    print("SMOKE PASSED", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--child"]:
        child()
    else:
        unittest.main()
