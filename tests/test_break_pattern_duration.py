"""Real desktop preview/export plays the complete musical grid including rests."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class BreakPatternDurationTests(unittest.TestCase):
    def test_native_full_range_and_live_render(self):
        with tempfile.TemporaryDirectory(prefix="samplerod-pattern-duration-") as temp:
            env = dict(os.environ, PYTHONPATH=str(REPO), QT_QPA_PLATFORM="offscreen", SDL_AUDIODRIVER="dummy",
                       APPDATA=temp, LOCALAPPDATA=temp, HOME=temp, USERPROFILE=temp,
                       TEMP=temp, TMP=temp, SAMPLEROD_DURATION_TEST_ROOT=temp)
            result = subprocess.run([sys.executable, "-u", __file__, "--child"], cwd=temp, env=env,
                                    capture_output=True, text=True, timeout=100)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("complete grid passed", result.stdout)


def child():
    import importlib
    from types import SimpleNamespace
    from PySide6 import QtCore
    from PySide6.QtCore import QEventLoop, QTimer, QSettings
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    import numpy as np
    import soundfile as sf
    import pygame
    root = Path(os.environ["SAMPLEROD_DURATION_TEST_ROOT"]).resolve()
    assert root == Path.cwd() and root.name.startswith("samplerod-pattern-duration-")
    class IsolatedSettings(QSettings):
        def __init__(self,*args,**kwargs): super().__init__(str(root / "profile.ini"), QSettings.Format.IniFormat)
    QtCore.QSettings = IsolatedSettings
    app = QApplication([]); app.setProperty("samplerod_integrated_da", True)
    from backend.services.drum_analysis_service import DrumAnalysisResult, DrumSlice, DrumAnalysisService, DrumGeneratedPatternResult
    from backend.models.AppContext import AudioPlayer
    from prototypes.drum_detector.pattern_generator import GeneratedPatternStep, GeneratedBreakPattern, BreakPatternParams
    pygame.mixer.init()
    sr = 22050; bpm = 170.
    raw = np.zeros(sr, dtype=np.float32)
    raw[:440] = np.linspace(.4,.1,440)
    path = root / "pulse.wav"; sf.write(path,raw,sr); original = path.read_bytes()
    analysis = DrumAnalysisResult(str(path),"test","test","test",1.,1.,sr,bpm,1.,1.,1,1.,(),
                                  (DrumSlice(1,0.,.02,"kick",.9,"",""),),SimpleNamespace(transient_hits=(),hit_sequences=()))
    ctx = SimpleNamespace(audio_player=AudioPlayer()); service = DrumAnalysisService(ctx); ctx.drum_analysis = service
    widget = importlib.import_module("frontend.labo.break.break_widget").BreakWidget(ctx)
    widget._on_tab_clicked(2); panel = widget.generator_panel
    diagnostics=[]; panel.statusChanged.connect(diagnostics.append)
    artifacts=[]; panel.artifactCreated.connect(artifacts.append)
    def until(predicate, description, ms=15000):
        if predicate(): return
        loop = QEventLoop(); poll = QTimer(); timeout = QTimer(); timeout.setSingleShot(True)
        poll.timeout.connect(lambda: loop.quit() if predicate() else None)
        timeout.timeout.connect(loop.quit); poll.start(10); timeout.start(ms)
        loop.exec(); poll.stop(); timeout.stop()
        assert predicate(), (description, diagnostics[-8:])
    def expected_frames(step_a, step_b, target):
        return round(step_b*15./target*sr)-round(step_a*15./target*sr)
    def check_file(filename, duration, start, end, rate):
        samples, real_sr = sf.read(filename)
        assert real_sr == sr and len(samples) == expected_frames(start,end,rate), (len(samples),expected_frames(start,end,rate))
        assert abs(duration-len(samples)/sr)<1e-8
        # All final four 16th notes are rests. No signal may be introduced in this region.
        silence_start = max(0, round(12*15./rate*sr)-round(start*15./rate*sr))
        assert np.any(samples[:silence_start] != 0)
        assert np.all(samples[silence_start:] == 0)
    try:
        panel.set_analysis_result(analysis); panel.target_bpm_spin.setValue(bpm)
        # Precisely reproduce one bar with hits up to step 12, then four rests.
        steps=tuple(GeneratedPatternStep(i,"kick",100,1,"kick",0.,.02) if i in (1,5,9,12)
                    else GeneratedPatternStep(i,"silence",0,None,None,None,None) for i in range(1,17))
        pattern=GeneratedBreakPattern(1,16,42,0.,BreakPatternParams(gate=1.),4,"synthetic",steps)
        panel._requested_generation_seed=42
        service.patternGenerated.emit(DrumGeneratedPatternResult(str(path),bpm,False,pattern))
        assert panel._generated_pattern is pattern or panel._generated_pattern.steps == steps
        assert panel._pattern_loop_range is None
        panel.preview_button.click(); until(lambda: panel._is_preview_playing(), "full preview")
        check_file(panel._active_preview_path,panel._active_preview_clip_duration,0,16,bpm)
        # The real SDL playhead must reach the last silent step before wrapping.
        until(lambda: panel.playback._current_playhead_step()==16, "silent final step")
        # Tempo edit during native playback must retain a full bar rather than shorten rests.
        panel.target_bpm_spin.setValue(190.); panel._apply_live_bpm()
        until(lambda: panel._is_preview_playing() and panel._active_preview_bpm==190., "live swap")
        check_file(panel._active_preview_path,panel._active_preview_clip_duration,0,16,190.)
        panel.stop_button.click()
        panel._preview_pattern_loop_range(9,16)
        until(lambda: panel._is_preview_playing(), "range preview")
        check_file(panel._active_preview_path,panel._active_preview_clip_duration,8,16,190.)
        panel.stop_button.click()
        panel.render_button.click(); until(lambda:len(artifacts)==1, "full export")
        check_file(artifacts[-1].temp_path,artifacts[-1].duration,0,16,190.)
        panel._render_range_artifact(9,16); until(lambda:len(artifacts)==2, "range export")
        check_file(artifacts[-1].temp_path,artifacts[-1].duration,8,16,190.)
        assert path.read_bytes()==original
        print("complete grid passed")
    finally:
        service.shutdown(); panel._preview_refresh_timer.stop(); widget.close(); QTest.qWait(20); pygame.mixer.quit()


if __name__ == "__main__":
    if "--child" in sys.argv:
        child()
    else:
        unittest.main()
