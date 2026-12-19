# Architecture — Cross-Platform Computer-Use AI Platform

## Phase 1 System Boundaries

- **AI Orchestration (`services/brain`)**: Manages task lifecycle via `TaskStateMachine` and proposes structured `ActionRequest` objects. Never executes OS actions directly (`ARCH_001`, `ARCH_002`).
- **Policy Engine (`services/brain/src/brain/policy`)**: Deterministically classifies risk, checks device capabilities and permissions, verifies SHA-256 `action_digest` approvals, and fails closed (`ARCH_003`, `SEC_019`).
- **Canonical Protocol (`packages/schemas`)**: Draft 2020-12 JSON Schemas with `additionalProperties: false` and explicit `protocol_version = "1.0.0"` (`ARCH_005`, `ARCH_007`–`ARCH_009`).
- **Loopback Control Server (`services/brain/src/brain/server`)**: FastAPI HTTP/WebSocket control app intended to be served on `127.0.0.1` loopback only (`uvicorn ... --host 127.0.0.1`, `ARCH_011`) with CORS restricted to loopback origins; requires ephemeral CSPRNG Bearer / `AUTH_HELLO` authentication (`ARCH_010`) and defaults to `dry_run` execution mode.

## Task Execution State Machine

`IDLE -> RECEIVED -> UNDERSTANDING -> CONTEXT_COLLECTION -> PERCEPTION -> PLANNING -> POLICY_VALIDATION -> (WAITING_FOR_APPROVAL ->) EXECUTING -> OBSERVING -> VERIFYING -> COMPLETED`

- `VERIFYING -> COMPLETED` requires non-empty `verification_evidence`.
- `ANY_ACTIVE_STATE -> INTERRUPTED` on user interrupt or `EMERGENCY_STOP`.
