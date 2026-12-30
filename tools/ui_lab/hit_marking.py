"""Keyboard-first hit marking for the isolated visual lab."""
from __future__ import annotations

from PySide6.QtCore import Qt,QEvent,Signal,QTimer
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QTableWidget,QTableWidgetItem,
    QHeaderView,QAbstractItemView,QComboBox,QSizePolicy)
from smooth import SmoothButton

# Original SampleRod manual-hit catalogue with the same abbreviations.
KINDS=("À marquer","Kick","Kick ghost","Snare","Snare ghost","Snare ruff","Clap","Closed hat","Open hat","Crash","Ride","Tom","Perc")
SHORT=("·","K","Kg","S","Sg","Rf","C","HC","HO","Cr","Rd","T","P")
COLORS=("#777777","#b94448","#aa5c5b","#ae6c24","#a16a38","#9a7541","#9e7b20","#2c8585","#237e80","#8462b4","#7058a2","#427fb2","#39758f")
KEY_KINDS={Qt.Key.Key_A:1,Qt.Key.Key_Z:3,Qt.Key.Key_E:7,Qt.Key.Key_R:4}

class HitAudition:
    """Isolated, original, non-musical percussion test signals; never accesses the bank."""
    def __init__(self,sandbox,enabled):
        self.sandbox=sandbox;self.enabled=enabled;self.paths={};self.playing=False
    def play(self,source,index):
        if not self.enabled:return False
        import winsound
        key=(source,index)
        try:
            if key not in self.paths:
                self.sandbox.initialize();np=self.sandbox.np
                sr=24000;t=np.arange(round(sr*.20),dtype=np.float32)/sr
                rng=np.random.default_rng(source*101+index+17);noise=rng.uniform(-1,1,len(t))
                # Distinct unsequenced test transients, independent of assigned labels.
                variant=(index*3+source)%4
                if variant==0:raw=np.sin(2*np.pi*(78*t+35*(1-np.exp(-35*t))/35))*np.exp(-22*t)
                elif variant==1:raw=(.7*noise+.3*np.sin(2*np.pi*160*t))*np.exp(-33*t)
                elif variant==2:raw=np.diff(noise,prepend=0)*np.exp(-65*t)*.65
                else:raw=(noise*.65+np.sin(2*np.pi*220*t)*.35)*np.exp(-48*t)*.6
                raw=raw*np.minimum(1,t/.003)*.12
                path=self.sandbox.root/f"hit-test-{source}-{index}.wav"
                self.sandbox.sf.write(path,raw.astype(np.float32),sr,subtype="PCM_16")
                self.paths[key]=str(path)
            winsound.PlaySound(self.paths[key],winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
            self.playing=True;return True
        except (RuntimeError,OSError,ImportError):return False
    def stop(self):
        if self.playing:
            import winsound
            winsound.PlaySound(None,0);self.playing=False

class HitMarker(QWidget):
    previewed=Signal(int)
    selectionChanged=Signal(int)
    labelChanged=Signal(int,int)
    previewEnded=Signal()
    def __init__(self,combo_factory,source=1,duration=4,audition=None):
        super().__init__();self.source=source;self.duration=duration;self.audition=audition
        self.preview_count=0;self.last_preview=-1;self.combos=[];self.class_buttons=[];self._selecting=False
        root=QVBoxLayout(self);root.setContentsMargins(2,2,2,2);root.setSpacing(5)
        header=QHBoxLayout();title=QLabel("Marquage des hits");title.setObjectName("section");header.addWidget(title);header.addStretch()
        self.counter=QLabel("0 / 8");self.counter.setObjectName("chip");header.addWidget(self.counter);root.addLayout(header)
        help=QLabel("↑ ↓  parcourir & écouter  ·  ← →  type  ·  Espace  réécouter")
        help.setWordWrap(True);help.setObjectName("muted");root.addWidget(help)
        keys=QLabel("A  Kick     Z  Snare     E  Closed hat     R  Snare ghost")
        keys.setWordWrap(True);keys.setObjectName("muted");root.addWidget(keys)
        self.table=QTableWidget(8,5);self.table.setObjectName("hitTable")
        self.table.setHorizontalHeaderLabels(["Hit","Temps","Type","Classes rapides",""])
        self.table.verticalHeader().hide();self.table.setAlternatingRowColors(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.table.setShowGrid(False);self.table.setMinimumHeight(140);self.table.setMaximumWidth(1000);self.table.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        head=self.table.horizontalHeader();head.setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents);head.setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents);head.setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch);head.setSectionResizeMode(3,QHeaderView.ResizeMode.Fixed);self.table.setColumnWidth(3,342);head.setSectionResizeMode(4,QHeaderView.ResizeMode.Fixed);self.table.setColumnWidth(4,34)
        for i in range(8):
            self.table.setRowHeight(i,33)
            self.table.setItem(i,0,QTableWidgetItem(f"{i+1:02}"))
            self.table.setItem(i,1,QTableWidgetItem(f"{i*duration/8:.2f} s"))
            c=combo_factory(KINDS);c.setAccessibleName(f"Type du hit {i+1}");self.combos.append(c)
            c.currentIndexChanged.connect(lambda _,i=i:self.changed(i));c.installEventFilter(self)
            self.table.setCellWidget(i,2,c)
            selector=QWidget();buttons=QHBoxLayout(selector);buttons.setContentsMargins(2,0,2,0);buttons.setSpacing(2);row_buttons=[]
            for k,short in enumerate(SHORT[1:],1):
                b=SmoothButton(short);b.setObjectName("hitClass");b.setProperty("hitColor",COLORS[k]);b.setCheckable(True)
                b.setFixedSize(24 if len(short)==1 else 28,25);b.setFocusPolicy(Qt.FocusPolicy.NoFocus);b.setToolTip(KINDS[k]);b.setAccessibleName(f"Hit {i+1} : {KINDS[k]}")
                b.clicked.connect(lambda _,i=i,k=k:self.choose_class(i,k));buttons.addWidget(b);row_buttons.append(b)
            buttons.addStretch(1);self.class_buttons.append(row_buttons);self.table.setCellWidget(i,3,selector)
            play=SmoothButton("▶");play.setObjectName("icon");play.setFixedSize(26,26);play.setToolTip(f"Écouter le hit {i+1}")
            play.clicked.connect(lambda _,i=i:self.select(i,True));play.installEventFilter(self);self.table.setCellWidget(i,4,play)
        table_row=QHBoxLayout();table_row.setContentsMargins(0,0,0,0);table_row.addWidget(self.table,1);table_row.addStretch(0);root.addLayout(table_row,1)
        self.status=QLabel("Cliquer sur un hit ou utiliser les flèches.");self.status.setObjectName("muted");self.status.setWordWrap(True);root.addWidget(self.status)
        self.table.installEventFilter(self);self.table.viewport().installEventFilter(self)
        self.table.currentCellChanged.connect(self.row_changed)
        self.table.setColumnHidden(3,True)
        self.select(0,False)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(240);self.timer.timeout.connect(self.end_preview)
    def row_changed(self,row,col,old_row,old_col):
        if row>=0 and not self._selecting:
            self.selectionChanged.emit(row)
            if row!=old_row:self.preview(row)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        # Full historic class strip only when the module has enough width.
        hide=self.width()<740
        if self.table.isColumnHidden(3)!=hide:self.table.setColumnHidden(3,hide)
    def choose_class(self,i,k):
        self.select(i,False);self.combos[i].setCurrentIndex(k)
        self.refresh_classes(i)
    def refresh_classes(self,i):
        selected=self.combos[i].currentIndex()
        for k,b in enumerate(self.class_buttons[i],1):b.setChecked(k==selected)
    def changed(self,i):
        self.counter.setText(f"{sum(c.currentIndex()!=0 for c in self.combos)} / 8")
        self.status.setText(f"Hit {i+1:02} · {KINDS[self.combos[i].currentIndex()]}")
        if i<len(self.class_buttons):self.refresh_classes(i)
        self.labelChanged.emit(i,self.combos[i].currentIndex())
    def select(self,i,audition=True):
        i=max(0,min(self.table.rowCount()-1,i));self._selecting=True
        try:self.table.setCurrentCell(i,0);self.table.scrollToItem(self.table.item(i,0))
        finally:self._selecting=False
        self.selectionChanged.emit(i)
        if audition:self.preview(i)
        else:self.status.setText(f"Hit {i+1:02} · {KINDS[self.combos[i].currentIndex()]}")
        self.table.setFocus(Qt.FocusReason.OtherFocusReason)
    def preview(self,i):
        self.last_preview=i;self.preview_count+=1
        sounded=self.audition.play(self.source,i) if self.audition else False
        self.status.setText(f"▶ Hit {i+1:02} · {KINDS[self.combos[i].currentIndex()]}" + ("" if sounded else " · aperçu visuel"))
        self.previewed.emit(i);self.timer.start()
    def end_preview(self):
        self.previewEnded.emit()
        i=self.table.currentRow()
        if i>=0:self.status.setText(f"Hit {i+1:02} · {KINDS[self.combos[i].currentIndex()]}")
    def stop(self):
        if hasattr(self,"timer"):self.timer.stop()
        if self.audition:self.audition.stop()
        self.previewEnded.emit()
    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.KeyPress and event.modifiers() in (Qt.KeyboardModifier.NoModifier,Qt.KeyboardModifier.KeypadModifier):
            if isinstance(obj,QComboBox) and obj.view().isVisible():return False
            row=self.table.currentRow()
            for i,c in enumerate(self.combos):
                if obj is c:row=i;break
            row=max(0,row);key=event.key()
            if key in (Qt.Key.Key_Up,Qt.Key.Key_Down):
                dest=max(0,min(7,row+(-1 if key==Qt.Key.Key_Up else 1)))
                if dest!=row:self.select(dest,True)
                return True
            if key in (Qt.Key.Key_Left,Qt.Key.Key_Right):
                c=self.combos[row];old=c.currentIndex()
                count=len(KINDS)-1
                val=(1 if key==Qt.Key.Key_Right else count) if old==0 else (old-1+(1 if key==Qt.Key.Key_Right else -1))%count+1
                self.select(row,False);c.setCurrentIndex(val);return True
            if key in KEY_KINDS:
                self.select(row,False);self.combos[row].setCurrentIndex(KEY_KINDS[key]);return True
            if key==Qt.Key.Key_Space:
                self.select(row,True);return True
        return super().eventFilter(obj,event)
