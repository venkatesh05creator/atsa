"""Protocol validation against canonical JSON Schemas and strict Pydantic models."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any

import jsonschema  # pyrefly: ignore[untyped-import]
from jsonschema import Draft202012Validator, FormatChecker  # pyrefly: ignore[untyped-import]
from pydantic import ValidationError

from .errors import ErrorCode, ProtocolError
from .models import ActionRequest, MessageEnvelope, SUPPORTED_PROTOCOL_VERSION

SCHEMAS_DIR = Path(__file__).resolve().parents[5] / "packages" / "schemas"


def _build_format_checker() -> FormatChecker:
    checker = FormatChecker()

    @checker.checks("date-time")
    def _check_datetime(value: Any) -> bool:
        if not isinstance(value, str):
            return False
        s = value[:-1] + "+00:00" if value.endswith("Z") else value
        try:
            datetime.fromisoformat(s)
            return True
        except ValueError:
            return False

    return checker


def _load_schema(name: str) -> dict[str, Any]:
    path = SCHEMAS_DIR / name
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


class ProtocolValidator:
    """Validates envelopes and action requests against JSON Schema + Pydantic."""

    def __init__(self) -> None:
        self._envelope_schema = _load_schema("envelope.schema.json")
        self._action_schema = _load_schema("action.schema.json")
        self._envelope_validator = Draft202012Validator(
            self._envelope_schema, format_checker=_build_format_checker()
        )
        self._action_validator = Draft202012Validator(
            self._action_schema, format_checker=_build_format_checker()
        )

    def validate_envelope(self, raw: dict[str, Any]) -> MessageEnvelope:
        if not isinstance(raw, dict):
            raise ProtocolError(
                ErrorCode.INVALID_ENVELOPE,
                "Envelope must be a JSON object.",
            )

        corr = str(raw.get("correlation_id", "unknown"))
        version = raw.get("protocol_version")
        if version != SUPPORTED_PROTOCOL_VERSION:
            raise ProtocolError(
                ErrorCode.UNSUPPORTED_PROTOCOL_VERSION,
                f"Unsupported protocol_version: {version!r}. Expected {SUPPORTED_PROTOCOL_VERSION!r}.",
                correlation_id=corr,
            )

        errors = sorted(self._envelope_validator.iter_errors(raw), key=lambda e: e.path)
        if errors:
            first = errors[0]
            if first.validator == "additionalProperties":
                raise ProtocolError(
                    ErrorCode.UNKNOWN_SECURITY_FIELD,
                    f"Unknown field rejected in envelope: {first.message}",
                    correlation_id=corr,
                )
            raise ProtocolError(
                ErrorCode.INVALID_ENVELOPE,
                f"Envelope schema validation failed: {first.message}",
                correlation_id=corr,
            )

        try:
            return MessageEnvelope.model_validate(raw)
        except ValidationError as exc:
            raise ProtocolError(
                ErrorCode.INVALID_ENVELOPE,
                f"Envelope model validation failed: {exc.errors()[0]['msg']}",
                correlation_id=corr,
            ) from exc

    def validate_action(self, raw: dict[str, Any]) -> ActionRequest:
        if not isinstance(raw, dict):
            raise ProtocolError(
                ErrorCode.INVALID_ENVELOPE,
                "Action payload must be a JSON object.",
            )

        corr = str(raw.get("correlation_id", "unknown"))
        version = raw.get("protocol_version")
        if version != SUPPORTED_PROTOCOL_VERSION:
            raise ProtocolError(
                ErrorCode.UNSUPPORTED_PROTOCOL_VERSION,
                f"Unsupported action protocol_version: {version!r}.",
                correlation_id=corr,
            )

        errors = sorted(self._action_validator.iter_errors(raw), key=lambda e: e.path)
        if errors:
            first = errors[0]
            if first.validator == "additionalProperties":
                raise ProtocolError(
                    ErrorCode.UNKNOWN_SECURITY_FIELD,
                    f"Unknown field rejected in action: {first.message}",
                    correlation_id=corr,
                )
            if list(first.path) == ["action_type"]:
                raise ProtocolError(
                    ErrorCode.UNSUPPORTED_ACTION,
                    f"Unsupported action_type: {raw.get('action_type')!r}",
                    correlation_id=corr,
                )
            raise ProtocolError(
                ErrorCode.INVALID_ENVELOPE,
                f"Action schema validation failed: {first.message}",
                correlation_id=corr,
            )

        try:
            return ActionRequest.model_validate(raw)
        except ValidationError as exc:
            raise ProtocolError(
                ErrorCode.INVALID_ENVELOPE,
                f"Action model validation failed: {exc.errors()[0]['msg']}",
                correlation_id=corr,
            ) from exc
