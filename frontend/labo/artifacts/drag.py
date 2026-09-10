from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QMimeData, QUrl

from frontend.dragdrop import (
    AudioSelection, DragItem, DragKind, DragPayload, DragProvenance,
    MaterialOperation, MaterialStatus, attach_payload,
)
from frontend.labo.artifact_store import ARTIFACT_MIME
from frontend.labo.lab_artifact import LabArtifact, artifact_file_path


@dataclass(frozen=True, slots=True)
class ArtifactDragData:
    mime: QMimeData
    payload: DragPayload
    path: str


class ArtifactDragBuilder:
    """Construit les contrats DnD sans muter store, fiche ou filesystem."""

    def build(self, artifact: LabArtifact) -> ArtifactDragData | None:
        path = artifact_file_path(artifact)
        if not path or not os.path.isfile(path):
            return None
        selection = None
        if artifact.start_time is not None and artifact.end_time is not None:
            selection = AudioSelection(
                float(artifact.start_time), float(artifact.end_time),
                str(artifact.source_path or ""), artifact.sample_rate,
            )
        item_metadata: dict[str, Any] = {
            "artifact_kind": artifact.kind,
            "artifact_operation": artifact.operation,
            "artifact_origin": artifact.origin,
            "artifact_file_durability": artifact.effective_file_durability.value,
        }
        light = self._json_safe(artifact.metadata)
        if light:
            item_metadata["artifact_metadata"] = light
        payload = DragPayload(
            kind=DragKind.ARTIFACT,
            items=(DragItem(
                item_id=str(artifact.artifact_id), path=path,
                display_name=str(artifact.display_name or os.path.basename(path)),
                duration=float(artifact.duration) if artifact.duration is not None else None,
                metadata=item_metadata,
            ),),
            source_id=f"artifact:{artifact.artifact_id}",
            source_module="artifacts",
            selection=selection,
            status=MaterialStatus.ARTIFACT,
            provenance=DragProvenance(
                str(artifact.source_path or path), MaterialOperation.ARTIFACT_CREATION,
            ),
            metadata={"artifact_id": str(artifact.artifact_id)},
        )
        mime = QMimeData()
        mime.setData(ARTIFACT_MIME, str(artifact.artifact_id).encode("utf-8"))
        mime.setUrls([QUrl.fromLocalFile(path)])
        attach_payload(mime, payload)
        return ArtifactDragData(mime=mime, payload=payload, path=path)

    @classmethod
    def _json_safe(cls, value):
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, dict):
            return {str(key): safe for key, item in value.items()
                    if (safe := cls._json_safe(item)) is not None}
        if isinstance(value, (list, tuple)):
            return [safe for item in value if (safe := cls._json_safe(item)) is not None]
        return None
