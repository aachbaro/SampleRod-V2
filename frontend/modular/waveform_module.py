# -----------------------------------------------------------------------------
# ROLE DANS L'ARCHITECTURE
# - Module Waveform de l'atelier modulaire : un conteneur a ONGLETS ou chaque
#   onglet edite un fichier. Ouvrir un nouveau fichier = nouvel onglet (au lieu
#   d'une nouvelle fenetre).
# - Enveloppe le WaveformToolWidget existant (un par onglet) et relaie ses
#   signaux (artifactCreated, separationRequested).
#
# API attendue par le WindowManager
# - open_file(path)          : ouvre / focus l'onglet du fichier
# - current_path()           : fichier de l'onglet actif
# - save_state()/restore_state(): liste des fichiers + onglet actif (session)
#
# LIENS CLES
# - frontend/labo/waveform_tool.py : l'editeur reel (un par onglet)
# - frontend/modular/modules_setup.py : factory du module 'waveform'
# -----------------------------------------------------------------------------

from __future__ import annotations

import os
import math
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFileDialog, QTabWidget, QVBoxLayout, QWidget

from frontend.labo.audio_drop import can_accept_audio_drop
from frontend.dragdrop import DropAcceptance, DropAction, describe_drop, drag_controller
from frontend.ui import IconButton, add_tab_close_button

_AUDIO_FILTER = "Audio (*.wav *.flac *.aif *.aiff *.mp3 *.ogg);;Tous (*.*)"



def _editor_path(editor):
    getter = getattr(editor, "current_path", None)
    return getter() if callable(getter) else None


def _path_key(path):
    return os.path.normcase(os.path.normpath(os.path.abspath(path))) if path else ""


def _same_path(left, right):
    return bool(left and right and _path_key(left) == _path_key(right))


def _file_stamp(path):
    if not path:
        return None
    try:
        stat = os.stat(path)
        return [stat.st_size, stat.st_mtime_ns]
    except (OSError, TypeError, ValueError):
        return None


def _finite(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _valid_markers(values, duration):
    if not isinstance(values, (list, tuple, set)):
        return []
    converted = (_finite(value) for value in list(values)[:8192])
    return sorted({value for value in converted if value is not None and 0 <= value <= duration})


def _valid_pair(values, duration):
    if not isinstance(values, (list, tuple)) or len(values) != 2:
        return []
    start, end = (_finite(value) for value in values)
    if start is None or end is None or end <= start:
        return []
    start, end = max(0.0, start), min(duration, end)
    return [start, end] if end > start else []


class WaveformModule(QWidget):
    """Conteneur a onglets : un onglet Waveform par fichier ouvert."""

    artifactCreated = Signal(object)
    separationRequested = Signal(list)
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
        self.setObjectName("WaveformModule")
        self.setAcceptDrops(True)
        self._drop_target_id = f"waveform:{id(self)}"
        drag_controller().register_target(
            self._drop_target_id, self,
            lambda payload: DropAcceptance.accept(
                DropAction.OPEN, describe_drop(DropAction.OPEN, payload)
            ),
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._tabs = QTabWidget()
        self._tabs.setObjectName("WaveformTabs")
        # Croix custom (IconButton) au lieu du bouton de fermeture par defaut.
        self._tabs.setTabsClosable(False)
        self._tabs.setMovable(True)
        self._tabs.setDocumentMode(True)
        self._tabs.currentChanged.connect(self._on_active_tab_changed)

        self._add_btn = IconButton("plus", tooltip="Ouvrir un fichier", size="s")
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

    # -- Ouverture / onglets ------------------------------------------------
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
        # Dans le module, un drop ne doit PAS ecraser l'onglet courant : on
        # desactive le drop-remplace de l'editeur ; les drops remontent au
        # module (nouvel onglet).
        disable_replace = getattr(editor, "set_drop_replace_enabled", None)
        if callable(disable_replace):
            disable_replace(False)
        _connect = getattr(editor, "artifactCreated", None)
        if _connect is not None:
            editor.artifactCreated.connect(self.artifactCreated.emit)
        _sep = getattr(editor, "separationRequested", None)
        if _sep is not None:
            editor.separationRequested.connect(self.separationRequested.emit)
        stamp = _file_stamp(normalized)
        ok = bool(editor.open_file(normalized))
        if not ok and self._keep_documents:
            self._cleanup_editor(editor)
            editor.deleteLater()
            return False
        if self._keep_documents:
            self._document_stamps[id(editor)] = stamp
            self._restore_document(editor, self._document_states.get(_path_key(normalized)))
        self._add_editor_tab(editor, normalized)
        return ok

    def _add_editor_tab(self, editor, normalized):
        index = self._tabs.addTab(editor, Path(normalized).stem)
        self._tabs.setTabToolTip(index, normalized)
        add_tab_close_button(self._tabs, index, lambda: self._close_editor(editor))
        self._tabs.setCurrentIndex(index)

    def _close_editor(self, editor) -> None:
        index = self._tabs.indexOf(editor)
        if index >= 0:
            self._close_tab(index)

    def current_path(self) -> str | None:
        editor = self._tabs.currentWidget()
        getter = getattr(editor, "current_path", None) if editor is not None else None
        return getter() if callable(getter) else None

    # -- Glisser-deposer (Reserve / fichiers externes) ----------------------
    def dragEnterEvent(self, event):  # noqa: N802
        if can_accept_audio_drop(
            event.mimeData(),
            sample_path_lookup=self._path_for_sample_id,
            artifact_path_lookup=self._path_for_artifact_id,
        ):
            drag_controller().enter_target(self._drop_target_id, event.mimeData())
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):  # noqa: N802
        drag_controller().leave_target(self._drop_target_id)
        event.accept()

    def dragMoveEvent(self, event):  # noqa: N802
        if can_accept_audio_drop(
            event.mimeData(),
            sample_path_lookup=self._path_for_sample_id,
            artifact_path_lookup=self._path_for_artifact_id,
        ):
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

    def _paths_from_mime(self, mime) -> list[str]:
        from frontend.labo.audio_drop import resolve_audio_drop_paths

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
            (s for s in samples if int(getattr(s, "id", -1)) == int(sample_id)), None
        )
        path = getattr(sample, "path", "") if sample is not None else ""
        return str(path or "") or None

    def _path_for_artifact_id(self, artifact_id: str) -> str | None:
        store = getattr(self.app_context, "lab_artifact_store", None)
        resolver = getattr(store, "resolve_path", None)
        if callable(resolver):
            return resolver(artifact_id)
        return None

    def _index_for_path(self, normalized: str) -> int | None:
        for i in range(self._tabs.count()):
            editor = self._tabs.widget(i)
            getter = getattr(editor, "current_path", None)
            if callable(getter) and _same_path(getter(), normalized):
                return i
        return None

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
            # Close can unload clean audio, never unsaved edits or undo/redo.
            wave = getattr(editor, "_waveform_widget", None)
            history = getattr(getattr(wave, "history", None), "_commands", None)
            if state is not None and history == []:
                self._cleanup_editor(editor)
                self._document_stamps.pop(id(editor), None)
                editor.deleteLater()
            else:
                editor.hide()
                self._closed_editors.append(editor)
        else:
            self._tabs.removeTab(index)
            self._cleanup_editor(editor)
            editor.deleteLater()

    @staticmethod
    def _cleanup_editor(editor) -> None:
        # Arrete la lecture avant destruction (evite le crash du callback
        # sounddevice sur un widget deja detruit).
        cleanup = getattr(editor, "cleanup", None)
        if callable(cleanup):
            try:
                cleanup()
            except Exception:
                pass

    def cleanup(self) -> None:
        """Arrete la lecture de tous les onglets (avant destruction du module)."""
        for editor in self._all_editors():
            self._cleanup_editor(editor)
        for editor in self._closed_editors:
            editor.deleteLater()
        self._closed_editors.clear()
        self._document_stamps.clear()

    def _all_editors(self):
        return [self._tabs.widget(i) for i in range(self._tabs.count())] + list(self._closed_editors)

    def suspend(self) -> None:
        """Stop previews, not documents, on module/tab hide."""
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
        wave = getattr(editor, "_waveform_widget", None)
        stop = getattr(wave, "stop_audio", None)
        if callable(stop):
            stop()

    def _capture_document(self, editor):
        path = _editor_path(editor)
        wave = getattr(editor, "_waveform_widget", None)
        stamp = _file_stamp(path)
        # A changed source or an unsaved cut changes the timeline; never apply
        # its annotations to a different file on restart. The live editor is
        # retained, including undo/redo, for this application session.
        if not path or not stamp or stamp != self._document_stamps.get(id(editor)):
            return None
        if wave is None or getattr(wave, "waveform_data", None) is None:
            return None
        duration = _finite(getattr(wave, "duration", 0))
        if not duration or duration <= 0:
            return None
        history = getattr(wave, "history", None)
        commands = getattr(history, "_commands", [])
        index = getattr(history, "_index", -1)
        if any(command.get("action") in ("cut", "loudness") for command in commands[:index + 1]):
            return None
        markers = _valid_markers(getattr(wave, "markers", []), duration)
        region = getattr(wave, "region", None)
        selection = _valid_pair(region.getRegion() if region is not None else [], duration)
        view = _valid_pair(wave.plot.getViewBox().viewRange()[0], duration)
        cursor = _finite(getattr(wave, "play_start", 0))
        return {"path": path, "stamp": stamp, "duration": duration,
                "markers": markers, "selection": selection,
                "cursor": cursor if cursor is not None and 0 <= cursor <= duration else 0,
                "view": view, "loop": bool(getattr(wave, "loop_enabled", False))}

    def _restore_document(self, editor, state):
        if not isinstance(state, dict) or state.get("stamp") != _file_stamp(_editor_path(editor)):
            return
        wave = getattr(editor, "_waveform_widget", None)
        if wave is None:
            return

        def apply(*_args):
            if getattr(editor, "_waveform_widget", None) is not wave:
                return
            duration = _finite(getattr(wave, "duration", 0))
            saved_duration = _finite(state.get("duration"))
            if not duration or saved_duration is None or abs(duration - saved_duration) > 0.0001:
                return
            if _file_stamp(_editor_path(editor)) != state.get("stamp"):
                return
            # Restore using native MarkerManager, region controller and graph.
            original_record_history = wave._record_history
            wave._record_history = False
            try:
                with wave.marker_manager.batch_updates():
                    for marker in list(wave.markers):
                        wave.marker_manager.remove_marker(marker)
                    for marker in _valid_markers(state.get("markers", []), duration):
                        wave.marker_manager.add_marker(marker)
            finally:
                wave._record_history = original_record_history
            pair = _valid_pair(state.get("selection"), duration)
            if pair:
                import pyqtgraph as pg
                region = wave.region_controller.region_cls(
                    pair, brush=pg.mkBrush(255,255,255,40), pen=pg.mkPen("c", width=1)
                )
                region.setBounds([0, duration])
                region._parent = wave
                if wave.region is not None:
                    wave.plot.removeItem(wave.region)
                if wave.play_start_cursor is not None:
                    wave.plot.removeItem(wave.play_start_cursor)
                    wave.play_start_cursor = None
                wave.region = region
                region.sigRegionChanged.connect(wave.on_region_changed)
                region.sigRegionChangeFinished.connect(wave.on_region_changed)
                wave.plot.addItem(region)
                wave.on_region_changed()
                wave.read_head.setPos(pair[0])
            else:
                cursor = _finite(state.get("cursor"))
                if cursor is not None and 0 <= cursor <= duration:
                    wave._set_play_start_cursor(cursor)
            view = _valid_pair(state.get("view"), duration)
            if view:
                wave.plot.setXRange(*view, padding=0)
            wave.loop_button.setChecked(bool(state.get("loop", False)))

        if getattr(wave, "waveform_data", None) is not None:
            apply()
        else:
            # The native loader starts inside open_file(), before we can
            # subscribe. Small cached files may finish immediately; a queued
            # finished connection alone can miss the event entirely. Poll
            # readiness on the GUI thread with a timer owned by the editor,
            # never accessing the worker object after its deleteLater.
            timer = QTimer(editor)
            timer.setInterval(10)
            remaining_ticks = 3000

            def check_ready():
                nonlocal remaining_ticks
                remaining_ticks -= 1
                if getattr(editor, "_waveform_widget", None) is not wave or remaining_ticks <= 0:
                    timer.stop()
                    timer.deleteLater()
                elif getattr(wave, "waveform_data", None) is not None:
                    timer.stop()
                    timer.deleteLater()
                    apply()

            timer.timeout.connect(check_ready)
            timer.start()

    def _open_file_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Ouvrir des fichiers audio", "", _AUDIO_FILTER
        )
        for path in paths or []:
            self.open_file(path)

    def _default_editor(self) -> QWidget:
        from frontend.labo.waveform_tool import WaveformToolWidget

        return WaveformToolWidget(self.app_context)

    # -- Session ------------------------------------------------------------
    def save_state(self) -> dict:
        files: list[str] = []
        for i in range(self._tabs.count()):
            editor = self._tabs.widget(i)
            getter = getattr(editor, "current_path", None)
            path = getter() if callable(getter) else None
            if path:
                files.append(path)
        state = {"files": files, "active": self._tabs.currentIndex()}
        if self._keep_documents:
            documents = dict(self._document_states)
            for editor in self._all_editors():
                snapshot = self._capture_document(editor)
                if snapshot is not None:
                    documents[_path_key(snapshot["path"])] = snapshot
            state["documents"] = list(documents.values())
        return state

    def restore_state(self, state: dict) -> None:
        if self._keep_documents:
            for document in (state or {}).get("documents", []):
                if not isinstance(document, dict):
                    continue
                path = document.get("path")
                if isinstance(path, str) and _file_stamp(path) is not None and document.get("stamp") == _file_stamp(path):
                    self._document_states[_path_key(path)] = document
        for path in (state or {}).get("files", []):
            self.open_file(path)
        active = int((state or {}).get("active", 0) or 0)
        if 0 <= active < self._tabs.count():
            self._tabs.setCurrentIndex(active)
