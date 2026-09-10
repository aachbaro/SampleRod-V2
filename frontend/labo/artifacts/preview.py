from __future__ import annotations

import os
import weakref
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal

from backend.services.audio_metadata import get_audio_duration
from frontend.labo.lab_artifact import LabArtifact, artifact_file_path


def _normalized_path(path: str) -> str:
    if not path:
        return ""
    return os.path.normpath(os.path.abspath(path))


@dataclass(frozen=True, slots=True)
class ArtifactPreviewKey:
    artifact_id: str
    path: str

    @classmethod
    def from_artifact(cls, artifact: LabArtifact) -> "ArtifactPreviewKey":
        return cls(str(artifact.artifact_id), _normalized_path(artifact_file_path(artifact)))

    def matches(self, artifact: LabArtifact) -> bool:
        other = ArtifactPreviewKey.from_artifact(artifact)
        return (
            self.artifact_id == other.artifact_id
            and os.path.normcase(self.path) == os.path.normcase(other.path)
        )


class ArtifactPreviewController(QObject):
    """Autorité de session de la preview Artefacts sur l'unique AudioPlayer."""

    activeArtifactChanged = Signal(object)
    positionChanged = Signal(object, int)
    playbackStateChanged = Signal(object, bool, bool)
    stopped = Signal(object)

    def __init__(self, audio_player, parent=None):
        super().__init__(parent)
        self.audio_player = audio_player
        self.active_artifact: LabArtifact | None = None
        self.active_key: ArtifactPreviewKey | None = None
        self._session_ids: dict[ArtifactPreviewKey, int] = {}
        self._next_session_id = -1_000_000
        self._renderers: dict[str, tuple[weakref.ReferenceType, list[tuple[object, object]]]] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self.sync_now)

    def play_pause(self, artifact: LabArtifact) -> bool:
        if not self._can_play(artifact):
            return False
        key = ArtifactPreviewKey.from_artifact(artifact)
        self._reconcile_global_player()
        if self.active_key is not None and not self.active_key.matches(artifact):
            self.stop()
        try:
            playing = bool(self.audio_player.toggle_play(
                self._player_id(key), key.path, self._duration(artifact),
            ))
        except Exception:
            if self.active_key == key:
                self._finish_active(clear_player=False)
            return False
        self.active_artifact = artifact
        self.active_key = key
        self.activeArtifactChanged.emit(artifact)
        self._emit_state()
        self._timer.start()
        return playing

    def seek(self, artifact: LabArtifact, milliseconds: int | float) -> bool:
        if not self._can_play(artifact):
            return False
        key = ArtifactPreviewKey.from_artifact(artifact)
        duration = self._duration(artifact)
        maximum = max(0, int(duration * 1000))
        position = max(0, min(int(milliseconds), maximum))
        self._reconcile_global_player()
        try:
            playing = bool(self.audio_player.seek_position(
                self._effective_player_id(key), key.path, duration, position,
            ))
        except Exception:
            return False
        self.active_artifact = artifact
        self.active_key = key
        self.activeArtifactChanged.emit(artifact)
        self.positionChanged.emit(artifact, position)
        self._emit_state()
        self._timer.start()
        return playing

    def stop(self, artifact: LabArtifact | None = None) -> bool:
        if artifact is not None and not self.is_active(artifact):
            return False
        if self.active_artifact is None:
            return False
        self._finish_active(clear_player=True)
        return True

    def interrupt_for_mutation(self, artifact: LabArtifact) -> bool:
        if self.is_active(artifact):
            return self.stop(artifact)
        target = ArtifactPreviewKey.from_artifact(artifact).path
        current = _normalized_path(str(getattr(self.audio_player, "current_sample_path", "") or ""))
        if target and os.path.normcase(current) == os.path.normcase(target):
            try:
                self.audio_player.clear_audio()
            except Exception:
                pass
            return True
        return False

    def is_active(self, artifact: LabArtifact) -> bool:
        return bool(artifact is not None and self.active_key and self.active_key.matches(artifact))

    def attach_renderer(
        self, owner_id: str, owner, *, active=None, position=None, state=None, stopped=None,
    ) -> None:
        owner_id = str(owner_id)
        self.detach_renderer(owner_id)
        connections: list[tuple[object, object]] = []
        for signal, callback in (
            (self.activeArtifactChanged, active),
            (self.positionChanged, position),
            (self.playbackStateChanged, state),
            (self.stopped, stopped),
        ):
            if not callable(callback):
                continue
            callback_ref = self._callback_ref(callback)

            def forward(*args, _ref=callback_ref, _owner_id=owner_id):
                target = _ref()
                if target is None:
                    self.detach_renderer(_owner_id)
                    return
                target(*args)

            signal.connect(forward)
            connections.append((signal, forward))
        self._renderers[owner_id] = (weakref.ref(owner), connections)
        try:
            owner.destroyed.connect(lambda *_args, key=owner_id: self.detach_renderer(key))
        except Exception:
            pass
        self._emit_snapshot()

    def detach_renderer(self, owner_id: str) -> None:
        registration = self._renderers.pop(str(owner_id), None)
        if registration is None:
            return
        for signal, callback in registration[1]:
            try:
                signal.disconnect(callback)
            except (RuntimeError, TypeError):
                pass

    def sync_now(self) -> None:
        if self.active_artifact is None:
            self._timer.stop()
            return
        if not self._global_player_matches_active():
            self._finish_active(clear_player=False)
            return
        try:
            position = int(self.audio_player.get_position())
        except Exception:
            position = -1
        if position < 0 or not self._global_player_matches_active():
            self._finish_active(clear_player=False)
            return
        self.positionChanged.emit(self.active_artifact, position)
        self._emit_state()

    @property
    def synchronization_timer(self) -> QTimer:
        return self._timer

    def _finish_active(self, *, clear_player: bool) -> None:
        previous = self.active_artifact
        if clear_player:
            try:
                self.audio_player.clear_audio()
            except Exception:
                pass
        self._timer.stop()
        self.active_artifact = None
        self.active_key = None
        self.activeArtifactChanged.emit(None)
        self.playbackStateChanged.emit(previous, False, False)
        self.stopped.emit(previous)

    def _reconcile_global_player(self) -> None:
        if self.active_artifact is not None and not self._global_player_matches_active():
            self._finish_active(clear_player=False)

    def _global_player_matches_active(self) -> bool:
        if self.active_key is None:
            return False
        current = _normalized_path(str(getattr(self.audio_player, "current_sample_path", "") or ""))
        return bool(
            getattr(self.audio_player, "is_playing", False)
            and os.path.normcase(current) == os.path.normcase(self.active_key.path)
        )

    def _emit_state(self) -> None:
        self.playbackStateChanged.emit(
            self.active_artifact,
            bool(getattr(self.audio_player, "is_playing", False)),
            bool(getattr(self.audio_player, "is_paused", False)),
        )

    def _emit_snapshot(self) -> None:
        self.activeArtifactChanged.emit(self.active_artifact)
        self._emit_state()

    def _player_id(self, key: ArtifactPreviewKey) -> int:
        if key not in self._session_ids:
            self._session_ids[key] = self._next_session_id
            self._next_session_id -= 1
        return self._session_ids[key]

    def _effective_player_id(self, key: ArtifactPreviewKey) -> int:
        if self.active_key == key:
            current = getattr(self.audio_player, "current_sample_id", -1)
            try:
                if int(current) != -1:
                    return int(current)
            except (TypeError, ValueError):
                pass
        return self._player_id(key)

    @staticmethod
    def _callback_ref(callback):
        try:
            return weakref.WeakMethod(callback)
        except TypeError:
            return weakref.ref(callback)

    @staticmethod
    def _can_play(artifact: LabArtifact) -> bool:
        path = artifact_file_path(artifact) if artifact is not None else ""
        return bool(path and os.path.isfile(path))

    @staticmethod
    def _duration(artifact: LabArtifact) -> float:
        duration = float(getattr(artifact, "duration", 0.0) or 0.0)
        if duration > 0:
            return duration
        try:
            return float(get_audio_duration(artifact_file_path(artifact)))
        except Exception:
            return 0.0


def ensure_artifact_preview(app_context) -> ArtifactPreviewController:
    controller = getattr(app_context, "artifact_preview", None)
    if not isinstance(controller, ArtifactPreviewController):
        controller = ArtifactPreviewController(app_context.audio_player)
        app_context.artifact_preview = controller
    return controller
