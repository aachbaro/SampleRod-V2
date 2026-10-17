from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from frontend.labo.artifact_store import LabArtifactStore
from frontend.labo.artifacts.drag import ArtifactDragBuilder
from frontend.labo.artifacts.mutations import ArtifactMutationStatus, ensure_artifact_mutations
from frontend.labo.artifacts.preview import ensure_artifact_preview
from frontend.labo.bins_panel import LaboBin, LaboBinsPanel
from frontend.labo.lab_artifact import ArtifactFileDurability, LabArtifact


class _Signal:
    def __init__(self): self.callbacks = []
    def connect(self, callback): self.callbacks.append(callback)
    def emit(self, *args):
        for callback in list(self.callbacks): callback(*args)


class _Player:
    def __init__(self):
        self.current_sample_id = -1; self.current_sample_path = ""
        self.is_playing = False; self.is_paused = False
    def clear_audio(self):
        self.current_sample_id = -1; self.current_sample_path = ""
        self.is_playing = False; self.is_paused = False
    def toggle_play(self, sample_id, path, duration):
        self.clear_audio(); self.current_sample_id = sample_id
        self.current_sample_path = path; self.is_playing = True; return True
    def get_position(self): return 0


class _SampleStore:
    def __init__(self, samples=()):
        self.samples = list(samples)
        self.sampleRenamed = _Signal(); self.sampleMoved = _Signal(); self.sampleMoveFailed = _Signal()
        self.move = Mock(return_value=True); self.add = Mock()
    def get_cached(self): return self.samples


def _setup(folder, samples=()):
    sample_store = _SampleStore(samples)
    context = SimpleNamespace(
        sample_store=sample_store, audio_player=_Player(),
        settings=SimpleNamespace(libraries=[]),
    )
    store = LabArtifactStore(context); context.lab_artifact_store = store
    settings = QSettings(os.path.join(folder, "bins.ini"), QSettings.Format.IniFormat)
    panel = LaboBinsPanel(context, settings)
    target = os.path.join(folder, "target"); os.makedirs(target, exist_ok=True)
    panel._bins = [LaboBin("bin", "Bin", target)]
    return context, store, panel, target


def _artifact(path, *, artifact_id="a", durability=ArtifactFileDurability.TEMPORARY):
    return LabArtifact(
        artifact_id, "slice", os.path.splitext(os.path.basename(path))[0], "C:/source.wav", temp_path=path,
        duration=1.0, origin="waveform_selection", file_durability=durability,
    )


class ArtifactBinPhaseETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def test_renamed_artifact_drop_uses_display_name_and_preserves_extension(self):
        for extension in (".wav", ".flac"):
            with self.subTest(extension=extension), tempfile.TemporaryDirectory() as folder:
                source = os.path.join(folder, "samplerod_random123" + extension)
                with open(source, "wb") as handle: handle.write(b"audio")
                context, store, panel, target = _setup(folder)
                artifact = _artifact(source); store.upsert(artifact)
                ensure_artifact_mutations(context, store).rename_display("a", "Mon kick" + extension)
                self.assertTrue(os.path.isfile(source))
                existing = os.path.join(target, "Mon_kick" + extension)
                with open(existing, "wb") as handle: handle.write(b"existing")
                panel._on_move_here_requested("bin", ArtifactDragBuilder().build(artifact).mime)
                with open(os.path.join(target, "Mon_kick_2" + extension), "rb") as handle:
                    self.assertEqual(handle.read(), b"audio")
                with open(existing, "rb") as handle: self.assertEqual(handle.read(), b"existing")
                self.assertFalse(os.path.exists(source))
                self.assertIsNone(store.artifact("a"))

    def test_indexed_renamed_artifact_passes_filename_to_move(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "old.wav"); open(source, "wb").close()
            tracked = SimpleNamespace(id=42, path=source)
            context, store, panel, target = _setup(folder, [tracked])
            artifact = _artifact(source); store.upsert(artifact)
            ensure_artifact_mutations(context, store).rename_display("a", "Nouveau kick")
            panel._on_move_here_requested("bin", ArtifactDragBuilder().build(artifact).mime)
            context.sample_store.move.assert_called_once_with(42, target, target_filename="Nouveau_kick.wav")
            moved = os.path.join(target, "Nouveau_kick.wav")
            shutil.move(source, moved); tracked.path = moved
            context.sample_store.sampleMoved.emit(42, target)
            self.assertIsNone(store.artifact("a"))

    def test_nonindexed_move_success_removes_only_after_physical_success(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.wav"); open(source, "wb").close()
            context, store, panel, target = _setup(folder)
            artifact = _artifact(source); store.upsert(artifact)
            results = []; panel.artifactMoveCompleted.connect(results.append)
            panel._on_move_here_requested("bin", ArtifactDragBuilder().build(artifact).mime)
            moved = os.path.join(target, "a.wav")
            self.assertFalse(os.path.exists(source)); self.assertTrue(os.path.isfile(moved))
            self.assertIsNone(store.artifact("a"))
            self.assertEqual(results[-1].status, ArtifactMutationStatus.SUCCESS)
            self.assertEqual(results[-1].moved_path, os.path.normpath(os.path.abspath(moved)))

    def test_durable_artifact_can_be_explicitly_moved_to_bin(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "durable.wav"); open(source, "wb").close()
            _, store, panel, target = _setup(folder)
            artifact = LabArtifact(
                "durable", "current_file", "durable", source, duration=1.0,
                file_durability=ArtifactFileDurability.DURABLE,
            )
            store.upsert(artifact)
            panel._on_move_here_requested("bin", ArtifactDragBuilder().build(artifact).mime)
            self.assertFalse(os.path.exists(source))
            self.assertTrue(os.path.isfile(os.path.join(target, "durable.wav")))
            self.assertIsNone(store.artifact("durable"))

    def test_nonindexed_collision_suffix_and_failure_keep_invariants(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.wav")
            with open(source, "wb") as handle: handle.write(b"new")
            _, store, panel, target = _setup(folder)
            with open(os.path.join(target, "a.wav"), "wb") as handle: handle.write(b"old")
            artifact = _artifact(source); store.upsert(artifact)
            panel._on_move_here_requested("bin", ArtifactDragBuilder().build(artifact).mime)
            self.assertTrue(os.path.isfile(os.path.join(target, "a_2.wav")))
            self.assertIsNone(store.artifact("a"))

            failed = os.path.join(folder, "failed.wav"); open(failed, "wb").close()
            artifact = _artifact(failed, artifact_id="failed"); store.upsert(artifact)
            results = []; panel.artifactMoveCompleted.connect(results.append)
            with patch("frontend.labo.bins_panel.shutil.move", side_effect=OSError("locked")):
                panel._on_move_here_requested("bin", ArtifactDragBuilder().build(artifact).mime)
            self.assertEqual(results[-1].status, ArtifactMutationStatus.FAILED)
            self.assertIs(store.artifact("failed"), artifact)
            self.assertTrue(os.path.isfile(failed))

    def test_indexed_move_waits_for_sample_moved_before_removing_card(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "indexed.wav"); open(source, "wb").close()
            tracked = SimpleNamespace(id=42, path=source)
            context, store, panel, target = _setup(folder, [tracked])
            artifact = _artifact(source); store.upsert(artifact)
            panel._on_move_here_requested("bin", ArtifactDragBuilder().build(artifact).mime)
            context.sample_store.move.assert_called_once_with(42, target)
            self.assertIs(store.artifact("a"), artifact)
            moved = os.path.join(target, "indexed.wav"); shutil.move(source, moved); tracked.path = moved
            context.sample_store.sampleMoved.emit(42, target)
            self.assertIsNone(store.artifact("a"))

    def test_indexed_collision_refuses_move_and_keeps_card(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "indexed.wav"); open(source, "wb").close()
            tracked = SimpleNamespace(id=42, path=source)
            context, store, panel, target = _setup(folder, [tracked])
            open(os.path.join(target, "indexed.wav"), "wb").close()
            artifact = _artifact(source); store.upsert(artifact); results = []
            panel.artifactMoveCompleted.connect(results.append)
            panel._on_move_here_requested("bin", ArtifactDragBuilder().build(artifact).mime)
            context.sample_store.move.assert_not_called()
            self.assertEqual(results[-1].status, ArtifactMutationStatus.FAILED)
            self.assertIs(store.artifact("a"), artifact); self.assertTrue(os.path.isfile(source))

    def test_indexed_worker_failure_clears_pending_and_keeps_card(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "indexed.wav"); open(source, "wb").close()
            tracked = SimpleNamespace(id=42, path=source)
            context, store, panel, target = _setup(folder, [tracked])
            artifact = _artifact(source); store.upsert(artifact); results = []
            panel.artifactMoveCompleted.connect(results.append)
            panel._on_move_here_requested("bin", ArtifactDragBuilder().build(artifact).mime)
            context.sample_store.sampleMoveFailed.emit(42, "locked")
            self.assertEqual(results[-1].status, ArtifactMutationStatus.FAILED)
            self.assertEqual(panel._pending_indexed_artifact_moves, {})
            self.assertIs(store.artifact("a"), artifact); self.assertTrue(os.path.isfile(source))

    def test_move_stops_only_matching_preview_and_never_double_unlinks(self):
        with tempfile.TemporaryDirectory() as folder:
            a_path = os.path.join(folder, "a.wav"); b_path = os.path.join(folder, "b.wav")
            open(a_path, "wb").close(); open(b_path, "wb").close()
            context, store, panel, target = _setup(folder)
            a = _artifact(a_path); b = _artifact(b_path, artifact_id="b")
            store.upsert(a); store.upsert(b)
            ensure_artifact_preview(context).play_pause(b)
            with patch("frontend.labo.artifacts.mutations.Path.unlink") as unlink:
                panel._on_move_here_requested("bin", ArtifactDragBuilder().build(a).mime)
                unlink.assert_not_called()
            self.assertTrue(ensure_artifact_preview(context).is_active(b))

            # L'artefact actif est libéré avant le déplacement explicite.
            c_path = os.path.join(folder, "c.wav"); open(c_path, "wb").close()
            c = _artifact(c_path, artifact_id="c"); store.upsert(c)
            ensure_artifact_preview(context).play_pause(c)
            panel._on_move_here_requested("bin", ArtifactDragBuilder().build(c).mime)
            self.assertFalse(context.audio_player.is_playing)

    def test_complete_move_requires_new_file_and_never_removes_early(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.wav"); open(source, "wb").close()
            context, store, panel, target = _setup(folder)
            artifact = _artifact(source); store.upsert(artifact)
            result = ensure_artifact_mutations(context, store).complete_move_to_bin(
                "a", source, os.path.join(target, "missing.wav"),
            )
            self.assertEqual(result.status, ArtifactMutationStatus.FAILED)
            self.assertIs(store.artifact("a"), artifact)


if __name__ == "__main__": unittest.main()
