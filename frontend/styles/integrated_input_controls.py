"""Integrated Qt control surfaces. Real input widgets, native interaction."""
from __future__ import annotations

from PySide6.QtCore import QObject, QEvent, Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (QApplication, QAbstractItemView, QAbstractSpinBox, QComboBox,
                              QStyledItemDelegate, QStyleOptionViewItem)

_CONTROL_MARKER = "/* samplerod-integrated-input */"
_POPUP_MARKER = "/* samplerod-integrated-combo-popup */"
_VIEW_MARKER = "/* samplerod-integrated-combo-view */"


def input_controls_qss(p):
    # Reuse the repository’s themed vector paths and @2x raster cache.
    from frontend.ui.icons import icon_qss_url
    down = icon_qss_url("chevron-down", 14, p["TEXT"])
    up_small = icon_qss_url("chevron-up", 12, p["TEXT"])
    down_small = icon_qss_url("chevron-down", 12, p["TEXT"])
    up_disabled = icon_qss_url("chevron-up", 12, p["TEXT_MUTED"])
    down_disabled = icon_qss_url("chevron-down", 12, p["TEXT_MUTED"])
    return f"""
    QComboBox, QAbstractSpinBox, QSpinBox, QDoubleSpinBox {{
        background-color: {p['BG_CARD']}; color: {p['TEXT']};
        border: 1px solid {p['BORDER']}; border-radius: 13px;
        padding: 2px 8px; padding-right: 24px; min-height: 20px;
        selection-background-color: {p['BG_HOVER']}; selection-color: {p['TEXT']};
    }}
    QComboBox:hover, QAbstractSpinBox:hover {{ border-color: {p['TEXT_MUTED']}; }}
    QComboBox:focus, QAbstractSpinBox:focus {{ border-color: {p['TEXT']}; }}
    QComboBox:disabled, QAbstractSpinBox:disabled {{
        color: {p['TEXT_MUTED']}; border-color: {p['BORDER_LIGHT']};
    }}
    QComboBox QLineEdit, QAbstractSpinBox QLineEdit {{
        background: transparent; border: 0; border-radius: 0; padding: 0;
        color: {p['TEXT']};
        selection-background-color: {p['BG_HOVER']}; selection-color: {p['TEXT']};
    }}
    QComboBox::drop-down {{
        background: transparent; border: none; width: 23px;
        subcontrol-origin: border; subcontrol-position: center right;
        margin-right: 2px; border-radius: 0;
    }}
    QComboBox::down-arrow {{ image: {down}; width: 14px; height: 14px; }}
    QAbstractSpinBox::up-button, QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin: border; subcontrol-position: top right;
        width: 20px; margin-right: 3px; margin-top: 2px;
        border: none; border-radius: 4px; background: transparent;
    }}
    QAbstractSpinBox::down-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: border; subcontrol-position: bottom right;
        width: 20px; margin-right: 3px; margin-bottom: 2px;
        border: none; border-radius: 4px; background: transparent;
    }}
    QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover,
    QSpinBox::up-button:hover, QSpinBox::down-button:hover,
    QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
        background: {p['BG_HOVER']};
    }}
    QAbstractSpinBox::up-arrow, QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
        image: {up_small}; width: 12px; height: 10px;
    }}
    QAbstractSpinBox::down-arrow, QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
        image: {down_small}; width: 12px; height: 10px;
    }}
    QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off,
    QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off,
    QDoubleSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:off {{
        image: {up_disabled};
    }}
    QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off,
    QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off,
    QDoubleSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:off {{
        image: {down_disabled};
    }}
    """


def combo_view_qss(p):
    return f"""
    QAbstractItemView {{
        background-color: {p['BG_CARD']}; color: {p['TEXT']};
        border: none; border-radius: 0; padding: 3px; outline: none;
        selection-background-color: {p['BG_HOVER']}; selection-color: {p['TEXT']};
    }}
    QAbstractItemView::item {{
        background-color: {p['BG_CARD']}; color: {p['TEXT']};
        padding: 4px 7px; min-height: 20px; border: 0; border-radius: 4px;
    }}
    QAbstractItemView::item:hover, QAbstractItemView::item:selected {{
        background-color: {p['BG_HOVER']}; color: {p['TEXT']};
    }}
    QAbstractItemView::item:disabled {{ color: {p['TEXT_MUTED']}; }}
    """


def combo_popup_qss(p):
    return f"""
    QFrame[comboPopupSurface="true"] {{
        background-color: {p['BG_CARD']};
        color: {p['TEXT']}; border: 1px solid {p['BORDER']};
        border-radius: 0; padding: 0;
    }}
    """


class _ComboListDelegate(QStyledItemDelegate):
    # The native menu delegate hardcodes middle elision and a rectangular
    # selection frame. Use the standard styled-view delegate while retaining
    # model roles, icons, disabled items, keyboard and selection behavior.
    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        opt.textElideMode = Qt.TextElideMode.ElideRight
        super().paint(painter, opt, index)

    def sizeHint(self, option, index):
        result = super().sizeHint(option, index)
        result.setHeight(max(26, result.height()))
        return result


class IntegratedInputSurface(QObject):
    """Style only the controls/popup belonging to integrated mode.

    A widget-local suffix is essential: several modules deliberately have
    inherited object-name-specific QSS. Preserve that original QSS and
    remove our suffix when switching back to the classic workspace.
    """
    def __init__(self, app, palette_provider):
        super().__init__(app)
        self._palette_provider = palette_provider
        self._busy = set()
        self._key = None
        self._control_css = ""
        self._original_popup = {}
        self._original_views = {}

    def control_css(self):
        p = self._palette_provider()
        key = tuple(p.items())
        if self._key != key:
            self._key = key
            self._control_css = input_controls_qss(p)
        return self._control_css

    @staticmethod
    def _active():
        app = QApplication.instance()
        return bool(app and app.property("samplerod_integrated_da"))

    def _set_suffix(self, widget, marker, suffix):
        ident = id(widget)
        if ident in self._busy:
            return
        current = widget.styleSheet()
        base = current.split(marker, 1)[0]
        updated = base + marker + suffix if suffix else base
        if updated == current:
            return
        self._busy.add(ident)
        try:
            widget.setStyleSheet(updated)
        finally:
            self._busy.discard(ident)

    @staticmethod
    def _palette(widget, p):
        palette = widget.palette()
        for role, value in ((QPalette.ColorRole.Window, p["BG_CARD"]),
                            (QPalette.ColorRole.Base, p["BG_CARD"]),
                            (QPalette.ColorRole.WindowText, p["TEXT"]),
                            (QPalette.ColorRole.Text, p["TEXT"]),
                            (QPalette.ColorRole.Highlight, p["BG_HOVER"]),
                            (QPalette.ColorRole.HighlightedText, p["TEXT"])):
            palette.setColor(role, QColor(value))
        widget.setPalette(palette)
        widget.setAutoFillBackground(True)

    def _style_popup(self, popup):
        p = self._palette_provider()
        if popup not in self._original_popup:
            popup.destroyed.connect(lambda *_args, key=popup: self._original_popup.pop(key, None))
            self._original_popup[popup] = (
                popup.palette(), popup.autoFillBackground(),
                popup.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground),
                popup.minimumWidth(), popup.maximumWidth(),
            )
        popup.setProperty("comboPopupSurface", True)
        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        popup.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._set_suffix(popup, _POPUP_MARKER, combo_popup_qss(p))
        self._palette(popup, p)
        combo = popup.parentWidget()
        if not isinstance(combo, QComboBox):
            return
        view = popup.findChild(QAbstractItemView)
        if view is not None:
            viewport = view.viewport()
            if view not in self._original_views:
                view.destroyed.connect(lambda *_args, key=view: self._original_views.pop(key, None))
                self._original_views[view] = (
                    view.palette(), view.autoFillBackground(),
                    view.horizontalScrollBarPolicy(), view.textElideMode(),
                    viewport.palette(), viewport.autoFillBackground(), viewport.styleSheet(),
                    view.itemDelegate(),
                )
            # Do not replace custom delegates belonging to individual tools.
            delegate = view.itemDelegate()
            if delegate is not None and delegate.metaObject().className() == "QComboMenuDelegate":
                view.setItemDelegate(_ComboListDelegate(view))
            self._set_suffix(view, _VIEW_MARKER, combo_view_qss(p))
            self._palette(view, p)
            self._palette(viewport, p)
            self._set_suffix(viewport, _VIEW_MARKER, f"background-color: {p['BG_CARD']};")
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            view.setTextElideMode(Qt.TextElideMode.ElideRight)

    def _fit_popup(self, popup):
        try:
            if not self._active() or popup is None or not popup.isVisible():
                return
            combo = popup.parentWidget()
            if not isinstance(combo, QComboBox):
                return
            screen = combo.screen().availableGeometry()
            width = max(1, min(combo.width(), screen.width()))
            x = combo.mapToGlobal(combo.rect().topLeft()).x()
            x = max(screen.left(), min(x, screen.right() - width + 1))
            # The native popup computed its height before our padded list
            # stylesheet was installed. Recalculate for the visible rows;
            # otherwise even a three-item list gets a needless scroll arrow.
            view = popup.findChild(QAbstractItemView)
            desired = popup.height()
            if view is not None and view.model() is not None:
                rows = min(view.model().rowCount(view.rootIndex()), combo.maxVisibleItems())
                if rows:
                    desired = max(desired, sum(max(26, view.sizeHintForRow(i)) for i in range(rows)) + 24)
            anchor = combo.mapToGlobal(combo.rect().topLeft())
            below = screen.bottom() - anchor.y() - combo.height() + 1
            above = anchor.y() - screen.top()
            open_below = below >= desired or below >= above
            height = max(1, min(desired, max(below if open_below else above, 1)))
            y = anchor.y() + combo.height() if open_below else anchor.y() - height
            popup.setMinimumWidth(width)
            popup.setMaximumWidth(width)
            popup.resize(width, height)
            popup.move(x, max(screen.top(), min(y, screen.bottom() - height + 1)))
            if view is not None and view.model() is not None and view.model().rowCount(view.rootIndex()) <= rows:
                view.scrollToTop()
        except RuntimeError:
            pass  # Qt may close/delete a popup before the queued callback.

    def _restore_popup_width(self, popup):
        original = self._original_popup.get(popup)
        if original:
            popup.setMinimumWidth(original[3])
            popup.setMaximumWidth(original[4])

    def _clear_popup(self, popup):
        original = self._original_popup.pop(popup, None)
        if original:
            popup.setMinimumWidth(original[3])
            popup.setMaximumWidth(original[4])
            popup.setPalette(original[0])
            popup.setAutoFillBackground(original[1])
            popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, original[2])
        self._set_suffix(popup, _POPUP_MARKER, "")
        popup.setProperty("comboPopupSurface", False)
        view = popup.findChild(QAbstractItemView)
        if view is not None:
            settings = self._original_views.pop(view, None)
            self._set_suffix(view, _VIEW_MARKER, "")
            if settings:
                view.setPalette(settings[0]); view.setAutoFillBackground(settings[1])
                view.setHorizontalScrollBarPolicy(settings[2]); view.setTextElideMode(settings[3])
                viewport = view.viewport()
                viewport.setPalette(settings[4]); viewport.setAutoFillBackground(settings[5])
                viewport.setStyleSheet(settings[6])
                if settings[7] is not None and isinstance(view.itemDelegate(), _ComboListDelegate):
                    delegate = view.itemDelegate()
                    view.setItemDelegate(settings[7])
                    delegate.deleteLater()

    def eventFilter(self, watched, event):  # noqa: N802
        etype = event.type()
        active = self._active()
        if isinstance(watched, (QComboBox, QAbstractSpinBox)):
            if etype in (QEvent.Type.Polish, QEvent.Type.Show, QEvent.Type.StyleChange):
                self._set_suffix(watched, _CONTROL_MARKER, self.control_css() if active else "")
        elif etype in (QEvent.Type.Polish, QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.StyleChange) and watched.isWidgetType():
            if watched.metaObject().className() == "QComboBoxPrivateContainer":
                if active and etype == QEvent.Type.Polish:
                    self._style_popup(watched)
                elif active and etype == QEvent.Type.Show:
                    self._style_popup(watched)
                    QTimer.singleShot(0, lambda popup=watched: self._fit_popup(popup))
                elif active and etype == QEvent.Type.Hide:
                    self._restore_popup_width(watched)
                elif not active and watched in self._original_popup:
                    self._clear_popup(watched)
        return False

    def refresh_existing_controls(self):
        # Called on every palette/mode change; hidden controls are included,
        # without eagerly creating popup models for hundreds of hit rows.
        app = QApplication.instance()
        for widget in app.allWidgets() if app else ():
            try:
                if isinstance(widget, (QComboBox, QAbstractSpinBox)):
                    self._set_suffix(widget, _CONTROL_MARKER, self.control_css() if self._active() else "")
                elif widget in self._original_popup:
                    if not self._active():
                        self._clear_popup(widget)
                    elif widget.isVisible():
                        self._style_popup(widget)
            except RuntimeError:
                pass
