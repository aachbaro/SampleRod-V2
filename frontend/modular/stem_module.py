"""Integrated Stems document host, reusing the actual separator/mixer service.

A closed tab is not a request to cancel a separation. The base tool keeps
one session widget per source and owns all processing and file-drop routes;
this subclass changes only presentation lifetime and saved metadata.
"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Signal

from backend.services.audio_metadata import is_audio_file, normalize_audio_path
from frontend.labo.stem_separator_tool import StemSeparatorToolWidget
from frontend.labo.stem_widgets import StemTile
from frontend.ui import add_tab_close_button
from .waveform_module import _file_stamp, _path_key


class StemModule(StemSeparatorToolWidget):
    activeFileChanged = Signal(str)

    def __init__(self, app_context, parent=None):
        self._active_session = None
        self._source_stamps = {}
        self._session_models = {}
        self._running_info = {}
        self._saved_documents = {}
        self._suspended = False
        super().__init__(app_context, parent)
        self.tabs.currentChanged.connect(self._on_active_tab_changed)

    def current_path(self) -> str | None:
        session = self.tabs.currentWidget()
        return getattr(session, "source_path", None)

    def open_file(self, path: str) -> bool:
        return bool(self.enqueue_paths([path]))

    def open_files(self, paths: list[str]) -> int:
        return self.enqueue_paths(paths)

    def open_paths(self, paths: list[str]) -> int:
        return self.enqueue_paths(paths)

    def _ensure_session(self, path):
        normalized = normalize_audio_path(path)
        session = self._sessions.get(normalized)
        if session is not None:
            if self.tabs.indexOf(session) < 0:
                index = self.tabs.addTab(session, Path(normalized).stem)
                self.tabs.setTabToolTip(index, normalized)
                add_tab_close_button(self.tabs, index, lambda: self._close_session(session))
            self.tabs.setCurrentWidget(session)
            self._refresh_tabs_visibility()
            self._resume_session(session)
            return session
        self._source_stamps[normalized] = _file_stamp(normalized)
        session = super()._ensure_session(normalized)
        self._resume_session(session)
        return session

    def _close_tab(self, index: int):
        session = self.tabs.widget(index)
        if session is None:
            return
        self._pause_session(session)
        # Keep the native session and its signal subscription; queued/running
        # jobs complete into this same widget even while its tab is hidden.
        self.tabs.removeTab(index)
        session.hide()
        self._refresh_tabs_visibility()

    def enqueue_paths(self, paths: list[str]) -> int:
        # Count a reopened/focused result as an accepted drop, so native
        # DnD callers do not reject successful navigation. Never duplicate a
        # pending job; an explicit change of model permits a new separation.
        accepted = 0
        new = []
        seen = set()
        queued = set(self.service.queued_paths())
        current = self.service.current_path()
        model = self.service.model_name
        for path in paths or []:
            normalized = normalize_audio_path(path)
            if not normalized or normalized in seen or not os.path.isfile(normalized) or not is_audio_file(normalized):
                continue
            seen.add(normalized)
            session = self._sessions.get(normalized)
            if normalized == current or normalized in queued:
                self._ensure_session(normalized)
                accepted += 1
                continue
            if session is not None and self._completed_dir(session) and self._source_stamps.get(normalized) == _file_stamp(normalized) and self._session_models.get(normalized) == model:
                self._ensure_session(normalized)
                accepted += 1
                continue
            if session is None:
                saved = self._saved_documents.get(_path_key(normalized))
                if self._valid_saved(saved) and saved.get("model") == model:
                    self._restore_document(saved)
                    accepted += 1
                    continue
            new.append(normalized)
        if new:
            accepted += super().enqueue_paths(new)
        return accepted

    def _on_file_started(self, path: str) -> None:
        normalized = normalize_audio_path(path)
        self._running_info[normalized] = (_file_stamp(normalized), self.service.model_name)
        super()._on_file_started(path)

    def _on_file_finished(self, source_path: str, stem_dir: str) -> None:
        super()._on_file_finished(source_path, stem_dir)
        normalized = normalize_audio_path(source_path)
        info = self._running_info.pop(normalized, None)
        if info is not None:
            self._source_stamps[normalized], self._session_models[normalized] = info
        session = self._sessions.get(normalized)
        if session is not None and (session is not self.tabs.currentWidget() or self._suspended):
            self._pause_session(session)

    def _on_file_failed(self, source_path, message):
        self._running_info.pop(normalize_audio_path(source_path), None)
        super()._on_file_failed(source_path, message)

    def _on_active_tab_changed(self, *_args):
        session = self.tabs.currentWidget()
        if self._active_session is not None and self._active_session is not session:
            self._pause_session(self._active_session)
        self._active_session = session
        if session is not None:
            self._resume_session(session)
        self.activeFileChanged.emit(self.current_path() or "")

    def _pause_session(self, session):
        # The player is global. Only stop audio started by this session,
        # not a simultaneous preview in Reserve/Break/other tools.
        timer = getattr(session, "_sync_timer", None)
        if timer is not None:
            timer.stop()
        player = self.app_context.audio_player
        current = getattr(player, "current_sample_path", None)
        if current:
            for tile in session.findChildren(StemTile):
                if _path_key(tile.path) == _path_key(current) and getattr(player, "current_sample_id", None) == session._sid(tile.path):
                    player.clear_audio()
                    break

    def _resume_session(self, session):
        timer = getattr(session, "_sync_timer", None)
        if timer is not None:
            if not self._suspended and session is self.tabs.currentWidget():
                timer.start()
            else:
                timer.stop()

    def suspend(self):
        self._suspended = True
        for session in self._sessions.values():
            self._pause_session(session)

    def resume(self):
        self._suspended = False
        session = self.tabs.currentWidget()
        if session is not None:
            self._resume_session(session)

    def showEvent(self, event):
        super().showEvent(event)
        self.resume()

    def hideEvent(self, event):
        self.suspend()
        super().hideEvent(event)

    def cleanup(self):
        self.suspend()

    def shutdown(self):
        self.cleanup()

    @staticmethod
    def _completed_dir(session):
        raw = getattr(session, "_stem_dir", "")
        if not raw:
            return None
        directory = Path(raw)
        if not directory.is_dir():
            return None
        # Real services can produce 2 or 4 stems depending on model.
        return directory if any(file.is_file() and not file.stem.startswith("mix_") for file in directory.glob("*.wav")) else None

    def _snapshot(self, session):
        source = session.source_path
        if source in self._running_info or source in self.service.queued_paths() or source == self.service.current_path():
            return None
        stamp = _file_stamp(source)
        directory = self._completed_dir(session)
        if directory is None or stamp is None or stamp != self._source_stamps.get(source):
            return None
        # Save only paths/metadata; no audio arrays, pending queue, worker,
        # nor new processing on restore.
        result_files = {file.name: _file_stamp(str(file)) for file in directory.glob("*.wav") if file.is_file() and not file.stem.startswith("mix_")}
        mixer = session._mixer
        return {"source": source, "stamp": stamp, "stem_dir": str(directory),
                "model": self._session_models.get(source, ""),
                "result_files": result_files,
                "mix_paths": list(mixer.paths()), "mix_result": getattr(mixer, "_result", None)}

    @staticmethod
    def _valid_saved(state):
        if not isinstance(state, dict):
            return False
        source = state.get("source")
        stamp = _file_stamp(source)
        if not isinstance(source, str) or stamp is None or stamp != state.get("stamp"):
            return False
        directory = state.get("stem_dir")
        files = state.get("result_files")
        if not isinstance(directory, str) or not isinstance(files, dict) or not 1 <= len(files) <= 32:
            return False
        try:
            actual = {file.name for file in Path(directory).glob("*.wav") if file.is_file() and not file.stem.startswith("mix_")}
            # Refuse stale/foreign/replaced outputs.
            return actual == set(files) and all(
                Path(name).name == name and _file_stamp(str(Path(directory) / name)) == expected and expected is not None
                for name, expected in files.items()
            )
        except (OSError, TypeError, ValueError):
            return False

    def _restore_document(self, state):
        source = normalize_audio_path(state["source"])
        existing = self._sessions.get(source)
        if existing is not None:
            return self._ensure_session(source)
        session = self._ensure_session(source)
        self._session_models[source] = state.get("model", "")
        session.populate_stems(state["stem_dir"])
        paths = state.get("mix_paths")
        if isinstance(paths, list):
            for path in paths[:256]:
                if isinstance(path, str) and os.path.isfile(path) and is_audio_file(path):
                    session._mixer.add_path(path)
        result = state.get("mix_result")
        if isinstance(result, str) and os.path.isfile(result) and is_audio_file(result):
            session._mixer.set_result(result)
        return session

    def save_state(self):
        documents = dict(self._saved_documents)
        for session in self._sessions.values():
            snapshot = self._snapshot(session)
            if snapshot is not None:
                documents[_path_key(snapshot["source"])] = snapshot
        return {"files": [self.tabs.widget(i).source_path for i in range(self.tabs.count())],
                "active": self.current_path(), "documents": list(documents.values())}

    def restore_state(self, state):
        for document in (state or {}).get("documents", []):
            if self._valid_saved(document):
                self._saved_documents[_path_key(document["source"])] = document
        for path in (state or {}).get("files", []):
            if not isinstance(path, str):
                continue
            document = self._saved_documents.get(_path_key(path))
            if document is not None:
                self._restore_document(document)
        active = (state or {}).get("active")
        if isinstance(active, str):
            session = self._sessions.get(normalize_audio_path(active))
            if session is not None and self.tabs.indexOf(session) >= 0:
                self.tabs.setCurrentWidget(session)
