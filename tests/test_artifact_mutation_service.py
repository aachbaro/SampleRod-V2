from __future__ import annotations

import inspect
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from frontend.labo.artifact_store import LabArtifactStore
from frontend.labo.artifacts.mutations import (
    ArtifactMutationResult, ArtifactMutationService, ArtifactMutationStatus,
)
from frontend.labo.artifacts.preview import ensure_artifact_preview
from frontend.labo.lab_artifact import ArtifactFileDurability, LabArtifact


class _Signal:
    def connect(self, callback): self.callback = callback


class _Player:
    def __init__(self):
        self.current_sample_id = -1; self.current_sample_path = ""
        self.is_playing = False; self.is_paused = False; self.clear_count = 0

    def clear_audio(self):
        self.clear_count += 1; self.current_sample_id = -1
        self.current_sample_path = ""; self.is_playing = False; self.is_paused = False

    def toggle_play(self, sample_id, path, duration):
        self.clear_audio(); self.current_sample_id = sample_id
        self.current_sample_path = path; self.is_playing = True; return True

    def seek_position(self, sample_id, path, duration, position): return True
    def get_position(self): return 0


def _fixture():
    player = _Player()
    sample_store = SimpleNamespace(
        sampleRenamed=_Signal(), get_cached=lambda: [], add=Mock(), rename_by_path=Mock(),
    )
    context = SimpleNamespace(
        sample_store=sample_store, audio_player=player,
        settings=SimpleNamespace(libraries=[]),
    )
    store = LabArtifactStore(context); context.lab_artifact_store = store
    return context, store, ArtifactMutationService(context, store)


def _write(path: str, data=b"audio") -> str:
    with open(path, "wb") as handle: handle.write(data)
    return path


class ArtifactMutationServiceTests(unittest.TestCase):
    def test_structured_statuses_and_no_dialog_dependency(self):
        self.assertTrue(issubclass(ArtifactMutationResult, object))
        self.assertEqual({item.value for item in ArtifactMutationStatus},
                         {"success", "noop", "not_found", "invalid", "failed"})
        self.assertNotIn("QMessageBox", inspect.getsource(ArtifactMutationService))

    def test_rename_temporary_is_display_only_and_stops_active_preview(self):
        with tempfile.TemporaryDirectory() as folder:
            path = _write(os.path.join(folder, "before.wav"))
            context, store, service = _fixture()
            artifact = LabArtifact("a", "slice", "Before", "C:/source.wav", temp_path=path,
                                   duration=1.0,
                                   file_durability=ArtifactFileDurability.TEMPORARY)
            store.upsert(artifact); ensure_artifact_preview(context).play_pause(artifact)
            result = service.rename_display("a", "  After  ")
            self.assertEqual(result.status, ArtifactMutationStatus.SUCCESS)
            self.assertEqual(artifact.display_name, "After")
            self.assertEqual(artifact.temp_path, path)
            self.assertTrue(os.path.isfile(path))
            context.sample_store.rename_by_path.assert_not_called()
            self.assertFalse(context.audio_player.is_playing)

    def test_rename_durable_duplicate_whitespace_empty_and_not_found(self):
        context, store, service = _fixture()
        first = LabArtifact("a", "current_file", "One", "C:/one.wav",
                            file_durability=ArtifactFileDurability.DURABLE)
        second = LabArtifact("b", "current_file", "Taken", "C:/two.wav",
                             file_durability=ArtifactFileDurability.DURABLE)
        store.upsert(first); store.upsert(second)
        self.assertEqual(service.rename_display("a", " Taken ").status, ArtifactMutationStatus.SUCCESS)
        self.assertEqual(first.display_name, second.display_name)
        self.assertEqual(service.rename_display("a", "Taken").status, ArtifactMutationStatus.NOOP)
        self.assertEqual(service.rename_display("a", "   ").status, ArtifactMutationStatus.INVALID)
        self.assertEqual(service.rename_display("missing", "X").status, ArtifactMutationStatus.NOT_FOUND)
        self.assertEqual(first.source_path, "C:/one.wav")

    def test_remove_durable_and_deposited_file_never_delete_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            for artifact_id in ("durable", "drop"):
                path = _write(os.path.join(folder, f"{artifact_id}.wav"))
                _, store, service = _fixture()
                store.upsert(LabArtifact(artifact_id, "current_file", artifact_id, path,
                                         file_durability=ArtifactFileDurability.DURABLE))
                result = service.remove_from_tray(artifact_id)
                self.assertEqual(result.status, ArtifactMutationStatus.SUCCESS)
                self.assertTrue(os.path.isfile(path))

    def test_remove_explicit_owned_temp_deletes_only_temp_and_preserves_source_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            temp_path = _write(os.path.join(folder, "samplerod_owned.wav"))
            source = _write(os.path.join(folder, "source.wav"))
            saved = _write(os.path.join(folder, "saved.wav"))
            _, store, service = _fixture()
            artifact = LabArtifact(
                "a", "slice", "A", source, temp_path=temp_path,
                origin="waveform_selection", metadata={"saved_path": saved},
                file_durability=ArtifactFileDurability.TEMPORARY,
            )
            store.upsert(artifact); removed = []
            store.artifactRemoved.connect(removed.append)
            result = service.remove_from_tray("a")
            self.assertEqual(result.removed_path, os.path.normcase(os.path.abspath(temp_path)))
            self.assertFalse(os.path.exists(temp_path))
            self.assertTrue(os.path.isfile(source)); self.assertTrue(os.path.isfile(saved))
            self.assertEqual(removed, ["a"])

    def test_historical_ambiguous_missing_and_cleanup_disabled_are_conservative(self):
        with tempfile.TemporaryDirectory() as folder:
            ambiguous = _write(os.path.join(folder, "samplerod_old.wav"))
            _, store, service = _fixture()
            store.upsert(LabArtifact("old", "slice", "Old", "C:/source.wav",
                                     temp_path=ambiguous, origin="waveform_selection"))
            self.assertTrue(service.remove_from_tray("old").ok)
            self.assertTrue(os.path.isfile(ambiguous))

            missing = os.path.join(folder, "samplerod_missing.wav")
            store.upsert(LabArtifact("missing", "slice", "Missing", "C:/source.wav",
                                     temp_path=missing, origin="waveform_selection",
                                     file_durability=ArtifactFileDurability.TEMPORARY))
            self.assertTrue(service.remove_from_tray("missing").ok)

            kept = _write(os.path.join(folder, "samplerod_kept.wav"))
            store.upsert(LabArtifact("kept", "slice", "Kept", "C:/source.wav",
                                     temp_path=kept, origin="waveform_selection",
                                     file_durability=ArtifactFileDurability.TEMPORARY))
            self.assertTrue(service.remove_from_tray("kept", cleanup_owned_temp=False).ok)
            self.assertTrue(os.path.isfile(kept))

    def test_unlink_failure_returns_failed_and_keeps_card(self):
        with tempfile.TemporaryDirectory() as folder:
            path = _write(os.path.join(folder, "samplerod_locked.wav"))
            _, store, service = _fixture()
            artifact = LabArtifact("a", "slice", "A", "C:/source.wav", temp_path=path,
                                   origin="waveform_selection",
                                   file_durability=ArtifactFileDurability.TEMPORARY)
            store.upsert(artifact)
            with patch("frontend.labo.artifacts.mutations.Path.unlink", side_effect=OSError("locked")):
                result = service.remove_from_tray("a")
            self.assertEqual(result.status, ArtifactMutationStatus.FAILED)
            self.assertIs(store.artifact("a"), artifact)
            self.assertTrue(os.path.isfile(path))

    def test_remove_non_active_does_not_stop_active_artifact(self):
        with tempfile.TemporaryDirectory() as folder:
            a_path = _write(os.path.join(folder, "a.wav")); b_path = _write(os.path.join(folder, "b.wav"))
            context, store, service = _fixture()
            a = LabArtifact("a", "current_file", "A", a_path, duration=1.0,
                            file_durability=ArtifactFileDurability.DURABLE)
            b = LabArtifact("b", "current_file", "B", b_path, duration=1.0,
                            file_durability=ArtifactFileDurability.DURABLE)
            store.upsert(a); store.upsert(b); ensure_artifact_preview(context).play_pause(a)
            service.remove_from_tray("b")
            self.assertTrue(context.audio_player.is_playing)
            self.assertTrue(ensure_artifact_preview(context).is_active(a))

    def test_save_temp_and_durable_copy_index_keep_card_and_original(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "target"); os.mkdir(target)
            for kind, durability in (("slice", ArtifactFileDurability.TEMPORARY),
                                     ("current_file", ArtifactFileDurability.DURABLE)):
                context, store, service = _fixture()
                source = _write(os.path.join(folder, f"{kind}.wav"), kind.encode())
                artifact = LabArtifact(kind, kind, "Kick", source,
                                       file_durability=durability)
                store.upsert(artifact)
                result = service.save_as(kind, target)
                self.assertEqual(result.status, ArtifactMutationStatus.SUCCESS)
                self.assertTrue(os.path.isfile(result.copied_path))
                self.assertTrue(os.path.isfile(source))
                self.assertIs(store.artifact(kind), artifact)
                self.assertEqual(artifact.metadata["saved_path"], result.copied_path)
                context.sample_store.add.assert_called_once_with(result.copied_path)

    def test_save_collision_missing_invalid_and_copy_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "target"); os.mkdir(target)
            source = _write(os.path.join(folder, "source.wav"))
            _write(os.path.join(target, "Kick.wav"), b"old")
            _, store, service = _fixture()
            artifact = LabArtifact("a", "slice", "Kick", source,
                                   file_durability=ArtifactFileDurability.TEMPORARY)
            store.upsert(artifact)
            result = service.save_as("a", target)
            self.assertTrue(result.copied_path.endswith("Kick_2.wav"))
            self.assertEqual(service.save_as("missing", target).status, ArtifactMutationStatus.NOT_FOUND)
            self.assertEqual(service.save_as("a", os.path.join(folder, "none")).status,
                             ArtifactMutationStatus.INVALID)
            os.unlink(source)
            self.assertEqual(service.save_as("a", target).status, ArtifactMutationStatus.FAILED)

            source = _write(source); artifact.source_path = source
            with patch("frontend.labo.artifacts.mutations.shutil.copy2", side_effect=OSError("denied")):
                self.assertEqual(service.save_as("a", target).status, ArtifactMutationStatus.FAILED)

    def test_save_interrupts_active_preview_before_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            source = _write(os.path.join(folder, "a.wav")); target = os.path.join(folder, "target"); os.mkdir(target)
            context, store, service = _fixture()
            artifact = LabArtifact("a", "current_file", "A", source, duration=1.0,
                                   file_durability=ArtifactFileDurability.DURABLE)
            store.upsert(artifact); ensure_artifact_preview(context).play_pause(artifact)
            service.save_as("a", target)
            self.assertFalse(context.audio_player.is_playing)
            self.assertIsNone(context.artifact_preview.active_artifact)

    def test_index_failure_is_structured_and_rolls_back_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            source = _write(os.path.join(folder, "a.wav")); target = os.path.join(folder, "target"); os.mkdir(target)
            context, store, service = _fixture()
            context.sample_store.add.side_effect = RuntimeError("database unavailable")
            artifact = LabArtifact("a", "current_file", "A", source,
                                   file_durability=ArtifactFileDurability.DURABLE)
            store.upsert(artifact)
            result = service.save_as("a", target)
            self.assertEqual(result.status, ArtifactMutationStatus.FAILED)
            self.assertFalse(os.path.exists(os.path.join(target, "A.wav")))
            self.assertNotIn("saved_path", artifact.metadata)


if __name__ == "__main__":
    unittest.main()
