"""Jardin companion v2: outbound, scoped device access; append-only local sync.

The blob upload protocol, record shape, .jardin/state.json and path rules are
derived from Jardin's companion/sync.py (1ec62c8). Never calls legacy
snapshot, ack, apply, recover, or the SampleRod SQLite write APIs.
"""
from __future__ import annotations

import base64
from contextlib import closing
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
import time
from urllib import error, parse, request
import uuid

SERVER = "https://garden.pascuans.dev"
API = "/api/companion"
EXTENSIONS = {".wav", ".flac", ".aif", ".aiff", ".ogg", ".mp3"}
CHUNK = 8 * 1024**2
BATCH = 100


class CompanionError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class NoRedirect(request.HTTPRedirectHandler):
    # Never forward a device credential to a redirect destination.
    def redirect_request(self, *args, **kwargs):
        return None


class DeviceClient:
    def __init__(self, token=None):
        self.token = token
        self.opener = request.build_opener(NoRedirect())

    def call(self, method, path, *, payload=None, data=None, timeout=15):
        if not path.startswith("/api/") or path.startswith("//"):
            raise ValueError("Route Jardin invalide.")
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = "JardinDevice " + self.token
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif data is not None:
            headers["Content-Type"] = "application/octet-stream"
        req = request.Request(SERVER + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as response:
                return json.load(response)
        except error.HTTPError as exc:
            # Do not log request/response bodies: the pairing response holds credentials.
            raise CompanionError(exc.code, f"Jardin : HTTP {exc.code}.") from None
        except (error.URLError, TimeoutError, OSError):
            raise CompanionError(0, "Connexion Jardin indisponible.") from None

    def revoke(self):
        return self.call("POST", API + "/revoke/")

    def pair_start(self, name):
        return self.call("POST", API + "/pair/start/", payload={"name": name})

    def pair_status(self, pairing_id):
        return DeviceClient().call("POST", API + "/pair/status/",
                                   payload={"pairing_id": pairing_id, "device_token": self.token})

    def poll(self, recording, sync_status, rec_enabled=False):
        return self.call("POST", API + "/poll/", payload={
            "recording": recording, "sync_status": sync_status, "rec_enabled": rec_enabled})

    def ack(self, command, status, recording, message=None):
        # IDs are opaque and URL encoded; never use caller-supplied path fragments.
        return self.call("POST", API + "/commands/" + parse.quote(str(command), safe="") + "/ack/",
                         payload={"status": status, "recording": recording,
                                  **({"error": message} if message else {})})

    def upload(self, sha, path, check):
        # Jardin's existing chunk/resume protocol, without introducing a second store.
        size = path.stat().st_size
        if not check(path):
            raise ValueError("Fichier modifié avant envoi.")
        if size <= CHUNK:
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != sha or not check(path):
                raise ValueError("Fichier modifié pendant la lecture.")
            self.call("PUT", "/api/blobs/" + sha, data=data, timeout=120)
            return
        endpoint = "/api/uploads/" + sha
        state = self.call("GET", endpoint)
        if state.get("complete"):
            return
        offset = state["offset"]
        if not 0 <= offset <= size:
            raise ValueError("Position de reprise invalide.")
        with path.open("rb") as stream:
            stream.seek(offset)
            while offset < size:
                if not check(path):
                    raise ValueError("Fichier modifié pendant l'envoi.")
                block = stream.read(CHUNK)
                if not block:
                    raise ValueError("Taille du fichier modifiée.")
                self.call("PUT", endpoint + "?offset=" + str(offset), data=block, timeout=120)
                offset += len(block)
        if not check(path):
            raise ValueError("Fichier modifié pendant l'envoi.")
        self.call("POST", endpoint + "/complete", timeout=120)


def protected_token(value, *, decrypt=False):
    """Encrypt/decrypt only with the current Windows user using DPAPI.

    Fail closed on unsupported systems; never fall back to plaintext storage.
    """
    if os.name != "nt":
        raise RuntimeError("Stockage sécurisé disponible sur Windows uniquement.")
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    buf = base64.b64decode(value, validate=True) if decrypt else value.encode("utf-8")
    source = (ctypes.c_ubyte * len(buf)).from_buffer_copy(buf)
    incoming = Blob(len(buf), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)))
    outgoing = Blob()
    crypt32 = ctypes.windll.crypt32
    kernel = ctypes.windll.kernel32
    # Correct pointer-sized ABI on 64-bit Windows.
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    func = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    if not func(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise RuntimeError("Identifiant Jardin non accessible.")
    try:
        result = ctypes.string_at(outgoing.pbData, outgoing.cbData)
        return result.decode("utf-8") if decrypt else base64.b64encode(result).decode("ascii")
    finally:
        kernel.LocalFree(ctypes.cast(outgoing.pbData, ctypes.c_void_p))


def command_expired(command, now=None):
    now = time.time() if now is None else now
    try:
        expiry = command["expires_at"]
        if isinstance(expiry, str):
            expiry = dt.datetime.fromisoformat(expiry.replace("Z", "+00:00")).timestamp()
        return float(expiry) <= now
    except (ValueError, KeyError, TypeError, OverflowError):
        return True


def safe_relative(path):
    if not path or "\\" in path or path.startswith("/"):
        raise ValueError("Chemin relatif invalide.")
    for part in path.split("/"):
        if (not part or part != part.strip() or part.endswith(".") or
                part.casefold() == ".jardin" or part in (".", "..") or len(part) > 125 or
                re.search(r'[<>:"/\\|?*\x00-\x1f]', part) or
                part.split(".")[0].upper() in
                {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)),
                 *(f"LPT{i}" for i in range(10))}):
            raise ValueError("Nom de fichier incompatible.")
    return path


def is_redirected(path):
    # Python 3.11 lacks Path.is_junction; Windows reparse attributes catch both.
    try:
        attributes = getattr(path.lstat(), "st_file_attributes", 0)
        return path.is_symlink() or bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    except FileNotFoundError:
        return False


def fingerprint(path):
    info = path.stat()
    return info.st_size, info.st_mtime_ns


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def preview_status(state="idle", *, uploads=0, changes=0, conflicts=0, preview=(), message=None):
    return {"state": state, "pending_uploads": uploads, "pending_changes": changes,
            "conflicts": conflicts, "preview": list(preview)[:40], "checked_at": time.time(),
            **({"error": message} if message else {})}


class AppendOnlySync:
    """Read current legacy companion state and index, and append only safe files."""
    def __init__(self, root, client, database=None, *, cancel=lambda: False, now=None):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("Bibliothèque inaccessible.")
        self.client = client
        self.database = Path(database).resolve(strict=True) if database else None
        self.work = self.root / ".jardin"
        self.path = self.work / "state.json"
        if is_redirected(self.work) or is_redirected(self.path):
            raise ValueError("État Jardin redirigé : vérification nécessaire.")
        self.cancel = cancel
        self.now = time.time() if now is None else now

    def _guard(self):
        if self.cancel():
            raise ValueError("Synchronisation annulée.")
        if is_redirected(self.work) or is_redirected(self.path):
            raise ValueError("État Jardin redirigé : vérification nécessaire.")
        if any((self.work / n).exists() for n in ("recovery.json", "ack.json")):
            raise ValueError("Une récupération de l'ancien compagnon est en attente.")
        marker = self.work / "ssh-seed.json"
        if marker.exists() and not json.loads(marker.read_text(encoding="utf-8")).get("complete"):
            raise ValueError("Le premier versement Jardin reste à terminer.")

    def _valid_file(self, relative):
        safe_relative(relative)
        candidate = self.root / relative
        if self.root not in candidate.resolve().parents:
            raise ValueError("Fichier hors bibliothèque.")
        if any(is_redirected(p)
               for p in (candidate, *candidate.parents) if p != self.root and self.root in p.parents):
            raise ValueError("Liens de fichiers non synchronisés.")
        return candidate

    def _index(self):
        if not self.database:
            return {}
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            return {str(Path(r["path"]).resolve()).casefold(): dict(r)
                    for r in db.execute("SELECT * FROM samples")}

    def _files(self):
        paths = {}
        for folder, dirs, names in os.walk(self.root):
            self._guard()
            dirs[:] = [d for d in dirs if d.casefold() != ".jardin" and
                       not is_redirected(Path(folder) / d)]
            for name in names:
                path = Path(folder) / name
                if path.suffix.lower() not in EXTENSIONS:
                    continue
                relative = path.relative_to(self.root).as_posix()
                try:
                    valid = self._valid_file(relative)
                    if valid.is_file():
                        paths[relative] = valid
                except (ValueError, OSError):
                    continue
        return paths

    @staticmethod
    def _remote_relative(rec):
        return "/".join(filter(None, (rec.get("folder", ""),
                                      str(rec.get("name", "")) + str(rec.get("extension", "")))))

    def run(self, upload=False):
        self._guard()
        baseline_bytes = self.path.read_bytes() if self.path.is_file() else None
        state = json.loads(baseline_bytes) if baseline_bytes is not None else {
            "library_id": str(uuid.uuid4()), "records": {}}
        remote = self.client.call("GET", "/api/pull")
        events = remote.get("events", [])
        records = state["records"]
        if not remote.get("library_id"):
            return preview_status("review", conflicts=1, preview=[
                {"kind": "library", "label": "Initialisation propriétaire de la bibliothèque Jardin requise.", "risk": True}])
        if remote.get("library_id") and remote["library_id"] != state["library_id"]:
            return preview_status("review", changes=len(events), conflicts=1, preview=[
                {"kind": "library", "label": "Bibliothèque différente : rapprochement manuel.", "risk": True}])
        if events:
            # Remote decisions must never be applied while SampleRod is running.
            items, conflicts, destinations = [], 0, set()
            index = self._index()
            for rec in remote.get("samples", []):
                new = self._remote_relative(rec)
                base = records.get(rec.get("id"))
                risk = True
                name = str(rec.get("name", "Sample"))[:120]
                kind = "remote"
                try:
                    dest = self._valid_file(new)
                    src = self._valid_file(base["relative"]) if base else None
                    if src:
                        conflict = not src.is_file() or digest(src) != base["sha256"]
                        conflict = conflict or (dest.exists() and dest != src)
                    else:
                        conflict = dest.exists()
                    existing = index.get(str(dest).casefold())
                    local_row = index.get(str(src).casefold()) if src else None
                    if existing and (not local_row or existing["id"] != local_row["id"]):
                        conflict = True
                    key = str(dest).casefold()
                    if key in destinations:
                        conflict = True
                    destinations.add(key)
                    if conflict:
                        conflicts += 1
                        kind = "conflict"
                    elif rec.get("status") in ("discard", "discarded", "rejected", "trash", "reject"):
                        kind = "discard"
                    elif base and base["relative"] != new:
                        kind = "rename"
                        name = (Path(base["relative"]).name + " → " + Path(new).name)[:120]
                    elif rec.get("status") == "keep":
                        kind = "keep"
                except (OSError, ValueError, KeyError):
                    conflicts += 1
                    kind = "conflict"
                items.append({"kind": kind, "label": name, "risk": risk})
            # Count locally visible candidate paths, without authorizing any upload
            # until remote choices are recovered. This is intentionally a preview.
            known = {r["relative"] for r in records.values()}
            candidates = [p for rel,p in self._files().items()
                          if rel not in known and self.now - p.stat().st_mtime >= 10]
            items.extend({"kind": "waiting", "label": p.name[:120], "risk": False} for p in candidates)
            return preview_status("review", uploads=len(candidates), changes=len(events),
                                  conflicts=conflicts, preview=items)
        current = self.client.call("GET", "/api/samples").get("samples", [])
        remote_ids = {r["id"]: r for r in current if "id" in r}
        remote_paths = {self._remote_relative(r).casefold(): r for r in current}
        paths = self._files()
        by_relative = {r["relative"]: sid for sid, r in records.items()}
        old_unknown = []
        # Never publish an accidental destructive local change or stale mapping.
        for sid, rec in records.items():
            relative = rec["relative"]
            local = paths.get(relative)
            if not local or sid not in remote_ids:
                old_unknown.append({"kind": "missing", "label": Path(relative).name[:120], "risk": True})
                continue
            try:
                # Reuse the legacy recorded mtime for unchanged files; changed mtime
                # triggers a full hash only for the changed path.
                st = local.stat()
                if self._remote_relative(remote_ids[sid]).casefold() != relative.casefold() or (
                    remote_ids[sid].get("sha256") != rec["sha256"] or
                    (st.st_mtime != rec.get("created") and digest(local) != rec["sha256"])
                ):
                    old_unknown.append({"kind": "modified", "label": local.name[:120], "risk": True})
            except (OSError, KeyError):
                old_unknown.append({"kind": "conflict", "label": Path(relative).name[:120], "risk": True})
        if old_unknown:
            return preview_status("review", conflicts=len(old_unknown), preview=old_unknown)

        from soundfile import info
        index = self._index()
        candidates, unstable, blocked = [], [], []
        for relative, local in sorted(paths.items()):
            self._guard()
            if relative in by_relative:
                continue
            try:
                st = local.stat()
                if self.now - st.st_mtime < 10:
                    unstable.append(local.name)
                    continue
                stamp = fingerprint(local)
                audio = info(local)
                sha = digest(local)
                if stamp != fingerprint(local):
                    unstable.append(local.name)
                    continue
                sid = str(uuid.uuid5(uuid.NAMESPACE_URL, state["library_id"] + "|" + relative + "|" + sha))
                existing = remote_paths.get(relative.casefold())
                if existing and (existing.get("id") != sid or existing.get("sha256") != sha):
                    blocked.append({"kind": "collision", "label": local.name[:120], "risk": True})
                    continue
                row = index.get(str(local.resolve()).casefold())
                record = {"id": sid, "relative": relative, "sha256": sha,
                          "name": local.stem, "extension": local.suffix.lower(),
                          "folder": "" if local.parent == self.root else local.parent.relative_to(self.root).as_posix(),
                          "indexed": row is not None, "db_id": row["id"] if row else None,
                          "metadata": {k: row[k] for k in ("dominant_note", "detected_scale_label", "material_metadata")
                                       if row and k in row}, "created": st.st_mtime,
                          "duration": audio.duration, "status": "todo"}
                candidates.append((record, local, stamp))
            except (OSError, ValueError, RuntimeError):
                # Leave unreadable/unsupported additions untouched; never omit a prior record.
                unstable.append(local.name)
        if blocked:
            return preview_status("review", uploads=len(candidates), conflicts=len(blocked), preview=blocked)
        items = [{"kind": "new", "label": p.name[:120], "risk": False} for _, p, _ in candidates]
        items += [{"kind": "waiting", "label": x[:120], "risk": False} for x in unstable]
        if not upload or not candidates:
            return preview_status("ready" if candidates else "idle", uploads=len(candidates), preview=items)

        self._guard()
        if self.path.exists() and self.path.read_bytes() != baseline_bytes:
            raise ValueError("La synchronisation locale a changé, recommencez.")
        # A device cannot initialize an empty server or infer another library id.
        if baseline_bytes is None:
            raise ValueError("Initialise d’abord la bibliothèque avec le propriétaire.")
        for start in range(0, len(candidates), BATCH):
            self._guard()
            batch = candidates[start:start+BATCH]
            if self.path.read_bytes() != baseline_bytes:
                raise ValueError("La synchronisation locale a changé, recommencez.")
            if self.client.call("GET", "/api/pull").get("events"):
                raise ValueError("Des choix Jardin sont arrivés : envoi suspendu.")
            missing = set(self.client.call("POST", "/api/blobs/missing",
                                           payload=list({r["sha256"] for r, _, _ in batch}))["missing"])
            for record, local, stamp in batch:
                self._guard()
                def unchanged(path, stamp=stamp):
                    return not self.cancel() and fingerprint(path) == stamp
                if not unchanged(local):
                    raise ValueError("Un nouveau fichier a changé : envoi suspendu.")
                if record["sha256"] in missing:
                    self.client.upload(record["sha256"], local, unchanged)
                    missing.remove(record["sha256"])
                if not unchanged(local):
                    raise ValueError("Un nouveau fichier a changé : envoi suspendu.")
            self._guard()
            if any(fingerprint(p) != stamp for _, p, stamp in batch):
                raise ValueError("Un nouveau fichier a changé : envoi suspendu.")
            reply = self.client.call("POST", API + "/sync/append/",
                                     payload={"library_id": state["library_id"],
                                              "samples": [r for r, _, _ in batch]}, timeout=120)
            if int(reply.get("appended", -1)) + int(reply.get("already_present", -1)) != len(batch):
                raise ValueError("Envoi non confirmé : vérifier avant de continuer.")
            if self.path.read_bytes() != baseline_bytes:
                raise ValueError("La synchronisation locale a changé après l'envoi.")
            for rec, _, _ in batch:
                records[rec["id"]] = rec
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.work,
                                             prefix="samplerod-state-", suffix=".tmp", delete=False) as tmp:
                json.dump(state, tmp, ensure_ascii=False, indent=2)
                temp_path = tmp.name
            os.replace(temp_path, self.path)
            baseline_bytes = self.path.read_bytes()
        return preview_status("idle", preview=[{"kind": "sent", "label": f"{len(candidates)} nouveau(x) son(s)", "risk": False}])
