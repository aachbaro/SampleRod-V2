"""Integrated waveform title is prominent without forcing a module wider."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class WaveformTitleVisual(unittest.TestCase):
    def test_title_at_compact_and_wide_width(self):
        with tempfile.TemporaryDirectory(prefix="samplerod-title-visual-") as temp:
            env = dict(os.environ, PYTHONPATH=str(REPO), QT_QPA_PLATFORM="offscreen", APPDATA=temp,
                       LOCALAPPDATA=temp, HOME=temp, USERPROFILE=temp,TEMP=temp,TMP=temp,TITLE_TEST_ROOT=temp)
            result=subprocess.run([sys.executable,__file__,"--child"],cwd=temp,env=env,capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)


def child():
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings, QObject, Signal
    import PySide6.QtCore as QtCore
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication, QLabel
    from PySide6.QtTest import QTest
    root=Path(os.environ["TITLE_TEST_ROOT"]); assert root==Path.cwd()
    class IsolatedSettings(QSettings):
        def __init__(self,*args,**kwargs): super().__init__(str(root/"settings.ini"),QSettings.Format.IniFormat)
    QtCore.QSettings=IsolatedSettings
    app=QApplication([]); app.setProperty("samplerod_integrated_da",True)
    from frontend.styles import theme
    from frontend.labo.waveform_tool import WaveformToolWidget, _SampleTitleLabel
    theme.manager.refresh_palette(); theme.manager.set_theme("light"); theme.manager.apply(); app.setFont(QFont(theme.integrated_font_family(),10))
    class Store(QObject): sampleRenamed=Signal(int,str,str)
    tool=WaveformToolWidget(SimpleNamespace(sample_store=Store())); tool.show()
    fixture="Texture 01 - un nom de sample particulièrement long.wav"
    tool._current_path=str(root/fixture); tool._refresh_info_message()
    for width in (280,460):
        tool.resize(width,240); QTest.qWait(70)
        label=tool.current_file_label
        assert isinstance(label,_SampleTitleLabel) and label.text()==fixture
        assert label.font().pixelSize()==18
        assert tool.width()==width,tool.width()
        assert label.isVisible() and not tool.title_label.isVisible()
        assert fixture in label.toolTip()
        assert label.displayed_text()!=fixture and "…" in label.displayed_text()
        assert label.displayed_text().endswith(".wav")
        for button in (tool.slice_button,tool.current_file_button):
            assert button.isVisible() and button.mapTo(tool,button.rect().bottomRight()).x()<width
    tool._current_path=str(root/"Texture 01.wav"); tool._refresh_info_message(); QTest.qWait(40)
    assert tool.current_file_label.displayed_text()=="Texture 01.wav"
    tool.close()
    app.setProperty("samplerod_integrated_da",False)
    classic=WaveformToolWidget(SimpleNamespace(sample_store=Store())); classic.show(); QTest.qWait(40)
    assert type(classic.current_file_label) is QLabel and classic.title_label.isVisible()
    classic.close()


if __name__=="__main__":
    if "--child" in sys.argv: child()
    else: unittest.main()