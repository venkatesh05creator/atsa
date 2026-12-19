"""Unit tests for TaskStateMachine transitions and guards."""

import pytest

from brain.protocol.errors import ErrorCode, ProtocolError
from brain.protocol.state_machine import TaskState, TaskStateMachine


def _advance_to_policy(sm: TaskStateMachine) -> None:
    sm.transition(TaskState.RECEIVED)
    sm.transition(TaskState.UNDERSTANDING)
    sm.transition(TaskState.CONTEXT_COLLECTION)
    sm.transition(TaskState.PERCEPTION)
    sm.transition(TaskState.PLANNING)
    sm.transition(TaskState.POLICY_VALIDATION)


def test_full_valid_lifecycle_with_evidence() -> None:
    sm = TaskStateMachine("t-1", "s-1", "c-1")
    _advance_to_policy(sm)
    sm.transition(TaskState.WAITING_FOR_APPROVAL)
    sm.transition(TaskState.EXECUTING, policy_approved=True)
    sm.transition(TaskState.OBSERVING)
    sm.transition(TaskState.VERIFYING)
    sm.transition(TaskState.COMPLETED, verification_evidence="Window title changed to Saved")
    assert sm.state == TaskState.COMPLETED


def test_cannot_complete_without_verification_evidence() -> None:
    sm = TaskStateMachine("t-2", "s-1", "c-1")
    _advance_to_policy(sm)
    sm.transition(TaskState.EXECUTING, policy_approved=True)
    sm.transition(TaskState.OBSERVING)
    sm.transition(TaskState.VERIFYING)

    with pytest.raises(ProtocolError) as exc:
        sm.transition(TaskState.COMPLETED, verification_evidence="   ")
    assert exc.value.error_code == ErrorCode.INVALID_STATE_TRANSITION


def test_cannot_skip_policy_validation() -> None:
    sm = TaskStateMachine("t-3", "s-1", "c-1")
    sm.transition(TaskState.RECEIVED)

    with pytest.raises(ProtocolError) as exc:
        sm.transition(TaskState.EXECUTING, policy_approved=True)
    assert exc.value.error_code == ErrorCode.INVALID_STATE_TRANSITION


def test_interrupt_from_any_active_state() -> None:
    sm = TaskStateMachine("t-4", "s-1", "c-1")
    _advance_to_policy(sm)
    assert sm.interrupt("Emergency stop") == TaskState.INTERRUPTED
