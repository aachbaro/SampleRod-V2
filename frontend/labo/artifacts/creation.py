from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable

from backend.services.audio_metadata import get_audio_duration
from backend.services.material_naming import human_material_base, material_display_name
from frontend.dragdrop import DragKind, DragPayload
from frontend.labo.lab_artifact import (
    ArtifactFileDurability, LabArtifact, LabArtifactKind, artifact_file_path,
)


@dataclass(slots=True)
class ArtifactCreationRequest:
    kind: LabArtifactKind
    display_name: str
    source_path: str
    temp_path: str | None = None
    artifact_id: str = ""
    start_time: float | None = None
    end_time: float | None = None
    duration: float = 0.0
    persisted: bool = False
    origin: str = ""
    operation: str = ""
    sample_rate: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    file_durability: ArtifactFileDurability | None = None


@dataclass(frozen=True, slots=True)
class ArtifactCreationResult:
    artifacts: tuple[LabArtifact, ...]
    created_ids: tuple[str, ...] = ()
    reused_ids: tuple[str, ...] = ()

    @property
    def artifact(self) -> LabArtifact | None:
        return self.artifacts[0] if self.artifacts else None


class ArtifactCreationService:
    """Construit les fiches et laisse le store central les enregistrer."""

    def __init__(self, store=None):
        self.store = store

    def create(self, request: ArtifactCreationRequest) -> ArtifactCreationResult:
        source_path = self._normalize_path(request.source_path)
        temp_path = self._normalize_path(request.temp_path) or None
        metadata = dict(request.metadata or {})
        durability = request.file_durability or (
            ArtifactFileDurability.TEMPORARY if temp_path
            else ArtifactFileDurability.DURABLE
        )
        artifact = LabArtifact(
            artifact_id=request.artifact_id or uuid.uuid4().hex,
            kind=request.kind,
            display_name=str(request.display_name or "").strip() or human_material_base(temp_path or source_path),
            source_path=source_path,
            temp_path=temp_path,
            start_time=request.start_time,
            end_time=request.end_time,
            duration=float(request.duration or self._duration(temp_path or source_path)),
            persisted=bool(request.persisted),
            origin=str(request.origin or ""),
            operation=str(request.operation or ""),
            sample_rate=request.sample_rate,
            metadata=metadata,
            file_durability=ArtifactFileDurability(durability),
        )
        if self.store is not None:
            self.store.upsert(artifact)
        return ArtifactCreationResult((artifact,), (artifact.artifact_id,), ())

    def from_legacy_paths(
        self, paths: Iterable[str], *, origin: str = "manual_drop",
    ) -> ArtifactCreationResult:
        artifacts: list[LabArtifact] = []
        created: list[str] = []
        reused: list[str] = []
        for raw_path in paths:
            path = self._normalize_path(raw_path)
            if not path or not os.path.isfile(path):
                continue
            existing = self._find_by_path(path)
            if existing is not None:
                artifacts.append(existing); reused.append(existing.artifact_id)
                if self.store is not None:
                    self.store.upsert(existing)
                continue
            display_name = self._import_display_name(path)
            result = self.create(ArtifactCreationRequest(
                kind="current_file", display_name=display_name, source_path=path,
                duration=self._duration(path), persisted=True, origin=origin,
                operation="manual_drop", file_durability=ArtifactFileDurability.DURABLE,
            ))
            artifacts.extend(result.artifacts); created.extend(result.created_ids)
        return ArtifactCreationResult(tuple(artifacts), tuple(created), tuple(reused))

    def from_drag_payload(
        self, payload: DragPayload, *, resolved_paths: Iterable[str] = (),
        origin: str = "artifact_tray_drop",
    ) -> ArtifactCreationResult:
        paths = [self._normalize_path(path) for path in resolved_paths if path]
        artifacts: list[LabArtifact] = []
        created: list[str] = []
        reused: list[str] = []
        for index, item in enumerate(payload.items):
            path = self._normalize_path(item.path)
            if (not path or not os.path.isfile(path)) and index < len(paths):
                path = paths[index]
            if not path or not os.path.isfile(path):
                continue
            existing = self._find_by_path(path)
            if existing is not None:
                artifacts.append(existing); reused.append(existing.artifact_id)
                if self.store is not None: self.store.upsert(existing)
                continue
            kind = self._kind_from_payload(payload, item.metadata)
            selection = payload.selection
            source_path = (
                payload.provenance.source_path if payload.provenance and payload.provenance.source_path
                else selection.source_path if selection and selection.source_path
                else path
            )
            operation = str(item.metadata.get("artifact_operation") or "") or (
                payload.provenance.operation.value
                if payload.provenance and payload.provenance.operation else "manual_drop"
            )
            metadata = dict(item.metadata or {})
            metadata.setdefault("previous_status", payload.status.value if payload.status else "")
            metadata.setdefault("previous_kind", kind if payload.kind is DragKind.ARTIFACT else payload.kind.value)
            if payload.metadata:
                metadata.setdefault("drag_payload", dict(payload.metadata))
            durability_raw = str(item.metadata.get("artifact_file_durability") or "")
            if durability_raw in {item.value for item in ArtifactFileDurability}:
                durability = ArtifactFileDurability(durability_raw)
            else:
                durability = (
                    ArtifactFileDurability.TEMPORARY
                    if kind != "current_file" else ArtifactFileDurability.DURABLE
                )
            result = self.create(ArtifactCreationRequest(
                kind=kind,
                display_name=item.display_name or material_display_name(path, kind=payload.kind.value),
                source_path=source_path,
                temp_path=path if durability is ArtifactFileDurability.TEMPORARY else None,
                start_time=selection.start_seconds if selection else None,
                end_time=selection.end_seconds if selection else None,
                duration=float(item.duration or (selection.duration if selection else 0.0)),
                persisted=kind == "current_file",
                origin=origin,
                operation=operation,
                sample_rate=selection.sample_rate if selection else None,
                metadata=metadata,
                file_durability=durability,
            ))
            artifacts.extend(result.artifacts); created.extend(result.created_ids)
        return ArtifactCreationResult(tuple(artifacts), tuple(created), tuple(reused))

    def _find_by_path(self, path: str) -> LabArtifact | None:
        if self.store is None:
            return None
        target = os.path.normcase(os.path.normpath(path))
        return next((a for a in self.store.all_artifacts()
                     if os.path.normcase(os.path.normpath(artifact_file_path(a))) == target), None)

    def _import_display_name(self, path: str) -> str:
        importer = getattr(self.store, "_import_display_name", None)
        return importer(path) if callable(importer) else human_material_base(path)

    @staticmethod
    def _kind_from_payload(payload: DragPayload, metadata: dict[str, Any]) -> LabArtifactKind:
        known = str(metadata.get("artifact_kind") or metadata.get("previous_kind") or "")
        if known in {"slice", "current_file", "stem", "break_preview", "break_pattern"}:
            return known  # type: ignore[return-value]
        if payload.kind is DragKind.AUDIO_SELECTION:
            return "slice"
        if payload.kind is DragKind.STEM:
            return "stem"
        return "current_file"

    @staticmethod
    def _normalize_path(path: str | None) -> str:
        return os.path.normpath(os.path.abspath(str(path))) if path else ""

    @staticmethod
    def _duration(path: str) -> float:
        if not path or not os.path.isfile(path): return 0.0
        try: return float(get_audio_duration(path))
        except Exception: return 0.0
