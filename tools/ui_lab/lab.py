"""SampleRod UI Lab — pure Qt, no real data, audio devices or settings."""
from __future__ import annotations
import argparse
import math
import random
import sys
import time
from pathlib import Path

START = time.perf_counter()
from PySide6.QtCore import Qt, QTimer, QSize, QRectF
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QIcon, QPainter, QPen,
                           QPixmap, QShortcut, QKeySequence)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QWidget, QFrame, QHBoxLayout,
    QVBoxLayout, QLabel, QPushButton, QListWidget, QLineEdit, QSizePolicy)

ROOT = Path(__file__).resolve().parent
ITEMS = [
    ("Texture 01", "00:12", "Ambiance"),
    ("Percussion 02", "00:04", "Drums"),
    ("Voix 03", "00:23", "Voix"),
    ("Texture 04", "00:08", "Ambiance"),
    ("Percussion 05", "00:06", "Drums"),
    ("Ensemble 06", "00:16", "Ensembles"),
]
ICONS = {
    "play": '<path d="M9 5l11 7-11 7z" fill="{ink}" stroke="none"/>',
    "pause": '<path d="M9 5v14m6-14v14"/>',
    "loop": '<path d="M4 10V7h13l-3-3m3 3-3 3M20 14v3H7l3-3m-3 3 3 3"/>',
    "prev": '<path d="M15 5l-7 7 7 7"/>',
    "next": '<path d="M9 5l7 7-7 7"/>',
    "cut": '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M8 8l12 12M8 16L20 4"/>',
    "zoom+": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15 15l5 5M7 10.5h7m-3.5-3.5v7"/>',
    "zoom-": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15 15l5 5M7 10.5h7"/>',
    "check": '<path d="M5 12l4 4L19 6"/>',
    "star": '<path d="M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z"/>',
}
def icon(name, ink="#111111"):
    body = ICONS[name].format(ink=ink)
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="'+ink+'" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'+body+'</svg>')
    renderer = QSvgRenderer(svg.encode())
    pix = QPixmap(48, 48)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix); renderer.render(painter); painter.end()
    return QIcon(pix)

def label(text, name=""):
    w = QLabel(text)
    w.setObjectName(name)
    return w

def row(*widgets, gap=8):
    layout = QHBoxLayout(); layout.setSpacing(gap)
    for w in widgets:
        if w is None: layout.addStretch()
        else: layout.addWidget(w)
    return layout

def card():
    w = QFrame(); w.setObjectName("card")
    layout = QVBoxLayout(w); layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(14)
    return w, layout

def pill(text, name="", check=False):
    w = QPushButton(text); w.setObjectName(name); w.setCheckable(check)
    w.setMinimumHeight(40); w.setCursor(Qt.CursorShape.PointingHandCursor)
    return w

class Circle(QPushButton):
    def __init__(self, symbol, hint, check=False):
        super().__init__()
        self.symbol = symbol
        self.setObjectName("icon"); self.setFixedSize(40,40)
        self.setIconSize(QSize(21,21)); self.setCheckable(check)
        self.setToolTip(hint); self.setAccessibleName(hint)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self.refresh); self.refresh()
    def refresh(self):
        self.setIcon(icon(self.symbol, "#ffffff" if self.isChecked() else "#111111"))
    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "symbol"): self.refresh()

class Wave(QWidget):
    """Schematic waveform: no decoding or playback of real samples."""
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(165); self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.start, self.end, self.playhead = .19, .65, .19
        self.zoom=1.; self.pan=0.; self.drag=None; self.x0=0.; self.pan0=0.
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.generate(0)
    def generate(self, index):
        rng = random.Random(120+index)
        self.values = [(.15+.65*abs(math.sin(i*.027+index)))*
                       (.16+.84*rng.random())*(.5+.5*abs(math.sin(i*.11)))
                       for i in range(1200)]
        self.start,self.end,self.playhead=.19,.65,.19
        self.zoom=1.; self.pan=0.; self.update()
    def x(self,t): return 12+(t-self.pan)*self.zoom*(self.width()-24)
    def t(self,x): return max(0.,min(1., self.pan+(x-12)/(max(1,self.width()-24)*self.zoom)))
    def scale(self, factor):
        center=self.pan+.5/self.zoom
        self.zoom=max(1.,min(8.,self.zoom*factor))
        self.pan=max(0.,min(1.-1/self.zoom,center-.5/self.zoom))
        self.update()
    def paintEvent(self,event):
        p=QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r=QRectF(1,1,self.width()-2,self.height()-2)
        p.setPen(QPen(QColor("#dedede"),1)); p.setBrush(QColor("#f8f8f8")); p.drawRoundedRect(r,12,12)
        p.setClipRect(QRectF(12,9,self.width()-24,self.height()-18))
        mid=self.height()/2; h=(self.height()-52)/2
        for n in range(9):
            x=self.x(n/8)
            p.setPen(QPen(QColor("#e4e4e4"),1)); p.drawLine(int(x),12,int(x),self.height()-15)
        left,right=self.x(self.start),self.x(self.end)
        p.fillRect(QRectF(left,10,right-left,self.height()-20), QColor("#fff0bc"))
        for px in range(14,self.width()-12,3):
            idx=min(1199,int(self.t(px)*1199)); a=h*self.values[idx]
            p.setPen(QPen(QColor("#262626" if self.start<=self.t(px)<=self.end else "#8b8b8b"),2))
            p.drawLine(px,int(mid-a),px,int(mid+a))
        for x in (left,right):
            p.setPen(QPen(QColor("#a87d17"),2)); p.drawLine(int(x),12,int(x),self.height()-12)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor("#a87d17")); p.drawRoundedRect(QRectF(x-4,10,8,22),3,3)
        p.setPen(QPen(QColor("#b94b50"),2)); p.drawLine(int(self.x(self.playhead)),12,int(self.x(self.playhead)),self.height()-12)
        p.end()
    def mousePressEvent(self,e):
        x=e.position().x(); self.x0=x; self.pan0=self.pan
        self.drag="start" if abs(x-self.x(self.start))<14 else "end" if abs(x-self.x(self.end))<14 else "pan"
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
    def mouseMoveEvent(self,e):
        x=e.position().x()
        if self.drag=="start": self.start=min(self.end-.01,self.t(x))
        elif self.drag=="end": self.end=max(self.start+.01,self.t(x))
        elif self.drag=="pan": self.pan=max(0.,min(1.-1/self.zoom,self.pan0-(x-self.x0)/(max(1,self.width()-24)*self.zoom)))
        self.update()
    def mouseReleaseEvent(self,e):
        self.drag=None; self.setCursor(Qt.CursorShape.OpenHandCursor)

class Lab(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SampleRod · Laboratoire visuel (simulation)")
        self.setMinimumSize(1024,760); self.resize(1240,780)
        layout=QVBoxLayout(self); layout.setContentsMargins(28,22,28,22); layout.setSpacing(20)
        heading=QVBoxLayout(); heading.setSpacing(2)
        heading.addWidget(label("ATELIER  /  LABORATOIRE VISUEL", "eyebrow"))
        heading.addWidget(label('SampleRod<span style="color:#c6a87c">.</span>', "title"))
        self.record=pill("●  Enregistrer", "record", True)
        self.record.toggled.connect(lambda x:self.record.setText("■  Arrêter" if x else "●  Enregistrer"))
        self.info=label("Simulation • aucun accès à la banque", "chip")
        top=QHBoxLayout(); top.addLayout(heading); top.addStretch(); top.addWidget(self.info,0,Qt.AlignmentFlag.AlignVCenter); top.addWidget(self.record,0,Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(top)
        content=QHBoxLayout(); content.setSpacing(18); layout.addLayout(content,1)
        library,l=card(); library.setMinimumWidth(230); library.setMaximumWidth(310)
        content.addWidget(library)
        l.addLayout(row(label("Réserve", "section"),None,label("6 sons","chip")))
        self.search=QLineEdit(); self.search.setPlaceholderText("Rechercher…"); l.addWidget(self.search)
        self.list=QListWidget(); self.list.addItems([i[0]+"   ·   "+i[1] for i in ITEMS]); l.addWidget(self.list,1)
        l.addWidget(label("Données fictives · aucune synchronisation","muted"))
        editor,e=card(); content.addWidget(editor,1)
        e.addLayout(row(label("À TRIER   /   01", "eyebrow"),None))
        self.title=label(ITEMS[0][0],"sampleTitle")
        self.meta=label("00:12  ·  WAV  ·  Ambiance","muted")
        self.prev=Circle("prev","Son précédent"); self.next=Circle("next","Son suivant")
        e.addLayout(row(self.title,None,self.prev,self.next))
        e.addWidget(self.meta)
        self.wave=Wave(); e.addWidget(self.wave,1)
        self.play=Circle("play","Écouter (simulation)",True)
        self.loop=Circle("loop","Boucle",True)
        self.minus=Circle("zoom-","Dézoomer"); self.plus=Circle("zoom+","Zoomer")
        self.cut=Circle("cut","Découper (simulation)")
        controls = QWidget(); controls.setFixedHeight(40); controls.setLayout(row(self.play,self.loop,None,self.minus,self.plus,self.cut)); controls.layout().setContentsMargins(0,0,0,0); e.addWidget(controls)
        line=QFrame(); line.setObjectName("separator"); e.addWidget(line)
        e.addLayout(row(label("Classer","section"),None,label("Un clic pour choisir","muted")))
        self.bins=[]
        bins=QHBoxLayout(); bins.setSpacing(8)
        for name in ("Voix","Drums","Ensembles","Autres"):
            b=pill(name,check=True); b.clicked.connect(lambda checked,b=b:self.choose_bin(b,checked)); self.bins.append(b); bins.addWidget(b)
        bins.addStretch(); e.addLayout(bins)
        self.keep=pill("Garder","keep",True); self.discard=pill("Écarter","discard",True)
        self.name=QLineEdit(); self.name.setPlaceholderText("Renommer le son…")
        self.save=pill("Valider","primary"); self.save.clicked.connect(self.rename)
        e.addLayout(row(self.name,self.save))
        self.status=label("Prêt · modifications fictives", "status")
        e.addLayout(row(self.status,None,self.discard,self.keep))
        self.keep.clicked.connect(lambda _:self.classify(True)); self.discard.clicked.connect(lambda _:self.classify(False))
        footer=label("F5 · recharger le style     |     Lecture et sélection simulées     |     Modifications sans effet sur SampleRod", "muted")
        layout.addWidget(footer)
        self.list.currentRowChanged.connect(self.select)
        self.search.textChanged.connect(self.filter)
        self.prev.clicked.connect(lambda:self.step(-1)); self.next.clicked.connect(lambda:self.step(1))
        self.minus.clicked.connect(lambda:self.wave.scale(1/1.5)); self.plus.clicked.connect(lambda:self.wave.scale(1.5))
        self.cut.clicked.connect(lambda:self.status.setText("Découpe simulée"))
        self.play.toggled.connect(self.set_play)
        self.timer=QTimer(self); self.timer.setInterval(30); self.timer.timeout.connect(self.tick)
        self.list.setCurrentRow(0)
        self.reload_style()
        self.style_timer=QTimer(self); self.style_timer.setInterval(500); self.style_timer.timeout.connect(self.check_style); self.style_timer.start()
        self.shortcut=QShortcut(QKeySequence("F5"),self); self.shortcut.activated.connect(self.reload_style)
    def reload_style(self):
        style=ROOT/"lab.qss"
        try:
            qss=style.read_text(encoding="utf-8")
            self.setStyleSheet(qss)
            self.style_mtime=style.stat().st_mtime_ns
        except OSError as exc: self.status.setText(str(exc))
    def check_style(self):
        try:
            if (ROOT/"lab.qss").stat().st_mtime_ns != self.style_mtime: self.reload_style()
        except OSError: pass
    def select(self,i):
        if i<0: return
        title,duration,category=ITEMS[i]
        self.title.setText(title); self.meta.setText(f"{duration}  ·  WAV  ·  {category}")
        self.name.setText(title); self.wave.generate(i)
        self.play.setChecked(False)
        self.keep.setChecked(False); self.discard.setChecked(False)
        for b in self.bins: b.setChecked(False)
        self.status.setText("Prêt · modifications fictives")
    def step(self,delta):
        current=self.list.currentRow()
        for i in range(current+delta, self.list.count() if delta>0 else -1,delta):
            if not self.list.item(i).isHidden(): self.list.setCurrentRow(i); return
    def filter(self,text):
        for i in range(self.list.count()):
            item=self.list.item(i); item.setHidden(text.casefold() not in item.text().casefold())
    def choose_bin(self,b,checked):
        for other in self.bins:
            if other is not b: other.setChecked(False)
        self.status.setText(f"Bin : {b.text()}" if checked else "Aucun bin")
    def rename(self):
        if self.name.text().strip(): self.title.setText(self.name.text().strip()); self.status.setText("Nom modifié · simulation")
    def classify(self,keep):
        (self.discard if keep else self.keep).setChecked(False)
        self.status.setText("Gardé · simulation" if keep else "Écarté · simulation")
        if not keep:
            index=self.list.currentRow(); QTimer.singleShot(170,lambda:self.step(1) if self.list.currentRow()==index and self.discard.isChecked() else None)
    def set_play(self,active):
        self.play.symbol="pause" if active else "play"; self.play.refresh()
        if active:
            if not self.wave.start<=self.wave.playhead<self.wave.end: self.wave.playhead=self.wave.start
            self.timer.start()
        else: self.timer.stop()
    def tick(self):
        w=self.wave; w.playhead+=.004
        if w.playhead>=w.end:
            w.playhead=w.start
            if not self.loop.isChecked(): self.play.setChecked(False)
        w.update()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--smoke",action="store_true")
    parser.add_argument("--screenshot",type=Path)
    args=parser.parse_args()
    app=QApplication(sys.argv[:1]); app.setStyle("Fusion")
    for path in (ROOT/"fonts").glob("*.ttf"): QFontDatabase.addApplicationFont(str(path))
    family="Space Grotesk" if "Space Grotesk" in QFontDatabase.families() else "Segoe UI"
    app.setFont(QFont(family,11))
    w=Lab(); w.show()
    def ready():
        print(f"UI_READY {time.perf_counter()-START:.3f}s | font={family}",flush=True)
        if args.smoke:
            assert w.list.count()==6
            assert w.play.width()==w.play.height()==40
            w.next.click(); assert w.list.currentRow()==1
            w.loop.click(); w.play.click(); assert w.timer.isActive()
            w.wave.playhead=w.wave.end; w.tick(); assert w.timer.isActive()
            w.play.click(); assert not w.timer.isActive()
            w.plus.click(); assert w.wave.zoom>1
            w.bins[1].click(); assert w.bins[1].isChecked()
            w.bins[0].click(); assert not w.bins[1].isChecked()
            w.name.setText("Essai"); w.save.click(); assert w.title.text()=="Essai"
            w.list.setCurrentRow(0)
            print("SMOKE_OK",flush=True)
        if args.screenshot: w.grab().save(str(args.screenshot))
        if args.smoke or args.screenshot: app.quit()
    QTimer.singleShot(0,ready)
    return app.exec()
if __name__=="__main__":
    sys.exit(main())
