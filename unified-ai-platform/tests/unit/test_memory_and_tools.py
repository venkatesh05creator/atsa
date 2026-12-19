"""Unit tests for MemoryEngine (SQLite) and ToolRegistry permission checks."""

import pytest

from brain.memory.store import MemoryEngine
from research.registry import RegisteredTool, ToolRegistry, ToolScope


def test_memory_engine_approval_correction_and_deletion() -> None:
    mem = MemoryEngine(":memory:")
    try:
        with pytest.raises(PermissionError):
            mem.store(
                scope="long_term",
                session_id="s-1",
                category="pref",
                content="Unapproved write",
                approved_by_user=False,
            )

        rec = mem.store(
            scope="long_term",
            session_id="s-1",
            category="pref",
            content="Prefer dry_run mode",
            approved_by_user=True,
        )
        assert len(mem.retrieve(query="dry_run")) == 1
        assert mem.correct(rec.memory_id, "Always confirm payments") is True
        assert mem.retrieve(query="payments")[0].content == "Always confirm payments"
        assert mem.delete(rec.memory_id) is True
        assert mem.retrieve(scope="long_term") == []
    finally:
        mem.close()


def test_tool_registry_enforces_scopes_and_tags_untrusted_output() -> None:
    reg = ToolRegistry()
    reg.register(
        RegisteredTool(
            name="doc_summary",
            scope=ToolScope.DOCUMENT_PARSE,
            description="Parse document text",
            handler=lambda args: {"summary": f"len={len(args.get('text', ''))}"},
        )
    )

    with pytest.raises(PermissionError):
        reg.invoke("doc_summary", {"text": "hello"}, granted_scopes=["tool.read_only"])

    res = reg.invoke("doc_summary", {"text": "hello"}, granted_scopes=["tool.document_parse"])
    assert res.untrusted_input is True
    assert res.output["summary"] == "len=5"
