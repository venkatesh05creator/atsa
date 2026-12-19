# Release Hardening & Platform Verification Report

## Platform Readiness & Verification Matrix

| Platform | Implementation | Verified Local Evidence | Known Limitations |
| :--- | :--- | :--- | :--- |
| **WINDOWS_11** | `apps/windows` (Python 3.11 Win32/UIA) + `crates/protocol` (Rust) | **VERIFIED**: Real Win32 foreground window, real `mss` capture, real `comtypes` UIA, real Windows WinRT OCR, DPI scaling, emergency stop + modifier release (`pytest`). | Rust toolchain (`static.rust-lang.org`) blocked by host TLS `SEC_E_UNTRUSTED_ROOT`; `apps/windows` runs on Python 3.11 Win32/UIA. |
| **WEB** | `apps/web` (React + TypeScript + Tailwind CSS) | **VERIFIED**: `tsc -b && vite build` (`dist/` built in 987ms), `0` npm audit vulnerabilities, Bearer-authenticated `/api/*` integration tests (`pytest`). | Interactive browser DOM E2E not run in this environment. |
| **ANDROID** | `apps/android` (Kotlin + Jetpack + OkHttp) | Source & JVM unit tests authored (`ProtocolAndLifecycleTest.kt`). | Physical-device testing & Gradle build pending connected Android device / Gradle wrapper. |
| **MACOS** | `apps/macos` (Swift Package + ScreenCaptureKit/AX) | Source & `XCTest` suite authored (`AstaMacCoreTests.swift`). | Compilation & real-Mac testing pending macOS 13+ host. |
| **LINUX** | `apps/linux` (Rust X11/Wayland/AT-SPI crate) | Source & unit tests authored (`lib.rs`). | Compilation & X11/Wayland desktop testing pending Linux host. |

## Update Integrity Strategy
- Automated test `test_release_artifact_integrity_manifest` verifies deterministic SHA-256 manifest generation and tamper detection on a test bundle; production signed release packaging is a deployment-pipeline step.
- Secret scanning across `services/`, `apps/`, `packages/`, `storage/`, and `tests/` enforces zero hardcoded API keys or credentials.
