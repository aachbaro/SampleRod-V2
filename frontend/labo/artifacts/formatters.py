from __future__ import annotations

import os
from typing import Any

from frontend.labo.lab_artifact import (
    ArtifactFileDurability,
    LabArtifact,
    artifact_file_path,
)


_KIND_LABELS = {
    "slice": "Sélection",
    "current_file": "Fichier",
    "stem": "Stem",
    "break_preview": "Break quantifié",
    "break_pattern": "Pattern",
}


def format_artifact_kind(kind: str) -> str:
    """Nom humain d'un kind, sans modifier sa valeur technique."""
    value = str(kind or "")
    return _KIND_LABELS.get(value, value.replace("_", " ").strip().capitalize() or "Artefact")


def format_artifact_duration(duration: float | int | None) -> str:
    seconds = max(0.0, float(duration or 0.0))
    if seconds <= 0:
        return ""
    if seconds >= 60:
        total_seconds = int(round(seconds))
        minutes = total_seconds // 60
        remainder = total_seconds % 60
        return f"{minutes}:{remainder:02d}"
    return f"{seconds:.1f} s"


def _number(metadata: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        try:
            value = float(metadata.get(key))
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return None


def format_artifact_detail(artifact: LabArtifact) -> str:
    metadata = artifact.metadata or {}
    if artifact.kind == "stem":
        return str(metadata.get("stem_name") or metadata.get("stem") or "").strip()
    if artifact.kind == "slice" and artifact.start_time is not None and artifact.end_time is not None:
        return f"{artifact.start_time:.2f}–{artifact.end_time:.2f} s"
    if artifact.kind in {"break_preview", "break_pattern"}:
        bpm = _number(metadata, "target_bpm", "bpm", "source_bpm")
        if artifact.kind == "break_pattern":
            try:
                bars = int(metadata.get("bars") or 0)
            except (TypeError, ValueError):
                bars = 0
            if bars > 0:
                return f"{bars} mesure{'s' if bars != 1 else ''}"
        if bpm is not None:
            return f"{bpm:g} BPM"
    return ""


def format_artifact_secondary_line(
    artifact: LabArtifact, *, include_detail: bool = True, include_duration: bool = True,
) -> str:
    parts = [format_artifact_kind(artifact.kind)]
    detail = format_artifact_detail(artifact) if include_detail else ""
    duration = format_artifact_duration(artifact.duration) if include_duration else ""
    for value in (detail, duration):
        if value and value not in parts:
            parts.append(value)
    return " · ".join(parts)


def format_artifact_tooltip(artifact: LabArtifact) -> str:
    """Détails connus seulement, lisibles et sans dump de metadata."""
    metadata = artifact.metadata or {}
    path = artifact_file_path(artifact)
    source = str(artifact.source_path or "")
    saved = str(metadata.get("saved_path") or "")
    durability = (
        "Fichier temporaire"
        if artifact.effective_file_durability is ArtifactFileDurability.TEMPORARY
        else "Fichier durable"
    )
    lines = [
        artifact.display_name,
        f"Type : {format_artifact_kind(artifact.kind)}",
        "Matière : ARTEFACT",
    ]
    duration = format_artifact_duration(artifact.duration)
    detail = format_artifact_detail(artifact)
    if duration:
        lines.append(f"Durée : {duration}")
    if source:
        lines.append(f"Source : {os.path.basename(source) or source}")
    if artifact.operation:
        lines.append(f"Opération : {artifact.operation}")
    if artifact.origin:
        lines.append(f"Origine : {artifact.origin}")
    if detail:
        lines.append(f"Détail : {detail}")
    if path:
        lines.append(f"Chemin actif : {path}")
    lines.append(f"Durabilité : {durability}")
    if saved:
        lines.append(f"Copie sauvegardée : {saved}")
    return "\n".join(lines)


# API Phase B conservée pour les consommateurs historiques. Ces fonctions
# restent techniques ; la carte Phase F utilise les formateurs humains ci-dessus.
def kind_label(kind: str) -> str:
    return format_artifact_kind(kind)


def duration_label(duration: float | int | None) -> str:
    return format_artifact_duration(duration)


def status_label(artifact: LabArtifact) -> str:
    return (
        "Fichier temporaire"
        if artifact.effective_file_durability is ArtifactFileDurability.TEMPORARY
        else "Fichier durable"
    )
