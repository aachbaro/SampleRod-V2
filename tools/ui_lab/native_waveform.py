"""Visual-only host for the real SampleRod waveform. All writes stay in a temp sandbox."""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from PySide6 import QtCore
from PySide6.QtCore import Qt, QSize, QTimer, QPointF, QEvent
from PySide6.QtWidgets import QStackedWidget, QGraphicsSceneMouseEvent, QMessageBox, QSizePolicy
from PySide6.QtTest import QTest

PROJECT = Path(__file__).resolve().parents[2]

class LabSandbox:
    def __init__(self):
        # Actual controllers may lazily open SQLite and QSettings. Isolate those
        # before importing them, not after. No production AppContext is created.
        self.temp = tempfile.TemporaryDirectory(prefix="samplerod-ui-lab-")
        self.root = Path(self.temp.name).resolve()
        os.chdir(self.root)
        tempfile.tempdir = str(self.root)
        sys.path.insert(0,str(PROJECT))
        os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
        os.environ.setdefault("DISABLE_SQLALCHEMY_CEXT_RUNTIME","1")
        import linecache
        orig = linecache.getlines
        def safe_getlines(filename, module_globals=None):
            if filename and not str(filename).endswith(".py"): return []
            return orig(filename, module_globals)
        linecache.getlines = safe_getlines
        NativeSettings=QtCore.QSettings
        settings_file=str(self.root/"settings.ini")
        class IsolatedSettings(NativeSettings):
            def __init__(self,*args,**kwargs):
                super().__init__(settings_file,NativeSettings.Format.IniFormat)
        QtCore.QSettings=IsolatedSettings
        prefs=IsolatedSettings()
        prefs.setValue("ui/theme","light")
        prefs.sync()
        assert Path(prefs.fileName()).resolve().is_relative_to(self.root)
        self.settings=prefs
        self._native=None

    def initialize(self):
        if self._native is not None: return
        import numpy as np
        import soundfile as sf
        import sounddevice as sd
        self.np=np
        original_write=sf.write
        root=self.root
        def guarded_write(file,*args,**kwargs):
            path=Path(file).resolve()
            if not path.is_relative_to(root):
                raise PermissionError("Le laboratoire écrit uniquement dans son dossier temporaire.")
            return original_write(str(path),*args,**kwargs)
        sf.write=guarded_write
        self.sf=sf

        # Use the actual playback controller and callback, with a timed null
        # output stream in place of hardware. Never touch the real audio device.
        class SilentStream:
            def __init__(self, *, samplerate, channels, blocksize, callback, **kwargs):
                self.active=False
                self.closed=False
                self.callback=callback
                self.buffer=np.zeros((blocksize,channels),dtype=np.float32)
                self.frames=blocksize
                self.timer=QTimer()
                self.timer.setInterval(max(1,round(1000*blocksize/samplerate)))
                self.timer.timeout.connect(self.tick)
            def tick(self):
                if not self.active: return
                try:
                    self.callback(self.buffer,self.frames,None,SimpleNamespace(output_underflow=False))
                except sd.CallbackStop:
                    self.stop()
            def start(self):
                self.active=True; self.timer.start()
            def stop(self):
                self.active=False; self.timer.stop()
            def close(self):
                self.stop(); self.closed=True
        sd.OutputStream=SilentStream
        from frontend.sample_gui.wave_form import WaveformWidget
        from frontend.ui import IconButton, themed_icon
        from frontend.styles import theme
        self.theme=theme
        self._native=(WaveformWidget,IconButton,themed_icon)
        self.context=SimpleNamespace(audio_player=None,
            sample_store=SimpleNamespace(add=self.add_sample,updateDurationFromFile=self.update_sample),
            notifications=SimpleNamespace(notify=lambda **kw:None))

    def db(self):
        from backend.models.sample import Sample
        from backend.db import Base, engine, SessionLocal
        assert Path(engine.url.database).resolve().is_relative_to(self.root)
        Base.metadata.create_all(engine)
        return Sample,SessionLocal

    def add_sample(self,path):
        assert Path(path).resolve().is_relative_to(self.root)
        Sample,SessionLocal=self.db()
        with SessionLocal() as session:
            obj=Sample(str(Path(path).resolve()))
            session.add(obj); session.commit()
    def update_sample(self,path):
        assert Path(path).resolve().is_relative_to(self.root)
        Sample,SessionLocal=self.db()
        with SessionLocal() as session:
            obj=session.query(Sample).filter_by(path=str(Path(path).resolve())).one_or_none()
            if obj:
                obj.duration=self.sf.info(path).duration
                session.commit()
    def fixture(self,index,duration):
        # Non-musical test signal (aperiodic gated noise); no audio is played.
        np=self.np
        sr=24000; frames=round(duration*sr)
        t=np.arange(frames,dtype=np.float32)/sr
        rng=np.random.default_rng(42+index)
        env=.12+.21*(1+np.sin(t*1.63+index))*.5
        for position in rng.uniform(.25,duration-.1,30):
            env+=.52*np.exp(-np.abs(t-position)*rng.uniform(14,70))
        raw=np.clip(rng.standard_normal(frames)*env*.34,-.88,.88).astype(np.float32)
        # One mono and one stereo example to exercise the original render paths.
        if index%2==0:
            raw=np.stack((raw,np.clip(raw*.74 + rng.standard_normal(frames)*.033,-.88,.88)),axis=0).astype(np.float32)
        path=self.root/f"fixture_{index+1:02}.wav"
        self.sf.write(path,raw.T,sr,subtype="FLOAT")
        return str(path),raw,sr

    def make_wave(self,index,duration):
        self.initialize()
        WaveformWidget,IconButton,themed_icon=self._native
        path,raw,sr=self.fixture(index,duration)
        w=WaveformWidget(path,self.context,auto_load=False)
        # The actual renderer, controllers, gestures and focus policies remain
        # unchanged; only the outer visual spacing & button styling is adapted.
        w.set_waveform_data(raw,sr,duration)
        w.plot.setMinimumHeight(190); w.plot.setMaximumHeight(260); w.plot.setFixedHeight(204)
        w.plot.getAxis("bottom").setTextPen("#d9d9d9")
        w.layout.setSpacing(6)
        editor=w.findChild(QtCore.QObject,"WaveformEditor")
        if editor is not None:
            editor.layout().setContentsMargins(0,0,0,0); editor.layout().setSpacing(6)
        for btn in w.findChildren(IconButton):
            btn.setObjectName("labNativeButton")
            btn.setProperty("primary",btn is w.play_button)
            btn.setFixedSize(30,30); btn.setIconSize(QSize(17,17))
            btn.setStyleSheet("")
            def refresh(_checked=False,button=btn):
                ink="#ffffff" if button.isCheckable() and button.isChecked() else "#111111"
                button.setIcon(themed_icon(button._icon_name,17,ink))
            btn.toggled.connect(refresh); refresh()
        for b in (w.loudness_button,getattr(w,"live_grid_button",None)):
            if b is not None: b.setObjectName("compactPill"); b.setMinimumHeight(28)
        # Only when save/export is requested create the isolated test DB. The
        # real controller is still responsible for its dialogs and exports.
        original_save=w.save_controller.on_save_clicked
        original_export=w.region_controller._export_region
        def sandbox_save():
            self.db()
            return original_save()
        def sandbox_export(start,end):
            self.db()
            return original_export(start,end)
        w.save_controller.on_save_clicked=sandbox_save
        w.region_controller._export_region=sandbox_export
        w.separationRequested.connect(lambda path:None) # no real stem service in lab
        return w

    def close(self):
        # Keep the sandbox for the running process only. DB engines/connections
        # must release locks before Windows removes temporary fixture files.
        if "backend.db" in sys.modules:
            sys.modules["backend.db"].engine.dispose()
        os.chdir(PROJECT)
        tempfile.tempdir=None
        self.temp.cleanup()

class NativeWaveStack(QStackedWidget):
    def __init__(self,sandbox,durations,metadata_path=None,source_count=0):
        super().__init__()
        self.sandbox=sandbox;self.durations=durations;self.waves={}
        self.metadata_path=Path(metadata_path) if metadata_path is not None else sandbox.root/"wave-metadata.json"
        self.source_count=source_count;self.metadata={};self.saved_tabs=[];self.saved_active=0
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Maximum)
        try:
            import json
            data=json.loads(self.metadata_path.read_text(encoding="utf-8"))
            if data.get("schema")==1:
                self.metadata=data.get("samples",{}) if isinstance(data.get("samples"),dict) else {}
                self.saved_tabs=list(dict.fromkeys(i for i in data.get("tabs",[]) if type(i) is int and 0<=i<source_count))
                i=data.get("active");self.saved_active=i if type(i) is int and 0<=i<source_count else (self.saved_tabs[-1] if self.saved_tabs else 0)
        except (OSError,ValueError,TypeError,AttributeError):pass
    def generate(self,index):
        previous=self.currentWidget()
        if previous is not None:previous.stop_audio()
        if index not in self.waves:
            w=self.sandbox.make_wave(index,self.durations[index])
            self.waves[index]=w;self.addWidget(w)
            if index<self.source_count:self.restore(w,self.metadata.get(str(index),{}))
        self.setCurrentWidget(self.waves[index])
    def set_open_tabs(self,ids,active):
        self.saved_tabs=[i for i in ids if 0<=i<self.source_count]
        if 0<=active<self.source_count:self.saved_active=active
    @staticmethod
    def restore(w,state):
        """Only restore metadata from a matching unchanged fixture duration."""
        if not isinstance(state,dict):return
        import math
        def valid(t):return type(t) in (float,int) and math.isfinite(t) and 0<=t<=w.duration
        if not valid(state.get("duration")) or abs(state["duration"]-w.duration)>1e-4:return
        markers=state.get("markers",[])
        if isinstance(markers,list):
            old=w._record_history;w._record_history=False
            try:
                for t in markers[:4096]:
                    if valid(t):w.add_marker(float(t))
            finally:w._record_history=old
        region=state.get("selection")
        if isinstance(region,list) and len(region)==2 and all(valid(t) for t in region) and region[0]<region[1]:
            import pyqtgraph as pg
            w.region=w.region_controller.region_cls(region,brush=pg.mkBrush(255,255,255,40),pen=pg.mkPen("c",width=1))
            w.region.setBounds([0,w.duration]);w.region._parent=w
            w.region.sigRegionChanged.connect(w.on_region_changed);w.region.sigRegionChangeFinished.connect(w.on_region_changed)
            w.plot.addItem(w.region);w.on_region_changed()
        elif valid(state.get("cursor")):w._set_play_start_cursor(state["cursor"])
        view=state.get("view")
        if isinstance(view,list) and len(view)==2 and all(valid(t) for t in view) and view[0]<view[1]:
            w.plot.setXRange(*view,padding=0)
        w.loop_button.setChecked(bool(state.get("loop",False)))
    def flush(self):
        import json,math
        # The catalogue of generated mock derivatives is session-local. Do not
        # persist transient IDs: only the six deterministic original fixtures.
        for i,w in self.waves.items():
            if i>=self.source_count or abs(w.duration-self.durations[i])>1e-4:continue
            self.metadata[str(i)]={"duration":float(w.duration),
                "markers":[float(x) for x in w.markers if math.isfinite(x)],
                "selection":[float(x) for x in w.region.getRegion()] if w.region is not None else None,
                "cursor":float(w.play_start),"view":[max(0.,min(float(w.duration),float(x))) for x in w.plot.getViewBox().viewRange()[0]],
                "loop":bool(w.loop_enabled)}
        self.metadata_path.parent.mkdir(parents=True,exist_ok=True)
        from tempfile import NamedTemporaryFile
        tmp=None
        try:
            with NamedTemporaryFile(mode="w",encoding="utf-8",dir=self.metadata_path.parent,delete=False) as f:
                tmp=Path(f.name);json.dump({"schema":1,"samples":self.metadata,"tabs":self.saved_tabs,"active":self.saved_active},f,ensure_ascii=False)
            tmp.replace(self.metadata_path)
        finally:
            if tmp and tmp.exists():tmp.unlink()
    def stop_all(self):
        for w in self.waves.values(): w.stop_audio()

def smoke_wave(stack):
    """Test through the native input handlers, not a rewritten waveform."""
    w=stack.currentWidget(); qt=Qt
    w.show(); w.setFocus()
    QtCore.QCoreApplication.processEvents()
    assert w.__class__.__name__=="WaveformWidget"
    assert w.plot.getViewBox().wheelEvent==w.navigation_controller.zoom_or_pan
    assert w.play_button.width()==w.play_button.height()==30
    assert w.waveform_data is not None
    vb=w.plot.getViewBox()
    def event(event_type,x,button=Qt.MouseButton.LeftButton,mods=Qt.KeyboardModifier.NoModifier):
        ev=QGraphicsSceneMouseEvent(event_type)
        ev.setScenePos(vb.mapViewToScene(QPointF(x,0)))
        ev.setButton(button);ev.setButtons(button);ev.setModifiers(mods)
        w.eventFilter(w.plot.scene(),ev)
    start=w.duration*.2; end=w.duration*.4
    event(QEvent.Type.GraphicsSceneMousePress,start)
    event(QEvent.Type.GraphicsSceneMouseMove,end)
    event(QEvent.Type.GraphicsSceneMouseRelease,end)
    assert w.region is not None and abs(w.play_start-start)<.03 and abs(w.play_end-end)<.03
    QTest.keyClick(w,qt.Key.Key_G,qt.KeyboardModifier.ControlModifier|qt.KeyboardModifier.ShiftModifier)
    assert any(abs(x-start)<.03 for x in w.markers) and any(abs(x-end)<.03 for x in w.markers)
    QTest.keyClick(w,qt.Key.Key_G,qt.KeyboardModifier.ControlModifier);assert w.marker_mode
    QTest.keyClick(w,qt.Key.Key_G,qt.KeyboardModifier.ControlModifier);assert not w.marker_mode
    QTest.keyClick(w,qt.Key.Key_L,qt.KeyboardModifier.ControlModifier);assert w.loop_enabled
    QTest.keyClick(w,qt.Key.Key_Space,qt.KeyboardModifier.ControlModifier);assert w.is_playing
    w.stream.tick();assert w.current_time>start
    QTest.keyClick(w,qt.Key.Key_Space);assert not w.is_playing
    QTest.keyClick(w,qt.Key.Key_Space);assert w.is_playing
    QTest.keyClick(w,qt.Key.Key_Space,qt.KeyboardModifier.AltModifier);assert not w.is_playing
    # The original Shift-drag moves the whole selection without changing width.
    mid=(start+end)/2;delta=w.duration*.09
    event(QEvent.Type.GraphicsSceneMousePress,mid,mods=Qt.KeyboardModifier.ShiftModifier)
    event(QEvent.Type.GraphicsSceneMouseMove,mid+delta,mods=Qt.KeyboardModifier.ShiftModifier)
    event(QEvent.Type.GraphicsSceneMouseRelease,mid+delta,mods=Qt.KeyboardModifier.ShiftModifier)
    assert abs((w.play_end-w.play_start)-(end-start))<.03
    assert abs(w.play_start-(start+delta))<.03
    old_len=len(w.waveform_data)
    QTest.keyClick(w,qt.Key.Key_X,qt.KeyboardModifier.ControlModifier);assert len(w.waveform_data)<old_len
    QTest.keyClick(w,qt.Key.Key_Z,qt.KeyboardModifier.ControlModifier);assert len(w.waveform_data)==old_len
    QTest.keyClick(w,qt.Key.Key_Z,qt.KeyboardModifier.ControlModifier|qt.KeyboardModifier.ShiftModifier);assert len(w.waveform_data)<old_len
    QTest.keyClick(w,qt.Key.Key_Z,qt.KeyboardModifier.ControlModifier);assert len(w.waveform_data)==old_len
    # Wheel pan uses exact real navigation controller (full data limits tested separately).
    vb.setXRange(1, min(2,w.duration),padding=0)
    before=vb.viewRange()[0][0]
    class Wheel:
        def modifiers(self): return Qt.KeyboardModifier.ShiftModifier
        def delta(self): return -120
    w.navigation_controller.zoom_or_pan(Wheel())
    assert vb.viewRange()[0][0]>before
    # Middle click uses the unchanged seek-and-play controller.
    vb.setXRange(0,w.duration,padding=0)
    event(QEvent.Type.GraphicsSceneMousePress,w.duration*.6,button=Qt.MouseButton.MiddleButton)
    assert w.is_playing and abs(w.current_time-w.duration*.6)<.04
    w.stop_and_reset()
    # Shortcut route for export/save uses the native handlers against the
    # temporary SQLite and synthetic fixture, not a production service.
    from unittest.mock import patch
    export_start=w.duration*.72; export_end=w.duration*.86
    event(QEvent.Type.GraphicsSceneMousePress,export_start)
    event(QEvent.Type.GraphicsSceneMouseMove,export_end)
    event(QEvent.Type.GraphicsSceneMouseRelease,export_end)
    assert w.region is not None and w.play_end>w.play_start
    with patch.object(QMessageBox,"information",return_value=QMessageBox.StandardButton.Ok):
        QTest.keyClick(w,qt.Key.Key_E,qt.KeyboardModifier.ControlModifier)
    assert (stack.sandbox.root/"SMPL_0001.wav").is_file()
    with patch("frontend.sample_gui.waveform.waveform_save.SaveWaveformDialog") as dialog:
        dialog.return_value.choice.return_value=(False,"fixture_copy")
        QTest.keyClick(w,qt.Key.Key_S,qt.KeyboardModifier.ControlModifier)
    assert (stack.sandbox.root/"fixture_copy.wav").is_file()
    # Scope guard must reject a write even if an absolute target was typed.
    try:
        stack.sandbox.sf.write(PROJECT/"should-not-exist.wav",w.waveform_data,w.sample_rate)
    except PermissionError:
        pass
    else:
        raise AssertionError("lab output guard failed")
    print("NATIVE_INPUT_SMOKE_OK",flush=True)
