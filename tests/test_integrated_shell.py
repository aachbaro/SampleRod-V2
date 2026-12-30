"""Integrated shell mode selection and real-settings ownership, with no audio services."""
from __future__ import annotations

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabWidget, QVBoxLayout, QWidget

from frontend.workspace.workspace_mode import MODE_KEY, MODE_ENV, remember_mode, startup_mode
from frontend.ui.lazy_widget import LazyWidgetHost
from frontend.settings_gui.preferences_dialog import PreferencesDialog


class FakeSettings(QWidget):
    def __init__(self):
        super().__init__()
        self.tabs = QTabWidget(self)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        for label in ("Bibliothèques", "Audio", "Interface", "Services"):
            self.tabs.addTab(QWidget(), label)


class FakeMosaic(QWidget):
    settingsRequested = Signal()
    recorderRequested = Signal()

    def __init__(self, directory_service, context):
        super().__init__()
        self.context = context
        self.suspend = Mock()
        self.resume = Mock()
        self.shutdown = Mock()


class FakeRecord(QWidget):
    newSampleRecorded = Signal(str)

    def __init__(self, context):
        super().__init__()
        self.recall_to_screen = Mock()


class FakeNotifications(QObject):
    notificationAdded = Signal()
    def __init__(self):
        super().__init__()
        self.notify = Mock()


class FakeTray(QWidget):
    def __init__(self, service, parent):
        super().__init__(parent)
        self.shutdown = Mock()


class IntegratedShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = QSettings(str(Path(self.temp.name) / "settings.ini"), QSettings.Format.IniFormat)
        self.settings.clear()

    def test_mode_defaults_override_and_legacy_preservation(self):
        self.settings.setValue("modular_ui_mode", "modular")
        self.settings.setValue("modular_session_v1", '{"instances":[1]}')
        self.assertEqual(startup_mode(self.settings, {}), "mosaic")
        remember_mode(self.settings, "classic")
        self.assertEqual(startup_mode(self.settings, {}), "classic")
        self.assertEqual(startup_mode(self.settings, {MODE_ENV: "modular"}), "modular")
        self.assertEqual(self.settings.value(MODE_KEY), "classic")
        self.assertEqual(self.settings.value("modular_session_v1"), '{"instances":[1]}')
        with self.assertRaises(ValueError):
            remember_mode(self.settings, "unknown")

    def test_integrated_icon_button_vector_states(self):
        from frontend.ui import IconButton
        old = self.app.property("samplerod_integrated_da")
        self.addCleanup(lambda: self.app.setProperty("samplerod_integrated_da", old))
        self.app.setProperty("samplerod_integrated_da", True)
        b = IconButton("repeat", size="s")
        b.setCheckable(True)
        self.assertEqual(b.width(), b.height())
        self.assertIsNotNone(b._integrated_colors()[1])
        b.show()
        self.app.processEvents()
        b.setChecked(True)
        self.assertIsNone(b._integrated_colors()[1])
        self.assertEqual(b._integrated_colors()[2], "#ffffff")
        self.assertFalse(b.grab().isNull())
        b.set_variant("primary")
        self.assertIn(b._integrated_colors()[0], ("#f8d96e", "#efc940"))
        self.assertEqual(b._icon_color(), "#111111")
        self.app.setProperty("samplerod_integrated_da", False)
        self.assertFalse(b._integrated_da())
        b.close()
        b.deleteLater()
        self.app.processEvents()

    def test_preferences_borrows_one_settings_panel(self):
        made = []
        def factory():
            panel = FakeSettings()
            made.append(panel)
            return panel
        owner = QTabWidget()
        host = LazyWidgetHost(factory, "Loading")
        owner.addTab(host, "Paramètres")
        owner.removeTab(0)
        dialog = PreferencesDialog(host, owner)
        dialog.show()
        QTest.qWait(120)
        self.assertEqual(len(made), 1)
        self.assertIs(host.loaded_widget, made[0])
        self.assertFalse(made[0].tabs.tabBar().isVisible())
        dialog._buttons[1].click()
        self.assertEqual(made[0].tabs.currentIndex(), 1)
        self.assertIs(dialog.release_host(), host)
        owner.addTab(host, "Paramètres")
        dialog.close()
        self.assertIs(host.loaded_widget, made[0])
        self.assertFalse(made[0].tabs.tabBar().isHidden())
        dialog.deleteLater()
        owner.close()
        owner.deleteLater()
        self.app.processEvents()

    def test_main_window_gear_uses_same_settings_and_delays_mode_switch(self):
        # Exercise the actual MainWindow without constructing hardware,
        # recording, notifications transport, database or real library.
        import frontend.main_window as mw
        context = types.SimpleNamespace(settings=object(), sample_store=types.SimpleNamespace(load_all=Mock()),
                                        notifications=FakeNotifications(), shutdown=Mock())
        module = types.ModuleType("frontend.workspace.mosaic_workspace")
        module.MosaicWorkspace = FakeMosaic
        make_settings = Mock(side_effect=FakeSettings)
        def create_settings(window):
            window.settings_panel = make_settings()
            return window.settings_panel
        mgr = Mock()
        with patch.dict(sys.modules, {"frontend.workspace.mosaic_workspace":module}), \
             patch.object(mw,"QSettings",side_effect=lambda *a,**k:self.settings), \
             patch.object(mw,"DirectoryService",return_value=object()), \
             patch.object(mw,"ActivityService",return_value=types.SimpleNamespace(shutdown=Mock())), \
             patch.object(mw,"ActivityTrayWidget",FakeTray), \
             patch.object(mw,"RecordWidgetWindow",FakeRecord), \
             patch.object(mw,"NotificationManager",return_value=mgr), \
             patch.object(mw,"NotificationCenter",QWidget), \
             patch.object(mw,"ensure_lab_artifact_store",return_value=object()), \
             patch.object(mw.MainWindow,"_create_settings_widget",create_settings), \
             patch.object(mw.MainWindow,"_create_screenshot_widget",lambda _:QWidget()), \
             patch.dict(os.environ,{MODE_ENV:"mosaic"}):
            w = mw.MainWindow(context)
            w.start()
            QTest.qWait(140)
            self.assertIsInstance(w.atelier_widget, FakeMosaic)
            self.assertFalse(w.tab_widget.isTabVisible(w._settings_tab_index))
            self.assertFalse(w.tab_widget.isTabVisible(w.tab_widget.indexOf(w._screenshots_host)))
            self.assertTrue(w.tab_widget.tabBar().isHidden())
            w.atelier_widget.recorderRequested.emit()
            w.record_widget.recall_to_screen.assert_called_once_with(w)
            w.atelier_widget.settingsRequested.emit()
            QTest.qWait(140)
            self.assertIsNotNone(w._preferences_dialog)
            self.assertEqual(make_settings.call_count, 1)
            w._preferences_dialog._buttons[2].click()
            self.assertEqual(w.settings_panel.tabs.currentIndex(), 2)
            w._preferences_dialog.close()
            self.assertIsNone(w._preferences_dialog)
            self.assertFalse(w.tab_widget.isTabVisible(w._settings_tab_index))
            w._show_preferences()
            QTest.qWait(60)
            self.assertEqual(make_settings.call_count, 1)
            w._preferences_dialog.close()
            w.tab_widget.setCurrentWidget(w._screenshots_host)
            w.atelier_widget.suspend.assert_called()
            w.tab_widget.setCurrentWidget(w._atelier_host)
            w.atelier_widget.resume.assert_called()
            w._choose_workspace_mode("classic")
            self.assertEqual(self.settings.value(MODE_KEY), "classic")
            self.assertIsInstance(w.atelier_widget, FakeMosaic)
            w.close()
            w.atelier_widget.shutdown.assert_called_once()
            context.shutdown.assert_called_once()
            w.record_widget.close()
            w.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
