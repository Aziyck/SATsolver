"""
What an export reads before its job exists: the check of its sources, its size estimate and its snapshot (ADR 0010).

Every function uses only public members of JobManager. What changes the job list stays there.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

from sat_core.benchmark import DEFAULT_TITLE_PATTERN
from sat_core.export import PARTIAL_ZIP, SNAPSHOT_FILE, estimate_export, write_snapshot
from sat_core.params import ParamError
from sat_web.formula_files import MissingFormula
from sat_web.job import Job
from sat_web.lifecycle import ACTIVE

if TYPE_CHECKING:
    from sat_web.manager import JobManager

# An export's snapshot while "Start export" looks for a done export of the same data: a file in the jobs folder.
SNAPSHOT_PREFIX = ".export-snapshot-"


def export_sources(manager: JobManager, request: dict[str, Any]) -> list[dict[str, Any]]:
    """The snapshot's line of each source benchmark; ParamError on "jobs" when one cannot be exported.

    The export job (submit) and the size estimate (POST /api/exports/estimate) both call it, so both
    refuse the same sources in the same words. submit can still fail later, while it writes the snapshot.
    """

    sources = []
    for job_id in request["jobs"]:
        with manager.lock:
            source = manager.jobs.get(job_id)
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
            full = manager.full_request(source)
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


def export_estimate(manager: JobManager, request: dict[str, Any]) -> dict[str, Any]:
    """The size of each file of an export of these benchmarks (sat_core.export.estimate_export).

    Call it off the event loop: it reads every row, in batches, so other requests go on (#629).
    """

    sources = export_sources(manager, request)
    jobs: dict[int, Job] = {}

    def deleted(job_id: int) -> ParamError:
        return ParamError({"jobs": f"J{job_id} was deleted while the estimate was being made"})

    def load_rows(job_id: int) -> Iterator[dict[str, Any]]:
        try:
            jobs[job_id] = manager.get(job_id)
            yield from manager.rows(jobs[job_id])
        except KeyError:
            raise deleted(job_id) from None

    def load_row(job_id: int, index: int) -> dict[str, Any]:
        row = manager.row(jobs[job_id], index)
        try:
            manager.require_listed(jobs[job_id])  # after the read: a delete holds the lock until the rows and the job are gone
        except KeyError:
            raise deleted(job_id) from None
        assert row is not None  # rows are deleted only with their job, which is still listed
        return row

    # Each formula's entry at its benchmark's version, as the export's snapshot reads it.
    return estimate_export(sources, load_rows, load_row, manager.cnf_features, request["files"])


def _write_snapshot(manager: JobManager, sources: list[dict[str, Any]]) -> tuple[Path, str]:
    """The export job's snapshot, in a temporary file, and its fingerprint (ADR 0010).

    It holds the rows as stored and their features table entries.
    """

    def load_rows(job_id: int) -> Iterator[dict[str, Any]]:
        # One by one: a list of the rows of a very large benchmark takes hundreds of MB (#710).
        try:
            yield from manager.rows(manager.get(job_id))
        except KeyError:
            # Deleted since export_sources checked it: a part of its rows may be gone already.
            raise ParamError({"jobs": f"J{job_id} was deleted while the export was being created"}) from None

    def load_entry(sha256: str, version: int) -> dict[str, Any] | None:
        with manager.lock:
            return manager.store.load_cnf_features(sha256, version)

    manager.settings.jobs_dir.mkdir(parents=True, exist_ok=True)
    # A file, not a folder, so reset_numbering leaves it; the next start deletes one left by a crash.
    handle, name = tempfile.mkstemp(prefix=SNAPSHOT_PREFIX, dir=manager.settings.jobs_dir)
    os.close(handle)
    path = Path(name)
    return path, write_snapshot(path, sources, load_rows, load_entry)


def _drop_export_leftovers(job: Job) -> None:
    """Delete the snapshot and the partial zip of an export job that ended without its own clean-up."""

    if job.kind == "export":
        for name in (SNAPSHOT_FILE, PARTIAL_ZIP):
            try:
                (job.workdir / name).unlink(missing_ok=True)
            except OSError:
                pass  # the next start tries again
