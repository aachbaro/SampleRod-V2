"""SampleRod UI Lab — three-pane visual prototype, no real library or audio."""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from native_waveform import LabSandbox, NativeWaveStack, smoke_wave
from smooth import SmoothButton, RoundedFrame, SmoothLineEdit, install_native_button_classes
from demo_modules import BreakDemo,MiniWave,combo
from settings_demo import PreferencesDialog
from document_tabs import SampleTabs,DocumentModule
from hit_marking import HitAudition
from mosaic import Mosaic, LayoutStore, ModuleChip, MODULES, module_mime, module_key, keys, leaf

START = time.perf_counter()
from PySide6.QtCore import Qt, QTimer, QSize, QMimeData, QPoint, QPointF, QByteArray, Signal, QEvent
from PySide6.QtGui import (QFont, QFontDatabase, QIcon, QPainter, QPixmap,
    QShortcut, QKeySequence, QDrag, QDragEnterEvent, QDropEvent)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QWidget, QFrame, QHBoxLayout,
    QVBoxLayout, QLabel, QPushButton, QListWidget, QListWidgetItem, QLineEdit,
    QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem, QAbstractItemView,
    QInputDialog, QSizePolicy, QScrollArea)

ROOT = Path(__file__).resolve().parent
ITEMS = [
    ("Texture 01", "00:12", "Ambiance"),
    ("Percussion 02", "00:04", "Drums"),
    ("Voix 03", "00:23", "Voix"),
    ("Texture 04", "00:08", "Ambiance"),
    ("Percussion 05", "00:06", "Drums"),
    ("Ensemble 06", "00:16", "Ensembles"),
]
DURATIONS = [12,4,23,8,6,16]
SOURCE_COUNT=len(ITEMS)
DRAG_GREEN='#388267'

def make_fixture(name,duration,category):
    i=len(ITEMS);seconds=round(duration)
    ITEMS.append((name,f'{seconds//60:02}:{seconds%60:02}',category));DURATIONS.append(duration)
    return i
MIME = "application/x-samplerod-lab-fixture"
ROLE = Qt.ItemDataRole.UserRole
ICONS = {
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2m10-10 2-2"/><circle cx="12" cy="12" r="7"/>',
    "prev": '<path d="M15 5l-7 7 7 7"/>',
    "next": '<path d="M9 5l7 7-7 7"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "folder": '<path d="M3 7h7l2 2h9v10H3z"/>',
    "audio": '<path d="M3 12h2m2-4v8m3-12v16m3-14v12m3-10v8m3-4h2"/>',
    "sample": '<circle cx="3" cy="7" r=".65"/><circle cx="6" cy="7" r=".65"/><circle cx="3" cy="12" r=".65"/><circle cx="6" cy="12" r=".65"/><circle cx="3" cy="17" r=".65"/><circle cx="6" cy="17" r=".65"/><path d="M10 10v4m3-8v12m3-15v18m3-13v8m3-6v4"/>',
    "check": '<path d="M5 12l4 4L19 6"/>',
    "dots": '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>'
}
def icon(name, ink="#111111"):
    body=ICONS[name]
    svg=('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="'+ink+'" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'+body+'</svg>')
    renderer=QSvgRenderer(svg.encode()); pix=QPixmap(48,48)
    pix.fill(Qt.GlobalColor.transparent)
    painter=QPainter(pix);renderer.render(painter);painter.end()
    result=QIcon(pix)
    if name=="sample":
        for mode in (QIcon.Mode.Active,QIcon.Mode.Selected):
            result.addPixmap(pix,mode,QIcon.State.Off);result.addPixmap(pix,mode,QIcon.State.On)
    return result

def label(text,name=""):
    w=QLabel(text);w.setObjectName(name);return w

def row(*widgets,gap=6):
    layout=QHBoxLayout();layout.setContentsMargins(0,0,0,0);layout.setSpacing(gap)
    for w in widgets:
        if w is None: layout.addStretch()
        else: layout.addWidget(w)
    return layout

def panel(name="card",margin=12):
    w=RoundedFrame();w.setObjectName(name)
    l=QVBoxLayout(w);l.setContentsMargins(margin,margin,margin,margin);l.setSpacing(8)
    return w,l

def pill(text,name="",check=False):
    w=SmoothButton(text);w.setObjectName(name);w.setCheckable(check)
    w.setMinimumHeight(28);w.setCursor(Qt.CursorShape.PointingHandCursor);return w

class Circle(SmoothButton):
    def __init__(self,symbol,hint):
        super().__init__()
        self.setObjectName("icon");self.setFixedSize(30,30);self.setIconSize(QSize(17,17))
        self.setIcon(icon(symbol));self.setToolTip(hint);self.setAccessibleName(hint)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

def fixture_mime(i):
    mime=QMimeData();mime.setData(MIME,QByteArray(str(i).encode("ascii")));return mime

def fixture_id(data):
    if not data.hasFormat(MIME): return None
    try: i=int(bytes(data.data(MIME)).decode("ascii"))
    except (ValueError,UnicodeError): return None
    return i if 0<=i<len(ITEMS) else None

def drag_fixture(view,i):
    if i is None:return
    drag=QDrag(view);drag.setMimeData(fixture_mime(i))
    drag.setPixmap(icon("sample",DRAG_GREEN).pixmap(24,24));drag.exec(Qt.DropAction.CopyAction)

class History(QListWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("reserveList");self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly);self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        for i,(name,duration,_) in enumerate(ITEMS[:SOURCE_COUNT]):
            item=QListWidgetItem(icon("sample",DRAG_GREEN),f"{name}   ·   {duration}");item.setData(ROLE,i)
            item.setToolTip(f"{name} · {duration}");self.addItem(item)
    def startDrag(self,actions):
        item=self.currentItem()
        if item: drag_fixture(self,item.data(ROLE))

class Explorer(QTreeWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("fileTree");self.setHeaderHidden(True);self.setIndentation(16)
        self.setIconSize(QSize(16,16));self.setUniformRowHeights(True)
        self.setDragEnabled(True);self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAnimated(True)
        self.leaves={}
        self.root_folder=self.folder(None,"Bibliothèque")
        drums=self.folder(self.root_folder,"Drums")
        breaks=self.folder(drums,"Breaks")
        self.add_audio(breaks,1);self.add_audio(breaks,4)
        texture=self.folder(self.root_folder,"Ambiances")
        field=self.folder(texture,"Textures")
        self.add_audio(field,0);self.add_audio(field,3)
        voices=self.folder(self.root_folder,"Voix")
        self.add_audio(voices,2)
        ensemble=self.folder(self.root_folder,"Ensembles")
        self.add_audio(ensemble,5)
        for f in (self.root_folder,drums,breaks,texture,field):f.setExpanded(True)
    def folder(self,parent,name):
        item=QTreeWidgetItem(parent if parent is not None else self,[name])
        item.setIcon(0,icon("folder"));item.setFlags(item.flags()&~Qt.ItemFlag.ItemIsDragEnabled&~Qt.ItemFlag.ItemIsDropEnabled)
        return item
    def add_audio(self,parent,i):
        item=QTreeWidgetItem(parent,[ITEMS[i][0]+".wav"])
        item.setIcon(0,icon("sample",DRAG_GREEN));item.setData(0,ROLE,i);item.setToolTip(0,ITEMS[i][0]+".wav · "+ITEMS[i][1])
        item.setFlags((item.flags()|Qt.ItemFlag.ItemIsDragEnabled)&~Qt.ItemFlag.ItemIsDropEnabled)
        self.leaves[i]=item
    def startDrag(self,actions):
        item=self.currentItem()
        if item: drag_fixture(self,item.data(0,ROLE))
    def filter_items(self,query):
        q=query.casefold().strip()
        def visit(item):
            own=q in item.text(0).casefold()
            any_child=False
            for j in range(item.childCount()):
                any_child=visit(item.child(j)) or any_child
            shown=not q or own or any_child
            item.setHidden(not shown)
            if q and any_child:item.setExpanded(True)
            return shown
        for i in range(self.topLevelItemCount()):visit(self.topLevelItem(i))

class FixtureList(QListWidget):
    def __init__(self):
        super().__init__();self.setObjectName("reserveList");self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly);self.setAcceptDrops(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    def show_fixture(self,i,label_text=None):
        name,duration,_=ITEMS[i]
        item=QListWidgetItem(icon("sample",DRAG_GREEN),label_text or f"{name} · {duration}");item.setData(ROLE,i)
        item.setToolTip(f"{name} — glisser vers la waveform ou un bin");self.addItem(item);return item
    def startDrag(self,actions):
        item=self.currentItem()
        if item:drag_fixture(self,item.data(ROLE))

class CurrentAudioGrip(SmoothButton):
    def __init__(self):
        super().__init__();self.index=None;self.press=None
        self.setObjectName("audioGrip");self.setFixedSize(30,30);self.setIconSize(QSize(19,19));self.setIcon(icon("sample",DRAG_GREEN))
        self.setToolTip("Glisser le son courant");self.setCursor(Qt.CursorShape.OpenHandCursor)
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton:self.press=e.position().toPoint()
        super().mousePressEvent(e)
    def mouseMoveEvent(self,e):
        if self.press is not None and (e.buttons()&Qt.MouseButton.LeftButton) and (e.position().toPoint()-self.press).manhattanLength()>=QApplication.startDragDistance():
            self.press=None;self.setDown(False);drag_fixture(self,self.index);return
        super().mouseMoveEvent(e)
    def mouseReleaseEvent(self,e):
        self.press=None;super().mouseReleaseEvent(e)

class StemRow(RoundedFrame):
    opened=Signal(int)
    COLORS={"Voix":"#358583","Drums":"#b94c4c","Bass":"#7461a8","Autres":"#b67934"}
    def __init__(self,i,kind):
        super().__init__();self.i=i;self.press=None
        self.setObjectName("stemCard");self.setCursor(Qt.CursorShape.OpenHandCursor);self.setMinimumHeight(56)
        layout=QVBoxLayout(self);layout.setContentsMargins(5,3,5,3);layout.setSpacing(2)
        grip=QLabel();grip.setPixmap(icon("sample",DRAG_GREEN).pixmap(18,18));grip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        title=label(kind);title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        dur=label(ITEMS[i][1],"muted");dur.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.play=pill("▶","icon",True);self.play.setFixedSize(24,24);self.play.setToolTip("Écoute visuelle (silencieuse)")
        layout.addLayout(row(grip,title,None,dur,self.play,gap=4))
        self.w=MiniWave(seed=i+17,color=self.COLORS.get(kind,"#388267"),height=25,shape=kind)
        # Entire row (except play) is an audio drag source.
        self.w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents);layout.addWidget(self.w)
        self.timer=QTimer(self);self.timer.setInterval(110);self.timer.timeout.connect(self.tick)
        self.play.toggled.connect(self.toggle)
    def toggle(self,on):
        self.play.setText("Ⅱ" if on else "▶")
        if on:self.timer.start()
        else:self.timer.stop();self.w.progress=0;self.w.update()
    def tick(self):
        self.w.progress=(self.w.progress+.035)%1.;self.w.update()
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton:self.press=e.position().toPoint()
        super().mousePressEvent(e)
    def mouseMoveEvent(self,e):
        if self.press is not None and (e.buttons()&Qt.MouseButton.LeftButton) and (e.position().toPoint()-self.press).manhattanLength()>=QApplication.startDragDistance():
            self.press=None;drag_fixture(self,self.i);return
        super().mouseMoveEvent(e)
    def mouseReleaseEvent(self,e):self.press=None;super().mouseReleaseEvent(e)
    def mouseDoubleClickEvent(self,e):self.opened.emit(self.i);e.accept()

class StemDocument(QFrame):
    requested=Signal(int)
    opened=Signal(int)
    def __init__(self):
        super().__init__();self.setObjectName("stemsDrop");self.setAcceptDrops(True)
        layout=QVBoxLayout(self);layout.setContentsMargins(2,2,2,2);layout.setSpacing(7)
        self.source=label("Déposer un son","section");layout.addWidget(self.source)
        self.model=combo(["htdemucs · 4 stems","Modèle alternatif (démo)"]);self.model.setMaximumWidth(260);layout.addWidget(self.model)
        self.caption=label("Voix · Drums · Bass · Autres","muted");self.caption.setWordWrap(True);layout.addWidget(self.caption)
        self.outputs=FixtureList();self.outputs.setSpacing(3);layout.addWidget(self.outputs,1)
        mix=label("Mixer · déposer les stems (aperçu)","muted");mix.setWordWrap(True);layout.addWidget(mix)
        self.outputs.itemDoubleClicked.connect(lambda item:self.opened.emit(item.data(ROLE)))
        self.source_index=None
        self.results={}
    def set_source(self,i):
        if i not in self.results:
            name=ITEMS[i][0]
            self.results[i]=[make_fixture(f"{name} · {kind}",DURATIONS[i],kind) for kind in ("Voix","Drums","Bass","Autres")]
        self.source_index=i
        self.source.setText(ITEMS[i][0]);self.caption.setText("4 stems fictifs · glisser les résultats")
        self.outputs.clear()
        for result,kind in zip(self.results[i],("Voix","Drums","Bass","Autres")):
            item=self.outputs.show_fixture(result,f"{kind}  ·  {ITEMS[result][1]}");item.setSizeHint(QSize(0,62));item.setIcon(QIcon())
            track=StemRow(result,kind);track.opened.connect(self.opened.emit);self.outputs.setItemWidget(item,track)
    def stop_preview(self):
        for j in range(self.outputs.count()):
            track=self.outputs.itemWidget(self.outputs.item(j))
            if track:track.play.setChecked(False)
    def dragEnterEvent(self,e):
        if fixture_id(e.mimeData()) is not None:e.acceptProposedAction();self.caption.setText("Relâcher pour séparer (simulation)")
        else:e.ignore()
    def dragMoveEvent(self,e):
        if fixture_id(e.mimeData()) is not None:e.acceptProposedAction()
        else:e.ignore()
    def dragLeaveEvent(self,e):
        self.caption.setText("4 stems fictifs · glisser les résultats" if self.source_index is not None else "Voix · Drums · Bass · Autres");e.accept()
    def dropEvent(self,e):
        i=fixture_id(e.mimeData())
        if i is None:e.ignore();return
        self.set_source(i);self.requested.emit(i);e.acceptProposedAction()

class WorkshopDrop(RoundedFrame):
    dropped=Signal(int)
    def __init__(self):
        super().__init__();self.setObjectName("workshop");self.setAcceptDrops(True)
    def emphasize(self,active):
        self.setProperty("dropActive",active);self.style().unpolish(self);self.style().polish(self);self.update()
    def dragEnterEvent(self,e):
        if fixture_id(e.mimeData()) is not None:
            e.acceptProposedAction();self.emphasize(True)
        else:e.ignore()
    def dragMoveEvent(self,e):
        if fixture_id(e.mimeData()) is not None:e.acceptProposedAction()
        else:e.ignore()
    def dragLeaveEvent(self,e):
        self.emphasize(False);e.accept()
    def dropEvent(self,e):
        self.emphasize(False);i=fixture_id(e.mimeData())
        if i is None:e.ignore();return
        self.dropped.emit(i);e.acceptProposedAction()

class BinButton(SmoothButton):
    dropped=Signal(int)
    def __init__(self,name):
        super().__init__()
        self.name=name;self.members=set()
        self.setObjectName("binButton");self.setCheckable(True)
        self.setMinimumHeight(29);self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor);self.setIconSize(QSize(15,15))
        self.toggled.connect(self.refresh);self.refresh()
    def refresh(self,*_):
        self.setIcon(icon("folder","#ffffff" if self.isChecked() else "#111111"))
        self.setText(f"{self.name}  ·  {len(self.members)}")
        self.setToolTip(f"{self.name} : glisser un son ici ou cliquer pour classer le son de l’atelier")
    def dragEnterEvent(self,e):
        if fixture_id(e.mimeData()) is not None:e.acceptProposedAction()
        else:e.ignore()
    def dragMoveEvent(self,e):
        if fixture_id(e.mimeData()) is not None:e.acceptProposedAction()
        else:e.ignore()
    def dropEvent(self,e):
        i=fixture_id(e.mimeData())
        if i is None:e.ignore();return
        self.dropped.emit(i);e.acceptProposedAction()

class Lab(QWidget):
    def __init__(self,sandbox,store,demo=False,demo_module=None,hit_audio=False):
        super().__init__();self.sandbox=sandbox;self.current=-1
        self.setWindowTitle("SampleRod · Laboratoire visuel (simulation)")
        self.setMinimumSize(800,500);self.resize(1440,820)
        self.hit_audition=HitAudition(sandbox,hit_audio)
        main=QVBoxLayout(self);main.setContentsMargins(8,8,8,6);main.setSpacing(6)
        self.split=QSplitter(Qt.Orientation.Horizontal);self.split.setObjectName("workspaceSplit")
        self.split.setHandleWidth(7);self.split.setChildrenCollapsible(False);main.addWidget(self.split,1)

        # LEFT: two real tabs, each with its own view and a common search field.
        self.reserve,l=panel(margin=10);self.reserve.setMinimumWidth(165);self.reserve.setMaximumWidth(360);self.split.addWidget(self.reserve)
        l.addLayout(row(label("Réserve","section"),None,label("6 sons","chip")))
        self.search=SmoothLineEdit();self.search.setPlaceholderText("Rechercher…");l.addWidget(self.search)
        self.reserve_tabs=QTabWidget();self.reserve_tabs.setObjectName("reserveTabs");self.reserve_tabs.setDocumentMode(True);self.reserve_tabs.tabBar().setDrawBase(False)
        self.list=History()
        history,hl=panel("inset",0);hl.setSpacing(5)
        hl.addWidget(label("AUJOURD'HUI","eyebrow"));hl.addWidget(self.list,1)
        self.tree=Explorer()
        explorer,xl=panel("inset",0);xl.setSpacing(5);xl.addWidget(self.tree,1)
        self.reserve_tabs.addTab(history,"Historique");self.reserve_tabs.addTab(explorer,"Explorateur");l.addWidget(self.reserve_tabs,1)
        hint=label("Icône verte : son glissable","muted");hint.setWordWrap(True);l.addWidget(hint)
        self.list.itemDoubleClicked.connect(lambda item:self.open_sample(item.data(ROLE)))
        self.tree.itemDoubleClicked.connect(lambda item,_:self.open_sample(item.data(0,ROLE)))
        self.search.textChanged.connect(self.filter)

        # CENTER: module palette + internal, draggable and persistent mosaic.
        self.workshop=WorkshopDrop();self.workshop.setMinimumWidth(440)
        wl=QVBoxLayout(self.workshop);wl.setContentsMargins(10,10,10,10);wl.setSpacing(7)
        self.split.addWidget(self.workshop)
        wl.addLayout(row(label("Atelier","section"),None,label("Glisser un module ou un son","muted")))
        self.workshop.dropped.connect(self.open_sample)
        self.palette={}
        palette=QHBoxLayout();palette.setContentsMargins(0,0,0,0);palette.setSpacing(5)
        for key in MODULES:
            chip=ModuleChip(key);chip.clicked.connect(lambda _,k=key:self.mosaic.add(k))
            self.palette[key]=chip;palette.addWidget(chip)
        palette.addStretch()
        palette_widget=QWidget();palette_widget.setLayout(palette)
        self.palette_scroll=QScrollArea();self.palette_scroll.setObjectName("paletteScroll");self.palette_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.palette_scroll.setWidgetResizable(True);self.palette_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.palette_scroll.setWidget(palette_widget);self.palette_scroll.setFixedHeight(40);wl.addWidget(self.palette_scroll)
        wavepanel,e=panel("inset",0);self.wavepanel=wavepanel;self.wave_layout=e
        self.grip=CurrentAudioGrip();self.title=SmoothLineEdit();self.title.setObjectName("sampleName");self.title.setPlaceholderText("Nom du son");self.name=self.title
        self.meta=label("","muted");self.save=Circle("check","Valider le nom (simulation)")
        self.save.clicked.connect(self.rename);self.name.returnPressed.connect(self.rename)
        self.prev=Circle("prev","Son précédent");self.next=Circle("next","Son suivant")
        e.addLayout(row(self.grip,self.title,self.save,None,self.meta,self.prev,self.next))
        self.wave_tabs=SampleTabs(lambda i:ITEMS[i]);self.wave_tabs.opened.connect(self.open_sample)
        e.insertWidget(0,self.wave_tabs)
        self.wave=NativeWaveStack(self.sandbox,DURATIONS,store.path.with_name("wave-metadata.json"),SOURCE_COUNT);e.addWidget(self.wave,0);e.addStretch(1)
        artifacts,al=panel("inset",0)
        self.artifacts=FixtureList()
        for name,dur,display in (("Découpe 01",2.4,"Découpe 01 · 02,40 s"),("Découpe 02",1.05,"Découpe 02 · 01,05 s")):
            self.artifacts.show_fixture(make_fixture(name,dur,"Artefact"),display)
        self.artifacts.itemDoubleClicked.connect(lambda item:self.open_sample(item.data(ROLE)))
        al.addWidget(label("2 résultats fictifs","muted"));al.addWidget(self.artifacts,1)
        def stem_document(i):
            doc=StemDocument();doc.opened.connect(self.open_sample);doc.set_source(i);return doc
        def break_document(i):
            doc=BreakDemo(fixture_id,lambda i:ITEMS[i],lambda i:DURATIONS[i],self.hit_audition);doc.set_source(i);doc.rendered.connect(lambda source,d=doc:self.render_break_mock(source,d));return doc
        self.stems=DocumentModule(lambda i:ITEMS[i],fixture_id,stem_document,0)
        self.break_demo=DocumentModule(lambda i:ITEMS[i],fixture_id,break_document,1)
        bodies={"waveform":wavepanel,"artifacts":artifacts,"stems":self.stems,"break":self.break_demo}
        for key,caption,detail in (
            ("compose","Composition","Assembler · séquencer · exporter"),
        ):
            p,pl=panel("inset",3);pl.addWidget(label(caption,"section"));pl.addWidget(label(detail,"muted"))
            pl.addWidget(label("Emplacement du module — aperçu visuel","muted"));pl.addStretch(1)
            bodies[key]=p
        demo_tree={"axis":"h","ratio":.68,"parts":[{"axis":"v","ratio":.68,"parts":[leaf("waveform"),leaf("artifacts")]},{"axis":"v","ratio":.5,"parts":[leaf("stems"),leaf("break")]}]}
        self.mosaic=Mosaic(bodies,store,leaf(demo_module) if demo_module else (demo_tree if demo else None))
        self.mosaic_scroll=QScrollArea();self.mosaic_scroll.setObjectName("mosaicScroll");self.mosaic_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.mosaic_scroll.setWidgetResizable(True);self.mosaic_scroll.setWidget(self.mosaic);wl.addWidget(self.mosaic_scroll,1)
        self.mosaic.changed.connect(self.layout_changed)
        self.stems.documentOpened.connect(lambda:self.mosaic.tiles["stems"].watch_children())
        self.break_demo.documentOpened.connect(lambda:self.mosaic.tiles["break"].watch_children())
        for chip in self.palette.values():chip.dragFinished.connect(self.mosaic.clear_previews)
        self.prev.clicked.connect(lambda:self.step(-1));self.next.clicked.connect(lambda:self.step(1))

        # RIGHT: compact bins, accept both tree/history drags and a click to
        # classify the current fixture. Nothing moves on disk.
        self.right_column=QWidget();self.right_column.setMinimumWidth(135);self.right_column.setMaximumWidth(270)
        right=QVBoxLayout(self.right_column);right.setContentsMargins(0,0,0,0);right.setSpacing(6)
        self.split.addWidget(self.right_column)
        self.settings_dialog=None
        self.settings_button=Circle("settings","Préférences (maquette)");self.settings_button.clicked.connect(self.open_settings)
        right.addLayout(row(None,self.settings_button))
        self.bin_panel,b=panel(margin=10);right.addWidget(self.bin_panel,1)
        self.add_bin_button=Circle("plus","Nouveau bin (maquette)");self.add_bin_button.clicked.connect(self.new_bin)
        b.addLayout(row(label("Bins","section"),None,self.add_bin_button))
        self.bin_list=QVBoxLayout();self.bin_list.setSpacing(7);b.addLayout(self.bin_list)
        self.bins=[]
        for name in ("Voix","Drums","Ensembles","Autres","Production"):self.add_bin(name)
        note=label("Déposer un son ou cliquer pour classer","muted");note.setWordWrap(True);b.addWidget(note);b.addStretch(1)
        self.status=label("Prêt · simulation","status");self.status.setWordWrap(True);b.addWidget(self.status)
        self.split.setSizes([260,965,195]);self.split.setStretchFactor(0,0);self.split.setStretchFactor(1,1);self.split.setStretchFactor(2,0)
        footer=label("    LABO · données fictives, aucune synchronisation     |     F5 : style à chaud     |     Waveform native, sortie silencieuse","muted")
        main.addWidget(footer)
        # Initial fixture is visual only, even when waveform is hidden.
        saved_active=self.wave.saved_active
        self.wave_tabs.blockSignals(True)
        for i in self.wave.saved_tabs:self.wave_tabs.open(i)
        self.wave_tabs.blockSignals(False)
        self.open_sample(saved_active,ensure_wave=False)
        self.wave_tabs.changed.connect(lambda:self.wave.set_open_tabs(self.wave_tabs.ids(),self.current))
        if demo or demo_module=="stems":self.stems.set_source(0)
        self.reload_style();self.layout_changed()
        self.style_timer=QTimer(self);self.style_timer.setInterval(500);self.style_timer.timeout.connect(self.check_style);self.style_timer.start()
        self.shortcut=QShortcut(QKeySequence("F5"),self);self.shortcut.activated.connect(self.reload_style)

    def open_settings(self):
        if self.settings_dialog is None:self.settings_dialog=PreferencesDialog(self)
        self.settings_dialog.show();self.settings_dialog.raise_();self.settings_dialog.activateWindow()

    def reload_style(self):
        path=ROOT/"lab.qss"
        try:
            self.setStyleSheet(path.read_text(encoding="utf-8"));self.style_mtime=path.stat().st_mtime_ns
        except OSError as exc:self.status.setText(str(exc))
    def check_style(self):
        try:
            if (ROOT/"lab.qss").stat().st_mtime_ns!=self.style_mtime:self.reload_style()
        except OSError:pass
    def open_sample(self,i,ensure_wave=True):
        if i is None or not 0<=i<len(ITEMS):return
        if ensure_wave and "waveform" not in keys(self.mosaic.tree):self.mosaic.add("waveform")
        if i==self.current:return
        self.current=i;self.grip.index=i
        name,duration,category=ITEMS[i]
        self.title.setText(name);self.meta.setText(f"{duration} · WAV · {category}")
        self.name.setText(name);self.wave.generate(i);self.wave_tabs.open(i)
        self.wave.set_open_tabs(self.wave_tabs.ids(),i)
        self.wave.flush()
        # Only the mock fixture MIME is intercepted on the native graph surface.
        native=self.wave.currentWidget();native.plot.viewport().installEventFilter(self)
        self.mosaic.tiles["waveform"].watch_children()
        if i<SOURCE_COUNT:self.list.setCurrentRow(i);self.tree.setCurrentItem(self.tree.leaves[i])
        else:self.list.clearSelection();self.tree.clearSelection()
        for bin in self.bins:bin.setChecked(i in bin.members)
        self.status.setText("Son dans l’atelier")
        QTimer.singleShot(0,self.fit_wave)
    def layout_changed(self):
        opened=keys(self.mosaic.tree)
        for key,chip in self.palette.items():
            chip.setProperty("opened",key in opened);chip.style().unpolish(chip);chip.style().polish(chip)
        if "break" not in opened and self.break_demo.current_doc is not None:self.break_demo.current_doc.stop_preview()
        if "waveform" not in opened and self.wave.currentWidget() is not None:
            self.wave.currentWidget().stop_audio()
        QTimer.singleShot(0,self.fit_wave)
    def fit_wave(self):
        # Keep the original plot/toolbar geometry stable. Reparenting changes
        # width; the native renderer redraws automatically on range change.
        if not hasattr(self,"mosaic") or "waveform" not in keys(self.mosaic.tree) or self.wave.currentWidget() is None:return
        native=self.wave.currentWidget()
        view=self.mosaic.tiles["waveform"].scroll.viewport()
        desired=max(160,min(560,view.height()-165))
        if native.plot.height()!=desired:
            native.plot.setFixedHeight(desired);native.updateGeometry();self.wave.updateGeometry();self.wavepanel.updateGeometry()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"mosaic"):QTimer.singleShot(0,self.fit_wave)
    def eventFilter(self,watched,event):
        kind=event.type()
        if kind in (QEvent.Type.DragEnter,QEvent.Type.DragMove,QEvent.Type.Drop):
            i=fixture_id(event.mimeData())
            if i is not None:
                if kind==QEvent.Type.Drop:
                    self.workshop.emphasize(False);self.open_sample(i)
                else:self.workshop.emphasize(True)
                event.acceptProposedAction();return True
        if kind==QEvent.Type.DragLeave and hasattr(self,"workshop"):
            self.workshop.emphasize(False)
        return super().eventFilter(watched,event)
    def step(self,delta):
        self.open_sample((self.current+delta)%SOURCE_COUNT)
    def filter(self,text):
        for i in range(self.list.count()):
            item=self.list.item(i);item.setHidden(text.casefold() not in item.text().casefold())
        self.tree.filter_items(text)
    def add_bin(self,name):
        btn=BinButton(name);self.bins.append(btn);self.bin_list.addWidget(btn)
        btn.clicked.connect(lambda checked,b=btn:self.assign(b,self.current))
        btn.dropped.connect(lambda i,b=btn:self.assign(b,i))
        return btn
    def render_break_mock(self,i,doc):
        dur=doc.bars.value()*240/max(1,doc.bpm.value())
        out=make_fixture(f"Break généré {self.artifacts.count()+1:02}",dur,"Break")
        self.artifacts.show_fixture(out);self.status.setText("Break fictif → artefacts")
        self.mosaic.add("artifacts")
    def new_bin(self):
        name,ok=QInputDialog.getText(self,"Nouveau bin","Nom")
        if ok and name.strip() and not any(b.name.casefold()==name.strip().casefold() for b in self.bins):
            self.add_bin(name.strip())
    def assign(self,b,i):
        if not 0<=i<len(ITEMS):return
        for other in self.bins:
            if other is not b:other.members.discard(i)
            other.setChecked(self.current in other.members);other.refresh()
        b.members.add(i);b.setChecked(self.current in b.members);b.refresh()
        self.status.setText(f"{ITEMS[i][0]} → {b.name}")
    def rename(self):
        if self.name.text().strip():self.title.setText(self.name.text().strip());self.status.setText("Nom modifié · simulation")

def wait_motion(w):
    deadline=time.perf_counter()+2.0
    while w.mosaic.motion is not None and time.perf_counter()<deadline:QTest.qWait(30)
    QApplication.processEvents();assert w.mosaic.motion is None

def smoke_layout(w):
    assert w.split.count()==3
    # Rounded vector edge: sample the top-left curve for intermediate coverage.
    img=w.palette["waveform"].grab().toImage();gray=[img.pixelColor(x,y).red() for x in range(min(9,img.width())) for y in range(min(9,img.height()))];assert any(30<v<240 for v in gray)
    assert [w.reserve_tabs.tabText(i) for i in range(w.reserve_tabs.count())]==["Historique","Explorateur"]
    assert keys(w.mosaic.tree)==["waveform"] and w.list.count()==6
    # Drag palette module onto right half, verify preview then split.
    tile=w.mosaic.tiles["waveform"];m=module_mime("stems");before_width=tile.contents.width()
    pt=QPoint(max(8,tile.width()-12),tile.height()//2)
    enter_module=QDragEnterEvent(pt,Qt.DropAction.MoveAction,m,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    tile.dragEnterEvent(enter_module);QTest.qWait(205);QApplication.processEvents();assert enter_module.isAccepted() and tile.overlay.isVisible() and tile.edge=="right"
    assert tile.contents.width()<before_width*.7 and tile.overlay.width()>before_width*.3
    assert keys(w.mosaic.tree)==["waveform"] # Preview must not save or change tree.
    w.palette["stems"].dragFinished.emit();QTest.qWait(175);QApplication.processEvents();assert not tile.overlay.isVisible() and tile.contents.width()>=before_width*.95
    tile.show_preview("stems","right");QTest.qWait(205);QApplication.processEvents()
    drop_module=QDropEvent(QPointF(pt),Qt.DropAction.MoveAction,m,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    tile.dropEvent(drop_module);assert drop_module.isAccepted()
    QTest.qWait(240);QApplication.processEvents()
    assert w.mosaic.tree["axis"]=="h" and keys(w.mosaic.tree)==["waveform","stems"]
    assert w.mosaic.store.load()==w.mosaic.tree
    split,node=w.mosaic.pairs[-1];split.setSizes([650,350]);w.mosaic.resized();assert w.mosaic.store.load()==w.mosaic.tree and node["ratio"]!=.5
    # Nested bottom split, then moving and closing a module preserves a valid tree.
    w.mosaic.place("stems","break","bottom");QTest.qWait(240);QApplication.processEvents()
    assert keys(w.mosaic.tree)==["waveform","stems","break"]
    w.mosaic.place("waveform","break","bottom");QTest.qWait(240);QApplication.processEvents()
    assert len(set(keys(w.mosaic.tree)))==3
    # Real mock UI drop into Stems creates four independently draggable fixtures.
    source_mime=fixture_mime(0)
    stem_event=QDropEvent(QPointF(5,5),Qt.DropAction.CopyAction,source_mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    w.stems.dropEvent(stem_event);assert stem_event.isAccepted() and w.stems.current_doc.outputs.count()==4
    original_stems=w.stems.current_doc
    w.stems.set_source(1);assert w.stems.sample_tabs.count()==2 and w.stems.current_doc is not original_stems
    w.stems.sample_tabs.close_id(0);w.stems.set_source(0);assert w.stems.current_doc is original_stems
    output_id=w.stems.current_doc.outputs.item(0).data(ROLE);assert output_id>=SOURCE_COUNT
    output_mime=fixture_mime(output_id)
    out_drop=QDropEvent(QPointF(5,5),Qt.DropAction.CopyAction,output_mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    w.workshop.dropEvent(out_drop);assert w.current==output_id
    bin_drop=QDropEvent(QPointF(5,5),Qt.DropAction.CopyAction,output_mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    w.bins[0].dropEvent(bin_drop);assert output_id in w.bins[0].members
    w.open_sample(0)
    demo=w.break_demo.current_doc;old_seed=demo.seed;demo.generate.click();assert demo.seed>old_seed and len(demo.pattern.hits)==16
    demo.bars.setValue(2);assert len(demo.pattern.hits)==32;demo.bars.setValue(1)
    demo.preview.setChecked(True);assert demo.timer.isActive();demo.preview.setChecked(False)
    old_count=w.artifacts.count();demo.render.click();assert w.artifacts.count()==old_count+1
    demo.tabs.setCurrentIndex(0);hits=demo.hit_marker;hits.table.setFocus();QTest.keyClick(hits.table,Qt.Key.Key_Down)
    assert hits.table.currentRow()==1 and hits.last_preview==1 and hits.preview_count==1
    QTest.keyClick(hits.table,Qt.Key.Key_Z);assert hits.combos[1].currentIndex()==3 and demo.wave.hit_classes[1]==3
    QTest.keyClick(hits.table,Qt.Key.Key_Right);assert hits.combos[1].currentIndex()==4
    QTest.keyClick(hits.table,Qt.Key.Key_Left);assert hits.combos[1].currentIndex()==3
    QTest.keyClick(hits.table,Qt.Key.Key_Space);assert hits.preview_count==2 and hits.last_preview==1 and demo.wave.flash_index==1
    QTest.qWait(290);assert demo.wave.flash_index==-1
    QTest.keyClick(hits.table,Qt.Key.Key_A);assert hits.combos[1].currentIndex()==1
    QTest.keyClick(hits.table,Qt.Key.Key_E);assert hits.combos[1].currentIndex()==7
    QTest.keyClick(hits.table,Qt.Key.Key_R);assert hits.combos[1].currentIndex()==4 and hits.class_buttons[1][3].isChecked()
    hits.class_buttons[1][11].click();assert hits.combos[1].currentIndex()==12 and demo.wave.hit_classes[1]==12
    QTest.keyClick(hits.table,Qt.Key.Key_R);assert hits.combos[1].currentIndex()==4 and demo.wave.hit_classes[1]==4
    from unittest.mock import patch
    audition=HitAudition(w.sandbox,True)
    with patch("winsound.PlaySound") as play_test:
        assert audition.play(1,0) and audition.play(1,1)
        assert play_test.call_count==2
        for path in audition.paths.values():
            data,sr=w.sandbox.sf.read(path);assert sr==24000 and len(data)==4800 and max(abs(data))<=.16
        audition.stop();assert play_test.call_count==3
    demo.bars.setValue(3);w.break_demo.set_source(0);assert w.break_demo.current_doc is not demo
    w.break_demo.sample_tabs.close_id(1);w.break_demo.set_source(1);assert w.break_demo.current_doc is demo and demo.bars.value()==3 and hits.combos[1].currentIndex()==4
    w.mosaic.finish_motion();w.mosaic.remove("artifacts");QTest.qWait(330)
    w.mosaic.remove("break");QTest.qWait(330);wait_motion(w);w.mosaic.remove("stems");QTest.qWait(330);wait_motion(w);QApplication.processEvents()
    assert keys(w.mosaic.tree)==["waveform"] and w.mosaic.store.load()==w.mosaic.tree,(w.mosaic.tree,w.mosaic.store.load(),bool(w.mosaic.motion))
    # Click to add animates a real splitter; removing retracts before rebuilding.
    w.mosaic.add("compose");QApplication.processEvents()
    if os.getenv("SAMPLEROD_LAB_REDUCE_MOTION")!="1":
        QTest.qWait(70);assert w.mosaic.motion is not None
        split,node,index=w.mosaic._parent_split("compose")
        mid=split.sizes()[index];assert mid<sum(split.sizes())*.5
    QTest.qWait(330);wait_motion(w);assert "compose" in keys(w.mosaic.tree) and w.mosaic.motion is None
    w.mosaic.remove("compose")
    if os.getenv("SAMPLEROD_LAB_REDUCE_MOTION")!="1":assert w.mosaic.motion is not None
    QTest.qWait(330);wait_motion(w);assert keys(w.mosaic.tree)==["waveform"] and w.mosaic.store.load()==w.mosaic.tree,(w.mosaic.tree,w.mosaic.store.load(),bool(w.mosaic.motion))
    leaf=w.tree.leaves[1];assert leaf.parent().parent().parent() is w.tree.root_folder
    assert not (w.tree.root_folder.flags()&Qt.ItemFlag.ItemIsDragEnabled)
    assert leaf.flags()&Qt.ItemFlag.ItemIsDragEnabled
    # Run native waveform integration tests within this new container.
    smoke_wave(w.wave)
    mime=fixture_mime(1)
    enter=QDragEnterEvent(QPoint(10,10),Qt.DropAction.CopyAction,mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    w.workshop.dragEnterEvent(enter);assert enter.isAccepted()
    event=QDropEvent(QPointF(10,10),Qt.DropAction.CopyAction,mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    w.workshop.dropEvent(event);assert event.isAccepted() and w.current==1
    assert not w.wave.currentWidget().is_stereo
    native=w.wave.currentWidget();native.add_marker(.7)
    import pyqtgraph as pg
    native.region=native.region_controller.region_cls([.4,1.2],brush=pg.mkBrush(255,255,255,40),pen=pg.mkPen("c",width=1))
    native.region.setBounds([0,native.duration]);native.plot.addItem(native.region);native.on_region_changed()
    native.loop_button.setChecked(True);native.plot.setXRange(.2,2,padding=0)
    w.open_sample(0);w.wave_tabs.close_id(1);w.open_sample(1)
    assert w.wave.currentWidget() is native and any(abs(x-.7)<.001 for x in native.markers)
    w.wave.flush();assert "1" in w.wave.metadata
    fresh=NativeWaveStack(w.sandbox,DURATIONS,w.wave.metadata_path,SOURCE_COUNT);fresh.generate(1)
    restored=fresh.currentWidget();assert any(abs(x-.7)<.001 for x in restored.markers)
    assert restored.region is not None and abs(restored.play_start-.4)<.001 and abs(restored.play_end-1.2)<.001
    assert restored.loop_enabled and fresh.saved_active==1 and 1 in fresh.saved_tabs
    fresh.stop_all();fresh.deleteLater()
    external=QMimeData();external.setText("C:/music.wav")
    invalid=QDropEvent(QPointF(10,10),Qt.DropAction.CopyAction,external,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    w.workshop.dropEvent(invalid);assert not invalid.isAccepted() and w.current==1
    b=w.bins[1];drop_bin=QDropEvent(QPointF(5,5),Qt.DropAction.CopyAction,mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    b.dropEvent(drop_bin);assert 1 in b.members and b.isChecked()
    w.bins[0].click();assert 1 in w.bins[0].members and 1 not in b.members
    w.search.setText("Percussion");assert not w.tree.leaves[1].isHidden() and w.tree.leaves[2].isHidden()
    w.search.clear();w.reserve_tabs.setCurrentIndex(1)
    assert w.current==1
    w.name.setText("Essai");w.save.click();assert w.title.text()=="Essai"
    w.resize(1024,680);QApplication.processEvents()
    native=w.wave.currentWidget();assert native.play_button.mapTo(native,QPoint(0,0)).y()>=native.plot.mapTo(native,QPoint(0,0)).y()+native.plot.height()
    assert all(v>0 for v in w.split.sizes())
    assert w.split.sizes()[1]>w.split.sizes()[0] and w.split.sizes()[1]>w.split.sizes()[2]
    w.resize(1440,820);QApplication.processEvents()
    w.open_sample(0);w.reserve_tabs.setCurrentIndex(0)
    w.wave.currentWidget().loop_button.setChecked(False)
    w.wave.currentWidget().plot.setXRange(0,w.wave.currentWidget().duration,padding=0)
    assert not w.bin_panel.isAncestorOf(w.settings_button) and w.settings_button.parentWidget() is w.right_column
    assert w.settings_button.mapToGlobal(QPoint(0,w.settings_button.height())).y()<=w.bin_panel.mapToGlobal(QPoint(0,0)).y()
    w.settings_button.click();QApplication.processEvents();d=w.settings_dialog
    assert d.isVisible() and d.stack.count()==4
    d.nav.button(2).click();assert d.stack.currentIndex()==2
    toggle=d.controls[("Interface","Animations")];toggle.click();assert not toggle.isChecked()
    d.apply_button.click();assert "simulation" in d.status.text()
    d.close();assert not d.isVisible()
    print("THREE_PANE_SMOKE_OK SETTINGS_SMOKE_OK DOCUMENT_TABS_SMOKE_OK",flush=True)


def smoke_responsive(w):
    """Exercise different window sizes and mosaic trees, including extreme split ratios."""
    arrangements=[leaf("waveform"),leaf("break"),{"axis":"h","ratio":.5,"parts":[leaf("waveform"),leaf("stems")]},
        {"axis":"h","ratio":.5,"parts":[{"axis":"v","ratio":.5,"parts":[leaf("waveform"),leaf("break")]},{"axis":"v","ratio":.5,"parts":[leaf("stems"),leaf("artifacts")]}]},
        {"axis":"h","ratio":.12,"parts":[leaf("waveform"),{"axis":"h","ratio":.88,"parts":[leaf("break"),leaf("stems")]}]}]
    arrangements.append({"axis":"h","ratio":.5,"parts":[{"axis":"h","ratio":.5,"parts":[leaf("waveform"),leaf("stems")]},{"axis":"h","ratio":.5,"parts":[leaf("break"),{"axis":"h","ratio":.5,"parts":[leaf("artifacts"),leaf("compose")]}]}]})
    arrangements.append({"axis":"v","ratio":.5,"parts":[{"axis":"v","ratio":.5,"parts":[leaf("waveform"),leaf("stems")]},{"axis":"v","ratio":.5,"parts":[leaf("break"),{"axis":"v","ratio":.5,"parts":[leaf("artifacts"),leaf("compose")]}]}]})
    dimensions=[(800,500),(900,600),(1024,600),(1280,720),(1440,820),(1920,1080),(2560,1440)]
    n=0;overflow=0;wide_hits=0;narrow_hits=0
    w.break_demo.current_doc.tabs.setCurrentIndex(0)
    for tree in arrangements:
        w.mosaic.tree=tree;w.mosaic.build();QApplication.processEvents()
        for width,height in dimensions:
            w.resize(width,height);QTest.qWait(35);QApplication.processEvents()
            assert w.size()==QSize(width,height),(w.size(),width,height)
            assert w.split.sizes()[1]>0 and all(x>0 for x in w.split.sizes())
            for outer in (w.mosaic_scroll.horizontalScrollBar(),w.mosaic_scroll.verticalScrollBar()):
                if outer.maximum()>0:
                    overflow+=1;outer.setValue(outer.maximum());assert outer.value()==outer.maximum();outer.setValue(0)
            for k in keys(tree):
                tile=w.mosaic.tiles[k];assert tile.isVisible() and tile.scroll.viewport().width()>0 and tile.scroll.viewport().height()>0,(k,width,height)
                assert tile.rect().contains(tile.close_button.mapTo(tile,QPoint(0,0)))
                assert tile.rect().contains(tile.close_button.mapTo(tile,QPoint(tile.close_button.width()-1,tile.close_button.height()-1)))
                for bar in (tile.scroll.horizontalScrollBar(),tile.scroll.verticalScrollBar()):
                    if bar.maximum()>0:
                        overflow+=1;bar.setValue(bar.maximum());assert bar.value()==bar.maximum();bar.setValue(0)
                assert tile.body.width()>=tile.scroll.viewport().width() or tile.scroll.horizontalScrollBar().maximum()==0
            if "break" in keys(tree):
                hs=w.break_demo.current_doc.hit_marker
                assert hs.table.isColumnHidden(3)==(hs.width()<740),(hs.width(),width,height)
                if hs.table.isColumnHidden(3):narrow_hits+=1
                else:wide_hits+=1
            if "waveform" in keys(tree):
                wave=w.wave.currentWidget();assert wave.play_button.mapTo(wave,QPoint(0,0)).y()>=wave.plot.mapTo(wave,QPoint(0,0)).y()+wave.plot.height(),(width,height,wave.plot.geometry())
            n+=1
            print(f"RESPONSIVE {width}x{height} modules={len(keys(tree))}",flush=True)
    assert overflow>0 and wide_hits>0 and narrow_hits>0
    print(f"HIT_CLASSES_RESPONSIVE_OK wide={wide_hits} narrow={narrow_hits}",flush=True)
    print(f"RESPONSIVE_SMOKE_OK {n} configurations, {overflow} scroll axes",flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--smoke",action="store_true")
    parser.add_argument("--screenshot",type=Path)
    parser.add_argument("--explorer",action="store_true",help="Capture ou ouvrir l’explorateur plutôt que l’historique")
    parser.add_argument("--demo-layout",action="store_true",help="Aperçu de mosaïque sans toucher à la disposition enregistrée")
    parser.add_argument("--demo-module",choices=["break","stems"],help="Aperçu d’un module seul, sans modifier la disposition personnelle")
    parser.add_argument("--hits",action="store_true",help="Ouvrir directement le marquage clavier de Break")
    parser.add_argument("--size",help="Dimensions du rendu, par exemple 1024x600")
    parser.add_argument("--responsive-smoke",action="store_true",help="Tester plusieurs dimensions et dispositions")
    parser.add_argument("--demo-tabs",action="store_true",help="Illustrer plusieurs onglets fictifs")
    parser.add_argument("--settings",action="store_true",help="Ouvrir la maquette de préférences")
    parser.add_argument("--preview-drop",action="store_true",help="Afficher la prévisualisation d’un dépôt dans la capture")
    args=parser.parse_args()
    if args.screenshot:args.screenshot=args.screenshot.resolve()
    sandbox=LabSandbox()
    install_native_button_classes()
    app=QApplication(sys.argv[:1]);app.setStyle("Fusion")
    for path in (ROOT/"fonts").glob("*.ttf"):QFontDatabase.addApplicationFont(str(path))
    family="Space Grotesk" if "Space Grotesk" in QFontDatabase.families() else "Segoe UI"
    app.setFont(QFont(family,11))
    storage=(sandbox.root/"workspace.json" if args.smoke or args.responsive_smoke or args.screenshot or args.demo_layout or args.demo_module or args.demo_tabs or args.hits else Path(os.environ["LOCALAPPDATA"])/"SampleRodVisualLab"/"workspace.json")
    w=Lab(sandbox,LayoutStore(storage),demo=args.demo_layout,demo_module="break" if args.hits else args.demo_module,hit_audio=not (args.smoke or args.responsive_smoke or args.screenshot));w.show()
    if args.size:
        width,height=(int(x) for x in args.size.lower().split("x"));w.resize(width,height)
    def ready():
        try:
            print(f"UI_READY {time.perf_counter()-START:.3f}s | font={family}",flush=True)
            if args.smoke:smoke_layout(w)
            if args.responsive_smoke:smoke_responsive(w)
            if args.hits:
                w.break_demo.current_doc.tabs.setCurrentIndex(0)
                w.break_demo.current_doc.hit_marker.table.setFocus()
                if args.screenshot:
                    hit_demo=w.break_demo.current_doc.hit_marker
                    for j,k in enumerate((1,7,3,7,2,8,4,0)):hit_demo.combos[j].setCurrentIndex(k)
                    hit_demo.select(2,False)
            if args.explorer:w.reserve_tabs.setCurrentIndex(1)
            if args.preview_drop:
                w.mosaic.tiles["waveform"].show_preview("stems","right");QTest.qWait(205)
            if args.demo_tabs:
                for i in (0,1,2):w.open_sample(i)
                w.open_sample(0);w.mosaic.add("stems");w.stems.set_source(1);w.stems.set_source(2);w.stems.set_source(0);QTest.qWait(350)
            if args.settings:w.open_settings()
            if args.screenshot:
                QTest.qWait(170);app.processEvents()
                target=w.settings_dialog if args.settings else w
                if not target.grab().save(str(args.screenshot)):raise RuntimeError("Capture impossible")
            if args.smoke or args.responsive_smoke or args.screenshot:app.quit()
        except BaseException:
            import traceback;traceback.print_exc();app.exit(1)
    QTimer.singleShot(0,ready)
    try:return app.exec()
    finally:w.hit_audition.stop();w.wave.set_open_tabs(w.wave_tabs.ids(),w.current);w.wave.flush();w.wave.stop_all();sandbox.close()
if __name__=="__main__":
    sys.exit(main())
