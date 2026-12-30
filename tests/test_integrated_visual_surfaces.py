"""Visual contracts for the integrated Qt skin (isolated process and QSettings)."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class IntegratedVisualSurfaces(unittest.TestCase):
    def test_scaled_menu_and_rounded_surfaces(self):
        for scale in ("1", "1.5"):
            with self.subTest(scale=scale), tempfile.TemporaryDirectory(prefix="samplerod-visual-test-") as temp:
                env = dict(os.environ, PYTHONPATH=str(REPO), QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale,
                           APPDATA=temp, LOCALAPPDATA=temp, HOME=temp, USERPROFILE=temp,
                           TEMP=temp, TMP=temp, SAMPLEROD_VISUAL_TEST_ROOT=temp)
                result = subprocess.run([sys.executable, __file__, "--child"], cwd=temp, env=env,
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("Visual contracts passed", result.stdout)


def child():
    root = Path(os.environ["SAMPLEROD_VISUAL_TEST_ROOT"]).resolve()
    assert root == Path.cwd() and root.name.startswith("samplerod-visual-test-")
    from PySide6.QtCore import QSettings, Qt, QPoint
    import PySide6.QtCore as QtCore
    from PySide6.QtGui import QColor, QFont, QFontInfo
    from PySide6.QtWidgets import QApplication, QMenu, QWidget, QVBoxLayout
    from PySide6.QtTest import QTest
    class IsolatedSettings(QSettings):
        def __init__(self, *args, **kwargs):
            super().__init__(str(root / "profile.ini"), QSettings.Format.IniFormat)
    QtCore.QSettings = IsolatedSettings
    app = QApplication([])
    app.setProperty("samplerod_integrated_da", True)
    from frontend.styles import theme
    from frontend.ui.rounded_surfaces import RoundedFrame, RoundedPushButton
    family = theme.integrated_font_family()
    app.setFont(QFont(family, 10))
    assert QFontInfo(app.font()).family() == family
    app.setQuitOnLastWindowClosed(False)
    root_widget = QWidget(); root_widget.resize(320,220)
    root_widget.setStyleSheet("QWidget { background: transparent; }")
    layout = QVBoxLayout(root_widget)
    frame = RoundedFrame(); frame.setFixedSize(220,100); layout.addWidget(frame)
    button = RoundedPushButton("Annees / samples"); button.setFixedSize(150,30); layout.addWidget(button)
    parent_menu = QMenu(root_widget)
    parent_menu.addAction("Filtrer les fichiers")
    submenu = parent_menu.addMenu("Statut")
    target = submenu.addAction("Tous les statuts")
    fired = []; target.triggered.connect(lambda: fired.append(True))
    theme.manager.refresh_palette(); theme.manager.apply(); root_widget.show()
    for name in ("light", "dark"):
        theme.manager.set_theme(name)
        parent_menu.popup(root_widget.mapToGlobal(QPoint(12, 12)))
        QTest.qWait(50)
        assert parent_menu.isVisible()
        assert not parent_menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        image = parent_menu.grab().toImage()
        # Interior under the action margin must be a solid readable backdrop.
        pos_x = image.width() - 3; pos_y = image.height() // 2
        assert image.pixelColor(pos_x,pos_y).alpha() == 255
        assert "integrated-menu-surface" in parent_menu.styleSheet()
        assert theme.manager.p.BG_CARD in parent_menu.styleSheet()
        parent_menu.hide()
        submenu.popup(root_widget.mapToGlobal(QPoint(12, 12)))
        QTest.qWait(25)
        submenu.setActiveAction(target)
        QTest.keyClick(submenu, Qt.Key.Key_Return)
        assert len(fired) == (1 if name == "light" else 2)
        submenu.hide()
        # Border AA: at a curved corner there must be intermediate RGB shades
        # between the stroke and fill at both stated scale factors.
        frame_image = frame.grab().toImage()
        colors = {frame_image.pixelColor(x,y).name() for x in range(min(frame_image.width(),24))
                  for y in range(min(frame_image.height(),24))}
        assert len(colors) >= 4, colors
        assert button.text() == "Annees / samples"
    root_widget.close()
    print("Visual contracts passed")


if __name__ == "__main__":
    if "--child" in sys.argv:
        child()
    else:
        unittest.main()