"""Reusable, non-destructive splitter mosaic for the integrated workspace."""
from __future__ import annotations

import os
from PySide6.QtCore import Qt, QPoint, QRect, QSize, QMimeData, QByteArray, QTimer, QEvent, Signal, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QColor,QDrag,QCursor,QIcon,QPainter,QPixmap
from PySide6.QtWidgets import QApplication,QWidget,QFrame,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QSplitter,QBoxLayout,QSizePolicy,QGraphicsOpacityEffect,QScrollArea

import math
from frontend.ui.rounded_surfaces import RoundedFrame, RoundedPushButton

MODULE_MIME="application/x-samplerod-mosaic-module"
PREVIEW_MS=180
MODULE_MS=230
def duration(ms): return 0 if os.getenv("SAMPLEROD_REDUCE_MOTION") == "1" or os.getenv("SAMPLEROD_LAB_REDUCE_MOTION") == "1" else ms
MODULES={"waveform":"Waveform","artifacts":"Artefacts","break":"Break","stems":"Stems","composer":"Compositeur"}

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
    ratio=float(tree.get("ratio",.5))
    if not math.isfinite(ratio): raise ValueError("Invalid split ratio")
    ratio=max(.12,min(.88,ratio))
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

class ModuleChip(RoundedPushButton):
    dragFinished=Signal()
    def __init__(self,key,header=False):
        super().__init__(MODULES[key], surface="handle" if header else "pill")
        self.key=key;self.press=None
        self.setObjectName("MosaicHandle" if header else "MosaicChip")
        self.setMinimumHeight(26);self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setIconSize(QSize(12,12));self.set_grip_color(self.palette().buttonText().color())
        self.setToolTip("Glisser dans l’atelier pour placer "+MODULES[key])
    def set_grip_color(self,color):
        # Paint an antialiased six-dot handle (no dependence on font glyphs).
        pixmap=QPixmap(24,24);pixmap.fill(Qt.GlobalColor.transparent);pixmap.setDevicePixelRatio(2.)
        painter=QPainter(pixmap);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(color))
        for x in (4.,8.):
            for y in (2.,6.,10.):painter.drawEllipse(x-1.,y-1.,2.,2.)
        painter.end();self.setIcon(QIcon(pixmap))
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

class Tile(RoundedFrame):
    placed=Signal(str,str,str)
    closed=Signal(str)
    def __init__(self,key,body,area):
        super().__init__(surface="tile")
        self.key=key;self.area=area;self.body=body
        self.setObjectName("MosaicTile");self.setAcceptDrops(True)
        self.setMinimumSize(255 if key=="waveform" else 205,155)
        self.preview_layout=QBoxLayout(QBoxLayout.Direction.LeftToRight,self)
        self.preview_layout.setContentsMargins(2,2,2,2);self.preview_layout.setSpacing(6)
        self.contents=QWidget(self);self.contents.setObjectName("MosaicTileContents")
        self.contents.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.preview_layout.addWidget(self.contents,1)
        layout=QVBoxLayout(self.contents);layout.setContentsMargins(6,5,6,5);layout.setSpacing(6)
        top=QHBoxLayout();top.setContentsMargins(0,0,0,0);top.setSpacing(5)
        self.handle=ModuleChip(key,True);self.handle.dragFinished.connect(area.clear_previews);top.addWidget(self.handle);top.addStretch()
        add_button=getattr(body, "_add_btn", None)
        if add_button is not None:
            top.addWidget(add_button);add_button.show()
        close=RoundedPushButton("×",surface="close");self.close_button=close;close.setObjectName("MosaicTileClose");close.setFixedSize(24,24)
        close.setToolTip("Retirer "+MODULES[key]+" de la mosaïque");close.clicked.connect(lambda:self.closed.emit(key));top.addWidget(close)
        layout.addLayout(top)
        self.scroll=QScrollArea();self.scroll.setObjectName("MosaicModuleScroll");self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True);self.scroll.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored);self.scroll.setMinimumSize(0,0)
        self.scroll.setWidget(body);layout.addWidget(self.scroll,1)
        self.overlay=RoundedFrame(self,surface="preview");self.overlay.setObjectName("MosaicDropPreview")
        self.overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)
        self.overlay.setMinimumSize(90,85)
        self.overlay.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        ov=QVBoxLayout(self.overlay);self.overlay_hint=QLabel();self.overlay_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.overlay_hint.setObjectName("MosaicDropHint");ov.addWidget(self.overlay_hint,1);self.overlay.hide()
        self.edge="right";self.previewing=None;self.preview_anim=None
        self._watch_timer=QTimer(self);self._watch_timer.setSingleShot(True)
        self._watch_timer.timeout.connect(self.watch_children)
        self.watch_children()
    def watch_children(self):
        # Graphics views and item views can receive drops before their parent.
        # Intercept ONLY the mosaic's module MIME; preserve native audio drag/drop.
        for child in [self.scroll.viewport(),self.body,*self.body.findChildren(QWidget)]:
            child.installEventFilter(self)
    def eventFilter(self,watched,event):
        kind=event.type()
        if kind == QEvent.Type.ChildAdded:
            self._watch_timer.start(0)
        if kind in (QEvent.Type.DragEnter,QEvent.Type.DragMove,QEvent.Type.Drop):
            key=module_key(event.mimeData())
            if key and key!=self.key:
                point=watched.mapTo(self,event.position().toPoint())
                edge=self.edge_at(point)
                if kind==QEvent.Type.Drop:
                    self.clear_preview(immediate=True);self.placed.emit(self.key,key,edge)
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
    def _stop_preview_anim(self):
        if self.preview_anim:
            self.preview_anim.stop();self.preview_anim.deleteLater();self.preview_anim=None
    def _preview_limit(self,size,edge):
        if edge in ("left","right"):
            self.overlay.setMaximumWidth(max(0,int(size)));self.overlay.setMaximumHeight(16777215)
        else:
            self.overlay.setMaximumHeight(max(0,int(size)));self.overlay.setMaximumWidth(16777215)
        self.preview_layout.activate()
    def _preview_tween(self,start,end,edge,ms,done=None):
        self._stop_preview_anim()
        if duration(ms)==0:
            self._preview_limit(end,edge)
            if done:done()
            return
        anim=QVariantAnimation(self);self.preview_anim=anim
        anim.setStartValue(int(start));anim.setEndValue(int(end));anim.setDuration(duration(ms))
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda value:self._preview_limit(value,edge))
        def finish():
            if self.preview_anim is anim:
                self.preview_anim=None;anim.deleteLater()
                if done:done()
        anim.finished.connect(finish);anim.start()
    def show_preview(self,key,edge):
        if self.previewing==(key,edge):return
        self.clear_preview(immediate=True)
        self.edge=edge;self.previewing=(key,edge)
        self.overlay_hint.setText(MODULES[key]+"\n"+{"left":"À gauche","right":"À droite","top":"Au-dessus","bottom":"En dessous"}[edge])
        self.overlay.setMinimumSize(0,0)
        self.overlay.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        direction=QBoxLayout.Direction.LeftToRight if edge in ("left","right") else QBoxLayout.Direction.TopToBottom
        self.preview_layout.setDirection(direction)
        self.preview_layout.insertWidget(0 if edge in ("left","top") else 1,self.overlay,1)
        self.preview_layout.setStretchFactor(self.contents,1);self.preview_layout.setStretchFactor(self.overlay,1)
        self._preview_limit(0,edge);self.overlay.show()
        target=(self.width() if edge in ("left","right") else self.height())//2-6
        self._preview_tween(0,max(0,target),edge,PREVIEW_MS)
    def _reset_preview(self):
        self.previewing=None
        self.overlay.hide();self.preview_layout.removeWidget(self.overlay)
        self.overlay.setMaximumSize(16777215,16777215)
        self.preview_layout.setDirection(QBoxLayout.Direction.LeftToRight);self.preview_layout.activate()
    def clear_preview(self,immediate=False):
        if not self.overlay.isVisible() and self.previewing is None:return
        if immediate:
            self._stop_preview_anim();self._reset_preview();return
        if self.previewing is None:return
        self.previewing=None
        start=self.overlay.width() if self.edge in ("left","right") else self.overlay.height()
        self._preview_tween(start,0,self.edge,150,self._reset_preview)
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
        self.clear_preview(immediate=True);key=module_key(e.mimeData())
        if not key or key==self.key:e.ignore();return
        self.placed.emit(self.key,key,self.edge_at(e.position()));e.acceptProposedAction()

class Empty(RoundedFrame):
    dropped=Signal(str)
    def __init__(self):
        super().__init__(surface="empty");self.setObjectName("MosaicEmpty");self.setAcceptDrops(True)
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
    moduleHidden=Signal(str)
    audioDropped=Signal(object)
    def __init__(self,body_factory,store,initial=None,can_accept_audio=None):
        super().__init__();self.body_factory=body_factory;self.store=store
        self.can_accept_audio=can_accept_audio or (lambda mime: False)
        self.setAcceptDrops(True);self.setObjectName("IntegratedMosaic")
        self._visible_keys=set()
        self.tree=initial if initial is not None else store.load()
        self.root_widget=None;self.tiles={};self.pairs=[];self.rebuilding=False;self.motion=None;self.epoch=0
        self.host=QVBoxLayout(self);self.host.setContentsMargins(0,0,0,0);self.host.setSpacing(0)
        self.build()
    def ensure_tile(self,key):
        if key not in self.tiles:
            body=self.body_factory(key)
            t=Tile(key,body,self);t.setParent(self);t.hide()
            t.placed.connect(self.place);t.closed.connect(self.remove);self.tiles[key]=t
        return self.tiles[key]
    def build(self):
        self.epoch+=1;self.rebuilding=True
        visible=set(keys(self.tree))
        try:
            for key in visible: self.ensure_tile(key)
            for key in self._visible_keys-visible: self.moduleHidden.emit(key)
            self._visible_keys=visible
            if self.root_widget is not None:
                self.host.removeWidget(self.root_widget)
            old=self.root_widget
            for tile in self.tiles.values():tile.clear_preview(immediate=True);tile.setParent(self);tile.hide()
            self.pairs=[]
            if self.tree is None:
                root=Empty();root.dropped.connect(self.add)
            else:
                root=self.make_node(self.tree)
            self.root_widget=root;self.host.addWidget(root,1);root.show()
            self.setMinimumSize(*self.required_extent(self.tree))
            for key in keys(self.tree):self.tiles[key].show()
            if old is not None and old not in self.tiles.values():old.deleteLater()
            epoch=self.epoch
            QTimer.singleShot(0,self,lambda:self.restore_ratios() if self.epoch==epoch and self.motion is None else None)
        finally:self.rebuilding=False
        self.changed.emit()
    def required_extent(self,node):
        if node is None:return (180,140)
        if "module" in node:
            return (255 if node["module"]=="waveform" else 205,155)
        a,b=[self.required_extent(part) for part in node["parts"]]
        return (a[0]+b[0]+7,max(a[1],b[1])) if node["axis"]=="h" else (max(a[0],b[0]),a[1]+b[1]+7)
    def make_node(self,node):
        if "module" in node:return self.ensure_tile(node["module"])
        split=QSplitter(Qt.Orientation.Horizontal if node["axis"]=="h" else Qt.Orientation.Vertical)
        split.setObjectName("MosaicInternalSplit");split.setHandleWidth(7);split.setChildrenCollapsible(False)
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
        if self.rebuilding or self.motion is not None:return
        for split,node in self.pairs:
            a,b=split.sizes()
            if a+b>0:node["ratio"]=max(.12,min(.88,a/(a+b)))
        self.store.save(self.tree);self.changed.emit()
    def clear_previews(self, immediate=False):
        for tile in self.tiles.values():tile.clear_preview(immediate=immediate)
    def _parent_split(self,key):
        for split,node in self.pairs:
            for index,child in enumerate(node["parts"]):
                if child.get("module")==key:return split,node,index
        return None
    def finish_motion(self):
        motion=self.motion
        if motion is None:return
        self.motion=None
        anim,finalize=motion
        anim.stop();anim.deleteLater();finalize()
    def _motion(self,start,end,ms,step,finalize):
        self.finish_motion()
        if duration(ms)==0:
            step(end);finalize();return
        anim=QVariantAnimation(self);self.motion=(anim,finalize)
        anim.setStartValue(float(start));anim.setEndValue(float(end));anim.setDuration(duration(ms))
        anim.setEasingCurve(QEasingCurve.Type.InOutCubic);anim.valueChanged.connect(step)
        anim.finished.connect(self.finish_motion);anim.start()
    def _fade_open(self,key):
        self.finish_motion()
        tile=self.tiles[key]
        effect=QGraphicsOpacityEffect(tile);tile.setGraphicsEffect(effect);effect.setOpacity(.3)
        self._motion(.3,1.,130,effect.setOpacity,lambda:tile.setGraphicsEffect(None))
    def _size_motion(self,key,opening,finalize):
        self.finish_motion()
        parent=self._parent_split(key)
        if parent is None:
            tile=self.tiles[key]
            if opening:self._fade_open(key)
            else:
                effect=QGraphicsOpacityEffect(tile);tile.setGraphicsEffect(effect);effect.setOpacity(1.)
                def finished():
                    tile.setGraphicsEffect(None);finalize()
                self._motion(1.,0.,MODULE_MS,effect.setOpacity,finished)
            return
        split,node,index=parent
        tile=self.tiles[key];old_min=tile.minimumSize();old_policy=tile.sizePolicy()
        sizes=split.sizes();total=max(1,sum(sizes))
        target=node["ratio"] if index==0 else 1-node["ratio"]
        start=0.0 if opening else sizes[index]/total
        end=target if opening else 0.0
        # Temporarily permit a true collapse, without changing ordinary minimums
        # when the user manually resizes the final mosaic.
        tile.setMinimumSize(0,0)
        tile.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        split.setCollapsible(index,True)
        def step(value):
            amount=round(total*max(0.,min(1.,float(value))))
            pair=[total-amount,total-amount];pair[index]=amount
            split.setSizes(pair)
        step(start)
        def finished():
            split.setCollapsible(index,False)
            tile.setSizePolicy(old_policy);tile.setMinimumSize(old_min)
            if opening:
                split.setSizes([round(node["ratio"]*total),round((1-node["ratio"])*total)])
            finalize()
        self._motion(start,end,MODULE_MS,step,finished)
    def _open_after_build(self,key,from_preview):
        epoch=self.epoch
        def start():
            if self.epoch!=epoch or key not in keys(self.tree):return
            # The live preview already allocated the space, so merely fade in
            # the newly dropped module; a click uses the complete size transition.
            if from_preview:self._fade_open(key)
            else:self._size_motion(key,True,lambda:self.changed.emit())
        QTimer.singleShot(0,self,start)
    def add(self,key):
        self.finish_motion()
        available=keys(self.tree)
        if key in available:return
        if key not in MODULES:return
        self.ensure_tile(key)
        if not available:self.tree=leaf(key)
        else:
            target=max(available,key=lambda k:self.tiles[k].width()*self.tiles[k].height())
            tile=self.tiles[target];edge="right" if tile.width()>=tile.height() else "bottom"
            self.tree=insert(self.tree,target,key,edge)
        self.store.save(self.tree);self.build();self._open_after_build(key,False)
    def place(self,target,key,edge):
        self.finish_motion()
        if target==key or target not in keys(self.tree) or key not in MODULES:return
        if edge not in ("left","right","top","bottom"):return
        self.ensure_tile(key)
        new=without(self.tree,key)
        self.tree=insert(new,target,key,edge)
        self.store.save(self.tree);self.build();self._open_after_build(key,True)
    def remove(self,key):
        self.finish_motion()
        if key not in keys(self.tree):return
        self.epoch+=1 # invalidate any not-yet-started opening transition
        result=without(self.tree,key)
        # Persist only the intended final layout; never temporary tween sizes.
        self.store.save(result)
        def finished():
            self.tree=result;self.build()
        self._size_motion(key,False,finished)

    def dragEnterEvent(self, event):
        if not module_key(event.mimeData()) and self.can_accept_audio(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if not module_key(event.mimeData()) and self.can_accept_audio(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        if not module_key(event.mimeData()) and self.can_accept_audio(event.mimeData()):
            self.audioDropped.emit(event.mimeData())
            event.acceptProposedAction()
        else:
            event.ignore()