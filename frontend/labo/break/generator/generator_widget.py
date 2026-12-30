# -----------------------------------------------------------------------------
# ROLE DANS L'ARCHITECTURE
# - Facade du BreakGeneratorPanel, suivant le pattern facade + controleurs.
# - Garde les signaux Qt et delegue UI / pattern / playback / export a des
#   controleurs specialises.
#
# LIENS CLES
# - generator_ui.py       : construction de l'interface
# - generator_pattern.py  : generation + table du pattern
# - generator_playback.py : preview audio
# - generator_export.py   : rendu artefact
# -----------------------------------------------------------------------------

from __future__ import annotations

from typing import Any

import json

from PySide6.QtCore import Qt, QSettings, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QPushButton, QTableWidgetItem, QWidget

from backend.services.drum_analysis_service import (
    DEFAULT_GENERATOR_TARGET_BPM,
    DEFAULT_PATTERN_TAIL_MODE,
    DrumAnalysisResult,
    DrumGeneratedPatternResult,
    DrumPatternRender,
)
from frontend.styles import theme

from .generator_constants import (
    DEFAULT_PITCH_SEQUENCE,
    FILL_STYLE_LABELS,
    GENERATION_PROFILE_LABELS,
    GENERATOR_MODE_CLASSIC,
    GENERATOR_MODE_HYBRID,
    GENERATOR_MODE_LABELS,
    PATTERN_TAIL_MODE_LABELS,
    PITCH_CURVE_OPTIONS,
    PITCH_MODE_OPTIONS,
    PITCH_NOTE_NAMES,
    PITCH_RATE_OPTIONS,
    PITCH_SCALE_OPTIONS,
    PITCH_SCOPE_OPTIONS,
    SNARE_STRETCH_CURVE_OPTIONS,
    STEP_COLORS,
    STEP_SHORT_LABELS,
)
from .generator_export import BreakGeneratorExportController
from .generator_pattern import BreakGeneratorPatternController, PatternHeaderSelector
from .generator_playback import BreakGeneratorPlaybackController
from .generator_ui import BreakGeneratorUIBuilder


class BreakGeneratorPanel(QWidget):
    """Facade du generateur de break integre au BreakWidget."""

    artifactCreated = Signal(object)
    statusChanged = Signal(str)
    #: Index de la slice a inspecter dans l'onglet Decoupage (clic droit sur
    #: un step du pattern quand sa classification semble fausse).
    sliceInspectRequested = Signal(int)

    def __init__(self, app_context, break_service, parent=None):
        super().__init__(parent)
        self.app_context = app_context
        self._service = break_service
        self._settings = QSettings("SampleRod", "Main")
        self._analysis_result: DrumAnalysisResult | None = None
        self._generated_pattern: Any = None
        self._pattern_dirty = False
        self._generation_busy = False
        self._render_busy = False
        self._render_request_mode: str | None = None
        self._requested_generation_seed: int | None = None
        self._visual_render_signature = None
        self._render_requested_signature = None
        self._preview_signature: tuple[Any, ...] | None = None
        self._preview_temp_path = ""
        self._preview_duration_s = 0.0
        self._preview_sample_id: int | None = None
        self._active_preview_path = ""
        self._active_preview_looping = False
        self._preview_request: dict[str, Any] | None = None
        self._preview_request_owner = None
        # Ce qui joue actuellement : sert a relancer le MEME extrait apres un
        # re-rendu declenche par un changement de BPM en cours de lecture.
        self._active_preview_request: dict[str, Any] | None = None
        self._live_bpm_pending = False
        # Plage de steps a extraire quand le rendu en cours est un export de
        # selection (clic droit sur les numeros du pattern).
        self._artifact_range: tuple[int, int] | None = None
        # Playhead : step illumine + pinceaux d'origine de sa cellule.
        self._playhead_step: int | None = None
        self._playhead_backup: tuple[int, Any, Any] | None = None
        self._active_preview_clip_duration = 0.0
        self._active_preview_bpm = 0.0
        self._active_preview_phase_origin = 0.0
        self._active_preview_step_count = 0
        self._active_preview_signature = None
        self._pattern_step_anchors: dict[int, str] = {}
        self._pattern_locked_steps: set[int] = set()
        self._pattern_loop_range: tuple[int, int] | None = None
        self._pattern_loop_anchor_step: int | None = None

        self._motifs: list[dict] = []
        self._motif_editor_steps: list[str | None] = [None] * 8
        self._editing_motif: dict | None = None
        self._motif_creation_draft: tuple | None = None
        self._motifs_saved_raw: str = ""

        self.ui = BreakGeneratorUIBuilder(self)
        self.pattern = BreakGeneratorPatternController(self)
        self.playback = BreakGeneratorPlaybackController(self)
        self.export = BreakGeneratorExportController(self)

        self._build_ui()
        self._load_saved_motifs()
        self._bind_signals()
        self._refresh_motif_step_buttons()
        self._refresh_motif_table()
        theme.manager.themeChanged.connect(lambda *_args: self._apply_styles())

        self._preview_refresh_timer = QTimer(self)
        self._preview_refresh_timer.setInterval(250)
        self._preview_refresh_timer.timeout.connect(self._refresh_preview_button)
        self._preview_refresh_timer.start()

        # BPM en direct : on ne re-rend pas a chaque cran de la molette, on
        # attend une courte pause. Le clip en cours continue de tourner
        # pendant le calcul, la bascule se fait quand le nouveau est pret.
        self._live_bpm_timer = QTimer(self)
        self._live_bpm_timer.setSingleShot(True)
        self._live_bpm_timer.setInterval(200)
        self._live_bpm_timer.timeout.connect(self._apply_live_bpm)

        # Playhead : ~25 images/s suffisent pour lire un sequenceur, et on ne
        # repeint que les deux cellules concernees.
        self._playhead_timer = QTimer(self)
        self._playhead_timer.setInterval(40)
        self._playhead_timer.timeout.connect(self._refresh_playhead)

    def _build_ui(self) -> None:
        self.ui._build_ui()

    def _bind_signals(self) -> None:
        self.generate_button.clicked.connect(self._generate_pattern)
        self.preview_button.clicked.connect(self._preview_pattern)
        self.render_button.clicked.connect(self._render_pattern_artifact)
        if hasattr(self, "stop_button"):
            self.stop_button.clicked.connect(self._stop_preview)

        generation_controls = (
            self.mode_combo,
            self.profile_combo,
            self.fill_style_combo,
            self.bars_spin,
            self.energy_slider,
            self.kick_slider,
            self.snare_slider,
            self.hat_slider,
            self.ghost_slider,
            self.velocity_slider,
            self.swing_slider,
            self.anti_repeat_slider,
            self.breath_slider,
            self.position_slider,
            self.sequence_density_slider,
            self.motif_density_slider,
            self.synth_ghost_check,
            self.ghost_vel_min_spin,
            self.ghost_vel_max_spin,
            self.ghost_pitch_min_spin,
            self.ghost_pitch_max_spin,
            self.ghost_gate_slider,
            self.fill_slider,
            self.repeat_density_slider,
            self.repeat_span_slider,
            self.repeat_rate_slider,
            self.reverse_slider,
            self.kick_roll_density_slider,
            self.kick_roll_span_slider,
            self.kick_roll_contrast_slider,
            self.snare_stretch_density_slider,
            self.snare_stretch_span_slider,
            self.snare_stretch_amount_slider,
            self.snare_stretch_curve_combo,
            self.pitch_mode_combo,
            self.pitch_scope_combo,
            self.pitch_scale_combo,
            self.pitch_root_combo,
            self.pitch_range_min_spin,
            self.pitch_range_max_spin,
            self.pitch_sequence_input,
            self.pitch_rate_combo,
            self.pitch_curve_combo,
            self.pitch_curve_min_spin,
            self.pitch_curve_max_spin,
            self.pitch_amount_slider,
            self.sequence_max_len_spin,
            self.sequence_role_lock_check,
        )
        for widget in generation_controls:
            self._connect_change_signal(widget, self._mark_pattern_dirty)

        preview_controls = (
            self.target_bpm_spin,
            self.gate_slider,
            self.mono_choke_check,
            self.tail_mode_combo,
        )
        for widget in preview_controls:
            self._connect_change_signal(widget, self._on_preview_settings_changed)
        # Le BPM suit la lecture en cours ; les autres reglages de rendu
        # attendent le prochain Preview (les toucher pendant la boucle est
        # rare, et un re-rendu par cran serait du gachis).
        self.target_bpm_spin.valueChanged.connect(self._schedule_live_bpm_refresh)

        self.motif_add_button.clicked.connect(self._add_motif)
        self.motif_cancel_button.clicked.connect(self._cancel_motif_edit)
        self.motifs_table.cellDoubleClicked.connect(self._start_motif_edit)
        self.motif_length_spin.valueChanged.connect(self._refresh_motif_step_buttons)
        for _i, _btn in enumerate(self.motif_step_buttons):
            _btn.clicked.connect(lambda _=False, idx=_i: self._on_motif_step_clicked(idx))

        self._service.patternGenerationStarted.connect(self._on_pattern_generation_started)
        self._service.patternGenerated.connect(self._on_pattern_generated)
        self._service.patternGenerationFailed.connect(self._on_pattern_generation_failed)
        self._service.patternRenderStarted.connect(self._on_pattern_render_started)
        self._service.patternRendered.connect(self._on_pattern_rendered)
        self._service.patternRenderFailed.connect(self._on_pattern_render_failed)
        self.pattern_table.cellClicked.connect(self._on_pattern_table_cell_clicked)
        self.pattern_table.customContextMenuRequested.connect(self._on_pattern_context_menu)
        # Selection d'une plage par glissement sur les numeros de step. On
        # remplace `sectionClicked` : en filtrant press/move/release on obtient
        # le glissement, et le clic simple garde son role (jouer depuis la).
        header = self.pattern_table.horizontalHeader()
        self._header_selector = PatternHeaderSelector(self.pattern, header)
        header.viewport().installEventFilter(self._header_selector)

    def set_analysis_result(self, result: DrumAnalysisResult | None) -> None:
        self.pattern.set_analysis_result(result)

    def clear_state(self) -> None:
        self.pattern.clear_state()

    def _generate_pattern(self) -> None:
        self.pattern._generate_pattern()

    def _preview_pattern(self) -> None:
        self.playback._preview_pattern()

    def _preview_pattern_from_step(self, step_index: int) -> None:
        self.playback._preview_pattern_from_step(step_index)

    def _preview_pattern_step(self, step_index: int) -> None:
        self.playback._preview_pattern_step(step_index)

    def _preview_pattern_loop_range(self, start_step: int, end_step: int) -> None:
        self.playback._preview_pattern_loop_range(start_step, end_step)

    def _schedule_live_bpm_refresh(self, *_args) -> None:
        self.playback._schedule_live_bpm_refresh()

    def _apply_live_bpm(self) -> None:
        self.playback._apply_live_bpm()

    def _resume_pending_live_bpm(self) -> None:
        self.playback._resume_pending_live_bpm()

    def _render_range_artifact(self, start_step: int, end_step: int) -> None:
        self.export._render_range_artifact(start_step, end_step)

    def _refresh_playhead(self) -> None:
        self.playback._refresh_playhead()

    def _render_pattern_artifact(self) -> None:
        self.export._render_pattern_artifact()

    def _preview_sample_id_for_path(self, path: str) -> int:
        return self.playback._preview_sample_id_for_path(path)

    def _is_preview_playing(self) -> bool:
        return self.playback._is_preview_playing()

    def _start_loop_preview(self, path: str, duration_s: float) -> None:
        self.playback._start_loop_preview(path, duration_s)

    def _stop_preview(self) -> None:
        self.playback._stop_preview()

    def _refresh_preview_button(self) -> None:
        self.playback._refresh_preview_button()

    def _start_requested_preview(self, path: str, duration_s: float) -> str:
        return self.playback._start_requested_preview(path, duration_s)

    def _pattern_params_payload(self) -> dict[str, Any]:
        return self.pattern._pattern_params_payload()

    def _parse_pitch_sequence(self) -> list[float]:
        return self.pattern._parse_pitch_sequence()

    def _mark_pattern_dirty(self, *_args) -> None:
        self.pattern._mark_pattern_dirty(*_args)

    def _on_preview_settings_changed(self, *_args) -> None:
        self.playback._on_preview_settings_changed(*_args)

    def _on_pattern_generation_started(self, source_path: str) -> None:
        self.pattern._on_pattern_generation_started(source_path)

    def _on_pattern_generated(self, payload: DrumGeneratedPatternResult) -> None:
        accepted = self.pattern._on_pattern_generated(payload)
        if accepted:
            if self.playback._is_live_loop():
                self._apply_live_bpm()
            elif hasattr(self, "rendered_waveform"):
                self._render_generated_waveform()

    def _render_generated_waveform(self):
        """Use the real background rendering service, never start playback or emit an artifact."""
        import os
        if not hasattr(self, "rendered_waveform") or self._analysis_result is None or self._generated_pattern is None or self._pattern_dirty or self._render_busy or self._generation_busy:
            return
        signature = self._current_preview_signature()
        if signature and signature == self._preview_signature and os.path.isfile(self._preview_temp_path):
            self.rendered_waveform.set_audio_path(self._preview_temp_path)
            return
        self._visual_render_signature = signature
        self._render_requested_signature = signature
        self._render_request_mode = "waveform"
        self.rendered_waveform.clear("Calcul de la forme d’onde…")
        self._service.render_break_pattern(
            self._analysis_result, self._generated_pattern,
            target_bpm=float(self.target_bpm_spin.value()),
            gate=max(.05, self.gate_slider.value() / 100.0),
            mono_choke=bool(self.mono_choke_check.isChecked()),
            tail_mode=str(self.tail_mode_combo.currentData() or DEFAULT_PATTERN_TAIL_MODE),
        )

    def _on_pattern_generation_failed(self, source_path: str, message: str) -> None:
        self.pattern._on_pattern_generation_failed(source_path, message)
        self._resume_pending_live_bpm()

    def _on_pattern_render_started(self, source_path: str) -> None:
        self.export._on_pattern_render_started(source_path)

    def _on_pattern_rendered(self, payload: DrumPatternRender) -> None:
        self.export._on_pattern_rendered(payload)

    def _on_pattern_render_failed(self, source_path: str, message: str) -> None:
        self.export._on_pattern_render_failed(source_path, message)

    def _populate_pattern_table(self, pattern: Any) -> None:
        self.pattern._populate_pattern_table(pattern)

    def _on_pattern_table_cell_clicked(self, row: int, column: int) -> None:
        self.pattern._on_pattern_table_cell_clicked(row, column)

    def _on_pattern_header_clicked(self, column: int) -> None:
        self.pattern._on_pattern_header_clicked(column)

    def _on_pattern_context_menu(self, pos) -> None:
        self.pattern._on_pattern_context_menu(pos)

    def _step_label(self, step: Any) -> str:
        return self.pattern._step_label(step)

    def _step_fx_text(self, step: Any) -> str:
        return self.pattern._step_fx_text(step)

    def _current_preview_signature(self) -> tuple[Any, ...] | None:
        return self.playback._current_preview_signature()

    def _clear_preview_cache(self, *, stop_if_playing: bool) -> None:
        self.playback._clear_preview_cache(stop_if_playing=stop_if_playing)

    def _matches_path(self, path: str | None) -> bool:
        return self.pattern._matches_path(path)

    def _refresh_actions(self) -> None:
        self.pattern._refresh_actions()

    def _build_knob(self, value: int, *, default: int | None = None):
        return self.ui._build_knob(value, default=default)

    def _build_knob_cell(self, label: str, knob) -> QWidget:
        return self.ui._build_knob_cell(label, knob)

    def _build_knob_row(self, items):
        return self.ui._build_knob_row(items)

    def _build_section(self, title: str):
        return self.ui._build_section(title)

    def _build_combo(self, labels: dict[str, str]):
        return self.ui._build_combo(labels)

    def _build_double_spin(self, minimum: float, maximum: float, step: float, value: float):
        return self.ui._build_double_spin(minimum, maximum, step, value)

    def _add_labeled_widget(
        self,
        layout,
        row: int,
        column: int,
        label: str,
        widget: QWidget,
        *,
        span: int = 1,
    ) -> None:
        self.ui._add_labeled_widget(layout, row, column, label, widget, span=span)

    def _connect_change_signal(self, widget: QWidget, callback) -> None:
        self.ui._connect_change_signal(widget, callback)

    def _apply_styles(self) -> None:
        self.ui._apply_styles()
        if self.ui.integrated:
            self.pattern._refresh_pattern_visual_state(self._generated_pattern)

    # ---- Motif management -----------------------------------------------

    def _on_motif_step_clicked(self, idx: int) -> None:
        from .generator_ui import _MOTIF_STEP_ORDER
        current = self._motif_editor_steps[idx]
        ci = _MOTIF_STEP_ORDER.index(current) if current in _MOTIF_STEP_ORDER else 0
        self._motif_editor_steps[idx] = _MOTIF_STEP_ORDER[(ci + 1) % len(_MOTIF_STEP_ORDER)]
        self._refresh_motif_step_buttons()

    def _motif_editor_snapshot(self) -> tuple:
        return (list(self._motif_editor_steps), self.motif_name_input.text(),
                self.motif_length_spin.value(), self.motif_role_combo.currentIndex(),
                self.motif_base_prob_spin.value())

    def _restore_motif_editor(self, snapshot: tuple) -> None:
        steps, name, length, role_index, probability = snapshot
        self._motif_editor_steps = list(steps)
        self.motif_length_spin.setValue(length)
        self.motif_name_input.setText(name)
        self.motif_role_combo.setCurrentIndex(role_index)
        self.motif_base_prob_spin.setValue(probability)
        self._refresh_motif_step_buttons()

    def _start_motif_edit(self, row: int, column: int) -> None:
        if column >= 4 or not 0 <= row < len(self._motifs):
            return
        motif = self._motifs[row]
        if self._editing_motif is motif:
            self.motif_name_input.setFocus()
            return
        if self._editing_motif is not None:
            self.statusChanged.emit("Enregistrez ou annulez le motif en cours avant d'en ouvrir un autre.")
            return
        steps = motif.get("steps") or []
        role_index = self.motif_role_combo.findData(motif.get("role", "groove"))
        if not (isinstance(steps, list) and 4 <= len(steps) <= 8 and role_index >= 0):
            self.statusChanged.emit("Ce motif utilise un format non pris en charge par cet éditeur.")
            return
        try:
            probability = int(round(float(motif.get("base_prob") or 0.) * 100))
        except (ValueError, TypeError, OverflowError):
            self.statusChanged.emit("Probabilité de motif invalide.")
            return
        self._motif_creation_draft = self._motif_editor_snapshot()
        self._editing_motif = motif
        self._restore_motif_editor((steps + [None] * (8 - len(steps)), str(motif.get("name") or ""),
                                    len(steps), role_index, probability))
        self.motif_editor_title.setText("Modifier un motif")
        self.motif_add_button.setText("Enregistrer")
        self.motif_cancel_button.show()
        self._refresh_motif_table()
        self.motif_name_input.setFocus()
        self.motif_name_input.selectAll()
        self.statusChanged.emit("Modifiez le motif, puis enregistrez ou annulez vos changements.")

    def _cancel_motif_edit(self) -> None:
        if self._editing_motif is None:
            return
        self._editing_motif = None
        draft, self._motif_creation_draft = self._motif_creation_draft, None
        if draft is not None:
            self._restore_motif_editor(draft)
        self.motif_editor_title.setText("Créer un motif")
        self.motif_add_button.setText("+ Ajouter")
        self.motif_cancel_button.hide()
        self._refresh_motif_table()

    def _add_motif(self) -> None:
        length = int(self.motif_length_spin.value())
        steps = self._motif_editor_steps[:length]
        if not any(s is not None for s in steps):
            self.statusChanged.emit("Choisissez au moins un step pour le motif.")
            return
        editing = self._editing_motif
        name = self.motif_name_input.text().strip() or (str(editing.get("name") or "Motif") if editing is not None else f"Motif {len(self._motifs) + 1}")
        role = str(self.motif_role_combo.currentData() or "groove")
        base_prob = int(self.motif_base_prob_spin.value()) / 100.0
        counts: dict[str, int] = {}
        for s in steps:
            if s and s != "silence":
                counts[s] = counts.get(s, 0) + 1
        ranked = sorted(counts.items(), key=lambda x: x[1], reverse=True)
        if not ranked or ranked[0][1] == 0:
            dominant = "mixed"
        elif len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
            dominant = "mixed"
        else:
            dominant = ranked[0][0]

        updated = {**(editing or {}), "name": name, "steps": list(steps),
                   "role": role, "base_prob": base_prob, "dominant_type": dominant}
        motifs = list(self._motifs)
        if editing is not None:
            # Object identity distinguishes two equal saved motifs and survives
            # deletion of an earlier row. Keep metadata not edited by this form.
            row = next((i for i, motif in enumerate(motifs) if motif is editing), None)
            if row is None:
                self.statusChanged.emit("Ce motif a changé ailleurs. Annulez puis ouvrez sa version actualisée.")
                return
            if int(round(float(editing.get("base_prob") or 0.) * 100)) == self.motif_base_prob_spin.value():
                updated["base_prob"] = editing.get("base_prob", base_prob)
            if steps == editing.get("steps"):
                updated["dominant_type"] = editing.get("dominant_type", dominant)
            motifs[row] = updated
        else:
            motifs.append(updated)
        if not self._persist_motifs(motifs):
            return
        if editing is not None:
            self._cancel_motif_edit()
            self.statusChanged.emit(f"Motif « {name} » modifié.")
        else:
            self._motif_editor_steps = [None] * 8
            self.motif_name_input.clear()
            self._refresh_motif_step_buttons()
            self._refresh_motif_table()
        self._mark_pattern_dirty()

    def _delete_motif(self, row: int) -> None:
        if 0 <= row < len(self._motifs):
            motifs = list(self._motifs)
            removed = motifs.pop(row)
            if not self._persist_motifs(motifs):
                return
            if removed is self._editing_motif:
                self._cancel_motif_edit()
            self._refresh_motif_table()
            self._mark_pattern_dirty()

    def _refresh_motif_step_buttons(self, *_args) -> None:
        from .generator_ui import _MOTIF_STEP_SHORT, _MOTIF_STEP_FG, _MOTIF_STEP_BG
        from frontend.styles import theme
        p = theme.manager.p
        length = int(self.motif_length_spin.value())
        for i, btn in enumerate(self.motif_step_buttons):
            active = i < length
            btn.setEnabled(active)
            value = self._motif_editor_steps[i] if active else None
            btn.setText(_MOTIF_STEP_SHORT.get(value, "·"))
            if active and value and value in _MOTIF_STEP_FG:
                fg = _MOTIF_STEP_FG[value]
                bg = _MOTIF_STEP_BG.get(value, "transparent")
                btn.setStyleSheet(
                    f"background: {bg}; color: {fg}; border: 1px solid {fg}; "
                    f"border-radius: 4px; font-size: 10px; font-weight: 700; padding: 0;"
                )
            else:
                btn.setStyleSheet(
                    f"background: {p.BG_MEDIUM}; color: {p.TEXT_MUTED}; border: 1px solid {p.BORDER}; "
                    f"border-radius: 4px; font-size: 10px; font-weight: 700; padding: 0;"
                )

    def _refresh_motif_table(self) -> None:
        from .generator_ui import _MOTIF_STEP_SHORT
        _ROLE_LABELS = {"groove": "Groove", "fill": "Fill", "cadence": "Cadence", "anticipation": "Anticip."}
        tbl = self.motifs_table
        tbl.setRowCount(len(self._motifs))
        for row, m in enumerate(self._motifs):
            steps_txt = " ".join(_MOTIF_STEP_SHORT.get(s, "·") for s in (m.get("steps") or []))
            for col, val in enumerate([
                m.get("name", "?"),
                steps_txt,
                _ROLE_LABELS.get(str(m.get("role", "")), str(m.get("role", ""))),
                f"{int((m.get('base_prob') or 0) * 100)}%",
            ]):
                item = QTableWidgetItem(val)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setToolTip("Double-cliquez pour modifier ce motif.")
                if m is self._editing_motif:
                    item.setBackground(QColor(theme.manager.p.BG_MEDIUM))
                tbl.setItem(row, col, item)
            del_btn = QPushButton("✕")
            del_btn.setObjectName("BreakGeneratorAction")
            del_btn.setFixedSize(26, 26)
            del_btn.clicked.connect(lambda _=False, r=row: self._delete_motif(r))
            tbl.setCellWidget(row, 4, del_btn)

    def _collect_user_motifs_payload(self) -> list[dict]:
        return list(self._motifs)

    def _load_saved_motifs(self) -> None:
        self._settings.sync()
        raw = self._settings.value("break_generator_user_motifs_v1", "")
        self._motifs_saved_raw = raw
        self._motifs = []
        if not raw or not isinstance(raw, str):
            return
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                self._motifs = [m for m in data if isinstance(m, dict)]
        except (TypeError, ValueError):
            pass

    def _persist_motifs(self, motifs: list[dict]) -> bool:
        key = "break_generator_user_motifs_v1"
        try:
            self._settings.sync()
            # Multiple open generator panels can share this store. Do not let
            # a panel with an old snapshot overwrite motifs saved by another.
            if self._settings.value(key, "") != self._motifs_saved_raw:
                editing = self._editing_motif
                self._load_saved_motifs()
                # Preserve the unsaved editor, but only reattach to an unchanged,
                # uniquely identifiable record. A changed/deleted motif cannot
                # be overwritten until the user explicitly reopens it.
                if editing is not None:
                    matches = [motif for motif in self._motifs if motif == editing]
                    if len(matches) == 1:
                        self._editing_motif = matches[0]
                self._refresh_motif_table()
                self.statusChanged.emit("La liste des motifs a changé ailleurs. Réessayez depuis la liste actualisée.")
                return False
            raw = json.dumps(motifs)
            self._settings.setValue(key, raw)
            self._settings.sync()
            if self._settings.status() != QSettings.Status.NoError:
                raise OSError("QSettings")
            self._motifs_saved_raw = raw
            self._motifs = motifs
            return True
        except Exception:
            self.statusChanged.emit("Impossible d'enregistrer les motifs. Les changements ne sont pas validés.")
            return False
