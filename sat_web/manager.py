"""
Job manager: runs solve/generate/benchmark/export jobs in worker processes.

- Each job runs in its own process (spawn start method on every OS), so a
  CPU-heavy solver never blocks the server and can be stopped for good.
- At most Settings.max_parallel_jobs run at once; the rest wait as "queued".
  At most one of them is a tagged benchmark (ADR 0020).
- A reader thread per job drains the job's event queue, updates the job,
  persists it and publishes messages to WebSocket subscribers. Publishing
  hops onto the asyncio loop with call_soon_threadsafe.
- Cancel is cooperative first (the solvers check a shared event often) and
  forceful after a grace period.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
import json
import logging
import multiprocessing as mp
from multiprocessing import connection
import os
import queue as queue_module
import shutil
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from problems import get_problem
from sat_core.benchmark import DEFAULT_TITLE_PATTERN
from sat_core.environment import machine_facts
from sat_core.export import (
    EXPORT_FORMAT_VERSION,
    PARTIAL_ZIP,
    SNAPSHOT_FILE,
    ZIP_FILE,
    csv_columns,
    csv_pieces,
    estimate_export,
    write_snapshot,
)
from sat_core.jobs import error_text, recorded_interpreter, run_job
from sat_core.params import ParamError
from sat_core.runtime import (
    EVENT_CANCELLED,
    EVENT_CNF_FEATURES,
    EVENT_DONE,
    EVENT_ENVIRONMENT,
    EVENT_ERROR,
    EVENT_INSTANCE,
    EVENT_LOG,
    EVENT_PLAN,
    EVENT_PROGRESS,
    EVENT_RESULT,
    EVENT_ROW,
    RunEvent,
)
from sat_web.config import Settings
from sat_web.lifecycle import ACTIVE, FINISHED, Happening, Status, next_status
from sat_web.store import Store, stored_params

log = logging.getLogger(__name__)


CANCEL_GRACE_SECONDS = 3.0
# After a failed worker start, the queue is tried again this much later (#424).
START_RETRY_SECONDS = 5.0
# A failed save that took longer waited for a locked database (SQLite waits 5 s).
SLOW_SAVE_SECONDS = 1.0
NEVER_STARTED = "The server stopped before this job started."
NO_TAG_KIND = "only a benchmark can have a tag"
LOG_LINES_PER_SECOND = 60
LOG_TAIL_STORED = 1000
SUMMARY_INTERVAL = 0.2


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


# A pasted or dropped formula is kept in its job's folder, not in the database (#255):
# the stored request holds {name, text_length, file} where the text was.
INPUTS_DIR = "inputs"
# An export's snapshot while "Start export" looks for a done export of the same data: a file in the jobs folder.
SNAPSHOT_PREFIX = ".export-snapshot-"


class MissingFormula(Exception):
    """A job's formula file is gone (its folder was deleted by hand)."""


def disk_full(exc: Exception | None) -> bool:
    """SQLite found no room. It says "disk I/O error" when a quota is used up, or when it cannot make its
    own files. The text is compared because Python 3.10 gives no error code."""

    return isinstance(exc, sqlite3.OperationalError) and any(text in str(exc) for text in ("disk is full", "disk I/O error"))


def _cnf_fields(request: dict[str, Any]) -> set[str]:
    """Names of the request's `cnf`-kind fields: only their values are formulas."""

    keys = request.get("problems") or ([request["problem"]] if request.get("problem") else [])
    names: set[str] = set()
    for key in keys:
        try:
            names |= {field.name for field in get_problem(key).fields if field.kind == "cnf"}
        except ValueError:
            pass  # a problem removed since the job was saved
    return names


def _map_cnf(request: dict[str, Any], change: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
    """`request` with `change` applied to each CNF value of its params and benchmark segments; `request` itself when it has none.

    A value is a DIMACS string (accepted from API callers in benchmark segments), {name, text}, or the
    stored {name, text_length, file}; a benchmark field may hold a list of them.
    """

    found = False

    def visit(value: Any) -> Any:
        nonlocal found
        if isinstance(value, list):
            return [visit(item) for item in value]
        if isinstance(value, str):
            value = {"name": "", "text": value}
        if isinstance(value, dict) and (isinstance(value.get("text"), str) or "file" in value):
            found = True
            return change(value)
        return value

    names = _cnf_fields(request)
    if not names:
        return request
    mapped = dict(request)
    if isinstance(request.get("params"), dict):
        mapped["params"] = {name: visit(value) if name in names else value for name, value in request["params"].items()}
    if isinstance(request.get("segments"), list):
        mapped["segments"] = [
            {name: visit(value) if name in names else value for name, value in segment.items()} if isinstance(segment, dict) else segment
            for segment in request["segments"]
        ]
    return mapped if found else request


def without_cnf_text(request: dict[str, Any]) -> dict[str, Any]:
    """`request` with each CNF value as {name, text_length}: what job details and memory hold (A4, #256)."""

    def trim(value: dict[str, Any]) -> dict[str, Any]:
        text = value.get("text")
        return {"name": value.get("name", ""), "text_length": len(text) if isinstance(text, str) else value.get("text_length")}

    return _map_cnf(request, trim)


def split_cnf_text(request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """The request to store (each CNF text replaced by a file name) and the files to write."""

    files: dict[str, str] = {}

    def to_file(value: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(value.get("text"), str):
            return value
        name = f"{len(files)}.cnf"
        files[name] = value["text"]
        return {"name": value.get("name", ""), "text_length": len(value["text"]), "file": name}

    return _map_cnf(request, to_file), files


def write_inputs(workdir: Path, files: dict[str, str]) -> None:
    folder = workdir / INPUTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        # newline="": the text comes back byte for byte (CRLF included) when Edit reads it.
        with open(folder / name, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)


def _read_formula(workdir: Path, file: str, name: str) -> str:
    try:
        with open(workdir / INPUTS_DIR / Path(file).name, encoding="utf-8", newline="") as handle:
            return handle.read()
    except OSError:
        raise MissingFormula(name or file) from None


def with_cnf_text(stored: dict[str, Any], workdir: Path) -> dict[str, Any]:
    """The stored request with each file name replaced by the file's text; raises MissingFormula."""

    def from_file(value: dict[str, Any]) -> dict[str, Any]:
        if "file" not in value:
            return value  # text kept in the request: a job saved before #255, or one whose folder could not be written
        return {"name": value.get("name", ""), "text": _read_formula(workdir, value["file"], value.get("name", ""))}

    return _map_cnf(stored, from_file)


# Stands in for a stored formula's text while a benchmark's cases are listed without validation (#260):
# a NUL never starts a formula that passed the DIMACS parser at submit.
_FILE_MARK = "\0wizsat-file:"


def with_file_marks(stored: dict[str, Any]) -> dict[str, Any]:
    """The stored request with each formula file as a marked file name in place of its text, for parse_cases(validate=False)."""

    def mark(value: dict[str, Any]) -> dict[str, Any]:
        return {"name": value.get("name", ""), "text": _FILE_MARK + str(value["file"])} if "file" in value else value

    return _map_cnf(stored, mark)


def with_case_text(params: dict[str, Any], workdir: Path) -> dict[str, Any]:
    """One case's params with each marked file name replaced by that file's text; raises MissingFormula."""

    def fill(value: Any) -> Any:
        text = value.get("text") if isinstance(value, dict) else None
        if isinstance(text, str) and text.startswith(_FILE_MARK):
            return {**value, "text": _read_formula(workdir, text[len(_FILE_MARK):], value.get("name", ""))}
        return value

    return {name: fill(value) for name, value in params.items()}


@dataclass
class Job:
    id: int
    kind: str
    title: str
    status: Status
    request: dict[str, Any]
    created_at: str
    workdir: Path
    started_at: str | None = None
    finished_at: str | None = None
    progress: dict[str, Any] = field(default_factory=lambda: {"current": None, "total": None, "message": ""})
    instance: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    errors: dict[str, str] | None = None
    # sat_core.environment.run_environment() as the worker reported it; None
    # for jobs that never started and for jobs stored before it was recorded.
    environment: dict[str, Any] | None = None
    # A benchmark's tag (GLOSSARY.md): beside the request, because it can change after the run (ADR 0020).
    tag: str | None = None
    # The request with its CNF texts, for the worker; dropped once the job starts, so memory keeps
    # only without_cnf_text(request) (full_request() reads the store and the folder).
    launch_request: dict[str, Any] | None = None
    logs: deque = field(default_factory=lambda: deque(maxlen=5000))
    # The number of logs[0]. Lines are numbered from 1 and kept in order, so
    # logs[i] is line log_first + i; a client merges the full log and the
    # live lines by number (#401). A restored job numbers its stored lines from 1.
    log_first: int = 1
    # Only the count: the rows are in the store, also while the job runs (#578).
    row_count: int = 0
    process: Any = None
    reader: Any = None
    cancel_event: Any = None
    skip_event: Any = None
    terminal_seen: bool = False
    dirty: bool = False
    # The write of its end failed; shutdown() tries it once more.
    end_unsaved: bool = False
    # Bumped every time a summary is published, so clients can drop stale copies
    # (an HTTP response can arrive after newer WebSocket events).
    rev: int = 0
    log_window: float = 0.0
    log_sent: int = 0
    log_suppressed: int = 0

    @property
    def label(self) -> str:
        return f"J{self.id}"

    @property
    def outdated(self) -> bool:
        """An outdated export (GLOSSARY.md): a done one, marked in its result or made in another export format.

        The format is compared here and not stored as a mark. A stored mark is never removed, so a
        start of an older WizSAT on the same data folder would leave a wrong one.
        An export made before #647 has no version in its result.
        """

        if self.kind != "export" or self.status != "done" or not self.result:
            return False
        return bool(self.result.get("outdated")) or self.result.get("format_version") != EXPORT_FORMAT_VERSION

    def summary(self) -> dict[str, Any]:
        result = self.result or {}
        request = self.request or {}
        return {
            "id": self.id,
            "rev": self.rev,
            "label": self.label,
            "kind": self.kind,
            "title": self.title,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "progress": self.progress,
            "row_count": self.row_count,
            "problems": request.get("problems") or ([request["problem"]] if request.get("problem") else []),
            "solver": request.get("solver"),
            # From the request, which a job keeps from submit to end; only a job saved before
            # INTERP-2 needs the environment, and that job finished long ago, so a summary
            # published before the environment event arrives is never wrong.
            "interpreter": recorded_interpreter(self.kind, request, self.environment),
            "tag": self.tag,
            "result_status": result.get("status"),
            "verified": result.get("verified"),
            "elapsed": result.get("elapsed"),
            "error": self.error,
            # An export's choice and its mark, so the Results page's dialog finds earlier exports in the job list.
            "export": request if self.kind == "export" else None,
            "outdated": self.outdated,
        }

    def detail(self, log_tail: int = 400) -> dict[str, Any]:
        data = self.summary()
        data.update(
            {
                "request": self.request,
                "instance": self.instance,
                "result": self.result,
                "errors": self.errors,
                "environment": self.environment,
                "logs": list(self.logs)[-log_tail:],
                "log_first": self.log_first + max(0, len(self.logs) - log_tail),
                "log_count": len(self.logs),
            }
        )
        return data


class JobManager:
    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store
        self.jobs: dict[int, Job] = {}
        self.lock = threading.RLock()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.subscribers: set[asyncio.Queue] = set()
        self.context = mp.get_context("spawn")
        # Read once here, not in every fresh worker: the OS, CPU and RAM do not
        # change while the server runs (A39). Each worker still adds its own
        # interpreter and git facts.
        self.machine = machine_facts()
        self.closing = False
        # A save failed slowly while the server stops: the other ends are not saved, or each would wait too (#737).
        self._skip_saves = False
        # A start retry timer is waiting: one at most.
        self._retry_armed = False
        # The tagged benchmark that holds back the others (ADR 0020), from its start until its end is recorded.
        # Kept here and not read from the jobs: its status, its tag and its place in the list can change before its worker exits.
        self._tagged: Job | None = None
        # Submits whose files are being written: their folder or snapshot exists before the job is listed.
        self.unlisted_submits = 0
        self._load()

    # -- persistence ---------------------------------------------------------

    def _load(self) -> None:
        counts = self.store.row_counts()
        writable = True
        for record in self.store.load_jobs():
            status = record["status"]
            error = record.get("error")
            if status in ACTIVE:
                error = NEVER_STARTED if status == "queued" else "The server stopped while this job was running."
                status = next_status(status, "found_at_startup")
                try:
                    if writable:
                        self.store.update_job(record["id"], status=status, error=error)
                except Exception as exc:  # noqa: BLE001 - the server must start, or nobody can delete jobs to free space (#735)
                    # The next start marks the job again. No more tries: on a locked database, each one waits for seconds.
                    writable = False
                    log.error("J%s: the interrupted status could not be saved: %s", record["id"], exc)
            job = Job(
                id=record["id"],
                kind=record["kind"],
                title=record["title"],
                status=status,
                request=without_cnf_text(record.get("request") or {}),
                created_at=record.get("created_at") or "",
                workdir=Path(record.get("workdir") or self.settings.jobs_dir / str(record["id"])),
                started_at=record.get("started_at"),
                finished_at=record.get("finished_at"),
                progress=record.get("progress") or {"current": None, "total": None, "message": ""},
                instance=record.get("instance"),
                result=record.get("result"),
                error=error,
                errors=record.get("errors"),
                environment=record.get("environment"),
                tag=record.get("tag"),
                row_count=counts.get(record["id"], 0),
            )
            job.logs = deque(record.get("logs") or [], maxlen=self.settings.log_lines_per_job)
            # A worker that died or was terminated left them; a half-written zip is never served.
            self._drop_export_leftovers(job)
            self.jobs[job.id] = job
        # Snapshots of a "Start export" that a crash interrupted before its job was created.
        for leftover in self.settings.jobs_dir.glob(SNAPSHOT_PREFIX + "*"):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass  # the next start tries again

    def _persist(self, job: Job, **extra: Any) -> None:
        values = {
            "status": job.status,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
            "progress": job.progress,
            "error": job.error,
            "errors": job.errors,
        }
        values.update(extra)
        self.store.update_job(job.id, **values)

    def _persist_end(self, job: Job) -> None:
        """Save a finished job with the tail of its log. Call it under the lock.

        It never raises: an error here kept the queue from going on (#708). shutdown() tries a failed write
        again; when that fails too, or after a crash, the next start of the server shows the job as interrupted.
        """

        if self._skip_saves:
            job.end_unsaved = True
            log.error("%s: the end of the job was not saved: the database does not answer", job.label)
            return
        job.end_unsaved = False
        started = time.monotonic()
        try:
            self._persist(job, logs=list(job.logs)[-LOG_TAIL_STORED:])
        except Exception as exc:  # noqa: BLE001
            job.end_unsaved = True
            self._skip_saves = self.closing and time.monotonic() - started > SLOW_SAVE_SECONDS
            log.error("%s: the end of the job could not be saved: %s", job.label, exc)
            self._log(job, f"The end of this job could not be saved: {error_text(exc)}")

    def _transition(self, job: Job, happening: Happening, **kwargs: Any) -> bool:
        """Move `job` to the status the lifecycle gives for `happening`; True when it changed.

        The only place that assigns `job.status` (call it under the lock).
        """

        status = next_status(job.status, happening, **kwargs)
        changed = status != job.status
        job.status = status
        return changed

    # -- pub/sub ---------------------------------------------------------------

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def subscribe(self) -> asyncio.Queue:
        subscriber: asyncio.Queue = asyncio.Queue(maxsize=20_000)
        self.subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: asyncio.Queue) -> None:
        self.subscribers.discard(subscriber)

    def _fanout(self, message: dict[str, Any]) -> None:
        for subscriber in list(self.subscribers):
            try:
                subscriber.put_nowait(message)
            except asyncio.QueueFull:
                # A client that cannot keep up gets a resync request instead.
                while not subscriber.empty():
                    subscriber.get_nowait()
                subscriber.put_nowait({"type": "resync"})

    def publish(self, message: dict[str, Any]) -> None:
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._fanout, message)
        except RuntimeError:
            pass

    def publish_job(self, job: Job) -> None:
        with self.lock:
            # A deleted job is never published again: the browser would put it back in the
            # Jobs list after its "deleted" event (#365). Deleting and this check share the lock.
            if self.jobs.get(job.id) is not job:
                return
            job.rev += 1
            job.dirty = False
            self.publish({"type": "job", "job": job.summary()})

    async def flush_summaries(self) -> None:
        """Push throttled progress updates for jobs marked dirty."""

        while True:
            await asyncio.sleep(SUMMARY_INTERVAL)
            with self.lock:
                dirty = [job for job in self.jobs.values() if job.dirty]
            for job in dirty:
                self.publish_job(job)

    # -- queries ---------------------------------------------------------------

    def get(self, job_id: int) -> Job:
        with self.lock:
            if job_id not in self.jobs:
                raise KeyError(job_id)
            return self.jobs[job_id]

    def summaries(self) -> list[dict[str, Any]]:
        with self.lock:
            return [job.summary() for job in self.jobs.values()]

    def summary(self, job: Job) -> dict[str, Any]:
        with self.lock:
            return job.summary()

    def detail(self, job: Job) -> dict[str, Any]:
        # Under the lock so the snapshot is consistent with its rev and the log
        # deque is not mutated while it is copied.
        with self.lock:
            return job.detail()

    def full_request(self, job: Job) -> dict[str, Any] | None:
        """The request as submitted, CNF texts included (Edit, rerun); None once the job is deleted.

        Raises MissingFormula when a formula file is gone.
        """

        # Outside self.lock, like the other long reads: a job saved before #255 can hold a text
        # of tens of MB, and parsing it would hold up every detail and event. The Store has its own lock.
        stored = self.stored_request(job)
        return None if stored is None else with_cnf_text(stored, job.workdir)

    def stored_request(self, job: Job) -> dict[str, Any] | None:
        """The request as the database holds it: formula files by name, not read (#260). None once deleted."""

        return self.store.load_request(job.id)

    def _require_listed(self, job: Job) -> None:
        """KeyError once the job is deleted. Rows are read in batches, so a delete, or a new job that takes
        the number after a restart of the numbering, would leave a part of them that looks complete."""

        if self.get(job.id) is not job:
            raise KeyError(job.id)

    def _listed_texts(self, job: Job) -> Iterator[list[str]]:
        """Store.row_texts, or KeyError once the job is deleted. In the middle of a streamed reply the
        error breaks the connection, so the client sees a failed request."""

        for batch in self.store.row_texts(job.id):
            self._require_listed(job)
            yield batch
        self._require_listed(job)

    def rows(self, job: Job) -> Iterator[dict[str, Any]]:
        """The rows as stored, parsed one by one; KeyError once the job is deleted."""

        # _apply stores each row as it arrives. Read on each request and not kept: a 10,000-run
        # benchmark holds about 55 MB of rows (#104, #578). Outside the lock: parsing many rows must not hold up every other job.
        for batch in self._listed_texts(job):
            for text in batch:
                yield json.loads(text)

    def rows_reply(self, job: Job) -> Iterator[str]:
        """The JSON reply of GET /rows, in pieces. The stored text goes out as it is: parsing the rows
        of a big benchmark and encoding them again held up every other request for a second (#620)."""

        yield f'{{"job_id": {job.id}, "label": {json.dumps(job.label)}, "rows": ['
        separator = ""
        for batch in self._listed_texts(job):
            text = ", ".join(batch)
            if "Infinity" in text or "NaN" in text:  # stored by json.dumps, but not JSON: null, as any other reply has it
                text = ", ".join(json.dumps(json.loads(row, parse_constant=lambda _word: None)) for row in batch)
            yield separator + text
            separator = ", "
        yield "]}"

    def csv_reply(self, jobs: list[Job]) -> Iterator[str]:
        """The CSV of these benchmarks, in pieces. Call it off the event loop: it reads the parameters of
        every row before it returns, because the header needs them all, and the iterator reads the rows (#624)."""

        last_index: dict[int, int] = {}  # of each job, at the first read

        def params() -> Iterator[dict[str, Any]]:
            for job in jobs:
                for batch in self._listed_texts(job):
                    last_index[job.id] = json.loads(batch[-1])["index"]
                    for text in batch:
                        yield {"params": stored_params(text)}

        param_names, columns = csv_columns(params())
        known = set(param_names)

        def batches() -> Iterator[list[dict[str, Any]]]:
            for job in jobs:
                own = {"benchmark_label": job.label, "environment": job.environment}
                for batch in self._listed_texts(job):
                    rows = [json.loads(text) | own for text in batch]
                    # A running benchmark stores rows after the first read too. The file ends where that read
                    # ended: with later rows, one left out for a parameter without a column would be a gap.
                    # Only a parallel run can still add a row before the end.
                    last = last_index.get(job.id, -1)
                    yield [row for row in rows if row["index"] <= last and known.issuperset(row.get("params", {}))]
                    if rows[-1]["index"] >= last:
                        break

        return csv_pieces(batches(), param_names, columns)

    def row(self, job: Job, index: int) -> dict[str, Any] | None:
        """The row with this index, or None; reads only that row (#104)."""

        return self.store.load_row(job.id, index)

    def cnf_features(self, sha256: str, version: int | None = None) -> dict[str, Any] | None:
        """The entry of the hash at `version`, or the newest one when it is None."""

        # Under the lock because the read is short: one entry. A long read, as in rows_reply, skips it.
        with self.lock:
            return self.store.load_cnf_features(sha256, version)

    # -- lifecycle ------------------------------------------------------------

    def submit(self, kind: str, request: dict[str, Any], title: str, reuse: bool = True, tag: str | None = None) -> Job:
        """Store, list and queue a job.

        Call it off the event loop: the database can wait for seconds on another program's lock (#751),
        and an export reads its sources' rows and writes its snapshot here.

        An export returns the done export of the same data instead, unless `reuse` is False (Rerun).

        A `tag` on another kind than a benchmark raises ParamError, and so does one whose benchmarks run on
        another interpreter; no job is left behind.

        An export whose sources cannot be exported raises ParamError, and one whose snapshot cannot
        be written raises OSError; neither leaves a job behind.
        """

        if tag is not None and kind != "benchmark":
            raise ParamError({"tag": NO_TAG_KIND})
        if kind != "export":
            return self._create(kind, request, title, tag=tag)
        sources = self.export_sources(request)
        # Until the job is listed, reset_numbering must not delete its snapshot: unlisted_submits stops it.
        with self.lock:
            self.unlisted_submits += 1
        try:
            # Written before the job exists, so an export that matches a done one uses up no job number.
            snapshot, fingerprint = self._write_snapshot(sources)
            try:
                with self.lock:
                    done = self._same_export(request, fingerprint)
                if done is not None and reuse:
                    return done
                # Moved into the folder before the job is listed, so _schedule cannot start it without it.
                return self._create(kind, request, title, lambda workdir: snapshot.replace(workdir / SNAPSHOT_FILE))
            finally:
                snapshot.unlink(missing_ok=True)
        finally:
            with self.lock:
                self.unlisted_submits -= 1

    def _create(
        self, kind: str, request: dict[str, Any], title: str, prepare: Callable[[Path], object] | None = None, tag: str | None = None
    ) -> Job:
        """Store, list and queue a job; `prepare(workdir)` fills its folder before it is listed.

        A failed write raises, and the job is not listed. When its record cannot be deleted either,
        the next start shows it as interrupted.
        """

        created = now_iso()
        interpreter = recorded_interpreter(kind, request, None)
        with self.lock:
            # Refused here, a start uses up no job number; the check that counts is the one at the listing below.
            self._refuse_mixed_tag(tag, interpreter)
        stored, files = split_cnf_text(request)
        with self.lock:
            self.unlisted_submits += 1
        try:
            job_id = self.store.insert_job(
                {"kind": kind, "title": title, "status": "queued", "created_at": created, "request": stored}
            )
            workdir = self.settings.jobs_dir / str(job_id)
            # Filled before the job is listed: another thread's _schedule could start a listed job, and then
            # a failed write could not take it back (#736). Outside the lock, so a large text holds up nobody.
            try:
                self.store.update_job(job_id, workdir=str(workdir))
                if prepare is not None:
                    workdir.mkdir(parents=True, exist_ok=True)
                    prepare(workdir)
                if files:
                    try:
                        write_inputs(workdir, files)
                    except OSError:
                        # Disk full: keep the text in the database rather than lose it; full_request reads it there.
                        self.store.update_job(job_id, request=request)
                job = Job(
                    id=job_id,
                    kind=kind,
                    title=title,
                    status="queued",
                    request=without_cnf_text(request),
                    launch_request=request,
                    created_at=created,
                    workdir=workdir,
                    tag=tag,
                )
                job.logs = deque(maxlen=self.settings.log_lines_per_job)
                with self.lock:
                    if tag is not None:
                        # Another start or a tag change can have taken the tag since the first check. The tag is
                        # saved only now, so a record whose clean-up fails below never belongs to a tag group.
                        self._refuse_mixed_tag(tag, interpreter)
                        self.store.update_job(job_id, tag=tag)
                    self.jobs[job_id] = job
            except BaseException:
                shutil.rmtree(workdir, ignore_errors=True)
                try:
                    self.store.delete_job(job_id)
                except Exception as exc:  # noqa: BLE001 - the first error says why the submit failed
                    log.error("J%s: the record of a failed submit could not be deleted: %s", job_id, exc)
                raise
        finally:
            with self.lock:
                self.unlisted_submits -= 1
        self.publish_job(job)
        self._schedule()
        return job

    def _refuse_mixed_tag(self, tag: str | None, interpreter: str | None) -> None:
        """ParamError when the benchmarks of `tag` run on another interpreter. Call it under the lock,
        and make the change it allows under the same hold."""

        if tag is None:
            return
        for job in self.jobs.values():
            if job.tag == tag:
                used = recorded_interpreter(job.kind, job.request, job.environment)
                if used != interpreter:
                    name = "PyPy" if used == "pypy" else "Python"
                    raise ParamError({"tag": f'the benchmarks with the tag "{tag}" run on {name}, and one tag has one interpreter'})
                return  # one is enough: they all have the same interpreter

    def set_tag(self, job_id: int, tag: str | None) -> Job:
        """Set, change or remove (None) the tag of a finished benchmark.

        KeyError for an unknown job, RuntimeError for an active benchmark, and ParamError for another
        kind of job or when the change would mix interpreters.
        """

        with self.lock:
            job = self.jobs[job_id]
            if job.kind != "benchmark":
                raise ParamError({"tag": NO_TAG_KIND})
            if job.status in ACTIVE:
                raise RuntimeError(f"{job.label} is {job.status}: change its tag once it has finished.")
            if tag != job.tag:
                self._refuse_mixed_tag(tag, recorded_interpreter(job.kind, job.request, job.environment))
                self.store.update_job(job_id, tag=tag)  # first: when it fails, pages keep the saved tag
                job.tag = tag
                self.publish_job(job)
        return job

    def export_sources(self, request: dict[str, Any]) -> list[dict[str, Any]]:
        """The snapshot's line of each source benchmark; ParamError on "jobs" when one cannot be exported.

        The export job (submit) and the size estimate (POST /api/exports/estimate) both call it, so both
        refuse the same sources in the same words. submit can still fail later, while it writes the snapshot.
        """

        sources = []
        for job_id in request["jobs"]:
            with self.lock:
                source = self.jobs.get(job_id)
                if source is None or source.kind != "benchmark":
                    raise ParamError({"jobs": f"J{job_id} is not a benchmark job"})
                if source.status in ACTIVE:
                    raise ParamError({"jobs": f"{source.label} is {source.status}: export it once it has finished"})
                version = (source.result or {}).get("cnf_features_version")
                if version is None:
                    raise ParamError({"jobs": f"{source.label} has no CNF features: it ran before they were computed"})
                header = {"label": source.label, "id": source.id, "cnf_features_version": version, "environment": source.environment}
                title = source.title
            try:
                # With the formula texts: the zip rebuilds the cases from it, and the manifest keeps it.
                full = self.full_request(source)
            except MissingFormula as exc:
                raise ParamError({"jobs": f"{source.label}: the formula file {exc} is missing from its folder"}) from None
            if full is None:
                raise ParamError({"jobs": f"J{job_id} is not a benchmark job"})
            # The builder sends the name beside the request, so most stored requests have a blank title.
            # The manifest carries the job's title, or an import would only know the job label "J4" (#480).
            # A title the server made (DEFAULT_TITLE_PATTERN) would name an edited copy by the old case count.
            if not str(full.get("title") or "").strip() and not DEFAULT_TITLE_PATTERN.fullmatch(title):
                full = {**full, "title": title}
            sources.append({**header, "request": full})
        return sources

    def export_estimate(self, request: dict[str, Any]) -> dict[str, Any]:
        """The size of each file of an export of these benchmarks (sat_core.export.estimate_export).

        Call it off the event loop: it reads every row, in batches, so other requests go on (#629).
        """

        sources = self.export_sources(request)
        jobs: dict[int, Job] = {}

        def deleted(job_id: int) -> ParamError:
            return ParamError({"jobs": f"J{job_id} was deleted while the estimate was being made"})

        def load_rows(job_id: int) -> Iterator[dict[str, Any]]:
            try:
                jobs[job_id] = self.get(job_id)
                yield from self.rows(jobs[job_id])
            except KeyError:
                raise deleted(job_id) from None

        def load_row(job_id: int, index: int) -> dict[str, Any]:
            row = self.row(jobs[job_id], index)
            try:
                self._require_listed(jobs[job_id])  # after the read: a delete holds the lock until the rows and the job are gone
            except KeyError:
                raise deleted(job_id) from None
            assert row is not None  # rows are deleted only with their job, which is still listed
            return row

        # Each formula's entry at its benchmark's version, as the export's snapshot reads it.
        return estimate_export(sources, load_rows, load_row, self.cnf_features, request["files"])

    def _same_export(self, request: dict[str, Any], fingerprint: str) -> Job | None:
        """The done export of the same sources, files and data, if its zip is there (MUST 14). Call it under the lock.

        A done export of the same sources and files is marked outdated when its data has changed since.
        The fingerprint covers the data only; Job.outdated compares the format version of the zip.
        Exports still queued or running are not matched: two identical ones may both run.
        """

        for job in self.jobs.values():
            if job.kind != "export" or job.status != "done" or job.request != request or not job.result:
                continue
            if job.result.get("fingerprint") != fingerprint:
                self._mark_outdated(job)
            elif not job.outdated and (job.workdir / ZIP_FILE).is_file():
                return job
        return None

    def _mark_outdated(self, job: Job) -> None:
        """Store that `job`'s export no longer matches its sources. Call it under the lock."""

        if job.result is not None and not job.result.get("outdated"):
            result = {**job.result, "outdated": True}
            self.store.update_job(job.id, result=result)
            self._show_result(job, result)

    def _show_result(self, job: Job, result: dict[str, Any]) -> None:
        job.result = result
        self.publish({"type": "result", "job_id": job.id, "result": result})
        # The summary carries the outdated mark too (EXP-7): the job list updates live.
        self.publish_job(job)

    def _write_snapshot(self, sources: list[dict[str, Any]]) -> tuple[Path, str]:
        """The export job's snapshot, in a temporary file, and its fingerprint (ADR 0010).

        It holds the rows as stored and their features table entries.
        """

        def load_rows(job_id: int) -> Iterator[dict[str, Any]]:
            # One by one: a list of the rows of a very large benchmark takes hundreds of MB (#710).
            try:
                yield from self.rows(self.get(job_id))
            except KeyError:
                # Deleted since export_sources checked it: a part of its rows may be gone already.
                raise ParamError({"jobs": f"J{job_id} was deleted while the export was being created"}) from None

        def load_entry(sha256: str, version: int) -> dict[str, Any] | None:
            with self.lock:
                return self.store.load_cnf_features(sha256, version)

        self.settings.jobs_dir.mkdir(parents=True, exist_ok=True)
        # A file, not a folder, so reset_numbering leaves it; the next start deletes one left by a crash.
        handle, name = tempfile.mkstemp(prefix=SNAPSHOT_PREFIX, dir=self.settings.jobs_dir)
        os.close(handle)
        path = Path(name)
        return path, write_snapshot(path, sources, load_rows, load_entry)

    @staticmethod
    def _drop_export_leftovers(job: Job) -> None:
        """Delete the snapshot and the partial zip of an export job that ended without its own clean-up."""

        if job.kind == "export":
            for name in (SNAPSHOT_FILE, PARTIAL_ZIP):
                try:
                    (job.workdir / name).unlink(missing_ok=True)
                except OSError:
                    pass  # the next start tries again

    def _schedule(self) -> None:
        with self.lock:
            # A submit on a pool thread can outlive shutdown(), and nothing would stop its worker (#751).
            # The next start marks its job as never started.
            if self.closing:
                return
            running = sum(1 for job in self.jobs.values() if job.status in ("running", "cancelling") and job is not self._tagged)
            if self._tagged is not None:
                running += 1  # also once it is done or failed: a later untagged job must not take the slot of the next tagged one
            # By number: submits run on parallel threads, so a later job can be listed first (#751).
            for job in sorted(self.jobs.values(), key=lambda job: job.id):
                if running >= self.settings.max_parallel_jobs:
                    break
                if job.status != "queued" or (job.tag is not None and self._tagged is not None):
                    continue
                if not self._start(job):
                    # The failed job takes no slot (#136). A shortage such as EMFILE often lasts a moment:
                    # leave the rest queued and try again later, or they all fail now (#424).
                    self._arm_start_retry()
                    break
                running += 1
                if job.tag is not None:
                    self._tagged = job

    def _arm_start_retry(self) -> None:
        """Call _schedule again after START_RETRY_SECONDS: with no job running, no _finalize would (call it under the lock)."""

        if self._retry_armed or self.closing:
            return
        timer = threading.Timer(START_RETRY_SECONDS, self._retry_start)
        timer.daemon = True
        try:
            timer.start()
        except RuntimeError:
            # No thread to spare either: the event loop waits instead.
            if self.loop is None:
                return
            try:
                self.loop.call_soon_threadsafe(self.loop.call_later, START_RETRY_SECONDS, self._retry_start)
            except RuntimeError:
                return  # the loop is closed: the server ends
        self._retry_armed = True

    def _retry_start(self) -> None:
        # Runs on the timer's thread, or on the event loop when the timer could not start.
        with self.lock:
            self._retry_armed = False
            self._schedule()

    def _start(self, job: Job) -> bool:
        """Start the worker of a queued job; False when it could not start (the job is then failed)."""

        event_queue = None
        # The setup is in the try too: it fails on the same shortages (no file descriptors, disk full),
        # and an error that left _schedule kept the job queued and killed a reader thread (#424).
        # A setup error fails the job while it is still queued; the flags exist before it is running.
        try:
            job.workdir.mkdir(parents=True, exist_ok=True)
            event_queue = self.context.Queue()
            job.cancel_event = self.context.Event()
            job.skip_event = self.context.Event()
            job.process = self.context.Process(
                target=run_job,
                args=(job.kind, job.launch_request, str(job.workdir), event_queue, job.cancel_event, job.skip_event, self.machine),
                # Not a daemon: a benchmark job may start its own worker pool,
                # which daemon processes are not allowed to do. Jobs end with the
                # server anyway: shutdown() stops them, and each job watches its
                # parent (sat_core.parallel.exit_when_parent_dies).
                daemon=False,
            )
            # The Process holds it until start() sends it (and then drops its args).
            job.launch_request = None
            self._transition(job, "slot_free")
            job.started_at = now_iso()
            self._log(job, "Starting worker process...")
            self._persist(job)
            self.publish_job(job)
            job.process.start()
            # The worker has its own copy of the write end. While this one stays open, the pipe never ends, and the
            # reader waits for good on the rest of an event whose worker was terminated (#734).
            event_queue._writer.close()  # type: ignore[attr-defined]  # Queue has no public way to close one end
            job.reader = threading.Thread(target=self._reader, args=(job, event_queue), daemon=True, name=f"job-{job.id}")
            job.reader.start()
        except Exception as exc:  # noqa: BLE001
            # The worker runs when only its reader could not start (no thread to spare, #709): end it, nothing would
            # read its events. Only a started Process has a pid. No join: this runs under the lock.
            if job.process is not None and job.process.pid is not None:
                job.process.terminate()
            # Drop the Process and the reader: shutdown() joins every job that has a Process, and joining an unstarted one raises.
            job.process = job.reader = None
            job.launch_request = None
            # No reader will drain the queue: close its pipe now, on a machine that may be out of resources.
            if event_queue is not None:
                event_queue.close()
            self._transition(job, "start_failed")
            # The job folder is made in this try: the message names files without their folders (#515).
            log.error("%s: could not start a worker process: %s", job.label, exc)
            job.error = f"Could not start a worker process: {error_text(exc)}"
            job.finished_at = now_iso()
            # Logged and saved as _record_end does, or the log ends at "Starting..." and is empty after a restart (#137).
            self._log(job, job.error)
            self._log(job, f"Job {job.status}.")
            self._persist_end(job)
            self.publish_job(job)
            self._drop_export_leftovers(job)
            return False
        return True

    def _reader(self, job: Job, event_queue) -> None:
        process = job.process
        try:
            self._read_events(job, event_queue, process)
        except Exception as exc:  # noqa: BLE001 - always reach _finalize, or the job keeps its slot for good (#708)
            # Usually a failed write (a full disk, a locked database): the results have a gap, so the job fails.
            log.exception("%s: an event of the job could not be recorded", job.label)
            self._apply(job, RunEvent(EVENT_ERROR, f"The server could not record an event of this job: {error_text(exc)}"))
            process.terminate()  # nothing reads its events any more
        process.join(timeout=2)
        self._finalize(job, process.exitcode)

    def _read_events(self, job: Job, event_queue, process) -> None:
        """Apply the worker's events until its process has ended and the queue is empty.

        A tagged benchmark holds back the next one until then, and Stop does nothing on a finished job.
        So its worker gets CANCEL_GRACE_SECONDS to exit after the final event.
        """

        draining = False
        exit_by: float | None = None
        while True:
            try:
                event = event_queue.get(timeout=0.1 if draining else 0.25)
            except queue_module.Empty:
                if draining:
                    return
                # Once the process is gone: drain what it flushed before exiting.
                draining = not process.is_alive()
                if not draining and exit_by is not None and time.monotonic() > exit_by:
                    self._end_hanging_worker(job, process)
                    return
                continue
            except (EOFError, BrokenPipeError):  # Windows raises the second when the pipe had already ended
                # The worker has closed its end, which it does shortly before it exits. It keeps its slot until then.
                if exit_by is None:
                    connection.wait([process.sentinel])
                elif not connection.wait([process.sentinel], max(0.0, exit_by - time.monotonic())):
                    self._end_hanging_worker(job, process)
                return
            except OSError:  # also an event that was cut off
                return
            self._apply(job, event)  # outside the try: an OSError from a write is not a closed queue
            if exit_by is None and job is self._tagged and job.status in FINISHED:
                exit_by = time.monotonic() + CANCEL_GRACE_SECONDS

    def _end_hanging_worker(self, job: Job, process) -> None:
        with self.lock:
            self._log(job, "The worker did not exit after the end of the job; terminating it.")
        process.terminate()

    def log_snapshot(self, job: Job) -> tuple[int, list[list[str]]]:
        """The number of the first kept line, and every kept line."""
        with self.lock:
            return job.log_first, list(job.logs)

    def _log(self, job: Job, message: str) -> None:
        line = [datetime.now().strftime("%H:%M:%S"), message]
        if len(job.logs) == job.logs.maxlen:
            job.log_first += 1  # the append drops logs[0]
        job.logs.append(line)
        if self.jobs.get(job.id) is not job:
            # Deleted: its reader thread can still drain lines, and the browser would keep them
            # under a number that a later job may take (#406). publish_job has the same check.
            return
        number = job.log_first + len(job.logs) - 1
        now = time.monotonic()
        if now - job.log_window >= 1.0:
            if job.log_suppressed:
                # The notice takes the number of the last line it stands for: the line before this one.
                notice = [line[0], f"... {job.log_suppressed} more log lines (open the full log to see them)"]
                self.publish({"type": "log", "job_id": job.id, "n": number - 1, "line": notice, "synthetic": True})
            job.log_window = now
            job.log_sent = 0
            job.log_suppressed = 0
        if job.log_sent < LOG_LINES_PER_SECOND:
            job.log_sent += 1
            self.publish({"type": "log", "job_id": job.id, "n": number, "line": line})
        else:
            job.log_suppressed += 1

    def _apply(self, job: Job, event: RunEvent) -> None:
        kind = event.type
        with self.lock:
            if kind == EVENT_LOG:
                self._log(job, event.message)
                return
            if kind in (EVENT_PROGRESS, EVENT_PLAN):
                job.progress = {"current": event.current, "total": event.total, "message": event.message}
                if kind == EVENT_PLAN:
                    self._log(job, event.message)
                job.dirty = True
                return
            if kind == EVENT_ENVIRONMENT:
                # Part of the detail, not of the summary. It is published as its own
                # event: a page opened while the job was queued never fetches the
                # detail again (A38).
                # Saved first, here and below: a failed write fails the job, which must not show what a restart loses.
                self.store.update_job(job.id, environment=event.payload)
                job.environment = event.payload
                self.publish({"type": "environment", "job_id": job.id, "environment": job.environment})
                return
            if kind == EVENT_CNF_FEATURES:
                self._store_cnf_features(job, event.payload)
                return
            if kind == EVENT_INSTANCE:
                # The live event carries the features for an open Solve page; the job keeps
                # only the hash, and the features live once per formula (ADR 0011).
                features = event.payload.get("cnf_features")
                instance = {key: value for key, value in event.payload.items() if key != "cnf_features"}
                if features is not None:
                    self._store_cnf_features(job, features)
                    # The hash is the job's only way back to its features.
                    instance.setdefault("cnf_sha256", features.get("cnf_sha256"))
                self.store.update_job(job.id, instance=instance)
                job.instance = instance
                self.publish({"type": "instance", "job_id": job.id, "instance": event.payload})
                return
            if kind == EVENT_RESULT:
                result = event.payload
                if job.kind == "export" and any(source not in self.jobs for source in job.request["jobs"]):
                    # A source was deleted while the export ran: delete() found no result to mark.
                    result = {**result, "outdated": True}
                self.store.update_job(job.id, result=result)
                job.result = result
                self.publish({"type": "result", "job_id": job.id, "result": job.result})
                job.dirty = True
                return
            if kind == EVENT_ROW:
                row = event.payload["row"]
                # Stored before it is counted or published: rows() reads the store only.
                self.store.add_row(job.id, row["index"], row)
                job.row_count += 1
                if event.total:
                    job.progress = {"current": event.current, "total": event.total, "message": f"{event.current}/{event.total} runs"}
                self.publish({"type": "row", "job_id": job.id, "row": row})
                job.dirty = True
                return
            if kind == EVENT_ERROR:
                job.terminal_seen = True
                if "traceback" in event.payload:
                    # The message names files without their folders (#501); the server's console gets the full text.
                    log.error("%s failed:\n%s", job.label, event.payload["traceback"].rstrip())
                # A job that already finished stays as it is; the message is
                # still logged.
                if self._transition(job, "error_event"):
                    job.error = event.message
                    job.errors = event.payload.get("errors")
                self._log(job, f"ERROR: {event.message}")
                return
            if kind == EVENT_CANCELLED:
                # Sent by benchmarks when they stop, and by the job wrapper at the end.
                job.terminal_seen = True
                self._transition(job, "cancelled_event")
                self._log(job, event.message or "Cancelled.")
                return
            if kind == EVENT_DONE:
                job.terminal_seen = True
                self._transition(job, "done_event")
                return

    def _store_cnf_features(self, job: Job, features: dict[str, Any]) -> None:
        # Features with no hash (the computation failed or stopped before it) have no key.
        if not features.get("cnf_sha256"):
            return
        try:
            self.store.add_cnf_features(features, now_iso())
        except Exception as exc:  # noqa: BLE001 - a full disk or a locked database must not stop the job
            # The job keeps the hash; a later job with the same formula can store the entry.
            self._log(job, f"CNF features not stored: {type(exc).__name__}: {exc}")

    def _finalize(self, job: Job, exitcode: int | None) -> None:
        with self.lock:
            if self._tagged is job:
                self._tagged = None
            if self.jobs.get(job.id) is not job:
                # Deleted after its done event, before its worker exited (#365): nothing to record.
                job.process = None
            else:
                self._record_end(job, exitcode)
        # A worker terminated after a Stop, or killed, did not delete them itself.
        self._drop_export_leftovers(job)
        self._schedule()

    def _record_end(self, job: Job, exitcode: int | None) -> None:
        # Call under self.lock.
        if self.closing and self._transition(job, "server_stopping"):
            job.error = "The server stopped while this job was running."
        # A stopped job ends cancelled, a worker that died without a final
        # event ends failed (the lifecycle decides which).
        if self._transition(job, "process_exited", terminal_seen=job.terminal_seen) and job.status == "failed":
            job.error = f"The worker process stopped unexpectedly (exit code {exitcode})."
        if job.status == "done" and job.progress.get("total"):
            job.progress = {**job.progress, "current": job.progress["total"]}
        job.finished_at = now_iso()
        # Held-back lines wait for a later line to open a new window, and none follows the end (#419).
        # A new window now publishes their notice and the final line.
        job.log_window = 0.0
        self._log(job, f"Job {job.status}.")
        self._persist_end(job)
        job.process = None
        self.publish_job(job)

    # -- actions --------------------------------------------------------------

    def cancel(self, job_id: int) -> Job:
        job = self.get(job_id)
        with self.lock:
            if not self._transition(job, "stop"):
                return job
            if job.status == "cancelled":
                job.launch_request = None  # never started: drop its CNF texts from memory too
                job.finished_at = now_iso()
                self._log(job, "Cancelled before it started.")
                self._persist_end(job)  # never raises: open pages must still see the end (#732)
                self.publish_job(job)
                self._drop_export_leftovers(job)
                return job
            job.cancel_event.set()
            self._log(job, "Cancel requested; stopping at the next solver checkpoint.")
            self.publish_job(job)
            process = job.process

        def force_stop(reason: str = "The worker did not stop in time") -> None:
            # Runs on the timer's thread: _log changes the log counters the
            # reader thread changes under the same lock (A40).
            with self.lock:
                # The sentinel shows an exit without reaping the child. is_alive() calls waitpid, which
                # says True when the reader thread or a start() reaps the same child at once (#138).
                if process is None or connection.wait([process.sentinel], 0):
                    return
                # Once _record_end has run (the reader's join timed out), the log is saved and a
                # line now would show live but not after a reload; the worker is still ended (#138).
                if job.process is process:
                    self._log(job, f"{reason}; terminating it.")
            process.terminate()

        timer = threading.Timer(CANCEL_GRACE_SECONDS, force_stop)
        timer.daemon = True
        try:
            timer.start()
        except RuntimeError as exc:
            # No thread to spare, and a wait here would block the event loop: end the worker now (#726).
            force_stop(f"The worker gets no time to stop by itself ({error_text(exc)})")
        return job

    def skip(self, job_id: int) -> Job:
        job = self.get(job_id)
        with self.lock:
            if job.kind == "benchmark" and job.status == "running" and job.skip_event is not None:
                job.skip_event.set()
                self._log(job, "Skip requested; the current case will be marked SKIPPED.")
        return job

    def delete(self, job_id: int) -> None:
        with self.lock:
            # Looked up under the lock: a second delete of the same job raises KeyError (#362).
            job = self.jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            if job.status in ("running", "cancelling"):
                raise RuntimeError("Cancel the job before deleting it.")
            outdated = {
                export.id: {**export.result, "outdated": True}
                for export in self.jobs.values()
                if export.kind == "export" and job_id in export.request["jobs"] and export.result and not export.result.get("outdated")
            }
            # First, and under the lock: when it fails, the job stays listed and the user can try again (#733).
            try:
                self.store.delete_job(job_id, outdated)
            except Exception as exc:
                if job.status not in FINISHED or not disk_full(exc):
                    raise
                # SQLite needs free space to delete too: the files of the job, which go anyway, can make it.
                shutil.rmtree(job.workdir, ignore_errors=True)
                self.store.delete_job(job_id, outdated)
            del self.jobs[job_id]
            for export_id, result in outdated.items():
                self._show_result(self.jobs[export_id], result)
        shutil.rmtree(job.workdir, ignore_errors=True)
        self.publish({"type": "deleted", "job_id": job_id})

    def reset_numbering(self) -> None:
        """Start job numbers from J1 again; refused while any job exists."""

        with self.lock:
            if self.jobs or self.unlisted_submits:
                raise RuntimeError("Delete every job first: numbers restart only when the job list is empty.")
            # Leftover folders (a delete that could not remove its folder)
            # would otherwise end up inside the new J1, J2, ...
            if self.settings.jobs_dir.is_dir():
                for child in self.settings.jobs_dir.iterdir():
                    if child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
            if not self.store.reset_numbering():
                raise RuntimeError("A job was started meanwhile; numbers were not reset.")
        # Published first: a job submitted during the compaction must reach the browsers after
        # the reset, or their numbering_reset handler would drop it from their caches.
        self.publish({"type": "numbering_reset"})
        # The deleted jobs' space goes back to the disk (#259). Outside self.lock, but every
        # Store call waits for it, and with them the threads that hold self.lock meanwhile.
        self.store.compact()

    def clear_finished(self, kinds: list[str] | None = None, ids: list[int] | None = None) -> list[int]:
        """Delete the finished jobs of `kinds`, only those in `ids` when given; return the deleted ids.

        An id that is active, unknown or already deleted is skipped (#367). On a full disk, a job that
        cannot be deleted does not stop the others: they can free space. RuntimeError at the end names
        the jobs that stayed (#733).
        """
        wanted = None if ids is None else set(ids)
        with self.lock:
            chosen = [
                job.id
                for job in self.jobs.values()
                if job.status in FINISHED and (not kinds or job.kind in kinds) and (wanted is None or job.id in wanted)
            ]
        deleted: list[int] = []
        failure: Exception | None = None
        pending = chosen
        while pending:
            before = len(deleted)
            stayed = []
            for position, job_id in enumerate(pending):
                try:
                    self.delete(job_id)
                except KeyError:
                    continue  # another request deleted it meanwhile
                except Exception as exc:  # noqa: BLE001 - the reply says why
                    failure = exc
                    if not disk_full(exc):
                        stayed += pending[position:]  # on a locked database, each try waits for seconds under the lock
                        break
                    stayed.append(job_id)
                else:
                    deleted.append(job_id)
            pending = stayed
            # Only the space that a deleted job freed makes another round worth it.
            if len(deleted) == before or not disk_full(failure):
                break
        if failure is not None and pending:
            names = ", ".join(f"J{job_id}" for job_id in pending)
            raise RuntimeError(f"{len(deleted)} jobs deleted; {names} could not be deleted: {error_text(failure)}") from failure
        return deleted

    def shutdown(self) -> None:
        """Stop running jobs (they become "interrupted") and wait for their readers."""

        self.closing = True
        with self.lock:
            # The flags first: on a locked database, each save below can wait for seconds.
            running = [job for job in self.jobs.values() if job.process is not None]
            for job in running:
                if job.cancel_event is not None:
                    job.cancel_event.set()
            for job in self.jobs.values():
                if job.status == "queued":
                    self._transition(job, "server_stopping")
                    job.error = NEVER_STARTED
                    self._persist_end(job)  # never raises: the running jobs must still be stopped (#727)
                elif job.end_unsaved:
                    self._log(job, "The server tries again to save the end of this job.")
                    self._persist_end(job)
        deadline = time.monotonic() + 2
        for job in running:
            process = job.process
            if process is not None:
                process.join(timeout=max(0.0, deadline - time.monotonic()))
                if process.is_alive():
                    process.terminate()
        for job in running:
            if job.reader is not None:
                job.reader.join(timeout=5)
