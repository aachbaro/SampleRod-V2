"""Paint-only laboratory sequencer treatment; native table owns all interaction."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter
from PySide6.QtWidgets import QHeaderView, QPushButton, QStyledItemDelegate, QTableWidget
from frontend.styles import theme


def blank_color():
    return QColor("#ededed" if QColor(theme.manager.p.BG_CARD).lightness() > 127 else "#414349")


def _paint_cell(painter, rect, text, bg, fg, font):
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    rect = QRectF(rect).adjusted(1.5, 1.5, -1.5, -1.5)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(bg)
    painter.drawRoundedRect(rect, 4, 4)
    painter.setFont(font)
    painter.setPen(fg)
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()


class PatternCellButton(QPushButton):
    def paintEvent(self, event):
        p = theme.manager.p
        active = bool(self.property("anchorActive") or self.property("lockActive"))
        background = QColor(p.TEXT) if active else blank_color()
        foreground = QColor(p.BG_CARD) if active else QColor(p.TEXT_MUTED)
        if self.underMouse():
            background = background.lighter(115) if background.lightness() < 128 else background.darker(110)
        painter = QPainter(self)
        font = self.font(); font.setPixelSize(11); font.setBold(False)
        _paint_cell(painter, self.rect(), self.text() if active else "", background, foreground, font)
        painter.end()


class PatternHitDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        background = index.data(Qt.ItemDataRole.BackgroundRole)
        foreground = index.data(Qt.ItemDataRole.ForegroundRole)
        bg = background.color() if isinstance(background, QBrush) else blank_color()
        fg = foreground.color() if isinstance(foreground, QBrush) else QColor(theme.manager.p.TEXT_MUTED)
        font = option.font; font.setPixelSize(11); font.setBold(False)
        _paint_cell(painter, option.rect, str(index.data() or ""), bg, fg, font)


class PatternHeader(QHeaderView):
    def paintSection(self, painter, rect, logicalIndex):
        p = theme.manager.p
        model = self.model()
        text = str(model.headerData(logicalIndex, self.orientation()) or "")
        bg = model.headerData(logicalIndex, self.orientation(), Qt.ItemDataRole.BackgroundRole)
        fg = model.headerData(logicalIndex, self.orientation(), Qt.ItemDataRole.ForegroundRole)
        base = QColor(p.BG_CARD)
        background = bg.color() if isinstance(bg, QBrush) else base
        foreground = fg.color() if isinstance(fg, QBrush) else QColor(p.TEXT_MUTED)
        painter.save()
        font = self.font(); font.setPixelSize(10); font.setBold(False)
        painter.fillRect(rect, base)
        if self.orientation() == Qt.Orientation.Horizontal and background != base:
            _paint_cell(painter, rect, text, background, foreground, font)
        else:
            painter.setFont(font); painter.setPen(foreground)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class IntegratedPatternTable(QTableWidget):
    def __init__(self, rows, columns):
        super().__init__(rows, columns)
        self.setHorizontalHeader(PatternHeader(Qt.Orientation.Horizontal, self))
        self.setVerticalHeader(PatternHeader(Qt.Orientation.Vertical, self))
        self.setItemDelegateForRow(2, PatternHitDelegate(self))
        self.setShowGrid(False)
        self.horizontalHeader().setFixedHeight(19)
        self.verticalHeader().setFixedWidth(35)

    def fit_columns(self):
        if not self.columnCount(): return
        available = max(0, self.viewport().width())
        width = max(30, available // self.columnCount())
        extra = available - width * self.columnCount()
        for column in range(self.columnCount()):
            self.setColumnWidth(column, width + int(column < extra))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_columns()
