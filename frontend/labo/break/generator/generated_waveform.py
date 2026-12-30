"""Read-only waveform of a *real rendered* break, never a simulated pattern."""
from __future__ import annotations

import logging
import os
import numpy as np
import soundfile as sf
from PySide6.QtCore import Qt, QRectF, QLineF
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget
from frontend.styles import theme

log = logging.getLogger(__name__)


class GeneratedWaveformPreview(QWidget):
    """Fixed-height, bounded real PCM peak envelope; no transport side-effects."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("GeneratedWaveformPreview")
        self.setFixedHeight(104)
        self.setMinimumWidth(140)
        self._peaks = None
        self._path = None
        self._status = "Générez un pattern pour afficher sa forme d’onde."
        self.duration = 0.0
        theme.manager.themeChanged.connect(lambda *_: self.update())

    def clear(self, status=None):
        self._path = None
        self._peaks = None
        self.duration = 0.0
        self._status = status or "Forme d’onde disponible après génération ou préécoute."
        self.update()

    def set_audio_path(self, path):
        if self._path == path and self._peaks is not None:
            return True
        if not path or not os.path.isfile(path):
            self.clear("Fichier de rendu indisponible.")
            return False
        try:
            # At most 640 envelope bins. Read blocks rather than allocating
            # an arbitrarily large full waveform; actual PCM is never modified.
            with sf.SoundFile(path) as audio:
                count = max(1, min(640, audio.frames))
                if not audio.frames or not audio.samplerate:
                    raise ValueError("empty audio")
                edges = np.linspace(0, audio.frames, count + 1, dtype=np.int64)
                lows = np.zeros(count, dtype=np.float32)
                highs = np.zeros(count, dtype=np.float32)
                for i in range(count):
                    remaining = int(edges[i+1] - edges[i])
                    low, high = 1.0, -1.0
                    while remaining:
                        chunk = audio.read(min(remaining, 16384), dtype="float32", always_2d=True)
                        if not len(chunk):
                            break
                        low = min(low, float(np.min(chunk)))
                        high = max(high, float(np.max(chunk)))
                        remaining -= len(chunk)
                    lows[i] = low if low <= high else 0.0
                    highs[i] = high if low <= high else 0.0
                self.duration = audio.frames / audio.samplerate
            self._peaks = (lows, highs)
            self._path = str(path)
            self._status = ""
            self.update()
            return True
        except Exception:
            log.exception("Unable to read rendered break waveform")
            self.clear("Impossible de lire la forme d’onde du rendu.")
            return False

    def paintEvent(self, _event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(.5,.5,-.5,-.5)
        p.setPen(QPen(QColor("#3c3c3c"),1)); p.setBrush(QColor("#1b1b1b"))
        p.drawRoundedRect(rect, 9, 9)
        plot = rect.adjusted(8, 5, -8, -18)
        p.setPen(QPen(QColor("#323232"), 1))
        for i in range(17):
            x = plot.left() + plot.width() * i / 16
            p.drawLine(QLineF(x, plot.top(), x, plot.bottom()))
        p.setPen(QPen(QColor("#676767"), 1))
        p.drawLine(QLineF(plot.left(), plot.center().y(), plot.right(), plot.center().y()))
        if self._peaks is not None:
            lows, highs = self._peaks
            p.setPen(QPen(QColor("#dedede"),1))
            half = plot.height() * .46
            for i, (low, high) in enumerate(zip(lows, highs)):
                x = plot.left() + plot.width() * (i + .5) / len(lows)
                y1 = plot.center().y() - half * max(-1.,min(1.,float(high)))
                y2 = plot.center().y() - half * max(-1.,min(1.,float(low)))
                p.drawLine(QLineF(x, y1, x, max(y1+.5,y2)))
            p.setPen(QColor("#bdbdbd"))
            p.drawText(rect.adjusted(8,0,-8,-3), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft, "0 s")
            p.drawText(rect.adjusted(8,0,-8,-3), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight,
                       f"{self.duration:.2f} s")
        else:
            p.setPen(QColor("#bdbdbd"))
            p.drawText(plot.adjusted(5,0,-5,0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._status)
        p.end()