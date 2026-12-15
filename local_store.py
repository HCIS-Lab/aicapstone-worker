"""Persistence: tasks, eval settings and runs.

The school decides which tasks exist, how many episodes, how long each
episode lasts; it all lives in one SQLite file under WORKER_STATE_DIR
(survives container recreation via the state volume).

Effective settings for a run resolve as: run override > task override >
global settings > DEFAULT_SETTINGS.
"""
from __future__ import annotations

import ast
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from worker_agent.config import cfg

DEFAULT_SETTINGS: dict[str, Any] = {
    "eval_rounds": 50,
    "episode_length_s": 0,       # 0 = the task's own graded length
    "timeout_sec": 18000,      # 0 = no total-time limit
    "device": "cuda:0",
    "record_video": True,
    "action_horizon": None,    # None = from the checkpoint / per-policy default
    "daily_quota": 3,          # submissions per group per 24 h; 0 = unlimited
    # Submission windows, one per leaderboard. ISO UTC; None = no limit on that side.
    "public_start": None,      # groups may submit to the public board from here ...
    "public_end": None,        # ... until here (public cutoff)
    "private_start": None,     # private board opens here ...
    "private_end": None,       # ... and closes here
}

# Eval configs that ship in the repo (default_tasks/<name>.py). They are
# copied into the database once, on first boot; after that the admin
# edits, deletes or re-adds them in the UI.
DEFAULT_TASKS_DIR = Path(__file__).parent / "default_tasks"

# Gym ids an older worker seeded as tasks; first boot after the update
# swaps an unedited one for its default_tasks/ file.
_LEGACY_BUILTIN = {
    "cup_stacking": "HCIS-CupStacking-SingleArm-v0",
    "cutlery_arrangement": "HCIS-CutleryArrangement-SingleArm-v0",
    "toy_blocks_collection": "HCIS-ToyBlocksCollection-SingleArm-v0",
}


def default_tasks() -> list[dict]:
    """[{name, description, content}] from default_tasks/, sorted by name.
    The description is the first line of the file's docstring."""
    out = []
    for f in sorted(DEFAULT_TASKS_DIR.glob("*.py")):
        content = f.read_text(encoding="utf-8")
        doc = ast.get_docstring(ast.parse(content)) or ""
        out.append({"name": f.stem, "description": doc.split("\n", 1)[0].strip(),
                    "content": content})
    return out

# Per-task and per-run overrides of the global settings.
OVERRIDE_KEYS = ("eval_rounds", "episode_length_s")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    name        TEXT PRIMARY KEY,
    gym_id      TEXT,              -- built-in task, or NULL for a config file
    content     TEXT,              -- eval config .py source
    description TEXT,
    overrides   TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL,
    private_gym_id  TEXT,          -- scoring script of the private leaderboard
    private_content TEXT           -- (both NULL = task has no private board)
);
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    assigned_task TEXT,            -- NULL = may submit to any task
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER,         -- NULL = submitted by the admin
    owner         TEXT,            -- username at submit time (kept if the user is deleted)
    label         TEXT,
    board         TEXT NOT NULL DEFAULT 'public',   -- public / private leaderboard
    task_name     TEXT NOT NULL,
    status        TEXT NOT NULL,   -- UPLOADING / QUEUED / RUNNING / FINISHED / FAILED
    overrides     TEXT NOT NULL DEFAULT '{}',
    settings      TEXT,            -- effective settings snapshot at start
    zip_name      TEXT,
    zip_size      INTEGER,
    phase         TEXT,
    episode       INTEGER,
    episode_total INTEGER,
    success_rate  REAL,
    policy_type   TEXT,
    duration_sec  REAL,
    error_message TEXT,
    created_at    TEXT NOT NULL,
    started_at    TEXT,
    finished_at   TEXT
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class LocalStore:
    def __init__(self) -> None:
        cfg.state_dir.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(cfg.state_dir / "local.db", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)
            # Databases from before group accounts existed.
            cols = {r[1] for r in self._db.execute("PRAGMA table_info(runs)")}
            for col, typ in (("user_id", "INTEGER"), ("owner", "TEXT")):
                if col not in cols:
                    self._db.execute(f"ALTER TABLE runs ADD COLUMN {col} {typ}")
            for tbl, col, typ in (("runs", "board", "TEXT NOT NULL DEFAULT 'public'"),
                                  ("tasks", "private_gym_id", "TEXT"),
                                  ("tasks", "private_content", "TEXT")):
                have = {r[1] for r in self._db.execute(f"PRAGMA table_info({tbl})")}
                if col not in have:
                    self._db.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {typ}")
            # A run can't still be going after a restart; its Isaac Sim
            # process (or upload) died with the old container.
            self._db.execute(
                "UPDATE runs SET status='FAILED', error_message='worker restarted during run', "
                "phase=NULL, finished_at=? WHERE status IN ('RUNNING', 'UPLOADING')", (_now(),),
            )

    def _q(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def _x(self, sql: str, args: tuple = ()) -> int:
        with self._lock, self._db:
            return self._db.execute(sql, args).lastrowid

    # ── Meta (one-time markers) ──────────────────────────────────────
    def get_meta(self, key: str) -> Optional[str]:
        rows = self._q("SELECT value FROM meta WHERE key=?", (key,))
        return rows[0]["value"] if rows else None

    def set_meta(self, key: str, value: str) -> None:
        self._x("INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def seed_default_tasks(self) -> list[str]:
        """Add default_tasks/ that aren't in the database yet; replace an
        unedited legacy built-in row. Returns the names written."""
        written = []
        for t in default_tasks():
            cur = self.get_task(t["name"])
            legacy = (cur is not None and not cur["content"]
                      and cur["gym_id"] == _LEGACY_BUILTIN.get(t["name"])
                      and not cur["overrides"])
            if cur is None or legacy:
                self.put_task(t["name"], gym_id=None, content=t["content"],
                              description=t["description"], overrides={})
                written.append(t["name"])
        return written

    # ── Settings ─────────────────────────────────────────────────────
    def get_settings(self) -> dict:
        out = dict(DEFAULT_SETTINGS)
        legacy = {}
        for row in self._q("SELECT key, value FROM settings"):
            if row["key"] in out:
                out[row["key"]] = json.loads(row["value"])
            elif row["key"] in ("submit_start", "submit_end"):
                legacy[row["key"]] = json.loads(row["value"])
        # The old single submission window was the public one.
        for old, new in (("submit_start", "public_start"), ("submit_end", "public_end")):
            if out[new] is None and legacy.get(old):
                out[new] = legacy[old]
        return out

    def put_settings(self, values: dict) -> dict:
        with self._lock, self._db:
            for k, v in values.items():
                if k in DEFAULT_SETTINGS:
                    self._db.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (k, json.dumps(v)),
                    )
        return self.get_settings()

    # ── Tasks ────────────────────────────────────────────────────────
    @staticmethod
    def _task_out(row: dict, with_content: bool) -> dict:
        row["overrides"] = json.loads(row["overrides"] or "{}")
        row["kind"] = "builtin" if row["gym_id"] else "config"
        row["has_private"] = bool(row.get("private_gym_id") or row.get("private_content"))
        row["private_kind"] = ("builtin" if row.get("private_gym_id")
                               else "config" if row.get("private_content") else None)
        if not with_content:
            row.pop("content", None)
            row.pop("private_content", None)
        return row

    def list_tasks(self) -> list[dict]:
        return [self._task_out(r, False)
                for r in self._q("SELECT * FROM tasks ORDER BY name")]

    def get_task(self, name: str) -> Optional[dict]:
        rows = self._q("SELECT * FROM tasks WHERE name=?", (name,))
        return self._task_out(rows[0], True) if rows else None

    def put_task(self, name: str, *, gym_id: Optional[str], content: Optional[str],
                 description: Optional[str], overrides: dict) -> dict:
        self._x(
            "INSERT INTO tasks (name, gym_id, content, description, overrides, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET "
            "gym_id=excluded.gym_id, content=excluded.content, "
            "description=excluded.description, overrides=excluded.overrides, "
            "updated_at=excluded.updated_at",
            (name, gym_id, content, description, json.dumps(overrides), _now()),
        )
        return self.get_task(name)

    def put_private_script(self, name: str, *, gym_id: Optional[str],
                           content: Optional[str]) -> dict:
        """Set (or, with both None, remove) the private-board scoring script."""
        self._x("UPDATE tasks SET private_gym_id=?, private_content=?, updated_at=? WHERE name=?",
                (gym_id, content, _now(), name))
        return self.get_task(name)

    def delete_task(self, name: str) -> None:
        self._x("DELETE FROM tasks WHERE name=?", (name,))

    # ── Users (student groups; the admin is not stored here) ─────────
    _USER_COLS = "id, username, assigned_task, created_at"

    def list_users(self) -> list[dict]:
        return self._q(f"SELECT {self._USER_COLS} FROM users ORDER BY username")

    def get_user(self, uid: int) -> Optional[dict]:
        rows = self._q(f"SELECT {self._USER_COLS} FROM users WHERE id=?", (uid,))
        return rows[0] if rows else None

    def get_user_auth(self, username: str) -> Optional[dict]:
        rows = self._q("SELECT * FROM users WHERE username=?", (username,))
        return rows[0] if rows else None

    def create_user(self, username: str, password_hash: str,
                    assigned_task: Optional[str]) -> int:
        return self._x(
            "INSERT INTO users (username, password_hash, assigned_task, created_at) "
            "VALUES (?, ?, ?, ?)", (username, password_hash, assigned_task, _now()),
        )

    def update_user(self, uid: int, **fields) -> None:
        if fields:
            cols = ", ".join(f"{k}=?" for k in fields)
            self._x(f"UPDATE users SET {cols} WHERE id=?", (*fields.values(), uid))
        if "username" in fields:  # runs list the group by name
            self._x("UPDATE runs SET owner=? WHERE user_id=?", (fields["username"], uid))

    def delete_user(self, uid: int) -> None:
        self._x("DELETE FROM users WHERE id=?", (uid,))

    def submissions_since(self, uid: int, since_iso: str) -> int:
        return self._q("SELECT COUNT(*) AS n FROM runs WHERE user_id=? AND board='public' AND created_at>=?",
                       (uid, since_iso))[0]["n"]

    # ── Runs ─────────────────────────────────────────────────────────
    @staticmethod
    def _run_out(row: dict) -> dict:
        row["overrides"] = json.loads(row["overrides"] or "{}")
        row["settings"] = json.loads(row["settings"]) if row["settings"] else None
        return row

    def create_run(self, *, task_name: str, label: Optional[str], overrides: dict,
                   user_id: Optional[int] = None, owner: str = "admin",
                   board: str = "public") -> int:
        return self._x(
            "INSERT INTO runs (task_name, label, board, status, overrides, user_id, owner, created_at) "
            "VALUES (?, ?, ?, 'QUEUED', ?, ?, ?, ?)",
            (task_name, label, board, json.dumps(overrides), user_id, owner, _now()),
        )

    def private_used(self, uid: int) -> list[str]:
        """Tasks this group has already used its single private submission on.
        A FAILED run does not count (the admin can also delete a run to give the chance back)."""
        return [r["task_name"] for r in self._q(
            "SELECT DISTINCT task_name FROM runs WHERE user_id=? AND board='private' "
            "AND status != 'FAILED'", (uid,))]

    def list_runs(self, limit: int = 200, user_id: Optional[int] = None) -> list[dict]:
        if user_id is None:
            rows = self._q("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,))
        else:
            rows = self._q("SELECT * FROM runs WHERE user_id=? ORDER BY id DESC LIMIT ?",
                           (user_id, limit))
        return [self._run_out(r) for r in rows]

    def leaderboard(self, board: str = "public") -> list[dict]:
        """Per task: every group, ranked by its best FINISHED run (higher
        success rate first, shorter duration breaks ties). Groups without a
        finished run on the task are listed last."""
        users = self.list_users()
        runs = self._q(
            "SELECT id, user_id, task_name, status, success_rate, duration_sec, "
            "created_at, finished_at FROM runs WHERE user_id IS NOT NULL AND board=? "
            "ORDER BY id DESC", (board,))
        boards = []
        for task in self.list_tasks():
            name = task["name"]
            if board == "private" and not task["has_private"]:
                continue
            rows = []
            for u in users:
                if u["assigned_task"] not in (None, name):
                    continue
                mine = [r for r in runs if r["user_id"] == u["id"] and r["task_name"] == name]
                done = [r for r in mine if r["status"] == "FINISHED" and r["success_rate"] is not None]
                best = min(done, key=lambda r: (-r["success_rate"], r["duration_sec"] or 1e12),
                           default=None)
                active = next((r for r in mine if r["status"] in ("QUEUED", "RUNNING")), None)
                if best is None and u["assigned_task"] is None and not mine:
                    continue  # free-choice groups only show on tasks they tried
                rows.append({
                    "user": u["username"],
                    "user_id": u["id"],
                    "run_id": best["id"] if best else None,
                    "success_rate": best["success_rate"] if best else None,
                    "duration_sec": best["duration_sec"] if best else None,
                    "timestamp": (best["finished_at"] or best["created_at"]) if best else None,
                    "active_status": active["status"] if active else None,
                    "submissions": len(mine),
                })
            rows.sort(key=lambda e: (e["success_rate"] is None, -(e["success_rate"] or 0),
                                     e["duration_sec"] or 1e12, e["user"].lower()))
            for i, e in enumerate(rows):
                e["rank"] = i + 1
            boards.append({"task": name, "description": task["description"], "rows": rows})
        return boards

    def get_run(self, rid: int) -> Optional[dict]:
        rows = self._q("SELECT * FROM runs WHERE id=?", (rid,))
        return self._run_out(rows[0]) if rows else None

    def update_run(self, rid: int, **fields) -> None:
        if not fields:
            return
        for k in ("overrides", "settings"):
            if k in fields and not isinstance(fields[k], str):
                fields[k] = json.dumps(fields[k])
        cols = ", ".join(f"{k}=?" for k in fields)
        self._x(f"UPDATE runs SET {cols} WHERE id=?", (*fields.values(), rid))

    def private_hold_until(self) -> Optional[datetime]:
        """Private-board runs are only evaluated after the private submission period ends."""
        end = self.get_settings().get("private_end")
        if not end:
            return None
        try:
            d = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
        except ValueError:
            return None
        d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        return d if datetime.now(timezone.utc) <= d else None

    def claim_next_run(self) -> Optional[dict]:
        """Oldest runnable QUEUED run, flipped to RUNNING atomically.

        Public runs are evaluated in real time. Private runs from groups wait
        until the private submission period has ended (admin-submitted ones,
        user_id NULL, are not held, so the private setup can be tested)."""
        hold = self.private_hold_until() is not None
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT * FROM runs WHERE status='QUEUED' "
                + ("AND NOT (board='private' AND user_id IS NOT NULL) " if hold else "")
                + "ORDER BY id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            self._db.execute(
                "UPDATE runs SET status='RUNNING', started_at=?, phase='staging', "
                "episode=NULL, episode_total=NULL, success_rate=NULL, "
                "error_message=NULL, finished_at=NULL WHERE id=?",
                (_now(), row["id"]),
            )
        return self.get_run(row["id"])

    def delete_run(self, rid: int) -> None:
        self._x("DELETE FROM runs WHERE id=?", (rid,))

    def effective_settings(self, task: dict, run_overrides: dict) -> dict:
        s = self.get_settings()
        for src in (task.get("overrides") or {}, run_overrides or {}):
            for k in OVERRIDE_KEYS:
                if src.get(k) not in (None, ""):
                    s[k] = src[k]
        return s


store: Optional[LocalStore] = None


def get_store() -> LocalStore:
    global store
    if store is None:
        store = LocalStore()
    return store
