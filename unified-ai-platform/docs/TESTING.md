# Testing Strategy (Phase 1)

## Scope & Distinction
Phase 1 tests verify protocol schemas, state machine invariants, deterministic policy enforcement, audit log redaction, and authenticated loopback WebSocket communication using a **fake/test client** in `dry_run` mode. No real OS screen capture or input automation is executed in Phase 1.

## Test Suites
- `tests/unit/test_schemas.py`: Schema parity, valid/invalid envelopes, unknown field rejection, version checks.
- `tests/unit/test_state_machine.py`: Allowed/forbidden transitions, `VERIFYING -> COMPLETED` evidence guard, `EMERGENCY_STOP`.
- `tests/unit/test_policy_engine.py`: Risk classification, mandatory approvals, digest mismatch, expiry, replay prevention.
- `tests/integration/test_ws_protocol.py`: Authenticated WebSocket roundtrip, dry-run action, approval flow, emergency stop.
- `tests/security/test_security_controls.py`: Unauthenticated rejection, prompt-injection risk downgrade prevention, secret redaction.
