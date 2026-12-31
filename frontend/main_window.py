# -----------------------------------------------------------------------------
# ROLE DANS L'ARCHITECTURE
# - La fenetre principale de l'application : tout ce que l'utilisateur voit
#   est assemble ici.
# - Structure generale :
#   * un bandeau d'onglets (Atelier / Screenshots / Parametres) ;
#   * sous les onglets, le "plateau d'activite" (taches de fond en cours) ;
#   * en coin haut-droit : bouton theme clair/sombre + cloche de
#     notifications avec badge de non-lus ;
#   * une fenetre flottante independante pour l'enregistrement (REC).
# - L'onglet Atelier (AtelierWidget) contient le coeur de l'application :
#   liste des samples, editeur de forme d'onde, panneau droit, labo...
# - C'est aussi cette classe qui declenche le grand nettoyage a la
#   fermeture (closeEvent -> _exit_procedure -> AppContext.shutdown).
#
# FONCTIONS (sommaire)
# - MainWindow (QMainWindow)
#   - __init__()            : cree les services UI puis enchaine les etapes.
#   - _setup_window()       : titre, taille, demarrage maximise.
#   - _build_ui()           : construit TOUTE l'interface (onglets, coins,
#                             notifications, fenetre REC, ecran parametres).
#   - _init_signals()       : connexions entre composants (nouvel enregistrement).
#   - _init_shortcuts()     : raccourcis globaux (F11 plein ecran).
#   - _toggle_fullscreen()  : bascule plein ecran <-> etat precedent.
#   - _apply_window_stylesheet() : couleurs de fond selon le theme.
#   - _update_theme_button_icon()/_on_theme_changed() : suivi du theme.
#   - closeEvent()/_exit_procedure() : fermeture propre de l'application.
#   - _increment_badge()/_clear_badge() : compteur de notifications non lues.
#   - _make_settings_group(): petit cadre titre+description pour les reglages.
#   - _on_notif_button_clicked() : ouvre/ferme le centre de notifications.
#
# LIENS CLES
# - frontend/workspace/atelier_widget.py : le contenu de l'onglet Atelier.
# - frontend/record_widget.py            : la fenetre flottante REC.
# - frontend/notification_widgets.py     : popups + centre de notifications.
# - frontend/activity/                   : le plateau des taches de fond.
# - frontend/settings_gui/               : les blocs de l'onglet Parametres.
# -----------------------------------------------------------------------------
# frontend/main_window.py

from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QTabWidget,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QGroupBox,
    QMenu,
)
from PySide6.QtCore import Qt, QSettings, QPoint
from PySide6.QtGui import QShortcut, QKeySequence, QFont, QFontDatabase
import json
import logging
logger = logging.getLogger("main_window")

from frontend.record_widget import RecordWidgetWindow
from frontend.notification_widgets import NotificationManager, NotificationCenter
from frontend.labo.artifact_store import ensure_lab_artifact_store
from frontend.styles import theme
from frontend.activity import ActivityService, ActivityTrayWidget
from frontend.ui import IconButton, LazyWidgetHost, install_fast_tooltips
from frontend.modular import (
    WindowManager,
    WorkspaceWindow,
    build_default_registry,
)

from backend.services.directory_service import DirectoryService

from backend.models.AppContext import AppContext
from frontend.workspace.workspace_mode import MODE_KEY, MODE_LABELS, MODES, remember_mode, startup_mode

class MainWindow(QMainWindow):
    def __init__(self, app_context: AppContext):
        super().__init__()
        self.app_context = app_context
        self.settings = self.app_context.settings
        self.directory_service = DirectoryService(self.app_context.sample_store)
        self.activity_service = ActivityService(self.app_context, self)
        self.lab_artifact_store = ensure_lab_artifact_store(self.app_context, self)
        self._settings_tab_index = 0
        self._mode_settings = QSettings("SampleRod", "Main")
        self._startup_mode = startup_mode(self._mode_settings)
        self._mosaic_workspace = None
        self._mosaic_failed = False
        self._preferences_dialog = None
        self._exit_started = False
        self._configure_workspace_da()

        # Atelier modulaire (nouvelle UI, ouverte a la demande, non destructif)
        self._window_manager: WindowManager | None = None
        self._workspace_window: WorkspaceWindow | None = None

        self._setup_window()
        self._build_ui()
        self._init_signals()
        self._init_shortcuts()
        theme.manager.apply()
        theme.manager.themeChanged.connect(self._on_theme_changed)

    def _configure_workspace_da(self):
        app = QApplication.instance()
        self._original_da_property = app.property("samplerod_integrated_da") if app else None
        self._original_app_font = QFont(app.font()) if app else None
        if app is None:
            return
        app.setProperty("samplerod_integrated_da", self._startup_mode == "mosaic")
        theme.manager.refresh_palette()
        if self._startup_mode != "mosaic":
            return
        try:
            family = theme.integrated_font_family()
            app.setFont(QFont(family, 10))
        except (ImportError, RuntimeError):
            logger.info("Font Atelier unavailable; keeping system font")

    def _setup_window(self):
        """Configure la fenÃªtre principale"""
        self.setWindowTitle("SampleRod")
        self.setGeometry(300, 200, 1200, 600)
        # DÃ©marrage en mode maximisÃ© (barre de titre visible)
        self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)

    def _build_ui(self):
        """Construit toute l'interface : onglets, plateau d'activite, coins.

        Ordre de construction : conteneur central (onglets + plateau
        d'activite), fenetre REC flottante, onglet Atelier, onglet
        Screenshots, onglet Parametres (organise en deux colonnes de
        groupes), puis le coin haut-droit (theme + notifications).
        """
        # Conteneur d'onglets
        self._central_widget = QWidget(self)
        self._central_layout = QVBoxLayout(self._central_widget)
        self._central_layout.setContentsMargins(0, 0, 0, 0)
        self._central_layout.setSpacing(0)

        self.tab_widget = QTabWidget(self)
        self.tab_widget.setObjectName("MainTabWidget")
        # Theme global (fond) : on veut que les "gaps" autour des widgets (marges, splitters,
        # etc.) soient coherents avec le reste (SampleCard / SampleList / Waveform).
        # On limite volontairement le scope via des objectName pour eviter des effets de bord.
        self.setObjectName("MainWindow")
        self._apply_window_stylesheet()

        self.activity_tray = ActivityTrayWidget(self.activity_service, self._central_widget)
        self._central_layout.addWidget(self.tab_widget, 1)
        self._central_layout.addWidget(self.activity_tray, 0)
        self.setCentralWidget(self._central_widget)

        # --- Onglet 'Enregistrement' (pop-up flottant)
        self.record_widget = RecordWidgetWindow(self.app_context)
        self.record_widget.show()
        from frontend.jardin_companion import JardinCompanionController
        self.jardin_companion = JardinCompanionController(self.app_context, self.record_widget, self)
        self.app_context.jardin_companion = self.jardin_companion
        # On ne l'ajoute pas aux tabs, c'est une fenÃªtre indÃ©pendante

        # Les trois ecrans classiques sont couteux et inutiles au lancement
        # modulaire. Leurs imports ET leurs widgets sont donc différes jusqu'a
        # la premiere fois ou l'onglet devient effectivement visible.
        self.atelier_widget = None
        self.screenshot_list_widget = None
        self.settings_panel = None
        self._atelier_host = LazyWidgetHost(
            self._create_atelier_widget, "Préparation de l’atelier…"
        )
        self._screenshots_host = LazyWidgetHost(
            self._create_screenshot_widget, "Chargement des captures…"
        )
        self._settings_host = LazyWidgetHost(
            self._create_settings_widget, "Chargement des paramètres…"
        )
        self.tab_widget.addTab(self._atelier_host, "Atelier")
        self.tab_widget.addTab(self._screenshots_host, "Screenshots")
        self.tab_widget.addTab(self._settings_host, "ParamÃ¨tres")

        self._settings_tab_index = self.tab_widget.count() - 1
        self._settings_tab_title = self.tab_widget.tabText(self._settings_tab_index)
        if self._startup_mode == "mosaic":
            self.tab_widget.setTabVisible(self._settings_tab_index, False)
            self.tab_widget.setTabVisible(self.tab_widget.indexOf(self._screenshots_host), False)
        self.tab_widget.currentChanged.connect(self._on_main_tab_changed)
        self._atelier_host.loadingFailed.connect(self._on_atelier_load_failed)

        # Tooltips rapides sur toute l'application (UI icone-only)
        app = QApplication.instance()
        if app is not None:
            install_fast_tooltips(app, 250)

        # coin superieur droit : atelier modulaire + bouton theme + bouton notif
        _corner = QWidget()
        _corner_layout = QHBoxLayout(_corner)
        _corner_layout.setContentsMargins(0, 0, 4, 0)
        _corner_layout.setSpacing(4)

        self.modular_button = IconButton(
            "app-window",
            tooltip="Changer de mode d’atelier (au prochain lancement)",
            size="s",
        )
        self.modular_button.clicked.connect(self._show_workspace_mode_menu)
        _corner_layout.addWidget(self.modular_button)

        self.theme_button = IconButton("sun", tooltip="Basculer dark / light mode", size="s")
        self.theme_button.setToolTip("Basculer dark / light mode")
        self._update_theme_button_icon()
        self.theme_button.clicked.connect(theme.manager.toggle)
        _corner_layout.addWidget(self.theme_button)

        self.notif_button = IconButton("bell", tooltip="Notifications", size="s")
        self.notif_button.setToolTip("Notifications")
        _corner_layout.addWidget(self.notif_button)

        self.tab_widget.setCornerWidget(_corner, Qt.Corner.TopRightCorner)
        self._legacy_corner = _corner
        if self._startup_mode == "mosaic":
            self.tab_widget.tabBar().hide()
            _corner.hide()

        # instancie le centre et le manager
        self.notif_center  = NotificationCenter(self)
        self.notif_center.hide()  # masquÃ© par dÃ©faut
        self.notif_manager = NotificationManager(self.app_context.notifications, parent=self)
        self.notif_manager.set_center(self.notif_center)

        self.notif_button.clicked.connect(self._on_notif_button_clicked)

        # compteur de non-lus
        self._unread_count = 0

        # badge (QLabel) enfant du bouton notif
        self._notif_badge = QLabel(self.notif_button)
        self._notif_badge.setFixedSize(16, 16)
        self._notif_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._notif_badge.setStyleSheet("""
            QLabel {
            background-color: red;
            color: white;
            border-radius: 8px;
            font-size: 10px;
            }
        """)
        # positionne le badge en haut-droite du bouton
        self._notif_badge.move(self.notif_button.width() - 12, 2)
        self._notif_badge.hide()

        self.app_context.notifications.notificationAdded.connect(self._increment_badge)

    def _recall_recorder(self):
        home = getattr(self._mosaic_workspace, "recorder_home", None)
        if home is None:
            self.record_widget.recall_to_screen(self)
        else:
            self.record_widget.recall_to_screen(self, home=home)

    def _create_atelier_widget(self):
        if self._startup_mode == "mosaic":
            if self._mosaic_failed:
                raise RuntimeError("Relance SampleRod en mode classique.")
            from frontend.workspace.mosaic_workspace import MosaicWorkspace
            self._mosaic_workspace = MosaicWorkspace(self.directory_service, self.app_context)
            self._mosaic_workspace.settingsRequested.connect(self._show_preferences)
            self._mosaic_workspace.recorderRequested.connect(self._recall_recorder)
            self.atelier_widget = self._mosaic_workspace
            attach_controls = getattr(self._mosaic_workspace, "attach_global_controls", None)
            if callable(attach_controls):
                attach_controls(self.modular_button, self.theme_button)
            if self.tab_widget.currentWidget() is not self._atelier_host:
                self._mosaic_workspace.suspend()
            return self.atelier_widget
        from frontend.workspace.atelier_widget import AtelierWidget

        self.atelier_widget = AtelierWidget(
            directory_service=self.directory_service,
            app_context=self.app_context,
        )
        return self.atelier_widget

    def _create_screenshot_widget(self):
        from frontend.screenshot_gui.screenshot_list import ScreenshotListWidget

        self.screenshot_list_widget = ScreenshotListWidget(self.app_context)
        return self.screenshot_list_widget

    def _create_settings_widget(self):
        from frontend.settings_gui.settings_panel import SettingsPanelWidget

        from frontend.settings_gui.jardin_companion_settings import attach_jardin_settings
        self.settings_panel = attach_jardin_settings(SettingsPanelWidget(self.app_context), self.app_context)
        return self.settings_panel

    def _on_main_tab_changed(self, _index):
        # The workspace remains alive. Do not cancel jobs when showing captures.
        if self._mosaic_workspace is None:
            return
        if self.tab_widget.currentWidget() is self._atelier_host:
            self._mosaic_workspace.resume()
        else:
            self._mosaic_workspace.suspend()

    def _on_atelier_load_failed(self, _message):
        if self._startup_mode == "mosaic" and not self._mosaic_failed:
            self._mosaic_failed = True
            self.tab_widget.tabBar().show()
            self._legacy_corner.show()
            # Never instantiate a second set of real audio tools after a
            # partially failed constructor. The user can retry on next launch.
            remember_mode(self._mode_settings, "classic")
            self.app_context.notifications.notify(
                "Atelier intégré indisponible",
                "L’atelier classique sera utilisé au prochain démarrage. Aucun fichier audio n’a été modifié par ce choix.",
            )

    def _show_workspace_mode_menu(self):
        menu = QMenu(self)
        self._workspace_menu = menu
        selected = self._mode_settings.value(MODE_KEY, self._startup_mode, type=str)
        for mode in MODES:
            action = menu.addAction(MODE_LABELS[mode] + " · au prochain démarrage")
            action.setCheckable(True)
            action.setChecked(mode == selected)
            action.triggered.connect(lambda _checked=False, m=mode: self._choose_workspace_mode(m))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.modular_button.mapToGlobal(QPoint(0, self.modular_button.height())))

    def _choose_workspace_mode(self, mode):
        remember_mode(self._mode_settings, mode)
        self.app_context.notifications.notify(
            "Mode d’atelier",
            f"{MODE_LABELS[mode]} au prochain démarrage. La session en cours reste ouverte.",
        )

    def _show_preferences(self):
        if self._preferences_dialog is not None:
            self._preferences_dialog.show()
            self._preferences_dialog.raise_()
            self._preferences_dialog.activateWindow()
            return
        from frontend.settings_gui.preferences_dialog import PreferencesDialog
        index = self.tab_widget.indexOf(self._settings_host)
        if index >= 0:
            self.tab_widget.removeTab(index)
        self._settings_tab_index = -1
        try:
            dialog = PreferencesDialog(self._settings_host, self)
        except Exception:
            self._restore_settings_host(self._settings_host)
            logger.exception("Ouverture des préférences impossible")
            return
        self._preferences_dialog = dialog
        dialog.finished.connect(self._preferences_closed)
        dialog.show()

    def _restore_settings_host(self, host):
        if self.tab_widget.indexOf(host) < 0:
            self._settings_tab_index = self.tab_widget.addTab(host, self._settings_tab_title)
        else:
            self._settings_tab_index = self.tab_widget.indexOf(host)
        self.tab_widget.setTabVisible(self._settings_tab_index, self._startup_mode != "mosaic")

    def _preferences_closed(self, *_):
        dialog = self._preferences_dialog
        if dialog is None:
            return
        host = dialog.release_host()
        self._preferences_dialog = None
        if host is not None:
            self._restore_settings_host(host)
        dialog.deleteLater()

    _MODULAR_MODE_KEY = "modular_ui_mode"
    _MODULAR_SESSION_KEY = "modular_session_v1"

    def _enter_modular_mode(self):
        """Bascule vers l'atelier modulaire : masque l'affichage classique.

        Construction paresseuse du WindowManager + Workspace au premier appel.
        On ne montre jamais les deux affichages en meme temps.
        """
        if self._window_manager is None:
            registry = build_default_registry()
            self._window_manager = WindowManager(
                self.app_context, self.directory_service, registry, self
            )
            self._workspace_window = WorkspaceWindow(self._window_manager)
            self._workspace_window.exitRequested.connect(self._exit_modular_mode)
            self._workspace_window.quitRequested.connect(self._quit_app)
            # Restaure la session precedente AVANT de brancher l'auto-save.
            self._restore_modular_session()
            # Migration douce des anciennes geometries libres : une fois toutes
            # les instances restaurees, leurs quatre contours rejoignent les
            # lignes du quadrillage actuellement configure.
            self._window_manager.align_windows_to_grid()
            self._window_manager.instancesChanged.connect(self._persist_modular_session)
            self._window_manager.instanceUpdated.connect(
                lambda *_a: self._persist_modular_session()
            )
            # Deplacements et redimensionnements : le controleur spatial met la
            # geometrie a jour en memoire tout de suite et regroupe les
            # ecritures disque. Sans cela, la geometrie n'etait capturee qu'a la
            # fermeture d'une fenetre ou a l'arret de l'application.
            self._window_manager.layout_manager.persistRequested.connect(
                self._persist_modular_session
            )
            app = QApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self._persist_modular_session)
        # Premiere ouverture (session vide) : au moins une reserve pour demarrer.
        if not self._window_manager.instances():
            self._window_manager.create_instance("reserve")
        # Bascule : masque le classique, affiche l'atelier modulaire.
        self.hide()
        self._window_manager.resume()
        self._workspace_window.show()
        self._workspace_window.raise_()
        self._workspace_window.activateWindow()
        QSettings("SampleRod", "Main").setValue(self._MODULAR_MODE_KEY, "modular")

    def _exit_modular_mode(self):
        """Bascule vers l'affichage classique (les fenetres restent en memoire)."""
        self._persist_modular_session()
        if self._workspace_window is not None:
            self._workspace_window.hide()
        if self._window_manager is not None:
            self._window_manager.suspend()
        self.show()
        self.raise_()
        self.activateWindow()
        QSettings("SampleRod", "Main").setValue(self._MODULAR_MODE_KEY, "classic")
        self._startup_mode = "classic"
        remember_mode(self._mode_settings, "classic")

    def _quit_app(self):
        """Fermer l'orchestrateur ferme l'application, avec nettoyage complet.

        En mode modulaire la fenetre classique est masquee : app.quit() seul ne
        declencherait pas closeEvent, donc les services (thread de separation de
        stems, etc.) ne s'arreteraient pas et bloqueraient la sortie. On masque
        l'atelier pour un retour visuel immediat, puis on lance la meme
        procedure de nettoyage que closeEvent avant de quitter.
        """
        if self._workspace_window is not None:
            self._workspace_window.hide()
        if self._window_manager is not None:
            self._window_manager.suspend()
        QApplication.processEvents()
        self._exit_procedure()
        try:
            self.record_widget.close()
        except Exception:
            pass
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def start(self):
        """Demarrage : affiche directement le bon mode, sans flash de l'autre.

        Appelee par app.py a la place de show() : si le dernier mode etait
        modulaire, on ouvre l'atelier sans jamais afficher la fenetre classique.
        """
        mode = self._startup_mode
        if mode == "modular":
            try:
                self._enter_modular_mode()
                return
            except Exception:
                logger.exception(
                    "Ouverture en mode modulaire impossible, retour au classique"
                )
        self.show()

    def _restore_modular_session(self):
        """Recree les instances de la session precedente (si presente)."""
        if self._window_manager is None:
            return
        raw = QSettings("SampleRod", "Main").value(self._MODULAR_SESSION_KEY, "", type=str)
        if not raw:
            return
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return
        if isinstance(data, dict) and data.get("instances"):
            self._window_manager.restore_session(data)

    def _persist_modular_session(self, *_args):
        """Sauvegarde la session modulaire courante en QSettings (JSON)."""
        if self._window_manager is None:
            return
        try:
            payload = json.dumps(self._window_manager.save_session())
            QSettings("SampleRod", "Main").setValue(self._MODULAR_SESSION_KEY, payload)
        except Exception:
            pass

    def _init_signals(self):
        """Connecte les signaux entre composants"""
        # Quand un nouvel Ã©chantillon est enregistrÃ©, on l'ajoute Ã  la liste
        self.record_widget.newSampleRecorded.connect(
            lambda path: self.app_context.sample_store.load_all()
        )

    def _init_shortcuts(self):
        """Raccourcis clavier globaux de la fenetre principale."""
        self._was_maximized_before_fullscreen = True
        self._toggle_fullscreen_shortcut = QShortcut(QKeySequence("F11"), self)
        self._toggle_fullscreen_shortcut.activated.connect(self._toggle_fullscreen)

    def _toggle_fullscreen(self):
        """
        F11: bascule plein ecran <-> etat precedent.
        - si la fenetre etait maximisee avant le plein ecran, on y revient.
        - sinon on revient en mode normal.
        """
        if self.isFullScreen():
            if self._was_maximized_before_fullscreen:
                self.showMaximized()
            else:
                self.showNormal()
            return

        self._was_maximized_before_fullscreen = self.isMaximized()
        self.showFullScreen()

    def _apply_window_stylesheet(self):
        p = theme.manager.p
        tabs_style = ""
        if self._startup_mode == "mosaic":
            bg = "#111111" if not theme.manager.is_dark() else "#e4e9ef"
            fg = "#ffffff" if not theme.manager.is_dark() else "#111111"
            tabs_style = f"""QTabWidget#MainTabWidget > QTabBar::tab {{ background: {p.BG_CARD}; color: {p.TEXT}; border: 1px solid {p.BORDER}; border-radius: 13px; padding: 5px 13px; margin: 3px 4px; }}
                QTabWidget#MainTabWidget > QTabBar::tab:selected {{ background: {bg}; color: {fg}; border-color: {bg}; }}"""
        self.setStyleSheet(f"""
            QMainWindow#MainWindow {{
                background-color: {p.BG_DARK};
            }}
            QTabWidget#MainTabWidget {{
                background-color: {p.BG_DARK};
            }}
            QTabWidget#MainTabWidget::pane {{
                border: none;
                background-color: {p.BG_DARK};
            }}
            {tabs_style}
        """)

    def _update_theme_button_icon(self):
        self.theme_button.set_icon_name("sun" if theme.manager.is_dark() else "moon")

    def _on_theme_changed(self, _name: str):
        self._update_theme_button_icon()
        self._apply_window_stylesheet()

    def closeEvent(self, event):
        """Nettoyage lors de la fermeture de la fenÃªtre principale"""
        self._exit_procedure()
        # Fermer aussi la fenÃªtre d'enregistrement si ouverte
        try:
            self.record_widget.close()
        except Exception:
            pass
        event.accept()

    def _exit_procedure(self):
        """Actions de nettoyage avant fermeture"""
        if self._exit_started:
            return
        self._exit_started = True
        if hasattr(self, "jardin_companion"):
            self.jardin_companion.shutdown()
        logger.info("Fermeture de l'application proprement...")
        if self._preferences_dialog is not None:
            self._preferences_dialog.close()
        if self._mosaic_workspace is not None:
            try:
                self._mosaic_workspace.shutdown()
            except Exception:
                logger.exception("MosaicWorkspace: arrêt impossible")
        try:
            self.activity_tray.shutdown()
        except Exception:
            logger.exception("ActivityTrayWidget: shutdown impossible")
        try:
            self.activity_service.shutdown()
        except Exception:
            logger.exception("ActivityService: shutdown impossible")
        self.app_context.shutdown()
        app = QApplication.instance()
        if app is not None:
            app.setProperty("samplerod_integrated_da", self._original_da_property)
            theme.manager.refresh_palette()
            if self._original_app_font is not None: app.setFont(self._original_app_font)
        # TODO: autres nettoyages (sauvegarde, etc.)

    def _increment_badge(self):
        """IncrÃ©mente le badge et lâ€™affiche."""
        self._unread_count += 1
        self._notif_badge.setText(str(self._unread_count))
        self._notif_badge.show()

    def _clear_badge(self):
        """Remet le compteur Ã  zÃ©ro et masque le badge."""
        self._unread_count = 0
        self._notif_badge.hide()


    # ------------------------------------------------------------------ Helpers UI
    def _make_settings_group(self, title: str, description: str, widget: QWidget) -> QGroupBox:
        """Encadre un widget de reglages avec un titre et une description.

        Donne leur aspect uniforme a tous les blocs de l'onglet Parametres.
        """
        group = QGroupBox(title)
        layout = QVBoxLayout(group)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        if description:
            desc_label = QLabel(description)
            desc_label.setWordWrap(True)
            desc_label.setObjectName("SettingsDesc")
            layout.addWidget(desc_label)

        layout.addWidget(widget)
        return group

    def _on_notif_button_clicked(self):
        # on inverse la visibilitÃ© du centre
        visible = not self.notif_center.isVisible()
        self.notif_center.setVisible(visible)
        # si on vient de l'ouvrir, on remet le badge Ã  zÃ©ro
        if visible:
            self._clear_badge()
