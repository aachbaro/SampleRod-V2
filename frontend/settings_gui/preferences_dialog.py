"""Real preferences in a temporary window, with the original panel as its content."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
from frontend.styles import theme


class PreferencesDialog(QDialog):
    """Borrow the existing lazy settings host; do not create duplicate services."""

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.setObjectName("WorkspacePreferences")
        self.setWindowTitle("SampleRod · Préférences")
        self.setModal(False)
        self.resize(880, 620)
        self.setMinimumSize(520, 380)
        self._host = host
        self._tabs = None
        self._buttons = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)
        top = QHBoxLayout()
        title = QLabel("Préférences")
        title.setObjectName("PreferencesTitle")
        top.addWidget(title)
        top.addStretch(1)
        close = QPushButton("Fermer")
        close.setObjectName("PreferencesClose")
        close.clicked.connect(self.close)
        top.addWidget(close)
        root.addLayout(top)
        content = QHBoxLayout()
        content.setSpacing(14)
        self.navigation = QWidget(self)
        self.navigation.setObjectName("PreferencesSidebar")
        self.navigation.setFixedWidth(148)
        self._navigation_layout = QVBoxLayout(self.navigation)
        self._navigation_layout.setContentsMargins(0, 0, 0, 0)
        self._navigation_layout.setSpacing(6)
        self._navigation_layout.addStretch(1)
        content.addWidget(self.navigation)
        content.addWidget(host, 1)
        root.addLayout(content, 1)
        # removeTab()/setTabVisible(False) intentionally hides the borrowed
        # main-window page. Layout reparenting does not clear an explicit hide,
        # so the lazy panel can materialise invisibly while its sidebar works.
        host.show()
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        host.loaded.connect(self._bind_panel)
        if host.loaded_widget is not None:
            self._bind_panel(host.loaded_widget)
        else:
            host.ensure_loaded()
        theme.manager.themeChanged.connect(self._apply_styles)
        self._apply_styles()

    def _bind_panel(self, panel):
        if self._host is None or self._tabs is not None:
            return
        tabs = getattr(panel, "tabs", None)
        if tabs is None:
            return
        self._tabs = tabs
        # The host can already have been instantiated while hidden. Explicitly
        # expose its content and activate only the page selected by the tabs.
        self._host.show()
        panel.show()
        tabs.show()
        tabs.tabBar().hide()
        for index in range(tabs.count()):
            button = QPushButton(tabs.tabText(index))
            button.setObjectName("PreferencesNav")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumHeight(30)
            self._group.addButton(button, index)
            button.clicked.connect(lambda _checked, i=index: tabs.setCurrentIndex(i))
            self._navigation_layout.insertWidget(index, button)
            self._buttons[index] = button
        tabs.currentChanged.connect(self._sync_navigation)
        self._sync_navigation(tabs.currentIndex())

    def _sync_navigation(self, index):
        button = self._buttons.get(index)
        if button is not None:
            button.setChecked(True)
        if self._tabs is not None:
            page = self._tabs.currentWidget()
            if page is not None:
                page.show()
                ensure_loaded = getattr(page, "ensure_loaded", None)
                if callable(ensure_loaded):
                    ensure_loaded()

    def release_host(self):
        """Return ownership to the ordinary Settings tab before dialog deletion."""
        host = self._host
        if host is None:
            return None
        self._host = None
        try:
            host.loaded.disconnect(self._bind_panel)
        except (RuntimeError, TypeError):
            pass
        if self._tabs is not None:
            try:
                self._tabs.currentChanged.disconnect(self._sync_navigation)
            except (RuntimeError, TypeError):
                pass
            self._tabs.tabBar().show()
        self._tabs = None
        host.setParent(None)
        return host

    def _apply_styles(self, *_):
        p = theme.manager.p
        active_text = "#ffffff" if not theme.manager.is_dark() else "#111111"
        active = "#111111" if not theme.manager.is_dark() else "#e4e9ef"
        self.setStyleSheet(f"""
            QDialog#WorkspacePreferences {{ background: {p.BG_CARD}; }}
            QLabel#PreferencesTitle {{ color: {p.TEXT}; font-size: 24px; font-weight: 500; }}
            QWidget#PreferencesSidebar {{ background: transparent; }}
            QPushButton#PreferencesNav, QPushButton#PreferencesClose {{
                background: {p.BG_CARD}; color: {p.TEXT}; border: 1px solid {p.BORDER};
                border-radius: 15px; padding: 5px 12px; font-weight: 400;
            }}
            QPushButton#PreferencesNav:checked {{
                background: {active}; color: {active_text}; border-color: {active};
            }}
            QPushButton#PreferencesNav:hover:!checked, QPushButton#PreferencesClose:hover {{
                background: {p.BG_HOVER}; border-color: {p.BG_HOVER};
            }}
        """)
