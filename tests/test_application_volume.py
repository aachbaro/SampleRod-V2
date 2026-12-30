"""Production widget smoke in a fresh subprocess with an isolated user profile."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class ApplicationVolumeTests(unittest.TestCase):
    def test_actual_application_playback_gain(self):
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
    from PySide6.QtCore import QSettings, QObject, Signal, QThread, Qt, QRect, QPoint
    from PySide6.QtGui import QGuiApplication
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
            from io import BytesIO
            import hashlib
            from types import SimpleNamespace
            from frontend.sample_gui.waveform import waveform_playback
            win.start()
            until(lambda: getattr(win, "_mosaic_workspace", None) is not None, "No mosaic")
            ws = win._mosaic_workspace
            volume = ws.master_volume
            player = ctx.audio_player
            assert volume.isVisibleTo(ws) and volume.isEnabled()
            QTest.qWait(120)
            assert volume.mapToGlobal(QPoint(0, 0)).y() >= ws.bins_panel.mapToGlobal(QPoint(0, ws.bins_panel.height())).y(), (volume.geometry(), ws.bins_panel.geometry())
            assert volume.slider.minimum() == 0 and volume.slider.maximum() == 100
            assert volume.slider.value() == 100 and player.playback_volume == 1.0
            assert abs(pygame.mixer.music.get_volume() - 1.0) < .01
            original_hashes = {path: hashlib.sha256(Path(path).read_bytes()).digest() for path in (a, b)}
            assert volume.slider.width() >= 44 and volume.mute_button.width() == volume.mute_button.height()
            volume.slider.setValue(37)
            assert player.playback_volume == .37 and volume.value_label.text() == "37%"
            assert abs(pygame.mixer.music.get_volume() - .37) < .01
            # Actual shared Reserve audio preview loads and switches two source files.
            from frontend.reserve.reserve_entry import reserve_entry_from_sample
            samples = ctx.sample_store.get_cached()
            entry_a = reserve_entry_from_sample(next(s for s in samples if Path(s.path).resolve() == Path(a).resolve()), source_kind="history")
            entry_b = reserve_entry_from_sample(next(s for s in samples if Path(s.path).resolve() == Path(b).resolve()), source_kind="history")
            ctx.reserve_preview.play_pause(entry_a)
            assert player.current_sample_path == a and player.is_playing
            assert abs(pygame.mixer.music.get_volume() - .37) < .01
            volume.slider.setValue(24)
            assert player.current_sample_path == a and player.is_playing and not player.is_paused
            assert abs(pygame.mixer.music.get_volume() - .24) < .01
            ctx.reserve_preview.play_pause(entry_b)
            assert player.current_sample_path == b and player.is_playing
            assert abs(pygame.mixer.music.get_volume() - .24) < .01
            ctx.reserve_preview.play_pause(entry_b)
            assert player.is_paused
            volume.mute_button.click()
            assert player.playback_volume == 0.0 and player.is_paused
            assert pygame.mixer.music.get_volume() == 0.0
            volume.mute_button.click()
            assert player.playback_volume == .24 and player.is_paused
            ctx.reserve_preview.stop()
            # The Break generator uses a rotated PCM WAV in memory and can
            # rapidly replace it while playing a loop. SDL load resets volume.
            for sid, source in ((10001, a), (10002, b)):
                player.clear_audio()
                buffer = BytesIO(Path(source).read_bytes())
                player.set_up_audio_buffer(sid, source, 2.0, buffer)
                pygame.mixer.music.play(-1)
                player.is_playing = True
                assert player._memory_audio is buffer and abs(pygame.mixer.music.get_volume() - .24) < .01
            player.clear_audio()
            # Actual native Waveform editor uses the other output backend.
            # Mock only the hardware OutputStream; invoke its real callback on
            # both mono/non-loop and stereo/loop, and change gain mid-stream.
            class DummyStream:
                def __init__(self, **kwargs):
                    self.callback = kwargs["callback"]
                    self.active = False
                def start(self): self.active = True
                def stop(self): self.active = False
                def close(self): self.active = False
            ws.reserve_pane.directory_widget.sendToComposerRequested.emit([a,b])
            module = ws.modules["waveform"]
            for idx, source in enumerate((a,b)):
                assert module.open_file(source)
                editor = module._tabs.currentWidget()
                until(lambda: editor._waveform_ready(), "Waveform did not load")
                w = editor._waveform_widget
                start = 1000 + idx * 500
                source_data = w.waveform_data.copy()
                channels = 2 if w.is_stereo else 1
                w.loop_enabled = bool(idx)
                volume.slider.setValue(50)
                with patch.object(waveform_playback.sd, "OutputStream", DummyStream):
                    w.play_audio(start / w.sample_rate)
                    stream = w.stream
                    first_sample = int(w.start_sample)
                    actual = np.zeros((32, channels), dtype=np.float32)
                    stream.callback(actual, 32, None, SimpleNamespace(output_underflow=False))
                    expected = source_data[first_sample:first_sample + 32].reshape((-1, channels))
                    np.testing.assert_allclose(actual, expected * .5, atol=1e-6)
                    volume.slider.setValue(0)
                    assert w.stream is stream and stream.active
                    stream.callback(actual, 32, None, SimpleNamespace(output_underflow=False))
                    assert np.count_nonzero(actual) == 0
                    volume.slider.setValue(25)
                    first_sample = int(w.start_sample)
                    stream.callback(actual, 32, None, SimpleNamespace(output_underflow=False))
                    expected = source_data[first_sample:first_sample + 32].reshape((-1, channels))
                    np.testing.assert_allclose(actual, expected * .25, atol=1e-6)
                    np.testing.assert_array_equal(w.waveform_data, source_data)
                    w.stop_audio()
            # Every gain change is attenuation-only and never touches source bytes.
            assert all(hashlib.sha256(Path(path).read_bytes()).digest() == original_hashes[path] for path in (a,b))
            player.set_playback_volume(9)
            assert player.playback_volume == 1.0
            player.set_playback_volume(-3)
            assert player.playback_volume == 0.0
            player.set_playback_volume(float("nan"))
            assert player.playback_volume == 0.0
            volume.slider.setValue(24)
            capture = os.environ.get("SAMPLEROD_VOLUME_CAPTURE")
            if capture:
                assert win.grab().save(capture)
            volume.mute_button.click()
            assert volume.slider.value() == 0
            qs.sync()
            assert qs.value("playback/master_volume_percent", type=int) == 0
            assert qs.value("playback/master_volume_previous", type=int) == 24
            assert len(ctx.sample_store.get_cached()) == 2
        finally:
            win.close()
            QTest.qWait(350)
        assert ctx.recorder.closed
        assert not ctx.sample_store._integrity_worker.isRunning()
        assert not ctx.sample_store._scale_analysis._worker.isRunning()
        assert ctx.stem_separator._thread is None
        # A fresh app context restores the local muted state and last audible volume.
        win.deleteLater()
        QTest.qWait(100)
        fresh = context_module.AppContext()
        second = MainWindow(fresh)
        try:
            second.start()
            until(lambda: getattr(second, "_mosaic_workspace", None) is not None, "No reopened mosaic")
            volume = second._mosaic_workspace.master_volume
            assert volume.slider.value() == 0 and fresh.audio_player.playback_volume == 0.0
            volume.mute_button.click()
            assert volume.slider.value() == 24 and fresh.audio_player.playback_volume == .24
        finally:
            second.close()
            QTest.qWait(150)
        assert fresh.recorder.closed
        second.deleteLater()
        QTest.qWait(100)
        engine.dispose()
        pygame.mixer.quit()
    print("SMOKE PASSED", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--child"]:
        child()
    else:
        unittest.main()
