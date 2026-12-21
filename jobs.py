"""Small background-job layer for long-running agent workflows.

This deliberately has no external dependency: it gives the local/demo product
bounded job state, progress events, cooperative cancellation, and retry hooks.
The application stores snapshots in SQLite. Interrupted runs survive restart as
failed/retryable records; they are never silently replayed (which could duplicate
provider charges or saved results). This executor supports one server process.
"""
from __future__ import annotations

import copy
import threading
import time
import uuid
import os
import json
import sqlite3
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Optional

import run_schema


class JobCancelled(Exception):
    """Raised at a cooperative checkpoint after a user cancels a job."""


class JobQueueFull(Exception):
    """Raised when global or per-owner in-flight capacity is exhausted."""


class JobManager:
    def __init__(self, max_workers: int = 4, max_inflight: int = 16, max_per_owner: int = 4, max_retained: int = 500, db_path=None):
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._inflight: Dict[str, Optional[str]] = {}
        self._max_inflight = max_inflight
        self._max_per_owner = max_per_owner
        self._max_retained = max_retained
        self._db_path = os.fspath(db_path) if db_path else None
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="qra-job")
        if self._db_path:
            os.makedirs(os.path.dirname(os.path.abspath(self._db_path)), exist_ok=True)
            with closing(sqlite3.connect(self._db_path, timeout=10)) as connection, connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("CREATE TABLE IF NOT EXISTS jobs(job_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
                for jid, payload in connection.execute("SELECT job_id, payload FROM jobs"):
                    job = json.loads(payload)
                    job["cancel_event"] = threading.Event()
                    if job.get("cancel_requested"): job["cancel_event"].set()
                    if job["status"] in ("queued", "running"):
                        job.update(status="failed", error="Server restarted before this run finished. Retry to run it again.", completed_at=time.time())
                        job["events"].append(run_schema.event("run_failed", job.get("current_phase"), error=job["error"], interrupted=True))
                    self._jobs[jid] = job
            with self._lock:
                self._prune_locked(time.time())
                for job in self._jobs.values(): self._save_locked(job)

    @staticmethod
    def _snapshot(job):
        return {key: copy.deepcopy(value) for key, value in job.items() if key not in ("runner", "cancel_event")}

    def _save_locked(self, job):
        if self._db_path:
            payload = json.dumps(self._snapshot(job))
            with closing(sqlite3.connect(self._db_path, timeout=10)) as connection, connection:
                connection.execute("INSERT OR REPLACE INTO jobs VALUES (?, ?)", (job["job_id"], payload))

    def _delete_locked(self, jid):
        self._jobs.pop(jid, None)
        if self._db_path:
            with closing(sqlite3.connect(self._db_path, timeout=10)) as connection, connection:
                connection.execute("DELETE FROM jobs WHERE job_id=?", (jid,))

    def _prune_locked(self, now: float):
        terminal = [(j.get("completed_at") or j["created_at"], jid) for jid, j in self._jobs.items()
                    if j.get("status") in ("completed", "failed", "cancelled") and jid not in self._inflight]
        for completed_at, jid in terminal:
            if now - completed_at > 86400:
                self._delete_locked(jid)
        terminal = sorted((t, jid) for t, jid in terminal if jid in self._jobs)
        while len(self._jobs) >= self._max_retained and terminal:
            _, jid = terminal.pop(0)
            self._delete_locked(jid)

    def create(self, kind: str, prompt: str, owner: Optional[str], runner, options=None) -> Dict[str, Any]:
        jid = uuid.uuid4().hex
        job = {
            "job_id": jid, "kind": kind, "prompt": prompt, "owner": owner,
            "status": "queued", "current_phase": "plan", "events": [],
            "result": None, "error": None, "created_at": time.time(),
            "started_at": None, "completed_at": None, "cancel_requested": False,
            "cancel_event": threading.Event(), "runner": runner, "options": options or {},
        }
        with self._lock:
            self._prune_locked(time.time())
            owner_inflight = sum(1 for value in self._inflight.values() if value == owner)
            if len(self._inflight) >= self._max_inflight or owner_inflight >= self._max_per_owner:
                raise JobQueueFull("background job capacity reached; wait for an active run to finish")
            self._jobs[jid] = job
            self._inflight[jid] = owner
            try: self._save_locked(job)
            except Exception:
                self._jobs.pop(jid, None); self._inflight.pop(jid, None)
                raise
        try:
            self._pool.submit(self._execute, jid)
        except Exception:
            with self._lock:
                self._delete_locked(jid); self._inflight.pop(jid, None)
            raise
        return self.public(jid)

    def _execute(self, jid: str):
        with self._lock:
            job = self._jobs.get(jid)
            if not job or job["cancel_requested"]:
                self._inflight.pop(jid, None)
                return
            job["status"] = "running"; job["started_at"] = time.time()
        try:
            with self._lock: self._save_locked(job)
            def is_cancelled():
                if time.time() - job["started_at"] > float(os.getenv("QRA_JOB_DEADLINE_SECONDS", "180")):
                    raise TimeoutError("Agent execution deadline exceeded")
                return job["cancel_event"].is_set()
            def push(raw):
                if is_cancelled():
                    raise JobCancelled("job cancelled")
                self.emit(jid, raw)
            result = job["runner"](push, is_cancelled)
            with self._lock:
                if job["status"] == "running":
                    job["status"] = "completed"; job["result"] = result; job["completed_at"] = time.time()
                    self.emit(jid, run_schema.event("run_completed", job.get("current_phase")))
                elif job["status"] == "failed":
                    job["completed_at"] = job.get("completed_at") or time.time()
        except JobCancelled:
            with self._lock:
                job["status"] = "cancelled"
                job["cancel_requested"] = True
                job["completed_at"] = job.get("completed_at") or time.time()
        except Exception as exc:
            with self._lock:
                if job["status"] != "cancelled":
                    job["status"] = "failed"; job["error"] = f"{type(exc).__name__}: {str(exc)[:240]}"; job["completed_at"] = time.time()
                    self.emit(jid, run_schema.event("run_failed", job.get("current_phase"), error=job["error"]))
        finally:
            with self._lock:
                self._inflight.pop(jid, None)
                self._save_locked(job)

    def emit(self, jid: str, raw: Dict[str, Any]):
        ev = run_schema.normalize_legacy_event(raw) if "event" not in raw else dict(raw)
        with self._lock:
            job = self._jobs.get(jid)
            if not job: return
            if job["cancel_requested"]: raise JobCancelled("job cancelled")
            job["events"].append(ev)
            if ev.get("phase"): job["current_phase"] = ev["phase"]
            if ev.get("event") in ("phase_failed", "run_failed"):
                job["status"] = "failed"
                job["error"] = ev.get("error") or "Agent phase failed"
            self._save_locked(job)

    def get(self, jid: str, owner: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            j = self._jobs.get(jid)
            if not j or (owner is not None and j.get("owner") != owner): return None
            return self._snapshot(j)

    def public(self, jid: str, owner: Optional[str] = None) -> Optional[Dict[str, Any]]:
        j = self.get(jid, owner)
        if not j: return None
        j.pop("options", None)
        return j

    def events(self, jid, owner, after=0):
        with self._lock:
            job = self._jobs.get(jid)
            if not job or job.get("owner") != owner: return None
            return {"job_id": jid, "status": job["status"], "events": copy.deepcopy(job["events"][after:]),
                    "next_cursor": len(job["events"]), "error": job["error"],
                    "result": copy.deepcopy(job["result"]) if job["status"] == "completed" and after >= len(job["events"]) else None}

    def metrics(self):
        with self._lock:
            counts = {s: 0 for s in ("queued", "running", "completed", "failed", "cancelled")}
            for job in self._jobs.values():
                status = job.get("status")
                if status in counts: counts[status] += 1
            return counts, len(self._inflight)

    def owner_active(self, owner):
        with self._lock:
            return owner in self._inflight.values()

    def owner_records(self, owner):
        with self._lock:
            return [self._snapshot(j) for j in self._jobs.values() if j.get("owner") == owner]

    def recent(self, owner, limit=20):
        with self._lock:
            rows = sorted((j for j in self._jobs.values() if j.get("owner") == owner),
                          key=lambda j: j["created_at"], reverse=True)[:limit]
            keys = ("job_id", "kind", "prompt", "status", "created_at", "current_phase")
            return [{k: j.get(k) for k in keys} for j in rows]

    def delete_owner(self, owner):
        with self._lock:
            if owner in self._inflight.values():
                raise JobQueueFull("Wait for active jobs to finish before deleting your account.")
            for jid in [k for k, j in self._jobs.items() if j.get("owner") == owner]:
                self._delete_locked(jid)

    def cancel(self, jid: str, owner: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            j = self._jobs.get(jid)
            if not j or (owner is not None and j.get("owner") != owner): return None
            if j["status"] in ("queued", "running"):
                j["cancel_requested"] = True; j["cancel_event"].set(); j["status"] = "cancelled"; j["completed_at"] = time.time()
                j["events"].append(run_schema.event("run_cancelled", j.get("current_phase")))
                self._save_locked(j)
            return self.public(jid, owner)


manager = JobManager(db_path=os.getenv("QRA_JOBS_DB", os.path.join(os.path.dirname(__file__), "runs", "jobs.sqlite3")))
