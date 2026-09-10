from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from frontend.labo.lab_artifact import (
    ArtifactFileDurability, LabArtifact, artifact_file_path, build_artifact_filename,
)
from .preview import ensure_artifact_preview


class ArtifactMutationStatus(StrEnum):
    SUCCESS = "success"
    NOOP = "noop"
    NOT_FOUND = "not_found"
    INVALID = "invalid"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ArtifactMutationResult:
    status: ArtifactMutationStatus
    artifact: LabArtifact | None = None
    old_path: str | None = None
    new_path: str | None = None
    removed_path: str | None = None
    copied_path: str | None = None
    moved_path: str | None = None
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status in {ArtifactMutationStatus.SUCCESS, ArtifactMutationStatus.NOOP}


class ArtifactMutationService:
    """Mutations métier Artefacts, sans dialogue ni décision de widget."""

    _OWNED_ORIGINS = {
        "waveform_selection", "waveform_current_file", "stem_mixer",
        "break_quantize_preview", "break_generator",
    }

    def __init__(self, app_context, store):
        self.app_context = app_context
        self.store = store
        self.preview = ensure_artifact_preview(app_context)

    def rename_display(self, artifact_id: str, new_name: str) -> ArtifactMutationResult:
        artifact = self.store.artifact(artifact_id)
        if artifact is None:
            return ArtifactMutationResult(ArtifactMutationStatus.NOT_FOUND, message="Artefact introuvable.")
        name = str(new_name or "").strip()
        if not name:
            return ArtifactMutationResult(ArtifactMutationStatus.INVALID, artifact=artifact,
                                          message="Le nom ne peut pas être vide.")
        if name == artifact.display_name:
            return ArtifactMutationResult(ArtifactMutationStatus.NOOP, artifact=artifact)
        old_path = artifact_file_path(artifact) or None
        self.preview.interrupt_for_mutation(artifact)
        artifact.display_name = name
        self.store.upsert(artifact)
        return ArtifactMutationResult(
            ArtifactMutationStatus.SUCCESS, artifact=artifact,
            old_path=old_path, new_path=old_path,
        )

    def remove_from_tray(
        self, artifact_id: str, cleanup_owned_temp: bool = True,
    ) -> ArtifactMutationResult:
        artifact = self.store.artifact(artifact_id)
        if artifact is None:
            return ArtifactMutationResult(ArtifactMutationStatus.NOT_FOUND, message="Artefact introuvable.")
        active_path = artifact_file_path(artifact) or None
        cleanup_path = self._owned_temp_cleanup_path(artifact) if cleanup_owned_temp else None
        self.preview.interrupt_for_mutation(artifact)
        if cleanup_path and os.path.exists(cleanup_path):
            try:
                Path(cleanup_path).unlink()
            except OSError as exc:
                return ArtifactMutationResult(
                    ArtifactMutationStatus.FAILED, artifact=artifact,
                    old_path=active_path, message=str(exc),
                )
        removed = self.store._remove_record(artifact_id)
        if removed is None:
            return ArtifactMutationResult(ArtifactMutationStatus.NOT_FOUND, message="Artefact introuvable.")
        return ArtifactMutationResult(
            ArtifactMutationStatus.SUCCESS, artifact=removed,
            old_path=active_path,
            removed_path=cleanup_path if cleanup_path and not os.path.exists(cleanup_path) else None,
        )

    def save_as(self, artifact_id: str, target_dir: str) -> ArtifactMutationResult:
        artifact = self.store.artifact(artifact_id)
        if artifact is None:
            return ArtifactMutationResult(ArtifactMutationStatus.NOT_FOUND, message="Artefact introuvable.")
        source_path = artifact_file_path(artifact)
        if not source_path or not os.path.isfile(source_path):
            return ArtifactMutationResult(ArtifactMutationStatus.FAILED, artifact=artifact,
                                          old_path=source_path or None,
                                          message="Le fichier actif est introuvable.")
        self.preview.interrupt_for_mutation(artifact)
        target_dir = os.path.normpath(os.path.abspath(str(target_dir or ""))) if target_dir else ""
        if not target_dir or not os.path.isdir(target_dir):
            return ArtifactMutationResult(ArtifactMutationStatus.INVALID, artifact=artifact,
                                          old_path=source_path,
                                          message="Le dossier cible est invalide.")
        target_path = self.store._unique_target_path(
            target_dir, build_artifact_filename(artifact),
        )
        try:
            shutil.copy2(source_path, target_path)
        except OSError as exc:
            return ArtifactMutationResult(ArtifactMutationStatus.FAILED, artifact=artifact,
                                          old_path=source_path, new_path=target_path,
                                          message=str(exc))
        try:
            self.app_context.sample_store.add(target_path)
        except Exception as exc:
            try:
                Path(target_path).unlink()
            except OSError:
                pass
            return ArtifactMutationResult(ArtifactMutationStatus.FAILED, artifact=artifact,
                                          old_path=source_path, new_path=target_path,
                                          message=f"Indexation impossible : {exc}")
        artifact.persisted = True
        artifact.metadata["saved_path"] = target_path
        self.store.upsert(artifact)
        try:
            self.store._settings.setValue("labo_last_artifact_dir", target_dir)
        except Exception:
            pass
        return ArtifactMutationResult(
            ArtifactMutationStatus.SUCCESS, artifact=artifact,
            old_path=source_path, new_path=target_path, copied_path=target_path,
        )

    def prepare_move_to_bin(self, artifact_id: str) -> ArtifactMutationResult:
        """Valide le move explicite et libère le fichier avant l'action cible."""
        artifact = self.store.artifact(artifact_id)
        if artifact is None:
            return ArtifactMutationResult(ArtifactMutationStatus.NOT_FOUND,
                                          message="Artefact introuvable.")
        old_path = artifact_file_path(artifact)
        if not old_path or not os.path.isfile(old_path):
            return ArtifactMutationResult(ArtifactMutationStatus.FAILED, artifact=artifact,
                                          old_path=old_path or None,
                                          message="Le fichier actif est introuvable.")
        self.preview.interrupt_for_mutation(artifact)
        return ArtifactMutationResult(ArtifactMutationStatus.SUCCESS, artifact=artifact,
                                      old_path=old_path)

    def complete_move_to_bin(
        self, artifact_id: str, old_path: str, new_path: str,
    ) -> ArtifactMutationResult:
        """Finalise un MOVE_TO_BIN déjà réussi, sans aucun second unlink."""
        artifact = self.store.artifact(artifact_id)
        if artifact is None:
            return ArtifactMutationResult(ArtifactMutationStatus.NOT_FOUND,
                                          old_path=old_path or None, new_path=new_path or None,
                                          message="Artefact introuvable.")
        old_path = os.path.normpath(os.path.abspath(str(old_path or ""))) if old_path else ""
        new_path = os.path.normpath(os.path.abspath(str(new_path or ""))) if new_path else ""
        if not old_path or not new_path or not os.path.isfile(new_path):
            return ArtifactMutationResult(ArtifactMutationStatus.FAILED, artifact=artifact,
                                          old_path=old_path or None, new_path=new_path or None,
                                          message="Le déplacement vers le Bin n'est pas confirmé.")
        self.preview.interrupt_for_mutation(artifact)
        old_key = self._normalize(old_path)
        if self._normalize(artifact.temp_path) == old_key:
            artifact.temp_path = new_path
        if self._normalize(artifact.source_path) == old_key:
            artifact.source_path = new_path
        saved = str(artifact.metadata.get("saved_path", "") or "")
        if self._normalize(saved) == old_key:
            artifact.metadata["saved_path"] = new_path
        artifact.metadata["moved_to_bin"] = True
        artifact.metadata["moved_path"] = new_path
        artifact.metadata["move_previous_path"] = old_path
        self.store.artifactFileRenamed.emit(artifact.artifact_id, old_path, new_path)
        removed = self.store._remove_record(artifact_id)
        return ArtifactMutationResult(
            ArtifactMutationStatus.SUCCESS, artifact=removed,
            old_path=old_path, new_path=new_path, moved_path=new_path,
        )

    def _owned_temp_cleanup_path(self, artifact: LabArtifact) -> str | None:
        # Une inférence historique n'est jamais une permission destructive.
        try:
            durability = ArtifactFileDurability(artifact.file_durability)
        except (TypeError, ValueError):
            durability = None
        if durability is not ArtifactFileDurability.TEMPORARY:
            return None
        temp_path = self._normalize(artifact.temp_path)
        active_path = self._normalize(artifact_file_path(artifact))
        if not temp_path or temp_path != active_path:
            return None
        source_path = self._normalize(artifact.source_path)
        saved_path = self._normalize(str(artifact.metadata.get("saved_path", "") or ""))
        if temp_path in {source_path, saved_path}:
            return None
        if artifact.metadata.get("moved_path") or artifact.metadata.get("moved_to_bin"):
            return None
        if not self._is_samplerod_owned_temp(artifact, temp_path):
            return None
        return temp_path

    def _is_samplerod_owned_temp(self, artifact: LabArtifact, path: str) -> bool:
        temp_root = self._normalize(tempfile.gettempdir())
        try:
            if os.path.commonpath([temp_root, path]) != temp_root:
                return False
        except ValueError:
            return False
        samplerod_root = self._normalize(os.path.join(tempfile.gettempdir(), "SampleRod"))
        try:
            if os.path.commonpath([samplerod_root, path]) == samplerod_root:
                return True
        except ValueError:
            pass
        return (
            os.path.basename(path).lower().startswith("samplerod_")
            and artifact.origin in self._OWNED_ORIGINS
        )

    @staticmethod
    def _normalize(path: str | None) -> str:
        return os.path.normcase(os.path.normpath(os.path.abspath(path))) if path else ""


def ensure_artifact_mutations(app_context, store=None) -> ArtifactMutationService:
    service = getattr(app_context, "artifact_mutations", None)
    if isinstance(service, ArtifactMutationService):
        return service
    if store is None:
        store = getattr(app_context, "lab_artifact_store", None)
    if store is None:
        raise RuntimeError("LabArtifactStore requis pour les mutations Artefacts")
    service = ArtifactMutationService(app_context, store)
    app_context.artifact_mutations = service
    return service
