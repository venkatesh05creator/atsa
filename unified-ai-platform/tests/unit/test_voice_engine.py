"""Unit tests for Phase 6 VoiceEngine exit criteria."""

import struct

import pytest

from voice.contracts import VoiceState
from voice.engine import VoiceEngine
from voice.vad import EnergyVad, compute_pcm16_rms


def _loud_frame(amplitude: int = 2000, samples: int = 160) -> bytes:
    return struct.pack(f"<{samples}h", *([amplitude] * samples))


def _quiet_frame(samples: int = 160) -> bytes:
    return struct.pack(f"<{samples}h", *([0] * samples))


class _FakeStt:
    def __init__(self, text: str = "Inspect active window") -> None:
        self.text = text
        self.calls = 0

    def transcribe(self, pcm_audio: bytes) -> str:
        self.calls += 1
        return self.text


class _FakeTts:
    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.stopped_calls = 0

    def speak(self, text: str) -> None:
        self.spoken.append(text)

    def stop(self) -> None:
        self.stopped_calls += 1


def test_microphone_permission_required_fail_closed() -> None:
    engine = VoiceEngine(stt=_FakeStt(), tts=_FakeTts())
    with pytest.raises(PermissionError):
        engine.start_listening()


def test_no_duplicate_transcription_and_no_accidental_auto_submit() -> None:
    stt = _FakeStt("Open Notepad")
    engine = VoiceEngine(stt=stt, tts=_FakeTts(), vad=EnergyVad(threshold_rms=500.0))
    engine.set_microphone_permission(True)
    engine.start_listening()

    assert compute_pcm16_rms(_quiet_frame()) == 0.0
    assert engine.feed_audio_frame(_loud_frame(), now=10.0) is True
    first = engine.finalize_utterance(now=10.5)
    assert first is not None
    assert first.auto_submitted is False
    assert first.duplicate_suppressed is False
    assert engine.state == VoiceState.PENDING_CONFIRMATION

    # Duplicate utterance suppressed within TTL
    engine.start_listening()
    engine.feed_audio_frame(_loud_frame(), now=11.0)
    dup = engine.finalize_utterance(now=11.5)
    assert dup is not None
    assert dup.duplicate_suppressed is True

    # Same utterance accepted after TTL expires
    engine.start_listening()
    engine.feed_audio_frame(_loud_frame(), now=20.0)
    after_ttl = engine.finalize_utterance(now=20.5)
    assert after_ttl is not None
    assert after_ttl.duplicate_suppressed is False


def test_no_tts_self_triggering_during_cooldown_and_immediate_interrupt() -> None:
    tts = _FakeTts()
    engine = VoiceEngine(
        stt=_FakeStt("echo"),
        tts=tts,
        echo_cooldown_seconds=0.5,
    )
    engine.set_microphone_permission(True)
    engine.speak("Hello user", now=100.0)

    # Frame within cooldown window is dropped (no TTS self-triggering)
    assert engine.feed_audio_frame(_loud_frame(), now=100.2) is False
    # Frame after cooldown is accepted
    assert engine.feed_audio_frame(_loud_frame(), now=101.0) is True

    # Immediate user interruption stops TTS and clears state
    engine.interrupt(now=102.0)
    assert tts.stopped_calls == 1
    assert engine.state == VoiceState.INTERRUPTED
