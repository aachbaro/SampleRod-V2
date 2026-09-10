from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from frontend.labo.artifact_store import LabArtifactStore
from frontend.labo.lab_artifact import LabArtifact


class _Signal:
    def connect(self, callback): self.callback = callback


def _context(sample_store=None, player=None):
    sample_store = sample_store or SimpleNamespace(sampleRenamed=_Signal(), get_cached=lambda: [], add=Mock())
    return SimpleNamespace(sample_store=sample_store, audio_player=player or SimpleNamespace(
        current_sample_path="", clear_audio=Mock()), settings=SimpleNamespace(libraries=[]))


class ArtifactMutationContractTests(unittest.TestCase):
    def test_historical_ambiguous_temp_is_preserved_while_card_is_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "source.wav")
            temp = os.path.join(folder, "temp.wav")
            open(source, "wb").close(); open(temp, "wb").close()
            store = LabArtifactStore(_context())
            store.upsert(LabArtifact("a", "slice", "A", source, temp_path=temp))
            store.remove("a", delete_from_disk=True)
            self.assertTrue(os.path.exists(temp))
            self.assertTrue(os.path.exists(source))

    def test_saved_path_is_not_deleted_when_card_is_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            saved = os.path.join(folder, "saved.wav")
            open(saved, "wb").close()
            artifact = LabArtifact("a", "slice", "A", saved, persisted=True,
                                   metadata={"saved_path": saved})
            store = LabArtifactStore(_context())
            store.upsert(artifact)
            store.remove("a", delete_from_disk=True)
            self.assertTrue(os.path.exists(saved))

    def test_current_temp_rename_changes_display_only(self):
        with tempfile.TemporaryDirectory() as folder:
            temp = os.path.join(folder, "before.wav")
            open(temp, "wb").close()
            artifact = LabArtifact("a", "slice", "Before", "C:/source.wav", temp_path=temp)
            store = LabArtifactStore(_context())
            store.upsert(artifact)
            self.assertTrue(store.rename_artifact("a", "After"))
            self.assertEqual(artifact.display_name, "After")
            self.assertEqual(artifact.temp_path, temp)
            self.assertTrue(os.path.isfile(temp))

    def test_current_temp_rename_allows_duplicate_display_without_filesystem_collision(self):
        with tempfile.TemporaryDirectory() as folder:
            before = os.path.join(folder, "Before.wav")
            collision = os.path.join(folder, "After.wav")
            open(before, "wb").close(); open(collision, "wb").close()
            artifact = LabArtifact("a", "slice", "Before", "C:/source.wav", temp_path=before)
            store = LabArtifactStore(_context()); store.upsert(artifact)
            self.assertTrue(store.rename_artifact("a", "After"))
            self.assertEqual(artifact.display_name, "After")
            self.assertEqual(artifact.temp_path, before)
            self.assertTrue(os.path.isfile(before))
            self.assertTrue(os.path.isfile(collision))

    def test_current_durable_source_rename_never_delegates_to_sample_store(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "before.wav")
            open(source, "wb").close()
            sample_store = SimpleNamespace(sampleRenamed=_Signal(), get_cached=lambda: [],
                                           rename_by_path=Mock(return_value=(True, "")))
            artifact = LabArtifact("a", "current_file", "Before", source, persisted=True)
            store = LabArtifactStore(_context(sample_store=sample_store))
            store.upsert(artifact)
            self.assertTrue(store.rename_artifact("a", "After"))
            sample_store.rename_by_path.assert_not_called()
            self.assertEqual(artifact.source_path, source)

    def test_save_uses_collision_suffix_indexes_copy_and_keeps_card(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "source.wav")
            target = os.path.join(folder, "target")
            os.mkdir(target)
            with open(source, "wb") as handle: handle.write(b"audio")
            open(os.path.join(target, "Name.wav"), "wb").close()
            context = _context()
            artifact = LabArtifact("a", "slice", "Name", source)
            store = LabArtifactStore(context); store.upsert(artifact)
            result = store.save_to_directory("a", target)
            self.assertTrue(result.endswith("Name_2.wav"))
            self.assertIs(store.artifact("a"), artifact)
            self.assertEqual(artifact.metadata["saved_path"], result)
            context.sample_store.add.assert_called_once_with(result)

    def test_active_preview_is_stopped_before_remove_and_rename(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.wav"); open(path, "wb").close()
            player = SimpleNamespace(current_sample_path=path, clear_audio=Mock())
            store = LabArtifactStore(_context(player=player))
            artifact = LabArtifact("a", "slice", "A", path, temp_path=path)
            store.upsert(artifact); store.rename_artifact("a", "B")
            self.assertEqual(player.clear_audio.call_count, 1)
            player.current_sample_path = artifact.temp_path
            store.remove("a")
            self.assertEqual(player.clear_audio.call_count, 2)


if __name__ == "__main__":
    unittest.main()
