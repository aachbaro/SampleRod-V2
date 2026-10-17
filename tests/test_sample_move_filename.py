from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.services.sample_service import _SampleMoveWorker


class SampleMoveFilenameTests(unittest.TestCase):
    def test_renamed_move_updates_database_path_and_name(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "old.flac")
            with open(source, "wb") as handle: handle.write(b"audio")
            sample = SimpleNamespace(path=source, name="old")
            session = Mock(); session.get.return_value = sample
            target = os.path.join(folder, "bin")
            worker = _SampleMoveWorker(42, target, "Kick.flac")
            succeeded = []; worker.succeeded.connect(lambda *args: succeeded.append(args))
            with patch("backend.services.sample_service.SessionLocal", return_value=session):
                worker.run()
            self.assertEqual(sample.path, os.path.join(target, "Kick.flac"))
            self.assertEqual(sample.name, "Kick")
            self.assertTrue(os.path.isfile(sample.path))
            self.assertFalse(os.path.exists(source))
            session.commit.assert_called_once()
            self.assertEqual(len(succeeded), 1)

    def test_database_failure_restores_source(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "old.wav")
            with open(source, "wb") as handle: handle.write(b"audio")
            session = Mock(); session.get.return_value = SimpleNamespace(path=source, name="old")
            session.commit.side_effect = RuntimeError("database unavailable")
            target = os.path.join(folder, "bin")
            worker = _SampleMoveWorker(42, target, "Kick.wav")
            failed = []; worker.failed.connect(lambda *args: failed.append(args))
            with patch("backend.services.sample_service.SessionLocal", return_value=session):
                worker.run()
            self.assertTrue(os.path.isfile(source))
            self.assertFalse(os.path.exists(os.path.join(target, "Kick.wav")))
            session.rollback.assert_called_once()
            self.assertEqual(len(failed), 1)

    def test_existing_destination_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "old.wav")
            with open(source, "wb") as handle: handle.write(b"audio")
            target = os.path.join(folder, "bin"); os.mkdir(target)
            destination = os.path.join(target, "Kick.wav")
            with open(destination, "wb") as handle: handle.write(b"existing")
            session = Mock(); session.get.return_value = SimpleNamespace(path=source, name="old")
            worker = _SampleMoveWorker(42, target, "Kick.wav")
            with patch("backend.services.sample_service.SessionLocal", return_value=session):
                worker.run()
            with open(destination, "rb") as handle: self.assertEqual(handle.read(), b"existing")
            self.assertTrue(os.path.isfile(source))
            session.commit.assert_not_called()
