"""Deterministic task execution state machine (Specification Section 8)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from .errors import ErrorCode, ProtocolError


class TaskState(str, Enum):
    IDLE = "IDLE"
    RECEIVED = "RECEIVED"
    UNDERSTANDING = "UNDERSTANDING"
    CONTEXT_COLLECTION = "CONTEXT_COLLECTION"
    PERCEPTION = "PERCEPTION"
    PLANNING = "PLANNING"
    POLICY_VALIDATION = "POLICY_VALIDATION"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    EXECUTING = "EXECUTING"
    OBSERVING = "OBSERVING"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    INTERRUPTED = "INTERRUPTED"


TERMINAL_STATES = frozenset({
    TaskState.COMPLETED,
    TaskState.FAILED,
    TaskState.CANCELLED,
    TaskState.INTERRUPTED,
})

ALLOWED_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.IDLE: frozenset({TaskState.RECEIVED}),
    TaskState.RECEIVED: frozenset({TaskState.UNDERSTANDING, TaskState.INTERRUPTED, TaskState.FAILED}),
    TaskState.UNDERSTANDING: frozenset({TaskState.CONTEXT_COLLECTION, TaskState.INTERRUPTED, TaskState.FAILED}),
    TaskState.CONTEXT_COLLECTION: frozenset({TaskState.PERCEPTION, TaskState.INTERRUPTED, TaskState.FAILED}),
    TaskState.PERCEPTION: frozenset({TaskState.PLANNING, TaskState.INTERRUPTED, TaskState.FAILED}),
    TaskState.PLANNING: frozenset({TaskState.POLICY_VALIDATION, TaskState.INTERRUPTED, TaskState.FAILED}),
    TaskState.POLICY_VALIDATION: frozenset({
        TaskState.WAITING_FOR_APPROVAL,
        TaskState.EXECUTING,
        TaskState.INTERRUPTED,
        TaskState.FAILED,
    }),
    TaskState.WAITING_FOR_APPROVAL: frozenset({
        TaskState.EXECUTING,
        TaskState.CANCELLED,
        TaskState.INTERRUPTED,
        TaskState.FAILED,
    }),
    TaskState.EXECUTING: frozenset({TaskState.OBSERVING, TaskState.INTERRUPTED, TaskState.FAILED}),
    TaskState.OBSERVING: frozenset({TaskState.VERIFYING, TaskState.INTERRUPTED, TaskState.FAILED}),
    TaskState.VERIFYING: frozenset({
        TaskState.COMPLETED,
        TaskState.PLANNING,
        TaskState.INTERRUPTED,
        TaskState.FAILED,
    }),
    TaskState.COMPLETED: frozenset(),
    TaskState.FAILED: frozenset(),
    TaskState.CANCELLED: frozenset(),
    TaskState.INTERRUPTED: frozenset(),
}


class TaskStateMachine:
    """Enforces explicit task state transitions and verification evidence."""

    def __init__(self, task_id: str, session_id: str, correlation_id: str) -> None:
        self.task_id = task_id
        self.session_id = session_id
        self.correlation_id = correlation_id
        self.state = TaskState.IDLE
        self.previous_state: Optional[TaskState] = None
        self.updated_at = datetime.now(timezone.utc)
        self.verification_evidence: Optional[str] = None
        self.history: list[tuple[Optional[TaskState], TaskState, str]] = []

    def transition(
        self,
        target: TaskState,
        *,
        verification_evidence: Optional[str] = None,
        policy_approved: bool = False,
        reason: str = "",
    ) -> TaskState:
        allowed = ALLOWED_TRANSITIONS.get(self.state, frozenset())
        if target not in allowed:
            raise ProtocolError(
                ErrorCode.INVALID_STATE_TRANSITION,
                f"Transition from {self.state.value} to {target.value} is not permitted.",
                correlation_id=self.correlation_id,
            )

        if self.state == TaskState.POLICY_VALIDATION and target == TaskState.EXECUTING and not policy_approved:
            raise ProtocolError(
                ErrorCode.POLICY_DENIED,
                "Cannot enter EXECUTING from POLICY_VALIDATION without explicit policy approval.",
                correlation_id=self.correlation_id,
            )

        if self.state == TaskState.WAITING_FOR_APPROVAL and target == TaskState.EXECUTING and not policy_approved:
            raise ProtocolError(
                ErrorCode.APPROVAL_REQUIRED,
                "Cannot enter EXECUTING from WAITING_FOR_APPROVAL without verified user approval.",
                correlation_id=self.correlation_id,
            )

        if target == TaskState.COMPLETED:
            if not verification_evidence or not verification_evidence.strip():
                raise ProtocolError(
                    ErrorCode.INVALID_STATE_TRANSITION,
                    "Cannot mark task COMPLETED without non-empty verification_evidence.",
                    correlation_id=self.correlation_id,
                )
            self.verification_evidence = verification_evidence

        self.previous_state = self.state
        self.state = target
        self.updated_at = datetime.now(timezone.utc)
        self.history.append((self.previous_state, target, reason))
        return self.state

    def interrupt(self, reason: str = "User interrupted / emergency stop") -> TaskState:
        if self.state in TERMINAL_STATES or self.state == TaskState.IDLE:
            return self.state
        return self.transition(TaskState.INTERRUPTED, reason=reason)
