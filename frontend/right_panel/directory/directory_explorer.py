"""Read-only, lazy filesystem explorer for the integrated Reserve."""
from __future__ import annotations

import os
import pickle
from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QAbstractItemView, QTreeView, QMenu

from backend.services.audio_metadata import is_audio_file, normalize_audio_path
from frontend.dragdrop import (
    DragItem, DragKind, DragPayload, DragProvenance, MaterialOperation,
    MaterialStatus, attach_payload, drag_preview_pixmap, drag_session,
)
from .directory_navigation import DirectoryNavigationController, _is_path_in_folder


class ExplorerNavigationController(DirectoryNavigationController):
    def _tree_root_for(self, path):
        # Expanding nested folders must not replace the visible tree with
        # their parent. Keep the chosen root until the user navigates outside it.
        root = getattr(self.widget, "root_dir", "")
        if root and _is_path_in_folder(path, root):
            return root
        return super()._tree_root_for(path)


class AudioExplorerTree(QTreeView):
    def __init__(self, browser, parent=None):
        super().__init__(parent)
        self.browser = browser
        self.setObjectName("DirectoryTree")
        self.setHeaderHidden(True)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setUniformRowHeights(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setDragEnabled(True)
        self.setAcceptDrops(False)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def path(self, index=None):
        index = index if index is not None else self.currentIndex()
        return normalize_audio_path(self.model().filePath(index)) if index.isValid() else ""

    def audio_entry(self):
        path = self.path()
        if path and os.path.isfile(path) and is_audio_file(path):
            return self.browser._build_reserve_entry(path)
        return None

    def drag_mime(self):
        entry = self.audio_entry()
        if entry is None:
            return None, None
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(entry.path)])
        if entry.sample_id is not None:
            mime.setData("application/x-sample-card", pickle.dumps({"sample_id": int(entry.sample_id)}))
        payload = DragPayload(
            kind=DragKind.AUDIO_FILE, items=(DragItem(
                item_id=str(entry.sample_id or ""), path=entry.path,
                display_name=entry.display_name or os.path.basename(entry.path),
            ),), source_id=f"directory:{entry.sample_id or entry.path}",
            source_module="directory", status=MaterialStatus.SOURCE,
            provenance=DragProvenance(entry.path, MaterialOperation.IMPORT),
        )
        attach_payload(mime, payload)
        return mime, payload

    def startDrag(self, supported_actions):
        mime, payload = self.drag_mime()
        if mime is None:
            return
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(drag_preview_pixmap(payload))
        with drag_session(payload):
            drag.exec(Qt.DropAction.CopyAction)

    def keyPressEvent(self, event):
        entry = self.audio_entry()
        if entry is not None:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.browser.send_path_to_composer(entry.path)
                event.accept()
                return
            if event.key() == Qt.Key.Key_Space:
                self.browser.reserve_actions.preview(entry)
                event.accept()
                return
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event):
        path = self.path(self.indexAt(event.position().toPoint()))
        if path and os.path.isfile(path) and is_audio_file(path):
            self.browser.send_path_to_composer(path)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        index = self.indexAt(event.pos())
        if not index.isValid():
            return
        self.setCurrentIndex(index)
        entry = self.audio_entry()
        if entry is None:
            return
        menu = QMenu(self)
        menu.addAction("Pré-écouter").triggered.connect(lambda: self.browser.reserve_actions.preview(entry))
        menu.addAction("Ouvrir dans Waveform").triggered.connect(lambda: self.browser.send_path_to_composer(entry.path))
        menu.addAction("Afficher dans le dossier").triggered.connect(lambda: self.browser.reserve_actions.reveal_in_folder(entry))
        menu.addAction("Actions détaillées (liste)").triggered.connect(self.browser._show_folder_list)
        menu.exec(event.globalPos())
