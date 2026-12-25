"""
SQLite persistence for jobs, benchmark rows and CNF features.

Jobs survive a server restart: the job list, requests, encoded-instance
summaries, results, the tail of each log and every benchmark row are kept in
output/wizsat.db, with the CNF features of each formula met (ADR 0011). Large files (the CNF, the model) live in the job's folder.
The store is used from several threads, so one connection is shared behind a
lock.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import sqlite3
import threading
from typing import Any, Iterator, Sequence


log = logging.getLogger(__name__)

# Rows read per turn of the store's lock (Store.row_texts).
ROW_BATCH = 1000

JSON_COLUMNS = ("request", "progress", "instance", "result", "errors", "logs", "environment")
# Columns added after the first release. CREATE TABLE IF NOT EXISTS leaves an
# existing table as it is, so these are added with ALTER TABLE when missing;
# the jobs of an older database read NULL there. CREATE TABLE keeps the first
# schema, so a new database takes the same path and the migration always runs.
ADDED_COLUMNS = {"environment": "TEXT", "tag": "TEXT"}
COLUMNS = (
    "kind",
    "title",
    "status",
    "created_at",
    "started_at",
    "finished_at",
    "request",
    "progress",
    "instance",
    "result",
    "error",
    "errors",
    "logs",
    "workdir",
    "environment",
    "tag",
)


def vacuum(db: sqlite3.Connection) -> None:
    """
    Give the space of deleted data back to the disk; what is stored stays the same.

    SQLite keeps deleted pages inside the file as free pages, so the file never
    shrinks on its own (#259). VACUUM rewrites it without them. In WAL mode the
    rewritten pages go to the WAL first; the checkpoint copies them back,
    truncates the database file and empties the WAL. Both callers hold the only
    lock on the file, so nothing keeps the checkpoint from finishing.
    """

    if db.execute("PRAGMA freelist_count").fetchone()[0] == 0:
        return  # nothing to free; VACUUM would rewrite the whole file for no gain
    db.execute("VACUUM")
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


_PARAMS_KEY = '"params": '
_decode_at = json.JSONDecoder().raw_decode


def stored_params(text: str) -> dict[str, Any]:
    """
    The "params" of a stored row, without parsing the rest of it: about ten times faster (#624).

    add_row writes the text with json.dumps, which escapes a quote inside a string. So the
    first unescaped key is the row's own, as the fields before it hold no objects.
    """

    at = text.find(_PARAMS_KEY)
    return _decode_at(text, at + len(_PARAMS_KEY))[0] if at >= 0 else json.loads(text).get("params", {})


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._closed = False
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=0.5)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            # No other program can lock or read the file until close(): a lock of one made each write wait 5 s (ADR 0027).
            # timeout=0.5: enough for a program that is just closing, and a start that fails does so before the
            # launcher opens the browser (1.5 s), unless the PyPy probe is slow.
            try:
                self._db.execute("PRAGMA locking_mode=EXCLUSIVE")
                self._db.execute("PRAGMA journal_mode=WAL")
            except BaseException:
                self._db.close()
                raise
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT,
                    started_at TEXT,
                    finished_at TEXT,
                    request TEXT,
                    progress TEXT,
                    instance TEXT,
                    result TEXT,
                    error TEXT,
                    errors TEXT,
                    logs TEXT,
                    workdir TEXT
                )
                """
            )
            self._add_missing_columns()
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS rows (
                    job_id INTEGER NOT NULL,
                    idx INTEGER NOT NULL,
                    data TEXT NOT NULL,
                    PRIMARY KEY (job_id, idx)
                )
                """
            )
            # One entry per formula and features version, shared by every job that met the
            # formula, so deleting a job leaves it (ADR 0011). `data` is the cnf_features JSON.
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS cnf_features (
                    sha256 TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    data TEXT NOT NULL,
                    created_at TEXT,
                    PRIMARY KEY (sha256, version)
                )
                """
            )

    def _job_columns(self) -> set[str]:
        return {record["name"] for record in self._db.execute("PRAGMA table_info(jobs)")}

    def _add_missing_columns(self) -> None:
        for name, sql_type in ADDED_COLUMNS.items():
            if name in self._job_columns():
                continue
            try:
                self._db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {sql_type}")
            except sqlite3.OperationalError as exc:
                # A full disk: the server must start, or nobody can delete jobs to free space (#735).
                # Until a start adds the column, reads give no value and only a write to it fails.
                log.error("The database column %s could not be added; the next start tries again: %s", name, exc)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._db.close()

    def _execute(self, sql: str, parameters=()) -> sqlite3.Cursor | None:
        """Run a statement under the lock; writes after close() are ignored."""

        with self._lock:
            if self._closed:
                return None
            return self._db.execute(sql, parameters)

    @staticmethod
    def _encode(name: str, value: Any) -> Any:
        return json.dumps(value) if name in JSON_COLUMNS and value is not None else value

    def insert_job(self, values: dict[str, Any]) -> int:
        names = [name for name in COLUMNS if name in values]
        placeholders = ", ".join("?" for _ in names)
        cursor = self._execute(
            f"INSERT INTO jobs ({', '.join(names)}) VALUES ({placeholders})",
            [self._encode(name, values[name]) for name in names],
        )
        if cursor is None:
            raise RuntimeError("the job store is closed")
        assert cursor.lastrowid is not None  # set by every INSERT
        return cursor.lastrowid

    def update_job(self, job_id: int, **values: Any) -> None:
        if not values:
            return
        names = [name for name in values if name in COLUMNS]
        assignments = ", ".join(f"{name} = ?" for name in names)
        self._execute(
            f"UPDATE jobs SET {assignments} WHERE id = ?",
            [self._encode(name, values[name]) for name in names] + [job_id],
        )

    def tag_jobs(self, job_ids: list[int], tag: str, untagged: Sequence[int] = ()) -> None:
        """Save the tag of these jobs and remove the tag of the `untagged` ones: all of it or nothing.

        One statement, and SQLite runs a statement outside BEGIN as one transaction.
        """

        def marks(ids: Sequence[int]) -> str:
            return ", ".join("?" for _ in ids)

        self._execute(
            f"UPDATE jobs SET tag = CASE WHEN id IN ({marks(job_ids)}) THEN ? END WHERE id IN ({marks([*job_ids, *untagged])})",
            [*job_ids, tag, *job_ids, *untagged],
        )

    def add_row(self, job_id: int, index: int, data: dict[str, Any]) -> None:
        self._execute(
            "INSERT OR REPLACE INTO rows (job_id, idx, data) VALUES (?, ?, ?)",
            (job_id, index, json.dumps(data)),
        )

    def add_cnf_features(self, features: dict[str, Any], created_at: str) -> bool:
        """
        Keep one entry per hash and version; True when this call wrote it.

        A stored entry stays, unless it holds an error and the new one does not:
        then the new one replaces it (plan cnf-features, MUST 13). The store's
        lock keeps another thread from writing between the read and the write.
        """

        key = (features["cnf_sha256"], features["version"])
        with self._lock:
            if self._closed:
                return False
            self._db.execute("BEGIN IMMEDIATE")
            try:
                stored = self._db.execute(
                    "SELECT data FROM cnf_features WHERE sha256 = ? AND version = ?", key
                ).fetchone()
                write = stored is None or (
                    json.loads(stored["data"]).get("error") is not None and features.get("error") is None
                )
                if write:
                    self._db.execute(
                        "INSERT OR REPLACE INTO cnf_features (sha256, version, data, created_at) VALUES (?, ?, ?, ?)",
                        (*key, json.dumps(features), created_at),
                    )
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
        return write

    def load_cnf_features(self, sha256: str, version: int | None = None) -> dict[str, Any] | None:
        """The entry of the hash at `version`, or of the highest version stored when it is None; None when there is none."""

        with self._lock:
            if self._closed:  # a read racing the server's shutdown answers "none", not a 500
                return None
            record = self._db.execute(
                "SELECT data FROM cnf_features WHERE sha256 = ? AND (? IS NULL OR version = ?) ORDER BY version DESC LIMIT 1",
                (sha256, version, version),
            ).fetchone()
        return json.loads(record["data"]) if record else None

    def load_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            records = self._db.execute("SELECT * FROM jobs ORDER BY id").fetchall()
        jobs = []
        for record in records:
            job = dict(record)
            for name in JSON_COLUMNS:
                if job.get(name) is not None:
                    job[name] = json.loads(job[name])
            jobs.append(job)
        return jobs

    def load_request(self, job_id: int) -> dict[str, Any] | None:
        with self._lock:
            record = self._db.execute("SELECT request FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return json.loads(record["request"]) if record and record["request"] is not None else None

    def row_texts(self, job_id: int) -> Iterator[list[str]]:
        """
        The stored JSON text of each row in index order, in batches of ROW_BATCH.

        The lock is free between two batches, so a read of many rows does not hold up
        add_row, and with it every thread that waits for JobManager.lock (#620). A row stored
        during the read is in the result only when its index is after the last one read.
        """

        last = -1
        while True:
            with self._lock:
                records = self._db.execute(
                    "SELECT idx, data FROM rows WHERE job_id = ? AND idx > ? ORDER BY idx LIMIT ?", (job_id, last, ROW_BATCH)
                ).fetchall()
            if not records:
                return
            last = records[-1]["idx"]
            yield [record["data"] for record in records]

    def load_row(self, job_id: int, index: int) -> dict[str, Any] | None:
        """One row by its index, through the (job_id, idx) key: no other row is read."""

        with self._lock:
            record = self._db.execute("SELECT data FROM rows WHERE job_id = ? AND idx = ?", (job_id, index)).fetchone()
        return None if record is None else json.loads(record["data"])

    def row_counts(self) -> dict[int, int]:
        with self._lock:
            records = self._db.execute("SELECT job_id, COUNT(*) AS n FROM rows GROUP BY job_id").fetchall()
        return {record["job_id"]: record["n"] for record in records}

    def delete_job(self, job_id: int, results: dict[int, dict[str, Any]] | None = None) -> bool:
        """Delete a job with its rows, and save the new `results` of other jobs (its exports): all of it or nothing.

        False after close(): the job stays.
        """

        with self._lock:
            if self._closed:
                return False
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute("DELETE FROM rows WHERE job_id = ?", (job_id,))
                self._db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
                for other_id, result in (results or {}).items():
                    self._db.execute("UPDATE jobs SET result = ? WHERE id = ?", (json.dumps(result), other_id))
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
        return True

    def reset_numbering(self) -> bool:
        """
        Make the next job J1 again, but only while there are no jobs at all.

        AUTOINCREMENT never reuses an id on its own, so a deleted job's number
        cannot come back while any job exists. The check and the reset run
        under one lock, so a job inserted concurrently either comes first (and
        the reset is refused) or gets id 1.
        """
        with self._lock:
            if self._closed:
                return False
            if self._db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]:
                return False
            self._db.execute("DELETE FROM rows")
            self._db.execute("DELETE FROM sqlite_sequence WHERE name = 'jobs'")
            return True

    def compact(self) -> None:
        """
        Shrink the file to what is stored (vacuum); other store calls wait meanwhile.

        Best effort: a failure (a full disk) leaves the
        file as large as it was, which is logged, never raised.
        """

        with self._lock:
            if self._closed:
                return
            try:
                vacuum(self._db)
            except sqlite3.Error as exc:
                log.warning("Could not compact the database: %s", exc)
