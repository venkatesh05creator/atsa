"""SQLite-backed MemoryEngine with explicit approval, correction, and deletion (SEC_017)."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

MIGRATION_PATH = Path(__file__).resolve().parents[5] / "storage" / "migrations" / "001_memory.sql"


@dataclass(frozen=True)
class MemoryRecord:
    memory_id: str
    scope: Literal["session", "long_term"]
    session_id: str
    category: str
    content: str
    approved_by_user: bool
    created_at: str
    updated_at: str


class MemoryEngine:
    """Manages ephemeral session memory and user-approved long-term memory."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._apply_migrations()

    def _apply_migrations(self) -> None:
        sql = MIGRATION_PATH.read_text(encoding="utf-8")
        self._conn.executescript(sql)
        self._conn.commit()

    def store(
        self,
        *,
        scope: Literal["session", "long_term"],
        session_id: str,
        category: str,
        content: str,
        approved_by_user: bool = False,
    ) -> MemoryRecord:
        if scope == "long_term" and not approved_by_user:
            raise PermissionError("Long-term memory requires explicit user approval (approved_by_user=True).")
        if not content.strip():
            raise ValueError("Memory content must not be empty.")

        now = datetime.now(timezone.utc).isoformat()
        mem_id = f"mem-{uuid.uuid4().hex[:10]}"
        self._conn.execute(
            """
            INSERT INTO memory_entries (
                memory_id, scope, session_id, category, content, approved_by_user, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (mem_id, scope, session_id, category, content, int(approved_by_user), now, now),
        )
        self._conn.commit()
        return MemoryRecord(
            memory_id=mem_id,
            scope=scope,
            session_id=session_id,
            category=category,
            content=content,
            approved_by_user=approved_by_user,
            created_at=now,
            updated_at=now,
        )

    def retrieve(
        self,
        *,
        session_id: Optional[str] = None,
        scope: Optional[Literal["session", "long_term"]] = None,
        query: Optional[str] = None,
    ) -> list[MemoryRecord]:
        clauses: list[str] = []
        params: list[str] = []
        if session_id is not None:
            clauses.append("session_id = ?")
            params.append(session_id)
        if scope is not None:
            clauses.append("scope = ?")
            params.append(scope)
        if query:
            clauses.append("LOWER(content) LIKE ?")
            params.append(f"%{query.lower()}%")

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM memory_entries {where} ORDER BY updated_at DESC",
            params,
        ).fetchall()
        return [
            MemoryRecord(
                memory_id=r["memory_id"],
                scope=r["scope"],
                session_id=r["session_id"],
                category=r["category"],
                content=r["content"],
                approved_by_user=bool(r["approved_by_user"]),
                created_at=r["created_at"],
                updated_at=r["updated_at"],
            )
            for r in rows
        ]

    def correct(self, memory_id: str, new_content: str) -> bool:
        if not new_content.strip():
            raise ValueError("Corrected memory content must not be empty.")
        now = datetime.now(timezone.utc).isoformat()
        cur = self._conn.execute(
            "UPDATE memory_entries SET content = ?, updated_at = ? WHERE memory_id = ?",
            (new_content, now, memory_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete(self, memory_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM memory_entries WHERE memory_id = ?", (memory_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def clear_session(self, session_id: str) -> int:
        cur = self._conn.execute(
            "DELETE FROM memory_entries WHERE scope = 'session' AND session_id = ?",
            (session_id,),
        )
        self._conn.commit()
        return cur.rowcount

    def close(self) -> None:
        self._conn.close()
