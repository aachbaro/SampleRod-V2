# -----------------------------------------------------------------------------
# ROLE DANS L'ARCHITECTURE
# - Regroupe le rendu audio exporte par le generateur de break.
# - Isole la creation de LabArtifact et les callbacks du service de rendu.
#
# LIENS CLES
# - frontend/labo/lab_artifact.py : artefact emis vers le Labo.
# -----------------------------------------------------------------------------

from __future__ import annotations

import uuid

from backend.services.drum_analysis_service import DEFAULT_PATTERN_TAIL_MODE
from frontend.labo.lab_artifact import ArtifactFileDurability
from frontend.labo.artifacts.creation import ArtifactCreationRequest, ArtifactCreationService


class BreakGeneratorExportController:
    """Gere le rendu audio final du generateur et sa conversion en artefact."""

    def __init__(self, widget):
        self.widget = widget

    def _render_pattern_artifact(self) -> None:
        if self.widget._generated_pattern is None:
            self.widget.statusChanged.emit("Genere d'abord un pattern avant le rendu.")
            return
        if self.widget._pattern_dirty:
            self.widget.statusChanged.emit("Les reglages ont change. Regenerer le pattern avant le rendu.")
            return
        if self.widget._render_busy or self.widget._analysis_result is None:
            return
        # L'artefact prime. Si le tempo souhaite differe encore du tempo
        # entendu, reprendre la mise a jour live apres l'export.
        self.widget._live_bpm_timer.stop()
        self.widget._live_bpm_pending = bool(self.widget.playback._is_live_loop() and self.widget._active_preview_signature != self.widget._current_preview_signature())
        self.widget._render_request_mode = "artifact"
        self.widget._render_requested_signature = self.widget._current_preview_signature()
        self.widget._service.render_break_pattern(
            self.widget._analysis_result,
            self.widget._generated_pattern,
            target_bpm=float(self.widget.target_bpm_spin.value()),
            gate=max(0.05, float(self.widget.gate_slider.value()) / 100.0),
            mono_choke=bool(self.widget.mono_choke_check.isChecked()),
            tail_mode=str(self.widget.tail_mode_combo.currentData() or DEFAULT_PATTERN_TAIL_MODE),
        )

    def _render_range_artifact(self, start_step: int, end_step: int) -> None:
        """Exporte UNE PLAGE de steps en artefact.

        Le rendu porte toujours sur le pattern complet (c'est ce que sait faire
        le service) ; la plage est ensuite decoupee dans le fichier rendu, avec
        exactement le meme calcul de bornes que la preview en boucle — pour que
        ce qu'on a entendu soit ce qu'on exporte.
        """
        if self.widget._generated_pattern is None:
            self.widget.statusChanged.emit("Genere d'abord un pattern avant le rendu.")
            return
        if self.widget._pattern_dirty:
            self.widget.statusChanged.emit(
                "Les reglages ont change. Regenerer le pattern avant le rendu."
            )
            return
        if self.widget._render_busy or self.widget._analysis_result is None:
            return
        self.widget._live_bpm_timer.stop()
        self.widget._live_bpm_pending = bool(self.widget.playback._is_live_loop() and self.widget._active_preview_signature != self.widget._current_preview_signature())
        self.widget._artifact_range = (int(start_step), int(end_step))
        self.widget._render_request_mode = "artifact_range"
        self.widget._render_requested_signature = self.widget._current_preview_signature()
        self.widget._service.render_break_pattern(
            self.widget._analysis_result,
            self.widget._generated_pattern,
            target_bpm=float(self.widget.target_bpm_spin.value()),
            gate=max(0.05, float(self.widget.gate_slider.value()) / 100.0),
            mono_choke=bool(self.widget.mono_choke_check.isChecked()),
            tail_mode=str(self.widget.tail_mode_combo.currentData() or DEFAULT_PATTERN_TAIL_MODE),
        )

    def _emit_range_artifact(self, payload) -> None:
        """Decoupe la plage demandee dans le rendu et l'emet en artefact."""
        step_range = self.widget._artifact_range
        self.widget._artifact_range = None
        if step_range is None:
            return
        start_step, end_step = step_range
        segment = self.widget.playback._build_segment_from_request(
            payload.temp_path,
            float(payload.duration_s or 0.0),
            {"kind": "loop_range", "start_step": start_step, "end_step": end_step},
            suffix=f"range_{start_step}_{end_step}",
            pattern=payload.pattern, target_bpm=payload.target_bpm,
        )
        if segment is None:
            self.widget.statusChanged.emit(
                f"Steps {start_step}-{end_step}: extraction impossible pour l'artefact."
            )
            return
        segment_path, segment_duration = segment
        span = (
            f"step {start_step}" if start_step == end_step else f"steps {start_step}-{end_step}"
        )
        display_name = f"{payload.display_name} [{span}]"
        artifact = ArtifactCreationService().create(ArtifactCreationRequest(
            artifact_id=uuid.uuid4().hex,
            kind="break_pattern",
            display_name=display_name,
            source_path=payload.source_path,
            temp_path=segment_path,
            duration=float(segment_duration),
            persisted=False,
            origin="break_generator",
            operation="render_break_pattern_range",
            sample_rate=int(payload.sample_rate),
            metadata={
                "target_bpm": payload.target_bpm,
                "tail_mode": payload.tail_mode,
                "gate": payload.gate,
                "mono_choke": payload.mono_choke,
                "seed": payload.seed,
                "bars": payload.bars,
                "start_step": int(start_step),
                "end_step": int(end_step),
            },
            file_durability=ArtifactFileDurability.TEMPORARY,
        )).artifact
        self.widget.artifactCreated.emit(artifact)
        self.widget.statusChanged.emit(f"Artefact genere: {display_name}")

    def _on_pattern_render_started(self, source_path: str) -> None:
        if not self.widget._matches_path(source_path) or self.widget._render_request_mode is None:
            return
        self.widget._render_busy = True
        self.widget._refresh_actions()
        self.widget.statusChanged.emit("Preparation du rendu du break...")

    def _on_pattern_rendered(self, payload) -> None:
        if not self.widget._matches_path(payload.source_path) or self.widget._render_request_mode is None:
            return
        signature = self.widget._render_requested_signature
        if (signature is None or int(getattr(payload, "seed", 0) or 0) != signature[1]
                or abs(float(payload.target_bpm) - signature[4]) > .0001
                or abs(float(payload.gate) - signature[5]) > .0001
                or bool(payload.mono_choke) != signature[6]
                or payload.tail_mode != signature[7]):
            return
        self.widget._render_requested_signature = None
        self.widget._render_busy = False
        mode = self.widget._render_request_mode
        current = signature == self.widget._current_preview_signature() and not self.widget._pattern_dirty
        if self.widget._render_request_mode == "waveform" and (self.widget._pattern_dirty or self.widget._visual_render_signature != self.widget._current_preview_signature()):
            self.widget._render_request_mode = None
            self.widget._visual_render_signature = None
            self.widget.rendered_waveform.clear("Réglages modifiés : actualisez la forme d’onde.")
            self.widget._refresh_actions()
            self.widget._resume_pending_live_bpm()
            return
        if current:
            self.widget._preview_signature = signature
            self.widget._preview_temp_path = payload.temp_path
            self.widget._preview_duration_s = float(payload.duration_s or 0.0)
        self.widget._refresh_actions()

        waveform = getattr(self.widget, "rendered_waveform", None)
        if waveform is not None and current:
            waveform.set_audio_path(payload.temp_path)
        if self.widget._render_request_mode == "waveform":
            self.widget._visual_render_signature = None
            self.widget.statusChanged.emit("Forme d’onde du break prête.")
        elif mode == "live_preview":
            if current and not self.widget._generation_busy:
                message = self.widget.playback._swap_live_preview(payload.temp_path, float(payload.duration_s or 0.0))
                if message:
                    self.widget.statusChanged.emit(message)
            elif self.widget.playback._is_live_loop():
                # Drop the obsolete intermediate render; the old clip is still
                # audible. Render only the last requested tempo/pattern next.
                self.widget._live_bpm_pending = True
            self.widget._preview_request = None
        elif mode == "preview":
            player = self.widget.app_context.audio_player
            owner = getattr(self.widget, "_preview_request_owner", None)
            current_owner = (player.current_sample_id, player.current_sample_path)
            if owner is not None and owner != current_owner and player.is_playing:
                # A different tool started playback while this preview ran.
                self.widget._preview_request = None
                self.widget._preview_request_owner = None
            elif current:
                message = self.widget._start_requested_preview(payload.temp_path, float(payload.duration_s or 0.0))
                if message:
                    self.widget.statusChanged.emit(message)
            elif self.widget._preview_request and not self.widget._pattern_dirty:
                request = dict(self.widget._preview_request)
                self.widget._render_request_mode = None
                self.widget.playback._queue_preview_request(request)
                return
        elif self.widget._render_request_mode == "preview_cancelled":
            pass  # Keep a reusable cache, never start stopped playback.
        elif self.widget._render_request_mode == "artifact_range":
            self._emit_range_artifact(payload)
        else:
            artifact = ArtifactCreationService().create(ArtifactCreationRequest(
                artifact_id=uuid.uuid4().hex,
                kind="break_pattern",
                display_name=payload.display_name,
                source_path=payload.source_path,
                temp_path=payload.temp_path,
                duration=float(payload.duration_s),
                persisted=False,
                origin="break_generator",
                operation="render_break_pattern",
                sample_rate=int(payload.sample_rate),
                metadata={
                    "target_bpm": payload.target_bpm,
                    "tail_mode": payload.tail_mode,
                    "gate": payload.gate,
                    "mono_choke": payload.mono_choke,
                    "seed": payload.seed,
                    "bars": payload.bars,
                    "event_count": int(getattr(payload.pattern, "event_count", 0) or 0),
                },
                file_durability=ArtifactFileDurability.TEMPORARY,
            )).artifact
            self.widget.artifactCreated.emit(artifact)
            self.widget.statusChanged.emit(f"Artefact genere: {payload.display_name}")
        self.widget._render_request_mode = None
        self.widget._refresh_actions()
        # Un BPM a bouge pendant ce rendu : on rattrape maintenant que le
        # service est libre.
        self.widget._resume_pending_live_bpm()
        if mode in ("live_preview", "preview_cancelled") and not current and not self.widget.playback._is_live_loop() and hasattr(self.widget, "rendered_waveform"):
            self.widget._render_generated_waveform()

    def _on_pattern_render_failed(self, source_path: str, message: str) -> None:
        if (source_path and not self.widget._matches_path(source_path)) or self.widget._render_request_mode is None:
            return
        if self.widget._render_request_mode == "waveform":
            self.widget._visual_render_signature = None
            self.widget.rendered_waveform.clear("Rendu indisponible : réessayez.")
        failed_signature = self.widget._render_requested_signature
        self.widget._render_busy = False
        self.widget._render_request_mode = None
        self.widget._render_requested_signature = None
        self.widget._preview_request = None
        self.widget._preview_request_owner = None
        self.widget._artifact_range = None
        self.widget._live_bpm_pending = bool(self.widget.playback._is_live_loop() and failed_signature != self.widget._current_preview_signature())
        self.widget._refresh_actions()
        self.widget.statusChanged.emit(f"Rendu impossible: {message}")
        self.widget._resume_pending_live_bpm()
