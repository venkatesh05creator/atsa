"""SQLite-backed storage for timers, alarms, and daily tasks (zero extra deps)."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class TimerRecord:
    timer_id: str
    label: str
    duration_seconds: int
    ends_at: str
    status: str  # "running" | "done" | "cancelled"
    created_at: str


@dataclass(frozen=True)
class AlarmRecord:
    alarm_id: str
    label: str
    time_hhmm: str  # 24-hour "HH:MM"
    recurrence: str  # "once" | "daily"
    enabled: bool
    created_at: str


@dataclass(frozen=True)
class TodoRecord:
    todo_id: str
    title: str
    priority: str  # "low" | "normal" | "high"
    completed: bool
    created_at: str


class TaskSkillsStore:
    """Thread-safe-friendly SQLite persistence for timers, alarms, and daily tasks."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS timers (
                timer_id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                duration_seconds INTEGER NOT NULL,
                ends_at TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS alarms (
                alarm_id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                time_hhmm TEXT NOT NULL,
                recurrence TEXT NOT NULL,
                enabled INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS todos (
                todo_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                priority TEXT NOT NULL,
                completed INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    # ---- Timers ----

    def create_timer(self, *, label: str, duration_seconds: int) -> TimerRecord:
        secs = max(1, min(int(duration_seconds), 86400))
        now = datetime.now(timezone.utc)
        ends = now + timedelta(seconds=secs)
        rec = TimerRecord(
            timer_id=f"tmr-{uuid.uuid4().hex[:8]}",
            label=(label or "Timer").strip()[:80],
            duration_seconds=secs,
            ends_at=ends.isoformat(),
            status="running",
            created_at=now.isoformat(),
        )
        self._conn.execute(
            "INSERT INTO timers (timer_id, label, duration_seconds, ends_at, status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (rec.timer_id, rec.label, rec.duration_seconds, rec.ends_at, rec.status, rec.created_at),
        )
        self._conn.commit()
        return rec

    def list_timers(self) -> list[TimerRecord]:
        now = datetime.now(timezone.utc)
        rows = self._conn.execute("SELECT * FROM timers ORDER BY created_at DESC").fetchall()
        out: list[TimerRecord] = []
        for r in rows:
            status = str(r["status"])
            if status == "running":
                try:
                    ends = datetime.fromisoformat(str(r["ends_at"]))
                    if ends.tzinfo is None:
                        ends = ends.replace(tzinfo=timezone.utc)
                    if now >= ends:
                        status = "done"
                        self._conn.execute(
                            "UPDATE timers SET status = 'done' WHERE timer_id = ?",
                            (str(r["timer_id"]),),
                        )
                        self._conn.commit()
                except ValueError:
                    pass
            out.append(
                TimerRecord(
                    timer_id=str(r["timer_id"]),
                    label=str(r["label"]),
                    duration_seconds=int(r["duration_seconds"]),
                    ends_at=str(r["ends_at"]),
                    status=status,
                    created_at=str(r["created_at"]),
                )
            )
        return out

    def delete_timer(self, timer_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM timers WHERE timer_id = ?", (timer_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def cancel_running_timers(self) -> int:
        cur = self._conn.execute("UPDATE timers SET status = 'cancelled' WHERE status = 'running'")
        self._conn.commit()
        return cur.rowcount

    # ---- Alarms ----

    def create_alarm(self, *, label: str, time_hhmm: str, recurrence: str = "once") -> AlarmRecord:
        rec_mode = "daily" if recurrence == "daily" else "once"
        now = datetime.now(timezone.utc)
        rec = AlarmRecord(
            alarm_id=f"alm-{uuid.uuid4().hex[:8]}",
            label=(label or "Alarm").strip()[:80],
            time_hhmm=time_hhmm,
            recurrence=rec_mode,
            enabled=True,
            created_at=now.isoformat(),
        )
        self._conn.execute(
            "INSERT INTO alarms (alarm_id, label, time_hhmm, recurrence, enabled, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (rec.alarm_id, rec.label, rec.time_hhmm, rec.recurrence, 1, rec.created_at),
        )
        self._conn.commit()
        return rec

    def list_alarms(self) -> list[AlarmRecord]:
        rows = self._conn.execute("SELECT * FROM alarms ORDER BY time_hhmm ASC").fetchall()
        return [
            AlarmRecord(
                alarm_id=str(r["alarm_id"]),
                label=str(r["label"]),
                time_hhmm=str(r["time_hhmm"]),
                recurrence=str(r["recurrence"]),
                enabled=bool(r["enabled"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    def toggle_alarm(self, alarm_id: str, enabled: bool) -> bool:
        cur = self._conn.execute(
            "UPDATE alarms SET enabled = ? WHERE alarm_id = ?",
            (1 if enabled else 0, alarm_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_alarm(self, alarm_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM alarms WHERE alarm_id = ?", (alarm_id,))
        self._conn.commit()
        return cur.rowcount > 0

    # ---- Daily Tasks / Todos ----

    def create_todo(self, *, title: str, priority: str = "normal") -> TodoRecord:
        prio = priority if priority in ("low", "normal", "high") else "normal"
        now = datetime.now(timezone.utc)
        rec = TodoRecord(
            todo_id=f"todo-{uuid.uuid4().hex[:8]}",
            title=title.strip()[:160],
            priority=prio,
            completed=False,
            created_at=now.isoformat(),
        )
        self._conn.execute(
            "INSERT INTO todos (todo_id, title, priority, completed, created_at) VALUES (?, ?, ?, ?, ?)",
            (rec.todo_id, rec.title, rec.priority, 0, rec.created_at),
        )
        self._conn.commit()
        return rec

    def list_todos(self) -> list[TodoRecord]:
        rows = self._conn.execute(
            "SELECT * FROM todos ORDER BY completed ASC, created_at DESC"
        ).fetchall()
        return [
            TodoRecord(
                todo_id=str(r["todo_id"]),
                title=str(r["title"]),
                priority=str(r["priority"]),
                completed=bool(r["completed"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    def set_todo_completed(self, todo_id: str, completed: bool) -> bool:
        cur = self._conn.execute(
            "UPDATE todos SET completed = ? WHERE todo_id = ?",
            (1 if completed else 0, todo_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def complete_todo_by_query(self, query: str) -> Optional[TodoRecord]:
        needle = query.strip().lower()
        if not needle:
            return None
        for t in self.list_todos():
            if not t.completed and needle in t.title.lower():
                self.set_todo_completed(t.todo_id, True)
                return TodoRecord(
                    todo_id=t.todo_id,
                    title=t.title,
                    priority=t.priority,
                    completed=True,
                    created_at=t.created_at,
                )
        return None

    def delete_todo(self, todo_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM todos WHERE todo_id = ?", (todo_id,))
        self._conn.commit()
        return cur.rowcount > 0
