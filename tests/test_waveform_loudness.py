import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import unittest
import tempfile
from pathlib import Path
import soundfile as sf
from concurrent.futures import Future
from unittest.mock import patch
import numpy as np
from PySide6.QtWidgets import QApplication, QWidget

from backend.services.loudness import (Loudness, process_loudness, process_peak,
                                       export_compilation_versions)
from backend.services.audio_metadata import _resolve_ffmpeg_executable
from frontend.sample_gui.waveform.waveform_loudness import LoudnessDialog
from frontend.sample_gui.waveform.waveform_history import WaveformHistoryController
from frontend.sample_gui.waveform.history_stack import HistoryStack

APP = QApplication.instance() or QApplication([])


@unittest.skipUnless(_resolve_ffmpeg_executable(), "FFmpeg required")
class LoudnessAudioTests(unittest.TestCase):
    def test_mono_target_and_independent_meter(self):
        import pyloudnorm as pyln
        sr = 48000
        original = (0.1 * np.sin(2*np.pi*1000*np.arange(sr*3)/sr)).astype("float32")
        copy = original.copy()
        before, output, after = process_loudness(original, sr, -6)
        self.assertAlmostEqual(before.integrated, -23.05, delta=.15)
        self.assertAlmostEqual(pyln.Meter(sr).integrated_loudness(output), -6, delta=.2)
        self.assertLessEqual(after.true_peak, -1)
        self.assertEqual(output.shape, original.shape)
        np.testing.assert_array_equal(original, copy)

    def test_stereo_transients_ceiling_and_duration(self):
        sr = 44100
        t = np.arange(sr*4)/sr
        mono = (.04*np.sin(2*np.pi*997*t)).astype("float32")
        mono[::sr//4] = .9
        source = np.column_stack((mono, mono*.5))
        _, output, after = process_loudness(source, sr, -6)
        self.assertEqual(source.shape, output.shape)
        self.assertTrue(np.isfinite(output).all())
        self.assertLessEqual(after.true_peak, -.99)
        np.testing.assert_allclose(output[:, 1], output[:, 0]*.5, atol=1e-6)
        # A high crest-factor source must NOT be limited to force -6 LUFS.
        self.assertLess(after.integrated, -6.2)
        gain = float(output[0, 0]) / float(source[0, 0])
        np.testing.assert_allclose(output, source * gain, rtol=2e-6, atol=1e-8)

    def test_export_both_from_same_source_without_overwrite(self):
        sr = 48000
        source = (.1*np.sin(2*np.pi*1000*np.arange(sr)/sr)).astype('float32')
        with tempfile.TemporaryDirectory() as folder:
            destination, metrics = export_compilation_versions(source, sr, folder, 'mix')
            paths = list(destination.glob('*.wav'))
            self.assertEqual(len(paths), 2)
            for path in paths:
                output, rate = sf.read(path)
                self.assertEqual(rate, sr)
                self.assertEqual(len(output), len(source))
                self.assertEqual(sf.info(path).subtype, 'PCM_24')
                gain = output[12] / source[12]
                np.testing.assert_allclose(output, source * gain, atol=3e-7)
            peak, _ = sf.read(destination / 'mix_peak-6dBFS.wav')
            self.assertAlmostEqual(20*np.log10(np.max(np.abs(peak))), -6, places=4)
            self.assertTrue((destination / 'Mesures.txt').exists())


class PeakAudioTests(unittest.TestCase):
    def test_gain_up_and_down_preserves_dynamics_and_stereo(self):
        for amplitude in (.1, .9):
            source = np.array([[amplitude, -amplitude*.3], [.002, -.04]], dtype='float32')
            original = source.copy()
            _, output, after = process_peak(source, 48000, -6)
            self.assertAlmostEqual(after.sample_peak, -6, places=5)
            self.assertLessEqual(after.sample_peak, -6)
            gain = output[0, 0] / source[0, 0]
            np.testing.assert_allclose(output, source*gain, rtol=1e-6)
            np.testing.assert_array_equal(source, original)

    def test_silence_is_rejected(self):
        with self.assertRaises(ValueError):
            process_peak(np.zeros(100), 48000, -6)

    def test_silence_and_short_signal(self):
        with self.assertRaises(ValueError):
            process_loudness(np.zeros(48000), 48000, -6)
        with self.assertRaises(ValueError):
            process_loudness(np.ones(100), 48000, -6)


class FakeWaveform(QWidget):
    def __init__(self):
        super().__init__()
        self.waveform_data = np.zeros(48000, dtype="float32")
        self.sample_rate = 48000
        self.history = HistoryStack()
        self._record_history = True

    def stop_and_reset(self):
        pass

    def _draw_waveform(self):
        pass

    def play_from_start(self):
        pass


class LoudnessUITests(unittest.TestCase):
    def setUp(self):
        self.widget = FakeWaveform()
        self.future = Future()
        self.executor = patch('frontend.sample_gui.waveform.waveform_loudness.ThreadPoolExecutor')
        factory = self.executor.start()
        factory.return_value.submit.return_value = self.future
        self.addCleanup(self.executor.stop)
        self.dialog = LoudnessDialog(self.widget)
        self.addCleanup(self.dialog.reject)

    def ready(self):
        output = np.ones(48000, dtype="float32")*.2
        self.future.set_result((Loudness(-20, -10, 2), output, Loudness(-6, -1, 2)))
        self.dialog.poll()
        return output

    def test_preview_cancel_restores_and_settings_invalidate(self):
        original = self.widget.waveform_data
        output = self.ready()
        self.dialog.preview(output)
        self.assertIs(self.widget.waveform_data, output)
        self.dialog.target.setValue(-9)
        self.assertIs(self.widget.waveform_data, original)
        self.assertFalse(self.dialog.apply.isEnabled())
        self.assertIsNone(self.dialog.processed)
        self.dialog.reject()
        self.assertIs(self.widget.waveform_data, original)

    def test_pending_close_is_safe(self):
        original = self.widget.waveform_data
        self.dialog.reject()
        self.assertIs(self.widget.waveform_data, original)
        self.assertFalse(self.dialog.timer.isActive())

    def test_peak_mode_uses_peak_processor_and_dbfs_units(self):
        self.ready()
        pending = Future()
        with patch.object(self.dialog.executor, 'submit', return_value=pending) as submit:
            self.dialog.mode.setCurrentIndex(1)
            self.assertIs(submit.call_args.args[0], process_peak)
            self.assertEqual(self.dialog.target.suffix(), ' dBFS')
            self.assertTrue(self.dialog.ceiling.isHidden())
            self.assertFalse(self.dialog.apply.isEnabled())

    def test_export_uses_original_even_after_preview(self):
        output = self.ready()
        self.dialog.preview(output)
        with patch('frontend.sample_gui.waveform.waveform_loudness.QFileDialog.getExistingDirectory',
                   return_value='exports'), patch.object(self.dialog.executor, 'submit',
                                                        return_value=Future()) as submit:
            self.dialog.export_versions()
            self.assertIs(submit.call_args.args[0], export_compilation_versions)
            self.assertIs(submit.call_args.args[1], self.dialog.original)
            self.assertIs(self.widget.waveform_data, self.dialog.original)
            self.dialog.exporting = False

    def test_undo_redo_restores_buffers(self):
        original = self.widget.waveform_data
        output = self.ready()
        controller = WaveformHistoryController(self.widget)
        controller.push_history({"action": "loudness", "before": original, "after": output})
        self.widget.waveform_data = output
        controller.undo()
        self.assertIs(self.widget.waveform_data, original)
        controller.redo()
        self.assertIs(self.widget.waveform_data, output)


if __name__ == '__main__':
    unittest.main()
