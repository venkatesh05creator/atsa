"""SQLite-backed structured app recipe store for real experience-based learning."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class AppRecipe:
    recipe_id: str
    app_name: str
    goal_pattern: str
    steps: list[str]
    success_count: int
    failure_count: int
    last_error: str
    updated_at: str


class AppRecipeStore:
    """Stores verified UI action recipes with real success/failure tracking."""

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
            CREATE TABLE IF NOT EXISTS app_recipes (
                recipe_id TEXT PRIMARY KEY,
                app_name TEXT NOT NULL,
                goal_pattern TEXT NOT NULL,
                steps_json TEXT NOT NULL,
                success_count INTEGER NOT NULL DEFAULT 0,
                failure_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_app_recipes_key
                ON app_recipes (LOWER(app_name), LOWER(goal_pattern));
            """
        )
        self._conn.commit()

    def record_success(self, *, app_name: str, goal_pattern: str, steps: list[str]) -> AppRecipe:
        now = datetime.now(timezone.utc).isoformat()
        app_clean = (app_name or "general").strip()[:80]
        goal_clean = goal_pattern.strip()[:120]
        steps_json = json.dumps(steps[:12])
        existing = self._conn.execute(
            "SELECT * FROM app_recipes WHERE LOWER(app_name) = LOWER(?) AND LOWER(goal_pattern) = LOWER(?)",
            (app_clean, goal_clean),
        ).fetchone()
        if existing:
            self._conn.execute(
                """
                UPDATE app_recipes
                   SET steps_json = ?, success_count = success_count + 1, updated_at = ?
                 WHERE recipe_id = ?
                """,
                (steps_json, now, str(existing["recipe_id"])),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM app_recipes WHERE recipe_id = ?", (str(existing["recipe_id"]),)
            ).fetchone()
        else:
            rid = f"rcp-{uuid.uuid4().hex[:8]}"
            self._conn.execute(
                """
                INSERT INTO app_recipes
                    (recipe_id, app_name, goal_pattern, steps_json, success_count, failure_count, last_error, updated_at)
                VALUES (?, ?, ?, ?, 1, 0, '', ?)
                """,
                (rid, app_clean, goal_clean, steps_json, now),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM app_recipes WHERE recipe_id = ?", (rid,)).fetchone()
        return self._row_to_recipe(row)

    def record_failure(self, *, app_name: str, goal_pattern: str, error: str) -> AppRecipe:
        now = datetime.now(timezone.utc).isoformat()
        app_clean = (app_name or "general").strip()[:80]
        goal_clean = goal_pattern.strip()[:120]
        err_clean = error.strip()[:240]
        existing = self._conn.execute(
            "SELECT * FROM app_recipes WHERE LOWER(app_name) = LOWER(?) AND LOWER(goal_pattern) = LOWER(?)",
            (app_clean, goal_clean),
        ).fetchone()
        if existing:
            self._conn.execute(
                """
                UPDATE app_recipes
                   SET failure_count = failure_count + 1, last_error = ?, updated_at = ?
                 WHERE recipe_id = ?
                """,
                (err_clean, now, str(existing["recipe_id"])),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM app_recipes WHERE recipe_id = ?", (str(existing["recipe_id"]),)
            ).fetchone()
        else:
            rid = f"rcp-{uuid.uuid4().hex[:8]}"
            self._conn.execute(
                """
                INSERT INTO app_recipes
                    (recipe_id, app_name, goal_pattern, steps_json, success_count, failure_count, last_error, updated_at)
                VALUES (?, ?, ?, '[]', 0, 1, ?, ?)
                """,
                (rid, app_clean, goal_clean, err_clean, now),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM app_recipes WHERE recipe_id = ?", (rid,)).fetchone()
        return self._row_to_recipe(row)

    def list_recipes(self) -> list[AppRecipe]:
        rows = self._conn.execute(
            "SELECT * FROM app_recipes ORDER BY (success_count - failure_count) DESC, updated_at DESC"
        ).fetchall()
        return [self._row_to_recipe(r) for r in rows]

    def find_best_recipe(self, *, app_name: str, goal: str) -> Optional[AppRecipe]:
        goal_low = goal.strip().lower()
        app_low = app_name.strip().lower()
        candidates = [
            r
            for r in self.list_recipes()
            # Blacklist recipes that failed >=2 times with zero successes
            if not (r.success_count == 0 and r.failure_count >= 2)
            and r.success_count > r.failure_count
            and (
                (app_low and r.app_name.lower() == app_low)
                or any(tok in goal_low for tok in r.goal_pattern.lower().split() if len(tok) >= 4)
            )
        ]
        if not candidates:
            return None
        # Rank by Bayesian-smoothed success rate: (s + 1) / (s + f + 2)
        candidates.sort(
            key=lambda r: (r.success_count + 1) / (r.success_count + r.failure_count + 2),
            reverse=True,
        )
        return candidates[0]

    def delete_recipe(self, recipe_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM app_recipes WHERE recipe_id = ?", (recipe_id,))
        self._conn.commit()
        return cur.rowcount > 0

    @staticmethod
    def _row_to_recipe(row: sqlite3.Row) -> AppRecipe:
        try:
            steps = json.loads(str(row["steps_json"]))
            if not isinstance(steps, list):
                steps = []
        except json.JSONDecodeError:
            steps = []
        return AppRecipe(
            recipe_id=str(row["recipe_id"]),
            app_name=str(row["app_name"]),
            goal_pattern=str(row["goal_pattern"]),
            steps=[str(s) for s in steps],
            success_count=int(row["success_count"]),
            failure_count=int(row["failure_count"]),
            last_error=str(row["last_error"]),
            updated_at=str(row["updated_at"]),
        )
