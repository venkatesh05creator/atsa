"""VoiceEngine managing mic permission, echo suppression, dedup, and interruption."""

from __future__ import annotations

import hashlib
import time
import uuid
from typing import Optional

from .contracts import SttBackend, TranscriptEvent, TtsBackend, VoiceState
from .vad import EnergyVad


class VoiceEngine:
    """Lifecycle manager for voice input/output with privacy & safety invariants."""

    def __init__(
        self,
        *,
        stt: SttBackend,
        tts: TtsBackend,
        vad: Optional[EnergyVad] = None,
        auto_submit: bool = False,
        echo_cooldown_seconds: float = 0.35,
        dedup_window_seconds: float = 5.0,
    ) -> None:
        self._stt = stt
        self._tts = tts
        self._vad = vad or EnergyVad()
        self._auto_submit = auto_submit
        self._echo_cooldown = echo_cooldown_seconds
        self._dedup_window = dedup_window_seconds

        self.state = VoiceState.IDLE
        self._microphone_authorized = False
        self._tts_active = False
        self._last_tts_end_ts = 0.0
        self._audio_buffer = bytearray()
        self._pending_utterances: dict[str, TranscriptEvent] = {}
        self._recent_hashes: dict[str, float] = {}

    def set_microphone_permission(self, authorized: bool) -> None:
        self._microphone_authorized = authorized
        if not authorized:
            self._audio_buffer.clear()
            self._vad.reset()
            self.state = VoiceState.IDLE

    def start_listening(self) -> None:
        if not self._microphone_authorized:
            raise PermissionError("Microphone access denied: microphone_authorized is False (SEC_006).")
        self._audio_buffer.clear()
        self._vad.reset()
        self.state = VoiceState.LISTENING

    def feed_audio_frame(self, pcm_frame: bytes, *, now: Optional[float] = None) -> bool:
        """Process a PCM-16 frame. Drops frames during TTS or echo cooldown."""
        if not self._microphone_authorized:
            raise PermissionError("Microphone access denied: microphone_authorized is False (SEC_006).")

        current = now if now is not None else time.monotonic()
        # Echo suppression: never transcribe while TTS is speaking or within cooldown
        if self._tts_active or (current - self._last_tts_end_ts) < self._echo_cooldown:
            return False

        if self._vad.is_speech(pcm_frame):
            self._audio_buffer.extend(pcm_frame)
            return True
        return False

    def finalize_utterance(self, *, now: Optional[float] = None) -> Optional[TranscriptEvent]:
        """Transcribe buffered speech with TTL-bounded deduplication and anti-auto-submit gate."""
        if not self._audio_buffer:
            return None

        self.state = VoiceState.PROCESSING_STT
        audio_bytes = bytes(self._audio_buffer)
        self._audio_buffer.clear()  # Privacy: do not retain raw mic audio

        try:
            text = self._stt.transcribe(audio_bytes).strip()
        except Exception:
            self.state = VoiceState.IDLE
            raise
        if not text:
            self.state = VoiceState.IDLE
            return None

        current = now if now is not None else time.monotonic()
        self._recent_hashes = {
            h: ts for h, ts in self._recent_hashes.items() if (current - ts) < self._dedup_window
        }
        digest = hashlib.sha256(text.lower().encode("utf-8")).hexdigest()
        if digest in self._recent_hashes:
            self.state = VoiceState.IDLE
            return TranscriptEvent(
                utterance_id="dup",
                text=text,
                is_final=True,
                auto_submitted=False,
                duplicate_suppressed=True,
            )

        self._recent_hashes[digest] = current
        utt_id = f"utt-{uuid.uuid4().hex[:8]}"
        event = TranscriptEvent(
            utterance_id=utt_id,
            text=text,
            is_final=True,
            auto_submitted=self._auto_submit,
            duplicate_suppressed=False,
        )
        if not self._auto_submit:
            self._pending_utterances[utt_id] = event
            self.state = VoiceState.PENDING_CONFIRMATION
        else:
            self.state = VoiceState.IDLE
        return event

    def submit_utterance(self, utterance_id: str) -> TranscriptEvent:
        """Explicit user confirmation to submit a pending transcript."""
        event = self._pending_utterances.pop(utterance_id, None)
        if event is None:
            raise KeyError(f"No pending utterance for utterance_id={utterance_id}")
        digest = hashlib.sha256(event.text.lower().encode("utf-8")).hexdigest()
        self._recent_hashes.pop(digest, None)
        self.state = VoiceState.IDLE
        return event

    def speak(self, text: str, *, now: Optional[float] = None) -> None:
        self._tts_active = True
        self.state = VoiceState.SPEAKING_TTS
        try:
            self._tts.speak(text)
        finally:
            self._tts_active = False
            self._last_tts_end_ts = now if now is not None else time.monotonic()
            if self.state == VoiceState.SPEAKING_TTS:
                self.state = VoiceState.IDLE

    def interrupt(self, *, now: Optional[float] = None) -> None:
        """Immediately stop TTS, clear audio buffers, and enter INTERRUPTED."""
        try:
            self._tts.stop()
        finally:
            self._tts_active = False
            self._last_tts_end_ts = now if now is not None else time.monotonic()
            self._audio_buffer.clear()
            self._pending_utterances.clear()
            self._recent_hashes.clear()
            self._vad.reset()
            self.state = VoiceState.INTERRUPTED
