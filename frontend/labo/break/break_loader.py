# -----------------------------------------------------------------------------
# ROLE DANS L'ARCHITECTURE
# - Regroupe le chargement de fichier et le cycle de vie de la waveform
#   dans le BreakWidget.
# - Isole l'ouverture de fichier, le remplacement du WaveformWidget et la
#   restauration d'une analyse depuis le cache.
#
# DEPENDANCES
# - frontend.sample_gui.wave_form.WaveformWidget
# -----------------------------------------------------------------------------

from __future__ import annotations

import os

from PySide6.QtCore import QTimer, Qt

from frontend.sample_gui.wave_form import WaveformWidget


class BreakLoaderController:
    """Gere le chargement de fichier et la waveform du BreakWidget."""

    def __init__(self, widget):
        self.widget = widget

    def open_file(self, path: str) -> bool:
        normalized = os.path.normpath(os.path.abspath(path))
        if not os.path.isfile(normalized):
            return False
        if self.widget._current_path == normalized and self.widget._waveform_widget is not None:
            return True
        self.widget.hits_table.cancel_marker_reconciliation()
        self.widget._analysis_prompt_busy = False
        self.widget._requested_marker_snapshot = None
        self.widget._quantize_inflight_signature = None
        self.widget._pending_restored_markers = None
        self.widget._current_path = normalized
        self.widget._working_path = normalized
        self.widget.file_label.setText(os.path.basename(normalized))
        self.widget._clear_analysis()
        self.widget._update_header_meta()
        self.widget._pending_cached_result = self.widget._break_service.load_cached(normalized)
        self._replace_waveform(normalized)
        self.widget._refresh_actions()
        if self.widget._pending_cached_result is not None:
            self.widget.status_label.setText("Fichier charge. Restauration de l'analyse de break...")
        else:
            self.widget.status_label.setText(
                "Fichier charge. Lance le decoupage automatique pour detecter les transients."
            )
        return True

    def _replace_waveform(self, path: str) -> None:
        self._destroy_waveform()
        waveform = WaveformWidget(path, self.widget.app_context)
        from frontend.labo.waveform_controls_menu import install_waveform_controls_menu
        install_waveform_controls_menu(waveform)
        waveform.setAcceptDrops(bool(getattr(self.widget, "_drop_replace_enabled", True)))
        waveform.installEventFilter(self.widget)
        self.widget.waveform_layout.addWidget(waveform)
        self.widget._waveform_widget = waveform
        # Poser un marqueur a la main recoupe la slice concernee et la reclasse,
        # sans relancer l'analyse complete.
        try:
            waveform.markerAdded.connect(self.widget._on_marker_added)
            waveform.markerMoved.connect(self.widget._on_marker_moved)
        except AttributeError:
            pass
        self.widget.hits_table.watch_marker_model(waveform)
        loader = getattr(waveform, "loader", None)
        if loader is not None:
            # Deliver the UI callback to the owning QWidget on the GUI thread.
            # Very short files may already have finished by this connection.
            loader.finished.connect(self.widget._on_waveform_loaded, Qt.ConnectionType.QueuedConnection)
            if loader.isFinished():
                QTimer.singleShot(0, self.widget._on_waveform_loaded)
        else:
            self._on_waveform_loaded()

    def _destroy_waveform(self) -> None:
        if self.widget._waveform_widget is None:
            return
        for cleanup in ("removeEventFilter", "stop_audio"):
            try:
                getattr(self.widget._waveform_widget, cleanup)(self.widget) if cleanup == "removeEventFilter" else getattr(self.widget._waveform_widget, cleanup)()
            except Exception:
                pass
        try:
            self.widget._waveform_widget.timer.stop()
        except Exception:
            pass
        self.widget.waveform_layout.removeWidget(self.widget._waveform_widget)
        self.widget._waveform_widget.deleteLater()
        self.widget._waveform_widget = None

    def _on_waveform_loaded(self) -> None:
        # A previous editor may finish while another document is being opened.
        # Do not consume the current cache until its native data is present.
        if not self._waveform_ready():
            self.widget._refresh_actions()
            return
        pending = self.widget._pending_cached_result
        self.widget._pending_cached_result = None
        if pending is not None and self.widget._matches_path(pending.source_path):
            self.widget._apply_analysis_result(
                pending,
                status_message=(
                    f"Analyse restauree depuis le cache: {pending.onset_count} slice(s)"
                    f"{f' — BPM {pending.tempo_bpm:.1f}' if pending.tempo_bpm > 1.0 else ''}."
                ),
                persist=False,
            )
        self.widget._apply_pending_markers()
        self.widget._refresh_actions()

    def _waveform_ready(self) -> bool:
        w = self.widget._waveform_widget
        return bool(
            w is not None
            and getattr(w, "waveform_data", None) is not None
            and getattr(w, "sample_rate", None)
        )
