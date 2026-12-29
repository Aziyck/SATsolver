"""
The Job: what the server holds about one job, and what a page shows of it (summary, detail, outdated).

It takes no lock. The JobManager changes jobs and reads them for a page under JobManager.lock.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sat_core.export import EXPORT_FORMAT_VERSION
from sat_core.jobs import recorded_interpreter
from sat_core.models import STATUS_CANCELLED
from sat_web.lifecycle import Status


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
    # The time of the last Skip, shared with the processes of the job (RunToken in sat_core/runtime.py).
    skip_time: Any = None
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
    def answered(self) -> bool:
        """A solve job whose run is complete and saved. What it still does then is for the page only (PRE-5)."""

        return self.kind == "solve" and self.result is not None and self.result.get("status") != STATUS_CANCELLED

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
