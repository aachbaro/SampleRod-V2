"""Preferences page for the integrated Jardin companion."""
from pathlib import Path
import io

from PySide6.QtCore import Qt, QUrl, QSignalBlocker
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QListWidget, QPushButton, QVBoxLayout, QWidget,
    QMessageBox, QFileDialog,
)
from frontend.jardin_companion import startup_enabled, set_startup


class JardinCompanionSettings(QWidget):
    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        intro = QLabel("Associe ce PC à Jardin. Une connexion sortante uniquement : aucun port ouvert.")
        self._text(intro)
        layout.addWidget(intro)
        self.status = QLabel()
        self._text(self.status)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.pair = QPushButton("Associer par QR")
        self.pair.clicked.connect(controller.pair)
        self.forget = QPushButton("Dissocier")
        self.forget.clicked.connect(self._forget)
        buttons.addWidget(self.pair)
        buttons.addWidget(self.forget)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.qr = QLabel()
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.qr)
        self.link = QPushButton("Ouvrir le lien d'association")
        self.link.clicked.connect(self._open_link)
        layout.addWidget(self.link)
        self.last_url = None

        label = QLabel("Bibliothèque à synchroniser")
        self._text(label)
        layout.addWidget(label)
        self.library = QComboBox()
        self.library.setMinimumWidth(0)
        self.library.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        row = QHBoxLayout()
        row.addWidget(self.library, 1)
        choose = QPushButton("Dossier…")
        choose.clicked.connect(self._choose_root)
        row.addWidget(choose)
        layout.addLayout(row)
        self.library.currentIndexChanged.connect(self._select_library)
        self.controller.app_context.settings.librariesChanged.connect(self._libraries)

        self.auto = QCheckBox("Envoyer automatiquement les nouveaux sons à l'ouverture de SampleRod")
        self.auto.setChecked(controller.auto_upload)
        self.auto.toggled.connect(controller.set_auto_upload)
        layout.addWidget(self.auto)
        self.startup = QCheckBox("Ouvrir SampleRod au démarrage de Windows (session utilisateur)")
        try:
            self.startup.setChecked(startup_enabled())
        except OSError:
            self.startup.setEnabled(False)
        self.startup.toggled.connect(self._startup)
        layout.addWidget(self.startup)
        self.rec = QCheckBox("Autoriser Jardin à démarrer/arrêter l'enregistreur (dossier sélectionné dans REC)")
        self.rec.setChecked(controller.remote_rec)
        self.rec.toggled.connect(controller.set_remote_rec)
        layout.addWidget(self.rec)

        row = QHBoxLayout()
        self.preview = QPushButton("Actualiser l'aperçu")
        self.preview.clicked.connect(lambda: controller.sync(upload=False))
        self.upload = QPushButton("Envoyer les nouveautés")
        self.upload.clicked.connect(lambda: controller.sync(upload=True))
        row.addWidget(self.preview)
        row.addWidget(self.upload)
        layout.addLayout(row)
        self.summary = QLabel()
        self._text(self.summary)
        layout.addWidget(self.summary)
        self.items = QListWidget()
        self.items.setMinimumHeight(90)
        self.items.setMaximumHeight(210)
        layout.addWidget(self.items)
        note = QLabel("Les renommages, retraits, modifications et conflits restent à vérifier. Aucun de ces changements n'est appliqué automatiquement. Pour les récupérer, ferme SampleRod puis mets à jour l'ancien compagnon Jardin avant d'utiliser son aperçu et sa récupération. Sa configuration existante reste inchangée.")
        self._text(note)
        layout.addWidget(note)
        controller.changed.connect(self.refresh)
        self._libraries()
        self.refresh()

    @staticmethod
    def _text(label):
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)

    def _open_link(self):
        if self.controller.qr_url:
            QDesktopServices.openUrl(QUrl(self.controller.qr_url))

    def _forget(self):
        answer = QMessageBox.question(self, "Dissocier ce PC", "Révoquer la connexion entre ce PC et Jardin ?",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.revoke()

    def _choose_root(self):
        path = QFileDialog.getExistingDirectory(self, "Dossier de bibliothèque Jardin", self.controller.library)
        if path:
            self.controller.set_library(str(Path(path).resolve()))
            self._libraries()

    def _select_library(self):
        self.controller.set_library(self.library.currentData() or "")
        self.library.setToolTip(self.library.currentData() or "")

    def _libraries(self, *_):
        saved = self.controller.library
        with QSignalBlocker(self.library):
            self.library.clear()
            self.library.addItem("Choisir une bibliothèque…", "")
            for item in sorted(self.controller.app_context.settings.libraries, key=lambda x:x.position):
                path = Path(item.path).resolve()
                self.library.addItem(path.name or str(path), str(path))
            index = self.library.findData(saved)
            if saved and index < 0:
                self.library.addItem(Path(saved).name or saved, saved)
                index = self.library.count() - 1
            self.library.setCurrentIndex(max(0, index))
        self.library.setToolTip(self.library.currentData() or "")

    def _startup(self, checked):
        try:
            set_startup(checked)
            if checked:
                self.auto.setChecked(True)
        except (OSError, RuntimeError) as exc:
            with QSignalBlocker(self.startup):
                self.startup.setChecked(not checked)
            QMessageBox.warning(self, "Démarrage Windows", str(exc))

    def refresh(self):
        c = self.controller
        self.status.setText(c.network_status)
        self.pair.setEnabled(not c.paired and not c.pair_busy)
        self.forget.setEnabled(c.paired and not c.revoking)
        self.preview.setEnabled(c.paired and bool(self.library.currentData()) and not c.sync_busy and not c.revoking)
        self.upload.setEnabled(self.preview.isEnabled() and not c.confirmed_recording)
        self.link.setVisible(bool(c.qr_url))
        self.qr.setVisible(bool(c.qr_url))
        if self.last_url != c.qr_url:
            self.last_url = c.qr_url
            self.qr.clear()
            if c.qr_url:
                try:
                    import qrcode
                    image = qrcode.make(c.qr_url, box_size=5, border=4).get_image()
                    with io.BytesIO() as data:
                        image.save(data, format="PNG")
                        pixmap = QPixmap()
                        pixmap.loadFromData(data.getvalue(), "PNG")
                        self.qr.setPixmap(pixmap)
                except (ImportError, ValueError, OSError):
                    self.qr.setText("QR indisponible. Utilise le lien d'association.")
        s = c.sync_status
        labels = {"idle":"À jour ou non vérifié", "checking":"Analyse en cours…",
                  "ready":"Nouveautés à envoyer", "review":"Vérification nécessaire", "error":"En pause"}
        self.summary.setText(
            f"{labels.get(s['state'], s['state'])} · {s['pending_uploads']} nouveaux · "
            f"{s['pending_changes']} choix Jardin · {s['conflicts']} conflits" +
            (f"\n{s['error']}" if s.get("error") else ""))
        self.items.clear()
        for item in s.get("preview", []):
            self.items.addItem(f"{'À vérifier' if item.get('risk') else 'Info'} · {item['kind']} · {item['label']}")
        self.items.setVisible(bool(s.get("preview")))


def attach_jardin_settings(panel, app_context):
    """Reuse the same controller for classic, integrated and modular settings."""
    controller = getattr(app_context, "jardin_companion", None)
    if controller is None:
        return panel
    panel._add_lazy_page("Jardin", lambda: panel._page([
        panel._card("Compagnon Jardin", "Association, synchronisation et REC distant.",
                    JardinCompanionSettings(controller))]))
    return panel
