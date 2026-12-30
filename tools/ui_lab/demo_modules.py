"""Interactive visual demos of Break and Stems (not DSP or audio generation)."""
from __future__ import annotations

import math
import random
from PySide6.QtCore import Qt,QRectF,QPointF,QSize,Signal,QTimer
from PySide6.QtGui import QPainter,QColor,QPen,QPainterPath
from PySide6.QtWidgets import (QWidget,QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QTabWidget,
    QComboBox,QSpinBox,QDoubleSpinBox,QScrollArea,QDial,QCheckBox,QSizePolicy)
from smooth import SmoothButton,RoundedFrame
from hit_marking import HitMarker,SHORT,COLORS

def label(text,name=""):
    w=QLabel(text);w.setObjectName(name);return w
def btn(text,name="",check=False):
    w=SmoothButton(text);w.setObjectName(name);w.setCheckable(check);w.setMinimumHeight(26);return w
def field(label_text,widget):
    w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(0,0,0,0);l.setSpacing(2)
    l.addWidget(label(label_text,"eyebrow"));l.addWidget(widget);return w
class DemoCombo(QComboBox):
    def paintEvent(self,event):
        super().paintEvent(event)
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setPen(QPen(QColor("#444444"),1.4));x=self.width()-13;y=self.height()/2
        p.drawLine(QPointF(x-4,y-2),QPointF(x,y+2));p.drawLine(QPointF(x,y+2),QPointF(x+4,y-2));p.end()

def combo(items):
    w=DemoCombo();w.addItems(items);w.setMinimumHeight(26);return w
def hrow(*widgets):
    l=QHBoxLayout();l.setSpacing(5);l.setContentsMargins(0,0,0,0)
    for w in widgets:
        if w is None:l.addStretch()
        else:l.addWidget(w)
    return l

class MiniWave(QWidget):
    sliceClicked=Signal(int)
    """Schematic waveform: deterministic pixel geometry, no sound or audio data."""
    def __init__(self,seed=1,color="#388267",dark=False,slices=0,height=32,shape=""):
        super().__init__();self.seed=seed;self.color=color;self.dark=dark;self.slices=slices;self.shape=shape
        self.setMinimumHeight(height);self.setMaximumHeight(height);self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        self.selection=-1;self.progress=0;self.hit_classes=[];self.flash_index=-1
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r=QRectF(.5,.5,self.width()-1,self.height()-1)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor("#1c1c1c" if self.dark else "#f2f4f3"));p.drawRoundedRect(r,5,5)
        if self.width()<12:p.end();return
        rng=random.Random(self.seed);n=max(80,self.width()//2)
        env=[]
        for i in range(n):
            t=i/max(1,n-1)
            transient=math.exp(-((t*max(1,self.slices or 7))%1)*5)
            if self.shape=="Voix":v=(.12+.64*abs(math.sin(t*13.4+self.seed))*abs(math.sin(t*5.1)))*(.6+.4*rng.random())
            elif self.shape=="Bass":v=(.15+.6*abs(math.sin(t*24+self.seed)))*(.75+.25*rng.random())
            elif self.shape=="Autres":v=(.14+.43*abs(math.sin(t*35+self.seed)))*(.4+.6*rng.random())
            elif self.shape=="Drums":v=(.065+.86*transient)*(.65+.35*rng.random())
            else:v=(.09+.78*transient)*(.55+.45*rng.random())*(.5+.45*abs(math.sin(i*.14+self.seed)))
            env.append(v)
        margin=5;mid=self.height()/2;ampl=max(1,(self.height()-6)/2);span=self.width()-10
        path=QPainterPath()
        for i,a in enumerate(env):
            x=margin+span*i/max(1,n-1);y=mid-ampl*a
            if i==0:path.moveTo(x,y)
            else:path.lineTo(x,y)
        for i in range(n-1,-1,-1):path.lineTo(margin+span*i/max(1,n-1),mid+ampl*env[i])
        path.closeSubpath();p.setBrush(QColor("#e9e9e9" if self.dark else self.color));p.drawPath(path)
        if self.slices:
            for i in range(1,self.slices):
                x=margin+span*i/self.slices;p.setPen(QPen(QColor("#729881"),1));p.drawLine(int(x),3,int(x),self.height()-3)
            if self.selection>=0:
                x=margin+span*self.selection/self.slices;p.fillRect(QRectF(x,2,span/self.slices,self.height()-4),QColor(255,215,100,95))
        # The compact badge strip is descriptive only; all category edits
        # stay in the table. Hide labels if there is not enough room per slice.
        if self.slices and self.hit_classes and span/self.slices>=30:
            font=p.font();font.setPixelSize(11);font.setWeight(font.Weight.Medium);p.setFont(font)
            for i,k in enumerate(self.hit_classes):
                if not k:continue
                x=margin+span*i/self.slices+3;code=SHORT[k]
                width=max(19,p.fontMetrics().horizontalAdvance(code)+9)
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(COLORS[k]));p.drawRoundedRect(QRectF(x,3,width,17),8,8)
                p.setPen(QColor("#ffffff"));p.drawText(QRectF(x,3,width,17),Qt.AlignmentFlag.AlignCenter,code)
        if self.slices and 0<=self.flash_index<self.slices:
            x=margin+span*self.flash_index/self.slices
            p.setPen(QPen(QColor("#f8d96e"),2.4));p.drawLine(int(x),2,int(x),self.height()-3)
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor("#f8d96e"));p.drawEllipse(QPointF(x+1.5, self.height()-7),3,3)
        if self.progress>0:
            x=margin+span*self.progress;p.setPen(QPen(QColor("#bd4d50"),1.5));p.drawLine(int(x),2,int(x),self.height()-3)
        p.end()
    def mousePressEvent(self,event):
        if self.slices:
            self.selection=max(0,min(self.slices-1,int(event.position().x()/max(1,self.width())*self.slices)))
            self.sliceClicked.emit(self.selection)
        else:self.progress=max(0.,min(1.,event.position().x()/max(1,self.width())))
        self.update()

class Knob(QDial):
    def __init__(self,value):
        super().__init__();self.setRange(0,100);self.setValue(value);self.default=value;self._start=None
        self.setFixedSize(38,38);self.setCursor(Qt.CursorShape.SizeVerCursor);self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setToolTip("Glisser verticalement · double-clic pour réinitialiser")
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect=QRectF(5,5,self.width()-10,self.height()-10)
        track=QPen(QColor("#dadada"),2.4,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap)
        p.setPen(track);p.drawArc(rect,225*16,-270*16)
        p.setPen(QPen(QColor("#388267"),2.4,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.drawArc(rect,225*16,-round(270*16*self.value()/100))
        p.setPen(QColor("#111111"));f=p.font();f.setPixelSize(11);p.setFont(f)
        p.drawText(QRectF(0,0,self.width(),self.height()),Qt.AlignmentFlag.AlignCenter,str(self.value()));p.end()
    def mousePressEvent(self,e):
        self._start=(e.position().y(),self.value());e.accept()
    def mouseMoveEvent(self,e):
        if self._start is not None:self.setValue(round(self._start[1]+(self._start[0]-e.position().y())*1.25));e.accept()
    def mouseReleaseEvent(self,e):self._start=None;e.accept()
    def mouseDoubleClickEvent(self,e):self.setValue(self.default);e.accept()
    def wheelEvent(self,e):e.ignore()

class KnobBank(QWidget):
    def __init__(self,params):
        super().__init__();self.params=params;self.knobs={};self.cells=[];self.cols=0
        self.grid=QGridLayout(self);self.grid.setContentsMargins(0,0,0,0);self.grid.setSpacing(6);self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignTop)
        for name,value in params:
            cell=QWidget();cell.setFixedWidth(64);l=QVBoxLayout(cell);l.setContentsMargins(0,0,0,0);l.setSpacing(0)
            k=Knob(value);caption=label(name,"muted");caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
            l.addWidget(caption);l.addWidget(k,0,Qt.AlignmentFlag.AlignHCenter)
            self.cells.append(cell);self.knobs[name]=k
        self.reflow()
    def reflow(self):
        cols=max(3,min(12,self.width()//65))
        if cols==self.cols:return
        self.cols=cols
        for i,c in enumerate(self.cells): self.grid.addWidget(c,i//cols,i%cols)
    def resizeEvent(self,e):super().resizeEvent(e);self.reflow()

class Pattern(QWidget):
    """Anchor / lock / hit visual grid. No sequenced audio is rendered."""
    COLORS={"K":"#b94c4c","S":"#b67934","H":"#358583","G":"#7461a8","—":"#e9e9e9"}
    def __init__(self):
        super().__init__();self.hits=[];self.anchors=set();self.locks=set();self.playhead=-1
        self.setMinimumHeight(110);self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        self.make(16,7)
    def make(self,n,seed):
        rng=random.Random(seed);old=list(self.hits);self.hits=[]
        for i in range(n):
            if i in self.locks and i<len(old):self.hits.append(old[i]);continue
            self.hits.append(rng.choices(["K","S","H","G","—"],weights=[3,3,5,2,1])[0])
        self.anchors={i for i in self.anchors if i<n};self.locks={i for i in self.locks if i<n}
        self.setMinimumWidth(max(320,35+n*19));self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setFont(self.font())
        n=len(self.hits);cw=(self.width()-35)/max(1,n);rh=26
        for r,title in enumerate(("Anc","Lock","Hit")):
            p.setPen(QColor("#626262"));p.drawText(QRectF(0,18+r*rh,32,rh),Qt.AlignmentFlag.AlignCenter,title)
        for i,hit in enumerate(self.hits):
            x=35+i*cw
            p.setPen(QColor("#666666"));p.drawText(QRectF(x,0,cw,18),Qt.AlignmentFlag.AlignCenter,str(i+1))
            for r in range(3):
                active=(i in self.anchors if r==0 else i in self.locks if r==1 else hit!="—")
                bg=("#111111" if active else "#ededed") if r<2 else self.COLORS[hit]
                rect=QRectF(x+1.5,19+r*rh,cw-3,rh-3)
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(bg));p.drawRoundedRect(rect,4,4)
                p.setPen(QColor("#ffffff" if active else "#777777"))
                p.drawText(rect,Qt.AlignmentFlag.AlignCenter,("●" if r==0 else "✓") if active and r<2 else (hit if r==2 else ""))
                if i==self.playhead and r==2:
                    p.setPen(QPen(QColor("#111111"),1.5));p.setBrush(Qt.BrushStyle.NoBrush);p.drawRoundedRect(rect,4,4)
        p.end()
    def mousePressEvent(self,e):
        if e.position().x()<35:return
        i=int((e.position().x()-35)/((self.width()-35)/len(self.hits)))
        r=int((e.position().y()-18)/26)
        if not 0<=i<len(self.hits):return
        target=self.anchors if r==0 else self.locks if r==1 else None
        if target is not None:
            if i in target:target.remove(i)
            else:target.add(i)
            self.update()

class BreakDemo(QWidget):
    rendered=Signal(int)
    def __init__(self,fixture_id,source_lookup,duration_lookup,audition=None):
        super().__init__();self.fixture_id=fixture_id;self.source_lookup=source_lookup;self.duration_lookup=duration_lookup;self.source_index=1;self.seed=7;self.setAcceptDrops(True)
        root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(5)
        self.source=label("Percussion 02 · aperçu fictif","section");root.addWidget(self.source)
        self.wave=MiniWave(9,dark=True,slices=8,height=72);root.addWidget(self.wave)
        self.tabs=QTabWidget();self.tabs.setDocumentMode(True);self.tabs.tabBar().setDrawBase(False);root.addWidget(self.tabs,1)
        # Reproduce the original tool's broad modes and control families.
        cut=QWidget();cl=QVBoxLayout(cut);cl.setContentsMargins(2,2,2,2);cl.setSpacing(6)
        self.hit_marker=HitMarker(combo,1,duration_lookup(1),audition);cl.addWidget(self.hit_marker,1)
        self.hit_marker.selectionChanged.connect(self.mark_slice);self.mark_slice(0)
        self.wave.hit_classes=[0]*8;self.hit_marker.labelChanged.connect(self.mark_class)
        self.hit_marker.previewed.connect(self.flash_hit);self.hit_marker.previewEnded.connect(lambda:self.flash_hit(-1))
        self.wave.sliceClicked.connect(lambda i:(self.tabs.setCurrentIndex(0),self.hit_marker.select(i,True)))
        tempo=QWidget();tl=QVBoxLayout(tempo);tl.setContentsMargins(2,2,2,2)
        bpm=QDoubleSpinBox();bpm.setRange(40,300);bpm.setValue(170);tl.addLayout(hrow(field("Tempo source",bpm),field("Grille",combo(["1/16","1/8","1/32"])),None))
        tl.addWidget(label("Quantification · synchronisation fictive","muted"));tl.addStretch()
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame)
        g=QWidget();gl=QVBoxLayout(g);gl.setContentsMargins(2,3,2,3);gl.setSpacing(7)
        actions=QHBoxLayout();actions.setContentsMargins(0,0,0,0);actions.setSpacing(5)
        self.generate=btn("Générer","primary");self.preview=btn("▶  Preview",check=True);self.render=btn("Artefact")
        actions.addWidget(self.generate);actions.addWidget(self.preview);actions.addWidget(self.render);actions.addStretch();gl.addLayout(actions)
        self.mode=combo(["Classic","Hybrid"]);self.profile=combo(["Safe","Musical","Destructive"]);self.profile.setCurrentText("Musical")
        self.fill=combo(["Auto","Ghost + Hat","Ruff","Double kick","Dense","Silence drop"])
        self.bars=QSpinBox();self.bars.setRange(1,4);self.bars.setValue(1);self.bars.setMaximumWidth(100)
        self.bpm=QDoubleSpinBox();self.bpm.setRange(40,300);self.bpm.setDecimals(0);self.bpm.setValue(190);self.bpm.setMaximumWidth(100)
        f=QGridLayout();f.setContentsMargins(0,0,0,0);f.setSpacing(5)
        for i,(name,control) in enumerate((("Moteur",self.mode),("Profil",self.profile),("Fill",self.fill),("Bars",self.bars),("BPM",self.bpm))):f.addWidget(field(name,control),i//3,i%3)
        gl.addLayout(f)
        self.pattern=Pattern();p_scroll=QScrollArea();p_scroll.setFrameShape(QFrame.Shape.NoFrame);p_scroll.setWidgetResizable(True)
        p_scroll.setWidget(self.pattern);p_scroll.setFixedHeight(128)
        gl.addWidget(label("Pattern final · Anchor / Lock / Hit","eyebrow"));gl.addWidget(p_scroll)
        self.controls=QTabWidget();self.controls.setDocumentMode(True);self.controls.tabBar().setDrawBase(False)
        self.groove=KnobBank([("Energy",55),("Kick",60),("Snare",70),("Hats",60),("Ghosts",25),("Velocity",50),("Swing",0),("Anti-rpt",60),("Breath",35),("Position",0),("Sequences",0),("Motifs",0)])
        self.variations=KnobBank([("Fill",35),("Rpt dens.",0),("Rpt span",15),("Rpt rate",35),("Reverse",0),("Roll",0),("Roll span",20),("Roll cont.",55),("Stretch",0),("Str. span",35),("Str. amt.",80)])
        self.controls.addTab(self.groove,"Groove");self.controls.addTab(self.variations,"Variations")
        pitch=QWidget();pl=QVBoxLayout(pitch);pl.setContentsMargins(2,2,2,2)
        pl.addLayout(hrow(field("Mode",combo(["Off","Random","Sequence","Curve"])),field("Scope",combo(["Snare","All"]))))
        pl.addLayout(hrow(field("Scale",combo(["Chromatic","Minor","Major","Pentatonic"])),field("Rate",combo(["Every hit","Every 2","Every bar"]))))
        pl.addWidget(KnobBank([("Amount",0)]));pl.addStretch()
        render=QWidget();rl=QVBoxLayout(render);rl.setContentsMargins(2,2,2,2)
        rl.addWidget(KnobBank([("Gate",100)]));rl.addLayout(hrow(QCheckBox("Mono choke"),field("Tail",combo(["Cut","Ping pong","Reverse"])),None));rl.addStretch()
        motifs=QWidget();ml=QVBoxLayout(motifs);ml.setContentsMargins(2,2,2,2);ml.addWidget(label("Motifs · 8 pas","muted"));ml.addLayout(hrow(*[btn(str(i+1),check=True) for i in range(8)]));ml.addStretch()
        self.controls.addTab(pitch,"Pitch");self.controls.addTab(render,"Rendu");self.controls.addTab(motifs,"Motifs")
        self.controls.setMinimumHeight(155);gl.addWidget(self.controls)
        gl.addWidget(label("Simulation visuelle · pas de génération audio réelle","muted"));gl.addStretch()
        scroll.setWidget(g)
        self.tabs.addTab(cut,"Découpage");self.tabs.addTab(tempo,"Tempo");self.tabs.addTab(scroll,"Générateur")
        self.tabs.setCurrentIndex(2)
        self.tabs.currentChanged.connect(self.cut_tab_changed)
        self.generate.clicked.connect(self.regenerate);self.bars.valueChanged.connect(self.regenerate)
        self.preview.toggled.connect(self.toggle_preview);self.render.clicked.connect(lambda:self.rendered.emit(self.source_index))
        self.timer=QTimer(self);self.timer.setInterval(90);self.timer.timeout.connect(self.tick)
    def cut_tab_changed(self,index):
        if index==0:QTimer.singleShot(0,self.hit_marker.table.setFocus)
        else:self.hit_marker.stop()
    def mark_class(self,i,k):
        self.wave.hit_classes[i]=k;self.wave.update()
    def flash_hit(self,i):
        self.wave.flash_index=i;self.wave.update()
    def mark_slice(self,i):
        self.wave.selection=i;self.wave.update()
    def stop_preview(self):
        self.preview.setChecked(False);self.hit_marker.stop()
    def regenerate(self,*_):
        self.seed+=1;self.pattern.make(16*self.bars.value(),self.seed)
    def toggle_preview(self,on):
        if on:self.timer.start()
        else:self.timer.stop();self.pattern.playhead=-1;self.pattern.update()
    def tick(self):
        self.pattern.playhead=(self.pattern.playhead+1)%max(1,len(self.pattern.hits));self.pattern.update()
    def set_source(self,i):
        self.source_index=i;name,dur,_=self.source_lookup(i)
        self.hit_marker.source=i;self.hit_marker.duration=self.duration_lookup(i)
        for j in range(8):self.hit_marker.table.item(j,1).setText(f"{j*self.hit_marker.duration/8:.2f} s")
        self.source.setText(f"{name} · {dur} · source fictive");self.wave.seed=i+29;self.wave.update();self.regenerate()
    def dragEnterEvent(self,e):
        if self.fixture_id(e.mimeData()) is not None:e.acceptProposedAction()
        else:e.ignore()
    def dragMoveEvent(self,e):
        if self.fixture_id(e.mimeData()) is not None:e.acceptProposedAction()
        else:e.ignore()
    def dropEvent(self,e):
        i=self.fixture_id(e.mimeData())
        if i is None:e.ignore();return
        self.set_source(i);e.acceptProposedAction()
