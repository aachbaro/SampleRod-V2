from __future__ import annotations

import inspect
import importlib
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from frontend.labo.artifact_store import LabArtifactStore
from frontend.labo.lab_artifact import LabArtifactKind
from frontend.labo.stem_widgets import StemSessionWidget, StemTile
from frontend.labo.waveform_tool import WaveformToolWidget
from frontend.labo import labo_widget

BreakQuantizeController = importlib.import_module(
    "frontend.labo.break.break_quantize"
).BreakQuantizeController
BreakGeneratorExportController = importlib.import_module(
    "frontend.labo.break.generator.generator_export"
).BreakGeneratorExportController


class ArtifactCreationContractTests(unittest.TestCase):
    def test_five_kinds_remain_declared(self):
        self.assertEqual(
            set(LabArtifactKind.__args__),
            {"slice", "current_file", "stem", "break_preview", "break_pattern"},
        )

    def test_waveform_producers_preserve_slice_and_current_file_provenance(self):
        source = inspect.getsource(WaveformToolWidget)
        for token in ('kind="slice"', 'origin="waveform_selection"',
                      'kind="current_file"', 'origin="waveform_current_file"'):
            self.assertIn(token, source)

    def test_stem_mix_producer_preserves_stem_provenance(self):
        source = inspect.getsource(StemSessionWidget._emit_mix_artifact)
        self.assertIn('kind="stem"', source)
        self.assertIn('origin="stem_mixer"', source)
        self.assertIn('operation="stem_mixdown"', source)

    def test_break_producers_preserve_preview_and_pattern_provenance(self):
        quantize = inspect.getsource(BreakQuantizeController)
        generated = inspect.getsource(BreakGeneratorExportController)
        self.assertIn('kind="break_preview"', quantize)
        self.assertIn('origin="break_quantize_preview"', quantize)
        self.assertIn('kind="break_pattern"', generated)
        self.assertIn('origin="break_generator"', generated)

    def test_manual_import_creates_persisted_current_file_with_origin(self):
        class Signal:
            def connect(self, callback): self.callback = callback
        context = SimpleNamespace(
            sample_store=SimpleNamespace(sampleRenamed=Signal(), get_cached=lambda: []),
            audio_player=SimpleNamespace(current_sample_path=""),
            settings=SimpleNamespace(libraries=[]),
        )
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "legacy.wav"); open(path, "wb").close()
            store = LabArtifactStore(context)
            with patch("frontend.labo.artifacts.creation.get_audio_duration", return_value=1.0):
                artifact = store.import_paths([path], origin="contract")[0]
        self.assertEqual(artifact.kind, "current_file")
        self.assertTrue(artifact.persisted)
        self.assertEqual(artifact.origin, "contract")

    def test_stem_tile_individual_artifact_signal_is_not_connected_by_labo_orchestrator(self):
        # Characterization only: StemTile exposes the signal, while LaboWidget
        # wires the aggregate stem tool signal and has no direct StemTile wiring.
        self.assertTrue(hasattr(StemTile, "artifactRequested"))
        wiring = inspect.getsource(labo_widget.LaboWidget)
        self.assertIn("self.stem_separator_tool.artifactCreated.connect", wiring)
        self.assertNotIn("StemTile", wiring)


if __name__ == "__main__":
    unittest.main()
