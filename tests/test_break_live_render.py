"""Live render settings use the same event sequence and phase-preserving preview."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class BreakLiveRenderTests(unittest.TestCase):
    def test_native_render_controls(self):
        with tempfile.TemporaryDirectory(prefix="samplerod-live-render-") as temp:
            env = dict(os.environ,PYTHONPATH=str(REPO),QT_QPA_PLATFORM="offscreen",SDL_AUDIODRIVER="dummy",
                       APPDATA=temp,LOCALAPPDATA=temp,HOME=temp,USERPROFILE=temp,TEMP=temp,TMP=temp,
                       SAMPLEROD_LIVE_RENDER_TEST_ROOT=temp)
            result=subprocess.run([sys.executable,"-u",__file__,"--child"],cwd=temp,env=env,
                                  capture_output=True,text=True,timeout=100)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn("live render passed",result.stdout)


def child():
    import importlib
    import io
    from unittest.mock import patch
    from types import SimpleNamespace
    from PySide6 import QtCore
    from PySide6.QtCore import QEventLoop,QSettings,QTimer
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    import numpy as np
    import soundfile as sf
    import pygame
    root=Path(os.environ["SAMPLEROD_LIVE_RENDER_TEST_ROOT"]).resolve()
    assert root==Path.cwd() and root.name.startswith("samplerod-live-render-")
    class IsolatedSettings(QSettings):
        def __init__(self,*args,**kwargs):super().__init__(str(root/"profile.ini"),QSettings.Format.IniFormat)
    QtCore.QSettings=IsolatedSettings
    app=QApplication([]);app.setProperty("samplerod_integrated_da",True)
    from backend.services.drum_analysis_service import DrumAnalysisResult,DrumAnalysisService,DrumSlice,DrumGeneratedPatternResult
    from backend.models.AppContext import AudioPlayer
    from prototypes.drum_detector.pattern_generator import GeneratedPatternStep,GeneratedBreakPattern,BreakPatternParams
    pygame.mixer.init()
    sr=22050;bpm=170.; raw=np.zeros(sr,dtype=np.float32)
    raw[:int(sr*.18)]=np.linspace(.35,.07,int(sr*.18),dtype=np.float32)
    path=root/"pulse.wav";sf.write(path,raw,sr);original=path.read_bytes()
    analysis=DrumAnalysisResult(str(path),"test","test","test",1.,1.,sr,bpm,1.,1.,1,1.,(),
                                (DrumSlice(1,0.,.18,"kick",.9,"",""),),SimpleNamespace(transient_hits=(),hit_sequences=()))
    ctx=SimpleNamespace(audio_player=AudioPlayer());svc=DrumAnalysisService(ctx);ctx.drum_analysis=svc
    widget=importlib.import_module("frontend.labo.break.break_widget").BreakWidget(ctx)
    widget._on_tab_clicked(2);panel=widget.generator_panel
    diagnostics=[];panel.statusChanged.connect(diagnostics.append)
    artifacts=[];panel.artifactCreated.connect(artifacts.append)
    rendered=[];svc.patternRendered.connect(rendered.append)
    generated=[];svc.patternGenerated.connect(generated.append)
    def until(predicate,description,ms=15000):
        if predicate():return
        loop=QEventLoop();poll=QTimer();timeout=QTimer();timeout.setSingleShot(True)
        poll.timeout.connect(lambda:loop.quit() if predicate() else None)
        timeout.timeout.connect(loop.quit);poll.start(10);timeout.start(ms)
        loop.exec();poll.stop();timeout.stop()
        assert predicate(),(description,diagnostics[-8:])
    def file_pcm():return sf.read(panel._active_preview_path,always_2d=True,dtype="float32")[0]
    try:
        panel.set_analysis_result(analysis);panel.target_bpm_spin.setValue(bpm)
        panel.tail_mode_combo.setCurrentIndex(panel.tail_mode_combo.findData("cut"))
        steps=tuple(GeneratedPatternStep(i,"kick",100,1,"kick",0.,.18) if i in (1,2,6,12)
                    else GeneratedPatternStep(i,"silence",0,None,None,None,None) for i in range(1,17))
        pattern=GeneratedBreakPattern(1,16,42,0.,BreakPatternParams(gate=1.),4,"synthetic",steps)
        panel._requested_generation_seed=42
        svc.patternGenerated.emit(DrumGeneratedPatternResult(str(path),bpm,False,pattern))
        pattern=panel._generated_pattern; assert pattern.steps==steps
        panel._pattern_step_anchors[1]="kick";panel._pattern_locked_steps.add(2)
        anchors=dict(panel._pattern_step_anchors);locks=set(panel._pattern_locked_steps)
        panel._pattern_loop_range=(1,16)
        panel.preview_button.click();until(lambda:panel._is_preview_playing(),"initial range")
        initial=file_pcm();assert len(initial)==round(16*15./bpm*sr)
        # Sequence parameters only describe the next Generate. The current
        # pattern remains available while its actual render settings change.
        panel.sequence_max_len_spin.setValue(7);panel.sequence_role_lock_check.setChecked(False)
        assert not panel._pattern_dirty and not panel._live_bpm_timer.isActive()
        def change(control,action,signature_piece):
            prev=panel._active_preview_path;old=file_pcm()
            action();assert panel._live_bpm_timer.isActive() and panel._is_preview_playing()
            assert panel._active_preview_path==prev
            until(lambda:panel._active_preview_path!=prev and panel._is_preview_playing(),control)
            assert panel._active_preview_signature[5:]==signature_piece
            new=file_pcm();assert len(new)==len(old)
            assert not np.array_equal(new,old),control
            assert panel._generated_pattern is pattern and panel._generated_pattern.steps==steps
        change("gate",lambda:panel.gate_slider.setValue(20),(.2,False,"cut"))
        assert np.count_nonzero(file_pcm())<np.count_nonzero(initial)
        change("gate restored",lambda:panel.gate_slider.setValue(100),(1.,False,"cut"))
        change("mono choke",lambda:panel.mono_choke_check.setChecked(True),(1.,True,"cut"))
        change("reverse",lambda:panel.tail_mode_combo.setCurrentIndex(panel.tail_mode_combo.findData("reverse")),(1.,True,"reverse"))
        change("ping pong",lambda:panel.tail_mode_combo.setCurrentIndex(panel.tail_mode_combo.findData("ping_pong")),(1.,True,"ping_pong"))
        # Obsolete result at same seed and BPM must never take over playback.
        previous_path=panel._active_preview_path
        with patch.object(panel.playback,"_mapped_phase",wraps=panel.playback._mapped_phase) as mapping:
            panel.gate_slider.setValue(30);panel._apply_live_bpm();assert panel._render_busy
            panel.gate_slider.setValue(52);panel.mono_choke_check.setChecked(False)
            panel.tail_mode_combo.setCurrentIndex(panel.tail_mode_combo.findData("cut"))
            assert panel._active_preview_path==previous_path and panel._is_preview_playing()
            until(lambda:panel._active_preview_signature[5:]==(.52,False,"cut") and panel._active_preview_path!=previous_path,"coalesced render")
            assert mapping.call_count==1
            assert abs(panel._active_preview_phase_origin-panel.playback._mapped_phase(*mapping.call_args.args))<.001
        assert panel._active_preview_request=={"kind":"loop_range","start_step":1,"end_step":16}
        assert panel._pattern_step_anchors==anchors and panel._pattern_locked_steps==locks
        assert panel._generated_pattern is pattern and len(generated)==1
        canonical=file_pcm(); rotated,rate=sf.read(io.BytesIO(ctx.audio_player._memory_audio.getvalue()),always_2d=True,dtype="float32")
        offset=round(panel._active_preview_phase_origin*rate)%len(canonical)
        np.testing.assert_allclose(rotated,np.concatenate((canonical[offset:],canonical[:offset])),atol=1/32768)
        # Stop cancels a late live render. Settings at rest invalidate cache;
        # export and explicit preview are the only consumers, never autoplay.
        panel.gate_slider.setValue(25);panel._apply_live_bpm();assert panel._render_busy
        panel.stop_button.click();until(lambda:not panel._render_busy,"stopped pending render")
        assert not panel._is_preview_playing()
        panel.gate_slider.setValue(40);panel.mono_choke_check.setChecked(True)
        assert not panel._live_bpm_timer.isActive() and not panel._preview_temp_path
        panel.render_button.click();until(lambda:len(artifacts)==1,"stopped export")
        assert not panel._is_preview_playing()
        assert artifacts[0].metadata["gate"]==.4 and artifacts[0].metadata["mono_choke"] is True
        assert artifacts[0].metadata["tail_mode"]=="cut"
        exported,rate=sf.read(artifacts[0].temp_path,always_2d=True,dtype="float32")
        panel.preview_button.click();until(lambda:panel._is_preview_playing(),"explicit preview")
        np.testing.assert_allclose(file_pcm(),exported,atol=1/32768)
        assert path.read_bytes()==original and panel._generated_pattern is pattern and len(generated)==1
        print("live render passed")
    finally:
        svc.shutdown();panel._preview_refresh_timer.stop();widget.close();QTest.qWait(20);pygame.mixer.quit()


if __name__=="__main__":
    if "--child" in sys.argv:child()
    else:unittest.main()
