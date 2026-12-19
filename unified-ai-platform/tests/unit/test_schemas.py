"""Unit tests for canonical JSON Schema and Pydantic protocol validation."""

import pytest

from brain.protocol.errors import ErrorCode, ProtocolError
from brain.protocol.validator import ProtocolValidator
from tests.fixtures.protocol_fixtures import make_raw_action, make_raw_envelope


def test_valid_envelope_and_action_pass() -> None:
    validator = ProtocolValidator()
    action_raw = make_raw_action()
    env_raw = make_raw_envelope("ACTION_PROPOSE", action_raw)

    env = validator.validate_envelope(env_raw)
    action = validator.validate_action(env.payload)
    assert action.action_id == action_raw["action_id"]


def test_unsupported_protocol_version_rejected() -> None:
    validator = ProtocolValidator()
    env_raw = make_raw_envelope("HEARTBEAT", {}, protocol_version="9.9.9")

    with pytest.raises(ProtocolError) as exc:
        validator.validate_envelope(env_raw)
    assert exc.value.error_code == ErrorCode.UNSUPPORTED_PROTOCOL_VERSION


def test_unknown_security_field_in_envelope_rejected() -> None:
    validator = ProtocolValidator()
    env_raw = make_raw_envelope("HEARTBEAT", {})
    env_raw["bypass_policy"] = True

    with pytest.raises(ProtocolError) as exc:
        validator.validate_envelope(env_raw)
    assert exc.value.error_code == ErrorCode.UNKNOWN_SECURITY_FIELD


def test_unknown_security_field_in_action_rejected() -> None:
    validator = ProtocolValidator()
    action_raw = make_raw_action()
    action_raw["skip_approval"] = True

    with pytest.raises(ProtocolError) as exc:
        validator.validate_action(action_raw)
    assert exc.value.error_code == ErrorCode.UNKNOWN_SECURITY_FIELD


def test_unsupported_action_type_rejected() -> None:
    validator = ProtocolValidator()
    action_raw = make_raw_action(action_type="FORMAT_HARD_DRIVE")

    with pytest.raises(ProtocolError) as exc:
        validator.validate_action(action_raw)
    assert exc.value.error_code == ErrorCode.UNSUPPORTED_ACTION
