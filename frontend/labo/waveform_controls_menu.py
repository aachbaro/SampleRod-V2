from __future__ import annotations

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QMenu
from frontend.ui import IconButton


def _containing_layout(layout, button):
    if layout is None:
        return None
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is button:
            return layout, index
        if item.layout() is not None:
            result = _containing_layout(item.layout(), button)
        elif item.widget() is not None:
            result = _containing_layout(item.widget().layout(), button)
        else:
            result = None
        if result is not None:
            return result
    return None


def append_waveform_menu(menu, wave):
    """Keep the original actions (including optional local live grid) intact."""
    for attr in ("loudness_button", "live_grid_button"):
        original = getattr(wave, attr, None)
        if original is None:
            continue
        action = menu.addAction(original.text())
        action.setToolTip(original.toolTip())
        action.setEnabled(original.isEnabled())
        action.setCheckable(original.isCheckable())
        if original.isCheckable():
            action.setChecked(original.isChecked())
        action.triggered.connect(lambda _checked=False, button=original: button.click())


def install_waveform_controls_menu(wave):
    """A concise menu in the integrated editor; legacy windows retain buttons.

    This is attached by the two host widgets after the real waveform is built,
    so it works with older WaveformWidget versions and optional live-grid tools.
    """
    app = QApplication.instance()
    if app is None or not app.property("samplerod_integrated_da"):
        return
    loudness = getattr(wave, "loudness_button", None)
    if loudness is None or getattr(wave, "waveform_options_button", None) is not None:
        return
    located = _containing_layout(wave.layout, loudness)
    if located is None:
        return
    toolbar, index = located
    trigger = IconButton("dots-vertical", tooltip="Outils de waveform", size="s")
    trigger.setAccessibleName("Outils de waveform")
    wave.waveform_options_button = trigger
    toolbar.insertWidget(index, trigger)
    for attr in ("loudness_button", "live_grid_button"):
        original = getattr(wave, attr, None)
        if original is not None:
            original.hide()
    menu = QMenu(trigger)
    append_waveform_menu(menu, wave)
    menu.aboutToShow.connect(lambda: (menu.clear(), append_waveform_menu(menu, wave)))
    trigger.clicked.connect(lambda: menu.popup(trigger.mapToGlobal(QPoint(0, trigger.height()))))
    wave.waveform_options_menu = menu
    # Preserve the plotting library's native right-click zoom/axes menu.
    view_menu = getattr(wave.plot.getViewBox(), "menu", None)
    if view_menu is not None:
        submenu = view_menu.addMenu("Outils de waveform")
        append_waveform_menu(submenu, wave)
        submenu.aboutToShow.connect(lambda: (submenu.clear(), append_waveform_menu(submenu, wave)))
