"""Web UI + JSON API, served on the worker's own port.

Everything a school needs: define eval tasks (built-in
simulator tasks or their own eval config .py), set eval settings, upload
policy zips, watch the queue / live log, replay videos.

The UI is the Vue app in frontend/, built into ui/ by the Docker build
(`npm run build`); this module serves it with an SPA fallback so deep
links like /runs/12 load index.html.

Two roles share one login form, exchanged for an HttpOnly session cookie:
  * admin — username `admin`, password WORKER_ADMIN_PASSWORD (or generated
    on first boot into STATE_DIR/admin_password). Everything.
  * group — student accounts the admin creates. Submit to their assigned
    task within the daily quota, see their own runs (no log, video or
    settings) and the leaderboard.
"""
from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import hmac
import logging
import re
import secrets
import shutil
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import (
    APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile,
)
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from worker_agent import local_runner
from worker_agent.config import cfg
from worker_agent.local_store import (
    DEFAULT_SETTINGS, GROUP_SETTING_KEYS, OVERRIDE_KEYS, default_tasks, get_store,
)
from worker_agent.storage import episodes_path_for, submission_dir, video_path_for, zip_path_for

log = logging.getLogger("worker.ui")

_UI_DIR = Path(__file__).parent / "ui"
_COOKIE = "wa_session"
_SESSION_TTL = 7 * 24 * 3600
_MAX_ZIP = 6 * 1024 * 1024 * 1024
_MAX_TASK_SRC = 1024 * 1024
_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")
_GYM_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$")
_USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}$")
_ADMIN_USER = "admin"
# First boot: two groups per default task.
_DEFAULT_GROUPS_PER_TASK = 2
_SEED_MARK = "defaults_seeded"
_PBKDF2_ITERS = 200_000
# Required policy files, matched by name anywhere in the zip.
_REQUIRED_FILES = {"config.json", "model.safetensors"}
# Fields of a run a group may see. Logs, videos and the settings snapshot
# stay admin-only: the log can echo task internals.
_GROUP_RUN_FIELDS = (
    "id", "task_name", "status", "phase", "episode", "episode_total",
    "success_rate", "policy_type", "duration_sec", "error_message",
    "created_at", "started_at", "finished_at", "zip_name", "zip_size",
    "queue_position", "held_until", "owner", "board",
)


@dataclass(frozen=True)
class Principal:
    username: str
    user_id: Optional[int]  # None = admin

    @property
    def is_admin(self) -> bool:
        return self.user_id is None


_sessions: dict[str, tuple[float, Principal]] = {}


def _admin_password() -> str:
    if cfg.admin_password:
        return cfg.admin_password
    p = cfg.state_dir / "admin_password"
    if not p.is_file():
        p.write_text(secrets.token_urlsafe(12))
        p.chmod(0o600)
    return p.read_text().strip()


def announce_password() -> None:
    """Log where the login comes from so the operator can find it."""
    if cfg.admin_password:
        log.info("UI login: password from WORKER_ADMIN_PASSWORD")
    else:
        log.warning("UI login password (generated, stored in %s): %s",
                    cfg.state_dir / "admin_password", _admin_password())


def _initial_file() -> Path:
    return cfg.state_dir / "initial_groups.csv"


def _read_initial() -> list[dict]:
    try:
        text = _initial_file().read_text()
    except FileNotFoundError:
        return []
    return list(csv.DictReader(io.StringIO(text)))


def _write_initial(rows: list[dict]) -> None:
    f = _initial_file()
    if not rows:
        f.unlink(missing_ok=True)
        return
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["group", "password", "task"])
    w.writeheader()
    w.writerows(rows)
    f.write_text(buf.getvalue())
    f.chmod(0o600)


def _remember_initial(username: str, password: str, task: Optional[str]) -> None:
    """Keep a group's current password in initial_groups.csv (added or replaced), so the
    admin can still look it up on the Groups page after a reset."""
    rows = [r for r in _read_initial() if r["group"] != username]
    rows.append({"group": username, "password": password, "task": task or ""})
    _write_initial(rows)


def _forget_initial(username: str) -> None:
    """A group's generated password stops being shown once it changes."""
    rows = _read_initial()
    keep = [r for r in rows if r["group"] != username]
    if len(keep) != len(rows):
        _write_initial(keep)


def seed_defaults() -> None:
    """First boot only: load the repo's default tasks and create
    _DEFAULT_GROUPS_PER_TASK groups per task with generated passwords
    (kept in STATE_DIR/initial_groups.csv for the admin's Groups page).
    Later boots leave everything alone, so deletions stick."""
    store = get_store()
    if store.get_meta(_SEED_MARK):
        return
    added = store.seed_default_tasks()
    if added:
        log.info("default tasks loaded: %s", ", ".join(added))
    if not store.list_users():
        rows, n = [], 0
        for t in default_tasks():
            for _ in range(_DEFAULT_GROUPS_PER_TASK):
                n += 1
                name, pw = f"Group {n}", secrets.token_urlsafe(8)
                store.create_user(name, hash_password(pw), t["name"])
                rows.append({"group": name, "password": pw, "task": t["name"]})
        _write_initial(rows)
        log.warning("created %d default groups; passwords on the admin Groups page "
                    "and in %s", n, _initial_file())
    store.set_meta(_SEED_MARK, "1")


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, _PBKDF2_ITERS)
    return f"pbkdf2_sha256${_PBKDF2_ITERS}${salt.hex()}${dk.hex()}"


def _verify_password(pw: str, stored: str) -> bool:
    try:
        _, iters, salt, want = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(iters))
    except ValueError:
        return False
    return hmac.compare_digest(dk.hex(), want)


def _drop_sessions(user_id: int) -> None:
    for tok, (_, p) in list(_sessions.items()):
        if p.user_id == user_id:
            _sessions.pop(tok, None)


def current_user(request: Request) -> Principal:
    entry = _sessions.get(request.cookies.get(_COOKIE) or "")
    if not entry or entry[0] < time.time():
        raise HTTPException(status_code=401, detail="login required")
    return entry[1]


def require_admin(user: Principal = Depends(current_user)) -> Principal:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="admin only")
    return user


def _quota_window_start() -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")


def _parse_iso(v) -> Optional[datetime]:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _window(settings: Optional[dict] = None, board: str = "public") -> dict:
    """Submission window of one leaderboard: state is 'open', 'before' or 'after'."""
    s = settings or get_store().get_settings()
    sk, ek = f"{board}_start", f"{board}_end"
    start, end = _parse_iso(s.get(sk)), _parse_iso(s.get(ek))
    now = datetime.now(timezone.utc)
    state = "before" if start and now < start else "after" if end and now > end else "open"
    return {"start": s.get(sk) or None, "end": s.get(ek) or None, "state": state}


def _group_stats(user_id: int) -> dict:
    store = get_store()
    gs = store.group_settings(user_id)  # global settings + this group's overrides
    quota = int(gs.get("daily_quota") or 0)
    used = store.submissions_since(user_id, _quota_window_start())
    best, rank, total = None, None, 0
    u = store.get_user(user_id)
    for board in store.leaderboard():
        if u and u["assigned_task"] not in (None, board["task"]):
            continue
        for e in board["rows"]:
            if e["user_id"] == user_id and e["success_rate"] is not None and (
                    best is None or e["success_rate"] > best):
                best, rank, total = e["success_rate"], e["rank"], len(board["rows"])
    return {"daily_quota": quota, "submissions_today": used,
            "remaining": None if quota == 0 else max(0, quota - used),
            "best_score": best, "rank": rank, "total_groups": total,
            "window": _window(gs, "public"),
            "windows": {"public": _window(gs, "public"), "private": _window(gs, "private")},
            "private_quota": int(gs.get("private_quota") or 0),
            "private_used": store.private_used(user_id)}


def _check_name(name: str) -> str:
    if not _NAME_RE.match(name):
        raise HTTPException(status_code=400,
                            detail="task name: letters, digits, _ . - (max 64)")
    return name


def _clean_overrides(raw: Optional[dict]) -> dict:
    out = {}
    for k in OVERRIDE_KEYS:
        v = (raw or {}).get(k)
        if v in (None, ""):
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{k} must be a number")
        if v <= 0:
            raise HTTPException(status_code=400, detail=f"{k} must be > 0")
        out[k] = int(v) if k == "eval_rounds" else v
    return out


class LoginBody(BaseModel):
    username: str = _ADMIN_USER
    password: str


class UserBody(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    assigned_task: Optional[str] = None
    settings: Optional[dict] = None   # per-group overrides; empty value = use the global setting


def _clean_group_settings(raw: dict) -> dict:
    """Validate a group's overrides (see GROUP_SETTING_KEYS); empty values drop the override."""
    out = {}
    for k, v in (raw or {}).items():
        if k not in GROUP_SETTING_KEYS or v in (None, ""):
            continue
        if k.endswith(("_start", "_end")):
            d = _parse_iso(v)
            if d is None:
                raise HTTPException(status_code=400, detail=f"{k}: not a date/time")
            out[k] = d.astimezone(timezone.utc).isoformat(timespec="seconds")
            continue
        try:
            num = float(v)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{k} must be a number")
        if num < 0 or (num == 0 and k in ("eval_rounds", "episode_length_s")):
            raise HTTPException(status_code=400, detail=f"{k} out of range")
        out[k] = num if k == "episode_length_s" else int(num)
    return out


def _clean_script(gym_id: Optional[str], content: Optional[str]) -> tuple:
    """Validate a scoring script given as a gym id or .py source (exactly one)."""
    gym_id = (gym_id or "").strip() or None
    content = content if content and content.strip() else None
    if bool(gym_id) == bool(content):
        raise HTTPException(status_code=400,
                            detail="give either a built-in gym id or an eval config .py")
    if gym_id and not _GYM_RE.match(gym_id):
        raise HTTPException(status_code=400, detail="invalid gym id")
    if content:
        if len(content.encode()) > _MAX_TASK_SRC:
            raise HTTPException(status_code=413, detail="config larger than 1 MB")
        try:
            ast.parse(content)
        except SyntaxError as exc:
            raise HTTPException(status_code=400,
                                detail=f"Python syntax error line {exc.lineno}: {exc.msg}")
    return gym_id, content


class ScriptBody(BaseModel):
    gym_id: Optional[str] = None
    content: Optional[str] = None


class TaskBody(BaseModel):
    gym_id: Optional[str] = None
    content: Optional[str] = None
    description: Optional[str] = None
    overrides: Optional[dict] = None


def _with_file_flags(runs: list[dict]) -> list[dict]:
    """Add has_video / has_zip and, for QUEUED runs, the queue position
    (the run loop claims the lowest id first)."""
    store = get_store()
    held = lambda r: bool(r["board"] == "private" and r["user_id"] is not None
                          and store.private_hold_until(r["user_id"]))
    queued = sorted(r["id"] for r in store.list_runs()
                    if r["status"] == "QUEUED" and not held(r))
    for run in runs:
        run["has_video"] = video_path_for(run["id"]).is_file()
        run["has_zip"] = zip_path_for(run["id"]).is_file()
        hold = store.private_hold_until(run["user_id"]) if (
            run["status"] == "QUEUED" and held(run)) else None
        run["held_until"] = hold.isoformat(timespec="seconds") if hold else None
        run["queue_position"] = (queued.index(run["id"])+1
                                 if run["status"] == "QUEUED" and not hold else None)
    return runs


def mount_ui(app) -> None:
    """Serve the built Vue app. Call after all API routes are registered:
    the catch-all returns index.html for any other GET."""
    index = _UI_DIR / "index.html"
    if (_UI_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=_UI_DIR / "assets"), name="ui-assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="not found")
        f = (_UI_DIR / path).resolve()
        if path and f.is_file() and f.is_relative_to(_UI_DIR.resolve()):
            return FileResponse(f)
        if not index.is_file():
            return PlainTextResponse(
                "UI not built: run `npm ci && npm run build` in frontend/ "
                "and copy dist/ to ui/ (the Docker build does this).", status_code=503)
        return FileResponse(index, media_type="text/html",
                            headers={"Cache-Control": "no-cache"})


def _group_view(run: dict) -> dict:
    return {k: run.get(k) for k in _GROUP_RUN_FIELDS}


def build_router() -> APIRouter:
    r = APIRouter()
    auth = [Depends(require_admin)]

    # ── Session ──────────────────────────────────────────────────────
    @r.post("/api/login")
    def login(body: LoginBody, response: Response):
        name = body.username.strip()
        principal = None
        if name.lower() == _ADMIN_USER:
            if hmac.compare_digest(body.password.encode(), _admin_password().encode()):
                principal = Principal(_ADMIN_USER, None)
        else:
            u = get_store().get_user_auth(name)
            if u and _verify_password(body.password, u["password_hash"]):
                principal = Principal(u["username"], u["id"])
        if principal is None:
            time.sleep(1)  # slow down guessing
            raise HTTPException(status_code=401, detail="wrong name or password")
        tok = secrets.token_urlsafe(32)
        _sessions[tok] = (time.time() + _SESSION_TTL, principal)
        response.set_cookie(_COOKIE, tok, max_age=_SESSION_TTL,
                            httponly=True, samesite="strict")
        return {"ok": True, "username": principal.username, "is_admin": principal.is_admin}

    @r.post("/api/logout")
    def logout(request: Request, response: Response):
        _sessions.pop(request.cookies.get(_COOKIE, ""), None)
        response.delete_cookie(_COOKIE)
        return {"ok": True}

    @r.get("/api/me")
    def me(user: Principal = Depends(current_user)):
        out = {"username": user.username, "is_admin": user.is_admin,
               "worker_name": cfg.worker_name, "eval_mode": cfg.eval_mode}
        if user.is_admin:
            out["gpu_id"] = cfg.gpu_id
        else:
            u = get_store().get_user(user.user_id)
            if u is None:  # deleted while logged in
                raise HTTPException(status_code=401, detail="account removed")
            out["assigned_task"] = u["assigned_task"]
        return out

    @r.get("/api/me/stats")
    def my_stats(user: Principal = Depends(current_user)):
        if user.is_admin:
            raise HTTPException(status_code=404, detail="admins have no group stats")
        return _group_stats(user.user_id)

    @r.get("/api/leaderboard")
    def leaderboard(board: str = "public", user: Principal = Depends(current_user)):
        if board not in ("public", "private"):
            raise HTTPException(status_code=400, detail="board: public or private")
        boards = get_store().leaderboard(board)
        for b in boards:
            for e in b["rows"]:
                # Groups open only their own runs.
                e["mine"] = e["user_id"] == user.user_id
                if not (user.is_admin or e["mine"]):
                    e["run_id"] = None
                e.pop("user_id")
        return boards

    # ── Groups (student accounts) ────────────────────────────────────
    def _task_or_none(name: Optional[str]) -> Optional[str]:
        name = (name or "").strip() or None
        if name and get_store().get_task(name) is None:
            raise HTTPException(status_code=400, detail=f"unknown task '{name}'")
        return name

    def _check_password(pw: str) -> str:
        if len(pw) < 6:
            raise HTTPException(status_code=400, detail="password: at least 6 characters")
        return pw

    @r.get("/api/users", dependencies=auth)
    def list_users():
        store = get_store()
        since = _quota_window_start()
        runs = store.list_runs(limit=100000)
        out = []
        for u in store.list_users():
            mine = [x for x in runs if x["user_id"] == u["id"]]
            scores = [x["success_rate"] for x in mine
                      if x["status"] == "FINISHED" and x["success_rate"] is not None]
            out.append({**u, "submissions": len(mine),
                        "submissions_today": store.submissions_since(u["id"], since),
                        "best_score": max(scores, default=None),
                        "last_submission": mine[0]["created_at"] if mine else None})
        return out

    def _check_group_name(raw: Optional[str]) -> str:
        name = (raw or "").strip()
        if not _USER_RE.match(name) or name.lower() == _ADMIN_USER:
            raise HTTPException(status_code=400,
                                detail="group name: letters, digits, space _ . - (max 40), not 'admin'")
        return name

    @r.post("/api/users", dependencies=auth)
    def create_user(body: UserBody):
        name = _check_group_name(body.username)
        store = get_store()
        if store.get_user_auth(name):
            raise HTTPException(status_code=409, detail=f"'{name}' already exists")
        pw = _check_password(body.password) if body.password else secrets.token_urlsafe(8)
        uid = store.create_user(name, hash_password(pw), _task_or_none(body.assigned_task))
        # The only time the password is returned; it is stored hashed.
        return {**store.get_user(uid), "password": pw}

    @r.put("/api/users/{uid}", dependencies=auth)
    def update_user(uid: int, body: UserBody):
        store = get_store()
        user = store.get_user(uid)
        if user is None:
            raise HTTPException(status_code=404, detail="no such group")
        fields = {}
        if body.username is not None and body.username.strip() != user["username"]:
            name = _check_group_name(body.username)
            other = store.get_user_auth(name)
            if other and other["id"] != uid:
                raise HTTPException(status_code=409, detail=f"'{name}' already exists")
            fields["username"] = name
            rows = _read_initial()
            for row in rows:
                if row["group"] == user["username"]:
                    row["group"] = name
            _write_initial(rows)
            _drop_sessions(uid)  # sessions carry the old name
        if "assigned_task" in body.model_fields_set:
            fields["assigned_task"] = _task_or_none(body.assigned_task)
        if "settings" in body.model_fields_set:
            gs = _clean_group_settings(body.settings or {})
            merged = {**store.get_settings(), **gs}
            for board in ("public", "private"):
                a, b = _parse_iso(merged.get(f"{board}_start")), _parse_iso(merged.get(f"{board}_end"))
                if a and b and b <= a:
                    raise HTTPException(status_code=400,
                                        detail=f"{board} period: end must be after the start")
            fields["settings"] = json.dumps(gs)
        if body.password:
            fields["password_hash"] = hash_password(_check_password(body.password))
            _remember_initial(fields.get("username", user["username"]), body.password,
                              fields.get("assigned_task", user["assigned_task"]))
            _drop_sessions(uid)
        store.update_user(uid, **fields)
        return store.get_user(uid)

    @r.delete("/api/users/{uid}", dependencies=auth)
    def delete_user(uid: int):
        # Their runs stay (with the owner name) for the record.
        store = get_store()
        user = store.get_user(uid)
        store.delete_user(uid)
        if user:
            _forget_initial(user["username"])
        _drop_sessions(uid)
        return {"ok": True}

    @r.get("/api/initial-credentials", dependencies=auth)
    def initial_credentials():
        """Generated passwords of the first-boot groups that still use them."""
        return _read_initial()

    @r.delete("/api/initial-credentials", dependencies=auth)
    def hide_initial_credentials():
        _write_initial([])
        return {"ok": True}

    # ── Settings ─────────────────────────────────────────────────────
    @r.get("/api/settings", dependencies=auth)
    def get_settings():
        return get_store().get_settings()

    @r.get("/api/settings/defaults", dependencies=auth)
    def get_default_settings():
        return DEFAULT_SETTINGS

    @r.put("/api/settings", dependencies=auth)
    def put_settings(body: dict):
        clean = {}
        for k, v in body.items():
            if k not in DEFAULT_SETTINGS:
                continue
            if k == "record_video":
                clean[k] = bool(v)
            elif k == "device":
                if not re.match(r"^(cpu|cuda(:\d+)?)$", str(v)):
                    raise HTTPException(status_code=400, detail="device: cpu, cuda or cuda:N")
                clean[k] = str(v)
            elif k == "action_horizon" and v in (None, ""):
                clean[k] = None
            elif k in ("public_start", "public_end", "private_start", "private_end"):
                if v in (None, ""):
                    clean[k] = None
                else:
                    d = _parse_iso(v)
                    if d is None:
                        raise HTTPException(status_code=400, detail=f"{k}: not a date/time")
                    clean[k] = d.astimezone(timezone.utc).isoformat(timespec="seconds")
            else:
                try:
                    num = float(v)
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail=f"{k} must be a number")
                if num < 0 or (num == 0 and k not in ("timeout_sec", "daily_quota", "episode_length_s")):
                    raise HTTPException(status_code=400, detail=f"{k} out of range")
                clean[k] = num if k == "episode_length_s" else int(num)
        merged = {**get_store().get_settings(), **clean}
        for board in ("public", "private"):
            a, b = _parse_iso(merged.get(f"{board}_start")), _parse_iso(merged.get(f"{board}_end"))
            if a and b and b <= a:
                raise HTTPException(status_code=400,
                                    detail=f"{board} leaderboard: end must be after the start")
        return get_store().put_settings(clean)

    # ── Tasks ────────────────────────────────────────────────────────
    @r.get("/api/tasks")
    def list_tasks(user: Principal = Depends(current_user)):
        tasks = get_store().list_tasks()
        if not user.is_admin:
            tasks = [{k: t[k] for k in ("name", "description", "kind", "has_private")} for t in tasks]
        return tasks

    @r.get("/api/default-tasks", dependencies=auth)
    def list_default_tasks():
        """The repo's default_tasks/ files, to restore or re-add one."""
        return default_tasks()

    @r.get("/api/tasks/{name}", dependencies=auth)
    def get_task(name: str):
        t = get_store().get_task(name)
        if t is None:
            raise HTTPException(status_code=404, detail="no such task")
        return t

    @r.put("/api/tasks/{name}", dependencies=auth)
    def put_task(name: str, body: TaskBody):
        _check_name(name)
        gym_id, content = _clean_script(body.gym_id, body.content)
        return get_store().put_task(name, gym_id=gym_id, content=content,
                                    description=body.description,
                                    overrides=_clean_overrides(body.overrides))

    @r.put("/api/tasks/{name}/private", dependencies=auth)
    def put_private(name: str, body: ScriptBody):
        """Add or replace the scoring script of the task's private leaderboard."""
        if get_store().get_task(name) is None:
            raise HTTPException(status_code=404, detail="no such task")
        gym_id, content = _clean_script(body.gym_id, body.content)
        return get_store().put_private_script(name, gym_id=gym_id, content=content)

    @r.delete("/api/tasks/{name}/private", dependencies=auth)
    def delete_private(name: str):
        """Remove the private leaderboard of a task (finished private runs keep their results)."""
        if get_store().get_task(name) is None:
            raise HTTPException(status_code=404, detail="no such task")
        return get_store().put_private_script(name, gym_id=None, content=None)

    @r.delete("/api/tasks/{name}", dependencies=auth)
    def delete_task(name: str):
        get_store().delete_task(name)
        return {"ok": True}

    # ── Runs ─────────────────────────────────────────────────────────
    def _run_or_404(rid: int) -> dict:
        run = get_store().get_run(rid)
        if run is None:
            raise HTTPException(status_code=404, detail="no such run")
        return run

    @r.get("/api/runs")
    def list_runs(user: Principal = Depends(current_user)):
        if user.is_admin:
            runs = _with_file_flags(get_store().list_runs())
            return {"current": local_runner.current_run(), "runs": runs}
        runs = _with_file_flags(get_store().list_runs(user_id=user.user_id))
        return {"runs": [_group_view(x) for x in runs]}

    @r.get("/api/runs/{rid}")
    def get_run(rid: int, user: Principal = Depends(current_user)):
        run = _run_or_404(rid)
        if not user.is_admin and run["user_id"] != user.user_id:
            raise HTTPException(status_code=404, detail="no such run")
        run = _with_file_flags([run])[0]
        return run if user.is_admin else _group_view(run)

    @r.post("/api/runs")
    async def create_run(
        file: UploadFile = File(...),
        task_name: str = Form(...),
        label: str = Form(""),
        eval_rounds: str = Form(""),
        episode_length_s: str = Form(""),
        board: str = Form("public"),
        user: Principal = Depends(current_user),
    ):
        store = get_store()
        task = store.get_task(task_name)
        if task is None:
            raise HTTPException(status_code=400, detail=f"unknown task '{task_name}'")
        if board not in ("public", "private"):
            raise HTTPException(status_code=400, detail="board: public or private")
        if board == "private" and not task["has_private"]:
            raise HTTPException(status_code=400,
                                detail=f"'{task_name}' has no private leaderboard")
        if user.is_admin:
            overrides = _clean_overrides({"eval_rounds": eval_rounds,
                                          "episode_length_s": episode_length_s})
        else:
            u = store.get_user(user.user_id)
            if u is None:
                raise HTTPException(status_code=401, detail="account removed")
            if u["assigned_task"] and task_name != u["assigned_task"]:
                raise HTTPException(status_code=403,
                                    detail=f"your group is assigned to '{u['assigned_task']}'")
            gs = store.group_settings(user.user_id)
            win = _window(gs, board)
            if win["state"] != "open":
                raise HTTPException(
                    status_code=403,
                    detail=f"the {board} leaderboard is not open yet" if win["state"] == "before"
                    else f"the {board} leaderboard submission period has ended")
            if board == "private" and task_name in store.private_used(user.user_id):
                raise HTTPException(
                    status_code=409,
                    detail="your group has used all its private submissions for this task")
            stats = _group_stats(user.user_id)
            # The daily quota is for public submissions; private has its own one-shot limit.
            if board == "public" and stats["remaining"] == 0:
                raise HTTPException(status_code=429,
                                    detail=f"daily quota used ({stats['daily_quota']} per 24 h)")
            # Groups can't change how they are graded; the admin can set it per group.
            overrides, label = _clean_overrides(u.get("settings") or {}), ""
        rid = store.create_run(task_name=task_name, label=label.strip() or None,
                               overrides=overrides, user_id=user.user_id,
                               owner=user.username, board=board)
        # Not claimable until the zip is in place.
        store.update_run(rid, status="UPLOADING")
        tmp = submission_dir(rid) / "pretrained_model.zip.part"
        total = 0
        try:
            with tmp.open("wb") as out:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > _MAX_ZIP:
                        raise HTTPException(status_code=413, detail="upload exceeds 6 GiB")
                    out.write(chunk)
            try:
                with zipfile.ZipFile(tmp) as zf:
                    names = {n.rsplit("/", 1)[-1] for n in zf.namelist() if not n.endswith("/")}
            except zipfile.BadZipFile:
                raise HTTPException(status_code=400, detail="not a zip file")
            missing = _REQUIRED_FILES - names
            if missing:
                raise HTTPException(status_code=400,
                                    detail=f"zip is missing {sorted(missing)}")
        except BaseException:
            store.delete_run(rid)
            shutil.rmtree(submission_dir(rid), ignore_errors=True)
            raise
        tmp.rename(zip_path_for(rid))
        store.update_run(rid, status="QUEUED", zip_name=file.filename, zip_size=total)
        run = store.get_run(rid)
        return run if user.is_admin else _group_view(run)

    @r.get("/api/runs/{rid}/log", dependencies=auth)
    def run_log(rid: int, tail: int = 300):
        _run_or_404(rid)
        p = local_runner.log_path_for(rid)
        if not p.is_file():
            return PlainTextResponse("")
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        return PlainTextResponse("\n".join(lines[-max(1, min(tail, 5000)):]))

    @r.get("/api/runs/{rid}/episodes", dependencies=auth)
    def run_episodes(rid: int):
        """Per-episode inputs written by rollout.py: start object positions, lighting,
        task text, and the outcome. Empty while the run has not started evaluating."""
        _run_or_404(rid)
        p = episodes_path_for(rid)
        header, episodes = {}, []
        if p.is_file():
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue  # a half-written last line while the run is going
                if rec.get("type") == "header":
                    header = rec
                elif rec.get("type") == "episode":
                    episodes.append(rec)
        return {"header": header, "episodes": episodes}

    @r.get("/api/runs/{rid}/video", dependencies=auth)
    def run_video(rid: int):
        _run_or_404(rid)
        p = video_path_for(rid)
        if not p.is_file():
            raise HTTPException(status_code=404, detail="no video for this run")
        return FileResponse(p, media_type="video/mp4")

    @r.post("/api/runs/{rid}/rerun", dependencies=auth)
    def rerun(rid: int):
        run = _run_or_404(rid)
        if run["status"] in ("QUEUED", "RUNNING", "UPLOADING"):
            raise HTTPException(status_code=409, detail="run is not finished")
        if not zip_path_for(rid).is_file():
            raise HTTPException(status_code=410, detail="policy zip is gone")
        video_path_for(rid).unlink(missing_ok=True)
        episodes_path_for(rid).unlink(missing_ok=True)
        get_store().update_run(rid, status="QUEUED", phase=None, error_message=None,
                               success_rate=None, finished_at=None)
        return get_store().get_run(rid)

    @r.post("/api/runs/{rid}/cancel", dependencies=auth)
    def cancel(rid: int):
        run = _run_or_404(rid)
        if run["status"] == "QUEUED":
            get_store().update_run(rid, status="FAILED", error_message="cancelled")
            local_runner.cancel(rid)  # in case the loop claimed it meanwhile
        elif not local_runner.cancel(rid):
            raise HTTPException(status_code=409, detail="run is not active")
        return {"ok": True}

    @r.delete("/api/runs/{rid}", dependencies=auth)
    def delete_run(rid: int):
        run = _run_or_404(rid)
        if run["status"] in ("RUNNING", "UPLOADING"):
            raise HTTPException(status_code=409, detail="cancel the run first")
        get_store().delete_run(rid)
        shutil.rmtree(submission_dir(rid), ignore_errors=True)
        return {"ok": True}

    return r
