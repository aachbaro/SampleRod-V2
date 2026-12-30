# -----------------------------------------------------------------------------
# ROLE DANS L'ARCHITECTURE
# - Regroupe la logique du tableau de hits du BreakWidget.
# - Isole selection, relabel manuel, suppression de hit et reconstruction du
#   resultat d'analyse apres edition humaine.
#
# LIENS CLES
# - frontend/labo/break/hit_row.py : ligne UI unitaire.
# - frontend/sample_gui/waveform/waveform_plot_helpers.py : region de selection.
# -----------------------------------------------------------------------------

from __future__ import annotations

import os
import weakref
from dataclasses import replace

import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QWidget
from shiboken6 import isValid

from frontend.sample_gui.waveform.waveform_plot_helpers import ContextMenuLinearRegionItem

from .hit_row import HIT_LABEL_COLOR, HIT_LABEL_SHORT, _HitRow
from .hit_keyboard import keyboard_help_text, keyboard_help_detail


class BreakHitsTableController:
    """Gere le tableau de hits et les editions manuelles du BreakWidget."""

    def __init__(self, widget):
        self.widget = widget
        self._badge_view_ref = None
        self._hit_tab_focus_bound = False
        self._badge_spans = ()
        self._flash_line_ref = None
        self._marker_timer = QTimer(widget) if isinstance(widget, QWidget) else None
        self._marker_model = None
        if self._marker_timer is not None:
            self._marker_timer.setSingleShot(True)
            self._marker_timer.setInterval(110)
            self._marker_timer.timeout.connect(self._reconcile_waveform_markers)
        self._flash_timer = QTimer(widget) if isinstance(widget, QWidget) else None
        if self._flash_timer is not None:
            self._flash_timer.setSingleShot(True)
            self._flash_timer.timeout.connect(self._finish_badge_flash)

    def cancel_marker_reconciliation(self):
        if self._marker_timer is not None:
            self._marker_timer.stop()
        model = self._marker_model
        if model is not None and isValid(model):
            for signal in (model.rowsInserted, model.rowsRemoved, model.modelReset):
                try:
                    signal.disconnect(self._queue_marker_reconciliation)
                except RuntimeError:
                    pass
        self._marker_model = None

    def watch_marker_model(self, waveform):
        """Every native marker edit (also delete, undo, bulk grid) rebuilds
        the list. Observe it, not just markerAdded/markerMoved notifications.
        Debounce drag and batches, then compare actual timestamps.
        """
        self.cancel_marker_reconciliation()
        model = waveform.marker_list.model()
        self._marker_model = model
        for signal in (model.rowsInserted, model.rowsRemoved, model.modelReset):
            signal.connect(self._queue_marker_reconciliation)

    def _queue_marker_reconciliation(self, *_):
        if self._marker_timer is not None:
            self._marker_timer.start()

    def marker_snapshot(self):
        w = self.widget._waveform_widget
        if w is None:
            return ()
        duration = float(getattr(w, "duration", 0.) or 0.)
        return tuple(sorted({round(float(t), 6) for t in (w.markers or [])
                             if 0 <= t < duration}))

    def _reconcile_waveform_markers(self):
        w = self.widget
        if not w._waveform_ready():
            return
        actual = self.marker_snapshot()
        result = w._analysis_result
        if result is None:
            w._refresh_actions()
            return
        old = tuple(round(float(ds.start_s), 6) for ds in result.slices)
        duration = float(w._waveform_widget.duration)
        if len(actual) == len(old) and all(abs(x-y) <= 1e-4 for x,y in zip(actual,old)) and (not result.slices or abs(float(result.slices[-1].end_s) - duration) < 1e-4):
            w._refresh_actions()
            return
        service = w._break_service
        if not actual:
            service.delete_cached(result.source_path)
            w._clear_analysis()
            w.status_label.setText("Tous les marqueurs ont été retirés. Nouveau découpage possible.")
            return
        # First use the existing move operation for a single moved boundary.
        removed = [t for t in old if t not in actual]
        added = [t for t in actual if t not in old]
        if len(removed) == len(added) == 1 and len(actual) == len(old):
            if old.index(removed[0]) == actual.index(added[0]):
                self._on_marker_moved(removed[0], added[0])
                if w._analysis_result is not None and tuple(round(float(ds.start_s), 6) for ds in w._analysis_result.slices) == actual:
                    return
        updated = (service.reconcile_marker_slices(result, actual, duration=duration)
                   if abs(float(result.duration_s)-duration) < 1e-4 else None)
        if updated is None:
            service.delete_cached(result.source_path)
            w._clear_analysis()
            w.status_label.setText("Découpage modifié. Analyse les marqueurs pour reconstruire les coups.")
            return
        self._commit_updated_result(updated, status_message=f"{len(updated.slices)} slices · découpage actualisé.")

    def _focus_hit_list(self, *_args) -> None:
        rows = self.widget._hit_rows
        if not rows:
            return
        selected = self.widget._selected_hit_index
        row = next((r for r in rows if r.drum_slice.index == selected), rows[0])
        row.setFocus(Qt.FocusReason.OtherFocusReason)
        self.widget._hits_scroll.ensureWidgetVisible(row, 0, 40)

    def _on_hit_focused(self, hit_index: int) -> None:
        # Merely moving focus to a menu/row is silent; selecting or previewing
        # through Up/Down, row click, the play button or Space uses real audio.
        self.widget._selected_hit_index = hit_index
        hint = getattr(self.widget, "_hit_shortcut_hint", None)
        if hint is not None:
            hint.setText(keyboard_help_text())
            hint.setToolTip(keyboard_help_detail())
        for row in self.widget._hit_rows:
            row.set_selected(row.drum_slice.index == hit_index)

    def _on_hit_move_requested(self, hit_index: int, step: int) -> None:
        rows = self.widget._hit_rows
        current = next((i for i, row in enumerate(rows) if row.drum_slice.index == hit_index), None)
        if current is None or not rows:
            return
        target = max(0, min(len(rows) - 1, current + step))
        if target != current:
            self._on_hit_selected(rows[target].drum_slice.index)

    def _on_hit_selected(self, hit_index: int) -> None:
        self._on_hit_focused(hit_index)
        selected_row = next((row for row in self.widget._hit_rows if row.drum_slice.index == hit_index), None)
        if selected_row is not None:
            selected_row.setFocus(Qt.FocusReason.OtherFocusReason)
            self.widget._hits_scroll.ensureWidgetVisible(selected_row, 0, 40)
        if self.widget._analysis_result is None:
            return
        ds = next(
            (s for s in self.widget._analysis_result.slices if s.index == hit_index),
            None,
        )
        if ds is None:
            return

        start_s = float(ds.start_s)
        end_s = float(ds.end_s)
        w = self.widget._waveform_widget
        if w is None:
            return

        try:
            if w.region is not None:
                w.plot.removeItem(w.region)
                w.region = None
        except Exception:
            pass
        try:
            region = ContextMenuLinearRegionItem(
                [start_s, end_s],
                brush=pg.mkBrush(255, 255, 255, 35),
                pen=pg.mkPen("#4bb6b7", width=1),
            )
            region.setZValue(1)
            region.setBounds([0, float(w.duration or end_s)])
            region.sigRegionChangeFinished.connect(w.on_region_changed)
            region._parent = w
            w.plot.addItem(region)
            w.region = region
        except Exception:
            pass

        padding = max(0.08, (end_s - start_s) * 0.6)
        try:
            w.plot.setXRange(
                max(0.0, start_s - padding),
                min(float(w.duration or end_s + padding), end_s + padding),
                padding=0,
            )
        except Exception:
            pass

        try:
            w.play_start = start_s
            w.play_end = end_s
            w.read_head.setPos(start_s)
            w.play_audio(start_s)
            self._flash_badge(float(ds.start_s))
        except Exception:
            pass

    def _inspect_slice(self, hit_index: int) -> None:
        """Bascule sur Decoupage et met la slice `hit_index` sous les yeux."""
        row = next(
            (r for r in self.widget._hit_rows if int(r.drum_slice.index) == int(hit_index)),
            None,
        )
        if row is None:
            self.widget.status_label.setText(
                f"Slice {hit_index} introuvable : relance l'analyse du break."
            )
            return
        self.widget._on_tab_clicked(0)
        self._on_hit_selected(int(hit_index))
        self.widget._hits_scroll.ensureWidgetVisible(row, 0, 40)
        self.widget.status_label.setText(
            f"Slice {hit_index} ({row.get_label().replace('_', ' ')}) : "
            "change sa classe puis regenere le break."
        )

    def _rebuild_hits_table(self, result) -> None:
        self._clear_hits_table()
        self.widget._selected_hit_index = None
        has_slices = bool(result.slices)
        self.widget._empty_label.setVisible(not has_slices)
        self.widget._hits_scroll.setVisible(has_slices)
        # Les slices sont decoupees dans l'audio ANALYSE : si la waveform a ete
        # editee, c'est le WAV temporaire, pas le fichier d'origine.
        slice_source = result.source_path or self.widget._working_path or self.widget._current_path or ""
        for ds in result.slices:
            row = _HitRow(ds, slice_source, self.widget.hits_container)
            row.selected.connect(self.widget._on_hit_selected)
            row.focused.connect(self._on_hit_focused)
            row.moveRequested.connect(self._on_hit_move_requested)
            row.removeRequested.connect(self.widget._on_hit_remove_requested)
            row.labelChanged.connect(self.widget._on_hit_label_changed)
            row.dragStarted.connect(lambda: setattr(self.widget, "_internal_drag_active", True))
            row.dragFinished.connect(lambda: setattr(self.widget, "_internal_drag_active", False))
            self.widget._hit_rows.append(row)
            self.widget.hits_vbox.insertWidget(self.widget.hits_vbox.count() - 1, row)
        hint = getattr(self.widget, "_hit_shortcut_hint", None)
        if hint is None and isinstance(self.widget.hits_container, QWidget):
            hint = QLabel(keyboard_help_text())
            hint.setToolTip(keyboard_help_detail())
            hint.setObjectName("BreakHitTime")
            hint.setWordWrap(True)
            self.widget.hits_vbox.insertWidget(0, hint)
            self.widget._hit_shortcut_hint = hint
        if hint is not None:
            hint.setVisible(has_slices)
        tabs = getattr(self.widget, "_tab_btns", ())
        if tabs and not self._hit_tab_focus_bound:
            self._hit_tab_focus_bound = True
            tabs[0].clicked.connect(self._focus_hit_list)
        if self.widget._hit_rows:
            # The first row is a keyboard entry point when Tab reaches the list.
            self.widget._hits_scroll.setFocusProxy(self.widget._hit_rows[0])
        self._sync_hit_badges(result)

    def _clear_hits_table(self) -> None:
        scroll = getattr(self.widget, "_hits_scroll", None)
        if scroll is not None:
            scroll.setFocusProxy(None)
        hint = getattr(self.widget, "_hit_shortcut_hint", None)
        if hint is not None:
            hint.hide()
        for row in self.widget._hit_rows:
            self.widget.hits_vbox.removeWidget(row)
            row.deleteLater()
        self.widget._hit_rows = []

    def _live_waveform(self):
        return getattr(self.widget, "_waveform_widget", None)

    def _clear_hit_badges(self) -> None:
        self._finish_badge_flash()
        w = self._live_waveform()
        if w is not None:
            for line in getattr(w, "marker_lines", {}).values():
                badge = getattr(line, "_break_hit_badge", None)
                if badge is not None and isValid(badge):
                    badge.hide()
        self._badge_spans = ()

    def _sync_hit_badges(self, result) -> None:
        """Attach labels to native draggable markers instead of new overlay geometry.

        A marker's child label follows moves/zoom and leaves the plot naturally
        when the existing marker controller removes the line.
        """
        self._clear_hit_badges()
        w = self._live_waveform()
        markers = getattr(w, "marker_lines", {})
        plot = getattr(w, "plot", None)
        if not isinstance(plot, pg.PlotWidget) or not markers:
            return
        view = plot.getViewBox()
        previous = self._badge_view_ref() if self._badge_view_ref else None
        if previous is not view:
            if previous is not None and isValid(previous):
                for signal in (previous.sigRangeChanged, previous.sigResized):
                    try:
                        signal.disconnect(self._refresh_badge_visibility)
                    except (RuntimeError, TypeError):
                        pass
            self._badge_view_ref = weakref.ref(view)
            view.sigRangeChanged.connect(self._refresh_badge_visibility)
            view.sigResized.connect(self._refresh_badge_visibility)
        spans = []
        # Existing markers are usually exact, with a tolerant fallback for
        # boundaries restored from a project/session or moved by the user.
        for ds in result.slices:
            start = float(ds.start_s)
            line = markers.get(start)
            if line is None:
                nearest = min(markers, key=lambda x: abs(float(x) - start))
                if abs(float(nearest) - start) <= 0.001:
                    line = markers[nearest]
            if not isinstance(line, pg.InfiniteLine) or not isValid(line):
                continue
            label = getattr(line, "_break_hit_badge", None)
            color = HIT_LABEL_COLOR.get(ds.label, "#7abce0")
            code = HIT_LABEL_SHORT.get(ds.label, "?")
            if label is None or not isValid(label):
                label = pg.InfLineLabel(line, text=code, movable=False, position=0.94,
                                        color="#141414", fill=pg.mkBrush(color))
                label.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                label.setZValue(100)
                line._break_hit_badge = label
            else:
                label.setFormat(code)
                label.fill = pg.mkBrush(color)
                label.show()
                label.update()
            # Keep full names discoverable without adding any hit editing or
            # drag interaction to the native marker's visual badge.
            label.setToolTip(ds.label.replace("_", " "))
            line._break_hit_badge_color = color
            spans.append((start, float(ds.end_s), weakref.ref(line)))
        self._badge_spans = tuple(spans)
        self._refresh_badge_visibility()

    def _refresh_badge_visibility(self, *_args) -> None:
        view = self._badge_view_ref() if self._badge_view_ref else None
        if view is None or not isValid(view):
            return
        xmin, xmax = view.viewRange()[0]
        pixels_per_second = float(view.width()) / max(1e-9, xmax - xmin)
        for start, end, ref in self._badge_spans:
            line = ref()
            if line is None or not isValid(line):
                continue
            badge = getattr(line, "_break_hit_badge", None)
            if badge is not None and isValid(badge):
                # The marker can still be selected/moved at any zoom. Only
                # its descriptive label is hidden when it would overlap.
                enough_space = (end - start) * pixels_per_second >= 32
                if badge.isVisible() != enough_space:
                    badge.setVisible(enough_space)

    def _flash_badge(self, position: float) -> None:
        self._finish_badge_flash()
        w = self._live_waveform()
        line = getattr(w, "marker_lines", {}).get(position)
        badge = getattr(line, "_break_hit_badge", None)
        if badge is None or not isValid(badge) or self._flash_timer is None:
            return
        badge.fill = pg.mkBrush("#f8d96e")
        badge.update()
        self._flash_line_ref = weakref.ref(line)
        self._flash_timer.start(240)

    def _finish_badge_flash(self) -> None:
        ref, self._flash_line_ref = self._flash_line_ref, None
        if self._flash_timer is not None and isValid(self._flash_timer):
            self._flash_timer.stop()
        line = ref() if ref is not None else None
        badge = getattr(line, "_break_hit_badge", None)
        if badge is not None and isValid(badge):
            badge.fill = pg.mkBrush(getattr(line, "_break_hit_badge_color", "#7abce0"))
            badge.update()

    def _commit_manual_analysis_update(
        self,
        updated_slices,
        *,
        status_message: str | None = None,
    ) -> None:
        if self.widget._analysis_result is None:
            return
        raw_result = getattr(self.widget._analysis_result, "prototype_result", None)
        normalized_slices = tuple(
            replace(drum_slice, index=index)
            for index, drum_slice in enumerate(updated_slices, start=1)
        )
        updated_raw_result = raw_result
        if raw_result is not None:
            try:
                raw_hits = tuple(getattr(raw_result, "transient_hits", ()) or ())
                old_index_to_slice = {
                    int(original_slice.index): normalized_slice
                    for original_slice, normalized_slice in zip(updated_slices, normalized_slices)
                }
                normalized_hits = []
                for raw_hit in raw_hits:
                    target_slice = old_index_to_slice.get(int(getattr(raw_hit, "index", -1)))
                    if target_slice is None:
                        continue
                    normalized_hits.append(
                        replace(
                            raw_hit,
                            index=int(target_slice.index),
                            start_s=float(target_slice.start_s),
                            end_s=float(target_slice.end_s),
                            label=str(target_slice.label),
                            confidence=float(target_slice.confidence),
                            secondary_labels=tuple(target_slice.secondary_labels),
                            layer_score=float(target_slice.layer_score),
                            role=str(target_slice.role),
                            rhythmic_position=str(target_slice.rhythmic_position),
                        )
                    )
                updated_raw_result = replace(
                    raw_result,
                    onset_count=len(normalized_hits),
                    transient_hits=tuple(normalized_hits),
                    hit_sequences=(),
                )
            except Exception:
                updated_raw_result = None
        updated_result = replace(
            self.widget._analysis_result,
            onset_count=len(normalized_slices),
            slices=normalized_slices,
            prototype_result=updated_raw_result,
        )
        self._commit_updated_result(
            updated_result, status_message=status_message, rebuild_rows=False
        )

    def _commit_updated_result(
        self,
        updated_result,
        *,
        status_message: str | None = None,
        rebuild_rows: bool = True,
    ) -> None:
        """Installe un resultat deja construit et propage aux consommateurs.

        `rebuild_rows=False` quand l'appelant a deja mis la liste a jour lui-
        meme (un simple changement de label, par exemple).
        """
        if self.widget._analysis_result is not updated_result:
            self.widget._stop_tempo_preview()
            self.widget._quantized_preview_signature = None
        self.widget._analysis_result = updated_result
        if rebuild_rows:
            self._rebuild_hits_table(updated_result)
        else:
            self._sync_hit_badges(updated_result)
        self.widget._refresh_quantized_projection()
        self.widget.generator_panel.set_analysis_result(updated_result)
        self.widget._break_service.cache_result(updated_result)
        self.widget._update_header_meta()
        self.widget._update_slices_label()
        if status_message:
            self.widget.status_label.setText(status_message)
        self.widget._refresh_actions()

    def _on_hit_label_changed(self, hit_index: int, new_label: str) -> None:
        result = self.widget._analysis_result
        if result is None:
            return
        # La correction est memorisee sur le disque, indexee par la POSITION
        # du hit : elle survit donc a un redecoupage et aux sessions suivantes
        # (une analyse re-classe tout, sans ca on repartait de zero).
        target = next(
            (s for s in result.slices if int(s.index) == int(hit_index)),
            None,
        )
        if target is not None:
            self.widget._break_service.set_manual_label(
                result.source_path, float(target.start_s), new_label
            )
        updated_slices = tuple(
            replace(drum_slice, label=new_label)
            if int(drum_slice.index) == int(hit_index)
            else drum_slice
            for drum_slice in result.slices
        )
        self._commit_manual_analysis_update(
            updated_slices,
            status_message=(
                f"Hit {hit_index} reclasse en {new_label}. "
                "Correction memorisee : elle sera reappliquee aux prochaines analyses."
            ),
        )
        self.widget._refresh_manual_label_action()

    def _reset_manual_labels(self) -> None:
        """Oublie les corrections de classe et relance une classification propre."""
        path = self.widget._current_path
        if not path:
            return
        self.widget._break_service.clear_manual_labels(path)
        self.widget._refresh_manual_label_action()
        self.widget.status_label.setText(
            "Corrections de classe oubliees. Relance l'analyse des slices "
            "pour revenir a la classification automatique."
        )

    def _on_hit_remove_requested(self, hit_index: int) -> None:
        """Retirer une slice la FUSIONNE avec sa voisine de gauche.

        Retirer le marqueur de debut d'une slice, c'est dire « cette coupe
        n'aurait pas du exister » : la precedente reprend donc le territoire
        libere et garde sa classe, au lieu de laisser un trou dans le break.
        """
        result = self.widget._analysis_result
        if result is None:
            return
        ds = next((s for s in result.slices if s.index == hit_index), None)
        if ds is None:
            return

        if len(result.slices) == 1:
            w = self.widget._waveform_widget
            if w is not None:
                w.remove_marker(float(ds.start_s))
            self.widget._break_service.delete_cached(result.source_path)
            self.widget._clear_analysis()
            return
        merged = self.widget._break_service.merge_slice_into_previous(result, int(hit_index))
        if merged is None:
            self.widget.status_label.setText(
                "Fusion impossible : il ne reste qu'une slice."
            )
            return

        w = self.widget._waveform_widget
        if w is not None:
            try:
                if int(hit_index) == 1 and len(result.slices) > 1:
                    w.remove_marker(float(result.slices[1].start_s))
                else:
                    w.remove_marker(float(ds.start_s))
            except Exception:
                pass
        if self.widget._selected_hit_index == hit_index:
            self.widget._selected_hit_index = None
        # Le hit disparait : sa correction de classe n'a plus d'objet et ne
        # doit pas se recoller a un futur hit voisin.
        self.widget._break_service.drop_manual_label(result.source_path, float(ds.start_s))

        neighbour = "la precedente" if int(hit_index) > 1 else "la suivante"
        self._commit_updated_result(
            merged,
            status_message=(
                f"Slice {hit_index} fusionnee avec {neighbour} "
                f"({len(merged.slices)} slices restantes)."
            ),
        )
        self.widget._refresh_manual_label_action()

    def _on_marker_moved(self, from_s: float, to_s: float) -> None:
        """Deplacer un marqueur recale la frontiere des deux slices voisines.

        Les corrections de classe suivent le marqueur, sinon celle posee sur
        l'ancienne position se recollerait au mauvais hit.
        """
        result = self.widget._analysis_result
        if result is None or not result.slices:
            return
        audio_path = result.source_path or self.widget._working_path or self.widget._current_path
        updated = self.widget._break_service.move_slice_boundary(
            result, float(from_s), float(to_s), source_path=audio_path
        )
        if updated is None:
            return
        service = self.widget._break_service
        overrides = service.load_manual_labels(result.source_path)
        moved_label = service._nearest_override_key(overrides, float(from_s))
        if moved_label is not None:
            service.drop_manual_label(result.source_path, float(from_s))
            service.set_manual_label(result.source_path, float(to_s), overrides[moved_label])
        updated = service.apply_manual_labels(updated)
        self._commit_updated_result(
            updated,
            status_message=(
                f"Frontiere deplacee de {from_s:.3f}s a {to_s:.3f}s, "
                "slices voisines reclassees."
            ),
        )

    def _on_marker_added(self, position_s: float) -> None:
        """Un marqueur pose = une slice coupee en deux, reclassees sur place.

        Pas de re-analyse complete : seules les deux moities sont mesurees,
        et la nouvelle slice s'insere au bon rang dans la liste.
        """
        result = self.widget._analysis_result
        if result is None or not result.slices:
            return
        audio_path = result.source_path or self.widget._working_path or self.widget._current_path
        updated = self.widget._break_service.split_slice_at(
            result, float(position_s), source_path=audio_path
        )
        if updated is None:
            return
        new_slice = next(
            (s for s in updated.slices if abs(float(s.start_s) - float(position_s)) < 1e-6),
            None,
        )
        updated = self.widget._break_service.apply_manual_labels(updated)
        label = new_slice.label.replace("_", " ") if new_slice is not None else "?"
        self._commit_updated_result(
            updated,
            status_message=(
                f"Slice ajoutee a {position_s:.3f}s, detectee comme {label} "
                f"({len(updated.slices)} slices)."
            ),
        )

    def _clear_analysis(self) -> None:
        current_preview = self.widget._quantized_preview_path
        if current_preview:
            current_audio = os.path.normcase(
                os.path.normpath(self.widget.app_context.audio_player.current_sample_path or "")
            )
            if current_audio == os.path.normcase(os.path.normpath(current_preview)):
                try:
                    self.widget.app_context.audio_player.clear_audio()
                except Exception:
                    pass
        self._clear_hit_badges()
        self.widget._analysis_result = None
        self.widget._quantized_slices = ()
        self.widget._quantize_request_mode = None
        self.widget._quantized_preview_signature = None
        self.widget._quantized_preview_path = ""
        self.widget._quantized_preview_duration_s = 0.0
        self.widget._pending_cached_result = None
        self.widget._selected_hit_index = None
        self._clear_hits_table()
        self.widget.generator_panel.set_analysis_result(None)
        self.widget._update_header_meta()
        self.widget._update_slices_label()
        self.widget._empty_label.setVisible(True)
        self.widget._hits_scroll.setVisible(False)
        self.widget._refresh_actions()
