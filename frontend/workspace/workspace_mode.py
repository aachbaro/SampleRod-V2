"""Workspace selection without creating a second audio workspace in one process."""
from __future__ import annotations

import os

MODE_KEY = "workspace_ui_mode_v2"
MODE_ENV = "SAMPLEROD_UI_MODE"
MODES = ("mosaic", "classic", "modular")
MODE_LABELS = {
    "mosaic": "Atelier intégré",
    "classic": "Atelier classique",
    "modular": "Fenêtres modulaires",
}


def startup_mode(settings, environ=None) -> str:
    """The new integrated atelier is the default; old sessions remain untouched.

    The explicit environment override is a recovery path, not a persistent change.
    """
    override = (os.environ if environ is None else environ).get(MODE_ENV, "")
    if override in MODES:
        return override
    selected = settings.value(MODE_KEY, "mosaic", type=str)
    return selected if selected in MODES else "mosaic"


def remember_mode(settings, mode: str) -> None:
    if mode not in MODES:
        raise ValueError(f"Unknown SampleRod workspace: {mode}")
    settings.setValue(MODE_KEY, mode)
    settings.sync()
