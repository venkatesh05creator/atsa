"""Approval interface and single-use digest-bound approval queue (SEC_020)."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from ..protocol.errors import ErrorCode, ProtocolError
from ..protocol.models import ActionApproval, ActionRequest


@dataclass(frozen=True)
class PendingApprovalPrompt:
    action_id: str
    action_type: str
    target_application: Optional[str]
    target_window: Optional[str]
    target_element: Optional[str]
    risk_category: str
    action_digest: str
    expires_at: datetime


class ApprovalManager:
    """Tracks pending high-impact actions and issues single-use ActionApprovals."""

    def __init__(self, default_ttl_seconds: int = 120) -> None:
        self._default_ttl = default_ttl_seconds
        self._pending: dict[str, PendingApprovalPrompt] = {}

    def request_approval(self, action: ActionRequest, *, now: Optional[datetime] = None) -> PendingApprovalPrompt:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        exp = action.expiry if action.expiry.tzinfo else action.expiry.replace(tzinfo=timezone.utc)
        prompt = PendingApprovalPrompt(
            action_id=action.action_id,
            action_type=action.action_type.value,
            target_application=action.target_application,
            target_window=action.target_window,
            target_element=action.target_element,
            risk_category=action.risk_category.value,
            action_digest=action.action_digest,
            expires_at=min(exp, current + timedelta(seconds=self._default_ttl)),
        )
        self._pending[action.action_id] = prompt
        return prompt

    def get_pending(self, action_id: str) -> Optional[PendingApprovalPrompt]:
        return self._pending.get(action_id)

    def approve(
        self,
        action_id: str,
        *,
        approved_by: str = "local_user",
        now: Optional[datetime] = None,
    ) -> ActionApproval:
        prompt = self._pending.pop(action_id, None)
        if prompt is None:
            raise ProtocolError(
                ErrorCode.INVALID_ENVELOPE,
                f"No pending approval found for action_id={action_id}",
            )
        current = now or datetime.now(timezone.utc)
        if current >= prompt.expires_at:
            raise ProtocolError(
                ErrorCode.APPROVAL_EXPIRED,
                f"Pending approval for action_id={action_id} has expired.",
            )
        return ActionApproval(
            action_id=prompt.action_id,
            action_digest=prompt.action_digest,
            approved=True,
            approved_by=approved_by,
            approved_at=current,
            expires_at=prompt.expires_at,
            nonce=secrets.token_urlsafe(16),
        )

    def deny(
        self,
        action_id: str,
        *,
        denied_by: str = "local_user",
        now: Optional[datetime] = None,
    ) -> ActionApproval:
        prompt = self._pending.pop(action_id, None)
        if prompt is None:
            raise ProtocolError(
                ErrorCode.INVALID_ENVELOPE,
                f"No pending approval found for action_id={action_id}",
            )
        current = now or datetime.now(timezone.utc)
        return ActionApproval(
            action_id=prompt.action_id,
            action_digest=prompt.action_digest,
            approved=False,
            approved_by=denied_by,
            approved_at=current,
            expires_at=prompt.expires_at,
            nonce=secrets.token_urlsafe(16),
        )
