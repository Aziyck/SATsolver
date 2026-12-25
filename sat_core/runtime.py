from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
import gc
import threading
import time
from typing import Any, Callable, Iterator


# Event types sent from worker processes to the server (and on to the UI).
EVENT_ENVIRONMENT = "environment"  # the machine and software the job runs on, sent first
EVENT_LOG = "log"            # a log line
EVENT_PROGRESS = "progress"  # current/total progress
EVENT_INSTANCE = "instance"  # an encoded instance is ready (solve/generate jobs)
EVENT_CNF_FEATURES = "cnf_features"  # the CNF features of one benchmark case, for the server to store
EVENT_RESULT = "result"      # a solver result (solve jobs); {"cnf_features_version"} (benchmark jobs)
EVENT_PLAN = "plan"          # benchmark size, sent before the first run
EVENT_ROW = "row"            # one finished benchmark run
EVENT_ERROR = "error"        # the job failed
EVENT_DONE = "done"          # the job finished normally
EVENT_CANCELLED = "cancelled"


class CancellationError(Exception):
    """Raised internally when a cooperative run notices a cancel request."""


@dataclass
class RunEvent:
    type: str
    message: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    current: int | None = None
    total: int | None = None
    created_at: datetime = field(default_factory=datetime.now)

    def as_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "message": self.message,
            "payload": self.payload,
            "current": self.current,
            "total": self.total,
            "created_at": self.created_at.isoformat(timespec="seconds"),
        }


class RunToken:
    def __init__(
        self,
        event=None,
        timeout_seconds: float | None = None,
        parent=None,
        skip_event=None,
    ) -> None:
        self._cancelled = event if event is not None else threading.Event()
        self._skipped = skip_event if skip_event is not None else threading.Event()
        self._timeout_seconds = timeout_seconds
        self._started = time.perf_counter()
        self._parent = parent

    def cancel(self) -> None:
        self._cancelled.set()

    def skip(self) -> None:
        self._skipped.set()

    def clear_skip(self) -> None:
        self._skipped.clear()

    def skip_requested(self) -> bool:
        if self._parent is not None and self._parent.skip_requested():
            return True
        return self._skipped.is_set()

    def timed_out(self) -> bool:
        if self._parent is not None and self._parent.timed_out():
            return True
        if self._timeout_seconds is None:
            return False
        return time.perf_counter() - self._started >= self._timeout_seconds

    def is_cancelled(self) -> bool:
        if self._parent is not None and self._parent.is_cancelled():
            return True
        return self._cancelled.is_set() or self.timed_out()

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled():
            raise CancellationError()


EventCallback = Callable[[RunEvent], None]


def emit(
    event_callback: EventCallback | None,
    event_type: str,
    message: str = "",
    *,
    payload: dict[str, Any] | None = None,
    current: int | None = None,
    total: int | None = None,
) -> None:
    if event_callback is None:
        return

    event_callback(
        RunEvent(
            type=event_type,
            message=message,
            payload=payload or {},
            current=current,
            total=total,
        )
    )


def cancel_requested(cancel_token: RunToken | None) -> bool:
    return cancel_token is not None and cancel_token.is_cancelled()


def timeout_requested(cancel_token: RunToken | None) -> bool:
    return cancel_token is not None and cancel_token.timed_out()


def skip_requested(cancel_token: RunToken | None) -> bool:
    return cancel_token is not None and cancel_token.skip_requested()


def stop_requested(cancel_token: RunToken | None) -> bool:
    return cancel_requested(cancel_token) or skip_requested(cancel_token)


def cancellation_status(cancel_token: RunToken | None) -> str:
    if timeout_requested(cancel_token):
        return "TIMEOUT"
    if cancel_requested(cancel_token):
        return "CANCELLED"
    if skip_requested(cancel_token):
        return "SKIPPED"
    return "CANCELLED"


# Objects the interpreter itself had frozen when this module was imported (see below).
_INTERPRETER_FROZEN = gc.get_freeze_count() if hasattr(gc, "get_freeze_count") else 0
# True while collector_skips_formula() has the collector off for a solver's setup. Process-wide, like the collector.
_collector_paused = False


@contextmanager
def collector_skips_formula() -> Iterator[None]:
    """
    Keep CPython's cyclic garbage collector off the formula while a solver runs.

    The collector runs a full collection whenever the objects that survived
    since the last one exceed a quarter of the long-lived ones, and each full
    collection scans every tracked object. On a big formula that is a scan of
    millions of clause lists again and again, for nothing: lists of ints
    cannot be part of a cycle. So the objects that exist now, the input
    formula among them, are frozen (F13), and the collector is off while the
    solver builds its own copy, until the solver calls search_starts() (F14).
    A solver that never calls it runs without the collector to its end.

    gc.freeze() moves every tracked object out of the collector's reach,
    cyclic garbage left by earlier work included: it is kept until the run
    ends instead of a gc.collect() first, which would cost the very scan
    this avoids. gc.unfreeze() hands them back, because a job process or a
    pool worker goes on after the run. The freeze is process-wide and does
    not nest, so when a caller has frozen objects of its own this leaves them
    alone, and the collector on. A caller's freeze is a count above
    _INTERPRETER_FROZEN: Python 3.12 starts with a few hundred objects frozen
    by itself (375 on 3.12.3, 3.13 none), and comparing with 0 turned this
    off on 3.12. Its unfreeze thaws those too; they are then scanned like any
    other object. PyPy has no gc.freeze, and its collector does not rescan
    old objects this way.
    """

    global _collector_paused
    if not hasattr(gc, "freeze") or gc.get_freeze_count() > _INTERPRETER_FROZEN:
        yield
        return
    was_enabled = gc.isenabled()
    gc.freeze()
    gc.disable()
    _collector_paused = was_enabled
    try:
        yield
    finally:
        # Here and not in the solver: a setup can end early (a stop, an empty clause, an exception).
        _collector_paused = False
        if was_enabled:
            gc.enable()
        gc.unfreeze()


def search_starts() -> None:
    """
    Called by a solver once its copy of the formula is built: freeze the copy too, and turn the collector on.

    Without the freeze, the first collection of the search would scan the
    whole copy. Does nothing outside collector_skips_formula(), for example
    when a script calls cdcl() itself. The flag assumes one run at a time per
    process: a second run in another thread would only end the pause early.
    """

    global _collector_paused
    if _collector_paused:
        _collector_paused = False
        gc.freeze()
        gc.enable()
