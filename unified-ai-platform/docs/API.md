# Protocol & API Reference (v1.0.0)

## Canonical Schemas (`packages/schemas/`)

- `envelope.schema.json`: Versioned WebSocket message envelope (`AUTH_HELLO`, `AUTH_ACK`, `TASK_SUBMIT`, `TASK_STATE_UPDATE`, `ACTION_PROPOSE`, `ACTION_APPROVAL`, `ACTION_RESULT`, `EMERGENCY_STOP`, `DEVICE_REGISTER`, `HEARTBEAT`, `ERROR`).
- `action.schema.json`: 14-field Computer-Use Action Contract + `execution_mode` + `action_digest` + optional `mandatory_approval_reason`.
- `task_state.schema.json`: Task state machine updates with `verification_evidence`.
- `policy.schema.json`: Deterministic policy decision (`ALLOW`, `REQUIRE_APPROVAL`, `DENY`).
- `error.schema.json`: Typed error payload (`ErrorCode` enum).
- `session.schema.json`: Session, platform, pairing state, and supported actions manifest.
