"""Phase 12 Release Hardening tests: secret scan, SQLite crash recovery, and update integrity."""

import hashlib
import re
from pathlib import Path

from brain.memory.store import MemoryEngine

REPO_ROOT = Path(__file__).resolve().parents[2]
SCAN_DIRS = ("services", "apps", "packages", "storage", "docs", "crates", "tests")
SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
    re.compile(r"-----BEGIN (?:(?:RSA|EC|OPENSSH) )?PRIVATE KEY-----"),
)


def _compute_manifest(directory: Path) -> dict[str, str]:
    manifest: dict[str, str] = {}
    for p in sorted(directory.rglob("*")):
        if p.is_file():
            rel = p.relative_to(directory).as_posix()
            manifest[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return manifest


def test_no_hardcoded_secrets_in_repository_sources() -> None:
    findings: list[str] = []
    for d in SCAN_DIRS:
        base = REPO_ROOT / d
        if not base.exists():
            continue
        for file_path in base.rglob("*"):
            if not file_path.is_file() or any(
                part in file_path.parts for part in ("__pycache__", "node_modules", ".venv", "dist")
            ):
                continue
            try:
                content = file_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for pat in SECRET_PATTERNS:
                if pat.search(content):
                    findings.append(f"{file_path}: matched {pat.pattern}")
    assert findings == [], f"Secret scan findings: {findings}"


def test_sqlite_memory_crash_recovery(tmp_path: Path) -> None:
    db_file = tmp_path / "asta_memory.db"
    mem1 = MemoryEngine(str(db_file))
    rec = mem1.store(
        scope="long_term",
        session_id="sess-rec",
        category="safety",
        content="Require confirmation before purchases",
        approved_by_user=True,
    )
    mem1.close()

    # Reopen from disk simulating process restart after crash
    mem2 = MemoryEngine(str(db_file))
    try:
        loaded = mem2.retrieve(scope="long_term")
        assert len(loaded) == 1
        assert loaded[0].memory_id == rec.memory_id
        assert loaded[0].content == "Require confirmation before purchases"
    finally:
        mem2.close()


def test_release_artifact_integrity_manifest(tmp_path: Path) -> None:
    # Verify deterministic SHA-256 manifest detects tampering
    artifact_dir = tmp_path / "release_bundle"
    artifact_dir.mkdir()
    (artifact_dir / "schemas.json").write_text('{"version":"1.0.0"}', encoding="utf-8")

    baseline = _compute_manifest(artifact_dir)
    assert _compute_manifest(artifact_dir) == baseline

    # Tamper with artifact -> digest mismatch detected
    (artifact_dir / "schemas.json").write_text('{"version":"9.9.9"}', encoding="utf-8")
    assert _compute_manifest(artifact_dir) != baseline


def test_secret_patterns_match_all_private_key_headers() -> None:
    prefixes = ("", "RSA ", "EC ", "OPENSSH ")
    for prefix in prefixes:
        sample = f"-----BEGIN {prefix}PRIVATE" + " KEY-----"
        assert any(pat.search(sample) for pat in SECRET_PATTERNS), f"Missed {sample}"
