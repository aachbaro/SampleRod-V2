"""Internal, session-persistent mosaic for the visual lab. No production settings."""
from __future__ import annotations

import json
from pathlib import Path
from PySide6.QtCore import Qt, QPoint, QRect, QMimeData, QByteArray, QTimer, QEvent, Signal
from PySide6.QtGui import QDrag,QCursor
from PySide6.QtWidgets import QApplication,QWidget,QFrame,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QSplitter,QBoxLayout,QSizePolicy

MODULE_MIME="application/x-samplerod-lab-module"
MODULES={"waveform":"Waveform","artifacts":"Artefacts","break":"Break","stems":"Stems","compose":"Compose"}

def module_mime(key):
    mime=QMimeData();mime.setData(MODULE_MIME,QByteArray(key.encode("ascii")));return mime

def module_key(mime):
    if not mime.hasFormat(MODULE_MIME):return None
    try:key=bytes(mime.data(MODULE_MIME)).decode("ascii")
    except UnicodeError:return None
    return key if key in MODULES else None

def leaf(key):return {"module":key}

def keys(tree):
    if tree is None:return []
    if "module" in tree:return [tree["module"]]
    return keys(tree["parts"][0])+keys(tree["parts"][1])

def validate(tree,depth=0):
    if tree is None:return None
    if not isinstance(tree,dict) or depth>6:raise ValueError("Invalid mosaic")
    if set(tree)=={"module"} and tree["module"] in MODULES:return leaf(tree["module"])
    if tree.get("axis") not in ("h","v") or not isinstance(tree.get("parts"),list) or len(tree["parts"])!=2:
        raise ValueError("Invalid split")
    parts=[validate(x,depth+1) for x in tree["parts"]]
    if any(x is None for x in parts):raise ValueError("Empty split")
    ratio=max(.12,min(.88,float(tree.get("ratio",.5))))
    if len(set(keys(parts[0])+keys(parts[1])))!=len(keys(parts[0])+keys(parts[1])):raise ValueError("Duplicate module")
    return {"axis":tree["axis"],"ratio":ratio,"parts":parts}

def without(tree,key):
    if tree is None:return None
    if "module" in tree:return None if tree["module"]==key else tree
    a,b=[without(x,key) for x in tree["parts"]]
    if a is None:return b
    if b is None:return a
    return {**tree,"parts":[a,b]}

def insert(tree,target,key,edge):
    if tree is None:return leaf(key)
    if "module" in tree:
        if tree["module"]!=target:return tree
        axis="h" if edge in ("left","right") else "v"
        parts=[leaf(key),tree] if edge in ("left","top") else [tree,leaf(key)]
        return {"axis":axis,"ratio":.5,"parts":parts}
    return {**tree,"parts":[insert(x,target,key,edge) for x in tree["parts"]]}

class LayoutStore:
    def __init__(self,path):
        self.path=Path(path).resolve()
    def load(self):
        try:
            data=json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("schema")!=1:raise ValueError("schema")
            return validate(data["tree"])
        except (OSError,ValueError,TypeError,KeyError):
            return leaf("waveform")
    def save(self,tree):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"schema":1,"tree":tree},ensure_ascii=False,indent=2),encoding="utf-8")
        tmp.replace(self.path)

class ModuleChip(QPushButton):
    dragFinished=Signal()
    def __init__(self,key,header=False):
        super().__init__("⠿  "+MODULES[key])
        self.key=key;self.press=None
        self.setObjectName("moduleHandle" if header else "moduleChip")
        self.setMinimumHeight(26);self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Glisser dans l’atelier pour placer "+MODULES[key])
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:self.press=event.position().toPoint()
        super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self.press is not None and (event.buttons()&Qt.MouseButton.LeftButton) and (event.position().toPoint()-self.press).manhattanLength()>=QApplication.startDragDistance():
            self.press=None;self.setDown(False)
            drag=QDrag(self);drag.setMimeData(module_mime(self.key))
            drag.setPixmap(self.grab())
            try:drag.exec(Qt.DropAction.MoveAction)
            finally:self.dragFinished.emit()
            return
        super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):
        self.press=None;super().mouseReleaseEvent(event)

class Tile(QFrame):
    placed=Signal(str,str,str)
    closed=Signal(str)
    def __init__(self,key,body,area):
        super().__init__()
        self.key=key;self.area=area;self.body=body
        self.setObjectName("mosaicTile");self.setAcceptDrops(True)
        self.setMinimumSize(300 if key=="waveform" else 140,255 if key=="waveform" else 100)
        self.preview_layout=QBoxLayout(QBoxLayout.Direction.LeftToRight,self)
        self.preview_layout.setContentsMargins(2,2,2,2);self.preview_layout.setSpacing(6)
        self.contents=QWidget(self);self.contents.setObjectName("tileContents")
        self.contents.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.preview_layout.addWidget(self.contents,1)
        layout=QVBoxLayout(self.contents);layout.setContentsMargins(6,5,6,5);layout.setSpacing(6)
        top=QHBoxLayout();top.setContentsMargins(0,0,0,0);top.setSpacing(5)
        self.handle=ModuleChip(key,True);self.handle.dragFinished.connect(area.clear_previews);top.addWidget(self.handle);top.addStretch()
        close=QPushButton("×");close.setObjectName("tileClose");close.setFixedSize(24,24)
        close.setToolTip("Retirer "+MODULES[key]+" de la mosaïque");close.clicked.connect(lambda:self.closed.emit(key));top.addWidget(close)
        layout.addLayout(top);layout.addWidget(body,1)
        self.overlay=QFrame(self);self.overlay.setObjectName("dropPreview")
        self.overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)
        self.overlay.setMinimumSize(90,85)
        self.overlay.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        ov=QVBoxLayout(self.overlay);self.overlay_hint=QLabel();self.overlay_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.overlay_hint.setObjectName("dropHint");ov.addWidget(self.overlay_hint,1);self.overlay.hide()
        self.edge="right";self.previewing=None
        self.watch_children()
    def watch_children(self):
        # Graphics views and item views can receive drops before their parent.
        # Intercept ONLY the lab's module MIME; preserve native mouse/drag input.
        for child in self.body.findChildren(QWidget):
            child.installEventFilter(self)
    def eventFilter(self,watched,event):
        kind=event.type()
        if kind in (QEvent.Type.DragEnter,QEvent.Type.DragMove,QEvent.Type.Drop):
            key=module_key(event.mimeData())
            if key and key!=self.key:
                point=watched.mapTo(self,event.position().toPoint())
                edge=self.edge_at(point)
                if kind==QEvent.Type.Drop:
                    self.clear_preview();self.placed.emit(self.key,key,edge)
                else:self.show_preview(key,edge)
                event.acceptProposedAction();return True
        if kind==QEvent.Type.DragLeave and self.overlay.isVisible():
            # Layout reflow can move the child beneath a stationary pointer.
            # Only cancel the preview if the pointer actually leaves the tile.
            QTimer.singleShot(0,self.clear_if_outside)
        return super().eventFilter(watched,event)
    def edge_at(self,point):
        x=point.x()/max(1,self.width());y=point.y()/max(1,self.height())
        # Nearest edge in normalized coordinates. Center is a predictable right split.
        if .32<x<.68 and .32<y<.68:return "right"
        return min({"left":x,"right":1-x,"top":y,"bottom":1-y},key=lambda k:{"left":x,"right":1-x,"top":y,"bottom":1-y}[k])
    def show_preview(self,key,edge):
        self.edge=edge
        if self.previewing==(key,edge):return
        self.previewing=(key,edge)
        self.overlay_hint.setText(MODULES[key]+"\n"+{"left":"À gauche","right":"À droite","top":"Au-dessus","bottom":"En dessous"}[edge])
        # Allocate actual layout space inside this tile: the live existing
        # widget shrinks and the provisional sibling fills the destination.
        self.preview_layout.removeWidget(self.overlay)
        direction=QBoxLayout.Direction.LeftToRight if edge in ("left","right") else QBoxLayout.Direction.TopToBottom
        self.preview_layout.setDirection(direction)
        self.preview_layout.insertWidget(0 if edge in ("left","top") else 1,self.overlay,1)
        self.preview_layout.setStretchFactor(self.contents,1)
        self.preview_layout.setStretchFactor(self.overlay,1)
        self.overlay.show();self.preview_layout.activate()
    def clear_preview(self):
        if self.previewing is None:return
        self.previewing=None
        self.overlay.hide();self.preview_layout.removeWidget(self.overlay)
        self.preview_layout.setDirection(QBoxLayout.Direction.LeftToRight)
        self.preview_layout.activate()
    def clear_if_outside(self):
        if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):self.clear_preview()
    def dragEnterEvent(self,e):
        key=module_key(e.mimeData())
        if key and key!=self.key:
            self.show_preview(key,self.edge_at(e.position()));e.acceptProposedAction()
        else:e.ignore()
    def dragMoveEvent(self,e):
        key=module_key(e.mimeData())
        if key and key!=self.key:
            self.show_preview(key,self.edge_at(e.position()));e.acceptProposedAction()
        else:e.ignore()
    def dragLeaveEvent(self,e):QTimer.singleShot(0,self.clear_if_outside);e.accept()
    def dropEvent(self,e):
        self.clear_preview();key=module_key(e.mimeData())
        if not key or key==self.key:e.ignore();return
        self.placed.emit(self.key,key,self.edge_at(e.position()));e.acceptProposedAction()

class Empty(QFrame):
    dropped=Signal(str)
    def __init__(self):
        super().__init__();self.setObjectName("mosaicEmpty");self.setAcceptDrops(True)
        l=QVBoxLayout(self);l.addStretch();self.text=QLabel("Glisser un module ici");self.text.setAlignment(Qt.AlignmentFlag.AlignCenter);l.addWidget(self.text);l.addStretch()
    def dragEnterEvent(self,e):
        key=module_key(e.mimeData())
        if key:self.text.setText("Déposer "+MODULES[key]);e.acceptProposedAction()
        else:e.ignore()
    def dragMoveEvent(self,e):
        if module_key(e.mimeData()):e.acceptProposedAction()
        else:e.ignore()
    def dragLeaveEvent(self,e):self.text.setText("Glisser un module ici");e.accept()
    def dropEvent(self,e):
        key=module_key(e.mimeData())
        if key:self.dropped.emit(key);e.acceptProposedAction()
        else:e.ignore()

class Mosaic(QWidget):
    changed=Signal()
    def __init__(self,bodies,store,initial=None):
        super().__init__();self.bodies=bodies;self.store=store
        self.tree=initial if initial is not None else store.load()
        self.root_widget=None;self.tiles={};self.pairs=[];self.rebuilding=False
        self.host=QVBoxLayout(self);self.host.setContentsMargins(0,0,0,0);self.host.setSpacing(0)
        for key,body in bodies.items():
            t=Tile(key,body,self);t.setParent(self);t.hide()
            t.placed.connect(self.place);t.closed.connect(self.remove);self.tiles[key]=t
        self.build()
    def build(self):
        self.rebuilding=True
        try:
            if self.root_widget is not None:
                self.host.removeWidget(self.root_widget)
            old=self.root_widget
            for tile in self.tiles.values():tile.clear_preview();tile.setParent(self);tile.hide()
            self.pairs=[]
            if self.tree is None:
                root=Empty();root.dropped.connect(self.add)
            else:
                root=self.make_node(self.tree)
            self.root_widget=root;self.host.addWidget(root,1);root.show()
            for key in keys(self.tree):self.tiles[key].show()
            if old is not None and old not in self.tiles.values():old.deleteLater()
            QTimer.singleShot(0,self.restore_ratios)
        finally:self.rebuilding=False
        self.changed.emit()
    def make_node(self,node):
        if "module" in node:return self.tiles[node["module"]]
        split=QSplitter(Qt.Orientation.Horizontal if node["axis"]=="h" else Qt.Orientation.Vertical)
        split.setObjectName("internalSplit");split.setHandleWidth(7);split.setChildrenCollapsible(False)
        split.addWidget(self.make_node(node["parts"][0]));split.addWidget(self.make_node(node["parts"][1]))
        self.pairs.append((split,node))
        split.splitterMoved.connect(lambda *_:self.resized())
        return split
    def restore_ratios(self):
        self.rebuilding=True
        try:
            # outer split first, then its nested child.
            for split,node in reversed(self.pairs):
                split.setSizes([round(node["ratio"]*1000),round((1-node["ratio"])*1000)])
        finally:self.rebuilding=False
        self.changed.emit()
    def resized(self):
        if self.rebuilding:return
        for split,node in self.pairs:
            a,b=split.sizes()
            if a+b>0:node["ratio"]=max(.12,min(.88,a/(a+b)))
        self.store.save(self.tree);self.changed.emit()
    def clear_previews(self):
        for tile in self.tiles.values():tile.clear_preview()
    def add(self,key):
        available=keys(self.tree)
        if key in available:return
        if not available:self.tree=leaf(key)
        else:
            # Prefer the largest visible tile on a click.
            target=max(available,key=lambda k:self.tiles[k].width()*self.tiles[k].height())
            tile=self.tiles[target];edge="right" if tile.width()>=tile.height() else "bottom"
            self.tree=insert(self.tree,target,key,edge)
        self.store.save(self.tree);self.build()
    def place(self,target,key,edge):
        if target==key or target not in keys(self.tree) or key not in MODULES:return
        new=without(self.tree,key)
        self.tree=insert(new,target,key,edge)
        self.store.save(self.tree);self.build()
    def remove(self,key):
        if key not in keys(self.tree):return
        self.tree=without(self.tree,key);self.store.save(self.tree);self.build()
