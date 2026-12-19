"""Contracts and state models for VoiceEngine (MODULE_05)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class VoiceState(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    PROCESSING_STT = "PROCESSING_STT"
    PENDING_CONFIRMATION = "PENDING_CONFIRMATION"
    SPEAKING_TTS = "SPEAKING_TTS"
    INTERRUPTED = "INTERRUPTED"


@dataclass(frozen=True)
class TranscriptEvent:
    utterance_id: str
    text: str
    is_final: bool
    auto_submitted: bool
    duplicate_suppressed: bool = False


class SttBackend(Protocol):
    def transcribe(self, pcm_audio: bytes) -> str: ...


class TtsBackend(Protocol):
    def speak(self, text: str) -> None: ...
    def stop(self) -> None: ...
