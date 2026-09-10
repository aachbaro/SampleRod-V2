from __future__ import annotations

import gc
import os
import tempfile
import unittest
from types import SimpleNamespace

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from frontend.labo.artifact_store import LabArtifactStore
from frontend.labo.artifact_tray import ArtifactTrayWidget
from frontend.labo.artifacts.preview import (
    ArtifactPreviewController, ArtifactPreviewKey, ensure_artifact_preview,
)
from frontend.labo.lab_artifact import LabArtifact


class _Signal:
    def connect(self, callback): self.callback = callback


class _Player:
    def __init__(self):
        self.current_sample_id = -1
        self.current_sample_path = ""
        self.current_sample_duration = 0.0
        self.is_playing = False
        self.is_paused = False
        self.position = 0
        self.clear_count = 0
        self.toggle_count = 0
        self.seek_calls = []
        self.finish_on_poll = False

    def clear_audio(self):
        self.clear_count += 1
        self.current_sample_id = -1
        self.current_sample_path = ""
        self.is_playing = False
        self.is_paused = False

    def toggle_play(self, sample_id, path, duration):
        self.toggle_count += 1
        if self.current_sample_id == sample_id and self.is_playing:
            self.is_paused = not self.is_paused
            return not self.is_paused
        self.clear_audio()
        self.current_sample_id = sample_id
        self.current_sample_path = path
        self.current_sample_duration = duration
        self.position = 0
        self.is_playing = True
        self.is_paused = False
        return True

    def seek_position(self, sample_id, path, duration, position):
        was_paused = self.is_paused and self.current_sample_id == sample_id
        if self.current_sample_id != sample_id:
            self.clear_audio()
        self.current_sample_id = sample_id
        self.current_sample_path = path
        self.current_sample_duration = duration
        self.position = position
        self.is_playing = True
        self.is_paused = was_paused
        self.seek_calls.append((sample_id, path, duration, position))
        return not self.is_paused

    def get_position(self):
        if self.finish_on_poll:
            self.clear_audio()
            return -1
        return self.position


class _Renderer(QObject):
    def __init__(self):
        super().__init__()
        self.active = []
        self.positions = []
        self.states = []
        self.stops = []

    def on_active(self, artifact): self.active.append(artifact)
    def on_position(self, artifact, position): self.positions.append((artifact, position))
    def on_state(self, artifact, playing, paused): self.states.append((artifact, playing, paused))
    def on_stopped(self, artifact): self.stops.append(artifact)


def _context(player):
    return SimpleNamespace(
        audio_player=player,
        sample_store=SimpleNamespace(sampleRenamed=_Signal(), get_cached=lambda: []),
        settings=SimpleNamespace(libraries=[]),
    )


class ArtifactPreviewControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.a_path = os.path.join(self.temp.name, "a.wav")
        self.b_path = os.path.join(self.temp.name, "b.wav")
        open(self.a_path, "wb").close(); open(self.b_path, "wb").close()
        self.a = LabArtifact("a", "slice", "A", self.a_path, duration=2.0)
        self.b = LabArtifact("b", "stem", "B", self.b_path, duration=3.0)
        self.player = _Player()
        self.controller = ArtifactPreviewController(self.player)

    def tearDown(self):
        self.controller.synchronization_timer.stop()
        self.temp.cleanup()

    def test_singleton_per_app_context(self):
        context = _context(self.player)
        self.assertIs(ensure_artifact_preview(context), ensure_artifact_preview(context))

    def test_identity_is_explicit_id_and_normalized_path(self):
        key = ArtifactPreviewKey.from_artifact(self.a)
        self.assertEqual(key.artifact_id, "a")
        self.assertEqual(key.path, os.path.normpath(os.path.abspath(self.a_path)))
        self.assertNotIn("hash", inspect_source(ArtifactPreviewKey))

    def test_play_pause_and_resume(self):
        self.assertTrue(self.controller.play_pause(self.a))
        self.assertTrue(self.controller.is_active(self.a))
        self.assertFalse(self.controller.play_pause(self.a))
        self.assertTrue(self.player.is_paused)
        self.assertTrue(self.controller.play_pause(self.a))
        self.assertFalse(self.player.is_paused)

    def test_switch_a_to_b_preserves_global_exclusivity(self):
        self.controller.play_pause(self.a)
        self.controller.play_pause(self.b)
        self.assertFalse(self.controller.is_active(self.a))
        self.assertTrue(self.controller.is_active(self.b))
        self.assertEqual(self.player.current_sample_path, ArtifactPreviewKey.from_artifact(self.b).path)

    def test_external_global_audio_is_replaced(self):
        self.player.current_sample_id = 42
        self.player.current_sample_path = self.b_path
        self.player.is_playing = True
        self.assertTrue(self.controller.play_pause(self.a))
        self.assertEqual(self.player.current_sample_path, ArtifactPreviewKey.from_artifact(self.a).path)

    def test_seek_clamps_and_does_not_toggle_play(self):
        self.controller.play_pause(self.a)
        toggles = self.player.toggle_count
        self.controller.seek(self.a, 9000)
        self.assertEqual(self.player.seek_calls[-1][-1], 2000)
        self.assertEqual(self.player.toggle_count, toggles)

    def test_seek_while_paused_stays_paused(self):
        self.controller.play_pause(self.a)
        self.controller.play_pause(self.a)
        self.assertFalse(self.controller.seek(self.a, 500))
        self.assertTrue(self.player.is_paused)

    def test_natural_end_resets_all_state(self):
        stopped = []
        self.controller.stopped.connect(stopped.append)
        self.controller.play_pause(self.a)
        self.player.finish_on_poll = True
        self.controller.sync_now()
        self.assertIsNone(self.controller.active_artifact)
        self.assertEqual(stopped, [self.a])

    def test_stop_variants(self):
        self.assertFalse(self.controller.stop())
        self.controller.play_pause(self.a)
        self.assertFalse(self.controller.stop(self.b))
        self.assertTrue(self.controller.is_active(self.a))
        self.assertTrue(self.controller.stop(self.a))
        self.controller.play_pause(self.a)
        self.assertTrue(self.controller.stop())

    def test_interrupt_for_mutation_only_matching_artifact(self):
        self.controller.play_pause(self.a)
        self.assertFalse(self.controller.interrupt_for_mutation(self.b))
        self.assertTrue(self.controller.is_active(self.a))
        self.assertTrue(self.controller.interrupt_for_mutation(self.a))
        self.assertFalse(self.player.is_playing)

    def test_missing_file_is_refused(self):
        missing = LabArtifact("missing", "slice", "Missing", os.path.join(self.temp.name, "x.wav"))
        self.assertFalse(self.controller.play_pause(missing))
        self.assertFalse(self.controller.seek(missing, 10))
        self.assertIsNone(self.controller.active_artifact)

    def test_two_renderers_receive_same_state_and_position(self):
        first = _Renderer(); second = _Renderer()
        for name, renderer in (("first", first), ("second", second)):
            self.controller.attach_renderer(
                name, renderer, active=renderer.on_active, position=renderer.on_position,
                state=renderer.on_state, stopped=renderer.on_stopped,
            )
        self.controller.play_pause(self.a)
        self.controller.seek(self.a, 750)
        self.controller.play_pause(self.a)
        self.assertEqual(first.positions[-1][1], 750)
        self.assertEqual(second.positions[-1][1], 750)
        self.assertTrue(first.states[-1][2])
        self.assertEqual(first.states[-1], second.states[-1])

    def test_garbage_collected_renderer_is_detached_safely(self):
        renderer = _Renderer()
        self.controller.attach_renderer("dead", renderer, state=renderer.on_state)
        del renderer; gc.collect()
        self.controller.playbackStateChanged.emit(self.a, True, False)
        self.assertNotIn("dead", self.controller._renderers)

    def test_two_trays_share_controller_state_and_only_one_timer(self):
        context = _context(self.player)
        context.lab_artifact_store = LabArtifactStore(context)
        first = ArtifactTrayWidget(context); second = ArtifactTrayWidget(context)
        first.upsert_artifact(self.a); second.upsert_artifact(self.a)
        first._toggle_preview("a")
        self.assertTrue(first._rows["a"][1]._playing)
        self.assertTrue(second._rows["a"][1]._playing)
        second._on_seek_requested("a", 600)
        self.assertEqual(first._rows["a"][1].slider.value(), 600)
        self.assertEqual(second._rows["a"][1].slider.value(), 600)
        self.assertFalse(hasattr(first, "_preview_timer"))
        self.assertFalse(hasattr(second, "_preview_timer"))
        self.assertIs(first._preview_controller, second._preview_controller)
        first.deleteLater(); self.app.processEvents()
        self.assertTrue(second._preview_controller.is_active(self.a))
        second.deleteLater()


def inspect_source(value) -> str:
    import inspect
    return inspect.getsource(value)


if __name__ == "__main__":
    unittest.main()
