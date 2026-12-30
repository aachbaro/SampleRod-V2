"""Physical top-row hit shortcuts, with layout-aware displayed letters."""
from __future__ import annotations

import os
from PySide6.QtCore import QLocale, Qt

AZERTY = "AZERTYUIOP"
QWERTY = "QWERTYUIOP"
# Preserve the four familiar positions and map the rest to the remaining
# classes. The two overflow classes are still reachable without the mouse.
ROW_CLASSES = ("kick", "snare", "closed_hat", "snare_ghost", "kick_ghost",
               "snare_ruff", "clap", "open_hat", "crash", "ride")
SHIFT_CLASSES = ("tom", "perc")


def _windows_row() -> str | None:
    if os.name != "nt":
        return None
    try:
        import ctypes
        user32 = ctypes.windll.user32
        layout_for_thread = user32.GetKeyboardLayout
        layout_for_thread.argtypes = [ctypes.c_uint]
        layout_for_thread.restype = ctypes.c_void_p
        map_key = user32.MapVirtualKeyExW
        map_key.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
        map_key.restype = ctypes.c_uint
        layout = layout_for_thread(0)
        codes = [map_key(scan, 3, layout) for scan in range(0x10,0x1a)]
        if all(ord("A") <= code <= ord("Z") for code in codes) and len(set(codes)) == 10:
            return "".join(chr(code) for code in codes)
    except (AttributeError, OSError, ValueError):
        pass
    return None


def keyboard_top_row() -> str:
    actual = _windows_row()
    if actual:
        return actual
    return AZERTY if QLocale.system().language() == QLocale.Language.French else QWERTY


def hit_class_for_key(event, *, row: str | None = None, windows: bool | None = None) -> str | None:
    modifiers = event.modifiers()
    if modifiers not in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
        return None
    if windows is None:
        windows = os.name == "nt"
    scan = int(event.nativeScanCode()) if windows else 0
    if scan:
        # Windows set-1 physical row, regardless of remapped letter. Do not
        # map non-row keys merely because they have the same logical character.
        if not 0x10 <= scan <= 0x19:
            return None
        position = scan - 0x10
    else:
        row = row or keyboard_top_row()
        key = int(event.key())
        if not ord("A") <= key <= ord("Z") or chr(key) not in row:
            return None
        position = row.index(chr(key))
    if modifiers == Qt.KeyboardModifier.ShiftModifier:
        return SHIFT_CLASSES[position] if position < len(SHIFT_CLASSES) else None
    return ROW_CLASSES[position]


def shortcut_for_class(label: str, row: str | None = None) -> str:
    row = row or keyboard_top_row()
    if label in ROW_CLASSES:
        return row[ROW_CLASSES.index(label)]
    if label in SHIFT_CLASSES:
        return "Maj+" + row[SHIFT_CLASSES.index(label)]
    return ""


def keyboard_help_text(row: str | None = None) -> str:
    row = row or keyboard_top_row()
    return f"↑↓ écouter · ←→ type · {row} classes · Maj+{row[0]}/{row[1]} Tom/Perc · Espace rejouer"


def keyboard_help_detail(row: str | None = None) -> str:
    row = row or keyboard_top_row()
    return " · ".join(f"{shortcut_for_class(label,row)} : {label.replace('_',' ').title()}"
                      for label in (*ROW_CLASSES,*SHIFT_CLASSES))
