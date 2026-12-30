"""Production widget smoke in a fresh subprocess with an isolated user profile."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class IntegratedRealSmoke(unittest.TestCase):
    def test_isolated_mainwindow(self):
        self._run_child("mosaic")

    def test_legacy_classic_starts(self):
        self._run_child("classic")

    def test_legacy_modular_starts(self):
        self._run_child("modular")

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
        if mode in ("classic", "modular"):
            try:
                win.start()
                assert win._mosaic_workspace is None
                if mode == "classic":
                    until(lambda: win.atelier_widget is not None, "Classic atelier did not load")
                    assert hasattr(win.atelier_widget, "reserve_pane") and hasattr(win.atelier_widget, "labo_panel")
                    assert win.isVisible()
                else:
                    until(lambda: win._window_manager is not None and win._workspace_window.isVisible(), "Modular workspace did not load")
                    assert win._window_manager.instances_for_type("reserve")
                assert len(ctx.sample_store.get_cached()) == 2
            finally:
                if mode == "modular":
                    win._quit_app()
                else:
                    win.close()
                QTest.qWait(250)
            assert ctx.recorder.closed
            assert not ctx.sample_store._integrity_worker.isRunning()
            assert not ctx.sample_store._scale_analysis._worker.isRunning()
            assert ctx.stem_separator._thread is None
            assert not win.record_widget.poll_timer.isActive()
            engine.dispose()
            pygame.mixer.quit()
            print("SMOKE PASSED", mode, flush=True)
            return
        try:
            win.start()
            until(lambda: getattr(win, "_mosaic_workspace", None) is not None, "No mosaic")
            ws = win._mosaic_workspace
            print("Mosaic ready", flush=True)
            assert set(keys(ws.mosaic.tree)) == {"waveform"}
            assert win.tab_widget.tabBar().isHidden()
            assert not win.tab_widget.isTabVisible(win.tab_widget.indexOf(win._screenshots_host))
            assert ws.global_controls.indexOf(win.modular_button) >= 0
            assert ws.global_controls.indexOf(win.theme_button) >= 0
            assert ws.global_controls.indexOf(ws.settings_button) >= 0
            assert win.notif_button.isHidden() or not win.notif_button.isVisible()
            assert ws.reserve_pane.mode_tabs.currentWidget() is ws.reserve_pane.history_widget
            ws.reserve_pane._rebuild_filters_menu()
            assert any("gamme sur les sons" in action.text() for action in ws.reserve_pane.filters_menu.actions())
            assert len(ctx.sample_store.get_cached()) == 2
            ws.reserve_pane.directory_widget.sendToComposerRequested.emit([a,b])
            wave_mod = ws.modules["waveform"]
            assert wave_mod._tabs.count() == 2
            assert wave_mod._tabs.cornerWidget(Qt.Corner.TopRightCorner) is None
            assert wave_mod._add_btn.parentWidget() is ws.mosaic.tiles["waveform"].contents
            from PySide6.QtWidgets import QTabBar
            close = wave_mod._tabs.tabBar().tabButton(0, QTabBar.ButtonPosition.RightSide)
            assert close._variant == "tab-close" and close.width() == 20
            editor = wave_mod._tabs.currentWidget()
            until(lambda: editor._waveform_ready(), "Waveform not loaded")
            native_wave = editor._waveform_widget
            # The user's optional live-grid toggle must keep its state and
            # native handler even when it is hidden behind the menu.
            from frontend.labo.waveform_controls_menu import append_waveform_menu
            from PySide6.QtWidgets import QMenu, QPushButton
            from types import SimpleNamespace
            check = QPushButton("Grille live")
            check.setCheckable(True)
            check.setChecked(True)
            options = QMenu()
            append_waveform_menu(options, SimpleNamespace(live_grid_button=check))
            action = options.actions()[0]
            assert action.isCheckable() and action.isChecked()
            action.trigger()
            assert not check.isChecked()
            assert native_wave.loudness_button.isHidden()
            assert native_wave.waveform_options_button.isVisible() or not native_wave.waveform_options_button.isHidden()
            assert any("LUFS" in a.text() for a in native_wave.waveform_options_menu.actions())
            if hasattr(native_wave, "live_grid_button"):
                assert native_wave.live_grid_button.isHidden()
                assert any("Grille live" in a.text() for a in native_wave.waveform_options_menu.actions())
            native_wave.add_marker(.25)
            native_wave.add_marker(.75)
            editor.create_selection_artifact()
            until(lambda: bool(ws.artifact_store.all_artifacts()), "Slice did not enter store")
            assert "artifacts" in ws.modules
            wave_mod._close_tab(1)
            assert wave_mod._tabs.count() == 1
            assert wave_mod.open_file(b)
            assert wave_mod._tabs.currentWidget() is editor
            ws.mosaic.remove("waveform")
            ws.mosaic.finish_motion()
            assert ws.open_module("waveform") is wave_mod
            assert wave_mod._tabs.currentWidget() is editor
            br = ws.open_module("break")
            assert br is not None and br.open_file(a)
            assert br._tabs.count() == 1
            break_editor = br._tabs.currentWidget()
            until(lambda: break_editor._waveform_ready(), "Break waveform not loaded")
            assert break_editor._hits_scroll.isHidden()
            until(lambda: not break_editor._empty_label.isHidden() and break_editor._empty_label.isEnabled(), "Analysis prompt did not enable: " + break_editor._empty_label.text())
            assert "Découper" in break_editor._empty_label.text()
            with patch.object(break_editor.analysis, "_run_auto_split") as automatic:
                break_editor._empty_label.click()
                automatic.assert_called_once()
            assert not break_editor._play_btn.icon().isNull()
            assert break_editor._play_btn.width() == break_editor._play_btn.height() == 28
            assert break_editor._waveform_widget.loudness_button.isHidden()
            assert any("LUFS" in a.text() for a in break_editor._waveform_widget.waveform_options_menu.actions())
            manual_wave = break_editor._waveform_widget
            # No automatic slicing prerequisite: the native manual markers
            # must immediately enable analysis, then the actual local detector
            # processes the synthetic WAV without touching real audio.
            for t in (0., .5, 1., 1.5):
                manual_wave.add_marker(t)
            assert break_editor.analyze_button.isEnabled()
            assert "Analyser" in break_editor._empty_label.text()
            # A native Qt event loop is needed for Python QThread analysis;
            # polling QTest.qWait alone can starve the worker in this harness.
            from PySide6.QtCore import QEventLoop, QTimer
            loop = QEventLoop()
            timeout = QTimer()
            timeout.setSingleShot(True)
            timeout.timeout.connect(loop.quit)
            def completed(*_args):
                loop.quit()
            ctx.drum_analysis.analysisFinished.connect(completed)
            ctx.drum_analysis.reanalysisFailed.connect(completed)
            try:
                with patch.object(ctx.drum_analysis, "reanalyze_from_markers",
                                  wraps=ctx.drum_analysis.reanalyze_from_markers) as dispatch:
                    break_editor._empty_label.click()
                    dispatch.assert_called_once()
                timeout.start(30000)
                loop.exec()
            finally:
                timeout.stop()
                ctx.drum_analysis.analysisFinished.disconnect(completed)
                ctx.drum_analysis.reanalysisFailed.disconnect(completed)
            assert break_editor._analysis_result is not None, break_editor.status_label.text()
            assert len(break_editor._hit_rows) == 4, (break_editor.status_label.text(), len(break_editor._hit_rows))
            assert [round(ds.start_s,3) for ds in break_editor._analysis_result.slices] == [0.,.5,1.,1.5]
            # Apply deterministic detection metadata to the real UI. No external
            # detector/renderer or playback is run by this visual regression.
            from backend.services.drum_analysis_service import DrumAnalysisResult, DrumSlice, DEFAULT_SPLIT_DENSITY
            hits = tuple(DrumSlice(index=i+1, start_s=i*.5, end_s=(i+1)*.5,
                                   label=label, confidence=.9, role="groove",
                                   rhythmic_position="subdivision", secondary_labels=(), layer_score=0.)
                         for i,label in enumerate(("kick", "snare", "closed_hat", "perc")))
            result = DrumAnalysisResult(source_path=a, label="break", family="drum", form="loop",
                       confidence=.8, duration_s=2., sample_rate=44100, tempo_bpm=120.,
                       pulse_score=.5, regularity=.5, onset_count=4,
                       split_density=DEFAULT_SPLIT_DENSITY, candidates=(), slices=hits)
            break_editor._apply_analysis_result(result, persist=False)
            assert not break_editor._hits_scroll.isHidden()
            assert break_editor._empty_label.isHidden()
            assert len(break_editor._hit_rows) == 4
            before = Path(a).read_bytes()
            manual_wave.remove_marker(.5)
            until(lambda: len(break_editor._hit_rows) == 3, "Marker delete left stale hits")
            edited = break_editor._analysis_result.slices
            assert [(s.start_s, s.end_s, s.label) for s in edited] == [(0.,1.,"kick"),(1.,1.5,"closed_hat"),(1.5,2.,"perc")]
            assert break_editor.generator_panel._generated_pattern is None
            for marker in list(manual_wave.markers):
                manual_wave.remove_marker(marker)
            until(lambda: not break_editor._hit_rows and break_editor._analysis_result is None,
                  "Deleting all markers did not clear the hit list")
            assert break_editor._hits_scroll.isHidden()
            assert break_editor._empty_label.isEnabled()
            assert Path(a).read_bytes() == before
            assert ctx.drum_analysis.load_cached(a) is None
            # Restore test fixture for visual screenshot and restart checks.
            break_editor._apply_analysis_result(result, persist=False)
            # Use real integrated hit rows, not a stand-alone shortcut test.
            from importlib import import_module
            keyboard = import_module("frontend.labo.break.hit_keyboard")
            letters = keyboard.keyboard_top_row()
            active_row = break_editor._hit_rows[-1]
            QTest.keyClick(active_row, Qt.Key(ord(letters[-1])))
            assert break_editor._analysis_result.slices[-1].label == "ride"
            QTest.keyClick(active_row, Qt.Key(ord(letters[1])), Qt.KeyboardModifier.ShiftModifier)
            assert break_editor._analysis_result.slices[-1].label == "perc"
            stem = ws.open_module("stems")
            assert stem is not None and not stem.service.is_available()
            assert stem.service._thread is None
            ws.bins_panel.add_bin(str(bin_dir))
            ws.bins_panel.openInReserveRequested.emit(str(bin_dir))
            until(lambda: Path(ws.reserve_pane.directory_widget.current_dir).resolve() == bin_dir.resolve(), "Bin route failed")
            ws.settings_button.click()
            until(lambda: win._preferences_dialog is not None and win.settings_panel is not None, "No settings popup")
            assert win._preferences_dialog.isVisible()
            win._preferences_dialog.close()
            assert win._preferences_dialog is None
            win.record_widget.close()
            assert not win.record_widget.isVisible()
            ws.recorder_button.click()
            assert win.record_widget.isVisible() and win.record_widget.poll_timer.isActive()
            assert ws.recorder_home.isVisible() and ws.recorder_home.height() == 80
            assert ws.recorder_button.icon().cacheKey() != win.modular_button.icon().cacheKey()
            assert "Rappeler" in ws.recorder_button.toolTip()
            assert win.record_widget.parent() is None and win.record_widget.isWindow()
            assert win.record_widget.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
            for width, height in ((840,560),(1024,680),(1280,720),(1440,820),(1920,1080)):
                win.showNormal()
                win.resize(width, height)
                ws.mosaic.finish_motion()
                QTest.qWait(150)
                sizes = ws.splitter.sizes()
                assert all(n > 0 for n in sizes), sizes
                assert win.width() <= width, (width, win.width())
                assert ws.mosaic_scroll.viewport().width() > 0
                from PySide6.QtWidgets import QWidget, QFrame
                toolbar = break_editor.findChild(QWidget, "BreakToolbar")
                assert toolbar.height() <= 38, toolbar.height()
                assert all(sep.height() <= 16 for sep in toolbar.findChildren(QFrame, "BreakToolbarSep"))
                # Any horizontal overflow is handled by the enclosing module
                # scroll area, never clipping the row's icon targets together.
                controls_break = [break_editor._play_btn, break_editor._pause_btn,
                                  break_editor._stop_btn, break_editor._loop_btn,
                                  break_editor.split_button, break_editor.analyze_button,
                                  break_editor._fill_btn, break_editor._undo_btn]
                assert all(not x.geometry().intersects(y.geometry()) for i,x in enumerate(controls_break) for y in controls_break[i+1:])
                assert ws.global_controls.geometry().width() >= 128
                controls = [win.modular_button, win.theme_button, ws.recorder_button, ws.settings_button]
                assert all(button.isVisible() for button in controls)
                assert all(not a.geometry().intersects(b.geometry()) for i,a in enumerate(controls) for b in controls[i+1:])
                home_bounds = QRect(ws.recorder_home.mapToGlobal(QPoint()), ws.recorder_home.size())
                screen = QGuiApplication.screenAt(home_bounds.center()) or win.screen()
                expected = win.record_widget._home_position(home_bounds, win.record_widget.frameGeometry().size(),
                                                           screen.availableGeometry())
                bins_card = ws.findChild(QWidget, "MosaicBins")
                original_bins_geometry = bins_card.geometry()
                win.record_widget.move(10,10)
                ws.recorder_button.click()
                QTest.qWait(20)
                assert win.record_widget.pos() == expected
                assert screen.availableGeometry().contains(win.record_widget.frameGeometry())
                assert bins_card.geometry() == original_bins_geometry
                assert ws.recorder_home.height() == 80 and ws.recorder_home.width() >= 155
                print("geometry", width, height, sizes, flush=True)
            win.resize(1440, 820)
            for reserve_width in (280, 360, 480, 600):
                ws.splitter.setSizes([reserve_width, 1440 - reserve_width - 190, 180])
                for mode_index in range(ws.reserve_pane.mode_tabs.count()):
                    ws.reserve_pane.mode_tabs.setCurrentIndex(mode_index)
                    QTest.qWait(120)
                    pane = ws.reserve_pane
                    assert pane.search_input.isVisible() and pane.filters_menu_btn.isVisible()
                    assert not pane.search_input.geometry().intersects(pane.filters_menu_btn.geometry())
                    assert pane.filters_menu_btn.geometry().right() <= pane.filters_row.width()
                    assert pane.mode_tabs.currentWidget().width() > 0
                    print("reserve geometry", reserve_width, mode_index, pane.width(), flush=True)
            ws.splitter.setSizes([360,870,180])
            ws.reserve_pane.mode_tabs.setCurrentWidget(ws.reserve_pane.history_widget)
            QTest.qWait(120)
            capture = os.environ.get("SAMPLEROD_REAL_SMOKE_CAPTURE")
            if capture:
                assert win.grab().save(capture), capture
                assert break_editor.grab().save(str(Path(capture).with_name(Path(capture).stem + "-break.png")))
            from frontend.styles import theme
            initial_theme = theme.manager.name
            win.theme_button.click()
            QTest.qWait(120)
            assert theme.manager.name != initial_theme
            assert theme.manager.p.BG in ("#232428", "#ffffff")
            if capture:
                dark_capture = str(Path(capture).with_name(Path(capture).stem + "-alternate.png"))
                assert win.grab().save(dark_capture), dark_capture
            win.theme_button.click()
            QTest.qWait(120)
            assert theme.manager.name == initial_theme
            ws.persist_session()
        finally:
            win.close()
            QTest.qWait(350)
        assert ctx.recorder.closed
        assert not ctx.sample_store._integrity_worker.isRunning()
        assert not ctx.sample_store._scale_analysis._worker.isRunning()
        assert ctx.stem_separator._thread is None
        assert not win.record_widget.poll_timer.isActive()
        for thread in win.findChildren(QThread):
            assert not thread.isRunning(), f"Running Qt child {thread}"
        assert not [t for t in threading.enumerate() if t not in baseline and t.is_alive() and not t.daemon]
        # A fresh service set/window must restore the real module documents
        # from the saved isolated profile, not just keep the old widgets alive.
        win.deleteLater()
        QTest.qWait(100)
        fresh = context_module.AppContext()
        second = MainWindow(fresh)
        try:
            second.start()
            until(lambda: getattr(second, "_mosaic_workspace", None) is not None, "No restored mosaic")
            restored = second._mosaic_workspace
            assert restored.modules["waveform"]._tabs.count() == 2
            assert restored.modules["break"]._tabs.count() == 1
            assert restored.modules["waveform"] is not wave_mod
            assert restored.modules["waveform"]._tabs.currentWidget() is not editor
            until(lambda: restored.modules["waveform"]._tabs.currentWidget()._waveform_ready(), "Restore did not load")
            assert len(fresh.sample_store.get_cached()) == 2
        finally:
            second.close()
            QTest.qWait(150)
        assert fresh.recorder.closed
        assert not fresh.sample_store._scale_analysis._worker.isRunning()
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
