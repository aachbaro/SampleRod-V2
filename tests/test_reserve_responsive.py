"""Production widget smoke in a fresh subprocess with an isolated user profile."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class ReserveResponsiveRealSmoke(unittest.TestCase):
    def test_actual_reserve(self):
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
            win.start()
            until(lambda: getattr(win, "_mosaic_workspace", None) is not None, "No mosaic")
            ws = win._mosaic_workspace
            reserve = ws.reserve_pane
            explorer = reserve.directory_widget
            explorer.enable_tree_explorer()
            reserve.indexed_widget.enable_compact_index()
            nested = library / "Collection" / "Nested"
            nested.mkdir(parents=True)
            leaf = nested / ("A_very_long_sample_name_" * 4 + ".wav")
            sf.write(str(leaf), np.zeros(44100 * 2, dtype=np.float32), 44100)
            (nested / "exclude_me.txt").write_text("not audio")
            reserve.mode_tabs.setCurrentWidget(explorer)
            explorer.set_root_directory(str(library))
            until(lambda: explorer.fs_model.index(str(library / "Collection")).isValid(), "Collection not found")
            tree = explorer.tree_view
            root_index = tree.rootIndex()
            collection_index = explorer.fs_model.index(str(library / "Collection"))
            tree.expand(collection_index)
            until(lambda: explorer.fs_model.index(str(nested)).isValid(), "Nested not found")
            nested_index = explorer.fs_model.index(str(nested))
            tree.expand(nested_index)
            until(lambda: explorer.fs_model.rowCount(nested_index) >= 1, "No audio leaves")
            children = [explorer.fs_model.filePath(explorer.fs_model.index(i, 0, nested_index))
                        for i in range(explorer.fs_model.rowCount(nested_index))]
            assert any(Path(p).resolve() == leaf.resolve() for p in children), children
            assert not any(p.endswith(".txt") for p in children), children
            tree.setCurrentIndex(explorer.fs_model.index(str(leaf)))
            until(lambda: reserve.inspector.entry and Path(reserve.inspector.entry.path).resolve() == leaf.resolve(), "Leaf selection not routed")
            assert tree.rootIndex() == root_index, "Root changed on nested navigation"
            assert tree.isExpanded(collection_index) and tree.isExpanded(nested_index)
            QTest.qWait(250)
            assert reserve.inspector.entry and Path(reserve.inspector.entry.path).resolve() == leaf.resolve(), 'Selection cleared by background list refresh'
            with patch.object(reserve.inspector.actions_menu, 'exec') as menu_exec:
                reserve.inspector._show_actions_menu()
                anchor = menu_exec.call_args.args[0]
                assert reserve.inspector.more_button.screen().availableGeometry().contains(anchor)
            mime, payload = tree.drag_mime()
            assert mime.hasUrls() and Path(mime.urls()[0].toLocalFile()).resolve() == leaf.resolve()
            assert payload.items[0].path and payload.source_module == "directory"
            from frontend.labo.audio_drop import resolve_audio_drop_paths
            assert [Path(p).resolve() for p in resolve_audio_drop_paths(mime, sample_path_lookup=lambda _: None)] == [leaf.resolve()]
            # Actual keyboard routing, using the existing preview controller and dummy audio sink.
            reserve.inspector.play_button.click()
            until(lambda: ctx.reserve_preview.active_key is not None and Path(ctx.reserve_preview.active_key.path).resolve() == leaf.resolve(), "Preview not routed")
            ctx.reserve_preview.stop()
            # Exercise the actual Waveform drop handler with the explorer MIME.
            from PySide6.QtCore import QPoint, QPointF
            from PySide6.QtGui import QDragEnterEvent, QDropEvent
            module = ws.modules['waveform']
            enter = QDragEnterEvent(QPoint(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            module.dragEnterEvent(enter)
            assert enter.isAccepted()
            drop = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            module.dropEvent(drop)
            assert drop.isAccepted()
            assert Path(module.current_path()).resolve() == leaf.resolve()
            QTest.keyClick(tree, Qt.Key.Key_Return)
            until(lambda: ws.modules["waveform"].current_path() and Path(ws.modules["waveform"].current_path()).resolve() == leaf.resolve(), "Workshop route failed")
            reserve.search_input.setText("very_long")
            until(lambda: not explorer.list_widget.isHidden(), "Search does not enter rich filtered list")
            until(lambda: explorer.current_reserve_entry() is not None, "Selected leaf lost on filtering")
            reserve.search_input.clear()
            until(lambda: not explorer.tree_panel.isHidden(), "Search clear did not return to tree")
            # Exercise user entry point across discrete sidebar widths, checking
            # actual card geometry and the Index viewport/menu.
            reserve.mode_tabs.setCurrentWidget(reserve.history_widget)
            history = reserve.history_widget
            until(lambda: bool(history._card_widgets), "No history cards")
            from frontend.reserve.reserve_prefs import prefs
            prefs.set_show_key_badge(True)
            for requested in (280, 330, 360, 420, 560, 700):
                win.resize(1600, 900)
                ws.splitter.setSizes([requested, max(600, win.width() - requested - 230), 210])
                QTest.qWait(120)
                card = next(iter(history._card_widgets.values()))
                card.sample.name = "silence-b"
                card.refresh_display()
                assert card.play_button.isEnabled()
                assert card.play_button._icon_color_normal == theme.manager.p.TEXT
                QTest.qWait(50)
                short_slider_width = card.playback_slider.width()
                assert short_slider_width >= 48, (requested, card.width(), short_slider_width)
                assert history.scroll_area.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                assert history.scroll_area.horizontalScrollBar().maximum() == 0, (requested, history.scroll_area.horizontalScrollBar().maximum())
                assert history.content_widget.width() <= history.scroll_area.viewport().width() + 1
                assert card.geometry().right() <= history.content_widget.width()
                assert card.key_slot.isVisibleTo(card)
                assert card.key_slot.geometry().right() <= card.width()
                assert card.options_button.geometry().right() <= card.width()
                card.sample.name = "Very long synthetic file name " * 7
                card.refresh_display()
                QTest.qWait(50)
                assert history.scroll_area.horizontalScrollBar().maximum() == 0
                assert card.geometry().right() <= history.content_widget.width()
                assert card.key_slot.geometry().right() <= card.width()
                assert short_slider_width >= card.playback_slider.width(), (short_slider_width, card.playback_slider.width())
                assert card.name_label.toolTip() == card.sample.name
                assert card.name_label.displayText().endswith("…") or card.name_label.displayText().endswith("..."), card.name_label.displayText()
                assert card.status_slot is card.key_slot
                assert card.options_button.geometry().right() <= card.width(), (requested, card.width(), card.options_button.geometry())
                assert card.playback_slider.width() >= 48
                card.startRename()
                QTest.qWait(20)
                assert card.check_button.geometry().right() <= card.width()
                assert card.cancel_button.geometry().right() <= card.width()
                card.cancelRename()
                capture_dir = os.environ.get("SAMPLEROD_RESERVE_CAPTURE_DIR")
                if capture_dir and requested in (280, 360):
                    other = next(c for c in history._card_widgets.values() if c is not card)
                    other.sample.name = "silence-a"
                    other.refresh_display()
                    QTest.qWait(80)
                    assert reserve.grab().save(str(Path(capture_dir) / f"reserve-history-{requested}.png"))
                reserve.mode_tabs.setCurrentWidget(reserve.indexed_widget)
                QTest.qWait(100)
                indexed = reserve.indexed_widget
                name = indexed.COLUMN_INDEX["name"]
                assert indexed.table.columnWidth(name) >= 100, (requested, indexed.table.columnWidth(name))
                assert all(item.toolTip() for item in [indexed.table.item(0, name)] if item is not None)
                assert any("navigation" in action.text() for action in indexed.columns_button.menu().actions())
                detailed = next(action for action in indexed.columns_button.menu().actions() if "Toutes les colonnes" in action.text())
                detailed.setChecked(True)
                assert not indexed.table.isColumnHidden(indexed.COLUMN_INDEX["folder"])
                detailed.setChecked(False)
                print("Reserve geometry", requested, reserve.width(), card.width(), short_slider_width, card.playback_slider.width(), indexed.table.viewport().width(), indexed.table.columnWidth(name), flush=True)
                reserve.mode_tabs.setCurrentWidget(history)
                QTest.qWait(80)
            assert len(ctx.sample_store.get_cached()) == 2, "Unindexed sample accidentally added"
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
