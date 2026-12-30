"""Single-line label that recomputes right ellipsis after resize or text changes."""
from PySide6.QtCore import Qt, QEvent
from PySide6.QtWidgets import QLabel, QSizePolicy

class ElidedLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full_text = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setIndent(0)
        self.setText(text)

    def setText(self, text):
        old = self._full_text
        self._full_text = str(text or "")
        if not self.toolTip() or self.toolTip() == old:
            self.setToolTip(self._full_text)
        self._elide()

    def text(self):
        return self._full_text

    def displayText(self):
        return super().text()

    def fullText(self):
        return self._full_text

    def clear(self):
        self.setText("")

    def _elide(self):
        if self.wordWrap():
            super().setText(self._full_text)
            return
        available = max(0, self.contentsRect().width() - 2 * self.margin() - 2)
        super().setText(self.fontMetrics().elidedText(self._full_text, Qt.TextElideMode.ElideRight, available))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "_full_text") and event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._elide()

    def setWordWrap(self, enabled):
        super().setWordWrap(enabled)
        if hasattr(self, "_full_text"):
            self._elide()
