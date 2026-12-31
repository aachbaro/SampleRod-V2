"""Isolated protocol/sync/controller regressions; no user's files or registry writes."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from backend.services.jardin_companion import AppendOnlySync, protected_token, digest


def audio(path, stamp=10, marker=1):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(22050)
        stream.writeframes(bytes([marker, 0]) * 100)
    os.utime(path, (stamp, stamp))


class TestServer:
    def __init__(self, library_id="library"):
        self.library_id = library_id
        self.records, self.events, self.targets = {}, [], []
        self.calls, self.blobs = [], set()
        self.fail_after_append = False

    def call(self, method, path, *, payload=None, timeout=None):
        self.calls.append((method, path))
        if (method,path)==("GET","/api/pull"):
            return {"library_id":self.library_id, "events":self.events, "samples":self.targets}
        if (method,path)==("GET","/api/samples"):
            return {"samples":list(self.records.values())}
        if (method,path)==("POST","/api/blobs/missing"):
            return {"missing":[x for x in payload if x not in self.blobs]}
        if (method,path)==("POST","/api/companion/sync/append/"):
            assert not self.events
            assert payload["library_id"] == self.library_id
            new, old = 0, 0
            for record in payload["samples"]:
                assert record["sha256"] in self.blobs
                sid=record["id"]
                if sid in self.records:
                    assert self.records[sid] == record
                    old += 1
                else:
                    self.records[sid] = record
                    new += 1
            if self.fail_after_append:
                self.fail_after_append=False
                raise RuntimeError("Simulated connection loss after commit")
            return {"samples":len(self.records),"appended":new,"already_present":old}
        raise AssertionError(f"Forbidden network operation: {method} {path}")

    def upload(self, sha, path, check):
        assert check(path)
        assert digest(path)==sha
        self.blobs.add(sha)


class AppendOnlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.work = self.root / ".jardin"
        self.work.mkdir()
        self.old = self.root/"old.wav"
        audio(self.old)
        self.record = dict(id="old",relative="old.wav",sha256=digest(self.old),
                           name="old",extension=".wav",folder="",indexed=False,db_id=None,
                           metadata={},created=10,duration=100/22050,status="todo")
        self.state = self.work/"state.json"
        self.state.write_text(json.dumps({"library_id":"library","records":{"old":self.record}}))
        self.server = TestServer()
        self.server.records["old"]=dict(self.record)
        self.server.blobs.add(self.record["sha256"])
        self.original = self.state.read_bytes()

    def tearDown(self):
        self.tmp.cleanup()

    def run_sync(self, upload=False):
        return AppendOnlySync(self.root,self.server,now=100).run(upload=upload)

    def test_append_additions_only_and_preview(self):
        new=self.root/"new.wav";audio(new,marker=2)
        before=new.read_bytes()
        plan=self.run_sync()
        self.assertEqual(plan["pending_uploads"],1)
        self.assertEqual(self.state.read_bytes(),self.original)
        result=self.run_sync(True)
        self.assertEqual(result["state"],"idle")
        self.assertEqual(len(self.server.records),2)
        self.assertEqual(self.server.records["old"],self.record)
        self.assertEqual(new.read_bytes(),before)
        self.assertEqual(digest(self.old),self.record["sha256"])
        self.assertEqual(self.run_sync()["pending_uploads"],0)
        self.assertNotIn(("POST","/api/snapshot"),self.server.calls)
        self.assertNotIn(("POST","/api/ack"),self.server.calls)

    def test_pending_remote_disallow_upload(self):
        audio(self.root/"new.wav",marker=2)
        self.server.events=[1]
        self.server.targets=[dict(self.record, name="renamed")]
        result=self.run_sync(True)
        self.assertEqual(result["state"],"review")
        self.assertEqual(result["pending_changes"],1)
        self.assertEqual(result["preview"][0]["kind"],"rename")
        self.assertEqual(self.state.read_bytes(),self.original)
        self.assertEqual(self.server.calls,[("GET","/api/pull")])

    def test_modified_previous_path_blocks(self):
        audio(self.old,stamp=20,marker=3)
        audio(self.root/"new.wav",marker=2)
        result=self.run_sync(True)
        self.assertEqual(result["conflicts"],1)
        self.assertEqual(len(self.server.records),1)
        self.assertEqual(self.state.read_bytes(),self.original)
        self.assertNotIn(("POST","/api/companion/sync/append/"),self.server.calls)

    def test_missing_local_and_other_library_block(self):
        self.old.rename(self.root/"old-moved.wav")
        result=self.run_sync(True)
        self.assertEqual(result["state"],"review")
        self.assertEqual(result["conflicts"],1)
        self.server.library_id="other"
        self.assertEqual(self.run_sync(True)["state"],"review")
        self.assertEqual(self.state.read_bytes(),self.original)

    def test_recently_written_audio_waits(self):
        audio(self.root/"new.wav",stamp=99,marker=2)
        status=self.run_sync(True)
        self.assertEqual(status["pending_uploads"],0)
        self.assertEqual(status["preview"][0]["kind"],"waiting")
        self.assertEqual(self.state.read_bytes(),self.original)

    def test_append_timeout_is_recoverable_idempotently(self):
        audio(self.root/"new.wav",marker=5)
        self.server.fail_after_append=True
        with self.assertRaises(RuntimeError):
            self.run_sync(True)
        self.assertEqual(len(self.server.records),2)
        self.assertEqual(self.state.read_bytes(),self.original)
        self.assertEqual(self.run_sync(True)["state"],"idle")
        self.assertEqual(len(self.server.records),2)
        self.assertEqual(len(json.loads(self.state.read_text())["records"]),2)

    def test_recovery_marker_stops_before_server(self):
        (self.work/"recovery.json").write_text("{}")
        with self.assertRaises(ValueError):
            self.run_sync(True)
        self.assertFalse(self.server.calls)
        self.assertEqual(self.state.read_bytes(),self.original)

    @unittest.skipUnless(os.name=="nt","DPAPI Windows")
    def test_dpapi_protects_synthetic_token(self):
        synthetic="only-fictitious-test-secret"
        value=protected_token(synthetic)
        self.assertNotIn(synthetic,value)
        self.assertEqual(protected_token(value,decrypt=True),synthetic)


class ControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings, QObject, Signal
        from frontend.jardin_companion import JardinCompanionController
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        settings=QSettings(str(root/"settings.ini"),QSettings.Format.IniFormat)
        class Recorder(QObject):
            recordingStateConfirmed=Signal(bool)
            is_recording=False
            def __init__(self):
                super().__init__()
                self.called=[]
                self.worker=SimpleNamespace(is_alive=lambda: True)
            def start(self,path,retro):
                self.called.append(("start",path,retro))
                self.is_recording=True
            def stop(self):
                self.called.append(("stop",))
                self.is_recording=False
        class LocalSettings(QObject):
            librariesChanged=Signal(object)
            libraries=[SimpleNamespace(path=str(root),position=0)]
        self.recorder=Recorder()
        context=SimpleNamespace(recorder=self.recorder,settings=LocalSettings())
        self.c=JardinCompanionController(context,SimpleNamespace(library_selected=0),
            settings=settings, secure=lambda value, decrypt=False: value[::-1])
        self.c.timer.stop()
        self.c._ack=self.ack=lambda *args: self.acks.append(args)
        self.acks=[]
        self.c.token="fictitious"
        self.c.device_id="test-device"
        self.c.set_library(str(root))

    def tearDown(self):
        self.c.shutdown()
        self.tmp.cleanup()

    def command(self,id,action):
        return {"id":id,"action":action,"expires_at":time.time()+60}

    def test_remote_opt_in_confirm_and_replay_safe(self):
        cmd=self.command("start-1","start_recording")
        self.c._handle_command(cmd)
        self.assertFalse(self.recorder.called)
        self.assertEqual(self.acks[-1][1],"failed")
        self.c.set_remote_rec(True)
        cmd=self.command("start-2","start_recording")
        self.c._handle_command(cmd)
        self.assertEqual(self.recorder.called,[("start",self.c.library,0)])
        self.assertEqual(self.c._read_receipts()["start-2"]["status"],"pending")
        self.c._handle_command(cmd)
        self.assertEqual(len(self.recorder.called),1)
        self.recorder.recordingStateConfirmed.emit(True)
        self.assertEqual(self.acks[-1][:2],("start-2","done"))
        self.c._handle_command(cmd)
        self.assertEqual(len(self.recorder.called),1)
        stop=self.command("stop-2","stop_recording")
        self.c._handle_command(stop)
        self.assertEqual(self.recorder.called[-1],("stop",))
        self.recorder.recordingStateConfirmed.emit(False)
        self.assertEqual(self.acks[-1][:2],("stop-2","done"))

    def test_expired_and_crash_pending_dont_execute(self):
        self.c.set_remote_rec(True)
        self.c._handle_command({"id":"expired","action":"start_recording","expires_at":0})
        self.assertFalse(self.recorder.called)
        self.c._remember("lost-after-crash","pending")
        self.c._handle_command(self.command("lost-after-crash","start_recording"))
        self.assertEqual(self.acks[-1][:2],("lost-after-crash","failed"))
        self.assertFalse(self.recorder.called)

    def test_pairing_keeps_secret_protected_and_qr_is_temporary(self):
        self.c.token=None
        self.c.device_id=""
        reply={"device_token":"synthetic-secret","pairing_id":"id",
               "qr_url":"https://garden.pascuans.dev/#pair=code",
               "expires_at":time.time()+60}
        self.c._finish("pair_start",self.c.generation,reply,None)
        self.assertEqual(self.c.qr_url,reply["qr_url"])
        self.assertFalse(self.c.paired)
        self.c._finish("pair_status",self.c.generation,{"status":"paired","device_id":"test"},None)
        self.assertTrue(self.c.paired)
        self.assertEqual(self.c.qr_url,"")
        self.assertEqual(self.c.settings.value("device_secret"),"terces-citehtnys")
        self.assertNotIn("synthetic-secret",Path(self.c.settings.fileName()).read_text())
        self.c._finish("revoke",self.c.generation,{"revoked":True},None)
        self.assertFalse(self.c.paired)

    def test_no_autostart_registry_write_in_preferences(self):
        from frontend.settings_gui.jardin_companion_settings import JardinCompanionSettings
        with patch("frontend.settings_gui.jardin_companion_settings.startup_enabled",return_value=False), \
             patch("frontend.settings_gui.jardin_companion_settings.set_startup") as startup:
            widget=JardinCompanionSettings(self.c)
            widget.show()
            self.app.processEvents()
            self.assertFalse(startup.called)
            widget.startup.click()
            startup.assert_called_once_with(True)
            self.assertTrue(self.c.auto_upload)
            widget.close()


if __name__=="__main__":
    unittest.main()
