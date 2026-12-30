"""Antialiased paint primitives for the visual lab. Qt events remain native."""
from __future__ import annotations
from PySide6.QtCore import Qt, QRectF, QRect
from PySide6.QtGui import QPainter,QColor,QPen,QIcon
from PySide6.QtWidgets import QPushButton,QToolButton,QFrame,QLineEdit
from PySide6 import QtWidgets

def round_shape(p,w,h,fill,border,radius,thickness=1):
    p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
    p.setPen(QPen(QColor(border),thickness) if border else Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill))
    inset=thickness/2 if border else 0
    p.drawRoundedRect(QRectF(inset,inset,max(0,w-2*inset),max(0,h-2*inset)),radius,radius)

def button_colors(b):
    name=b.objectName()
    checked=b.isCheckable() and b.isChecked()
    active=checked or bool(b.property("opened")==True)
    hover=b.underMouse() or b.isDown()
    if name=="hitClass":return (str(b.property("hitColor") or "#444444"),None,"#ffffff") if active else ("#eeeeee" if hover else "#ffffff",None,"#555555")
    if name=="sampleTabClose":return ("#d5d9de" if hover else "#f3f3f3",None,"#555555")
    if name=="moduleHandle":return ("#efefef" if hover else "#ffffff",None,"#444444")
    if name=="tileClose" and hover:return "#b94b50",None,"#ffffff"
    if name=="audioGrip":return ("#cfe7d9" if hover else "#e8f3ec"),None,"#111111"
    if name=="primary" or bool(b.property("primary")==True):return ("#edce57" if hover else "#f8d96e"),None,"#111111"
    if name=="binButton" and active:return "#388267",None,"#ffffff"
    if not b.isEnabled():return "#f5f5f5","#d3d3d3","#8b8b8b"
    if active:return ("#333333" if hover else "#111111"),None,"#ffffff"
    if hover:return "#e9e9e9",None,"#111111"
    return "#ffffff","#111111","#111111"

def draw_button(b):
    if b.width()<=0 or b.height()<=0:return
    p=QPainter(b)
    p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.TextAntialiasing)
    if b.objectName()!="sampleTabClose":p.fillRect(b.rect(),QColor("#ffffff"))
    fill,border,ink=button_colors(b)
    name=b.objectName();radius=min(b.width(),b.height())/2
    if name=="moduleHandle":radius=10
    if b.hasFocus() and b.focusPolicy()!=Qt.FocusPolicy.NoFocus and not border:border="#4c79b3"
    round_shape(p,b.width(),b.height(),fill,border,radius,1)
    p.setFont(b.font());p.setPen(QColor(ink))
    text=b.text().replace("&&","\0").replace("&","").replace("\0","&")
    icon=b.icon()
    size=b.iconSize()
    has_icon=not icon.isNull()
    iw=min(size.width(),b.width()-8) if has_icon else 0
    ih=min(size.height(),b.height()-8) if has_icon else 0
    gap=5 if text and has_icon else 0
    tw=p.fontMetrics().horizontalAdvance(text) if text else 0
    available=max(0,b.width()-(4 if name=='moduleHandle' else 10)-iw-gap)
    if tw>available and text:
        text=p.fontMetrics().elidedText(text,Qt.TextElideMode.ElideRight,available);tw=p.fontMetrics().horizontalAdvance(text)
    left=(3 if name=="moduleHandle" else 8) if name in ("binButton","moduleHandle") else max(3,(b.width()-iw-gap-tw)//2)
    if has_icon:
        mode=QIcon.Mode.Disabled if not b.isEnabled() else QIcon.Mode.Normal
        state=QIcon.State.On if b.isCheckable() and b.isChecked() else QIcon.State.Off
        icon.paint(p,QRect(left,(b.height()-ih)//2,iw,ih),Qt.AlignmentFlag.AlignCenter,mode,state)
    if text:
        p.drawText(QRectF(left+iw+gap,0,tw+2,b.height()),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,text)
    p.end()

class SmoothButton(QPushButton):
    def paintEvent(self,event):draw_button(self)

class SmoothToolButton(QToolButton):
    def paintEvent(self,event):
        if self.objectName()=="labNativeButton":draw_button(self)
        else:super().paintEvent(event)

class SmoothLineEdit(QLineEdit):
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(),QColor("#ffffff"))
        border=("#111111" if self.hasFocus() else None) if self.objectName()=="sampleName" else ("#4c79b3" if self.hasFocus() else "#111111")
        round_shape(p,self.width(),self.height(),"#ffffff",border,self.height()/2,1)
        p.end()
        super().paintEvent(event)

class RoundedFrame(QFrame):
    def paintEvent(self,event):
        name=self.objectName()
        styles={
            "card":("#ffffff","#111111",15,1),
            "workshop":("#ffffff","#388267" if self.property("dropActive") else "#111111",15,1),
            "module":("#ffffff","#dedede",12,1),
            "mosaicTile":("#ffffff","#bdbdbd",14,1),
            "mosaicEmpty":("#ffffff","#d6d6d6",13,1),
            "dropPreview":("#e0f0e5","#388267",10,2),
            "stemCard":("#ffffff","#dedede",10,1),
        }
        if name not in styles:
            super().paintEvent(event);return
        fill,border,radius,thickness=styles[name]
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(),QColor("#ffffff"))
        round_shape(p,self.width(),self.height(),fill,border,min(radius,self.width()/2,self.height()/2),thickness)
        p.end()

def install_native_button_classes():
    # Only the laboratory process calls this, before importing native waveform
    # UI builders. Same native Qt classes/signals/focus, just custom painting.
    QtWidgets.QPushButton=SmoothButton
    QtWidgets.QToolButton=SmoothToolButton
