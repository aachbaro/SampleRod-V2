# -----------------------------------------------------------------------------
# ROLE DANS L'ARCHITECTURE
# - Regroupe la ligne unitaire du tableau de hits du BreakWidget.
# - Isole le drag d'une slice et la logique UI compacte du tableau.
#
# CE QUI EST COUVERT
# - Catalogue des labels de coups + abreviations + couleurs.
# - _HitRow : selection, changement de label, suppression, drag d'un hit.
#
# LIENS CLES
# - frontend/labo/break/break_hits_table.py : reconstruit la liste de _HitRow.
# - backend/services/drum_analysis_service.py : type DrumSlice.
# -----------------------------------------------------------------------------

from __future__ import annotations

import os
import tempfile

import soundfile as sf
from PySide6.QtCore import QEvent, QMimeData, QSignalBlocker, Qt, QUrl, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from backend.services.drum_analysis_service import DrumSlice
from frontend.ui import IconButton
from .hit_keyboard import (hit_class_for_key, keyboard_top_row, keyboard_help_text,
                           keyboard_help_detail, shortcut_for_class)

MANUAL_HIT_LABEL_OPTIONS: tuple[str, ...] = (
    "kick", "kick_ghost", "snare", "snare_ghost",
    "snare_ruff", "clap", "closed_hat", "open_hat",
    "crash", "ride", "tom", "perc",
)
HIT_LABEL_SHORT: dict[str, str] = {
    "kick": "K",  "kick_ghost": "Kg", "snare": "S",  "snare_ghost": "Sg",
    "snare_ruff": "Rf", "clap": "C",  "closed_hat": "HC", "open_hat": "HO",
    "crash": "Cr", "ride": "Rd", "tom": "T",  "perc": "P",
}
HIT_LABEL_COLOR: dict[str, str] = {
    "kick": "#e05c5c",     "kick_ghost": "#c47878",
    "snare": "#e0a040",    "snare_ghost": "#c49060",  "snare_ruff": "#c4a070",
    "clap": "#d4b040",
    "closed_hat": "#4bb6b7", "open_hat": "#2ec4c5",
    "crash": "#9b6ee0",    "ride": "#7a5cb8",
    "tom": "#5ca0e0",      "perc": "#7abce0",
}


HIT_LABEL_DISPLAY = {key: key.replace("_", " ").title() for key in MANUAL_HIT_LABEL_OPTIONS}
_NAV_KEYS = {Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Space}
_CLASS_STRIP_MIN_WIDTH = 740


class _HitRow(QFrame):
    selected = Signal(int)
    removeRequested = Signal(int)
    labelChanged = Signal(int, str)
    dragStarted = Signal()
    dragFinished = Signal()
    moveRequested = Signal(int, int)
    focused = Signal(int)

    def __init__(self, drum_slice: DrumSlice, source_path: str, parent=None):
        super().__init__(parent)
        self.drum_slice = drum_slice
        self._source_path = source_path
        self._drag_start_pos = None
        self._current_label = drum_slice.label
        self._build_ui()

    def _build_ui(self) -> None:
        self.setObjectName("BreakHitRow")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


        row = QHBoxLayout(self)
        row.setContentsMargins(8, 5, 8, 5)
        row.setSpacing(8)

        grip = QLabel("⠿")
        grip.setObjectName("BreakHitGrip")
        grip.setFixedWidth(12)

        idx = QLabel(f"{self.drum_slice.index:02d}")
        idx.setObjectName("BreakHitIndex")
        idx.setFixedWidth(22)
        idx.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.badge = QLabel()
        self.badge.setObjectName("BreakHitBadge")
        self.badge.setFixedWidth(30)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        dur = self.drum_slice.end_s - self.drum_slice.start_s
        self._time_text = f"{self.drum_slice.start_s:.3f}s · {dur*1000:.0f}ms"
        self._time_label = QLabel(self._time_text)
        self._time_label.setObjectName("BreakHitTime")
        self._time_label.setToolTip(f"{self.drum_slice.start_s:.3f}s → {self.drum_slice.end_s:.3f}s · {dur*1000:.0f}ms")
        # The time remains available as a tooltip when a narrow mosaic tile clips it.
        self._time_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._time_label.setMaximumWidth(110)

        self.combo = QComboBox()
        self.combo.setObjectName("BreakCombo")
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(8)
        self.combo.setMinimumWidth(110)
        self.combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for label in MANUAL_HIT_LABEL_OPTIONS:
            self.combo.addItem(HIT_LABEL_DISPLAY[label], label)
        # Keep detector-only labels intact instead of silently coercing them.
        if self.combo.findData(self._current_label) < 0:
            self.combo.addItem(self._current_label.replace("_", " ").title(), self._current_label)
        self.combo.activated.connect(self._on_combo_changed)
        self.combo.installEventFilter(self)

        self._classes = QWidget()
        self._classes.setObjectName("BreakHitRadios")
        class_row = QHBoxLayout(self._classes)
        class_row.setContentsMargins(0, 0, 0, 0)
        class_row.setSpacing(2)
        self._class_buttons = {}
        self._radio_group = QButtonGroup(self)
        self._radio_group.setExclusive(True)
        for label in MANUAL_HIT_LABEL_OPTIONS:
            short = HIT_LABEL_SHORT[label]
            button = QPushButton(short)
            button.setObjectName("BreakHitClass")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setFixedSize(24 if len(short) == 1 else 28, 24)
            button.setToolTip(HIT_LABEL_DISPLAY[label])
            button.setAccessibleName(HIT_LABEL_DISPLAY[label])
            button.clicked.connect(lambda _checked, key=label: self._choose_class(key))
            self._radio_group.addButton(button)
            self._class_buttons[label] = button
            class_row.addWidget(button)
        # Hidden by default so the layout has a small minimumSizeHint and the
        # owning scroll area's horizontal-scroll policy cannot force a wide row.
        self._classes.hide()

        self._play_button = IconButton("player-play", size="s", tooltip="Écouter le hit")
        self._play_button.setObjectName("BreakIconBtn")
        self._play_button.setFixedSize(28, 28)
        self._play_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._play_button.setToolTip("Écouter le hit")
        self._play_button.clicked.connect(self._select_and_play)

        row.addWidget(grip)
        row.addWidget(idx)
        row.addWidget(self.badge)
        row.addWidget(self._time_label, 1)
        row.addWidget(self.combo, 2)
        row.addWidget(self._classes)
        row.addWidget(self._play_button)
        self._refresh_classes()
        self._refresh_keyboard_hints()

    def _refresh_keyboard_hints(self):
        row = keyboard_top_row()
        if getattr(self, "_keyboard_hint_row", None) == row:
            return
        self._keyboard_hint_row = row
        self.setToolTip(keyboard_help_text(row) + "\n" + keyboard_help_detail(row))
        for label, button in self._class_buttons.items():
            key = shortcut_for_class(label, row)
            button.setToolTip(f"{HIT_LABEL_DISPLAY[label]} · {key}")
            index = self.combo.findData(label)
            self.combo.setItemData(index, f"{HIT_LABEL_DISPLAY[label]} · {key}", Qt.ItemDataRole.ToolTipRole)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        show = self.width() >= _CLASS_STRIP_MIN_WIDTH
        if self._classes.isHidden() == show:
            self._classes.setVisible(show)
        self._time_label.setText(self._time_label.fontMetrics().elidedText(
            self._time_text, Qt.TextElideMode.ElideRight, max(0, self._time_label.width())))

    def _refresh_classes(self) -> None:
        color = HIT_LABEL_COLOR.get(self._current_label, "#7abce0")
        self.badge.setText(HIT_LABEL_SHORT.get(self._current_label, "?"))
        self.badge.setToolTip(HIT_LABEL_DISPLAY.get(self._current_label, self._current_label.replace("_", " ")))
        self.badge.setStyleSheet(
            f"background: {color}; color: #141414; border: 0;"
            "border-radius: 10px; padding: 3px; font-size: 11px; font-weight: 600;"
        )
        with QSignalBlocker(self.combo):
            self.combo.setCurrentIndex(self.combo.findData(self._current_label))
        self._radio_group.setExclusive(False)
        for label, button in self._class_buttons.items():
            active_color = HIT_LABEL_COLOR[label]
            button.setChecked(label == self._current_label)
            button.setStyleSheet(
                f"QPushButton {{ border: 0; background: transparent; padding: 0; font-size: 10px; }}"
                f"QPushButton:checked {{ background: {active_color}; color: #141414; border-radius: 12px; }}"
            )
        self._radio_group.setExclusive(True)

    def _choose_class(self, label: str) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._on_radio(label)

    def _on_combo_changed(self, index: int) -> None:
        if index < 0:
            return
        self._on_radio(self.combo.itemData(index))

    def _on_radio(self, new_label: str) -> None:
        """All manual controls emit the original, persistent controller signal."""
        if new_label not in MANUAL_HIT_LABEL_OPTIONS:
            self._refresh_classes()
            return
        # A user can deliberately confirm the automatically detected class.
        # The old radio buttons emitted even when already checked, letting
        # that manual correction survive a subsequent re-analysis.
        self._current_label = new_label
        self._refresh_classes()
        self.labelChanged.emit(self.drum_slice.index, new_label)

    def _select_and_play(self) -> None:
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self.selected.emit(self.drum_slice.index)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._refresh_keyboard_hints()
        self.focused.emit(self.drum_slice.index)

    def _key_supported(self, event) -> bool:
        if event.key() in _NAV_KEYS:
            return event.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier)
        return hit_class_for_key(event) is not None

    def _keyboard(self, event) -> bool:
        if not self._key_supported(event):
            return False
        self._refresh_keyboard_hints()
        key = event.key()
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.moveRequested.emit(self.drum_slice.index, -1 if key == Qt.Key.Key_Up else 1)
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            delta = -1 if key == Qt.Key.Key_Left else 1
            if self._current_label in MANUAL_HIT_LABEL_OPTIONS:
                pos = (MANUAL_HIT_LABEL_OPTIONS.index(self._current_label) + delta) % len(MANUAL_HIT_LABEL_OPTIONS)
            else:
                pos = 0 if delta > 0 else len(MANUAL_HIT_LABEL_OPTIONS) - 1
            self._on_radio(MANUAL_HIT_LABEL_OPTIONS[pos])
        elif key == Qt.Key.Key_Space:
            self._select_and_play()
        else:
            label = hit_class_for_key(event)
            if label is None:
                return False
            self._on_radio(label)
        event.accept()
        return True

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride and self._key_supported(event):
            event.accept()
            return True
        return super().event(event)

    def eventFilter(self, watched, event):
        if watched is self.combo and not self.combo.view().isVisible():
            if event.type() == QEvent.Type.FocusIn:
                self._refresh_keyboard_hints()
                self.focused.emit(self.drum_slice.index)
            elif event.type() == QEvent.Type.ShortcutOverride and self._key_supported(event):
                event.accept()
                return True
            elif event.type() == QEvent.Type.KeyPress and self._keyboard(event):
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if not self._keyboard(event):
            super().keyPressEvent(event)

    def get_label(self) -> str:
        return self._current_label

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._drag_start_pos is not None:
                dist = (event.pos() - self._drag_start_pos).manhattanLength()
                if dist < QApplication.startDragDistance():
                    self._select_and_play()
            self._drag_start_pos = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton) and self._drag_start_pos is not None:
            dist = (event.pos() - self._drag_start_pos).manhattanLength()
            if dist > QApplication.startDragDistance():
                self._drag_start_pos = None
                self._start_drag()
        super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = None
            self.removeRequested.emit(self.drum_slice.index)
        super().mouseDoubleClickEvent(event)

    def _start_drag(self) -> None:
        if not self._source_path or not os.path.isfile(self._source_path):
            return
        try:
            audio, sr = sf.read(self._source_path, dtype="float32", always_2d=False)
            s0 = int(self.drum_slice.start_s * sr)
            s1 = int(self.drum_slice.end_s * sr)
            segment = audio[s0:s1]
            if segment.size == 0:
                return
            source_name = os.path.splitext(os.path.basename(self._source_path))[0]
            label_slug = self._current_label
            fname = f"{label_slug}__{source_name}__{self.drum_slice.index:02d}.wav"
            fname = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in fname)
            temp_path = os.path.join(tempfile.gettempdir(), fname)
            sf.write(temp_path, segment, int(sr))
        except Exception:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return

        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(temp_path)])
        drag = QDrag(self)
        drag.setMimeData(mime)
        self.dragStarted.emit()
        drag.exec(Qt.DropAction.CopyAction)
        self.dragFinished.emit()
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)
