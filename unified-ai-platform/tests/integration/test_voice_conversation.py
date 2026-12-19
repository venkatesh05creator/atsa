"""Integration tests connecting VoiceEngine with Coordinator orchestration."""

import struct

from brain.automation.approval import ApprovalManager
from brain.automation.executor import ActionExecutor
from brain.memory.store import MemoryEngine
from brain.orchestrator.coordinator import Coordinator, PlannedStep, TaskPlanner
from brain.policy.audit import AuditLogger
from brain.policy.engine import PolicyEngine
from brain.protocol.models import ActionRequest, ActionType, PermissionContext, RiskCategory
from tests.fixtures.protocol_fixtures import make_session
from voice.engine import VoiceEngine


class _VoiceStt:
    def transcribe(self, pcm_audio: bytes) -> str:
        return "Inspect active window"


class _VoiceTts:
    def __init__(self) -> None:
        self.spoken: list[str] = []

    def speak(self, text: str) -> None:
        self.spoken.append(text)

    def stop(self) -> None:
        pass


class _DryAdapter:
    def execute_action(self, action: ActionRequest) -> dict:
        return {"executed": False, "action": action.action_type.value}


def test_voice_confirmed_utterance_drives_verified_orchestration_and_tts() -> None:
    mem = MemoryEngine(":memory:")
    try:
        tts = _VoiceTts()
        voice = VoiceEngine(stt=_VoiceStt(), tts=tts, auto_submit=False)
        voice.set_microphone_permission(True)
        voice.start_listening()

        loud = struct.pack("<160h", *([2000] * 160))
        voice.feed_audio_frame(loud, now=50.0)
        pending = voice.finalize_utterance()
        assert pending is not None
        assert pending.auto_submitted is False

        # Explicit user confirmation submits transcript
        submitted = voice.submit_utterance(pending.utterance_id)

        executor = ActionExecutor(
            policy=PolicyEngine(),
            audit=AuditLogger(),
            approvals=ApprovalManager(),
        )
        coordinator = Coordinator(executor=executor, memory=mem)
        session = make_session()
        planner = TaskPlanner()

        step = PlannedStep(
            step_id="v1",
            action=planner.build_action(
                session=session,
                action_type=ActionType.GET_ACTIVE_WINDOW,
                permission_context=PermissionContext(
                    granted_scopes=["screen.read"],
                    screen_capture_authorized=True,
                    input_authorized=False,
                ),
                risk_category=RiskCategory.READ_ONLY,
            ),
        )
        res = coordinator.execute_plan(
            task_id="task-voice-1",
            user_request=submitted.text,
            steps=[step],
            session=session,
            adapter=_DryAdapter(),
            verifier=lambda a, r: "Verified active window",
        )
        assert res.completed is True

        voice.speak(res.summary, now=55.0)
        assert len(tts.spoken) == 1
        assert "Completed 1 verified step" in tts.spoken[0]
    finally:
        mem.close()
