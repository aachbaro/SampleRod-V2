"""Integrated bin pills preserve routing at narrow and wide column sizes."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class BinPills(unittest.TestCase):
    def test_isolated_native_pills(self):
        with tempfile.TemporaryDirectory(prefix="samplerod-bin-visual-") as temp:
            env = dict(os.environ, PYTHONPATH=str(REPO), QT_QPA_PLATFORM="offscreen", APPDATA=temp,
                       LOCALAPPDATA=temp, HOME=temp, USERPROFILE=temp, TEMP=temp, TMP=temp, BIN_VISUAL_ROOT=temp)
            result = subprocess.run([sys.executable, __file__, "--child"], cwd=temp, env=env,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Pill contracts passed", result.stdout)


def child():
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings, QPoint, QMimeData, QUrl, Qt
    import PySide6.QtCore as QtCore
    from PySide6.QtGui import QFont, QDragEnterEvent, QDropEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
    root = Path(os.environ["BIN_VISUAL_ROOT"]); assert root == Path.cwd() and root.name.startswith("samplerod-bin-visual-")
    class IsolatedSettings(QSettings):
        def __init__(self,*args,**kwargs): super().__init__(str(root / "profile.ini"), QSettings.Format.IniFormat)
    QtCore.QSettings = IsolatedSettings
    app = QApplication([]); app.setProperty("samplerod_integrated_da", True)
    from frontend.styles import theme
    from frontend.labo.bins_panel import LaboBinsPanel, BinChip, LaboBin
    family = theme.integrated_font_family(); app.setFont(QFont(family,10)); theme.manager.refresh_palette(); theme.manager.set_theme("light"); theme.manager.apply()
    ctx = SimpleNamespace(sample_store=SimpleNamespace(get_cached=lambda: []))
    host = QWidget(); host.setObjectName("BinFixture"); host.setStyleSheet("QWidget#BinFixture { background: white; }"); layout = QVBoxLayout(host)
    panel = LaboBinsPanel(ctx, IsolatedSettings()); layout.addWidget(panel)
    names = ("Voix", "Drums", "Ensembles", "Autres", "Production", "Nom de dossier extrêmement long à conserver")
    for i,name in enumerate(names):
        dest = root / str(i); dest.mkdir(); panel._bins.append(LaboBin(str(i),name,str(dest)))
    panel._rebuild(); host.resize(200,510); host.show(); QTest.qWait(70)
    chips = list(panel._chip_widgets.values())
    for width in (160,200,260):
        host.resize(width,510); QTest.qWait(50)
        assert len(chips) == 6
        for i, chip in enumerate(chips):
            assert chip.height() == 31
            assert chip.width() >= 80
            assert chip.width() <= panel.scroll.viewport().width()
            assert not chip.folder_icon.pixmap().isNull()
            assert chip.name_label.alignment() & Qt.AlignmentFlag.AlignLeft
            assert not chip.name_label.wordWrap()
            assert names[i] in chip.toolTip()
            if i: assert chip.y() > chips[i-1].y()
        assert panel.scroll.horizontalScrollBar().maximum() == 0
        assert chips[-1].name_label.text() != names[-1]
    opened=[]; panel.openInReserveRequested.connect(opened.append)
    QTest.mouseDClick(chips[0],Qt.MouseButton.LeftButton, pos=QPoint(15,15))
    assert opened == [str(root / "0")]
    # Drag is dispatched by the existing BinChip signal; no live move.
    delivered=[]; chip=chips[1]
    chip.moveHereRequested.disconnect(); chip.moveHereRequested.connect(lambda bin_id,_mime: delivered.append(bin_id))
    mime=QMimeData(); mime.setUrls([QUrl.fromLocalFile(str(root / "synthetic.wav"))])
    drag=QDragEnterEvent(QPoint(10,10),Qt.DropAction.MoveAction,mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    chip.dragEnterEvent(drag); assert drag.isAccepted() and chip._drop_active
    drop=QDropEvent(QPoint(10,10),Qt.DropAction.MoveAction,mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    chip.dropEvent(drop); assert drop.isAccepted() and not chip._drop_active and delivered == ["1"]
    host.resize(200,510); QTest.qWait(40)
    capture=os.environ.get("SAMPLEROD_BIN_VISUAL_CAPTURE")
    if capture:
        host.grab().save(capture)
        theme.manager.set_theme("dark"); host.setStyleSheet("QWidget#BinFixture { background: #232428; }"); QTest.qWait(40)
        host.grab().save(str(Path(capture).with_name(Path(capture).stem+"-dark.png")))
    # Classic construction remains the original fixed 128x52 chip.
    app.setProperty("samplerod_integrated_da", False)
    classic=BinChip(LaboBin("legacy","Classic",str(root)))
    assert classic.width()==128 and classic.height()==52
    host.close(); classic.close(); print("Pill contracts passed")


if __name__ == "__main__":
    if "--child" in sys.argv: child()
    else: unittest.main()