"""Saved motifs edit in place through native UI without duplicate or lost metadata."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class BreakMotifEditTests(unittest.TestCase):
    def test_native_motif_editor(self):
        with tempfile.TemporaryDirectory(prefix="samplerod-motif-edit-") as temp:
            env = dict(os.environ, PYTHONPATH=str(REPO), QT_QPA_PLATFORM="offscreen", SDL_AUDIODRIVER="dummy",
                       APPDATA=temp, LOCALAPPDATA=temp, HOME=temp, USERPROFILE=temp,
                       TEMP=temp, TMP=temp, SAMPLEROD_MOTIF_TEST_ROOT=temp)
            result = subprocess.run([sys.executable,"-u",__file__,"--child"],cwd=temp,env=env,
                                    capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn("motif edit passed",result.stdout)


def child():
    import importlib
    import json
    from types import SimpleNamespace
    from PySide6 import QtCore
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    root=Path(os.environ["SAMPLEROD_MOTIF_TEST_ROOT"]).resolve()
    assert root==Path.cwd() and root.name.startswith("samplerod-motif-edit-")
    class IsolatedSettings(QSettings):
        def __init__(self,*args,**kwargs):super().__init__(str(root/"profile.ini"),QSettings.Format.IniFormat)
    QtCore.QSettings=IsolatedSettings
    app=QApplication([]); app.setProperty("samplerod_integrated_da",True)
    from backend.services.drum_analysis_service import DrumAnalysisService
    ctx=SimpleNamespace(audio_player=SimpleNamespace(current_sample_path="",current_sample_id=None,is_playing=False,is_paused=False))
    svc=DrumAnalysisService(ctx); ctx.drum_analysis=svc
    saved=[{"name":"Same", "steps":["kick",None,"snare",None],"role":"fill","base_prob":.637,"dominant_type":"mixed","id":"legacy-1","meta":{"source":"kept"}},
           {"name":"Same", "steps":[None,"hat","hat","silence",None,"kick"],"role":"cadence","base_prob":.25,"dominant_type":"hat","id":"legacy-2"}]
    key="break_generator_user_motifs_v1"
    settings=IsolatedSettings(); settings.setValue(key,json.dumps(saved)); settings.sync()
    def stored():
        settings.sync(); return json.loads(settings.value(key))
    widget_cls=importlib.import_module("frontend.labo.break.break_widget").BreakWidget
    widgets=[]
    def panel():
        widget=widget_cls(ctx); widgets.append(widget); widget._on_tab_clicked(2)
        widget.resize(860,940); widget.show(); p=widget.generator_panel
        p.tab_widget.setCurrentIndex(4); QTest.qWait(50)
        return p
    def edit(p,row,col=0):
        table=p.motifs_table; item=table.item(row,col)
        table.scrollToItem(item); QTest.qWait(10)
        pos=table.visualItemRect(item).center()
        QTest.mouseClick(table.viewport(),Qt.MouseButton.LeftButton,pos=pos)
        QTest.mouseDClick(table.viewport(),Qt.MouseButton.LeftButton,pos=pos)
        QTest.qWait(20)
    try:
        p=panel(); assert p.motifs_table.rowCount()==2
        # Open a saved row rather than looking it up by its nonunique name.
        p.motif_name_input.setText("Draft"); p.motif_step_buttons[0].click(); draft=p._motif_editor_snapshot()
        edit(p,0)
        assert p.motif_editor_title.text()=="Modifier un motif" and p.motif_cancel_button.isVisible(), (p.motif_editor_title.text(), p.motif_cancel_button.isVisible(), p.motifs_table.isVisible(),p.motifs_table.geometry())
        assert p.motif_name_input.text()=="Same" and p.motif_length_spin.value()==4
        assert p.motif_role_combo.currentData()=="fill" and p.motif_base_prob_spin.value()==64
        assert p._motif_editor_steps[:4]==saved[0]["steps"] and stored()==saved
        p.motif_name_input.setText("Renamed"); p.motif_cancel_button.click()
        assert p._motif_editor_snapshot()==draft and stored()==saved and p._editing_motif is None
        edit(p,0,1); p.motif_name_input.setText("Renamed"); p.motif_step_buttons[1].click()
        p.motif_add_button.click()
        current=stored(); assert len(current)==2 and current[1]==saved[1]
        assert current[0]["name"]=="Renamed" and current[0]["steps"]==["kick","kick","snare",None]
        assert current[0]["dominant_type"]=="kick" and current[0]["base_prob"]==.637
        assert current[0]["id"]=="legacy-1" and current[0]["meta"]==saved[0]["meta"]
        assert p._motif_editor_snapshot()==draft and p.motif_editor_title.text()=="Créer un motif"
        # Creation stays functional and independent of the edit operation.
        p.motif_add_button.click(); assert len(stored())==3 and stored()[-1]["name"]=="Draft"
        assert p._editing_motif is None and p.motifs_table.rowCount()==3
        # Edit a later row and then delete an earlier row; identity still targets
        # the same saved motif, not the now-shifted numeric position.
        edit(p,1); p.motifs_table.cellWidget(0,4).click()
        p.motif_name_input.setText("Updated second"); p.motif_length_spin.setValue(5)
        p.motif_base_prob_spin.setValue(70); p.motif_role_combo.setCurrentIndex(p.motif_role_combo.findData("groove"))
        p.motif_add_button.click(); current=stored()
        assert len(current)==2 and current[0]["id"]=="legacy-2" and current[0]["name"]=="Updated second"
        assert current[0]["steps"]==saved[1]["steps"][:5] and current[0]["base_prob"]==.7 and current[0]["role"]=="groove"
        # Data reopens from the real settings store; a stale panel cannot erase
        # a newer saved motif from another panel.
        second=panel(); assert second._motifs==current
        edit(second,0); second.motif_name_input.setText("Newer"); second.motif_add_button.click()
        p.motif_name_input.setText("Stale draft"); p.motif_step_buttons[0].click(); p.motif_add_button.click()
        assert stored()[0]["name"]=="Newer" and len(stored())==2 and p.motifs_table.rowCount()==2
        assert p.motif_name_input.text()=="Stale draft"
        p.motif_add_button.click(); assert len(stored())==3 and stored()[-1]["name"]=="Stale draft"
        assert p._collect_user_motifs_payload()==stored()
        # Conflicting edits of the same motif cannot overwrite one another or
        # lose an unsaved attempt silently. Cancel remains available.
        third=panel(); edit(p,0); p.motif_name_input.setText("Unsaved conflict")
        edit(third,0); third.motif_name_input.setText("Newer again"); third.motif_add_button.click()
        p.motif_add_button.click(); assert stored()[0]["name"]=="Newer again"
        assert p.motif_name_input.text()=="Unsaved conflict" and p._editing_motif is not None
        p.motif_add_button.click(); assert stored()[0]["name"]=="Newer again"
        p.motif_cancel_button.click(); assert p._editing_motif is None
        print("motif edit passed")
    finally:
        for widget in widgets:
            widget.generator_panel._preview_refresh_timer.stop(); widget.close()
        svc.shutdown()


if __name__=="__main__":
    if "--child" in sys.argv: child()
    else: unittest.main()
