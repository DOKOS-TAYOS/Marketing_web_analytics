"""Single-process bounded job runner with durable state and explicit cancellation.

Interrupted jobs are never automatically replayed. A new job can reuse the
semantic labels already committed by an interrupted classification.
"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from time import monotonic

from ..telemetry import REQUEST_ID, Telemetry, correlation
from typing import Callable
from uuid import uuid4

MAX_RESULT_BYTES = 16 * 1024**2
MAX_HISTORY = 100


class JobBusy(RuntimeError):
    pass


class JobCancelled(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS analysis_job ("
                       "id TEXT PRIMARY KEY, created TEXT NOT NULL, updated TEXT NOT NULL,"
                       "spec TEXT NOT NULL, state TEXT NOT NULL, cancel INTEGER NOT NULL DEFAULT 0,"
                       "done INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0,"
                       "result TEXT, error TEXT)")
            db.execute("CREATE INDEX IF NOT EXISTS analysis_job_created ON analysis_job(created)")

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA trusted_schema=OFF")
        db.row_factory = sqlite3.Row
        return db

    def recover(self) -> list[str]:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            identifiers = [row[0] for row in db.execute(
                "SELECT id FROM analysis_job WHERE state IN ('queued','running')")]
            db.execute("UPDATE analysis_job SET state='interrupted', updated=?, "
                       "error='Server stopped; submit a new job explicitly' "
                       "WHERE state IN ('queued','running')", (_now(),))
        return identifiers

    def create(self, spec: dict) -> str:
        identifier = uuid4().hex
        now = _now()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM analysis_job WHERE state IN ('queued','running')").fetchone():
                raise JobBusy("An analysis job is already active")
            db.execute("DELETE FROM analysis_job WHERE id IN (SELECT id FROM analysis_job "
                       "ORDER BY created DESC,id LIMIT -1 OFFSET ?)", (MAX_HISTORY - 1,))
            db.execute("INSERT INTO analysis_job(id,created,updated,spec,state) VALUES(?,?,?,?,'queued')",
                       (identifier, now, now, json.dumps(spec, allow_nan=False)))
        return identifier

    @staticmethod
    def _row(row: sqlite3.Row, include_result: bool) -> dict:
        value = {key: row[key] for key in ("id", "created", "updated", "state",
                                          "done", "total", "error")}
        value["spec"] = json.loads(row["spec"])
        value["cancel_requested"] = bool(row["cancel"])
        if include_result:
            value["result"] = json.loads(row["result"]) if row["result"] is not None else None
        return value

    def get(self, identifier: str) -> dict | None:
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM analysis_job WHERE id=?", (identifier,)).fetchone()
        return self._row(row, True) if row else None

    def metadata(self, identifier: str) -> dict | None:
        with closing(self.connect()) as db:
            row = db.execute("SELECT id,created,updated,spec,state,cancel,done,total,error "
                             "FROM analysis_job WHERE id=?", (identifier,)).fetchone()
        return self._row(row, False) if row else None

    def recent(self) -> list[dict]:
        with closing(self.connect()) as db:
            rows = db.execute("SELECT id,created,updated,spec,state,cancel,done,total,error "
                              "FROM analysis_job ORDER BY created DESC,id LIMIT 30").fetchall()
        return [self._row(row, False) for row in rows]

    def cancel(self, identifier: str) -> bool:
        with closing(self.connect()) as db, db:
            return bool(db.execute("UPDATE analysis_job SET cancel=1,updated=? "
                                   "WHERE id=? AND state IN ('queued','running')",
                                   (_now(), identifier)).rowcount)

    def start(self, identifier: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute("UPDATE analysis_job SET state='running',updated=? "
                       "WHERE id=? AND state='queued'", (_now(), identifier))

    def checkpoint(self, identifier: str, done: int, total: int) -> None:
        with closing(self.connect()) as db, db:
            row = db.execute("SELECT cancel FROM analysis_job WHERE id=?", (identifier,)).fetchone()
            if row is None or row["cancel"]:
                raise JobCancelled()
            db.execute("UPDATE analysis_job SET done=?,total=?,updated=? WHERE id=?",
                       (done, total, _now(), identifier))

    def finish(self, identifier: str, state: str, *, result: dict | None = None,
               error: str | None = None) -> None:
        if state not in {"completed", "failed", "cancelled", "interrupted"}:
            raise ValueError("Invalid terminal state")
        encoded = json.dumps(result, ensure_ascii=False, allow_nan=False) if result is not None else None
        if encoded is not None and len(encoded.encode("utf-8")) > MAX_RESULT_BYTES:
            raise ValueError("Job result exceeds storage limit")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT cancel FROM analysis_job WHERE id=?", (identifier,)).fetchone()
            if row is not None and row["cancel"] and state == "completed":
                state, encoded, error = "cancelled", None, "Cancellation requested"
            db.execute("UPDATE analysis_job SET state=?,result=?,error=?,updated=? "
                       "WHERE id=? AND state IN ('queued','running')",
                       (state, encoded, error, _now(), identifier))


class JobRunner:
    def __init__(self, store: JobStore, telemetry: Telemetry | None = None) -> None:
        self.store = store
        self.telemetry = telemetry
        self.stopping = Event()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mwa-analysis")

    def submit(self, spec: dict, operation: Callable) -> str:
        if self.stopping.is_set():
            raise JobBusy("Server is stopping")
        identifier = self.store.create(spec)
        request_id = REQUEST_ID.get()
        task = spec.get("kind") if spec.get("kind") in {"report", "classify"} else "other"
        with correlation(request_id=request_id, job_id=identifier):
            if self.telemetry:
                self.telemetry.emit("job", outcome="queued", task=task)
        try:
            self.executor.submit(self._run, identifier, operation, request_id, task)
        except RuntimeError:
            self.store.finish(identifier, "interrupted", error="Worker unavailable")
            raise JobBusy("Worker unavailable") from None
        return identifier

    def _run(self, identifier: str, operation: Callable, request_id: str | None,
             task: str) -> None:
        with correlation(request_id=request_id, job_id=identifier):
            started = monotonic()
            if self.telemetry:
                self.telemetry.emit("job", outcome="running", task=task)
            try:
                self._execute(identifier, operation)
            finally:
                if self.telemetry:
                    try:
                        row = self.store.metadata(identifier)
                    except sqlite3.Error:
                        row = None
                    self.telemetry.emit("job", task=task, outcome=row["state"] if row else "unknown",
                                        elapsed_ms=round((monotonic() - started) * 1000, 2),
                                        error=row["error"] if row else "state_unavailable",
                                        done=row["done"] if row else None, total=row["total"] if row else None)

    def _execute(self, identifier: str, operation: Callable) -> None:
        def checkpoint(done: int, total: int) -> None:
            if self.stopping.is_set():
                raise JobCancelled()
            self.store.checkpoint(identifier, done, total)
        try:
            self.store.start(identifier)
            checkpoint(0, 0)
            result = operation(checkpoint)
            self.store.finish(identifier, "completed", result=result)
        except JobCancelled:
            self.store.finish(identifier, "cancelled", error="Cancellation requested")
        except Exception as exc:
            # Never persist raw exceptions that might contain credentials or terms.
            message = {"BudgetExceeded": "AI budget exhausted",
                       "ProviderError": "AI provider failed",
                       "ModuleNotFoundError": "Optional analysis dependencies missing",
                       "ValueError": "Invalid data or analysis limit exceeded",
                       "JobBusy": "Inference is busy; submit again"}.get(
                           type(exc).__name__, "Analysis failed; inspect configuration")
            self.store.finish(identifier, "failed", error=message)

    def close(self) -> None:
        self.stopping.set()
        self.executor.shutdown(wait=True, cancel_futures=False)
