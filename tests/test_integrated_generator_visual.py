"""Integrated Break generator retains real controls and renders actual synthetic PCM."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class IntegratedGeneratorVisual(unittest.TestCase):
    def test_native_generator(self):
        with tempfile.TemporaryDirectory(prefix="samplerod-generator-visual-") as temp:
            env = dict(os.environ, PYTHONPATH=str(REPO), QT_QPA_PLATFORM="offscreen", SDL_AUDIODRIVER="dummy",
                       APPDATA=temp, LOCALAPPDATA=temp, HOME=temp, USERPROFILE=temp,
                       TEMP=temp, TMP=temp, SAMPLEROD_GENERATOR_TEST_ROOT=temp)
            result = subprocess.run([sys.executable, "-u", __file__, "--child"], cwd=temp, env=env,
                                    capture_output=True, text=True, timeout=150)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Generator visual passed", result.stdout)


def child():
    import importlib
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings, Qt, QPoint
    import PySide6.QtCore as QtCore
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import QApplication, QScrollArea, QWidget, QVBoxLayout
    from PySide6.QtTest import QTest
    import numpy as np
    import soundfile as sf
    root = Path(os.environ["SAMPLEROD_GENERATOR_TEST_ROOT"]).resolve()
    assert root == Path.cwd() and root.name.startswith("samplerod-generator-visual-")
    class IsolatedSettings(QSettings):
        def __init__(self,*args,**kwargs): super().__init__(str(root / "profile.ini"), QSettings.Format.IniFormat)
    QtCore.QSettings = IsolatedSettings
    app = QApplication([]); app.setProperty("samplerod_integrated_da", True)
    from frontend.styles import theme
    from frontend.workspace import mosaic_fonts_rc  # noqa: F401
    font_id = QFontDatabase.addApplicationFont(":/samplerod/mosaic/SpaceGrotesk.ttf")
    family = QFontDatabase.applicationFontFamilies(font_id)[0]
    app.setFont(QFont(family,10)); theme.manager.refresh_palette(); theme.manager.set_theme("light"); theme.manager.apply()
    from backend.services.drum_analysis_service import DrumAnalysisResult, DrumSlice, DrumAnalysisService
    from prototypes.drum_detector.analyzer import TransientHit
    panel_cls = importlib.import_module("frontend.labo.break.generator.generator_widget").BreakGeneratorPanel
    path = root / "synthetic-test-pulses.wav"
    # Four short synthetic impulses: no external recordings or protected music.
    sr = 22050; audio = np.zeros(sr, dtype=np.float32)
    hits = []
    for i, (start,label,freq) in enumerate(((0.,"kick",70),(.125,"closed_hat",2400),(.25,"snare",190),(.375,"closed_hat",3100)),1):
        length = .08; t = np.arange(int(sr*length))/sr
        y = (.5*np.exp(-t*45)*np.sin(2*np.pi*freq*t)).astype(np.float32)
        off=int(sr*start); audio[off:off+len(y)] = y
        hits.append(TransientHit(i,start,start+length,label,.9,-2.,.8,.1,.1))
    sf.write(path,audio,sr)
    slices = tuple(DrumSlice(h.index,h.start_s,h.end_s,h.label,.9,"","" ) for h in hits)
    analysis = DrumAnalysisResult(str(path),"test","test","test",1.,1.,sr,140.,1.,1.,len(hits),1.,(),slices,
                                  SimpleNamespace(transient_hits=tuple(hits), hit_sequences=()))
    # Native pygame dummy output, isolated synthetic file only.
    import pygame
    pygame.mixer.init()
    from backend.models.AppContext import AudioPlayer
    player = AudioPlayer()
    ctx = SimpleNamespace(audio_player=player); service = DrumAnalysisService(ctx)
    # Real native Break parent matters: its medium-grey surface previously
    # leaked through the transparent generator and exposed square QSS edges.
    ctx.drum_analysis = service
    break_widget = importlib.import_module("frontend.labo.break.break_widget").BreakWidget(ctx)
    break_widget._on_tab_clicked(2)
    panel = break_widget.generator_panel; host = QWidget(); host.setObjectName("GeneratorVisualFixture"); host.setStyleSheet("QWidget#GeneratorVisualFixture { background: #ffffff; }"); layout = QVBoxLayout(host)
    scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(break_widget); layout.addWidget(scroll)
    host.resize(640,750); host.show(); QTest.qWait(50)
    try:
        assert len(panel.mode_chips.buttons) == panel.mode_combo.count() == 2
        assert len(panel.profile_chips.buttons) == panel.profile_combo.count() == 3
        panel.mode_chips.buttons[1].click(); assert panel.mode_combo.currentData() == "hybrid"
        panel.mode_combo.setCurrentIndex(0); assert panel.mode_chips.buttons[0].isChecked()
        panel.profile_chips.buttons[0].click(); assert panel.profile_combo.currentData() == "safe"
        panel.profile_combo.setCurrentIndex(1); assert panel.profile_chips.buttons[1].isChecked()
        assert [panel.tab_widget.tabText(i) for i in range(panel.tab_widget.count())] == ["Groove","Variations","Pitch","Rendu","Motifs"]
        # Every pre-existing generation/render control stays alive and wired.
        for name in ("synth_ghost_check","ghost_gate_slider","snare_stretch_curve_combo","pitch_sequence_input","tail_mode_combo","motif_add_button","render_button"):
            assert getattr(panel,name,None) is not None, name
        artifacts=[]; panel.artifactCreated.connect(artifacts.append)
        diagnostics=[]; panel.statusChanged.connect(diagnostics.append)
        panel.set_analysis_result(analysis); panel.generate_button.click()
        for _ in range(500):
            QTest.qWait(30)
            if panel._generated_pattern is not None: break
        assert panel._generated_pattern is not None, diagnostics
        QTest.qWait(70)
        assert panel.grab().toImage().pixelColor(2,2).name() == theme.manager.p.BG_CARD
        primary = panel.generate_button.grab().toImage()
        assert primary.pixelColor(0,0).name() != "#f8d96e"
        assert primary.pixelColor(primary.width()//2,3).name() == "#f8d96e"
        assert not hasattr(panel, "rendered_waveform")
        assert panel.preview_button._icon_name == "player-play" and panel.stop_button._icon_name == "player-stop"
        assert not artifacts and not panel._active_preview_path
        assert not panel._preview_temp_path and not panel._render_busy
        assert panel.pattern_table.mapTo(panel,QPoint(0,0)).y() < panel.generate_button.mapTo(panel,QPoint(0,0)).y() < panel.controls_frame.mapTo(panel,QPoint(0,0)).y()
        for width in (360, 460, 640, 920):
            host.resize(width,750); QTest.qWait(50)
            assert host.width() <= width
            for i in range(panel.tab_widget.count()):
                panel.tab_widget.setCurrentIndex(i); QTest.qWait(20)
                assert panel.tab_widget.currentWidget().isVisible()
        # Native pattern table remains the interaction model: hit items,
        # buttons, selection, and playhead are not replaced by a simulation.
        visual = importlib.import_module("frontend.labo.break.generator.pattern_visual")
        IntegratedPatternTable, blank_color = visual.IntegratedPatternTable, visual.blank_color
        table = panel.pattern_table
        assert isinstance(table, IntegratedPatternTable) and not table.showGrid()
        host.resize(640,900); panel.tab_widget.setCurrentIndex(1); QTest.qWait(100)
        assert table.horizontalHeader().height() == 19
        assert table.columnWidth(0) > table.rowHeight(0)
        blank = table.cellWidget(0,0)
        image = blank.grab().toImage()
        assert image.pixelColor(image.width()//2,4).name() == blank_color().name()
        assert image.pixelColor(0,0).name() != blank_color().name()
        QTest.mouseClick(blank, Qt.MouseButton.LeftButton)
        assert panel._pattern_step_anchors[1] == "kick"
        QTest.mouseClick(table.cellWidget(1,1), Qt.MouseButton.LeftButton)
        assert 2 in panel._pattern_locked_steps
        header = table.horizontalHeader()
        view = header.viewport()
        point = lambda c: QPoint(header.sectionViewportPosition(c) + header.sectionSize(c)//2, 9)
        QTest.mousePress(view, Qt.MouseButton.RightButton, pos=point(1))
        QTest.mouseMove(view, point(3), 25)
        QTest.mouseRelease(view, Qt.MouseButton.RightButton, pos=point(3))
        assert panel._pattern_loop_range == (2,4)
        assert table.horizontalHeaderItem(2).background().color().name() == "#346a83"
        capture = os.environ.get("SAMPLEROD_GENERATOR_CAPTURE")
        if capture:
            table.grab().save(str(Path(capture).with_name(Path(capture).stem+"-selected.png")))
        for _ in range(500):
            QTest.qWait(20)
            if panel._active_preview_path: break
        assert panel._active_preview_request == {"kind":"loop_range", "start_step":2, "end_step":4}, diagnostics
        assert panel._active_preview_path and panel._is_preview_playing()
        # Motifs scroll independently while a real dummy-output loop is live.
        original_preview=panel._active_preview_path
        host.resize(640,420); panel.tab_widget.setCurrentIndex(4); QTest.qWait(70)
        top=panel.pattern_table.mapTo(host,QPoint(0,0)); transport=panel.generate_button.mapTo(host,QPoint(0,0))
        scrollbar=panel.settings_scroll.verticalScrollBar(); assert scrollbar.maximum()>0
        scrollbar.setValue(scrollbar.maximum()); QTest.qWait(50)
        assert panel.pattern_table.mapTo(host,QPoint(0,0))==top and panel.generate_button.mapTo(host,QPoint(0,0))==transport
        assert panel._active_preview_path==original_preview and panel._is_preview_playing()
        scrollbar.setValue(0); host.resize(640,900); panel.tab_widget.setCurrentIndex(0); QTest.qWait(50)
        # Expanding/reducing settings groups while real dummy-output loop is
        # playing must leave the same preview file, timer and audio ownership.
        active_path = panel._active_preview_path
        for width in (900,1200,1500,640):
            host.resize(width,900); QTest.qWait(50)
            assert panel._active_preview_path == active_path and panel._is_preview_playing()
        assert panel.preview_button.isChecked() and panel.stop_button.isEnabled()
        # Real async service + real SDL dummy player: old preview continues
        # while rendering, the replacement rotates the true rendered PCM to
        # the previous musical position (not the beginning).
        from PySide6.QtCore import QEventLoop, QTimer
        from unittest.mock import patch
        import io
        def until(predicate, description, ms=15000):
            if predicate(): return
            loop = QEventLoop(); poll = QTimer(); timeout = QTimer()
            timeout.setSingleShot(True)
            poll.timeout.connect(lambda: loop.quit() if predicate() else None)
            timeout.timeout.connect(loop.quit); poll.start(20); timeout.start(ms)
            loop.exec(); poll.stop(); timeout.stop()
            assert predicate(), (description, diagnostics[-8:])
        previous_path = panel._active_preview_path
        previous_seed = panel._generated_pattern.seed
        original_audio = path.read_bytes()
        old_bpm = panel._active_preview_bpm
        with patch.object(panel.playback, "_mapped_phase", wraps=panel.playback._mapped_phase) as mapping:
            panel.target_bpm_spin.setValue(156.)
            panel._apply_live_bpm()
            assert panel._render_busy and panel._is_preview_playing()
            assert panel._active_preview_path == previous_path and panel._active_preview_bpm == old_bpm
            # New BPM and Generate while the first live render is still queued.
            panel.target_bpm_spin.setValue(164.)
            assert panel.generate_button.isEnabled()
            panel.generate_button.click()
            assert panel._is_preview_playing() and panel._active_preview_path == previous_path
            until(lambda: panel._generated_pattern.seed != previous_seed and panel._active_preview_bpm == 164.
                  and panel._active_preview_signature[1] == panel._generated_pattern.seed, "coalesced live swap")
            assert mapping.call_count == 1, mapping.call_args_list
            args = mapping.call_args.args
            expected = panel.playback._mapped_phase(*args)
            assert abs(panel._active_preview_phase_origin - expected) < .001
        assert panel._active_preview_request == {"kind":"loop_range", "start_step":2,"end_step":4}
        assert panel._is_preview_playing() and pygame.mixer.music.get_busy()
        rotated, rate = sf.read(io.BytesIO(player._memory_audio.getvalue()), always_2d=True, dtype="float32")
        canonical, canonical_rate = sf.read(panel._active_preview_path, always_2d=True, dtype="float32")
        offset = int(round(panel._active_preview_phase_origin * rate)) % len(canonical)
        assert rate == canonical_rate and len(rotated) == len(canonical)
        np.testing.assert_allclose(rotated, np.concatenate((canonical[offset:], canonical[:offset])), atol=1/32768)
        assert path.read_bytes() == original_audio and not artifacts
        assert 2 <= panel.playback._current_playhead_step() <= 4
        # A stopped late render must never restart the generator.
        panel.target_bpm_spin.setValue(168.)
        panel._apply_live_bpm(); assert panel._render_busy
        panel.stop_button.click()
        until(lambda: not panel._render_busy, "stopped render completion")
        assert not panel._is_preview_playing() and not panel._active_preview_path
        panel.preview_button.click()
        until(lambda: panel._is_preview_playing(), "restart explicit preview")
        # Another owner taking the shared player, even for the same path,
        # must not be interrupted when a late live render finishes or Stop is pressed.
        panel.target_bpm_spin.setValue(172.); panel._apply_live_bpm(); assert panel._render_busy
        other_path = panel._active_preview_path
        player.clear_audio(); player.set_up_audio(987654321, other_path, 1.)
        pygame.mixer.music.play(-1,0); player.is_playing = True
        until(lambda: not panel._render_busy, "other owner render completion")
        assert player.current_sample_id == 987654321 and pygame.mixer.music.get_busy()
        panel._stop_preview()
        assert player.current_sample_id == 987654321 and pygame.mixer.music.get_busy()
        player.clear_audio(); panel.preview_button.click()
        until(lambda: panel._is_preview_playing(), "explicit preview after other owner")
        assert panel._active_preview_bpm == 172.
        panel.stop_button.click(); assert not panel._active_preview_path
        assert not panel.preview_button.isChecked() and panel.preview_button.isEnabled() and not panel.stop_button.isEnabled()
        QTest.qWait(200)
        panel.preview_button.click(); assert panel._active_preview_request["kind"] == "loop_range"
        assert panel.stop_button.isEnabled()
        panel.stop_button.click()
        assert not panel._active_preview_path and not panel.preview_button.isChecked()
        # Right click inside selected range clears it and explicitly plays full.
        QTest.mouseClick(view, Qt.MouseButton.RightButton, pos=point(2))
        until(lambda: panel._is_preview_playing() and panel._active_preview_request == {"kind":"full"}, "clear selected loop into full playback")
        assert panel._pattern_loop_range is None
        # Right single click unselected audible step selects exactly that step.
        single = next(i for i in range(table.columnCount()) if table.item(2,i).text()!="-")
        QTest.mouseClick(view, Qt.MouseButton.RightButton, pos=point(single))
        assert panel._pattern_loop_range == (single+1,single+1)
        until(lambda: panel._active_preview_request == {"kind":"loop_range","start_step":single+1,"end_step":single+1}, "single step loop")
        # Right reverse drag selects the same ascending contiguous range.
        QTest.mousePress(view, Qt.MouseButton.RightButton, pos=point(3))
        QTest.mouseMove(view, point(1),25)
        QTest.mouseRelease(view, Qt.MouseButton.RightButton, pos=point(1))
        assert panel._pattern_loop_range == (2,4)
        until(lambda: panel._active_preview_request == {"kind":"loop_range","start_step":2,"end_step":4}, "reverse range")
        panel.stop_button.click()
        # Left drag never exports and does not change the selection.
        QTest.mousePress(view, Qt.MouseButton.LeftButton,pos=point(1))
        QTest.mouseMove(view,point(6),25)
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,pos=point(6))
        assert panel._pattern_loop_range == (2,4) and app.activePopupWidget() is None and not artifacts
        # Left click outside selection proposes only that step, without
        # replacing selection or automatically emitting an artifact.
        QTest.mouseClick(view, Qt.MouseButton.LeftButton,pos=point(6)); QTest.qWait(30)
        from PySide6.QtWidgets import QMenu
        single_menu=app.activePopupWidget()
        assert isinstance(single_menu,QMenu) and "step 7" in single_menu.actions()[0].text()
        assert panel._pattern_loop_range == (2,4) and not artifacts
        single_menu.close(); QTest.qWait(30)
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=point(2)); QTest.qWait(50)
        menu = app.activePopupWidget()
        assert isinstance(menu, QMenu) and not artifacts
        assert panel._pattern_loop_range == (2,4)
        export = menu.actions()[0]; assert "Exporter la boucle" in export.text()
        export.trigger(); menu.close()
        for _ in range(500):
            QTest.qWait(20)
            if artifacts: break
        assert len(artifacts) == 1, diagnostics
        artifact = artifacts[0]
        assert artifact.metadata["start_step"] == 2 and artifact.metadata["end_step"] == 4
        assert Path(artifact.temp_path).resolve().is_relative_to(root)
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=point(6)); QTest.qWait(20)
        single_menu=app.activePopupWidget()
        assert isinstance(single_menu,QMenu) and len(artifacts)==1
        single_menu.actions()[0].trigger(); single_menu.close()
        until(lambda:len(artifacts)==2,"single step artifact")
        assert artifacts[1].metadata["start_step"] == artifacts[1].metadata["end_step"] == 7
        assert panel._pattern_loop_range == (2,4)
        panel.pattern.set_playhead_step(3)
        assert table.item(2,2).background().color().name() == "#f0c05a"
        panel.pattern.set_playhead_step(None)
        assert table.item(2,2).background().color().name() != "#f0c05a"
        host.resize(360,750); QTest.qWait(70)
        assert table.horizontalScrollBar().maximum() > 0
        table.horizontalScrollBar().setValue(table.horizontalScrollBar().maximum())
        assert table.visualItemRect(table.item(2,table.columnCount()-1)).right() < table.viewport().width() + 1
        capture = os.environ.get("SAMPLEROD_GENERATOR_CAPTURE")
        if capture:
            table.grab().save(str(Path(capture).with_name(Path(capture).stem+"-narrow.png")))
        table.horizontalScrollBar().setValue(0)
        # Leave visual captures in the neutral state, as in the visual lab.
        panel._pattern_step_anchors.clear(); panel._pattern_locked_steps.clear()
        panel._pattern_loop_range = None; panel._pattern_loop_anchor_step = None
        panel.pattern._refresh_pattern_visual_state(panel._generated_pattern)
        panel.pattern._refresh_pattern_interaction_label(step_count=table.columnCount())
        host.resize(640,900); QTest.qWait(100)
        assert not panel._is_preview_playing() and panel.preview_button.isEnabled() and not panel.stop_button.isEnabled()
        for button in (panel.preview_button, panel.stop_button):
            img = button.grab().toImage()
            assert img.pixelColor(img.width()//2,img.height()//2).name() != theme.manager.p.BG_CARD
        capture = os.environ.get("SAMPLEROD_GENERATOR_CAPTURE")
        if capture:
            host.grab().save(capture)
            panel.tab_widget.setCurrentIndex(3); QTest.qWait(50)
            host.grab().save(str(Path(capture).with_name(Path(capture).stem+"-render.png")))
            theme.manager.set_theme("dark"); host.setStyleSheet("QWidget#GeneratorVisualFixture { background: #232428; }"); QTest.qWait(70)
            assert panel.grab().toImage().pixelColor(2,2).name() == theme.manager.p.BG_CARD
            host.grab().save(str(Path(capture).with_name(Path(capture).stem+"-dark.png")))
            table.grab().save(str(Path(capture).with_name(Path(capture).stem+"-dark-grid.png")))
        else:
            theme.manager.set_theme("dark"); QTest.qWait(70)
        image = table.cellWidget(0,0).grab().toImage()
        assert image.pixelColor(image.width()//2,4).name() == blank_color().name()
        # Stale callbacks for a prior analysis of this same path cannot resurrect it.
        old = panel._generated_pattern
        panel.set_analysis_result(analysis)
        from backend.services.drum_analysis_service import DrumGeneratedPatternResult
        service.patternGenerated.emit(DrumGeneratedPatternResult(str(path),140.,False,old))
        assert panel._generated_pattern is None
        assert not panel._preview_temp_path
        print("Generator visual passed")
    finally:
        service.shutdown(); panel._preview_refresh_timer.stop(); host.close(); QTest.qWait(50); pygame.mixer.quit()


if __name__ == "__main__":
    if "--child" in sys.argv:
        child()
    else:
        unittest.main()