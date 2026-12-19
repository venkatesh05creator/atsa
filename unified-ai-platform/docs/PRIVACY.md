# Privacy Policy & Data Handling

## Core Guarantees (Specification Section 11)
- **Authorized Capture Only**: In this revision, Windows (`apps/windows/capture.py`) fails closed unless explicit user capture authorization is granted; Android, macOS, and Linux client capture guards are implemented in `feat/native-clients` and pending target-host verification.
- **Zero Default Raw Media Retention**: Screen frames and microphone PCM buffers are processed in memory and cleared immediately after observation/transcription; raw video and audio are never persisted to disk by default.
- **Password & Secret Exclusion (`SEC_008`)**: Windows UIA (`CurrentIsPassword`), Android Accessibility (`isPassword`), macOS (`isSecureTextField`), and Linux AT-SPI (`is_password_text`) redact password controls as `[REDACTED_PASSWORD_FIELD]`.
- **User-Controlled Memory (`SEC_017`)**: `MemoryEngine` separates ephemeral `session` memory from `long_term` memory (which requires `approved_by_user=True`) and supports user-initiated retrieval, correction, and deletion.
- **Audit Log Redaction (`SEC_016`)**: `AuditLogger` recursively redacts sensitive keys (`token`, `password`, `secret`, `api_key`, `otp`, `authorization`, `cookie`, `credential`, `private_key`).
