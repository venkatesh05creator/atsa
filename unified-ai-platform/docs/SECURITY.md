# Security Architecture & Threat Model (Phase 1)

## Controls Implemented in Phase 1

- **Unknown Security Field Rejection (`ARCH_009`)**: Enforced via `additionalProperties: false` in JSON Schemas and `extra="forbid"` in Pydantic models.
- **Protocol Version Pinning (`ARCH_007`, `ARCH_008`)**: Only `"1.0.0"` is accepted; mismatches fail with `UNSUPPORTED_PROTOCOL_VERSION`.
- **Authenticated Loopback Sessions (`ARCH_010`, `ARCH_011`, `SEC_013`)**: Constant-time `hmac.compare_digest` verification of ephemeral 256-bit CSPRNG token in `AUTH_HELLO`.
- **Prompt Injection Resistance (`SEC_011`)**: `PolicyEngine.classify_risk` ignores model-supplied risk downgrades on input actions and always enforces `MANDATORY_APPROVAL` when `mandatory_approval_reason` is set.
- **Exact Approval Binding (`SEC_020`)**: Single-use `ActionApproval` must match `action_id`, canonical SHA-256 `action_digest`, unexpired `expires_at`, and unconsumed `nonce`.
- **Audit Log Redaction (`SEC_016`, `SEC_018`)**: `AuditLogger` recursively redacts sensitive keys (`token`, `password`, `secret`, `api_key`, `otp`, etc.).
- **Fail-Closed Policy (`SEC_019`)** & **Dry-Run Default (`SEC_001`)**.
