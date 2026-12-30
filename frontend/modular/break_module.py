from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFileDialog, QTabWidget, QVBoxLayout, QWidget

from frontend.labo.audio_drop import can_accept_audio_drop, resolve_audio_drop_paths
from frontend.dragdrop import DropAcceptance, DropAction, describe_drop, drag_controller
from frontend.ui import IconButton, add_tab_close_button
from .waveform_module import _file_stamp, _path_key, _same_path, _editor_path, _finite

_AUDIO_FILTER = "Audio (*.wav *.flac *.aif *.aiff *.mp3 *.ogg);;Tous (*.*)"


class BreakModule(QWidget):
    """Conteneur a onglets pour l'outil Break : un fichier par onglet."""

    artifactCreated = Signal(object)
    activeFileChanged = Signal(str)

    def __init__(self, app_context, parent=None, editor_factory=None, *, keep_documents=False):
        super().__init__(parent)
        self.app_context = app_context
        self._editor_factory = editor_factory or self._default_editor
        self._keep_documents = bool(keep_documents)
        self._closed_editors = []
        self._document_states = {}
        self._document_stamps = {}
        self._active_editor = None

        self.setObjectName("BreakModule")
        self.setAcceptDrops(True)
        self._drop_target_id = f"break:{id(self)}"
        drag_controller().register_target(
            self._drop_target_id, self,
            lambda payload: DropAcceptance.accept(
                DropAction.LOAD_BREAK, describe_drop(DropAction.LOAD_BREAK, payload)
            ),
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._tabs = QTabWidget()
        self._tabs.setObjectName("BreakTabs")
        self._tabs.setTabsClosable(False)
        self._tabs.setMovable(True)
        self._tabs.setDocumentMode(True)
        self._tabs.currentChanged.connect(self._on_active_tab_changed)

        self._add_btn = IconButton("plus", tooltip="Ouvrir un break", size="s")
        self._add_btn.clicked.connect(self._open_file_dialog)
        self._tabs.tabBar().setUsesScrollButtons(True)
        self._tabs.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        if not self._add_btn._integrated_da():
            self._tabs.setCornerWidget(self._add_btn, Qt.Corner.TopRightCorner)
        else:
            self._tabs.setDocumentMode(True)
            self._tabs.tabBar().setDrawBase(False)
            self._add_btn.setParent(self)
            self._add_btn.hide()

        layout.addWidget(self._tabs)

    def open_file(self, path: str) -> bool:
        normalized = os.path.normpath(os.path.abspath(path))
        if not os.path.isfile(normalized):
            return False

        existing = self._index_for_path(normalized)
        if existing is not None:
            self._tabs.setCurrentIndex(existing)
            return True

        if self._keep_documents:
            for editor in list(self._closed_editors):
                if _same_path(_editor_path(editor), normalized):
                    self._closed_editors.remove(editor)
                    self._add_editor_tab(editor, normalized)
                    return True
        editor = self._editor_factory()
        disable_replace = getattr(editor, "set_drop_replace_enabled", None)
        if callable(disable_replace):
            disable_replace(False)

        artifact_signal = getattr(editor, "artifactCreated", None)
        if artifact_signal is not None:
            artifact_signal.connect(self.artifactCreated.emit)

        stamp = _file_stamp(normalized)
        ok = bool(editor.open_file(normalized))
        if not ok and self._keep_documents:
            self._cleanup_editor(editor)
            editor.deleteLater()
            return False
        if self._keep_documents:
            self._document_stamps[id(editor)] = stamp
            snapshot = self._document_states.get(_path_key(normalized))
            if snapshot and snapshot.get("stamp") == stamp:
                self._restore_markers(editor, snapshot)
        self._add_editor_tab(editor, normalized)
        return ok

    def _add_editor_tab(self, editor, normalized):
        index = self._tabs.addTab(editor, Path(normalized).stem)
        self._tabs.setTabToolTip(index, normalized)
        add_tab_close_button(self._tabs, index, lambda: self._close_editor(editor))
        self._tabs.setCurrentIndex(index)

    def current_path(self) -> str | None:
        editor = self._tabs.currentWidget()
        getter = getattr(editor, "current_path", None) if editor is not None else None
        return getter() if callable(getter) else None

    def dragEnterEvent(self, event):  # noqa: N802
        if self._can_accept_mime(event.mimeData()):
            drag_controller().enter_target(self._drop_target_id, event.mimeData())
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):  # noqa: N802
        drag_controller().leave_target(self._drop_target_id)
        event.accept()

    def dragMoveEvent(self, event):  # noqa: N802
        if self._can_accept_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):  # noqa: N802
        drag_controller().finish_drag()
        paths = self._paths_from_mime(event.mimeData())
        if not paths:
            event.ignore()
            return
        opened = False
        for path in paths:
            opened = self.open_file(path) or opened
        if opened:
            event.acceptProposedAction()
        else:
            event.ignore()

    def save_state(self) -> dict:
        tabs: list[dict[str, object]] = []
        for index in range(self._tabs.count()):
            editor = self._tabs.widget(index)
            getter = getattr(editor, "current_path", None)
            path = getter() if callable(getter) else None
            if not path:
                continue
            markers_getter = getattr(editor, "_get_current_markers", None)
            markers = markers_getter() if callable(markers_getter) else []
            tabs.append(
                {
                    "path": path,
                    "markers": [float(marker) for marker in (markers or [])],
                }
            )
        state = {"tabs": tabs, "active": self._tabs.currentIndex()}
        if self._keep_documents:
            documents = dict(self._document_states)
            for editor in self._all_editors():
                snapshot = self._capture_document(editor)
                if snapshot is not None:
                    documents[_path_key(snapshot["path"])] = snapshot
            state["documents"] = list(documents.values())
            # Markers are restored from verified documents, not unsigned tabs.
            state["tabs"] = [{"path": item["path"], "markers": item["markers"]} for item in tabs]
        return state

    def restore_state(self, state: dict) -> None:
        if self._keep_documents:
            for document in (state or {}).get("documents", []):
                if not isinstance(document, dict):
                    continue
                path = document.get("path")
                if isinstance(path, str) and _file_stamp(path) is not None and document.get("stamp") == _file_stamp(path):
                    self._document_states[_path_key(path)] = document
        else:
            self._clear_tabs()
        for raw_tab in (state or {}).get("tabs", []):
            if not isinstance(raw_tab, dict):
                continue
            path = str(raw_tab.get("path") or "")
            if not path:
                continue
            if not self.open_file(path):
                continue
            if not self._keep_documents:
                editor = self._tabs.currentWidget()
                setter = getattr(editor, "set_markers", None)
                if callable(setter):
                    setter(list(raw_tab.get("markers") or []))
        active = int((state or {}).get("active", 0) or 0)
        if 0 <= active < self._tabs.count():
            self._tabs.setCurrentIndex(active)

    def cleanup(self) -> None:
        for editor in self._all_editors():
            self._cleanup_editor(editor)
        for editor in self._closed_editors:
            editor.deleteLater()
        self._closed_editors.clear()
        self._document_stamps.clear()

    def _all_editors(self):
        return [self._tabs.widget(i) for i in range(self._tabs.count())] + list(self._closed_editors)

    def suspend(self) -> None:
        for editor in self._all_editors():
            self._pause_editor(editor)

    def _on_active_tab_changed(self, *_args):
        editor = self._tabs.currentWidget()
        if self._keep_documents and self._active_editor is not None and editor is not self._active_editor:
            self._pause_editor(self._active_editor)
        self._active_editor = editor
        self.activeFileChanged.emit(self.current_path() or "")

    @staticmethod
    def _pause_editor(editor):
        # Do not call cleanup() here: it clears generator preview caches.
        for obj, method in ((editor, "_stop_tempo_preview"),
                            (getattr(editor, "generator_panel", None), "_stop_preview"),
                            (getattr(editor, "_waveform_widget", None), "stop_audio")):
            stop = getattr(obj, method, None)
            if callable(stop):
                stop()

    def _capture_document(self, editor):
        path = _editor_path(editor)
        stamp = _file_stamp(path)
        # Markers on an edited temp waveform may not match the source file.
        if not stamp or stamp != self._document_stamps.get(id(editor)):
            return None
        working_path = getattr(editor, "_working_path", path)
        if working_path and not _same_path(working_path, path):
            return None
        wave = getattr(editor, "_waveform_widget", None)
        history = getattr(wave, "history", None)
        commands = getattr(history, "_commands", [])
        index = getattr(history, "_index", -1)
        if any(command.get("action") in ("cut", "loudness") for command in commands[:index + 1]):
            return None
        ready = getattr(editor, "_waveform_ready", None)
        if callable(ready) and not ready():
            return None
        getter = getattr(editor, "_get_current_markers", None)
        if not callable(getter):
            return None
        markers = [m for m in (_finite(v) for v in list(getter() or [])[:8192]) if m is not None and m >= 0]
        return {"path": path, "stamp": stamp, "markers": markers}

    @staticmethod
    def _restore_markers(editor, snapshot):
        setter = getattr(editor, "set_markers", None)
        values = snapshot.get("markers")
        if callable(setter) and isinstance(values, list):
            setter([m for m in (_finite(v) for v in values[:8192]) if m is not None and m >= 0])

    def _close_editor(self, editor) -> None:
        index = self._tabs.indexOf(editor)
        if index >= 0:
            self._close_tab(index)

    def _close_tab(self, index: int) -> None:
        editor = self._tabs.widget(index)
        if editor is None:
            return
        if self._keep_documents:
            self._pause_editor(editor)
            state = self._capture_document(editor)
            if state is not None:
                self._document_states[_path_key(state["path"])] = state
            self._tabs.removeTab(index)
            # A BreakWidget may carry edits/analysis/generator state with no
            # complete serialisation API. Keep the actual working session.
            editor.hide()
            self._closed_editors.append(editor)
        else:
            self._tabs.removeTab(index)
            self._cleanup_editor(editor)
            editor.deleteLater()

    def _clear_tabs(self) -> None:
        while self._tabs.count():
            editor = self._tabs.widget(0)
            self._tabs.removeTab(0)
            if editor is not None:
                self._cleanup_editor(editor)
                editor.deleteLater()

    @staticmethod
    def _cleanup_editor(editor) -> None:
        cleanup = getattr(editor, "cleanup", None)
        if callable(cleanup):
            try:
                cleanup()
            except Exception:
                pass

    def _index_for_path(self, normalized: str) -> int | None:
        for index in range(self._tabs.count()):
            editor = self._tabs.widget(index)
            getter = getattr(editor, "current_path", None)
            if callable(getter) and _same_path(getter(), normalized):
                return index
        return None

    def _open_file_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Ouvrir des breaks",
            "",
            _AUDIO_FILTER,
        )
        for path in paths or []:
            self.open_file(path)

    def _default_editor(self) -> QWidget:
        from frontend.labo.break_widget import BreakWidget

        return BreakWidget(self.app_context)

    def _can_accept_mime(self, mime) -> bool:
        return can_accept_audio_drop(
            mime,
            sample_path_lookup=self._path_for_sample_id,
            artifact_path_lookup=self._path_for_artifact_id,
        )

    def _paths_from_mime(self, mime) -> list[str]:
        return resolve_audio_drop_paths(
            mime,
            sample_path_lookup=self._path_for_sample_id,
            artifact_path_lookup=self._path_for_artifact_id,
        )

    def _path_for_sample_id(self, sample_id: int) -> str | None:
        store = getattr(self.app_context, "sample_store", None)
        if store is None:
            return None
        samples = store.get_cached()
        sample = next(
            (sample for sample in samples if int(getattr(sample, "id", -1)) == int(sample_id)),
            None,
        )
        path = getattr(sample, "path", "") if sample is not None else ""
        return str(path or "") or None

    def _path_for_artifact_id(self, artifact_id: str) -> str | None:
        store = getattr(self.app_context, "lab_artifact_store", None)
        resolver = getattr(store, "resolve_path", None)
        if callable(resolver):
            return resolver(artifact_id)
        return None
