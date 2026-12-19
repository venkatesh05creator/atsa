"""Strict Pydantic v2 protocol models aligned with packages/schemas."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

SUPPORTED_PROTOCOL_VERSION = "1.0.0"


class StrictModel(BaseModel):
    """Base model rejecting unknown fields (ARCH_009)."""

    model_config = ConfigDict(extra="forbid", strict=False)


class MessageType(str, Enum):
    AUTH_HELLO = "AUTH_HELLO"
    AUTH_ACK = "AUTH_ACK"
    TASK_SUBMIT = "TASK_SUBMIT"
    TASK_STATE_UPDATE = "TASK_STATE_UPDATE"
    ACTION_PROPOSE = "ACTION_PROPOSE"
    ACTION_APPROVAL = "ACTION_APPROVAL"
    ACTION_RESULT = "ACTION_RESULT"
    EMERGENCY_STOP = "EMERGENCY_STOP"
    DEVICE_REGISTER = "DEVICE_REGISTER"
    HEARTBEAT = "HEARTBEAT"
    ERROR = "ERROR"


class ActionType(str, Enum):
    INSPECT_SCREEN = "INSPECT_SCREEN"
    GET_ACTIVE_WINDOW = "GET_ACTIVE_WINDOW"
    READ_ACCESSIBILITY_TREE = "READ_ACCESSIBILITY_TREE"
    CLICK_ELEMENT = "CLICK_ELEMENT"
    CLICK_COORDINATE = "CLICK_COORDINATE"
    TYPE_TEXT = "TYPE_TEXT"
    SCROLL = "SCROLL"
    PRESS_KEY = "PRESS_KEY"
    OPEN_APPLICATION = "OPEN_APPLICATION"
    SWITCH_WINDOW = "SWITCH_WINDOW"
    CAPTURE_SCREEN_REGION = "CAPTURE_SCREEN_REGION"
    WAIT_FOR_STATE = "WAIT_FOR_STATE"


class RiskCategory(str, Enum):
    READ_ONLY = "READ_ONLY"
    LOW_IMPACT = "LOW_IMPACT"
    HIGH_IMPACT = "HIGH_IMPACT"
    MANDATORY_APPROVAL = "MANDATORY_APPROVAL"
    FORBIDDEN = "FORBIDDEN"


class MandatoryApprovalReason(str, Enum):
    PAYMENTS = "PAYMENTS"
    PURCHASES = "PURCHASES"
    CREDENTIAL_SUBMISSION = "CREDENTIAL_SUBMISSION"
    OTP_SUBMISSION = "OTP_SUBMISSION"
    MESSAGE_SENDING = "MESSAGE_SENDING"
    EMAIL_SENDING = "EMAIL_SENDING"
    DESTRUCTIVE_FILE_OPERATIONS = "DESTRUCTIVE_FILE_OPERATIONS"
    SOFTWARE_INSTALLATION = "SOFTWARE_INSTALLATION"
    EXTERNAL_DATA_SHARING = "EXTERNAL_DATA_SHARING"
    SECURITY_PERMISSION_CHANGES = "SECURITY_PERMISSION_CHANGES"
    IRREVERSIBLE_ACTIONS = "IRREVERSIBLE_ACTIONS"


class ApprovalStatus(str, Enum):
    PENDING = "PENDING"
    NOT_REQUIRED = "NOT_REQUIRED"
    APPROVED = "APPROVED"
    DENIED = "DENIED"
    EXPIRED = "EXPIRED"


class ExecutionMode(str, Enum):
    DRY_RUN = "dry_run"
    LIVE = "live"


class PlatformType(str, Enum):
    WINDOWS_11 = "WINDOWS_11"
    ANDROID = "ANDROID"
    MACOS = "MACOS"
    LINUX = "LINUX"
    WEB = "WEB"
    TEST_FAKE = "TEST_FAKE"


class PairingState(str, Enum):
    UNPAIRED = "UNPAIRED"
    PAIRING_PENDING = "PAIRING_PENDING"
    PAIRED = "PAIRED"
    REVOKED = "REVOKED"


class PolicyDecisionType(str, Enum):
    ALLOW = "ALLOW"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    DENY = "DENY"


class PermissionContext(StrictModel):
    granted_scopes: list[str] = Field(default_factory=list)
    screen_capture_authorized: bool = False
    input_authorized: bool = False


class ActionRequest(StrictModel):
    action_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    device_id: str = Field(min_length=1)
    protocol_version: str = Field(min_length=1)
    action_type: ActionType
    target_application: Optional[str] = None
    target_window: Optional[str] = None
    target_element: Optional[str] = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    permission_context: PermissionContext
    risk_category: RiskCategory
    approval_status: ApprovalStatus
    expiry: datetime
    correlation_id: str = Field(min_length=1)
    execution_mode: ExecutionMode = ExecutionMode.DRY_RUN
    action_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    mandatory_approval_reason: Optional[MandatoryApprovalReason] = None


class ActionApproval(StrictModel):
    action_id: str = Field(min_length=1)
    action_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    approved: bool
    approved_by: str = Field(min_length=1)
    approved_at: datetime
    expires_at: datetime
    nonce: str = Field(min_length=1)


class PolicyDecision(StrictModel):
    action_id: str = Field(min_length=1)
    decision: PolicyDecisionType
    effective_risk_category: RiskCategory
    reason: str = Field(min_length=1)
    evaluated_at: datetime
    required_approval_digest: Optional[str] = None


class SessionInfo(StrictModel):
    session_id: str = Field(min_length=1)
    device_id: str = Field(min_length=1)
    platform: PlatformType
    pairing_state: PairingState
    execution_mode: ExecutionMode = ExecutionMode.DRY_RUN
    supported_actions: list[ActionType] = Field(default_factory=list)
    authenticated: bool = False


class MessageEnvelope(StrictModel):
    message_id: str = Field(min_length=1)
    protocol_version: str = Field(min_length=1)
    message_type: MessageType
    session_id: str = Field(min_length=1)
    device_id: str = Field(min_length=1)
    correlation_id: str = Field(min_length=1)
    timestamp: datetime
    payload: dict[str, Any]
