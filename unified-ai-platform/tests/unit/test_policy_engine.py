"""Unit tests for deterministic PolicyEngine enforcement."""

from datetime import datetime, timedelta, timezone

import pytest

from brain.policy.engine import PolicyEngine
from brain.protocol.errors import ErrorCode, ProtocolError
from brain.protocol.models import ActionApproval, ActionRequest, ActionType, PolicyDecisionType, RiskCategory
from tests.fixtures.protocol_fixtures import make_raw_action, make_session


def test_read_only_action_allowed_when_authorized() -> None:
    engine = PolicyEngine()
    session = make_session()
    action = ActionRequest.model_validate(make_raw_action(action_type="INSPECT_SCREEN", risk_category="READ_ONLY"))

    decision = engine.evaluate(action, session)
    assert decision.decision == PolicyDecisionType.ALLOW
    assert decision.effective_risk_category == RiskCategory.READ_ONLY


def test_mandatory_approval_required_and_verified() -> None:
    engine = PolicyEngine()
    session = make_session()
    action = ActionRequest.model_validate(
        make_raw_action(
            action_type="CLICK_ELEMENT",
            risk_category="HIGH_IMPACT",
            mandatory_approval_reason="PAYMENTS",
        )
    )

    first = engine.evaluate(action, session)
    assert first.decision == PolicyDecisionType.REQUIRE_APPROVAL

    now = datetime.now(timezone.utc)
    approval = ActionApproval(
        action_id=action.action_id,
        action_digest=action.action_digest,
        approved=True,
        approved_by="user-local",
        approved_at=now,
        expires_at=now + timedelta(minutes=2),
        nonce="nonce-1",
    )
    second = engine.evaluate(action, session, approval=approval, now=now)
    assert second.decision == PolicyDecisionType.ALLOW

    # Replay with same nonce must fail
    with pytest.raises(ProtocolError) as exc:
        engine.evaluate(action, session, approval=approval, now=now)
    assert exc.value.error_code == ErrorCode.APPROVAL_MISMATCH


def test_expired_action_rejected() -> None:
    engine = PolicyEngine()
    session = make_session()
    action = ActionRequest.model_validate(make_raw_action(expired=True))

    with pytest.raises(ProtocolError) as exc:
        engine.evaluate(action, session)
    assert exc.value.error_code == ErrorCode.APPROVAL_EXPIRED


def test_unsupported_device_capability_rejected() -> None:
    engine = PolicyEngine()
    session = make_session(supported_actions=[ActionType.GET_ACTIVE_WINDOW])
    action = ActionRequest.model_validate(make_raw_action(action_type="CLICK_ELEMENT", risk_category="LOW_IMPACT"))

    with pytest.raises(ProtocolError) as exc:
        engine.evaluate(action, session)
    assert exc.value.error_code == ErrorCode.UNSUPPORTED_ACTION


def test_live_action_rejected_in_dry_run_session() -> None:
    engine = PolicyEngine()
    session = make_session()
    raw = make_raw_action(action_type="CLICK_ELEMENT", risk_category="LOW_IMPACT")
    raw["execution_mode"] = "live"
    from brain.protocol.digest import compute_action_digest

    raw["action_digest"] = compute_action_digest(raw)
    action = ActionRequest.model_validate(raw)

    decision = engine.evaluate(action, session)
    assert decision.decision == PolicyDecisionType.DENY
