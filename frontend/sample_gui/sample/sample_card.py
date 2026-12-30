# -----------------------------------------------------------------------------
# ROLE DANS L'ARCHITECTURE
# - Carte UI d'un sample : metadonnees, actions, playback, waveform inline.
# - Fichier "facade" : centralise les signaux Qt et delegue tout aux controleurs.
#
# CONTROLEURS UTILISES
# - SampleCardUIBuilder     : construction des widgets + styles
# - SampleCardHeaderActions : rename / delete / archive / normalize
# - SampleCardPlayback      : play/pause + slider + label de temps
# - SampleCardWaveform      : bascule et cycle de vie du waveform editor
# - SampleCardMove          : deplacement vers une librairie/dossier
# - SampleCardInteractions  : focus + drag & drop
# - SampleCardSelection     : checkbox + etat visuel
# - SampleCardStatus        : updates simples (nom / duree / badge)
#
# SIGNAUX EMIS
# - deleteSample(id) / renameSample(id, name) / playSample(sample)
# - sampleMoved(id, folder) / newSampleSaved(path)
# - normalizeClicked(id) / selectionChanged(id, bool)
# - removeFromHistory(id) / concatWithPrevious(id) / dismissConcat(id)
# - activated(id) / concatPreviewHoverChanged(...)
#
# LIENS CLES
# - frontend/sample_gui/sample/sample_card_*.py  : controleurs par domaine
# - frontend/sample_gui/sample/sample_list.py    : conteneur parent
# -----------------------------------------------------------------------------

from PySide6.QtCore import Signal, Qt, QEvent, QSettings
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QWidget, QAbstractButton, QLineEdit, QComboBox, QSlider, QMenu
import logging
import os

from backend.models.sample import Sample
from backend.models.AppContext import AppContext
from frontend.sample_gui.sample.sample_card_actions import SampleCardHeaderActions
from frontend.sample_gui.sample.sample_card_interactions import SampleCardInteractions
from frontend.sample_gui.sample.sample_card_move import SampleCardMove
from frontend.sample_gui.sample.sample_card_playback import SampleCardPlayback
from frontend.sample_gui.sample.sample_card_selection import SampleCardSelection
from frontend.sample_gui.sample.sample_card_status import SampleCardStatus
from frontend.sample_gui.sample.sample_card_ui import SampleCardUIBuilder, SHOW_KEY_BADGE_KEY
from frontend.sample_gui.sample.sample_card_waveform import SampleCardWaveform
from frontend.styles import theme

logger = logging.getLogger("sample_card")

class SampleCard(QWidget):
    """Carte UI d'un sample, avec sous-controleurs pour chaque domaine."""

    # ---- Signaux
    deleteSample       = Signal(int)          # emet l'ID du sample a supprimer
    renameSample       = Signal(int, str)     # emet (ID, nouveau nom)
    playSample         = Signal(object)       # emet l'objet Sample a jouer
    sampleMoved        = Signal(int, str)     # emet (ID, nouveau dossier)
    newSampleSaved     = Signal(str)          # emet le path quand on sauvegarde
    normalizeClicked   = Signal(int)          # emet l'ID pour normaliser manuellement
    selectionChanged   = Signal(int, bool)    # nouveau signal : emet (ID du sample, etat coche)
    removeFromHistory  = Signal(int)          # emet l'ID du sample a retirer de l'historique
    concatWithPrevious = Signal(int)          # emet l'ID (sample courant) a concatener avec precedent
    dismissConcat      = Signal(int)          # emet l'ID (sample courant) pour ignorer la concat
    activated          = Signal(int)          # emet l'ID lorsqu'une carte devient l'entree active
    concatPreviewHoverChanged = Signal(
        int, bool, object
    )  # (sample_id, hover_active, prev_id|None)
    findCompatiblesRequested = Signal(int)  # emet l'ID du sample de reference
    openInFoldersRequested  = Signal(str)  # emet le dossier parent pour naviguer

    def __init__(self, sample: Sample, app_context: AppContext, parent=None):
        """
        sample : objet Sample, avec au moins les attributs :
            - id, name (ou filename), created_at, duration.
        """
        super().__init__(parent)

        # ---- Data
        self.app_context = app_context
        self.settings = self.app_context.settings
        self.sample = sample
        self.isRenaming = False
        self.showWaveform = False
        self.wave_edition_widget = None
        self.external_waveform_handler = None

        self.isChecked = False
        self.concat_prev_id = None
        self._concat_candidate_enabled = False

        # self.app_context.audio_player.signals.positionChanged.connect(self.updateSlider)
        self.settings.librariesChanged.connect(self.updateLibraryCombo)
        theme.manager.themeChanged.connect(self._on_theme_changed)
        # Toggle global "afficher la gamme" (import paresseux -> pas de cycle).
        # Methode liee directe : Qt deconnecte auto quand la carte est detruite.
        from frontend.reserve.reserve_prefs import prefs as _reserve_prefs
        _reserve_prefs.showKeyBadgeChanged.connect(self.update_scale_badge)

        # ---- UI + Controllers
        self.init_ui()
        self.playback = SampleCardPlayback(self)
        self.playback.bind()
        self.playback.update_slider()
        self.header_actions = SampleCardHeaderActions(self)
        self.waveform = SampleCardWaveform(self)
        self.mover = SampleCardMove(self)
        self.interactions = SampleCardInteractions(self)
        self.selection = SampleCardSelection(self)
        self.status = SampleCardStatus(self)
        self.status.refresh_display()
        self._build_shortcuts()
        self._set_waveform_shortcuts_enabled(True)
        self.update_scale_badge()

    def init_ui(self):
        """Construit l'UI (widgets + layout) via SampleCardUIBuilder."""
        self.ui_builder = SampleCardUIBuilder(self)
        self.ui_builder.build()
        # Connexion unique du badge — pas de reconnexion dans update_scale_badge()
        self.key_badge.clicked.connect(self._on_key_badge_clicked)

    def _on_theme_changed(self, _name: str):
        SampleCardUIBuilder.restyle(self)
        self.refresh_display()

    def _build_shortcuts(self):
        """Raccourcis actifs seulement quand la carte (ou un enfant) a le focus."""
        self._general_shortcuts = []
        self._waveform_shortcuts = []

        general_bindings = [
            ("Ctrl+R", lambda: self.startRename()),
        ]
        waveform_bindings = [
            ("Ctrl+X", lambda: self._with_wave(lambda w: w._on_cut_shortcut())),
            ("Ctrl+Z", lambda: self._with_wave(lambda w: w.undo())),
            ("Ctrl+Shift+Z", lambda: self._with_wave(lambda w: w.redo())),
            ("Ctrl+S", lambda: self._with_wave(lambda w: w.onSaveClicked())),
            ("Ctrl+L", lambda: self._with_wave(lambda w: w.loop_button.toggle())),
            ("Ctrl+G", lambda: self._with_wave(lambda w: w.toggle_marker_mode(not w.marker_mode))),
            ("Space", lambda: self._with_wave(lambda w: w.pause_or_resume())),
            ("Ctrl+Space", lambda: self._with_wave(lambda w: w.play_from_start())),
            ("Ctrl+E", lambda: self._with_wave(lambda w: w._on_export_shortcut())),
            ("Ctrl+Shift+G", lambda: self._with_wave(lambda w: w.add_markers_to_region())),
        ]

        for bindings, bucket in (
            (general_bindings, self._general_shortcuts),
            (waveform_bindings, self._waveform_shortcuts),
        ):
            for seq, handler in bindings:
                sc = QShortcut(QKeySequence(seq), self)
                sc.setContext(Qt.WidgetWithChildrenShortcut)
                sc.activated.connect(handler)
                bucket.append(sc)

    def _set_waveform_shortcuts_enabled(self, enabled: bool) -> None:
        for shortcut in getattr(self, "_waveform_shortcuts", []):
            shortcut.setEnabled(enabled)

    def _with_wave(self, fn):
        """Helper : si le waveform est ouvert, appelle fn(wave_edition_widget)."""
        if hasattr(self, "wave_edition_widget") and self.wave_edition_widget:
            fn(self.wave_edition_widget)

    # ---- Interactions (focus / drag)
    def mousePressEvent(self, event):
        self.interactions.mouse_press(event)
        self.activated.emit(int(self.sample.id))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.interactions.mouse_move(event):
            return
        super().mouseMoveEvent(event)

    def enterEvent(self, event):
        self.interactions.set_checkbox_revealed(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.interactions.set_checkbox_revealed(self.checkbox.isChecked())
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event):
        # Double-clic uniquement si la cible n'est pas interactive
        # (boutons, slider, selecteurs, inputs).
        child = self.childAt(event.position().toPoint())
        excluded_types = (QAbstractButton, QLineEdit, QComboBox, QSlider)

        # Ne jamais toggler la waveform si le double-clic vient du waveform editor lui-meme,
        # sinon on ferme l'editor pendant des interactions internes.
        if self.showWaveform and child is not None:
            wc = getattr(self, "waveform_container", None)
            if wc is not None and (child is wc or wc.isAncestorOf(child)):
                super().mouseDoubleClickEvent(event)
                return

        # Remonte la hierarchy pour detecter si on est dans un widget interactif.
        w = child
        while w is not None and w is not self:
            if isinstance(w, excluded_types):
                super().mouseDoubleClickEvent(event)
                return
            w = w.parent()

        self.toggleWaveform()
        event.accept()

    def keyPressEvent(self, event):
        # Echappement pour annuler un renommage en cours
        if self.isRenaming and event.key() == Qt.Key.Key_Escape:
            self.cancelRename()
            return

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        # Ouvrir l'emplacement dans l'onglet Dossiers
        folder = os.path.dirname(getattr(self.sample, "path", "") or "")
        if folder:
            open_action = menu.addAction("📂  Ouvrir l'emplacement")
            open_action.triggered.connect(
                lambda: self.openInFoldersRequested.emit(folder)
            )
        # Trouver les compatibles (si gamme detectee)
        if getattr(self.sample, "dominant_note", None):
            scale_label = str(getattr(self.sample, "detected_scale_label", "") or "").strip()
            note = scale_label or self.sample.dominant_note
            compat_action = menu.addAction(f"🎵  Compatibles avec {note}")
            compat_action.triggered.connect(
                lambda: self.findCompatiblesRequested.emit(int(self.sample.id))
            )
        if not menu.isEmpty():
            menu.exec(event.globalPos())

    # ---- Utils
    def get_sample_name(self):
        """Retourne le nom du sample a partir du chemin."""
        return os.path.basename(self.sample.name)
    
    @staticmethod
    def get_folder_name(path):
        """Retourne le nom du dernier dossier dans le chemin."""
        return os.path.basename(os.path.dirname(path))

    # ---- Header actions
    def name_label_double_click(self, event):
        self.startRename()

    def startRename(self):
        self.header_actions.start_rename()

    def cancelRename(self):
        self.header_actions.cancel_rename()

    def submitRename(self):
        self.header_actions.submit_rename()

    def toggleWaveform(self):
        if callable(self.external_waveform_handler):
            self.external_waveform_handler(self.sample)
            return
        self.waveform.toggle()

    def set_external_waveform_handler(self, handler):
        self.external_waveform_handler = handler
        self._set_waveform_shortcuts_enabled(not callable(handler))
        if hasattr(self, "waveform_button"):
            self.waveform_button.setToolTip(
                "Ouvrir dans le labo" if callable(handler) else "Afficher le waveform"
            )

    def confirmDelete(self):
        self.header_actions.confirm_delete()

    def onArchiveClicked(self):
        self.header_actions.archive()

    def onConcatWithPreviousClicked(self):
        self.concatWithPrevious.emit(self.sample.id)

    def onDismissConcatClicked(self):
        self.dismissConcat.emit(self.sample.id)

    def setConcatCandidate(self, enabled: bool, prev_sample_id=None):
        old_prev = self.concat_prev_id
        self.concat_prev_id = prev_sample_id if enabled else None
        self._concat_candidate_enabled = bool(enabled)
        self.concat_button.setVisible(enabled)
        self.concat_cancel_button.setVisible(enabled)
        if not enabled and old_prev is not None:
            self.concatPreviewHoverChanged.emit(self.sample.id, False, old_prev)
        if enabled and prev_sample_id is not None:
            self.concat_button.setToolTip(
                f"Concatener ce sample apres le sample #{prev_sample_id}"
            )
        else:
            self.concat_button.setToolTip("Concatener avec le sample precedent")
        self._apply_responsive_row()

    def setNormalizationLocked(self, locked: bool):
        self.normalize_button.setEnabled(not locked)

    def setConcatPreviewActive(self, active: bool):
        self.setProperty("concatPreview", active)
        self.style().unpolish(self)
        self.style().polish(self)

    # ---- Playback
    def togglePlay(self):
        self.playback.toggle_play()

    def seekAudio(self, value):
        self.playback.seek_audio(value)

    def updateSlider(self):
        self.playback.update_slider()

    def onRenameSuccess(self, sample_id, old_path, new_path):
        self.header_actions.on_rename_success(sample_id, old_path, new_path)

    def onRenameError(self, sample_id, error_msg):
        self.header_actions.on_rename_error(sample_id, error_msg)

    # ---- Status / metadata
    def refresh_display(self):
        self.status.refresh_display()

    def update_scale_badge(self) -> None:
        """Met a jour le badge gamme (KeyBadge) a partir du sample courant."""
        badge = getattr(self, "key_badge", None)
        if badge is None:
            return
        note = str(getattr(self.sample, "dominant_note", "") or "").strip()
        detected_scale = str(getattr(self.sample, "detected_scale_label", "") or "").strip()
        detected_kind = str(getattr(self.sample, "detected_scale_kind", "") or "").strip()
        confidence = getattr(self.sample, "scale_confidence", None)
        if note:
            badge.setText(note)
            tooltip_prefix = "Gamme detectee" if detected_kind == "scale" else "Note dominante"
            tooltip_label = detected_scale or note
            confidence_suffix = (
                f" ({float(confidence):.0%})"
                if confidence is not None
                else ""
            )
            badge.setToolTip(
                f"{tooltip_prefix} : {tooltip_label}{confidence_suffix}\n"
                "Cliquer pour trouver les samples compatibles"
            )
            # Visible uniquement si le toggle global "afficher la gamme" est actif.
            show = QSettings("SampleRod", "Main").value(
                SHOW_KEY_BADGE_KEY, False, type=bool
            )
            badge.setVisible(bool(show))
        else:
            badge.setText("")
            badge.setToolTip("")
            badge.setVisible(False)
        self._apply_responsive_row()

    def _on_key_badge_clicked(self) -> None:
        """Emet findCompatiblesRequested quand on clique le badge de gamme."""
        self.findCompatiblesRequested.emit(int(self.sample.id))

    def event(self, e):
        # Reconstruit le tooltip juste avant son affichage (etat/duree a jour).
        if e.type() == QEvent.Type.ToolTip:
            SampleCardUIBuilder._refresh_tooltip(self)
        return super().event(e)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive_row()

    def _apply_responsive_row(self):
        if not hasattr(self, "playback"):
            return
        width = self.width()
        entry = self.playback._entry()
        actionable = bool(entry and str(getattr(entry.status, "value", entry.status)) != "normal")
        # Never use a fixed *minimum* based on the previous card width: a
        # scroll-area layout otherwise grows to that minimum and cannot shrink.
        # Short names take only their measured width; long ones yield to seek.
        full_name = str(self.sample.name)
        checkbox_width = self.checkbox.sizeHint().width() + 6 if not self.checkbox.isHidden() else 0
        natural_name = self.name_label.fontMetrics().horizontalAdvance(full_name) + checkbox_width + 10
        self.length_label.setVisible(width >= 280)
        show_key = QSettings("SampleRod", "Main").value(SHOW_KEY_BADGE_KEY, False, type=bool)
        self.key_badge.setVisible(bool(show_key and getattr(self.sample, "dominant_note", None) and not actionable))
        self.status_label.setVisible(actionable)
        self.status_label.setToolTip(entry.status_label if actionable else "")
        self.key_slot.setFixedWidth(68 if width < 330 else 74)
        self.key_slot.setVisible(actionable or bool(show_key))
        self.playback_slider.setVisible(True)
        compact_concat = self._concat_candidate_enabled and width < 400
        self.concat_button.setVisible(self._concat_candidate_enabled and not compact_concat)
        self.concat_cancel_button.setVisible(self._concat_candidate_enabled and not compact_concat)
        self.concat_menu_action.setVisible(compact_concat)
        self.dismiss_concat_menu_action.setVisible(compact_concat)
        # Allocate the title out of the remaining width after reserving the
        # actual right column and a 48px seek control. QSizePolicy alone gives
        # it too little space on some Qt styles (even short names elided).
        margins = self.layout().contentsMargins()
        controls = [self.play_button, self.length_label, self.key_slot,
                    self.options_button, self.concat_button, self.concat_cancel_button]
        visible_controls = [control for control in controls if not control.isHidden()]
        fixed = sum(control.width() for control in visible_controls)
        spacing = self._row_layout.spacing() * (len(visible_controls) + 1)
        available = max(30, width - margins.left() - margins.right() - fixed - spacing - 48)
        target = max(30, min(260, int(width * .43), natural_name, available))
        self.name_slot.setMinimumWidth(30)
        self.name_slot.setMaximumWidth(target)
        self.name_slot.setMinimumWidth(target)
        if getattr(self, "isRenaming", False):
            self.playback_slider.hide()
            self.length_label.hide()
            self.key_slot.hide()
            self.concat_button.hide()
            self.concat_cancel_button.hide()
            self.name_slot.setMinimumWidth(30)
            self.name_slot.setMaximumWidth(16777215)
        self.name_label.setText(full_name)
        self.name_label.setToolTip(full_name)

    # ---- Move / combobox
    def move_sample(self, index: int):
        self.mover.move_sample(index)

    def onMoveSuccess(self, sample_id, new_dir):
        self.mover.on_move_success(sample_id, new_dir)

    def onDurationChanged(self, sample_id, new_duration):
        self.status.on_duration_changed(sample_id, new_duration)

    # ---- Focus hooks
    def focusInEvent(self, event):
        self.interactions.focus_in(event)
        self.activated.emit(int(self.sample.id))
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.interactions.focus_out(event)

    def eventFilter(self, watched, event):
        if watched is getattr(self, "concat_button", None):
            if event.type() == QEvent.Type.Enter and self.concat_prev_id is not None:
                self.concatPreviewHoverChanged.emit(
                    self.sample.id, True, self.concat_prev_id
                )
            elif event.type() == QEvent.Type.Leave and self.concat_prev_id is not None:
                self.concatPreviewHoverChanged.emit(
                    self.sample.id, False, self.concat_prev_id
                )
        if hasattr(self, "interactions") and self.interactions.event_filter(watched, event):
            return True
        return super().eventFilter(watched, event)

    # ---- Normalize
    def onNormalizeButtonClicked(self):
        self.header_actions.normalize_clicked()

    def indicateNormalizationStarted(self):
        self.header_actions.indicate_normalization_started()

    def indicateNormalizationFinished(self):
        self.header_actions.indicate_normalization_finished()

    def indicateNormalizationError(self, message: str):
        self.header_actions.indicate_normalization_error(message)

    # ---- Selection
    def onCheckboxToggled(self, checked: bool):
        self.selection.on_checkbox_toggled(checked)

    # ---- Libraries
    def updateLibraryCombo(self, libs: list):
        self.mover.update_library_combo(libs)
