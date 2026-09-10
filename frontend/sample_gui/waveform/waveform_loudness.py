"""Modal, asynchronous loudness workbench with reversible listening preview."""
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                               QDoubleSpinBox, QPushButton, QComboBox, QFileDialog)

from backend.services.loudness import (process_loudness, process_peak, PeakLevel,
                                       export_compilation_versions)


def replace_audio(widget, audio):
    widget.stop_and_reset()
    widget.waveform_data = audio
    widget._draw_waveform()


class LoudnessDialog(QDialog):
    def __init__(self, widget):
        super().__init__(widget)
        self.widget = widget
        self.original = widget.waveform_data
        self.processed = None
        self.future = None
        self.exporting = False
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.setWindowTitle("Niveau audio · LUFS / crêtes")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        intro = QLabel("Mesure intégrée sur le son entier, même si une région est sélectionnée.\n"
                       "−6 LUFS est un volume perçu, différent d'une crête à −6 dBFS.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        hint = QLabel("Gain constant uniquement : dynamique conservée, sans compression ni limiteur.\n"
                      "Écoute : sélection courante, ou son entier en l'absence de sélection.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.mode = QComboBox()
        self.mode.addItem("Volume perçu · LUFS intégrés", "lufs")
        self.mode.addItem("Marge pour mastering · crêtes en dBFS", "peak")
        layout.addWidget(self.mode)
        self.mode_hint = QLabel("Volume moyen du morceau ; gain plafonné pour éviter les crêtes excessives.")
        self.mode_hint.setWordWrap(True)
        layout.addWidget(self.mode_hint)
        row = QHBoxLayout()
        row.addWidget(QLabel("Cible"))
        self.target = QDoubleSpinBox()
        self.target.setRange(-70, -5)
        self.target.setDecimals(1)
        self.target.setValue(-6)
        self.target.setSuffix(" LUFS")
        row.addWidget(self.target)
        self.ceiling_label = QLabel("Plafond de crêtes")
        row.addWidget(self.ceiling_label)
        self.ceiling = QDoubleSpinBox()
        self.ceiling.setRange(-9, 0)
        self.ceiling.setDecimals(1)
        self.ceiling.setValue(-1)
        self.ceiling.setSuffix(" dBTP")
        row.addWidget(self.ceiling)
        layout.addLayout(row)
        self.before = QLabel("Avant : mesure en cours…")
        self.after = QLabel("Après : —")
        layout.addWidget(self.before)
        layout.addWidget(self.after)
        self.status = QLabel("Le niveau change uniformément sur tout le son.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.prepare = QPushButton("Calculer le résultat")
        self.prepare.clicked.connect(lambda: self.start(True))
        layout.addWidget(self.prepare)
        listen = QHBoxLayout()
        self.listen_original = QPushButton("Écouter l'original")
        self.listen_result = QPushButton("Écouter le résultat")
        self.stop = QPushButton("Stop")
        self.listen_original.clicked.connect(lambda: self.preview(self.original))
        self.listen_result.clicked.connect(lambda: self.preview(self.processed))
        self.stop.clicked.connect(widget.stop_and_reset)
        for button in (self.listen_original, self.listen_result, self.stop):
            listen.addWidget(button)
        layout.addLayout(listen)
        self.export_both = QPushButton("Exporter les 2 versions : −6 LUFS + crêtes −6 dBFS…")
        self.export_both.setToolTip("Deux WAV 24 bits issus de l'original à l'ouverture du panneau, par gain constant.\n"
                                   "Préréglages fixes : −6 LUFS / −1 dBTP et crêtes −6 dBFS.")
        self.export_both.clicked.connect(self.export_versions)
        layout.addWidget(self.export_both)
        actions = QHBoxLayout()
        self.cancel = QPushButton("Fermer sans appliquer")
        self.cancel.clicked.connect(self.reject)
        self.apply = QPushButton("Appliquer au waveform")
        self.apply.clicked.connect(self.accept)
        actions.addWidget(self.cancel)
        actions.addWidget(self.apply)
        layout.addLayout(actions)
        self.target.valueChanged.connect(self.invalidate)
        self.ceiling.valueChanged.connect(self.invalidate)
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.poll)
        self.start(False)

    def change_mode(self):
        peak = self.mode.currentData() == "peak"
        self.target.setRange(-70, 0 if peak else -5)
        self.target.setSuffix(" dBFS" if peak else " LUFS")
        self.target.setValue(-6)
        self.ceiling.setVisible(not peak)
        self.ceiling_label.setVisible(not peak)
        self.mode_hint.setText(
            "Crête maximale à la cible, par gain constant. Dynamique conservée, sans limiteur."
            if peak else "Volume moyen du morceau ; gain plafonné pour éviter les crêtes excessives.")
        self.start(False)

    def set_busy(self, busy):
        for control in (self.prepare, self.target, self.ceiling, self.mode, self.export_both):
            control.setEnabled(not busy)

    def export_versions(self):
        folder = QFileDialog.getExistingDirectory(self, "Dossier pour les deux versions")
        if not folder:
            return
        self.invalidate()
        self.set_busy(True)
        self.exporting = True
        self.cancel.setEnabled(False)
        self.status.setText("Export des deux versions depuis l'original…")
        name = Path(getattr(self.widget, "audio_file_path", "") or "audio").stem
        self.future = self.executor.submit(export_compilation_versions, self.original,
                                           self.widget.sample_rate, folder, name)
        self.timer.start()

    def invalidate(self):
        self.widget.stop_and_reset()
        self.widget.waveform_data = self.original
        self.processed = None
        self.after.setText("Après : recalculez avec les nouveaux réglages.")
        self.apply.setEnabled(False)
        self.listen_result.setEnabled(False)

    def start(self, normalize):
        self.invalidate()
        self.set_busy(True)
        self.status.setText("Traitement en cours… Vous pouvez fermer cette fenêtre à tout moment.")
        processor = process_peak if self.mode.currentData() == "peak" else process_loudness
        self.future = self.executor.submit(processor, self.original,
                                           self.widget.sample_rate,
                                           self.target.value() if normalize else None,
                                           self.ceiling.value())
        self.timer.start()

    @staticmethod
    def describe(metrics):
        if isinstance(metrics, PeakLevel):
            return (f"crête maximale {metrics.sample_peak:.2f} dBFS"
                    if math.isfinite(metrics.sample_peak) else "silence / niveau non mesurable")
        if not math.isfinite(metrics.integrated):
            return "silence / niveau non mesurable"
        return (f"{metrics.integrated:.1f} LUFS · crête {metrics.true_peak:.1f} dBTP"
                f" · dynamique LRA {metrics.loudness_range:.1f} LU")

    def poll(self):
        if not self.future.done():
            return
        self.timer.stop()
        self.set_busy(False)
        self.cancel.setEnabled(True)
        if self.exporting:
            self.exporting = False
            try:
                destination, metrics = self.future.result()
                self.status.setText(
                    f"Deux WAV 24 bits exportés dans :\n{destination}\n"
                    f"Version LUFS : {metrics.integrated:.2f} LUFS mesurés. "
                    + ("Cible non atteinte ; voir Mesures.txt." if abs(metrics.integrated + 6) > .2
                       else "Crêtes de l'autre version : −6 dBFS."))
            except Exception as exc:
                self.status.setText(f"Export impossible : {exc}")
            return
        try:
            before, self.processed, after = self.future.result()
            self.before.setText("Avant : " + self.describe(before))
            if after is None:
                self.after.setText("Après : —")
                level = before.sample_peak if isinstance(before, PeakLevel) else before.integrated
                gain = self.target.value() - level
                self.status.setText(
                    f"Gain théorique : {gain:+.1f} dB. Calculez pour vérifier le résultat et les crêtes."
                    if math.isfinite(gain) else "Le silence ne peut pas être normalisé.")
            else:
                self.after.setText("Après : " + self.describe(after))
                level = after.sample_peak if isinstance(after, PeakLevel) else after.integrated
                reached = abs(level - self.target.value()) <= 0.2
                self.status.setText(
                    ("Cible atteinte. " if reached else "Cible non atteinte : plafond de crêtes prioritaire, dynamique conservée. ")
                    + "Comparez à l'écoute avant d'appliquer. Annulation possible avec Ctrl+Z.")
                self.apply.setEnabled(True)
                self.listen_result.setEnabled(True)
        except Exception as exc:
            self.status.setText(str(exc))

    def preview(self, audio):
        if audio is not None:
            self.widget.stop_and_reset()
            self.widget.waveform_data = audio
            try:
                self.widget.play_from_start()
            except Exception as exc:
                self.widget.stop_and_reset()
                self.status.setText(f"Écoute indisponible : {exc}")

    def done(self, result):
        if self.exporting:
            return  # Keep export destination/errors visible until disk writes finish.
        self.timer.stop()
        self.executor.shutdown(wait=False, cancel_futures=True)
        replace_audio(self.widget, self.original)
        super().done(result)


def open_loudness(widget):
    if widget.waveform_data is None or not widget.allow_cut_export:
        return
    widget.stop_and_reset()
    dialog = LoudnessDialog(widget)
    if dialog.exec() == QDialog.DialogCode.Accepted and dialog.processed is not None:
        widget._push_history({"action": "loudness", "before": dialog.original,
                              "after": dialog.processed})
        replace_audio(widget, dialog.processed)
    dialog.deleteLater()
