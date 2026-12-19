"""Lightweight PCM-16 RMS Voice Activity Detector (no heavy model downloads)."""

from __future__ import annotations

import math
import struct


def compute_pcm16_rms(frame: bytes) -> float:
    """Compute RMS amplitude for little-endian 16-bit signed PCM audio."""
    sample_count = len(frame) // 2
    if sample_count == 0:
        return 0.0
    samples = struct.unpack(f"<{sample_count}h", frame[: sample_count * 2])
    sq_sum = sum(s * s for s in samples)
    return math.sqrt(sq_sum / sample_count)


class EnergyVad:
    """Frame-level energy VAD with speech hangover frames."""

    def __init__(self, *, threshold_rms: float = 500.0, hangover_frames: int = 3) -> None:
        self.threshold_rms = threshold_rms
        self.hangover_frames = hangover_frames
        self._hangover_remaining = 0

    def is_speech(self, frame: bytes) -> bool:
        rms = compute_pcm16_rms(frame)
        if rms >= self.threshold_rms:
            self._hangover_remaining = self.hangover_frames
            return True
        if self._hangover_remaining > 0:
            self._hangover_remaining -= 1
            return True
        return False

    def reset(self) -> None:
        self._hangover_remaining = 0
