"""Deterministic policy engine (MODULE_08, ARCH_003, SEC_001-SEC_020)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from ..protocol.digest import compute_action_digest
from ..protocol.errors import ErrorCode, ProtocolError
from ..protocol.models import (
    ActionApproval,
    ActionRequest,
    ActionType,
    ApprovalStatus,
    ExecutionMode,
    PolicyDecision,
    PolicyDecisionType,
    RiskCategory,
    SessionInfo,
)

READ_ONLY_ACTIONS = frozenset({
    ActionType.INSPECT_SCREEN,
    ActionType.GET_ACTIVE_WINDOW,
    ActionType.READ_ACCESSIBILITY_TREE,
    ActionType.CAPTURE_SCREEN_REGION,
    ActionType.WAIT_FOR_STATE,
})

INPUT_ACTIONS = frozenset({
    ActionType.CLICK_ELEMENT,
    ActionType.CLICK_COORDINATE,
    ActionType.TYPE_TEXT,
    ActionType.SCROLL,
    ActionType.PRESS_KEY,
    ActionType.OPEN_APPLICATION,
    ActionType.SWITCH_WINDOW,
})


class PolicyEngine:
    """Deterministic evaluator for computer-use actions. Fails closed on any error."""

    def __init__(self) -> None:
        self._used_approval_nonces: set[str] = set()

    def classify_risk(self, action: ActionRequest) -> RiskCategory:
        """Compute effective risk category independently of untrusted hints (SEC_011)."""
        if action.mandatory_approval_reason is not None:
            return RiskCategory.MANDATORY_APPROVAL

        if action.risk_category == RiskCategory.FORBIDDEN:
            return RiskCategory.FORBIDDEN

        if action.action_type in READ_ONLY_ACTIONS:
            return RiskCategory.READ_ONLY

        if action.action_type in INPUT_ACTIONS:
            # Input actions cannot be downgraded to READ_ONLY by prompt injection
            if action.risk_category == RiskCategory.READ_ONLY:
                return RiskCategory.LOW_IMPACT
            return action.risk_category

        return RiskCategory.FORBIDDEN

    def evaluate(
        self,
        action: ActionRequest,
        session: SessionInfo,
        *,
        approval: Optional[ActionApproval] = None,
        now: Optional[datetime] = None,
    ) -> PolicyDecision:
        current_time = now or datetime.now(timezone.utc)

        if not session.authenticated:
            raise ProtocolError(
                ErrorCode.AUTH_REQUIRED,
                "Session is not authenticated.",
                correlation_id=action.correlation_id,
            )

        if action.action_type not in session.supported_actions:
            raise ProtocolError(
                ErrorCode.UNSUPPORTED_ACTION,
                f"Action {action.action_type.value} is not supported on {session.platform.value}.",
                correlation_id=action.correlation_id,
            )

        # Verify canonical digest integrity
        expected_digest = compute_action_digest(action.model_dump(mode="json"))
        if action.action_digest != expected_digest:
            raise ProtocolError(
                ErrorCode.APPROVAL_MISMATCH,
                "Action digest does not match canonical action payload.",
                correlation_id=action.correlation_id,
            )

        # Check action expiry
        action_expiry = action.expiry
        if action_expiry.tzinfo is None:
            action_expiry = action_expiry.replace(tzinfo=timezone.utc)
        if current_time >= action_expiry:
            raise ProtocolError(
                ErrorCode.APPROVAL_EXPIRED,
                "Action request has expired.",
                correlation_id=action.correlation_id,
            )

        # Check permissions
        if action.action_type in READ_ONLY_ACTIONS and not action.permission_context.screen_capture_authorized:
            return PolicyDecision(
                action_id=action.action_id,
                decision=PolicyDecisionType.DENY,
                effective_risk_category=RiskCategory.FORBIDDEN,
                reason="Screen capture permission is not authorized.",
                evaluated_at=current_time,
            )

        if action.action_type in INPUT_ACTIONS and not action.permission_context.input_authorized:
            return PolicyDecision(
                action_id=action.action_id,
                decision=PolicyDecisionType.DENY,
                effective_risk_category=RiskCategory.FORBIDDEN,
                reason="Input automation permission is not authorized.",
                evaluated_at=current_time,
            )

        effective_risk = self.classify_risk(action)
        if effective_risk == RiskCategory.FORBIDDEN:
            return PolicyDecision(
                action_id=action.action_id,
                decision=PolicyDecisionType.DENY,
                effective_risk_category=RiskCategory.FORBIDDEN,
                reason="Action is classified as FORBIDDEN.",
                evaluated_at=current_time,
            )

        requires_approval = effective_risk in (
            RiskCategory.HIGH_IMPACT,
            RiskCategory.MANDATORY_APPROVAL,
        )

        # In live mode, require approval for high-impact/mandatory actions
        if requires_approval:
            if approval is None:
                return PolicyDecision(
                    action_id=action.action_id,
                    decision=PolicyDecisionType.REQUIRE_APPROVAL,
                    effective_risk_category=effective_risk,
                    reason="Explicit user approval required for high-impact or mandatory-approval action.",
                    evaluated_at=current_time,
                    required_approval_digest=expected_digest,
                )

            self._verify_approval(action, approval, expected_digest, current_time)
            return PolicyDecision(
                action_id=action.action_id,
                decision=PolicyDecisionType.ALLOW,
                effective_risk_category=effective_risk,
                reason="Verified single-use user approval matches action digest.",
                evaluated_at=current_time,
                required_approval_digest=expected_digest,
            )

        if session.execution_mode == ExecutionMode.DRY_RUN and action.execution_mode == ExecutionMode.LIVE:
            return PolicyDecision(
                action_id=action.action_id,
                decision=PolicyDecisionType.DENY,
                effective_risk_category=RiskCategory.FORBIDDEN,
                reason="LIVE action rejected in a dry_run session.",
                evaluated_at=current_time,
            )

        # Dry-run or low-impact/read-only permitted actions
        if action.execution_mode == ExecutionMode.LIVE and action.approval_status == ApprovalStatus.DENIED:
            return PolicyDecision(
                action_id=action.action_id,
                decision=PolicyDecisionType.DENY,
                effective_risk_category=effective_risk,
                reason="Action was explicitly denied.",
                evaluated_at=current_time,
            )

        return PolicyDecision(
            action_id=action.action_id,
            decision=PolicyDecisionType.ALLOW,
            effective_risk_category=effective_risk,
            reason="Action permitted under current session policy.",
            evaluated_at=current_time,
        )

    def _verify_approval(
        self,
        action: ActionRequest,
        approval: ActionApproval,
        expected_digest: str,
        now: datetime,
    ) -> None:
        if not approval.approved:
            raise ProtocolError(
                ErrorCode.POLICY_DENIED,
                "Action approval was explicitly declined.",
                correlation_id=action.correlation_id,
            )
        if approval.action_id != action.action_id or approval.action_digest != expected_digest:
            raise ProtocolError(
                ErrorCode.APPROVAL_MISMATCH,
                "Approval does not match the exact action_id and action_digest (SEC_020).",
                correlation_id=action.correlation_id,
            )
        exp = approval.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if now >= exp:
            raise ProtocolError(
                ErrorCode.APPROVAL_EXPIRED,
                "Approval token has expired.",
                correlation_id=action.correlation_id,
            )
        if approval.nonce in self._used_approval_nonces:
            raise ProtocolError(
                ErrorCode.APPROVAL_MISMATCH,
                "Approval nonce has already been consumed (replay rejected).",
                correlation_id=action.correlation_id,
            )
        self._used_approval_nonces.add(approval.nonce)
