"""Integration tests: fake client <-> loopback FastAPI WebSocket backend."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from brain.server.app import create_app
from brain.server.auth import SessionAuthManager
from tests.fixtures.protocol_fixtures import make_raw_action, make_raw_envelope


def test_ws_authenticated_dry_run_and_approval_flow() -> None:
    auth = SessionAuthManager(initial_token="test-secret-token-123")
    app = create_app(auth_manager=auth)
    client = TestClient(app)

    with client.websocket_connect("/ws") as ws:
        # 1. Authenticate
        ws.send_json(
            make_raw_envelope(
                "AUTH_HELLO",
                {
                    "token": "test-secret-token-123",
                    "platform": "TEST_FAKE",
                    "supported_actions": ["INSPECT_SCREEN", "CLICK_ELEMENT"],
                },
                session_id="unauthenticated",
            )
        )
        ack = ws.receive_json()
        assert ack["message_type"] == "AUTH_ACK"
        assert ack["payload"]["execution_mode"] == "dry_run"
        session_id = ack["session_id"]

        # 2. Propose low-risk read-only action -> simulated dry-run result
        read_action = make_raw_action(action_type="INSPECT_SCREEN", risk_category="READ_ONLY")
        ws.send_json(make_raw_envelope("ACTION_PROPOSE", read_action, session_id=session_id))
        res = ws.receive_json()
        assert res["message_type"] == "ACTION_RESULT"
        assert res["payload"]["executed"] is False
        assert res["payload"]["status"] == "SIMULATED_OK"

        # 3. Propose mandatory-approval action -> WAITING_FOR_APPROVAL -> ACTION_APPROVAL
        pay_action = make_raw_action(
            action_type="CLICK_ELEMENT",
            risk_category="HIGH_IMPACT",
            mandatory_approval_reason="PAYMENTS",
        )
        ws.send_json(make_raw_envelope("ACTION_PROPOSE", pay_action, session_id=session_id))
        wait_msg = ws.receive_json()
        assert wait_msg["message_type"] == "TASK_STATE_UPDATE"
        assert wait_msg["payload"]["state"] == "WAITING_FOR_APPROVAL"

        now = datetime.now(timezone.utc)
        digest_str = wait_msg["payload"]["reason"].removeprefix("approval_digest:")
        ws.send_json(
            make_raw_envelope(
                "ACTION_APPROVAL",
                {
                    "action_id": pay_action["action_id"],
                    "action_digest": digest_str,
                    "approved": True,
                    "approved_by": "user-test",
                    "approved_at": now.isoformat(),
                    "expires_at": (now + timedelta(minutes=2)).isoformat(),
                    "nonce": "ws-nonce-1",
                },
                session_id=session_id,
            )
        )
        approved_res = ws.receive_json()
        assert approved_res["message_type"] == "ACTION_RESULT"
        assert approved_res["payload"]["status"] == "APPROVED_SIMULATED_OK"

        # 4. Emergency stop
        ws.send_json(make_raw_envelope("EMERGENCY_STOP", {}, session_id=session_id))
        stop_msg = ws.receive_json()
        assert stop_msg["payload"]["state"] == "INTERRUPTED"
