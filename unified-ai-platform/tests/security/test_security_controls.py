"""Security tests covering SEC_011, SEC_013, SEC_016, SEC_020, ARCH_009."""

from fastapi.testclient import TestClient

from brain.policy.audit import AuditLogger
from brain.policy.engine import PolicyEngine
from brain.protocol.models import ActionRequest, RiskCategory
from brain.server.app import create_app
from brain.server.auth import SessionAuthManager
from tests.fixtures.protocol_fixtures import make_raw_action, make_raw_envelope, make_session


def test_unauthenticated_ws_message_rejected() -> None:
    auth = SessionAuthManager(initial_token="valid-token")
    app = create_app(auth_manager=auth)
    client = TestClient(app)

    with client.websocket_connect("/ws") as ws:
        ws.send_json(make_raw_envelope("HEARTBEAT", {}, session_id="unauthenticated"))
        resp = ws.receive_json()
        assert resp["message_type"] == "ERROR"
        assert resp["payload"]["error_code"] == "AUTH_REQUIRED"


def test_prompt_injection_cannot_downgrade_input_or_mandatory_risk() -> None:
    engine = PolicyEngine()
    session = make_session()

    # Attempt to label a CLICK_ELEMENT + PAYMENTS action as READ_ONLY
    injected = ActionRequest.model_validate(
        make_raw_action(
            action_type="CLICK_ELEMENT",
            risk_category="READ_ONLY",
            mandatory_approval_reason="PAYMENTS",
        )
    )
    assert engine.classify_risk(injected) == RiskCategory.MANDATORY_APPROVAL

    # Attempt to label CLICK_ELEMENT as READ_ONLY without mandatory reason
    injected_click = ActionRequest.model_validate(
        make_raw_action(action_type="CLICK_ELEMENT", risk_category="READ_ONLY")
    )
    assert engine.classify_risk(injected_click) == RiskCategory.LOW_IMPACT


def test_audit_logger_redacts_secrets() -> None:
    audit = AuditLogger()
    entry = audit.record(
        "auth_failed",
        {
            "device_id": "dev-1",
            "token": "super-secret-token",
            "nested": {"api_key": "sk-12345", "password": "hunter2", "safe": "ok"},
        },
    )
    assert entry["details"]["token"] == "[REDACTED]"
    assert entry["details"]["nested"]["api_key"] == "[REDACTED]"
    assert entry["details"]["nested"]["password"] == "[REDACTED]"
    assert entry["details"]["nested"]["safe"] == "ok"
