"""Integrated LUFS processing through FFmpeg's EBU R128 loudnorm filter.

Work on float WAV snapshots; never write to the user's source file.
https://ffmpeg.org/ffmpeg-filters.html#loudnorm
"""
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

import numpy as np
import soundfile as sf

from backend.services.audio_metadata import _resolve_ffmpeg_executable


@dataclass(frozen=True)
class Loudness:
    integrated: float
    true_peak: float
    loudness_range: float


@dataclass(frozen=True)
class PeakLevel:
    sample_peak: float


def process_peak(audio, sample_rate, target=None, ceiling=None):
    """Apply one shared gain to all samples/channels; no limiting or compression."""
    audio = np.asarray(audio, dtype=np.float32)
    if (audio.ndim not in (1, 2) or not audio.size or sample_rate <= 0
            or (audio.ndim == 2 and audio.shape[1] not in (1, 2))
            or not np.isfinite(audio).all()):
        raise ValueError("Un signal mono ou stéréo valide est nécessaire.")
    peak = float(np.max(np.abs(audio)))
    before = PeakLevel(20 * math.log10(peak) if peak else -math.inf)
    if target is None:
        return before, None, None
    if not math.isfinite(target) or not -70 <= target <= 0:
        raise ValueError("La cible doit être comprise entre −70 et 0 dBFS.")
    if not peak:
        raise ValueError("Le silence ne peut pas être normalisé.")
    # Round down to avoid exceeding the requested sample peak in float32.
    amplitude = np.nextafter(np.float32(10 ** (target / 20)), np.float32(0))
    output = (audio.astype(np.float64) * (float(amplitude) / peak)).astype(np.float32)
    after = PeakLevel(20 * math.log10(float(np.max(np.abs(output)))))
    return before, output, after


def export_compilation_versions(audio, sample_rate, folder, name):
    """Export both presets independently from the same source, into a new folder."""
    before, loud, after = process_loudness(audio, sample_rate, -6, -1)
    _, peak, peak_after = process_peak(audio, sample_rate, -6)
    safe_name = re.sub(r'[^\w .-]', '_', name).strip(' .')[:100] or 'audio'
    destination = Path(tempfile.mkdtemp(prefix=safe_name + '_versions_', dir=folder))
    outputs = []
    try:
        for suffix, data in ((f"{after.integrated:.1f}LUFS", loud), ("peak-6dBFS", peak)):
            path = destination / f"{safe_name}_{suffix}.wav"
            outputs.append(path)
            sf.write(path, data, sample_rate, subtype="PCM_24")
        report = destination / "Mesures.txt"
        outputs.append(report)
        report.write_text(
            "Deux versions issues du même audio original. WAV PCM 24 bits.\n"
            f"Fréquence conservée : {sample_rate} Hz.\n\n"
            f"Version LUFS : cible -6 LUFS intégrés, plafond -1 dBTP, gain constant uniquement.\n"
            f"Mesure avant quantification : {after.integrated:.2f} LUFS, {after.true_peak:.2f} dBTP.\n"
            + ("Cible LUFS non atteinte : plafond de crêtes prioritaire pour préserver la dynamique.\n" if abs(after.integrated + 6) > .2 else "")
            + f"\nVersion peak-6dBFS : gain constant, sans compression ni limitation.\n"
            f"Crête avant quantification : {peak_after.sample_peak:.2f} dBFS.\n",
            encoding="utf-8")
    except Exception:
        for path in outputs:
            path.unlink(missing_ok=True)
        destination.rmdir()
        raise
    return destination, after


def _run(source, rate, filters, destination=None):
    executable = _resolve_ffmpeg_executable()
    if not executable:
        raise ValueError("FFmpeg est introuvable. Installez imageio-ffmpeg pour mesurer les LUFS.")
    command = [executable, "-hide_banner", "-nostdin", "-nostats", "-y",
               "-i", str(source), "-af", filters, "-ar", str(rate)]
    command += (["-c:a", "pcm_f32le", str(destination)] if destination else ["-f", "null", "-"])
    result = subprocess.run(command, capture_output=True, text=True, timeout=600,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError("Échec du traitement FFmpeg : " + result.stderr[-1200:])
    blocks = re.findall(r'\{[^{}]*"input_i"[^{}]*\}', result.stderr)
    if not blocks:
        raise RuntimeError("FFmpeg n'a pas retourné de mesure LUFS.")
    return json.loads(blocks[-1])


def _metrics(stats):
    return Loudness(float(stats["input_i"]), float(stats["input_tp"]), float(stats["input_lra"]))


def process_loudness(audio, sample_rate, target=None, ceiling=-1.0):
    """Return (input metrics, output audio or None, output metrics or None).

    Mono is measured as mono (no dual-mono compensation). Only mono/stereo
    are accepted, avoiding ambiguous multichannel speaker layouts.
    """
    audio = np.asarray(audio, dtype=np.float32)
    if (audio.ndim not in (1, 2) or (audio.ndim == 2 and audio.shape[1] not in (1, 2))
            or not sample_rate or sample_rate <= 0 or len(audio) < sample_rate * 0.4):
        raise ValueError("La mesure nécessite au moins 400 ms d'audio mono ou stéréo.")
    if not np.isfinite(audio).all():
        raise ValueError("Le signal contient des valeurs audio invalides.")
    if target is not None and (not math.isfinite(target) or not -70 <= target <= -5):
        raise ValueError("La cible doit être comprise entre −70 et −5 LUFS.")
    if not math.isfinite(ceiling) or not -9 <= ceiling <= 0:
        raise ValueError("Le plafond doit être compris entre −9 et 0 dBTP.")
    desired = target if target is not None else -16
    base = f"loudnorm=I={desired}:TP={ceiling}:LRA=50:print_format=json"
    with tempfile.TemporaryDirectory(prefix="samplerod_lufs_") as folder:
        source = Path(folder) / "source.wav"
        dest = Path(folder) / "result.wav"
        sf.write(source, audio, sample_rate, subtype="FLOAT")
        stats = _run(source, sample_rate, base)
        before = _metrics(stats)
        if target is None:
            return before, None, None
        if not math.isfinite(before.integrated):
            raise ValueError("Signal silencieux ou trop faible pour atteindre une cible LUFS.")
        # loudnorm is used ONLY as a meter. Its dynamic fallback must never
        # process the output: preserve every transient with one shared gain.
        if not math.isfinite(before.true_peak):
            raise ValueError("Mesure de crêtes insuffisante pour régler le niveau.")
        gain_db = min(target - before.integrated, ceiling - before.true_peak - 0.02)
        output = (audio.astype(np.float64) * (10 ** (gain_db / 20))).astype(np.float32)
        sf.write(dest, output, sample_rate, subtype="FLOAT")
        # Re-measure actual output; any correction also remains a constant gain.
        after = _metrics(_run(dest, sample_rate, base))
        if after.true_peak > ceiling:
            output *= 10 ** ((ceiling - after.true_peak - 0.02) / 20)
            sf.write(dest, output, sample_rate, subtype="FLOAT")
            after = _metrics(_run(dest, sample_rate, base))
        return before, output, after
