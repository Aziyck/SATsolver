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
from datetime import datetime
import json
import logging
import multiprocessing as mp
from multiprocessing import connection
import queue as queue_module
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

from sat_core.environment import machine_facts
from sat_core.export import SNAPSHOT_FILE, ZIP_FILE, csv_columns, csv_pieces
from sat_core.jobs import error_text, recorded_interpreter, run_job, with_recorded_options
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
from sat_web import export_snapshot
from sat_web.config import Settings
from sat_web.formula_files import split_cnf_text, with_cnf_text, without_cnf_text, write_inputs
from sat_web.job import Job
from sat_web.lifecycle import ACTIVE, FINISHED, Happening, next_status
from sat_web.store import Store, stored_params

log = logging.getLogger(__name__)


CANCEL_GRACE_SECONDS = 3.0
# After a failed worker start, the queue is tried again this much later (#424).
START_RETRY_SECONDS = 5.0
NEVER_STARTED = "The server stopped before this job started."
NO_TAG_KIND = "only a benchmark can have a tag"
LOG_LINES_PER_SECOND = 60
LOG_TAIL_STORED = 1000
SUMMARY_INTERVAL = 0.2


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def disk_full(exc: BaseException | None) -> bool:
    """SQLite found no room. It says "disk I/O error" when a quota is used up, or when it cannot make its
    own files. The text is compared because Python 3.10 gives no error code."""

    return isinstance(exc, sqlite3.OperationalError) and any(text in str(exc) for text in ("disk is full", "disk I/O error"))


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
                    # The next start marks the job again. No more tries: they would fail the same way.
                    writable = False
                    log.error("J%s: the interrupted status could not be saved: %s", record["id"], exc)
            job = Job(
                id=record["id"],
                kind=record["kind"],
                title=record["title"],
                status=status,
                request=with_recorded_options(record["kind"], without_cnf_text(record.get("request") or {})),
                created_at=record.get("created_at") or "",
                # Not the workdir column of an older database: in a copied or moved data folder it names the old place (#804).
                workdir=self.settings.jobs_dir / str(record["id"]),
                started_at=record.get("started_at"),
                finished_at=record.get("finished_at"),
                progress=record.get("progress") or {"current": None, "total": None, "message": ""},
                instance=record.get("instance"),
                # A solve job's result names its solver and options as the request does, and its Settings tab shows these.
                result=record.get("result") and with_recorded_options(record["kind"], record["result"]),
                error=error,
                errors=record.get("errors"),
                environment=record.get("environment"),
                tag=record.get("tag"),
                row_count=counts.get(record["id"], 0),
            )
            job.logs = deque(record.get("logs") or [], maxlen=self.settings.log_lines_per_job)
            # A worker that died or was terminated left them; a half-written zip is never served.
            export_snapshot._drop_export_leftovers(job)
            self.jobs[job.id] = job
        # Snapshots of a "Start export" that a crash interrupted before its job was created.
        for leftover in self.settings.jobs_dir.glob(export_snapshot.SNAPSHOT_PREFIX + "*"):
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

        job.end_unsaved = False
        try:
            self._persist(job, logs=list(job.logs)[-LOG_TAIL_STORED:])
        except Exception as exc:  # noqa: BLE001
            job.end_unsaved = True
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

        stored = self.store.load_request(job.id)
        return None if stored is None else with_recorded_options(job.kind, stored)

    def require_listed(self, job: Job) -> None:
        """KeyError once the job is deleted. Rows are read in batches, so a delete, or a new job that takes
        the number after a restart of the numbering, would leave a part of them that looks complete."""

        if self.get(job.id) is not job:
            raise KeyError(job.id)

    def _listed_texts(self, job: Job) -> Iterator[list[str]]:
        """Store.row_texts, or KeyError once the job is deleted. In the middle of a streamed reply the
        error breaks the connection, so the client sees a failed request."""

        for batch in self.store.row_texts(job.id):
            self.require_listed(job)
            yield batch
        self.require_listed(job)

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

    def submit(self, kind: str, request: dict[str, Any], title: str, tag: str | None = None, rerun_of: Job | None = None) -> Job:
        """Store, list and queue a job.

        Call it off the event loop: a write can wait for a slow disk (#751),
        and an export reads its sources' rows and writes its snapshot here.

        An export returns the done export of the same data instead, unless it is a Rerun.

        `rerun_of` is the job that a Rerun repeats. With a `tag`, that job gives its tag to the new one:
        ParamError when it has the tag no more.

        A `tag` on another kind than a benchmark raises ParamError, and so does one whose benchmarks run on
        another interpreter; no job is left behind.

        An export whose sources cannot be exported raises ParamError, and one whose snapshot cannot
        be written raises OSError; neither leaves a job behind.
        """

        if tag is not None and kind != "benchmark":
            raise ParamError({"tag": NO_TAG_KIND})
        if kind != "export":
            return self._create(kind, request, title, tag=tag, rerun_of=() if rerun_of is None else (rerun_of,))
        sources = export_snapshot.export_sources(self, request)
        # Until the job is listed, reset_numbering must not delete its snapshot: unlisted_submits stops it.
        with self.lock:
            self.unlisted_submits += 1
        try:
            # Written before the job exists, so an export that matches a done one uses up no job number.
            snapshot, fingerprint = export_snapshot._write_snapshot(self, sources)
            try:
                with self.lock:
                    done = self._same_export(request, fingerprint)
                if done is not None and rerun_of is None:
                    return done
                # Moved into the folder before the job is listed, so _schedule cannot start it without it.
                return self._create(kind, request, title, lambda workdir: snapshot.replace(workdir / SNAPSHOT_FILE))
            finally:
                snapshot.unlink(missing_ok=True)
        finally:
            with self.lock:
                self.unlisted_submits -= 1

    def submit_group(self, tag: str, starts: list[tuple[dict[str, Any], str]], rerun_of: Sequence[Job] = ()) -> list[Job]:
        """Store, list and queue a benchmark with `tag` for each (request, title), all of them or none.

        The requests all name the same interpreter. ParamError when the benchmarks of `tag` run on another
        one. Call it off the event loop, as submit().

        The benchmarks in `rerun_of` give `tag` to the new ones. ParamError when one of them has it no more.
        """

        return self._create_all("benchmark", starts, tag=tag, rerun_of=rerun_of)

    def unfinished(self, tag: str) -> list[Job]:
        """The benchmarks of `tag` that Rerun unfinished runs again, by job number.

        ParamError while one is being stopped: it is unfinished in a moment, and would be left out unseen.
        """

        with self.lock:
            for job in self.jobs.values():
                if job.tag == tag and job.status == "cancelling":
                    raise ParamError({"tag": f"{job.label} is still being stopped: try again in a moment"})
            return sorted(
                (job for job in self.jobs.values() if job.tag == tag and job.status in FINISHED and job.status != "done"),
                key=lambda job: job.id,
            )

    def _create(
        self,
        kind: str,
        request: dict[str, Any],
        title: str,
        prepare: Callable[[Path], object] | None = None,
        tag: str | None = None,
        rerun_of: Sequence[Job] = (),
    ) -> Job:
        """_create_all for one job."""

        [job] = self._create_all(kind, [(request, title)], prepare, tag, rerun_of)
        return job

    def _create_all(
        self,
        kind: str,
        starts: list[tuple[dict[str, Any], str]],
        prepare: Callable[[Path], object] | None = None,
        tag: str | None = None,
        rerun_of: Sequence[Job] = (),
    ) -> list[Job]:
        """Store, list and queue a job for each (request, title); `prepare(workdir)` fills a folder before its job is listed.

        A failed write raises, and none of the jobs is listed. When a record cannot be deleted either,
        the next start shows it as interrupted.
        """

        created = now_iso()
        interpreter = recorded_interpreter(kind, starts[0][0], None)
        with self.lock:
            # Refused here, a start uses up no job number; the check that counts is the one at the listing below.
            self._refuse_mixed_tag(tag, interpreter)
        with self.lock:
            self.unlisted_submits += 1
        made: list[int] = []
        jobs: list[Job] = []
        # Filled before a job is listed, and all of them before the first one is: another thread's _schedule could
        # start a listed job, and then a failed write could not take it back (#736). Outside the lock, so a large
        # text holds up nobody.
        try:
            for request, title in starts:
                stored, files = split_cnf_text(request)
                job_id = self.store.insert_job(
                    {"kind": kind, "title": title, "status": "queued", "created_at": created, "request": stored}
                )
                made.append(job_id)
                workdir = self.settings.jobs_dir / str(job_id)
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
                )
                job.logs = deque(maxlen=self.settings.log_lines_per_job)
                jobs.append(job)
            with self.lock:
                if tag is not None:
                    if any(self.jobs.get(old.id) is not old or old.tag != tag for old in rerun_of):
                        # Another Rerun, a tag change or a delete came first: this one would make a second copy.
                        raise ParamError({"tag": f'the benchmarks with the tag "{tag}" changed meanwhile: look at them and try again'})
                    # Another start or a tag change can have taken the tag since the first check. The tag is
                    # saved only now, so a record whose clean-up fails below never belongs to a tag group.
                    self._refuse_mixed_tag(tag, interpreter)
                    self.store.tag_jobs(made, tag, untagged=[old.id for old in rerun_of])
                    for job in jobs:
                        job.tag = tag
                    for old in rerun_of:
                        old.tag = None
                        self.publish_job(old)
                self.jobs.update((job.id, job) for job in jobs)
        except BaseException:
            for job_id in made:
                folder = self.settings.jobs_dir / str(job_id)
                try:
                    try:
                        deleted = self.store.delete_job(job_id)
                    except Exception as exc:
                        if not disk_full(exc):
                            raise
                        shutil.rmtree(folder, ignore_errors=True)  # its files can make the space, as in delete()
                        deleted = self.store.delete_job(job_id)
                    if deleted:  # a record that stays (the server stops) keeps its formula files
                        shutil.rmtree(folder, ignore_errors=True)
                except Exception as exc:  # noqa: BLE001 - the first error says why the submit failed
                    log.error("J%s: the record of a failed submit could not be deleted: %s", job_id, exc)
            raise
        finally:
            with self.lock:
                self.unlisted_submits -= 1
        for job in jobs:
            self.publish_job(job)
        self._schedule()
        return jobs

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
        # A setup error fails the job while it is still queued; the cancel flag and the skip time exist before it is running.
        try:
            job.workdir.mkdir(parents=True, exist_ok=True)
            event_queue = self.context.Queue()
            job.cancel_event = self.context.Event()
            # No lock: one aligned 8-byte number is never half written, and a worker that is terminated
            # while it holds a lock would block skip(), which holds JobManager.lock.
            job.skip_time = self.context.Value("d", 0.0, lock=False)
            job.process = self.context.Process(
                target=run_job,
                args=(job.kind, job.launch_request, str(job.workdir), event_queue, job.cancel_event, job.skip_time, self.machine),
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
            export_snapshot._drop_export_leftovers(job)
            return False
        return True

    def _reader(self, job: Job, event_queue) -> None:
        process = job.process
        try:
            self._read_events(job, event_queue, process)
        except Exception as exc:  # noqa: BLE001 - always reach _finalize, or the job keeps its slot for good (#708)
            # Usually a failed write (a full disk): the results have a gap, so the job fails.
            log.exception("%s: an event of the job could not be recorded", job.label)
            self._apply(job, RunEvent(EVENT_ERROR, f"The server could not record an event of this job: {error_text(exc)}"))
            process.terminate()  # nothing reads its events any more
        process.join(timeout=2)
        self._finalize(job, process.exitcode)

    def _read_events(self, job: Job, event_queue, process) -> None:
        """Apply the worker's events until its process has ended and the queue is empty.

        The job gets its end time only then, a tagged benchmark holds back the next one until then, and Stop
        does nothing on a finished job. So the worker gets CANCEL_GRACE_SECONDS to exit after the final event.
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
            if exit_by is None and job.status in FINISHED:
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
                try:
                    self.store.update_job(job.id, instance=instance)
                except Exception as exc:  # noqa: BLE001
                    if not job.answered:
                        raise
                    # The second one of a solve job, with the simplified formula: the answer is saved, so the job goes on.
                    self._log(job, f"The simplified formula cannot be shown: {error_text(exc)}")
                    return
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
                # Sent once, by the job wrapper at the end (execute_job).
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
        except Exception as exc:  # noqa: BLE001 - a full disk must not stop the job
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
        export_snapshot._drop_export_leftovers(job)
        self._schedule()

    def _record_end(self, job: Job, exitcode: int | None) -> None:
        # Call under self.lock.
        if job.answered and job.status == "running":
            # Its run is complete, and nobody pressed Stop: a kill or a shutdown cut off only the simplified formula for the page.
            self._transition(job, "done_event")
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
                export_snapshot._drop_export_leftovers(job)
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

    def stop_group(self, tag: str) -> list[Job]:
        """Stop the running benchmark of `tag` and cancel the waiting ones; return them by job number.

        Call it off the event loop: each cancelled one is a write.
        """

        # One hold for all of them: between two, the running one could end and the queue start the next one of the tag.
        # shortcut: one write for each waiting one, while every other request waits; one transaction if large groups on a slow disk need it.
        with self.lock:
            active = sorted((job for job in self.jobs.values() if job.tag == tag and job.status in ACTIVE), key=lambda job: job.id)
            return [self.cancel(job.id) for job in active]

    def skip(self, job_id: int) -> Job:
        # Before the wait for the lock: a case that starts during the wait is not the one the user meant (#850).
        pressed = time.perf_counter()
        job = self.get(job_id)
        with self.lock:
            if job.kind == "benchmark" and job.status == "running" and job.skip_time is not None:
                job.skip_time.value = pressed
                self._log(job, "Skip requested; the unfinished runs of the cases that have already started will be marked SKIPPED.")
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
                        stayed += pending[position:]  # the others would fail the same way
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
            # The cancel flags first: on a slow disk, each save below can take a while.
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
