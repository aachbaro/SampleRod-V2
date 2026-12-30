"""Small vector primitives for the integrated workspace only.

QSS still provides metrics, native text/icon layout and interaction. Rounded
surfaces are painted once with device-independent coordinates, including an
inset half-pixel border; no masks, clipped corner rectangles or pixmap scaling.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QPushButton, QStyle, QStyleOptionButton

from frontend.styles import theme


def paint_round_surface(painter, rect, *, radius, fill=None, border=None, width=1.0, dashed=False):
    """Draw a vector rounded rectangle with an unclipped antialiased edge."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    inset = width / 2 if border else 0
    bounds = QRectF(rect).adjusted(inset, inset, -inset, -inset)
    if bounds.width() > 0 and bounds.height() > 0:
        painter.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
        if border:
            pen = QPen(QColor(border), width)
            if dashed:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
        r = min(float(radius), bounds.width() / 2, bounds.height() / 2)
        painter.drawRoundedRect(bounds, r, r)
    painter.restore()


class RoundedFrame(QFrame):
    """Native frame/layout, custom paint only: card, tile, preview or empty."""
    def __init__(self, parent=None, *, surface="card"):
        super().__init__(parent)
        self.surface = surface
        self.setFrameShape(QFrame.Shape.NoFrame)

    def paintEvent(self, event):  # noqa: N802
        p = theme.manager.p
        outline = p.BORDER if theme.manager.is_dark() else "#262626"
        painter = QPainter(self)
        if self.surface == "preview":
            paint_round_surface(painter, self.rect(), radius=9, fill=p.BG_HOVER, border=p.ACCENT, width=2)
        elif self.surface == "empty":
            paint_round_surface(painter, self.rect(), radius=12, border=p.BORDER, dashed=True)
        elif self.surface == "tile":
            paint_round_surface(painter, self.rect(), radius=13, fill=p.BG_CARD,
                                border=p.BORDER_LIGHT if theme.manager.is_dark() else "#b3b3b3")
        else:
            paint_round_surface(painter, self.rect(), radius=15, fill=p.BG_CARD, border=outline)
        painter.end()


class RoundedPushButton(QPushButton):
    """Keep QPushButton events and label layout, replace just its surface."""
    def __init__(self, text="", parent=None, *, surface="pill"):
        super().__init__(text, parent)
        self.surface = surface

    def paintEvent(self, event):  # noqa: N802
        p = theme.manager.p
        painter = QPainter(self)
        dark = theme.manager.is_dark()
        hover = self.underMouse() or self.isDown()
        active = bool(self.property("opened"))
        fill = None
        border = None
        radius = self.height() / 2
        if self.surface in ("handle", "close"):
            if hover:
                fill = p.BG_HOVER
                radius = 5 if self.surface == "handle" else radius
        elif self.surface == "primary" and self.isEnabled():
            fill = "#efc940" if hover else "#f8d96e"
        elif active:
            fill = "#f4f4f4" if dark else "#181818"
        elif hover:
            fill = p.BG_HOVER
        else:
            fill = p.BG_CARD
            border = p.BORDER if dark else "#232323"
        if fill or border:
            paint_round_surface(painter, self.rect(), radius=radius, fill=fill, border=border)
        # QStyle preserves the platform's label/icon arrangement, mnemonic and
        # disabled state instead of duplicating text measurement/placement.
        option = QStyleOptionButton()
        self.initStyleOption(option)
        self.style().drawControl(QStyle.ControlElement.CE_PushButtonLabel, option, painter, self)
        painter.end()