"""Integrated three-column workspace using the actual SampleRod modules.

The mosaic stores geometry and module session state separately from the legacy
workspace. Hiding/reparenting tiles is deliberately non-destructive: longer
analysis/separation jobs still belong to AppContext and are never cancelled
because their tile or this tab is hidden.
"""
from __future__ import annotations

import copy
import json
import logging
import os

from PySide6.QtCore import QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QSplitter, QVBoxLayout, QWidget,
)

from frontend.styles import theme
from frontend.ui.icons import themed_icon
from frontend.ui.rounded_surfaces import RoundedFrame, RoundedPushButton
from .mosaic_layout import MODULES, ModuleChip, Mosaic, keys, leaf, validate

logger = logging.getLogger(__name__)
_SESSION_KEY = "mosaic_workspace/v1"
_SCHEMA = 1


def _call_safe(target, method, *args):
    """Call optional UI APIs, without treating an absent method as an error."""
    callback = getattr(target, method, None)
    if callable(callback):
        try:
            return callback(*args)
        except Exception:
            logger.exception("Mosaic workspace: %s.%s failed", type(target).__name__, method)
    return None


class _LayoutStore:
    """Adapter between the splitter tree and debounced QSettings persistence."""

    def __init__(self, tree, changed):
        self.tree = copy.deepcopy(tree)
        self.changed = changed

    def load(self):
        return copy.deepcopy(self.tree)

    def save(self, tree):
        self.tree = copy.deepcopy(tree)
        self.changed()


def _read_session(settings):
    try:
        raw = settings.value(_SESSION_KEY, "")
        if not raw:
            return leaf("waveform"), {}, [332, 878, 180]
        data = json.loads(raw)
        if data.get("schema") != _SCHEMA:
            raise ValueError("Unknown mosaic session schema")
        tree = validate(data["tree"])
        states = {
            k: v for k, v in data.get("modules", {}).items()
            if k in MODULES and isinstance(v, dict)
        }
        columns = data.get("columns")
        if (
            not isinstance(columns, list) or len(columns) != 3
            or not all(isinstance(n, int) and n > 0 for n in columns)
        ):
            columns = [332, 878, 180]
        return tree, states, columns
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        logger.warning("Ignoring invalid mosaic session; legacy session left untouched")
        return leaf("waveform"), {}, [332, 878, 180]


def _scroll(widget, *, name, horizontal=True):
    scroll = QScrollArea()
    scroll.setObjectName(name)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setMinimumSize(0, 0)
    scroll.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
    if not horizontal:
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(widget)
    return scroll


class MosaicWorkspace(QWidget):
    """Production workspace, integrated in the main window (not a top-level).

    Optional factories/settings are useful for deterministic synthetic UI tests.
    Production defaults build real widgets using the existing AppContext.
    """

    settingsRequested = Signal()
    recorderRequested = Signal()

    def __init__(
        self, directory_service, app_context, parent=None, *, settings=None,
        module_factories=None, reserve_factory=None, bins_factory=None,
    ):
        super().__init__(parent)
        self.setObjectName("MosaicWorkspace")
        self.directory_service = directory_service
        self.app_context = app_context
        self._qs = settings if settings is not None else QSettings("SampleRod", "Main")
        self.modules = {}
        self._factories = module_factories or {}
        self._shutdown = False
        self._suspended = False
        self._ready = False
        self._restoring = True
        self._restored = False
        self._pending_artifacts = False
        self._session_tree, self._module_state, self._column_sizes = _read_session(self._qs)

        from frontend.labo.artifact_store import ensure_lab_artifact_store
        self.artifact_store = ensure_lab_artifact_store(app_context, self)
        self._persist_timer = QTimer(self)
        self._persist_timer.setSingleShot(True)
        self._persist_timer.setInterval(300)
        self._persist_timer.timeout.connect(self._persist_layout)

        self._load_workspace_font()
        self._build_ui(reserve_factory, bins_factory)
        self._bind_signals()
        self._apply_styles()
        theme.manager.themeChanged.connect(self._apply_styles)
        self.restore_session()
        self._ready = True
        if self._pending_artifacts:
            self.open_module("artifacts")

    def _load_workspace_font(self):
        family = theme.integrated_font_family()
        font = QFont(self.font())
        font.setFamily(family)
        font.setCapitalization(QFont.Capitalization.MixedCase)
        font.setWeight(QFont.Weight.Normal)
        font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100)
        font.setPointSizeF(10.0)
        self.setFont(font)
        self._workspace_font_family = family

    def _build_ui(self, reserve_factory, bins_factory):
        if reserve_factory is None:
            from frontend.reserve.reserve_pane import ReservePane
            reserve_factory = lambda: ReservePane(
                directory_service=self.directory_service, app_context=self.app_context,
            )
        if bins_factory is None:
            from frontend.labo.bins_panel import LaboBinsPanel
            bins_factory = lambda: LaboBinsPanel(self.app_context, self._qs)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 6)
        root.setSpacing(0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setObjectName("MosaicColumns")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(7)
        root.addWidget(self.splitter, 1)

        self.reserve_pane = reserve_factory()
        reserve_wrapper = RoundedFrame()
        reserve_wrapper.setObjectName("MosaicReserve")
        reserve_wrapper.setMinimumWidth(280)
        reserve_layout = QVBoxLayout(reserve_wrapper)
        reserve_layout.setContentsMargins(7, 7, 7, 7)
        self._configure_reserve_width()
        reserve_layout.addWidget(_scroll(self.reserve_pane, name="MosaicReserveScroll"), 1)
        self.splitter.addWidget(reserve_wrapper)

        self.center = RoundedFrame()
        self.center.setObjectName("MosaicCenter")
        self.center.setMinimumWidth(250)
        center_layout = QVBoxLayout(self.center)
        center_layout.setContentsMargins(8, 8, 8, 8)
        center_layout.setSpacing(8)
        title = QLabel("Atelier")
        title.setObjectName("MosaicTitle")
        center_layout.addWidget(title)

        palette_body = QWidget()
        palette_body.setObjectName("MosaicPaletteBody")
        palette = QHBoxLayout(palette_body)
        palette.setContentsMargins(0, 1, 0, 1)
        palette.setSpacing(5)
        self.chips = {}
        # Order is intentional, matching the validated visual prototype.
        for key in ("waveform", "artifacts", "break", "stems", "composer"):
            chip = ModuleChip(key)
            chip.clicked.connect(lambda _checked=False, k=key: self.open_module(k))
            self.chips[key] = chip
            palette.addWidget(chip)
        palette.addStretch()
        palette_scroll = _scroll(palette_body, name="MosaicPaletteScroll")
        # A horizontal scrollbar, when required, must have its own reserved
        # space below the chips. Ignored size policy would collapse this row.
        self.palette_scroll = palette_scroll
        palette_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        palette_scroll.setFixedHeight(42)
        palette_body.setMinimumWidth(palette.minimumSize().width())
        palette_body.setMinimumHeight(28)
        palette_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        palette_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        center_layout.addWidget(palette_scroll)

        self.layout_store = _LayoutStore(self._session_tree, self._schedule_persist)
        self.mosaic = Mosaic(
            self._make_module, self.layout_store, can_accept_audio=self._can_accept_audio,
        )
        self.mosaic_scroll = _scroll(self.mosaic, name="MosaicScroll")
        center_layout.addWidget(self.mosaic_scroll, 1)
        self.splitter.addWidget(self.center)

        # Global settings action is OUTSIDE the bins card.
        right = QWidget()
        right.setObjectName("MosaicRight")
        right.setMinimumWidth(155)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)
        settings_row = QHBoxLayout()
        self.global_controls = settings_row
        settings_row.setSpacing(4)
        settings_row.setContentsMargins(0, 0, 0, 0)
        settings_row.addStretch()
        self.recorder_button = RoundedPushButton(surface="circle")
        self.recorder_button.setObjectName("MosaicRecorder")
        self.recorder_button.setFixedSize(32, 32)
        self.recorder_button.setIconSize(QSize(18, 18))
        self.recorder_button.setToolTip("Rappeler l\u2019enregistreur")
        self.recorder_button.setAccessibleName("Rappeler l\u2019enregistreur")
        self.recorder_button.clicked.connect(self.recorderRequested)
        settings_row.addWidget(self.recorder_button)
        self.settings_button = RoundedPushButton(surface="circle")
        self.settings_button.setObjectName("MosaicSettings")
        self.settings_button.setFixedSize(32, 32)
        self.settings_button.setIconSize(QSize(18, 18))
        self.settings_button.setToolTip("Paramètres")
        self.settings_button.setAccessibleName("Paramètres")
        self.settings_button.clicked.connect(self.settingsRequested)
        settings_row.addWidget(self.settings_button)
        right_layout.addLayout(settings_row)

        # Passive home for the existing floating recorder. Its frame is
        # 143 x 71 at the current recorder scale, so reserve the full footprint
        # permanently: returning or dragging it away never moves the bins.
        self.recorder_home = RoundedFrame(surface="empty")
        self.recorder_home.setObjectName("MosaicRecorderHome")
        self.recorder_home.setFixedHeight(80)
        self.recorder_home.setMinimumWidth(155)
        self.recorder_home.setAccessibleName("Emplacement de l’enregistreur flottant")
        self.recorder_home.setToolTip("Le bouton de rappel ramène ici l’enregistreur flottant")
        home_layout = QVBoxLayout(self.recorder_home)
        home_layout.setContentsMargins(7, 5, 7, 5)
        home_layout.addStretch(1)
        home_hint = QLabel("Enregistreur")
        home_hint.setObjectName("MosaicRecorderHomeHint")
        home_hint.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        home_layout.addWidget(home_hint)
        right_layout.addWidget(self.recorder_home)

        bins_card = RoundedFrame()
        bins_card.setObjectName("MosaicBins")
        bins_layout = QVBoxLayout(bins_card)
        bins_layout.setContentsMargins(9, 8, 9, 8)
        self.bins_panel = bins_factory()
        bins_layout.addWidget(self.bins_panel, 1)
        right_layout.addWidget(bins_card, 1)
        from .master_volume import MasterVolumeControl
        self.master_volume = MasterVolumeControl(getattr(self.app_context, "audio_player", None), self._qs, right)
        right_layout.addWidget(self.master_volume, 0)
        self.splitter.addWidget(right)

        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes(self._column_sizes)

    def attach_global_controls(self, *buttons):
        """One short row above Bins; keep the recording and mode controls live."""
        for index, button in enumerate(buttons, 1):
            self.global_controls.insertWidget(index, button)
            button.show()

    def _configure_reserve_width(self):
        """Keep the real reserve usable at the narrower integrated width."""
        reserve = self.reserve_pane
        if reserve.objectName() != "ReservePane":
            return
        reserve.setMinimumWidth(0)
        reserve.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        reserve.mode_tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        reserve.mode_tabs.setMinimumWidth(0)
        reserve.inspector.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        reserve.inspector.setMinimumWidth(0)
        reserve.filters_row.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        reserve.filters_row.setMinimumWidth(0)
        reserve.subtitle_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        reserve.search_input.setMinimumWidth(0)
        reserve.search_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        reserve.search_input.setPlaceholderText("Rechercher...")
        reserve.search_input.setToolTip("Rechercher un nom, un dossier ou un chemin")
        reserve.setProperty("mosaicCompact", True)
        enable_tree = getattr(reserve.directory_widget, "enable_tree_explorer", None)
        if callable(enable_tree):
            enable_tree()
        enable_index = getattr(reserve.indexed_widget, "enable_compact_index", None)
        if callable(enable_index):
            enable_index()
        reserve.status_filter.hide()
        reserve.scale_filter.hide()
        reserve.results_label.hide()
        reserve.filters_menu_btn.show()
        reserve.batch_analyze_btn.hide()
        reserve.show_key_toggle.hide()
        reserve.subtitle_label.hide()
        reserve.title_label.setText("Réserve")
        reserve.title_label.setToolTip("Toute la matière sonore, quel que soit son niveau d’analyse.")
        reserve.layout().setSpacing(6)
        reserve.mode_tabs.setDocumentMode(True)
        reserve.mode_tabs.tabBar().setDrawBase(False)
        reserve.mode_tabs.setTabText(0, "Explorateur")
        reserve.mode_tabs.setTabText(1, "Historique")
        reserve.mode_tabs.setTabText(2, "Index")
        reserve.mode_tabs.tabBar().moveTab(1, 0)
        reserve.mode_tabs.setCurrentWidget(reserve.history_widget)
        tabs = reserve.mode_tabs.tabBar()
        tabs.setUsesScrollButtons(True)
        tabs.setElideMode(Qt.TextElideMode.ElideRight)
        for index in range(tabs.count()):
            tabs.setTabToolTip(index, tabs.tabText(index))
        tabs.setExpanding(True)
        tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        tabs.setMinimumWidth(244)

    def _apply_reserve_styles(self, card, stroke, text):
        reserve = self.reserve_pane
        if reserve.objectName() != "ReservePane":
            return
        # The real reserve supplies its own stylesheet. Reapply the native
        # controls first, then override ONLY paint/spacing of this instance.
        reserve._apply_styles()
        p = theme.manager.p
        reserve.setStyleSheet(reserve.styleSheet() + f"""
            QWidget#ReservePane {{ background: {card}; border: none; }}
            QLabel#ReserveTitle {{ color: {text}; font-size: 18px; font-weight: 500; }}
            QLabel#ReserveSubtitle {{ color: {p.TEXT_MUTED}; font-size: 11px; }}
            QLineEdit#ReserveSearchInput {{ background: {card}; border: 1px solid {stroke};
                border-radius: 12px; padding: 3px 8px; min-height: 20px; }}
            QTabWidget#ReserveTabs::pane {{ background: transparent; padding-top: 4px; }}
            QTabWidget#ReserveTabs QTabBar::tab {{ padding: 4px 7px; margin-right: 3px;
                font-size: 11px; border-radius: 11px; border: none; background: {p.BG_MEDIUM}; }}
            QTabWidget#ReserveTabs QTabBar::tab:selected {{ border: 0; background: {text}; color: {card}; }}
        """)
        inspector = getattr(reserve, "inspector", None)
        if inspector is not None:
            inspector._apply_styles()
            inspector.setStyleSheet(inspector.styleSheet() + f"""
                QWidget#ReserveInspector {{ background: {card}; border: none; border-top: 1px solid {p.BORDER_LIGHT}; border-radius: 0; }}
            """)

    def _bind_signals(self):
        self.reserve_pane.sendToLaboRequested.connect(self.open_paths_in_waveform)
        self.bins_panel.openInReserveRequested.connect(self.open_directory_in_reserve)
        self.bins_panel.reserveRefreshRequested.connect(self.refresh_current_view)
        self.bins_panel.sourcePathsMoved.connect(self.remove_paths_from_reserve)
        self.mosaic.changed.connect(self._update_palette)
        self.mosaic.moduleHidden.connect(self._suspend_module)
        self.mosaic.audioDropped.connect(self._open_mime_in_waveform)
        for chip in self.chips.values():
            chip.dragFinished.connect(self.mosaic.clear_previews)
        self.splitter.splitterMoved.connect(self._schedule_persist)
        self._update_palette()

    def _real_module(self, key):
        ctx = self.app_context
        if key == "waveform":
            from frontend.modular.waveform_module import WaveformModule
            return WaveformModule(ctx, keep_documents=True)
        if key == "break":
            from frontend.modular.break_module import BreakModule
            return BreakModule(ctx, keep_documents=True)
        if key == "stems":
            from frontend.modular.stem_module import StemModule
            return StemModule(ctx)
        if key == "composer":
            from frontend.modular.composer_module import ComposerModule
            return ComposerModule(ctx)
        if key == "artifacts":
            from frontend.modular.artifact_module import ArtifactModule
            return ArtifactModule(ctx)
        raise KeyError(key)

    def _make_module(self, key):
        if key in self.modules:
            return self.modules[key]
        factory = self._factories.get(key)
        widget = factory() if factory is not None else self._real_module(key)
        self.modules[key] = widget

        artifact_signal = getattr(widget, "artifactCreated", None)
        if artifact_signal is not None:
            artifact_signal.connect(self._on_artifact_created)
        if key == "waveform":
            widget.separationRequested.connect(self.open_paths_in_stems)
        elif key == "artifacts":
            widget.openPathsRequested.connect(self.open_paths_in_waveform)
        elif key == "break":
            # Native Break uses QStackedWidget: the hidden generator page
            # otherwise imposes its larger minimum on the wave page.
            signal = getattr(widget, "activeFileChanged", None)
            if signal is not None:
                signal.connect(lambda *_, w=widget: self._fit_break_page(w))

        for name in ("activeFileChanged", "compositionCountChanged", "stateChanged"):
            signal = getattr(widget, name, None)
            if signal is not None and hasattr(signal, "connect"):
                signal.connect(self._schedule_persist)

        # A restore never destroys hidden tiles or starts fresh separation jobs.
        state = self._module_state.get(key)
        if state:
            _call_safe(widget, "restore_state", copy.deepcopy(state))
        if key == "break":
            self._fit_break_page(widget)
        return widget

    def _fit_break_page(self, widget):
        tabs = getattr(widget, "_tabs", None)
        if tabs is None:
            return
        editor = tabs.currentWidget()
        stack = getattr(editor, "_stack", None)
        if stack is None or stack.property("mosaicResponsive"):
            return
        stack.setProperty("mosaicResponsive", True)
        stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        def fit(*_):
            page = stack.currentWidget()
            if page is not None:
                # The native waveform has a bounded vertical height. Keep it
                # at the top instead of centering it below the scroll viewport.
                waveform_layout = getattr(editor, "waveform_layout", None)
                waveform = getattr(editor, "_waveform_widget", None)
                if waveform_layout is not None and waveform is not None:
                    waveform_layout.setAlignment(waveform, Qt.AlignmentFlag.AlignTop)
                    editor.waveform_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
                stack.setMinimumSize(page.minimumSizeHint().expandedTo(page.minimumSize()))
                stack.updateGeometry()
        stack.currentChanged.connect(fit)
        fit()
        QTimer.singleShot(0, stack, fit)

    def open_module(self, key):
        if self._shutdown or key not in MODULES:
            return None
        try:
            self.mosaic.add(key)
            tile = self.mosaic.tiles.get(key)
            if tile is not None:
                self.mosaic_scroll.ensureWidgetVisible(tile, 12, 12)
            return self.modules.get(key)
        except Exception:
            logger.exception("Cannot open mosaic module %s", key)
            return None

    def _update_palette(self):
        visible = set(keys(self.mosaic.tree))
        for key, chip in self.chips.items():
            chip.setProperty("opened", key in visible)
            chip.style().unpolish(chip)
            chip.style().polish(chip)
        self._update_grips()
        self._schedule_persist()

    def _update_grips(self):
        dark = theme.manager.is_dark()
        ordinary = "#e4e9ef" if dark else "#161616"
        active = "#17191c" if dark else "#ffffff"
        for key, chip in self.chips.items():
            chip.set_grip_color(active if key in keys(self.mosaic.tree) else ordinary)
        for tile in self.mosaic.tiles.values():
            tile.handle.set_grip_color(ordinary)

    def _on_artifact_created(self, artifact):
        # The producer and every viewing mode share AppContext's store.
        _call_safe(self.artifact_store, "upsert", artifact)
        # A completed background job may update a hidden workspace. It must not
        # pop out a window; the tile simply becomes available in the mosaic.
        if self._ready:
            self.open_module("artifacts")
        else:
            self._pending_artifacts = True

    @staticmethod
    def _valid_paths(paths):
        if isinstance(paths, (str, os.PathLike)):
            paths = [paths]
        return [str(path) for path in (paths or []) if path and os.path.isfile(str(path))]

    def open_paths_in_waveform(self, paths):
        valid = self._valid_paths(paths)
        if not valid:
            return None
        widget = self.open_module("waveform")
        if widget is None:
            return None
        for path in valid:
            _call_safe(widget, "open_file", path)
        self._schedule_persist()
        return widget

    def open_paths_in_stems(self, paths):
        valid = self._valid_paths(paths)
        if not valid:
            return None
        widget = self.open_module("stems")
        if widget is None:
            return None
        _call_safe(widget, "enqueue_paths", valid)
        self._schedule_persist()
        return widget

    def open_directory_in_reserve(self, path):
        if path and os.path.isdir(str(path)):
            _call_safe(self.reserve_pane, "open_directory_in_folders", str(path))

    def refresh_current_view(self):
        _call_safe(self.reserve_pane, "refresh_current_view")

    def remove_paths_from_reserve(self, paths):
        valid = [str(path) for path in (paths or []) if path]
        if valid:
            _call_safe(self.reserve_pane, "remove_paths_from_folders_view", valid)

    def _path_for_sample_id(self, sample_id):
        store = getattr(self.app_context, "sample_store", None)
        for sample in (_call_safe(store, "get_cached") or []):
            if int(getattr(sample, "id", -1)) == int(sample_id):
                return str(getattr(sample, "path", "") or "") or None
        return None

    def _path_for_artifact_id(self, artifact_id):
        return _call_safe(self.artifact_store, "resolve_path", artifact_id)

    def _can_accept_audio(self, mime):
        from frontend.labo.audio_drop import can_accept_audio_drop
        return can_accept_audio_drop(
            mime, sample_path_lookup=self._path_for_sample_id,
            artifact_path_lookup=self._path_for_artifact_id,
        )

    def _open_mime_in_waveform(self, mime):
        from frontend.dragdrop import drag_controller
        from frontend.labo.audio_drop import resolve_audio_drop_paths
        try:
            paths = resolve_audio_drop_paths(
                mime, sample_path_lookup=self._path_for_sample_id,
                artifact_path_lookup=self._path_for_artifact_id,
            )
            self.open_paths_in_waveform(paths)
        finally:
            drag_controller().finish_drag()

    def _schedule_persist(self, *_):
        if self._ready and not self._restoring and not self._shutdown:
            self._persist_timer.start()

    def restore_session(self):
        """Complete initial lazy restore; subsequent calls are idempotent."""
        if self._restored:
            return
        self._restored = True
        self._restoring = False
        self.splitter.setSizes(self._column_sizes)
        self._update_palette()

    def _persist_layout(self):
        """Keep geometry current without re-rendering composer clip snapshots."""
        self._save_session(self._module_state)

    def persist_session(self):
        """Save tree plus real module states into a separate QSettings key."""
        if self._restoring or not self._ready or self._shutdown:
            return
        self._persist_timer.stop()
        states = copy.deepcopy(self._module_state)
        for key, widget in self.modules.items():
            saver = getattr(widget, "save_state", None)
            if callable(saver):
                try:
                    state = saver()
                    if isinstance(state, dict):
                        # Refuse a non-serializable new state (preserve old one).
                        json.dumps(state, allow_nan=False)
                        states[key] = state
                except Exception:
                    logger.exception("Cannot persist mosaic state for %s", key)
        self._save_session(states)

    def _save_session(self, states):
        if self._restoring or not self._ready or self._shutdown:
            return
        sizes = self.splitter.sizes()
        if len(sizes) == 3 and all(n > 0 for n in sizes):
            self._column_sizes = sizes
        data = {
            "schema": _SCHEMA, "tree": self.layout_store.load(),
            "columns": self._column_sizes, "modules": states,
        }
        try:
            self._qs.setValue(_SESSION_KEY, json.dumps(data, ensure_ascii=False))
            self._module_state = states
        except (OSError, RuntimeError):
            logger.exception("Cannot save mosaic workspace session")

    def _suspend_module(self, key):
        widget = self.modules.get(key)
        if widget is None:
            return
        suspend = getattr(widget, "suspend", None)
        if callable(suspend):
            _call_safe(widget, "suspend")
        elif key == "composer":
            # Composer cleanup stops its loaders, which would lose work on a
            # mere layout hide. Stop only the active waveform playback here.
            tabs = getattr(widget, "_tabs", None)
            if tabs is not None:
                for index in range(tabs.count()):
                    editor = tabs.widget(index)
                    wave = getattr(editor, "waveform", None)
                    _call_safe(wave, "stop_audio")
        elif key == "artifacts":
            tray = getattr(widget, "tray", None)
            _call_safe(getattr(tray, "_preview_controller", None), "stop")

    def suspend(self):
        """Pause the workspace's previews, but keep edits and active jobs."""
        if self._suspended or self._shutdown:
            return
        self._suspended = True
        self.mosaic.finish_motion()
        self.mosaic.epoch += 1
        self.mosaic.clear_previews(immediate=True)
        _call_safe(getattr(self.app_context, "reserve_preview", None), "stop")
        for key in tuple(self.modules):
            self._suspend_module(key)
        self.persist_session()

    def resume(self):
        self._suspended = False

    def shutdown(self):
        """Persist once and release module preview resources before AppContext."""
        if self._shutdown:
            return
        if self._suspended:
            self.persist_session()
        else:
            self.suspend()
        self._shutdown = True
        self._persist_timer.stop()
        for widget in tuple(self.modules.values()):
            _call_safe(widget, "cleanup")

    def _apply_styles(self, *_):
        p = theme.manager.p
        self.settings_button.setIcon(themed_icon("settings", 18))
        self.recorder_button.setIcon(themed_icon("recorder-recall", 18))
        dark = theme.manager.is_dark()
        background = p.BG if dark else "#ffffff"
        card = p.BG_CARD if dark else "#ffffff"
        stroke = p.BORDER if dark else "#232323"
        text = p.TEXT if dark else "#161616"
        active = "#f4f4f4" if dark else "#181818"
        inverse = "#17191c" if dark else "#ffffff"
        self._apply_reserve_styles(card, stroke, text)
        self._update_grips()
        font_family = getattr(self, "_workspace_font_family", "Segoe UI")
        self.setStyleSheet(f"""
            QWidget {{ font-family: "{font_family}"; }}
            QWidget#MosaicWorkspace {{ background: {background}; }}
            QFrame#MosaicReserve, QFrame#MosaicCenter, QFrame#MosaicBins {{
                background: transparent; border: none;
            }}
            QFrame#MosaicTile {{ background: transparent; border: none; }}
            QWidget#MosaicTileContents, QWidget#MosaicRight, QWidget#MosaicPaletteBody,
            QWidget#IntegratedMosaic {{ background: transparent; }}
            QScrollArea#MosaicPaletteScroll > QWidget {{ background: {card}; }}
            QLabel#MosaicRecorderHomeHint {{ color: {p.TEXT_MUTED}; font-size: 10px; background: transparent; }}
            QLabel#MosaicTitle {{ color: {text}; font-size: 18px; font-weight: 500; }}
            QPushButton#MosaicChip {{
                color: {text}; background: transparent; border: 1px solid {stroke};
                border-radius: 13px; padding: 4px 9px; font-size: 12px; min-height: 18px;
            }}
            QPushButton#MosaicChip[opened="true"] {{
                color: {inverse}; background: transparent; border: none;
            }}
            QPushButton#MosaicChip:hover {{ border-color: {p.TEXT_MUTED}; }}
            QPushButton#MosaicHandle {{ color: {text}; background: transparent; border: none; padding: 2px 3px; font-size: 11px; }}
            QPushButton#MosaicTileClose, QPushButton#MosaicSettings, QPushButton#MosaicRecorder {{
                color: {text}; background: transparent; border: none; padding: 0;
            }}
            QPushButton#MosaicTileClose {{ background: transparent; border: none; font-size: 15px; border-radius: 10px; }}
            QPushButton#MosaicSettings, QPushButton#MosaicRecorder {{ border-radius: 16px; }}
            QPushButton#MosaicTileClose:hover, QPushButton#MosaicSettings:hover, QPushButton#MosaicRecorder:hover {{ background: transparent; }}
            QFrame#MosaicDropPreview {{ border: none; background: transparent; }}
            QLabel#MosaicDropHint {{ color: {text}; font-size: 12px; font-weight: 500; }}
            QFrame#MosaicEmpty {{ border: none; background: transparent; }}
            QScrollArea#MosaicModuleScroll, QScrollArea#MosaicScroll, QScrollArea#MosaicPaletteScroll,
            QScrollArea#MosaicReserveScroll {{ background: transparent; border: none; }}
            QScrollArea#MosaicPaletteScroll QScrollBar:horizontal {{ height: 7px; margin: 3px 0 0 0; }}
            QSplitter#MosaicColumns::handle, QSplitter#MosaicInternalSplit::handle {{ background: transparent; }}
            QSplitter#MosaicColumns::handle:hover, QSplitter#MosaicInternalSplit::handle:hover {{ background: {p.BORDER_LIGHT}; border-radius: 3px; }}
            QTabWidget#WaveformTabs QTabBar::tab, QTabWidget#BreakTabs QTabBar::tab,
            QTabWidget#ComposerTabs QTabBar::tab, QTabWidget#StemTabs QTabBar::tab {{
                border: none; border-radius: 11px; padding: 3px 7px; margin-right: 3px;
                background: {p.BG_MEDIUM}; color: {p.TEXT_MUTED};
            }}
            QTabWidget#WaveformTabs QTabBar::tab:selected, QTabWidget#BreakTabs QTabBar::tab:selected,
            QTabWidget#ComposerTabs QTabBar::tab:selected, QTabWidget#StemTabs QTabBar::tab:selected {{
                background: {p.BG_HOVER}; color: {text};
            }}
        """)