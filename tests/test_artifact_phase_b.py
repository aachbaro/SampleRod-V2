from __future__ import annotations

import inspect
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from frontend.dragdrop import (
    AudioSelection, DragItem, DragKind, DragPayload, DragProvenance,
    MaterialOperation, MaterialStatus,
)
from frontend.labo.artifact_store import LabArtifactStore
from frontend.labo.artifacts.creation import ArtifactCreationRequest, ArtifactCreationService
from frontend.labo.lab_artifact import ArtifactFileDurability, LabArtifact
from frontend.labo.waveform_tool import WaveformToolWidget
from frontend.labo.stem_widgets import StemSessionWidget


class _Signal:
    def connect(self, callback): self.callback = callback


def _context():
    return SimpleNamespace(
        sample_store=SimpleNamespace(sampleRenamed=_Signal(), get_cached=lambda: []),
        audio_player=SimpleNamespace(current_sample_path=""),
        settings=SimpleNamespace(libraries=[]),
    )


class ArtifactPhaseBTests(unittest.TestCase):
    def test_legacy_construction_and_inference_remain_compatible(self):
        durable = LabArtifact("old-source", "current_file", "Source", "C:/source.wav")
        temporary = LabArtifact("old-temp", "slice", "Slice", "C:/source.wav",
                                temp_path="C:/temp.wav")
        self.assertIsNone(durable.file_durability)
        self.assertEqual(durable.effective_file_durability, ArtifactFileDurability.DURABLE)
        self.assertEqual(temporary.effective_file_durability, ArtifactFileDurability.TEMPORARY)

    def test_explicit_durability_overrides_historical_inference(self):
        artifact = LabArtifact("a", "slice", "A", "C:/source.wav", temp_path="C:/temp.wav",
                               file_durability=ArtifactFileDurability.DURABLE)
        self.assertEqual(artifact.effective_file_durability, ArtifactFileDurability.DURABLE)

    def test_external_path_import_is_durable_and_deduplicated(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "source.wav"); open(path, "wb").close()
            store = LabArtifactStore(_context())
            with patch("frontend.labo.artifacts.creation.get_audio_duration", return_value=1.0):
                first = store.import_paths([path])[0]
                second = store.import_paths([path])[0]
            self.assertEqual(first.file_durability, ArtifactFileDurability.DURABLE)
            self.assertIs(first, second)
            self.assertEqual(len(store.all_artifacts()), 1)

    def test_canonical_requests_cover_all_five_kinds_and_owned_outputs(self):
        service = ArtifactCreationService()
        for kind in ("slice", "current_file", "stem", "break_preview", "break_pattern"):
            with self.subTest(kind=kind):
                result = service.create(ArtifactCreationRequest(
                    kind=kind, display_name=kind, source_path="C:/source.wav",
                    temp_path=f"C:/temp/{kind}.wav",
                    file_durability=ArtifactFileDurability.TEMPORARY,
                ))
                self.assertEqual(result.artifact.kind, kind)
                self.assertEqual(result.artifact.file_durability, ArtifactFileDurability.TEMPORARY)

    def test_modern_selection_preserves_kind_operation_status_source_and_bounds(self):
        with tempfile.TemporaryDirectory() as folder:
            rendered = os.path.join(folder, "selection.wav"); open(rendered, "wb").close()
            payload = DragPayload(
                DragKind.AUDIO_SELECTION,
                (DragItem(path=rendered, display_name="Selection", duration=1.5),),
                status=MaterialStatus.DERIVED,
                selection=AudioSelection(2.25, 3.75, "C:/original.wav", 48000),
                provenance=DragProvenance("C:/original.wav", MaterialOperation.SELECTION),
            )
            with patch("frontend.labo.artifacts.creation.get_audio_duration", return_value=0.0):
                artifact = ArtifactCreationService().from_drag_payload(payload).artifact
            self.assertEqual(artifact.kind, "slice")
            self.assertEqual(artifact.operation, MaterialOperation.SELECTION.value)
            self.assertEqual(artifact.source_path, os.path.normpath(os.path.abspath("C:/original.wav")))
            self.assertEqual((artifact.start_time, artifact.end_time), (2.25, 3.75))
            self.assertEqual(artifact.metadata["previous_status"], "derived")
            self.assertEqual(artifact.metadata["previous_kind"], "audio_selection")
            self.assertEqual(artifact.file_durability, ArtifactFileDurability.TEMPORARY)

    def test_modern_artifact_preserves_real_kind_and_operation_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "break.wav"); open(path, "wb").close()
            payload = DragPayload(
                DragKind.ARTIFACT,
                (DragItem(path=path, display_name="Break", metadata={
                    "artifact_kind": "break_pattern",
                    "artifact_operation": "render_break_pattern",
                    "artifact_file_durability": "temporary",
                }),),
                status=MaterialStatus.ARTIFACT,
                provenance=DragProvenance("C:/source.wav", MaterialOperation.ARTIFACT_CREATION),
            )
            with patch("frontend.labo.artifacts.creation.get_audio_duration", return_value=0.0):
                artifact = ArtifactCreationService().from_drag_payload(payload).artifact
            self.assertEqual(artifact.kind, "break_pattern")
            self.assertEqual(artifact.operation, "render_break_pattern")
            self.assertEqual(artifact.metadata["previous_status"], "artifact")
            self.assertEqual(artifact.metadata["previous_kind"], "break_pattern")
            self.assertEqual(artifact.file_durability, ArtifactFileDurability.TEMPORARY)
            self.assertEqual(artifact.temp_path, os.path.normpath(os.path.abspath(path)))

    def test_creation_service_upserts_through_store_and_preserves_signal(self):
        store = LabArtifactStore(_context()); seen = []
        store.artifactUpserted.connect(seen.append)
        artifact = ArtifactCreationService(store).create(ArtifactCreationRequest(
            kind="current_file", display_name="A", source_path="C:/a.wav",
            file_durability=ArtifactFileDurability.DURABLE,
        )).artifact
        self.assertIs(store.artifact(artifact.artifact_id), artifact)
        self.assertEqual(seen, [artifact])

    def test_internal_producers_declare_explicit_temporary_durability(self):
        import importlib
        classes = (
            WaveformToolWidget,
            StemSessionWidget,
            importlib.import_module("frontend.labo.break.break_quantize").BreakQuantizeController,
            importlib.import_module("frontend.labo.break.generator.generator_export").BreakGeneratorExportController,
        )
        for cls in classes:
            with self.subTest(producer=cls.__name__):
                self.assertIn("ArtifactFileDurability.TEMPORARY", inspect.getsource(cls))


if __name__ == "__main__":
    unittest.main()
