"""Check real integrated generator field text against final edit rectangles."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]

class GeneratorInputGeometry(unittest.TestCase):
    def test_scaled_native_fields(self):
        for scale in ("1", "1.5"):
            with self.subTest(scale=scale), tempfile.TemporaryDirectory(prefix="samplerod-inputs-") as temp:
                env = dict(os.environ, PYTHONPATH=str(REPO), QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale,
                           APPDATA=temp, LOCALAPPDATA=temp, HOME=temp, USERPROFILE=temp, TEMP=temp, TMP=temp)
                result = subprocess.run([sys.executable, __file__, "--child"], cwd=temp, env=env,
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("Geometry passed", result.stdout)

def child():
    import importlib
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings, QPoint
    import PySide6.QtCore as QtCore
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication, QScrollArea, QWidget, QVBoxLayout, QComboBox, QSpinBox, QDoubleSpinBox, QStyle, QStyleOptionComboBox, QStyleOptionSpinBox
    from PySide6.QtTest import QTest
    root=Path.cwd()
    assert root.name.startswith("samplerod-inputs-")
    class IsolatedSettings(QSettings):
        def __init__(self,*args,**kwargs): super().__init__(str(root/"profile.ini"), QSettings.Format.IniFormat)
    QtCore.QSettings=IsolatedSettings
    app=QApplication([]); app.setProperty("samplerod_integrated_da",True)
    from frontend.styles import theme
    app.setFont(QFont(theme.integrated_font_family(),10)); theme.manager.set_theme("light"); theme.manager.apply()
    from backend.services.drum_analysis_service import DrumAnalysisService
    class Player:
        current_sample_path=""; is_playing=False; is_paused=False; current_sample_id=None
    ctx=SimpleNamespace(audio_player=Player()); service=DrumAnalysisService(ctx); ctx.drum_analysis=service
    bw=importlib.import_module("frontend.labo.break.break_widget").BreakWidget(ctx)
    bw._on_tab_clicked(2); panel=bw.generator_panel
    host=QWidget(); layout=QVBoxLayout(host); scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(bw); layout.addWidget(scroll)
    host.show(); QTest.qWait(20)
    try:
        for width in (360, 640, 900, 1200, 1500):
            host.resize(width,680); QTest.qWait(40)
            for i in range(panel.tab_widget.count()):
                panel.tab_widget.setCurrentIndex(i); QTest.qWait(30)
                for c in panel.findChildren(QComboBox):
                    if not c.isVisible() or c.objectName()!="BreakGeneratorCombo": continue
                    for j in range(c.count()):
                        c.setCurrentIndex(j)
                        opt=QStyleOptionComboBox(); c.initStyleOption(opt)
                        edit=c.style().subControlRect(QStyle.ComplexControl.CC_ComboBox,opt,QStyle.SubControl.SC_ComboBoxEditField,c)
                        assert edit.width()>=c.fontMetrics().horizontalAdvance(c.currentText())+4,(width,c.currentText(),edit.width(),c.width())
                    assert c.mapTo(panel,QPoint(c.width(),0)).x()<=panel.width()
                for c in [*panel.findChildren(QSpinBox),*panel.findChildren(QDoubleSpinBox)]:
                    if not c.isVisible() or c.objectName()!="BreakGeneratorSpin": continue
                    for value in (c.minimum(), c.maximum()):
                        c.setValue(value); line=c.lineEdit()
                        opt=QStyleOptionSpinBox(); c.initStyleOption(opt)
                        edit=c.style().subControlRect(QStyle.ComplexControl.CC_SpinBox,opt,QStyle.SubControl.SC_SpinBoxEditField,c)
                        assert edit.width()>=line.fontMetrics().horizontalAdvance(line.text())+4,(width,line.text(),edit.width(),c.width())
                    assert c.mapTo(panel,QPoint(c.width(),0)).x()<=panel.width()
            assert panel.minimumSizeHint().width() < 332
            assert panel.width()<=host.width(), (panel.width(),host.width())
            if width >= 640: assert scroll.horizontalScrollBar().maximum()==0

        # Responsive groups preserve the same page objects, control values,
        # selected compact tab and ownership while moving only grid positions.
        groups=panel.tab_widget
        pages=[groups.widget(i) for i in range(groups.count())]
        parents=[page.parentWidget() for page in pages]
        groups.setCurrentIndex(3)
        panel.sequence_max_len_spin.setValue(7)
        for width, columns in ((360,1),(640,1),(900,2),(1200,3),(1500,3),(640,1)):
            host.resize(width,680); QTest.qWait(80)
            assert groups._columns==columns, (width,groups.width(),groups._columns)
            assert groups.currentIndex()==3
            assert groups.tabBar().isVisible()==(columns==1)
            assert [page.isVisible() for page in pages]==([False,False,False,True,False] if columns==1 else [True]*5)
            assert all(groups.widget(i) is page and page.parentWidget() is parents[i] for i,page in enumerate(pages))
            assert panel.sequence_max_len_spin.value()==7
        panel.tail_mode_combo.setCurrentIndex(max(range(panel.tail_mode_combo.count()),key=lambda i:len(panel.tail_mode_combo.itemText(i))))
        panel.sequence_max_len_spin.setValue(8); panel.bars_spin.setValue(4); panel.target_bpm_spin.setValue(300)
        panel.tab_widget.setCurrentIndex(3)
        capture=os.environ.get("SAMPLEROD_INPUT_CAPTURE")
        if capture:
            for width in (360, 640, 900, 1200, 1500):
                host.resize(width,1000 if width>=900 else 680); QTest.qWait(80)
                host.grab().save(f"{capture}-{os.environ['QT_SCALE_FACTOR']}-{width}.png")
        print("Geometry passed")
    finally:
        service.shutdown(); panel._preview_refresh_timer.stop(); host.close()

if __name__=="__main__":
    if "--child" in sys.argv: child()
    else: unittest.main()
