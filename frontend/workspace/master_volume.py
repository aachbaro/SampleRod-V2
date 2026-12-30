"""Compact shared application output attenuation, below the Bins panel."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QSizePolicy, QWidget

from frontend.ui import IconButton

_VOLUME_KEY = "playback/master_volume_percent"
_PREVIOUS_KEY = "playback/master_volume_previous"


def _read_percent(settings, key, fallback):
    try:
        return max(0, min(100, int(settings.value(key, fallback))))
    except (ValueError, TypeError, OverflowError):
        return fallback


class MasterVolumeControl(QWidget):
    """Volume slider for all preview outputs, in a single non-stretching row."""

    def __init__(self, audio_player, settings, parent=None):
        super().__init__(parent)
        self.setObjectName("MasterVolumeControl")
        self.setAccessibleName("Volume de lecture de SampleRod")
        self._player = audio_player
        self._settings = settings
        self._previous = _read_percent(settings, _PREVIOUS_KEY, 100) or 100
        value = _read_percent(settings, _VOLUME_KEY, 100)
        if value > 0:
            self._previous = value

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(34)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 1, 2, 1)
        layout.setSpacing(5)
        self.mute_button = IconButton("volume", size="s", parent=self)
        self.mute_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.mute_button.clicked.connect(self._toggle_mute)
        layout.addWidget(self.mute_button)

        self.slider = QSlider(Qt.Orientation.Horizontal, self)
        self.slider.setObjectName("MasterVolumeSlider")
        self.slider.setAccessibleName("Volume de lecture de SampleRod")
        self.slider.setRange(0, 100)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(10)
        self.slider.setMinimumWidth(44)
        self.slider.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.slider.setValue(value)
        self.slider.valueChanged.connect(self._on_value_changed)
        layout.addWidget(self.slider, 1)

        self.value_label = QLabel(self)
        self.value_label.setFixedWidth(37)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.value_label)
        self._refresh(value)
        setter = getattr(self._player, "set_playback_volume", None)
        if callable(setter):
            setter(value / 100.0)
        else:
            self.setEnabled(False)

    def _refresh(self, value):
        self.value_label.setText(f"{value}%")
        self.slider.setToolTip(f"Volume de lecture : {value}% — enregistrement et exports inchangés.")
        self.mute_button.set_icon_name("volume-off" if value == 0 else "volume")
        self.mute_button.setToolTip("Rétablir le son" if value == 0 else "Couper le son")
        self.mute_button.setAccessibleName(self.mute_button.toolTip())

    def _on_value_changed(self, value):
        setter = getattr(self._player, "set_playback_volume", None)
        if callable(setter):
            setter(value / 100.0)
        if value > 0:
            self._previous = value
            self._settings.setValue(_PREVIOUS_KEY, value)
        self._settings.setValue(_VOLUME_KEY, value)
        self._refresh(value)

    def _toggle_mute(self):
        self.slider.setValue(0 if self.slider.value() else self._previous)
