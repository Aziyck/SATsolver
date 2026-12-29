"""
One solver run in its own process, from JSON to JSON.

Started as `python -m sat_core.solver_process` with the repository root as the
working directory. It reads one request object from stdin, runs the solver
with run_solver, and writes one JSON object per line to stdout: a log line for each log message, as
it happens, then one result line, last. The shape of those lines and the rules
the parent checks them by are in sat_core.solver_protocol (pure code, tested
without a process); this module is the processes, pipes and threads.

The request is {"clauses", "solver", "options", "log_level",
"progress_interval", "timeout"}, and optionally "label" (the name the log
lines use, as run_solver's label). Its "clauses" are handed over to the
solver (run_solver's hand_over): CDCL empties the list while it reads it,
so the child holds the formula once (OPT-10). It comes as one line (json.dumps writes no
line breaks), and stdin then stays open for the whole run: it is the child's
lifeline (below). "timeout" is
enforced here, by run_solver; its clock starts after the interpreter has
started and the request has been parsed, which can take seconds for a
formula near the clause limit. A parent that kills a hung child counts that
in its margin.

Nothing else may reach stdout, so the parent can read it line by line: while a
run is going, sys.stdout points at stderr, so a stray print() lands there. That
guards Python-level writes only; the solvers are pure Python, so nothing
writes to file descriptor 1 behind it. The parent must read stderr too (on
its own thread), or a chatty run could fill the pipe and block. The model's
variable numbers become strings in JSON (the parent turns them back into
ints). The stats carry the child's own memory, baseline_memory_mb and
peak_memory_mb (MEM-3), when the platform can report it. Input is read as
UTF-8, whatever the platform default is; output is plain ASCII (json escapes
the rest).

The module imports only sat_core and solvers (no web framework), so the
interpreter that runs it needs nothing installed beyond itself. A request that
cannot run (broken JSON, an unknown solver, invalid options) ends the process
with a traceback on stderr and no result line. The parent validates the
request before starting the child, so run_solver's ValueError for those
mistakes still reaches the caller; a child that ends without a result anyway
is reported as an ERROR run.

The parent side is run_in_child, which run_solver calls when
WIZSAT_SOLVER_PYTHON is set. The child cannot see the parent's cancel token,
so the parent watches it while it waits: a cancel or a skip kills the child,
and so does a child still running KILL_MARGIN_SECONDS past its timeout
(measured from its first log line, when the child's own clock has started).
On Windows the kill also ends what the child had started, because a venv's
python.exe is only a launcher of the real interpreter (ADR 0033).
An interpreter that cannot start, a child that ends without a result and a
line that is not part of the protocol raise SolverProcessError, with a
readable message; run_solver turns it into an ERROR run.

The lifeline (ADR 0006): a parent that is itself ended (a job process
terminated, a pool worker that leaves with os._exit) cannot kill its child.
But the operating system closes every pipe of a process that ends, however
it ends, so the parent keeps the write end of the child's stdin until the
run is over, and the child ends itself when its stdin reaches its end
(exit_when_stdin_closes). A child whose stdin closes early (`echo request |
python -m sat_core.solver_process`) therefore ends without a result.
"""

from __future__ import annotations

from collections import deque
import contextlib
import io
import json
import logging
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from typing import Any, Callable, TextIO

from sat_core.memory import peak_memory_mb
from sat_core.models import STATUS_TIMEOUT
from sat_core.runtime import EVENT_LOG, RunEvent, RunToken, cancellation_status, emit, stop_requested
from sat_core.solver_protocol import BrokenLine, log_message, parse_line, result_message, stopped_result
from sat_core.solver_registry import SOLVER_PYTHON_ENV, run_solver

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
STDERR_TAIL_LINES = 20
STDERR_TAIL_CHARACTERS = 2000  # a traceback's end fits; one huge line does not flood the message
# How often the waiting parent looks at the cancel token.
POLL_SECONDS = 0.05
# The child enforces the timeout itself. The parent kills it only when it is
# still running this long after its limit: a hung child, or a solver that does
# not reach a stop check in time (either way the run is over its limit).
# Too short, it kills a healthy run and loses its statistics: a child that has
# stopped frees the solver's memory before it reports, which takes 1 to 2 s at
# the clause limit. CDCL and DPLL lost theirs there with 1 s (#140, #619).
KILL_MARGIN_SECONDS = 4.0
# The child's clock starts after its interpreter has started and it has parsed
# the request; its first log line comes right after that. For a run with a
# timeout, the parent measures the limit from that line; until it arrives, it
# adds this much for the start-up before it counts a child as hung. A run
# without a timeout is never killed for time.
# Measured (docs/guide/performance.md, "The solver child process") when the
# child also counted the variables, so on the safe side (#139): 0.3 s for
# a small formula, 4.5 s at worst for 2,000,000 clauses of three literals,
# and up to 0.83 s per million literals. The clause limit does not bound the
# literals (a DIMACS file with long clauses), so 60 s, over ten times the
# worst at the limit, covers about 70 million literals at that rate. Not
# measured: slower machines, busy cores (workers > 1) and PyPy (RUNNER-10).
# Set too low, it ends a healthy run as TIMEOUT; set high, it only keeps a
# child that hangs before its first line (and that nobody cancels) up to this
# much longer.
START_UP_SECONDS = 60.0
# How long the parent waits for each pipe thread after the child has ended.
# Only a process that still holds the pipe keeps the thread longer.
PIPE_SECONDS = 5.0
# Why the parent killed the child ("killed" in the result line it makes).
KILLED_BY_TOKEN = "token"  # the caller's cancel token: cancel, skip or its own timeout
KILLED_BY_TIME_LIMIT = "time limit"  # still running KILL_MARGIN_SECONDS past the request's timeout
# How much of a broken line an error message quotes.
QUOTED_CHARACTERS = 200


class SolverProcessError(Exception):
    """The child could not start, or ended or broke the protocol without a result. The message is for the user."""


def run_in_child(
    python: str,
    request: dict[str, Any],
    event_callback=None,
    cancel_token: RunToken | None = None,
) -> dict[str, Any]:
    """
    Run one request in a child process of `python`; return its result line.

    Log lines reach event_callback on the calling thread as they arrive. The
    model's variables come back as ints. The request is not checked here:
    run_solver validates it before it calls this.

    SolverProcessError when the interpreter cannot be started, the child ends
    without a result, or it sends a line that is not part of the protocol (the
    child is killed then: whatever it sends next cannot be trusted either). Its
    message names the interpreter without its folder, and the end of the
    child's stderr goes to the server's console only (#515): a traceback names
    files by their full path.

    A cancel or skip on cancel_token, or a child still running
    KILL_MARGIN_SECONDS past the request's timeout, kills the child. The
    result line is then made here, with the stop's status, no solution or
    stats, and "killed" set to KILLED_BY_TOKEN or KILLED_BY_TIME_LIMIT. A
    result the child had already sent wins over a stop.
    """

    # Without the setting the child runs the solver itself instead of starting
    # a child of its own. Its stderr would be in the locale code page on
    # Windows; UTF-8 keeps the error tail readable.
    env = {name: value for name, value in os.environ.items() if name != SOLVER_PYTHON_ENV}
    env["PYTHONIOENCODING"] = "utf-8"
    if os.path.dirname(python):
        # Popen runs the child in ROOT, and a relative path would be looked up
        # there on POSIX but in our own folder on Windows: fix it to ours.
        python = os.path.abspath(python)
    # Encoded here, so a request that cannot be encoded raises to the caller.
    text = json.dumps(request) + "\n"
    timeout = request.get("timeout")
    lines: queue.Queue[str | None] = queue.Queue()
    stderr_tail: deque[str] = deque(maxlen=STDERR_TAIL_LINES)
    result = None
    stopped: tuple[str, str] | None = None  # _stop_reason, when the child was killed for it
    broken = None
    first_line_at = None
    stopped_at = 0.0
    started = time.perf_counter()

    def take(line: str) -> dict[str, Any] | None:
        """Handle one stdout line; return it when it is the result."""

        nonlocal first_line_at
        if first_line_at is None:
            first_line_at = time.perf_counter()
        message = parse_line(line)
        if message["type"] == "log":
            emit(event_callback, EVENT_LOG, message["message"])
            return None
        return message

    def drain() -> dict[str, Any] | None:
        """Handle the lines already queued; return the result if one is among them."""

        while True:
            try:
                line = lines.get_nowait()
            except queue.Empty:
                return None
            if line is None:
                return None
            message = take(line)
            if message is not None:
                return message

    try:
        child = subprocess.Popen(
            [python, "-m", "sat_core.solver_process"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            # A byte that is not UTF-8 must not kill a reader thread: nobody
            # would drain that pipe any more, and the child would block on it.
            errors="replace",
            cwd=ROOT,
            env=env,
        )
    except OSError as exc:
        raise SolverProcessError(_start_failure(python, exc)) from exc
    assert child.stdin is not None  # a pipe, as asked for above
    with child:
        # Both pipes are read on threads from the start: a child that fills
        # either pipe while nobody reads it would block. The request is
        # written on a thread too: a big one takes seconds to go through the
        # pipe, and a stop must not wait for that.
        writer = threading.Thread(target=_write_request, args=(child.stdin, text), daemon=True)
        out_reader = threading.Thread(target=_read_lines, args=(child.stdout, lines.put, lines.put), daemon=True)
        err_reader = threading.Thread(target=_read_lines, args=(child.stderr, stderr_tail.append, None), daemon=True)
        for thread in (out_reader, err_reader, writer):
            thread.start()
        try:
            while True:
                try:
                    line = lines.get(timeout=POLL_SECONDS)
                except queue.Empty:
                    line = ""
                if line is None:
                    break
                if line and (result := take(line)) is not None:
                    # The run is over: a stop that comes now changes nothing.
                    break
                # Checked after every line as well: a chatty child may never
                # leave the queue empty.
                stop = _stop_reason(cancel_token, timeout, started, first_line_at)
                if stop is not None:
                    # The child may have finished already, with its result
                    # queued behind log lines not read yet: that result wins.
                    try:
                        result = drain()
                    except BrokenLine:
                        # Killed anyway: the stop the user asked for is the answer.
                        result = None
                    if result is None:
                        stopped = stop
                        stopped_at = time.perf_counter()
                    break
        except BrokenLine as exc:
            broken = exc.line
        finally:
            # Also reached after the result line: the child is exiting then,
            # and a kill only saves the wait.
            if child.poll() is None:
                child.kill()
            if result is None:
                # Before the lifeline: an interpreter that never ran also
                # never reads its request, and the writer would wait for it.
                try:
                    _end_children_of(child)
                except OSError as exc:
                    log.warning("The processes that %s left could not be ended: %s", python, exc)
            # The lifeline next, before waiting for the readers: when the
            # interpreter path is a wrapper that started the real interpreter
            # as its own child, that one still runs on POSIX and holds stdout.
            # It ends only when its stdin does.
            # The writer goes first: a close waits for a write in progress.
            writer.join(timeout=PIPE_SECONDS)
            # Closing a pipe waits, without a limit, for the thread that is
            # still busy with it. That happens only while a process that could
            # not be ended holds the pipe: leave the pipe to its thread then,
            # so that `with child:` does not close it either.
            if writer.is_alive():
                child.stdin = None
            else:
                with contextlib.suppress(OSError):
                    child.stdin.close()
            child.wait()
            out_reader.join(timeout=PIPE_SECONDS)
            if out_reader.is_alive():
                child.stdout = None
            err_reader.join(timeout=PIPE_SECONDS)
            if err_reader.is_alive():
                child.stderr = None
    stderr = "".join(stderr_tail).strip()
    if len(stderr) > STDERR_TAIL_CHARACTERS:
        # One huge line must not flood the console.
        stderr = "..." + stderr[-STDERR_TAIL_CHARACTERS:]
    if broken is not None:
        quoted = broken.strip()
        if len(quoted) > QUOTED_CHARACTERS:
            quoted = quoted[:QUOTED_CHARACTERS] + "..."
        raise SolverProcessError(_failure(python, "sent a line that is not part of the protocol: {quoted!r}.", quoted, stderr))
    if stopped is not None:
        stop_status, killed_by = stopped
        return stopped_result(stop_status, stopped_at - (first_line_at or started), killed_by)
    if result is None:
        raise SolverProcessError(_failure(python, "ended without a result.", None, stderr))
    return result


def _end_children_of(launcher: subprocess.Popen[str]) -> None:
    """
    On Windows, wait until `launcher`, which was killed, has ended; then end every process under it (ADR 0033).

    The python.exe of a venv is a launcher: it starts the real interpreter
    suspended, then lets it run. A kill between the two leaves the interpreter
    suspended for good. It holds our pipes, and it never sees its stdin close
    (#918). Elsewhere nothing is needed: a venv's python is the interpreter.
    """

    if sys.platform != "win32":  # mypy skips the rest there
        return
    import ctypes
    from ctypes import wintypes

    # Without argtypes a handle is cut to 32 bits on 64-bit Windows.
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(ctypes.c_uint64)] * 4]
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    synchronize, query_limited_information, terminate = 0x00100000, 0x1000, 0x0001
    error_invalid_parameter = 87  # OpenProcess: no process has this pid

    def lifetime(handle: int) -> tuple[int, int]:
        """When the process was created and when it ended (0 while it runs)."""

        created, ended, kernel, user = (ctypes.c_uint64() for _ in range(4))
        if not kernel32.GetProcessTimes(handle, *map(ctypes.byref, (created, ended, kernel, user))):
            raise ctypes.WinError(ctypes.get_last_error())
        return created.value, ended.value

    def end_children(parent: int, parent_handle: int) -> None:
        """End what a process that has ended had started. Its open handle keeps its pid from being reused."""

        launched, ended = lifetime(parent_handle)
        for pid in _windows_children(parent):
            handle = kernel32.OpenProcess(synchronize | query_limited_information | terminate, False, pid)
            if not handle:
                if ctypes.get_last_error() != error_invalid_parameter:
                    log.warning("The process %d under the solver process could not be opened to end it.", pid)
                continue
            try:
                # Windows reuses pids. An older process can name this pid as its
                # parent, and `pid` itself can be a newer process by now.
                if not launched <= lifetime(handle)[0] <= ended:
                    continue
                kernel32.TerminateProcess(handle, 1)
                if kernel32.WaitForSingleObject(handle, 5000):  # TerminateProcess does not wait
                    log.warning("The process %d under the solver process could not be ended.", pid)
                    continue
                # It can be a launcher too, killed in the same moment.
                end_children(pid, handle)
            finally:
                kernel32.CloseHandle(handle)

    launcher.wait()  # after this it starts nothing more
    end_children(launcher.pid, int(launcher._handle))  # type: ignore[attr-defined]  # Popen has no public handle


def _windows_children(parent: int) -> list[int]:
    """The pids of the processes that name `parent` as their parent, which can have ended."""

    if sys.platform != "win32":  # mypy skips the rest there
        return []
    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * wintypes.MAX_PATH),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot_processes, invalid_handle = 0x00000002, ctypes.c_void_p(-1).value

    snapshot = kernel32.CreateToolhelp32Snapshot(snapshot_processes, 0)
    if snapshot == invalid_handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        children = []
        entry = ProcessEntry(dwSize=ctypes.sizeof(ProcessEntry))
        found = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            if entry.th32ParentProcessID == parent:
                children.append(entry.th32ProcessID)
            found = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return children
    finally:
        kernel32.CloseHandle(snapshot)


# The messages below reach the page, the job log and the database. They name the
# interpreter by its file name: its folder, like the repository's, is under the
# user's home folder (#515). The server's console gets the full text.


def _start_failure(python: str, exc: OSError) -> str:
    log.error("The solver interpreter %s could not be started: %s", python, exc)
    name = os.path.basename(python)
    if isinstance(exc, FileNotFoundError):
        return f"The solver interpreter {name} was not found. Check {SOLVER_PYTHON_ENV}."
    return f"The solver interpreter {name} could not be started ({exc.strerror or type(exc).__name__}). Check {SOLVER_PYTHON_ENV}."


def _failure(python: str, what: str, quoted: str | None, stderr: str) -> str:
    what = what.format(quoted=quoted)
    log.error("The solver process (%s) %s\nIts last output:\n%s", python, what, stderr or "(none)")
    message = f"The solver process ({os.path.basename(python)}) {what}"
    return f"{message} Its output is in the server's console." if stderr else message


def _stop_reason(
    cancel_token: RunToken | None, timeout: float | None, started: float, first_line_at: float | None
) -> tuple[str, str] | None:
    """(status, KILLED_BY_*) to kill the child with, or None while it may go on."""

    if stop_requested(cancel_token):
        return cancellation_status(cancel_token), KILLED_BY_TOKEN
    if timeout is None:
        return None
    clock_start = first_line_at if first_line_at is not None else started + START_UP_SECONDS
    if time.perf_counter() > clock_start + timeout + KILL_MARGIN_SECONDS:
        return STATUS_TIMEOUT, KILLED_BY_TIME_LIMIT
    return None


def _write_request(stdin: TextIO, text: str) -> None:
    # stdin stays open after the request: it is the child's lifeline, closed
    # when the run is over (Popen's `with` block), or by the OS when this
    # process ends.
    try:
        stdin.write(text)
        stdin.flush()
    except OSError:
        # The child ended (or was killed) before reading its request, so it
        # has no result. Close now: the unsent text would make Popen's own
        # close raise the same error while flushing.
        with contextlib.suppress(OSError):
            stdin.close()


def _read_lines(stream: TextIO, sink: Callable[[str], None], at_end: Callable[[None], None] | None) -> None:
    # at_end runs however the reading ends, so the waiting parent always wakes up.
    try:
        for line in stream:
            sink(line)
    finally:
        if at_end is not None:
            at_end(None)


def exit_when_stdin_closes(stdin: TextIO) -> None:
    """
    Start a daemon thread that ends this process once stdin reaches its end.

    The parent kills the child itself when a run stops, but a parent that is
    killed (the manager's force stop terminates a job process; a pool worker
    leaves with os._exit) never gets to: without this, its child would run
    on, with no one to report to and, without a timeout, for ever. The write
    end of stdin is held by the parent alone (Popen passes a child only its
    own pipes), so its end means the parent closed it or is gone. A launcher
    or wrapper that starts the real interpreter as its own child (a venv's
    python.exe on Windows) passes the pipe on, and the signal still comes
    when the parent ends, or when it closes stdin right after killing the
    wrapper (run_in_child). It does not reach an interpreter that a killed
    launcher left suspended: _end_children_of ends that one.
    """

    # The file descriptor, not the stream: a daemon thread blocked inside the
    # stream would hold its lock, and Python aborts when it cannot take that
    # lock at shutdown, after a normal run. The parent sends nothing after the
    # request line, so the stream's buffer holds nothing this misses.
    descriptor = stdin.fileno()

    def watch() -> None:
        with contextlib.suppress(OSError):
            while os.read(descriptor, 4096):
                pass
        os._exit(1)  # no one is left to read a result or the exit code

    threading.Thread(target=watch, daemon=True, name="stdin-lifeline").start()


def serve(request: dict[str, Any], out: TextIO) -> None:
    """Run the request and write its log lines and its result to `out`."""

    def write(line: dict[str, Any]) -> None:
        out.write(json.dumps(line) + "\n")
        out.flush()  # the parent shows log lines while the solver runs

    def on_event(event: RunEvent) -> None:
        # Solvers send only log lines; anything else has no meaning to the parent.
        if event.type == EVENT_LOG:
            write(log_message(event.message))

    # This process runs one solve, so its peak is the run's own (MEM-3): the
    # baseline once the request is read, the peak after the solver.
    baseline_mb = peak_memory_mb()
    result = run_solver(
        request["clauses"],
        request["solver"],
        request.get("options"),
        timeout=request.get("timeout"),
        log_level=request.get("log_level", "normal"),
        progress_interval=request.get("progress_interval"),
        event_callback=on_event,
        label=request.get("label"),
        # Nothing here reads the request's formula again, and the job process
        # keeps its own copy for the answer check: CDCL may empty it (OPT-10).
        hand_over=True,
    )
    peak_mb = peak_memory_mb()
    if baseline_mb is not None and peak_mb is not None:  # not measured: absent, never 0
        result.stats["baseline_memory_mb"] = round(baseline_mb, 1)
        result.stats["peak_memory_mb"] = round(peak_mb, 1)
    write(result_message(result.status, result.solution, result.stats, result.error, result.elapsed))


def main(stdin: TextIO | None = None, stdout: TextIO | None = None, lifeline: bool = False) -> int:
    """Serve the request on stdin's first line. With lifeline, the process also ends when stdin does."""

    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    request = json.loads(stdin.readline())
    if lifeline:
        exit_when_stdin_closes(stdin)

    real_stdout, sys.stdout = sys.stdout, sys.stderr
    try:
        serve(request, stdout)
    finally:
        sys.stdout = real_stdout
    return 0


if __name__ == "__main__":
    # The parent leaves the setting out already; dropping it here as well means
    # a child started any other way cannot start a chain of children.
    os.environ.pop(SOLVER_PYTHON_ENV, None)
    assert isinstance(sys.stdin, io.TextIOWrapper)  # the real stdin of a process; TextIO has no reconfigure
    sys.stdin.reconfigure(encoding="utf-8")
    sys.exit(main(lifeline=True))
