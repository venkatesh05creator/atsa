"""Unit tests for Phase 4 ApprovalManager, RetryController, and ActionExecutor."""

from datetime import datetime, timedelta, timezone

import pytest

from brain.automation.approval import ApprovalManager
from brain.automation.executor import ActionExecutor
from brain.automation.retry import RetryController
from brain.policy.audit import AuditLogger
from brain.policy.engine import PolicyEngine
from brain.protocol.errors import ErrorCode, ProtocolError
from brain.protocol.models import ActionRequest
from brain.protocol.state_machine import TaskState
from tests.fixtures.protocol_fixtures import make_raw_action, make_session


class _StubAdapter:
    def __init__(self, fail_times: int = 0) -> None:
        self.calls = 0
        self.fail_times = fail_times

    def execute_action(self, action: ActionRequest) -> dict:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ProtocolError(ErrorCode.INTERNAL_ERROR, "Transient adapter error", retryable=True)
        return {"executed": False, "status": "DRY_RUN_OK"}


def test_retry_controller_never_retries_security_errors() -> None:
    rc = RetryController(max_attempts=3)
    assert rc.can_retry(1, ProtocolError(ErrorCode.INTERNAL_ERROR, "temp", retryable=True)) is True
    assert rc.can_retry(1, ProtocolError(ErrorCode.POLICY_DENIED, "denied", retryable=True)) is False
    assert rc.can_retry(1, ProtocolError(ErrorCode.APPROVAL_MISMATCH, "mismatch", retryable=True)) is False
    assert rc.can_retry(1, InterruptedError("stopped")) is False


def test_executor_retries_transient_error_and_verifies_evidence() -> None:
    executor = ActionExecutor(
        policy=PolicyEngine(),
        audit=AuditLogger(),
        approvals=ApprovalManager(),
        retry=RetryController(max_attempts=2),
    )
    session = make_session()
    action = ActionRequest.model_validate(make_raw_action())
    adapter = _StubAdapter(fail_times=1)

    report = executor.run_action(
        task_id="t-retry",
        action=action,
        session=session,
        adapter=adapter,
        verifier=lambda a, res: "Verified dry-run observation",
    )
    assert report.final_state == TaskState.COMPLETED
    assert report.attempts == 2
    assert report.verification_evidence == "Verified dry-run observation"


def test_executor_fails_when_verification_evidence_missing() -> None:
    executor = ActionExecutor(
        policy=PolicyEngine(),
        audit=AuditLogger(),
        approvals=ApprovalManager(),
    )
    session = make_session()
    action = ActionRequest.model_validate(make_raw_action())
    adapter = _StubAdapter()

    report = executor.run_action(
        task_id="t-no-ev",
        action=action,
        session=session,
        adapter=adapter,
        verifier=lambda a, res: None,
    )
    assert report.final_state == TaskState.FAILED


def test_executor_handles_verifier_exception_gracefully() -> None:
    executor = ActionExecutor(
        policy=PolicyEngine(),
        audit=AuditLogger(),
        approvals=ApprovalManager(),
    )
    session = make_session()
    action = ActionRequest.model_validate(make_raw_action())

    def _boom(a, res):
        raise RuntimeError("OCR crash")

    report = executor.run_action(
        task_id="t-boom",
        action=action,
        session=session,
        adapter=_StubAdapter(),
        verifier=_boom,
    )
    assert report.final_state == TaskState.FAILED
    assert "OCR crash" in report.adapter_result.get("verifier_error", "")


def test_approval_manager_expiry_and_denial() -> None:
    mgr = ApprovalManager(default_ttl_seconds=60)
    action = ActionRequest.model_validate(make_raw_action(action_type="CLICK_ELEMENT", risk_category="HIGH_IMPACT"))
    mgr.request_approval(action)

    with pytest.raises(ProtocolError) as exc:
        mgr.approve(action.action_id, now=datetime.now(timezone.utc) + timedelta(minutes=10))
    assert exc.value.error_code == ErrorCode.APPROVAL_EXPIRED
