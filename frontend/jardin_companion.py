"""Qt orchestration for the outbound Jardin companion.

All HTTP and library scans execute in daemon workers; the real recorder is
controlled only on the Qt thread. No inbound port or implicit file mutation.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlparse

from PySide6.QtCore import QObject, QSettings, QTimer, Signal

from backend.services.jardin_companion import (
    AppendOnlySync, CompanionError, DeviceClient, SERVER, command_expired,
    preview_status, protected_token,
)

logger = logging.getLogger(__name__)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "SampleRodJardin"


def startup_enabled():
    if os.name != "nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, RUN_NAME)[0])
    except FileNotFoundError:
        return False


def set_startup(enabled):
    """Explicit local opt-in at Windows sign-in; never set on app startup."""
    if os.name != "nt":
        raise RuntimeError("Démarrage Windows uniquement.")
    import winreg
    if not enabled:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, RUN_NAME)
        except FileNotFoundError:
            pass
        return
    if getattr(sys, "frozen", False):
        command = subprocess.list2cmdline([sys.executable])
    else:
        launcher = Path(__file__).resolve().parents[1] / "launch-samplerod.bat"
        # This launcher changes into its own directory, preserving relative DB paths.
        path = str(launcher)
        if not launcher.is_file() or any(ch in path for ch in '%"\r\n&|<>^!'):
            raise RuntimeError("Lanceur SampleRod non disponible.")
        cmd = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe")
        command = subprocess.list2cmdline([cmd]) + ' /d /c ""' + path + '""'
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                           winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, command)


class JardinCompanionController(QObject):
    changed = Signal()
    _completed = Signal(str, int, object, object)

    def __init__(self, app_context, record_widget, parent=None, *, settings=None,
                 client_factory=DeviceClient, secure=protected_token, sync_factory=AppendOnlySync):
        super().__init__(parent)
        self.app_context = app_context
        self.record_widget = record_widget
        self.recorder = app_context.recorder
        self.settings = settings if settings is not None else QSettings("SampleRod", "JardinCompanion")
        self.client_factory = client_factory
        self.secure = secure
        self.sync_factory = sync_factory
        self.generation = 0
        self.closed = False
        self.pairing = None
        self.token = None
        self.device_id = self.settings.value("device_id", "", type=str)
        self.auto_upload = self.settings.value("auto_upload", False, type=bool)
        self.remote_rec = self.settings.value("remote_rec", False, type=bool)
        self.library = self.settings.value("library", "", type=str)
        self.network_status = "Non associé"
        self.sync_status = preview_status()
        self.pending_command = None
        self.revoking = False
        self.poll_busy = False
        self.pair_busy = False
        self.sync_busy = False
        self.confirmed_recording = bool(getattr(self.recorder, "is_recording", False))
        self.cancel_sync = threading.Event()
        self.last_sync = -1e20
        self._completed.connect(self._finish)
        signal = getattr(self.recorder, "recordingStateConfirmed", None)
        if signal is not None:
            signal.connect(self._recording_confirmed)
        self._load_token()
        self.timer = QTimer(self)
        self.timer.setInterval(2500)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    @property
    def paired(self):
        return bool(self.token and self.device_id)

    @property
    def qr_url(self):
        return self.pairing.get("qr_url", "") if self.pairing else ""

    def _load_token(self):
        value = self.settings.value("device_secret", "", type=str)
        if not value:
            return
        try:
            self.token = self.secure(value, decrypt=True)
            if not self.device_id:
                self.token = None
            self.network_status = "Connexion à Jardin…" if self.token else "Non associé"
        except Exception:
            self.network_status = "Identifiant protégé indisponible : associer de nouveau."

    def _work(self, label, callback):
        generation = self.generation
        def run():
            try:
                result, failure = callback(), None
            except Exception as exc:
                result, failure = None, exc
            try:
                self._completed.emit(label, generation, result, failure)
            except RuntimeError:
                pass  # Qt owner already destroyed; never apply a late result.
        threading.Thread(target=run, daemon=True, name=f"Jardin-{label}").start()

    def tick(self):
        if self.closed:
            return
        self._expire_rec()
        if self.pairing and not self.pair_busy:
            if command_expired({"expires_at": self.pairing["expires_at"]}):
                self.pairing = None
                self.network_status = "QR expiré, génère un nouveau code."
                self.changed.emit()
            else:
                pending = self.pairing.copy()
                self.pair_busy = True
                self._work("pair_status", lambda: self.client_factory(pending["device_token"])
                           .pair_status(pending["pairing_id"]))
        if self.paired and not self.poll_busy and not self.revoking:
            token = self.token
            self.poll_busy = True
            status = dict(self.sync_status)
            recording = self.confirmed_recording
            rec_enabled = self.rec_enabled
            self._work("poll", lambda: self.client_factory(token).poll(recording, status, rec_enabled))
        if (self.paired and not self.revoking and self.auto_upload and self.library and not self.sync_busy and
                self.confirmed_recording is False and not getattr(self.recorder, "is_recording", False) and
                time.monotonic() - self.last_sync >= 120):
            self.sync(upload=True)

    def pair(self):
        if self.closed or self.paired or self.pair_busy:
            return
        self.pairing = None
        self.pair_busy = True
        self.network_status = "Création du QR…"
        self.changed.emit()
        self._work("pair_start", lambda: self.client_factory().pair_start(socket.gethostname()[:80]))

    def revoke(self):
        if not self.paired or self.closed:
            return
        self.revoking = True
        self.cancel_sync.set()
        token = self.token
        self.network_status = "Révocation en cours…"
        self.changed.emit()
        self._work("revoke", lambda: self.client_factory(token).revoke())

    def forget(self):
        """Forget locally; phone-side revocation remains available in Jardin."""
        self.cancel_sync.set()
        self.generation += 1
        self.token = None
        self.device_id = ""
        self.pairing = None
        self.pair_busy = self.poll_busy = self.sync_busy = self.revoking = False
        self.pending_command = None
        self.network_status = "Non associé · révoque aussi cet appareil dans Jardin."
        self.sync_status = preview_status()
        for key in ("device_secret", "device_id", "receipts"):
            self.settings.remove(key)
        self.settings.sync()
        self.changed.emit()

    def set_library(self, value):
        if value == self.library:
            return
        self.cancel_sync.set()
        self.library = value
        self.settings.setValue("library", value)
        self.settings.sync()
        self.last_sync = -1e20
        self.changed.emit()

    def set_auto_upload(self, enabled):
        self.auto_upload = bool(enabled)
        self.settings.setValue("auto_upload", self.auto_upload)
        if not enabled:
            self.cancel_sync.set()
        else:
            self.last_sync = -1e20
        self.settings.sync()
        self.changed.emit()

    def set_remote_rec(self, enabled):
        self.remote_rec = bool(enabled)
        self.settings.setValue("remote_rec", self.remote_rec)
        self.settings.sync()
        self.changed.emit()

    def selected_library(self):
        # The sync root can be the parent of several recorder folders.
        if not self.library:
            return None
        root = Path(self.library).resolve()
        return root if root.is_dir() else None

    @property
    def rec_enabled(self):
        if not self.remote_rec or self.revoking:
            return False
        try:
            return bool(self.recorder.worker.is_alive() and
                        (self.confirmed_recording or self.recording_destination()))
        except (AttributeError, OSError):
            return False

    def recording_destination(self):
        try:
            selected = self.record_widget.library_selected
            if selected < 0:
                return None
            root = Path(self.app_context.settings.libraries[selected].path).resolve()
            return root if root.is_dir() else None
        except (IndexError, TypeError, AttributeError):
            return None

    def sync(self, *, upload=False):
        if self.closed or not self.paired or self.sync_busy or self.revoking:
            return
        root = self.selected_library()
        if root is None:
            self.sync_status = preview_status("review", conflicts=1, message="Choisis une bibliothèque locale.")
            self.changed.emit()
            return
        if upload and (self.confirmed_recording or getattr(self.recorder, "is_recording", False)):
            self.sync_status = preview_status("review", message="Termine d'abord l'enregistrement.")
            self.changed.emit()
            return
        from backend.db import engine
        db = engine.url.database
        database = Path(db).resolve() if db and db != ":memory:" and Path(db).is_file() else None
        self.cancel_sync = threading.Event()
        event = self.cancel_sync
        client, library = self.client_factory(self.token), str(root)
        self.sync_busy = True
        self.last_sync = time.monotonic()
        self.sync_status = preview_status("checking")
        self.changed.emit()
        self._work("sync", lambda: (library, self.sync_factory(root, client, database,
                   cancel=event.is_set).run(upload=upload)))

    def _finish(self, label, generation, result, failure):
        if self.closed or generation != self.generation:
            return
        if label == "sync":
            self.sync_busy = False
            if failure:
                self.sync_status = preview_status("error", message=self._message(failure))
            elif result[0] == self.library:
                self.sync_status = result[1]
        elif label in ("pair_start", "pair_status"):
            self.pair_busy = False
            if failure:
                self.network_status = self._message(failure)
            elif label == "pair_start":
                url = urlparse(result.get("qr_url", ""))
                if (url.scheme + "://" + url.netloc != SERVER or not url.fragment.startswith("pair=") or
                        not result.get("device_token") or not result.get("pairing_id") or
                        command_expired(result)):
                    self.network_status = "Réponse d'association invalide."
                    self.pairing = None
                else:
                    self.pairing = result
                    self.network_status = "Scanne le QR dans Jardin (code temporaire)."
            elif result.get("status") == "paired":
                try:
                    token = self.pairing["device_token"]
                    encrypted = self.secure(token)
                    device = str(result["device_id"])
                    self.settings.setValue("device_secret", encrypted)
                    self.settings.setValue("device_id", device)
                    self.settings.remove("receipts")
                    self.settings.sync()
                    if self.settings.status() != QSettings.Status.NoError:
                        raise ValueError("Écriture de l'identifiant impossible.")
                    self.token, self.device_id = token, device
                    self.network_status = "Associé à Jardin"
                except Exception:
                    self.network_status = "Stockage protégé indisponible : recommence l'association."
                self.pairing = None
            elif result.get("status") == "expired":
                self.pairing = None
                self.network_status = "QR expiré."
        elif label == "revoke":
            self.revoking = False
            if failure:
                if isinstance(failure, CompanionError) and failure.status in (401, 403):
                    self.forget()
                else:
                    self.network_status = self._message(failure)
            elif result.get("revoked"):
                self.forget()
                self.network_status = "Appareil dissocié et accès révoqué."
        elif label == "poll":
            self.poll_busy = False
            if failure:
                if isinstance(failure, CompanionError) and failure.status in (401, 403):
                    self.forget()
                    self.network_status = "Accès révoqué ou expiré. Associe de nouveau ce PC."
                else:
                    self.network_status = self._message(failure)
            else:
                self.network_status = "Connecté à Jardin"
                for cmd in result.get("commands", []):
                    if not self.revoking:
                        self._handle_command(cmd)
        self.changed.emit()

    @staticmethod
    def _message(failure):
        if isinstance(failure, CompanionError):
            return str(failure)
        if isinstance(failure, ValueError):
            # Our own ValueErrors contain human-readable messages only.
            message = str(failure)
            if "\\" not in message and "/" not in message and len(message) < 190:
                return message
        return "Opération indisponible. Aucun changement local risqué effectué."

    def _read_receipts(self):
        try:
            value = json.loads(self.settings.value("receipts", "{}", type=str))
            return value if isinstance(value, dict) else {}
        except (ValueError, TypeError):
            return {}

    def _remember(self, cid, status, message=None):
        data = self._read_receipts()
        data[cid] = {"status": status, "error": message, "time": time.time()}
        data = dict(sorted(data.items(), key=lambda p:p[1].get("time", 0))[-300:])
        self.settings.setValue("receipts", json.dumps(data))
        self.settings.sync()
        return self.settings.status() == QSettings.Status.NoError

    def _ack(self, cid, status, message=None):
        if not self.paired:
            return
        token, state = self.token, self.confirmed_recording
        self._work("ack", lambda: self.client_factory(token).ack(cid, status, state, message))

    def _finish_command(self, cid, status, message=None):
        if self._remember(cid, status, message):
            self._ack(cid, status, message)

    def _handle_command(self, command):
        cid = str(command.get("id", ""))
        if not cid or len(cid) > 160:
            return
        previous = self._read_receipts().get(cid)
        if previous:
            if previous["status"] in ("done", "failed"):
                self._ack(cid, previous["status"], previous.get("error"))
            elif not self.pending_command or self.pending_command["id"] != cid:
                # A crash while applying a command must never replay it.
                self._finish_command(cid, "failed", "Commande précédente non confirmée.")
            return
        action = command.get("action")
        if command_expired(command) or action not in ("start_recording", "stop_recording"):
            self._finish_command(cid, "failed", "Commande expirée ou inconnue.")
            return
        if not self.rec_enabled:
            self._finish_command(cid, "failed", "Contrôle REC désactivé ou enregistreur indisponible sur le PC.")
            return
        if self.pending_command:
            return  # Server resends; never execute concurrent recorder changes.
        desired = action == "start_recording"
        if getattr(self.recorder, "is_recording", False) != self.confirmed_recording:
            self._finish_command(cid, "failed", "Enregistreur en transition.")
            return
        if desired == self.confirmed_recording:
            self._finish_command(cid, "done")
            return
        root = self.recording_destination()
        if desired and root is None:
            self._finish_command(cid, "failed", "Bibliothèque locale indisponible.")
            return
        if desired and self.sync_busy:
            self.cancel_sync.set()  # do not start an upload while recording.
        if not self._remember(cid, "pending"):
            return  # durable receipt BEFORE the side effect
        self.pending_command = {"id": cid, "desired": desired, "until": time.monotonic() + 15}
        try:
            if desired:
                self.recorder.start(str(root), 0)  # no unexpected retro capture
            else:
                self.recorder.stop()
        except Exception:
            self.pending_command = None
            self._finish_command(cid, "failed", "Enregistreur indisponible.")
        self.changed.emit()

    def _recording_confirmed(self, value):
        self.confirmed_recording = bool(value)
        if value and self.sync_busy:
            self.cancel_sync.set()
        pending = self.pending_command
        if pending and pending["desired"] == value:
            self.pending_command = None
            self._finish_command(pending["id"], "done")
        self.changed.emit()

    def _expire_rec(self):
        pending = self.pending_command
        if pending and time.monotonic() >= pending["until"]:
            self.pending_command = None
            self._finish_command(pending["id"], "failed", "L'enregistreur n'a pas confirmé la commande.")

    def shutdown(self):
        self.closed = True
        self.generation += 1
        self.timer.stop()
        self.cancel_sync.set()
        # Never stop any recording here; main app owns its existing shutdown.
