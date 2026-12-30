"""Test real Qt popups and spin controls in independent, high-DPI processes."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class IntegratedInputStyleTests(unittest.TestCase):
    def test_native_controls_light_dark_at_1x_and_1_5x(self):
        for theme in ("light", "dark"):
            for scale in ("1", "1.5"):
                with self.subTest(theme=theme, scale=scale), tempfile.TemporaryDirectory(prefix="samplerod-inputs-") as root:
                    env = dict(os.environ, PYTHONPATH=str(REPO), QT_QPA_PLATFORM="offscreen",
                               QT_SCALE_FACTOR=scale, APPDATA=root, LOCALAPPDATA=root, HOME=root,
                               USERPROFILE=root, TEMP=root, TMP=root, INPUT_TEST_ROOT=root,
                               INPUT_TEST_THEME=theme, INPUT_TEST_SCALE=scale)
                    result = subprocess.run([sys.executable, "-u", __file__, "--child"],
                                            cwd=root, env=env, capture_output=True,
                                            text=True, encoding="utf-8", errors="replace", timeout=45)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("INPUT CONTROLS PASSED", result.stdout)
                    self.assertNotIn("Traceback", result.stderr)


def child():
    root = Path(os.environ["INPUT_TEST_ROOT"]).resolve()
    assert root == Path.cwd() and root.name.startswith("samplerod-inputs-")
    from PySide6.QtCore import QSettings, Qt, QPoint, QPointF
    from PySide6.QtGui import QWheelEvent, QColor, QFont
    from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QComboBox, QSpinBox, QDoubleSpinBox, QStyle, QStyleOptionSpinBox
    from PySide6.QtTest import QTest
    import PySide6.QtCore as QtCore

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    for scope in (QSettings.Scope.UserScope, QSettings.Scope.SystemScope):
        QSettings.setPath(QSettings.Format.IniFormat, scope, str(root))
    class IsolatedSettings(QSettings):
        def __init__(self, *args, **kwargs):
            if len(args) == 2 and all(isinstance(a, str) for a in args):
                super().__init__(QSettings.Format.IniFormat, QSettings.Scope.UserScope, *args, **kwargs)
            else:
                super().__init__(*args, **kwargs)
            assert Path(self.fileName()).resolve().is_relative_to(root)
    QtCore.QSettings = IsolatedSettings
    qs = IsolatedSettings("SampleRod", "Main")
    qs.setValue("ui/theme", os.environ["INPUT_TEST_THEME"])
    from frontend.styles import theme
    app = QApplication([])
    app.setProperty("samplerod_integrated_da", True)
    theme.manager.refresh_palette()
    theme.manager.apply()
    app.setFont(QFont(theme.integrated_font_family(), 10))
    panel = QWidget()
    panel.setObjectName("TestPanel")
    panel.setStyleSheet("QWidget#TestPanel {background: " + theme.manager.p.BG + ";} QComboBox#LegacyCombo, QSpinBox#LegacySpin {background:#888888;border-radius:2px;}")
    layout = QVBoxLayout(panel)
    combo = QComboBox()
    combo.setObjectName("LegacyCombo")
    combo.setFixedWidth(180)
    combo.addItems(["Short", "A much longer item name that would normally make the popup enormous" * 2, "Third"])
    # A local rule must also lose to the integrated suffix and return on mode change.
    legacy_qss = "QComboBox {background: #ff0000;}"
    combo.setStyleSheet(legacy_qss)
    layout.addWidget(combo)
    spin = QSpinBox()
    spin.setObjectName("LegacySpin")
    spin.setRange(1, 16)
    spin.setValue(4)
    spin.setFixedWidth(100)
    layout.addWidget(spin)
    decimal = QDoubleSpinBox()
    decimal.setRange(30, 240)
    decimal.setValue(120)
    decimal.setSingleStep(.5)
    decimal.setFixedWidth(115)
    layout.addWidget(decimal)
    panel.resize(260, 145)
    panel.show()
    QTest.qWait(50)
    for control in (combo, spin, decimal):
        assert "samplerod-integrated-input" in control.styleSheet(), control.styleSheet()
    assert abs(panel.devicePixelRatioF() - float(os.environ["INPUT_TEST_SCALE"])) < .11
    capture_dir = os.environ.get("SAMPLEROD_INPUT_CAPTURE_DIR")
    tag = f"{theme.manager.name}-{os.environ['INPUT_TEST_SCALE']}"
    if capture_dir:
        assert panel.grab().save(str(Path(capture_dir) / f"samplerod-inputs-{tag}.png"))
    combo.showPopup()
    QTest.qWait(80)
    view = combo.view()
    popup = view.window()
    assert popup.isVisible()
    assert abs(popup.width() - combo.width()) <= 2, (popup.geometry(), combo.geometry())
    assert not popup.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert popup.palette().window().color() == QColor(theme.manager.p.BG_CARD)
    assert view.palette().base().color() == QColor(theme.manager.p.BG_CARD)
    assert view.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert view.textElideMode() == Qt.TextElideMode.ElideRight
    assert view.visualRect(combo.model().index(0, 0)).height() >= 20
    assert view.viewport().rect().contains(view.visualRect(combo.model().index(2, 0)).center()), (view.viewport().rect(), view.visualRect(combo.model().index(2, 0)))
    if capture_dir:
        assert popup.grab().save(str(Path(capture_dir) / f"samplerod-popup-{tag}.png"))
    target = view.visualRect(combo.model().index(1, 0)).intersected(view.viewport().rect()).center()
    QTest.mouseMove(view.viewport(), target)
    QTest.qWait(120)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=target)
    QTest.qWait(20)
    assert combo.currentIndex() == 1, (combo.currentIndex(), popup.isVisible(), view.currentIndex().row(), view.indexAt(target).row(), target, popup.geometry(), view.geometry())
    assert not popup.isVisible()
    # Resize the anchor and reopen; the old width constraint must be released.
    combo.setFixedWidth(125)
    combo.showPopup()
    QTest.qWait(60)
    assert abs(view.window().width() - combo.width()) <= 2
    combo.hidePopup()

    for widget, initial, step in ((spin, 4, 1), (decimal, 120, .5)):
        opt = QStyleOptionSpinBox()
        widget.initStyleOption(opt)
        style = widget.style()
        cc = QStyle.ComplexControl.CC_SpinBox
        up = style.subControlRect(cc, opt, QStyle.SubControl.SC_SpinBoxUp, widget)
        down = style.subControlRect(cc, opt, QStyle.SubControl.SC_SpinBoxDown, widget)
        assert up.isValid() and down.isValid() and not up.intersects(down), (up, down)
        assert widget.rect().contains(up) and widget.rect().contains(down)
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=up.center())
        assert widget.value() == initial + step, (widget.value(), up)
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=down.center())
        assert widget.value() == initial
        widget.setFocus()
        QTest.keyClick(widget, Qt.Key.Key_Up)
        assert widget.value() == initial + step
        QTest.keyClick(widget, Qt.Key.Key_Down)
        assert widget.value() == initial
        wheel = QWheelEvent(QPointF(widget.rect().center()),
                            QPointF(widget.mapToGlobal(widget.rect().center())), QPoint(), QPoint(0, 120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(widget, wheel)
        assert widget.value() == initial + step
        editor = widget.lineEdit()
        editor.selectAll()
        QTest.keyClicks(editor, "8" if widget is spin else "140")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        assert widget.value() == (8 if widget is spin else 140)
    app.setProperty("samplerod_integrated_da", False)
    theme.manager.refresh_palette()
    theme.manager.apply()
    QTest.qWait(40)
    assert combo.styleSheet() == legacy_qss
    assert "samplerod-integrated-input" not in spin.styleSheet()
    assert spin.value() == 8 and decimal.value() == 140
    panel.close()
    print("INPUT CONTROLS PASSED", tag, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--child"]:
        child()
    else:
        unittest.main()
