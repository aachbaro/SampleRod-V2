# -----------------------------------------------------------------------------
# ROLE DANS L'ARCHITECTURE
# - Le PLATEAU DES ARTEFACTS, en bas de l'onglet Labo : la liste de tout ce
#   que les outils ont produit (slices, stems, breaks...), avec pour chaque
#   ligne : lecture/pause, curseur de position, suppression, et menu complet.
# - C'est aussi un point de DEPART de glisser-deposer : on peut tirer un
#   artefact vers un dossier, la Reserve, le Compositeur... Un drag de travail
#   reste non destructif ; seul le protocole explicite du Bin retire la fiche.
#
# CLASSES ET FONCTIONS (sommaire)
# - _fmt_ms()     : millisecondes -> "M:SS" ou "X.Xs".
# - ArtifactTrayRow (QWidget) : une ligne du plateau
#   - signaux : previewRequested, saveRequested, openRequested,
#     seekRequested, removeRequested(id, supprimer_fichier?).
#   - _build_ui()  : play, nom prioritaire, ligne contextuelle, slider, menu.
#   - refresh()    : remet la ligne en accord avec la fiche (tooltip riche).
#   - set_playing()/update_position()/_reset_position()/_apply_play_state():
#     suivi visuel de la lecture.
#   - _on_slider_moved() : demande de saut de position pendant le drag.
#   - mouseDoubleClickEvent() : double-clic = ouvrir dans Waveform.
#   - mousePress/MoveEvent + _start_drag() : drag du fichier vers une cible
#     externe (avec suppression de la source selon le resultat du drop).
#   - contextMenuEvent() : menu clic-droit (lire, ouvrir, sauvegarder,
#     révéler dans le dossier, retirer du plateau).
# - ArtifactTrayWidget (QWidget) : le plateau complet
#   - signaux : saveArtifactRequested, openArtifactRequested (vers LaboWidget).
#   - _build_ui()/_toggle_expand() : en-tete repliable + liste.
#   - upsert_artifact()/set_artifacts()/artifact() : gestion des lignes.
#   - _on_remove_requested() : retire la ligne (et le fichier si demande).
#   - _toggle_preview()/_on_seek_requested() : adaptateurs minces vers le
#     controleur de preview Artefacts partage par la session.
#   - _update_count()/_apply_styles().
#
# LIENS CLES
# - frontend/labo/labo_widget.py : cree le plateau et traite save/open.
# - backend/models/AppContext.py : AudioPlayer (lecteur partage).
# -----------------------------------------------------------------------------

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QPoint, QSize, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QDrag
from frontend.dragdrop import (
    DragKind, DragPayload, DropAcceptance, DropAction,
    describe_drop, drag_controller, drag_preview_pixmap, drag_session,
    payload_from_mime,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QGridLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QToolButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from frontend.custom_widgets import CustomSlider

from frontend.styles import theme
from frontend.ui import themed_icon
from frontend.ui.icon_button import IconButton

from .audio_drop import can_accept_audio_drop, has_supported_audio_drop, resolve_audio_drop_paths
from .artifact_store import ensure_lab_artifact_store
from .artifacts.creation import ArtifactCreationService
from .artifacts.preview import ensure_artifact_preview
from .artifacts.mutations import ensure_artifact_mutations
from .artifacts.drag import ArtifactDragBuilder
from .artifacts.formatters import (
    format_artifact_duration,
    format_artifact_secondary_line,
    format_artifact_tooltip,
)
from .lab_artifact import (
    LabArtifact,
    artifact_file_path,
)


def _fmt_ms(ms: float) -> str:
    """Format milliseconds → M:SS ou X.Xs."""
    secs = max(0.0, ms / 1000.0)
    if secs >= 60:
        m = int(secs) // 60
        s = int(secs) % 60
        return f"{m}:{s:02d}"
    return f"{secs:.1f}s"


def _payload_is_existing_artifact(payload: DragPayload | None, artifact_ids) -> bool:
    """Vrai pour un artefact redéposé dans un plateau qui le contient déjà."""
    known = set(artifact_ids)
    return bool(
        payload is not None
        and payload.kind is DragKind.ARTIFACT
        and any(item.item_id in known for item in payload.items if item.item_id)
    )



class ArtifactTrayRow(QWidget):
    """Carte compacte : lecture, nom prioritaire, contexte et menu."""

    CARD_HEIGHT = 58

    previewRequested = Signal(str)
    saveRequested = Signal(str)
    openRequested = Signal(str)
    seekRequested = Signal(str, float)    # artifact_id, pos_ms
    removeRequested = Signal(str, bool)   # artifact_id, delete_from_disk

    def __init__(self, artifact: LabArtifact, app_context, parent=None):
        super().__init__(parent)
        self.artifact = artifact
        self.app_context = app_context
        self._drag_start_pos: QPoint | None = None
        self._drag_blocked_by_child = False
        self._playing = False
        self._active = False
        self._paused = False
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        self.setObjectName("ArtifactTrayRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # Hauteur stable dans les trois régimes : aucune carte ne se fait
        # rogner lorsque le slider apparaît ou disparaît.
        self.setFixedHeight(self.CARD_HEIGHT)

        layout = QGridLayout(self)
        layout.setContentsMargins(7, 5, 6, 5)
        layout.setHorizontalSpacing(7)
        layout.setVerticalSpacing(1)

        # ── Bouton play / pause ──────────────────────────────────────────
        self.play_button = QPushButton("▶")
        self.play_button.setObjectName("ArtifactPlayBtn")
        self.play_button.setFixedSize(24, 24)
        self.play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_button.clicked.connect(
            lambda: self.previewRequested.emit(self.artifact.artifact_id)
        )

        # ── Nom (tronqué, tooltip = métas complètes) ─────────────────────
        self.name_label = QLabel("")
        self.name_label.setObjectName("ArtifactName")
        self.name_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.name_label.setMinimumWidth(0)
        self.name_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.name_label.setToolTip("Double-clique pour renommer l'artefact")
        self.name_label.mouseDoubleClickEvent = self._on_name_double_click  # type: ignore[assignment]

        self.secondary_label = QLabel("")
        self.secondary_label.setObjectName("ArtifactSecondary")
        self.secondary_label.setMinimumWidth(0)

        # ── Slider de lecture (même logique que les sample cards) ─────────
        self.slider = CustomSlider(Qt.Orientation.Horizontal)
        self.slider.setObjectName("ArtifactSlider")
        self.slider.setRange(0, 1000)
        self.slider.setValue(0)
        self.slider.setEnabled(False)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.sliderMoved.connect(self._on_slider_moved)

        # ── Temps ────────────────────────────────────────────────────────
        self.time_label = QLabel("—")
        self.time_label.setObjectName("ArtifactTime")
        self.time_label.setFixedWidth(44)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.menu_button = QToolButton()
        self.menu_button.setIcon(themed_icon("dots-vertical", 14))
        self.menu_button.setObjectName("ArtifactMenuBtn")
        self.menu_button.setText("")
        self.menu_button.setFixedSize(24, 24)
        self.menu_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.menu_button.setToolTip("Actions")
        theme.manager.themeChanged.connect(self._refresh_menu_icon)
        self.menu_button.clicked.connect(self._show_actions_menu)

        self._drag_excluded_widgets = (self.play_button, self.slider, self.menu_button)
        for widget in self._drag_excluded_widgets:
            widget.installEventFilter(self)

        layout.addWidget(self.play_button, 0, 0, 2, 1)
        layout.addWidget(self.name_label, 0, 1)
        layout.addWidget(self.menu_button, 0, 3, 2, 1)
        layout.addWidget(self.secondary_label, 1, 1)
        layout.addWidget(self.time_label, 1, 2)
        layout.addWidget(self.slider, 2, 1, 1, 2)
        layout.setColumnStretch(1, 1)

        self._update_compact_layout()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_compact_layout()
        self._refresh_display_name()

    def eventFilter(self, watched, event):
        if watched in getattr(self, "_drag_excluded_widgets", ()):
            if event.type() == QEvent.Type.MouseButtonPress:
                self._drag_blocked_by_child = True
                self._drag_start_pos = None
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self._drag_blocked_by_child = False
                self._drag_start_pos = None
        return super().eventFilter(watched, event)

    def _update_compact_layout(self) -> None:
        """Conserve une carte complète en sacrifiant les infos secondaires."""
        width = self.width()
        regime = "large" if width >= 500 else "medium" if width >= 330 else "narrow"
        self.setProperty("layoutRegime", regime)
        # Le seek rapide est une action primaire du plateau : la barre reste
        # disponible même en largeur étroite, sans modifier la hauteur.
        self.slider.setVisible(True)
        self.time_label.setVisible(regime != "narrow")
        self.secondary_label.setText(format_artifact_secondary_line(
            self.artifact,
            include_detail=regime != "narrow",
            include_duration=False,
        ))

    def _refresh_display_name(self) -> None:
        available = max(20, self.name_label.width() - 4)
        self.name_label.setText(
            self.name_label.fontMetrics().elidedText(
                self.artifact.display_name,
                Qt.TextElideMode.ElideRight,
                available,
            )
        )

    # ------------------------------------------------------------------
    # Mise à jour des données

    def refresh(self) -> None:
        """Met la ligne en accord avec la fiche de l'artefact.

        Met a jour nom (tronque avec "..." si trop long), contexte, bornes du
        slider, tooltip detaille, et desactive lecture/slider si le fichier
        audio n'existe plus.
        """
        artifact = self.artifact
        active_path = artifact_file_path(artifact)
        # Nom élisionné
        self._refresh_display_name()
        self._update_compact_layout()

        # Slider range
        duration_ms = int((artifact.duration or 0.0) * 1000)
        self.slider.setRange(0, max(1, duration_ms))
        if not self._playing:
            self.slider.blockSignals(True)
            self.slider.setValue(0)
            self.slider.blockSignals(False)
            self.time_label.setText(format_artifact_duration(artifact.duration) or "—")

        # Tooltip riche
        tooltip = format_artifact_tooltip(artifact)
        self.setToolTip(tooltip)
        self.name_label.setToolTip(tooltip)

        has_file = bool(active_path and os.path.isfile(active_path))
        self.play_button.setEnabled(has_file)
        self.slider.setEnabled(has_file)
        self._apply_play_state()

    # ------------------------------------------------------------------
    # État lecture

    def set_preview_state(self, active: bool, playing: bool, paused: bool = False) -> None:
        was_active = self._active
        self._active = bool(active)
        self._playing = bool(active and playing)
        self._paused = bool(active and paused)
        if was_active and not self._active:
            self._reset_position()
        self._apply_play_state()

    def set_playing(self, playing: bool) -> None:
        """Adaptateur historique conservé pour les tests et appels existants."""
        self.set_preview_state(bool(playing), bool(playing), False)

    def update_position(self, pos_ms: float) -> None:
        duration_ms = self.slider.maximum()
        if duration_ms <= 0:
            return
        self.slider.blockSignals(True)
        self.slider.setValue(int(min(max(0, pos_ms), duration_ms)))
        self.slider.blockSignals(False)
        self.time_label.setText(_fmt_ms(pos_ms))

    def _reset_position(self) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(0)
        self.slider.blockSignals(False)
        duration_ms = self.slider.maximum()
        self.time_label.setText(_fmt_ms(duration_ms) if duration_ms > 0 else "—")

    def _refresh_menu_icon(self, *_):
        self.menu_button.setIcon(themed_icon("dots-vertical", 14))

    def _apply_play_state(self) -> None:
        self.play_button.setText("⏸" if self._playing else "▶")
        self.setProperty("previewActive", self._active)
        self.style().unpolish(self)
        self.style().polish(self)

    # ------------------------------------------------------------------
    # Slider seek


    def _on_slider_moved(self, value: int) -> None:
        """Seek en temps réel pendant le drag du handle."""
        self.seekRequested.emit(self.artifact.artifact_id, float(value))


    # ------------------------------------------------------------------
    # Souris / drag-and-drop non destructif

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.openRequested.emit(self.artifact.artifact_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._drag_blocked_by_child:
            self._drag_start_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            event.buttons() & Qt.MouseButton.LeftButton
            and not self._drag_blocked_by_child
            and self._drag_start_pos is not None
            and (event.position().toPoint() - self._drag_start_pos).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            self._start_drag()
            self._drag_start_pos = None
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def _build_actions_menu(self) -> QMenu:
        path = artifact_file_path(self.artifact)
        menu = QMenu(self)
        preview_label = "Stopper l'écoute" if self._playing else "Lire"
        preview_action = menu.addAction(preview_label)
        open_action = menu.addAction("Ouvrir dans Waveform")
        rename_action = menu.addAction("Renommer l'artefact")
        save_action = menu.addAction("Sauvegarder sous…")
        reveal_action = menu.addAction("Révéler dans le dossier")
        menu.addSeparator()
        delete_action = menu.addAction("Retirer du plateau")

        if not path or not os.path.isfile(path):
            preview_action.setEnabled(False)
            open_action.setEnabled(False)
            save_action.setEnabled(False)
            reveal_action.setEnabled(False)

        menu.setProperty("artifactActions", {
            "preview": preview_action, "open": open_action, "rename": rename_action,
            "save": save_action, "reveal": reveal_action, "remove": delete_action,
        })
        menu.triggered.connect(lambda action: self._handle_menu_action(action, menu))
        return menu

    def _handle_menu_action(self, action, menu: QMenu) -> None:
        actions = menu.property("artifactActions") or {}
        path = artifact_file_path(self.artifact)
        preview_action = actions.get("preview")
        open_action = actions.get("open")
        rename_action = actions.get("rename")
        save_action = actions.get("save")
        reveal_action = actions.get("reveal")
        delete_action = actions.get("remove")
        if action is preview_action:
            self.previewRequested.emit(self.artifact.artifact_id)
        elif action is open_action:
            self.openRequested.emit(self.artifact.artifact_id)
        elif action is rename_action:
            self._prompt_rename()
        elif action is save_action:
            self.saveRequested.emit(self.artifact.artifact_id)
        elif action is reveal_action and path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))
        elif action is delete_action:
            self.removeRequested.emit(self.artifact.artifact_id, True)

    def _show_actions_menu(self) -> None:
        menu = self._build_actions_menu()
        menu.exec(self.menu_button.mapToGlobal(self.menu_button.rect().bottomRight()))

    def contextMenuEvent(self, event) -> None:
        self._build_actions_menu().exec(event.globalPos())

    def _on_name_double_click(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._prompt_rename()
            event.accept()
            return
        event.ignore()

    def _prompt_rename(self) -> None:
        current_name = str(self.artifact.display_name or "").strip()
        new_name, accepted = QInputDialog.getText(
            self,
            "Renommer l'artefact",
            "Nouveau nom :",
            text=current_name,
        )
        if not accepted:
            return
        new_name = str(new_name or "").strip()
        if not new_name or new_name == current_name:
            return
        store = ensure_lab_artifact_store(self.app_context) if self.app_context is not None else None
        if store is None:
            return
        ensure_artifact_mutations(self.app_context, store).rename_display(
            self.artifact.artifact_id, new_name,
        )

    def _start_drag(self) -> None:
        """Demarre le glisser-deposer du fichier de l'artefact.

        Le builder Phase E produit les MIME compatibles. La négociation Qt ne
        déclenche ici aucune mutation du store ni du fichier.
        """
        drag_data = ArtifactDragBuilder().build(self.artifact)
        if drag_data is None:
            return
        drag = QDrag(self)
        drag.setMimeData(drag_data.mime)
        drag.setPixmap(drag_preview_pixmap(drag_data.payload))
        with drag_session(drag_data.payload):
            # Une action Qt décrit la négociation OS, jamais l'autorisation
            # métier de retirer l'artefact. Seul le Bin finalise MOVE_TO_BIN.
            drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction)


# ======================================================================
# Conteneur principal
# ======================================================================

class ArtifactTrayWidget(QWidget):
    """Le plateau complet : en-tete repliable + liste des artefacts."""

    saveArtifactRequested = Signal(str)
    openArtifactRequested = Signal(str)
    removeArtifactRequested = Signal(str, bool)

    def __init__(self, app_context, parent=None):
        super().__init__(parent)
        self.app_context = app_context
        self._rows: dict[str, tuple[QListWidgetItem, ArtifactTrayRow]] = {}
        self._expanded = True
        self._build_ui()
        self._update_count()
        self._update_content_visibility()
        self._drop_target_id = f"artifacts:{id(self)}"
        drag_controller().register_target(
            self._drop_target_id, self.list_widget.viewport(),
            self._drop_acceptance,
        )
        self._preview_controller = ensure_artifact_preview(self.app_context)
        self._preview_owner_id = f"artifact-tray:{id(self)}"
        self._preview_controller.attach_renderer(
            self._preview_owner_id,
            self,
            active=self._on_preview_active,
            position=self._on_preview_position,
            state=self._on_preview_state,
            stopped=self._on_preview_stopped,
        )
        theme.manager.themeChanged.connect(lambda *_: self._apply_styles())

    def _build_ui(self) -> None:
        self.setObjectName("ArtifactTrayRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAcceptDrops(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 8)
        layout.setSpacing(6)

        # ── En-tête ────────────────────────────────────────────────────
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(5)

        self.toggle_btn = QPushButton("▼")
        self.toggle_btn.setObjectName("ArtifactToggleBtn")
        self.toggle_btn.setFixedSize(16, 16)
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.setToolTip("Réduire / développer")
        self.toggle_btn.clicked.connect(self._toggle_expand)

        self.title_label = QLabel("Artefacts")
        self.title_label.setObjectName("ArtifactTrayTitle")

        self.count_label = QLabel("0")
        self.count_label.setObjectName("ArtifactTrayCount")

        header.addWidget(self.toggle_btn)
        header.addWidget(self.title_label)
        header.addStretch(1)
        header.addWidget(self.count_label)

        # ── Liste ───────────────────────────────────────────────────────
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("ArtifactTrayList")
        self.list_widget.setSpacing(3)
        self.list_widget.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.list_widget.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.list_widget.setAcceptDrops(True)
        self.list_widget.viewport().setAcceptDrops(True)
        self.list_widget.installEventFilter(self)
        self.list_widget.viewport().installEventFilter(self)

        self.empty_label = QLabel(
            "Aucun artefact\n\nGlissez ici un sample ou envoyez\nun résultat depuis un module."
        )
        self.empty_label.setObjectName("ArtifactEmptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setAcceptDrops(True)
        self.empty_label.installEventFilter(self)

        layout.addLayout(header)
        layout.addWidget(self.list_widget, 1)
        layout.addWidget(self.empty_label, 1)

        self._apply_styles()

    def eventFilter(self, watched, event):
        if watched in {self.list_widget, self.list_widget.viewport(), self.empty_label}:
            if event.type() == QEvent.Type.DragEnter:
                return self._handle_drag_enter(event)
            if event.type() == QEvent.Type.DragMove:
                return self._handle_drag_move(event)
            if event.type() == QEvent.Type.Drop:
                return self._handle_drop(event)
            if event.type() == QEvent.Type.DragLeave:
                drag_controller().leave_target(self._drop_target_id)
        return super().eventFilter(watched, event)

    def dragEnterEvent(self, event) -> None:
        if self._handle_drag_enter(event):
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if self._handle_drag_move(event):
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        if self._handle_drop(event):
            return
        super().dropEvent(event)

    # ------------------------------------------------------------------
    # Collapse / expand

    def _toggle_expand(self) -> None:
        self._expanded = not self._expanded
        self._update_content_visibility()
        self.toggle_btn.setText("▼" if self._expanded else "▶")

    def _update_content_visibility(self) -> None:
        has_rows = bool(self._rows)
        self.list_widget.setVisible(self._expanded and has_rows)
        self.empty_label.setVisible(self._expanded and not has_rows)

    # ------------------------------------------------------------------
    # Gestion des artefacts

    def upsert_artifact(self, artifact: LabArtifact) -> None:
        """Ajoute une ligne pour l'artefact, ou met a jour l'existante."""
        row_data = self._rows.get(artifact.artifact_id)
        if row_data is None:
            item = QListWidgetItem(self.list_widget)
            row = ArtifactTrayRow(artifact, self.app_context, self.list_widget)
            row.previewRequested.connect(self._toggle_preview)
            row.saveRequested.connect(self.saveArtifactRequested.emit)
            row.openRequested.connect(self.openArtifactRequested.emit)
            row.seekRequested.connect(self._on_seek_requested)
            row.removeRequested.connect(self._on_remove_requested)
            item.setSizeHint(QSize(0, ArtifactTrayRow.CARD_HEIGHT))
            self.list_widget.addItem(item)
            self.list_widget.setItemWidget(item, row)
            self._rows[artifact.artifact_id] = (item, row)
        else:
            item, row = row_data
            row.artifact = artifact
            row.refresh()
            item.setSizeHint(QSize(0, ArtifactTrayRow.CARD_HEIGHT))
        self._update_count()
        self._update_content_visibility()
        self._sync_preview_state()

    def set_artifacts(self, artifacts: list[LabArtifact]) -> None:
        """Remplace tout le contenu du plateau par la liste donnee."""
        self.list_widget.clear()
        self._rows.clear()
        for artifact in artifacts:
            self.upsert_artifact(artifact)
        self._update_count()
        self._update_content_visibility()

    def artifact(self, artifact_id: str) -> LabArtifact | None:
        """Retrouve la fiche d'un artefact affiche (None si absent)."""
        row_data = self._rows.get(artifact_id)
        return row_data[1].artifact if row_data else None

    def remove_artifact(self, artifact_id: str) -> None:
        """Retire une ligne deja supprimee du store central."""
        row_data = self._rows.pop(artifact_id, None)
        if row_data:
            item, _ = row_data
            row_idx = self.list_widget.row(item)
            if row_idx >= 0:
                self.list_widget.takeItem(row_idx)
        self._update_count()
        self._update_content_visibility()

    # ------------------------------------------------------------------
    # Suppression

    def _on_remove_requested(self, artifact_id: str, delete_from_disk: bool) -> None:
        """Relaye la suppression vers l'orchestrateur / le store central."""
        self.removeArtifactRequested.emit(artifact_id, delete_from_disk)

    def _handle_drag_enter(self, event) -> bool:
        mime = event.mimeData()
        if self._is_existing_artifact_drag(mime):
            event.ignore()
            return True
        if not has_supported_audio_drop(mime):
            return False
        if not can_accept_audio_drop(
            mime,
            sample_path_lookup=self._path_for_sample_id,
            artifact_path_lookup=self._path_for_artifact_id,
        ):
            return False
        event.acceptProposedAction()
        drag_controller().enter_target(self._drop_target_id, mime)
        return True

    def _handle_drag_move(self, event) -> bool:
        return self._handle_drag_enter(event)

    def _handle_drop(self, event) -> bool:
        drag_controller().finish_drag()
        if self._is_existing_artifact_drag(event.mimeData()):
            # Un depot sur le plateau qui contient deja cet artefact est un
            # no-op. Il doit rester refuse pour que QDrag renvoie IgnoreAction
            # et que la ligne source ne supprime pas l'original.
            event.ignore()
            return True
        paths = self._paths_from_mime(event.mimeData())
        if not paths:
            return False
        store = ensure_lab_artifact_store(self.app_context) if self.app_context is not None else None
        if store is None:
            return False
        payload = payload_from_mime(event.mimeData())
        if payload is not None and event.mimeData().hasFormat(
            "application/x-samplerod-drag-v1"
        ):
            imported = list(ArtifactCreationService(store).from_drag_payload(
                payload, resolved_paths=paths, origin="artifact_tray_drop",
            ).artifacts)
        else:
            imported = store.import_paths(paths, origin="artifact_tray_drop")
        if not imported:
            return False
        event.acceptProposedAction()
        return True

    def _drop_acceptance(self, payload: DragPayload) -> DropAcceptance:
        if _payload_is_existing_artifact(payload, self._rows):
            return DropAcceptance.reject("Artefact déjà présent")
        return DropAcceptance.accept(
            DropAction.CREATE_ARTIFACT,
            describe_drop(DropAction.CREATE_ARTIFACT, payload),
        )

    def _is_existing_artifact_drag(self, mime) -> bool:
        return _payload_is_existing_artifact(payload_from_mime(mime), self._rows)

    def _paths_from_mime(self, mime) -> list[str]:
        return resolve_audio_drop_paths(
            mime,
            sample_path_lookup=self._path_for_sample_id,
            artifact_path_lookup=self._path_for_artifact_id,
        )

    def _path_for_sample_id(self, sample_id: int) -> str | None:
        samples = self.app_context.sample_store.get_cached()
        sample = next((item for item in samples if int(getattr(item, "id", -1)) == int(sample_id)), None)
        path = getattr(sample, "path", "") if sample is not None else ""
        return str(path or "") or None

    def _path_for_artifact_id(self, artifact_id: str) -> str | None:
        store = ensure_lab_artifact_store(self.app_context) if self.app_context is not None else None
        return store.resolve_path(artifact_id) if store is not None else None

    # ------------------------------------------------------------------
    # Lecture

    def _toggle_preview(self, artifact_id: str) -> None:
        """Adaptateur historique vers l'autorité de preview de session."""
        artifact = self.artifact(artifact_id)
        if artifact is not None:
            self._preview_controller.play_pause(artifact)

    def _on_seek_requested(self, artifact_id: str, pos_ms: float) -> None:
        """Saute a la position demandee (drag du slider d'une ligne)."""
        artifact = self.artifact(artifact_id)
        if artifact is None:
            return
        self._preview_controller.seek(artifact, int(pos_ms))

    def _is_playing(self, artifact: LabArtifact) -> bool:
        """Vrai si le lecteur partage joue actuellement CE fichier."""
        return self._preview_controller.is_active(artifact) and bool(
            getattr(self.app_context.audio_player, "is_playing", False)
        )

    def _sync_preview_state(self) -> None:
        """Adaptateur historique : le polling appartient désormais au contrôleur."""
        self._preview_controller.sync_now()

    def _on_preview_active(self, artifact) -> None:
        for _, row in self._rows.values():
            active = bool(artifact is not None and self._preview_controller.is_active(row.artifact))
            row.set_preview_state(active, active and bool(
                getattr(self.app_context.audio_player, "is_playing", False)
            ), active and bool(getattr(self.app_context.audio_player, "is_paused", False)))

    def _on_preview_position(self, artifact, pos_ms: int) -> None:
        if artifact is None:
            return
        for _, row in self._rows.values():
            if self._preview_controller.is_active(row.artifact):
                row.update_position(pos_ms)

    def _on_preview_state(self, artifact, playing: bool, paused: bool) -> None:
        for _, row in self._rows.values():
            active = bool(artifact is not None and self._preview_controller.is_active(row.artifact))
            row.set_preview_state(active, bool(active and playing), bool(active and paused))

    def _on_preview_stopped(self, _artifact) -> None:
        for _, row in self._rows.values():
            row.set_preview_state(False, False, False)

    # ------------------------------------------------------------------
    # Compteur

    def _update_count(self) -> None:
        count = len(self._rows)
        self.count_label.setText(f"{count} artefact{'s' if count != 1 else ''}")

    # ------------------------------------------------------------------
    # Styles

    def _apply_styles(self) -> None:
        p = theme.manager.p
        integrated = IconButton._integrated_da()
        self.setStyleSheet(
            f"""
            QWidget#ArtifactTrayRoot {{
                background: {"transparent" if integrated else p.BG_MEDIUM};
                border: {"none" if integrated else f"1px solid {p.BORDER_LIGHT}"};
                border-radius: 10px;
            }}
            QLabel#ArtifactTrayTitle {{
                color: {p.TEXT};
                font-size: 12px;
                font-weight: 600;
            }}
            QLabel#ArtifactTrayCount {{
                color: {p.TEXT_MUTED};
                font-size: 11px;
            }}
            QPushButton#ArtifactToggleBtn {{
                background: transparent;
                color: {p.TEXT_MUTED};
                border: none;
                border-radius: 4px;
                font-size: 8px;
                padding: 0;
            }}
            QPushButton#ArtifactToggleBtn:hover {{
                background: {p.BG_HOVER};
                color: {p.TEXT};
            }}
            QListWidget#ArtifactTrayList {{
                background: transparent;
                border: none;
                outline: none;
            }}
            QListWidget#ArtifactTrayList::item {{
                border: none;
                background: transparent;
                padding: 0;
            }}
            QWidget#ArtifactTrayRow {{
                background: {p.BG_CARD};
                border: 1px solid {p.BORDER};
                border-radius: 8px;
            }}
            QWidget#ArtifactTrayRow:hover {{
                border-color: {p.BORDER_LIGHT};
            }}
            QWidget#ArtifactTrayRow[previewActive="true"] {{
                border-left: 2px solid {p.ACCENT};
                background: {p.BG_HOVER};
            }}
            QLabel#ArtifactName {{
                color: {p.TEXT};
                font-size: 12px;
                font-weight: 600;
            }}
            QLabel#ArtifactSecondary {{
                color: {p.TEXT_MUTED};
                font-size: 10px;
            }}
            QLabel#ArtifactTime {{
                color: {p.TEXT_MUTED};
                font-size: 10px;
            }}
            QPushButton#ArtifactPlayBtn {{
                background: {p.BG_DARK};
                color: {p.TEXT};
                border: 1px solid {p.BORDER};
                border-radius: 12px;
                font-size: 9px;
                font-weight: 700;
                padding: 0;
            }}
            QPushButton#ArtifactPlayBtn:hover {{
                background: {p.BG_HOVER};
                border-color: {p.BORDER_LIGHT};
            }}
            QPushButton#ArtifactPlayBtn:disabled {{
                color: {p.TEXT_MUTED};
                border-color: {p.BORDER_LIGHT};
            }}
            QToolButton#ArtifactMenuBtn {{
                background: transparent;
                color: {p.TEXT_MUTED};
                border: none;
                border-radius: 12px;
                font-size: 16px;
                padding: 0;
            }}
            QToolButton#ArtifactMenuBtn:hover {{
                background: {p.BG_HOVER};
                color: {p.TEXT};
            }}
            QLabel#ArtifactEmptyState {{
                color: {p.TEXT_MUTED};
                font-size: 11px;
                background: transparent;
            }}
            QSlider#ArtifactSlider {{
                background: transparent;
                border: none;
                height: 14px;
            }}
            QSlider#ArtifactSlider::groove:horizontal {{
                height: 3px;
                background: {p.BORDER};
                border-radius: 2px;
                margin: 0px;
            }}
            QSlider#ArtifactSlider::sub-page:horizontal {{
                background: {p.INFO};
                border-radius: 2px;
            }}
            QSlider#ArtifactSlider::handle:horizontal {{
                width: 10px;
                height: 10px;
                background: {p.TEXT_MUTED};
                border-radius: 5px;
                margin: -4px 0;
            }}
            QSlider#ArtifactSlider::handle:horizontal:hover {{
                background: {p.TEXT};
            }}
            QSlider#ArtifactSlider:disabled::groove:horizontal {{
                background: {p.BORDER_LIGHT};
            }}
            QSlider#ArtifactSlider:disabled::handle:horizontal {{
                background: {p.BORDER_LIGHT};
            }}
            """
        )
