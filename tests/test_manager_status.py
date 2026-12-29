"""
The JobManager takes every job status from sat_web/lifecycle.next_status.

These tests build a manager without starting a worker process: with
max_parallel_jobs=0 a submitted job stays queued, and the tests put it into the
status they need and call the same methods the reader thread calls.
"""

import _thread
import csv
import dataclasses
import io
import json
import multiprocessing as mp
import os
import queue
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import weakref
from pathlib import Path
from unittest import mock

from sat_core.export import write_snapshot
from sat_core.models import BenchmarkRow
from sat_core.params import ParamError
from sat_core.runtime import EVENT_CANCELLED, EVENT_DONE, EVENT_ENVIRONMENT, EVENT_ERROR, EVENT_INSTANCE, EVENT_LOG, EVENT_RESULT, EVENT_ROW, RunEvent, SkipTime
from sat_web.config import Settings
from sat_web.export_snapshot import _write_snapshot, export_estimate, export_sources
from sat_web.manager import START_RETRY_SECONDS, JobManager
from sat_web.store import ROW_BATCH, Store, stored_params

PASTED_CNF = {"name": "pasted.cnf", "text": "p cnf 1 1\n1 0\n"}
WEB_SOURCES = sorted((Path(__file__).resolve().parents[1] / "sat_web").glob("*.py"))


class ManagerCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.manager = self.new_manager(max_parallel_jobs=0)
        self.addCleanup(self.manager.store.close)
        # A failed start arms a retry timer (#424); a real one would fire after the test.
        patcher = mock.patch("threading.Timer")
        self.timer = patcher.start()
        self.addCleanup(patcher.stop)

    def new_manager(self, **settings):
        values = {"data_dir": Path(self.folder), "max_parallel_jobs": 0, "frontend_dist": Path(self.folder) / "no-dist"}
        values.update(settings)
        config = Settings(**values)
        if hasattr(self, "manager"):
            self.manager.store.close()  # a restart: only one store can have the file open (#762)
        return JobManager(config, Store(config.db_path))

    def job_in(self, status, **fields):
        job = self.manager.submit("solve", {"problem": "n_queens"}, "t")
        job.status = status
        for name, value in fields.items():
            setattr(job, name, value)
        return job


class OneAssignmentTests(unittest.TestCase):
    def test_job_status_is_assigned_in_one_place(self):
        # Any attribute called status, so an alias or a lookup in a dict does not slip through.
        assignments = [
            f"{path.name}: {line.strip()}"
            for path in WEB_SOURCES
            for line in path.read_text(encoding="utf-8").splitlines()
            if re.search(r"\.status\s*=(?!=)", line)
        ]

        self.assertEqual(assignments, ["manager.py: job.status = status"])


class SkipTests(ManagerCase):
    def test_only_a_running_benchmark_takes_a_skip(self):
        for kind, status in (("solve", "running"), ("benchmark", "cancelling")):
            with self.subTest(kind=kind, status=status):
                job = self.job_in(status, kind=kind, skip_time=SkipTime())
                self.manager.skip(job.id)
                self.assertEqual(job.skip_time.value, 0.0)


class EventTests(ManagerCase):
    def test_an_error_event_fails_a_running_job_and_keeps_its_message(self):
        job = self.job_in("running")

        self.manager._apply(job, RunEvent(EVENT_ERROR, "boom", payload={"errors": {"size": "bad"}}))

        self.assertEqual((job.status, job.error, job.errors), ("failed", "boom", {"size": "bad"}))

    def test_an_error_event_after_done_does_not_undo_it(self):
        # Ruling of ARCH-6: a finished job is final, as the lifecycle table says.
        job = self.job_in("done")

        self.manager._apply(job, RunEvent(EVENT_ERROR, "late cleanup failure"))

        self.assertEqual(job.status, "done")
        self.assertIsNone(job.error)

    def test_a_cancelled_event_alone_leaves_the_status_to_the_process_ending(self):
        job = self.job_in("running")

        self.manager._apply(job, RunEvent(EVENT_CANCELLED, "stopped"))

        self.assertEqual(job.status, "running")
        self.assertTrue(job.terminal_seen)

    def test_a_done_event_ends_a_job_being_cancelled_as_done(self):
        job = self.job_in("cancelling")

        self.manager._apply(job, RunEvent(EVENT_DONE, "finished"))

        self.assertEqual(job.status, "done")
        self.assertTrue(job.terminal_seen)


class FinalizeTests(ManagerCase):
    def test_a_worker_that_died_without_a_final_event_fails_the_job(self):
        job = self.job_in("running")

        self.manager._finalize(job, -9)

        self.assertEqual(job.status, "failed")
        self.assertIn("stopped unexpectedly (exit code -9)", job.error)
        self.assertIsNotNone(job.finished_at)

    def test_a_worker_that_sent_a_final_event_ends_done(self):
        job = self.job_in("running", terminal_seen=True)

        self.manager._finalize(job, 0)

        self.assertEqual(job.status, "done")
        self.assertIsNone(job.error)

    def test_a_stopped_job_ends_cancelled_even_without_a_final_event(self):
        job = self.job_in("cancelling")

        self.manager._finalize(job, -15)

        self.assertEqual(job.status, "cancelled")
        self.assertIsNone(job.error)

    def test_a_failed_job_stays_failed(self):
        job = self.job_in("failed", error="boom", terminal_seen=True)

        self.manager._finalize(job, 0)

        self.assertEqual((job.status, job.error), ("failed", "boom"))

    def test_while_the_server_stops_a_running_job_is_interrupted(self):
        self.manager.closing = True
        for status in ("running", "cancelling"):
            with self.subTest(status=status):
                job = self.job_in(status)

                self.manager._finalize(job, -15)

                self.assertEqual(job.status, "interrupted")
                self.assertEqual(job.error, "The server stopped while this job was running.")

    def test_a_finished_benchmark_shows_every_run_done(self):
        job = self.job_in("running", terminal_seen=True, progress={"current": 3, "total": 4, "message": ""})

        self.manager._finalize(job, 0)

        self.assertEqual(job.progress["current"], 4)


class AnsweredJobTests(ManagerCase):
    """PRE-5: after its answer, a solve job still prepares the simplified formula for the page. The run is complete."""

    def end(self, status, **fields):
        """The job after its worker ended without a done event: terminated after a Stop, killed, or at shutdown."""

        job = self.job_in(status, **fields)
        self.manager._finalize(job, -15)
        return job

    def test_a_worker_that_ends_after_the_answer_leaves_the_job_done(self):
        for answer in ("SAT", "TIMEOUT"):
            with self.subTest(answer=answer):
                job = self.end("running", result={"status": answer})
                self.assertEqual((job.status, job.error), ("done", None))

    def test_a_stop_after_the_answer_ends_cancelled_and_keeps_the_answer(self):
        for terminal_seen in (True, False):  # the worker stopped by itself, or was terminated
            with self.subTest(terminal_seen=terminal_seen):
                job = self.end("cancelling", result={"status": "SAT"}, terminal_seen=terminal_seen)
                self.assertEqual((job.status, job.error, job.result), ("cancelled", None, {"status": "SAT"}))

    def test_a_shutdown_after_the_answer_does_not_interrupt_the_job(self):
        self.manager.closing = True
        job = self.end("running", result={"status": "SAT"}, terminal_seen=True)  # the shutdown set the cancel flag
        self.assertEqual((job.status, job.error), ("done", None))

    def test_a_job_without_an_answer_ends_as_before(self):
        self.assertEqual(self.end("cancelling", result={"status": "CANCELLED"}).status, "cancelled")
        self.assertEqual(self.end("cancelling").status, "cancelled")
        self.assertEqual(self.end("running").status, "failed")
        # The result of a benchmark comes when it starts, not when it is complete.
        self.assertEqual(self.end("cancelling", kind="benchmark", result={"cnf_features_version": 1}).status, "cancelled")


class ActionTests(ManagerCase):
    def worker(self, exited):
        """A stand-in worker whose sentinel is ready once it has exited, as a real one's is."""
        reader, writer = mp.Pipe(duplex=False)
        self.addCleanup(reader.close)
        if exited:
            writer.close()
        else:
            self.addCleanup(writer.close)
        process = mock.Mock()
        process.sentinel = reader
        return process

    def test_stop_cancels_a_queued_job_at_once(self):
        job = self.job_in("queued")

        self.manager.cancel(job.id)

        self.assertEqual(job.status, "cancelled")
        self.assertIsNotNone(job.finished_at)

    def test_stop_moves_a_running_job_to_cancelling_and_raises_the_flag(self):
        job = self.job_in("running", cancel_event=mock.Mock(), process=None)

        with mock.patch("threading.Timer"):
            self.manager.cancel(job.id)

        self.assertEqual(job.status, "cancelling")
        job.cancel_event.set.assert_called_once_with()

    def test_the_stop_timer_logs_under_the_manager_lock(self):
        # A40: the timer thread changes the log counters the reader thread
        # changes under the lock. Another thread tries the lock while the
        # line is written; it must find the lock taken.
        process = self.worker(exited=False)
        job = self.job_in("running", cancel_event=mock.Mock(), process=process)
        with mock.patch("threading.Timer") as timer:
            self.manager.cancel(job.id)
        force_stop = timer.call_args.args[1]
        lock_free_while_logging = []
        real_log = self.manager._log

        def log(job, message):
            def try_lock():
                if self.manager.lock.acquire(blocking=False):
                    self.manager.lock.release()
                    lock_free_while_logging.append(True)
                else:
                    lock_free_while_logging.append(False)

            other = threading.Thread(target=try_lock)
            other.start()
            other.join()
            real_log(job, message)

        with mock.patch.object(self.manager, "_log", side_effect=log):
            force_stop()

        self.assertEqual(lock_free_while_logging, [False])
        self.assertEqual(job.logs[-1][1], "The worker did not stop in time; terminating it.")
        process.terminate.assert_called_once_with()

    def test_the_stop_timer_leaves_a_worker_that_has_stopped_alone(self):
        process = self.worker(exited=True)
        for worker in (process, None):
            with self.subTest(worker=worker):
                job = self.job_in("running", cancel_event=mock.Mock(), process=worker)
                with mock.patch("threading.Timer") as timer:
                    self.manager.cancel(job.id)
                lines = len(job.logs)

                timer.call_args.args[1]()

                self.assertEqual(len(job.logs), lines)
        process.terminate.assert_not_called()

    def test_the_stop_timer_ends_a_finalized_worker_without_a_log_line(self):
        # #138: the reader's join timed out on a worker that hangs on exit, so
        # _finalize saved the log and dropped the worker before the timer fired.
        # A line now would show live but not after a reload.
        process = self.worker(exited=False)
        job = self.job_in("running", cancel_event=mock.Mock(), process=process)
        with mock.patch("threading.Timer") as timer:
            self.manager.cancel(job.id)
        self.manager._finalize(job, None)
        lines = list(job.logs)

        timer.call_args.args[1]()

        self.assertEqual(job.status, "cancelled")
        self.assertEqual(list(job.logs), lines)
        process.terminate.assert_called_once_with()

    def test_the_stop_timer_ends_a_worker_that_hangs_after_its_done_event(self):
        # The work finished as Stop was pressed: the job is done, but its
        # worker hangs on exit, so the reader has not finalized it.
        process = self.worker(exited=False)
        job = self.job_in("running", cancel_event=mock.Mock(), process=process)
        with mock.patch("threading.Timer") as timer:
            self.manager.cancel(job.id)
        self.manager._apply(job, RunEvent(EVENT_DONE, {}))

        timer.call_args.args[1]()

        self.assertEqual(job.logs[-1][1], "The worker did not stop in time; terminating it.")
        process.terminate.assert_called_once_with()

    @unittest.skipIf(sys.platform == "win32", "POSIX reaps a child with waitpid")
    def test_the_stop_timer_leaves_a_worker_another_thread_reaped_alone(self):
        # #138: the reader thread reaped the exited child, and the Process has
        # not stored its exit code yet. is_alive() then says True (waitpid
        # gives ECHILD), and the PID may already belong to another process.
        process = mp.get_context("spawn").Process(target=int)
        process.start()
        os.waitpid(process.pid, 0)
        job = self.job_in("running", cancel_event=mock.Mock(), process=process)
        with mock.patch("threading.Timer") as timer:
            self.manager.cancel(job.id)
        lines = len(job.logs)

        with mock.patch.object(process, "terminate") as terminate:
            timer.call_args.args[1]()

        self.assertEqual(len(job.logs), lines)
        terminate.assert_not_called()

    def test_a_stop_whose_timer_cannot_start_ends_the_worker_at_once(self):
        # #726: the error left cancel, and nothing ended a worker that ignores the flag.
        process = self.worker(exited=False)
        job = self.job_in("running", cancel_event=mock.Mock(), process=process)
        self.timer.return_value.start.side_effect = RuntimeError("can't start new thread")

        self.manager.cancel(job.id)

        self.assertEqual(job.status, "cancelling")
        job.cancel_event.set.assert_called_once_with()
        process.terminate.assert_called_once_with()
        self.assertEqual(job.logs[-1][1], "The worker gets no time to stop by itself (RuntimeError: can't start new thread); terminating it.")

    def test_stop_on_a_job_that_is_not_active_changes_nothing(self):
        for status in ("cancelling", "done", "failed", "cancelled", "interrupted"):
            with self.subTest(status=status):
                job = self.job_in(status, cancel_event=mock.Mock())

                self.manager.cancel(job.id)

                self.assertEqual(job.status, status)
                job.cancel_event.set.assert_not_called()

    def test_shutdown_interrupts_queued_jobs(self):
        job = self.job_in("queued")

        self.manager.shutdown()

        self.assertEqual(job.status, "interrupted")
        self.assertEqual(job.error, "The server stopped before this job started.")

    def test_a_worker_that_cannot_start_fails_the_job(self):
        manager = self.new_manager(max_parallel_jobs=1)
        self.addCleanup(manager.store.close)
        manager.context = mock.Mock()
        manager.context.Process.return_value.start.side_effect = OSError("no memory")

        job = manager.submit("solve", {"problem": "n_queens"}, "t")

        self.assertEqual(job.status, "failed")
        self.assertIn("Could not start a worker process: OSError: no memory", job.error)

    def test_a_start_error_that_names_a_file_shows_no_folder(self):
        # #515: the job folder is created in the same try, and its path names the user.
        manager = self.new_manager(max_parallel_jobs=1)
        self.addCleanup(manager.store.close)
        folder = str(manager.settings.jobs_dir / "J1")
        manager.context = mock.Mock()
        manager.context.Process.return_value.start.side_effect = PermissionError(13, "Permission denied", folder)

        with self.assertLogs("sat_web.manager", "ERROR") as console:
            job = manager.submit("solve", {"problem": "n_queens"}, "t")

        self.assertEqual(job.error, "Could not start a worker process: PermissionError: [Errno 13] Permission denied: 'J1'")
        self.assertNotIn(str(manager.settings.data_dir), "\n".join(text for _, text in job.logs))
        self.assertIn(repr(folder), "\n".join(console.output))

    def test_a_worker_that_cannot_start_does_not_hold_a_slot(self):
        # A35 (#136): a failed start took a slot, so the third job waited while one was free.
        first, second, third = (self.manager.submit("solve", {"problem": "n_queens"}, "t") for _ in range(3))
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=2)
        started = []

        def process(**kwargs):
            worker = mock.Mock()
            if not started:
                worker.start.side_effect = OSError("no memory")
            started.append(worker)
            return worker

        manager.context = mock.Mock()
        manager.context.Process.side_effect = process
        with mock.patch("threading.Thread"):
            manager._schedule()
            # #424: the failed start ends that pass; the next one has both slots.
            manager._schedule()

        self.assertEqual([first.status, second.status, third.status], ["failed", "running", "running"])

    def test_a_failed_start_ends_the_scheduling_pass(self):
        # #424: a short shortage of file descriptors failed every queued job in one pass.
        first, second = (self.manager.submit("solve", {"problem": "n_queens"}, "t") for _ in range(2))
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=2)
        manager.context = mock.Mock()
        manager.context.Process.return_value.start.side_effect = OSError("too many open files")

        manager._schedule()

        self.assertEqual([first.status, second.status], ["failed", "queued"])

    def test_the_queue_starts_the_lowest_number_first(self):
        # #751: submits run on parallel threads, so a job with a slow formula write can be listed after a later one.
        first, second = (self.manager.submit("solve", {"problem": "n_queens"}, "t") for _ in range(2))
        manager = self.manager
        manager.jobs = {second.id: second, first.id: first}
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)
        with mock.patch.object(manager, "_start") as start:
            manager._schedule()
        start.assert_called_once_with(first)

    def test_a_failed_start_tries_the_queue_again_later(self):
        # #424: with no job running, no _finalize comes, so a timer tries the rest of the queue again.
        first, second = (self.manager.submit("solve", {"problem": "n_queens"}, "t") for _ in range(2))
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=2)
        manager.context = mock.Mock()
        manager.context.Process.return_value.start.side_effect = [OSError("too many open files"), None]
        manager._schedule()
        self.assertEqual([first.status, second.status], ["failed", "queued"])
        self.assertEqual(self.timer.call_args.args[0], START_RETRY_SECONDS)

        with mock.patch("threading.Thread"):
            self.timer.call_args.args[1]()

        self.assertEqual(second.status, "running")
        self.assertFalse(manager._retry_armed)

    def test_a_retry_whose_timer_cannot_start_waits_on_the_event_loop(self):
        # Review of #709: a shortage of threads stops the retry timer too, and the queue then waited for the next submit.
        first, second = (self.manager.submit("solve", {"problem": "n_queens"}, "t") for _ in range(2))
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)
        manager.context = mock.Mock()
        self.timer.return_value.start.side_effect = RuntimeError("can't start new thread")
        manager.loop = mock.Mock()
        with mock.patch("threading.Thread") as thread:
            thread.return_value.start.side_effect = [RuntimeError("can't start new thread"), None]
            manager._schedule()
            self.assertEqual([first.status, second.status], ["failed", "queued"])

            retries = [call.args for call in manager.loop.call_soon_threadsafe.call_args_list if call.args[0] is manager.loop.call_later]
            self.assertEqual([args[1] for args in retries], [START_RETRY_SECONDS])
            retries[0][2]()

        self.assertEqual(second.status, "running")

    def test_an_export_that_cannot_start_leaves_no_snapshot(self):
        job = self.manager._create("export", {"jobs": [], "files": []}, "t", lambda workdir: (workdir / "snapshot.jsonl").write_text("x"))
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)
        manager.context = mock.Mock()
        manager.context.Process.return_value.start.side_effect = OSError("no memory")

        manager._schedule()

        self.assertEqual(job.status, "failed")
        self.assertEqual(list(job.workdir.iterdir()), [])

    def test_no_retry_timer_while_one_waits_or_the_server_stops(self):
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)
        manager.context = mock.Mock()
        manager.context.Process.return_value.start.side_effect = OSError("too many open files")
        for _ in range(3):
            manager.submit("solve", {"problem": "n_queens"}, "t")
        manager._schedule()
        manager._schedule()
        self.assertEqual(self.timer.call_count, 1)

        manager._retry_armed = False
        manager.closing = True
        manager._schedule()
        self.assertEqual(self.timer.call_count, 1)

    def test_a_setup_error_before_the_start_fails_the_job_and_leaves_the_pass(self):
        # #424: an error from Queue() left _schedule with the job queued and no log line.
        job = self.manager.submit("solve", {"problem": "n_queens"}, "t")
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)
        manager.context = mock.Mock()
        manager.context.Queue.side_effect = OSError("too many open files")

        manager._schedule()

        self.assertEqual(job.status, "failed")
        self.assertIsNone(job.process)
        lines = [text for _, text in job.logs]
        self.assertIn("Could not start a worker process: OSError: too many open files", lines)
        self.assertEqual(lines[-1], "Job failed.")
        manager.context.Process.assert_not_called()

    def test_a_store_error_at_the_start_fails_the_job_instead_of_leaving_it_running(self):
        # Review of #424: a running job without its cancel flag made Stop raise.
        job = self.manager.submit("solve", {"problem": "n_queens"}, "t")
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)
        manager.context = mock.Mock()
        with mock.patch.object(manager, "_persist", side_effect=[OSError("disk full"), None]):
            manager._schedule()

        self.assertEqual(job.status, "failed")
        self.assertIn("Could not start a worker process: OSError: disk full", job.error)
        manager.context.Process.return_value.start.assert_not_called()
        manager.cancel(job.id)

    def test_a_worker_that_cannot_start_logs_why_and_keeps_the_log(self):
        # A36 (#137): the log ended at "Starting worker process..." and was empty after a restart.
        manager = self.new_manager(max_parallel_jobs=1)
        self.addCleanup(manager.store.close)
        manager.context = mock.Mock()
        manager.context.Process.return_value.start.side_effect = OSError("no memory")

        job = manager.submit("solve", {"problem": "n_queens"}, "t")

        lines = [text for _, text in job.logs]
        self.assertIn("Could not start a worker process: OSError: no memory", lines)
        self.assertEqual(lines[-1], "Job failed.")
        record = next(record for record in manager.store.load_jobs() if record["id"] == job.id)
        self.assertEqual([text for _, text in record["logs"]], lines)
        manager.context.Queue.return_value.close.assert_called_once()

    def test_shutdown_after_a_worker_could_not_start_does_not_raise(self):
        # A real, unstarted Process: joining it raises AssertionError, as in A34.
        class Unstartable(mp.get_context("spawn").Process):
            def start(self):
                raise OSError("no memory")

        manager = self.new_manager(max_parallel_jobs=1)
        self.addCleanup(manager.store.close)
        manager.context = mock.Mock()
        manager.context.Process.side_effect = lambda **kwargs: Unstartable(**kwargs)
        job = manager.submit("solve", {"problem": "n_queens"}, "t")

        manager.shutdown()

        self.assertEqual(job.status, "failed")
        self.assertIsNone(job.process)

    def test_a_reader_thread_that_cannot_start_fails_the_job_and_ends_its_worker(self):
        # A48 (#709): the error left _start while the worker ran, so the job kept its slot for good.
        request = {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl", "options": {}}
        first, second = (self.manager.submit("solve", request, "t") for _ in range(2))
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)
        context, workers = manager.context, []

        def process(**kwargs):
            workers.append(context.Process(**kwargs))
            return workers[-1]

        def end_workers():
            for worker in workers:
                if worker.is_alive():
                    worker.kill()
                worker.join()

        self.addCleanup(end_workers)
        manager.context = mock.Mock(wraps=context)
        manager.context.Process.side_effect = process
        start = threading.Thread.start

        def no_thread_for_the_first_job(thread):
            if thread.name == f"job-{first.id}":
                raise RuntimeError("can't start new thread")
            start(thread)

        with mock.patch.object(threading.Thread, "start", no_thread_for_the_first_job), self.assertLogs("sat_web.manager", "ERROR"):
            manager._schedule()

        self.assertEqual([first.status, second.status], ["failed", "queued"])
        self.assertIn("can't start new thread", first.error)
        workers[0].join(10)  # terminated, not waited for: _start runs under the lock
        self.assertFalse(workers[0].is_alive())

        self.timer.call_args.args[1]()  # the retry timer fires
        self.assertEqual(second.status, "running")
        manager.shutdown()
        self.assertEqual([first.status, first.process, second.process], ["failed", None, None])


class FailedWriteTests(ManagerCase):
    """A47 (#708): one failed database write ended the reader thread, and the queue stopped for good."""

    FULL = sqlite3.OperationalError("database or disk is full")

    def test_a_failed_row_write_fails_the_job_ends_its_worker_and_starts_the_next(self):
        # The second case runs for minutes: the worker ends only when the manager ends it.
        slow = [{"variables": 20, "ratio": 3, "seed": 1}, {"variables": 300, "ratio": 4.26, "seed": 1}]
        first = self.manager.submit("benchmark", {"problems": ["random_3sat"], "segments": slow, "solvers": ["dpll"], "timeout": None}, "t")
        second = self.manager.submit("solve", {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl", "options": {}}, "t")
        manager = self.manager
        self.addCleanup(manager.shutdown)
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)

        with mock.patch.object(manager.store, "add_row", side_effect=self.FULL) as add_row, self.assertLogs("sat_web.manager", "ERROR"):
            manager._schedule()
            worker = first.process
            first.reader.join(30)

        add_row.assert_called_once()
        self.assertEqual(first.status, "failed")
        self.assertIn("OperationalError: database or disk is full", first.error)
        self.assertFalse(worker.is_alive())
        self.assertIsNotNone(second.started_at)
        second.reader.join(30)
        self.assertEqual(second.status, "done")

    def test_an_error_while_the_last_events_are_drained_is_not_lost(self):
        # An OSError from a write looked like a closed queue there: the job blamed its worker ("stopped unexpectedly").
        job = self.job_in("running", process=mock.Mock())
        job.process.is_alive.return_value = False
        events = mock.Mock()
        events.get.side_effect = [queue.Empty, RunEvent(EVENT_ROW, payload={"row": {"index": 0}}), RunEvent(EVENT_DONE, "finished"), queue.Empty]

        with mock.patch.object(self.manager.store, "add_row", side_effect=OSError("disk full")), self.assertLogs("sat_web.manager", "ERROR"):
            self.manager._reader(job, events)

        self.assertEqual(job.status, "failed")
        self.assertIn("OSError: disk full", job.error)

    def test_a_disk_that_stays_full_does_not_stop_the_queue(self):
        # The end of the job is a write too.
        job = self.job_in("running", process=mock.Mock(), terminal_seen=True)
        with (
            mock.patch.object(self.manager.store, "update_job", side_effect=self.FULL),
            mock.patch.object(self.manager, "_schedule") as schedule,
            self.assertLogs("sat_web.manager", "ERROR"),
        ):
            self.manager._finalize(job, 0)

        self.assertEqual((job.status, job.process), ("done", None))
        self.assertIn("could not be saved", job.logs[-1][1])
        schedule.assert_called_once()

    def test_a_result_that_cannot_be_saved_is_not_shown(self):
        # A failed job must not show "SAT, verified" until the next restart.
        for kind, name in ((EVENT_RESULT, "result"), (EVENT_INSTANCE, "instance"), (EVENT_ENVIRONMENT, "environment")):
            with self.subTest(event=kind):
                job = self.job_in("running")
                with mock.patch.object(self.manager.store, "update_job", side_effect=self.FULL), self.assertRaises(sqlite3.OperationalError):
                    self.manager._apply(job, RunEvent(kind, payload={"status": "SAT"}))
                self.assertIsNone(getattr(job, name))

    def test_a_simplified_formula_that_cannot_be_saved_does_not_fail_an_answered_job(self):
        # PRE-5: the instance comes a second time after the result, with the simplified formula.
        job = self.job_in("running", result={"status": "SAT"}, instance={"name": "first"})
        with mock.patch.object(self.manager.store, "update_job", side_effect=self.FULL):
            self.manager._apply(job, RunEvent(EVENT_INSTANCE, payload={"name": "second"}))
        self.assertEqual((job.status, job.instance), ("running", {"name": "first"}))
        self.assertIn("The simplified formula cannot be shown: OperationalError: database or disk is full", job.logs[-1][1])

    def test_shutdown_saves_an_end_that_could_not_be_saved(self):
        job = self.job_in("running", terminal_seen=True)
        with mock.patch.object(self.manager.store, "update_job", side_effect=self.FULL), self.assertLogs("sat_web.manager", "ERROR"):
            self.manager._finalize(job, 0)

        self.manager.shutdown()

        self.assertEqual([record["status"] for record in self.manager.store.load_jobs()], ["done"])

    def test_shutdown_does_not_save_an_end_again_that_was_saved(self):
        self.manager._finalize(self.job_in("running", terminal_seen=True), 0)
        with mock.patch.object(self.manager.store, "update_job") as save:
            self.manager.shutdown()
        save.assert_not_called()

    def test_shutdown_stops_the_running_jobs_before_it_saves_the_queued_ones(self):
        # On a slow disk, each save can take a while.
        running = self.job_in("running", cancel_event=mock.Mock(), process=mock.Mock())
        self.manager.submit("solve", {"problem": "n_queens"}, "t")
        stopped_first = []
        with mock.patch.object(self.manager.store, "update_job", side_effect=lambda *_, **__: stopped_first.append(running.cancel_event.set.called)):
            self.manager.shutdown()
        self.assertEqual(stopped_first, [True])

    def test_a_submit_that_outlives_the_shutdown_starts_no_worker(self):
        # #751: a submit runs on a pool thread, and shutdown() does not wait for it. Nothing would stop its worker.
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)
        insert = manager.store.insert_job

        def the_server_stops_meanwhile(values):
            job_id = insert(values)
            manager.shutdown()
            return job_id

        with mock.patch.object(manager.store, "insert_job", side_effect=the_server_stops_meanwhile), mock.patch.object(manager, "_start") as start:
            manager.submit("solve", {"problem": "n_queens"}, "t")
        start.assert_not_called()
        after = self.new_manager()
        self.addCleanup(after.store.close)
        self.assertEqual([job.status for job in after.jobs.values()], ["interrupted"])

    def test_shutdown_on_a_full_disk_still_ends_the_running_jobs(self):
        # #727: the failed write of a queued job left shutdown before it reached the running ones.
        process = mp.get_context("spawn").Process(target=time.sleep, args=(60,))
        process.start()
        self.addCleanup(process.join)
        self.addCleanup(process.kill)
        running = self.job_in("running", cancel_event=mock.Mock(), process=process)
        queued = self.manager.submit("solve", {"problem": "n_queens"}, "t")

        with mock.patch.object(self.manager.store, "update_job", side_effect=self.FULL), self.assertLogs("sat_web.manager", "ERROR"):
            self.manager.shutdown()

        self.assertEqual(queued.status, "interrupted")
        running.cancel_event.set.assert_called_once_with()
        process.join(10)
        self.assertFalse(process.is_alive())

    def test_one_job_that_cannot_be_saved_does_not_stop_the_other_saves_of_a_shutdown(self):
        done = [self.job_in("done", end_unsaved=True) for _ in range(2)]
        save = self.manager.store.update_job

        def refuse_the_first(job_id, **values):
            if job_id == done[0].id:
                raise ValueError("this one cannot be saved")
            save(job_id, **values)

        with mock.patch.object(self.manager.store, "update_job", side_effect=refuse_the_first), self.assertLogs("sat_web.manager", "ERROR"):
            self.manager.shutdown()

        records = {record["id"]: record for record in self.manager.store.load_jobs()}
        self.assertEqual([records[job.id]["status"] for job in done], ["queued", "done"])
        self.assertEqual(records[done[1].id]["logs"][-1][1], "The server tries again to save the end of this job.")

    def test_a_failed_start_on_a_full_disk_leaves_the_scheduling_pass(self):
        job = self.manager.submit("solve", {"problem": "n_queens"}, "t")
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)
        manager.context = mock.Mock()
        with mock.patch.object(manager.store, "update_job", side_effect=self.FULL), self.assertLogs("sat_web.manager", "ERROR"):
            manager._schedule()

        self.assertEqual(job.status, "failed")
        self.assertIn("database or disk is full", job.error)
        self.assertTrue(manager._retry_armed)

    def test_stop_on_a_queued_job_on_a_full_disk_still_ends_it(self):
        # #732: the failed write left cancel before the publish, so pages kept showing the job as queued.
        job = self.manager._create("export", {"jobs": [], "files": []}, "t", lambda workdir: (workdir / "snapshot.jsonl").write_text("x"))
        messages = []
        self.manager.publish = messages.append

        with mock.patch.object(self.manager.store, "update_job", side_effect=self.FULL), self.assertLogs("sat_web.manager", "ERROR"):
            self.manager.cancel(job.id)

        self.assertEqual([m["job"]["status"] for m in messages if m["type"] == "job"], ["cancelled"])
        self.assertEqual(list(job.workdir.iterdir()), [])
        self.assertTrue(job.end_unsaved)

    LOCKED = sqlite3.OperationalError("database is locked")

    def test_a_delete_that_fails_keeps_the_job_and_can_be_repeated(self):
        # #733: the job left the list first, so a second delete found nothing, and a restart brought the job back.
        job = self.job_in("done")
        job.workdir.mkdir(parents=True)
        self.manager.store.add_row(job.id, 0, {"index": 0})
        messages = []
        self.manager.publish = messages.append
        with mock.patch.object(self.manager.store, "delete_job", side_effect=self.LOCKED), self.assertRaises(sqlite3.OperationalError):
            self.manager.delete(job.id)
        self.assertIs(self.manager.get(job.id), job)
        self.assertTrue(job.workdir.is_dir())
        self.assertEqual(messages, [])

        self.manager.delete(job.id)

        self.assertEqual(self.manager.jobs, {})
        self.assertEqual((self.manager.store.load_jobs(), self.manager.store.row_counts()), ([], {}))
        self.assertFalse(job.workdir.exists())
        self.assertEqual(messages, [{"type": "deleted", "job_id": job.id}])

    def test_a_delete_on_a_full_disk_frees_the_files_first_and_tries_again(self):
        # SQLite cannot delete on a disk with no free space at all: the files of the job make it.
        job = self.job_in("done")
        job.workdir.mkdir(parents=True)
        delete_job = self.manager.store.delete_job

        def full_while_the_files_are_there(*args):
            if job.workdir.exists():
                raise self.FULL
            delete_job(*args)

        with mock.patch.object(self.manager.store, "delete_job", side_effect=full_while_the_files_are_there):
            self.manager.delete(job.id)

        self.assertEqual((self.manager.jobs, self.manager.store.load_jobs()), ({}, []))

        # A queued job that stays listed can still run, so it keeps its files.
        queued = self.job_in("queued")
        queued.workdir.mkdir(parents=True)
        with mock.patch.object(self.manager.store, "delete_job", side_effect=self.FULL), self.assertRaises(sqlite3.OperationalError):
            self.manager.delete(queued.id)
        self.assertTrue(queued.workdir.is_dir())

    def test_a_delete_that_fails_halfway_changes_nothing(self):
        # One transaction: a job that stays listed keeps its rows, and its export is not marked outdated.
        job = self.job_in("done")
        self.manager.store.add_row(job.id, 0, {"index": 0})
        job.kind = "benchmark"
        export = self.manager._create("export", {"jobs": [job.id], "files": []}, "t")
        export.status, export.result = "done", {"fingerprint": "f"}
        self.manager.store.update_job(export.id, result=export.result)

        def stored_results():
            return {record["id"]: record["result"] for record in self.manager.store.load_jobs()}

        for statement in ("DELETE ON jobs", "UPDATE ON jobs"):
            with self.subTest(fails=statement):
                self.manager.store._execute(f"CREATE TRIGGER full BEFORE {statement} BEGIN SELECT RAISE(ABORT, 'full'); END")
                with self.assertRaises(sqlite3.DatabaseError):
                    self.manager.delete(job.id)
                self.manager.store._execute("DROP TRIGGER full")

                self.assertEqual([row["index"] for row in self.manager.rows(job)], [0])
                self.assertEqual(export.result, {"fingerprint": "f"})
                self.assertEqual(stored_results(), {job.id: None, export.id: {"fingerprint": "f"}})

        self.manager.delete(job.id)
        self.assertEqual(export.result, {"fingerprint": "f", "outdated": True})
        self.assertEqual(stored_results(), {export.id: export.result})

    def test_delete_finished_on_a_full_disk_goes_on_and_names_the_job_that_stayed(self):
        # #733: it stopped at the first such job, and the ones after it can free space.
        first, second, third = (self.job_in("done") for _ in range(3))
        delete_job = self.manager.store.delete_job

        def fail_for_the_second(job_id, *args):
            if job_id == second.id:
                raise self.FULL
            delete_job(job_id, *args)

        message = "2 jobs deleted; J2 could not be deleted: OperationalError: database or disk is full"
        with mock.patch.object(self.manager.store, "delete_job", side_effect=fail_for_the_second), self.assertRaisesRegex(RuntimeError, message):
            self.manager.clear_finished()

        self.assertEqual(list(self.manager.jobs), [second.id])
        self.assertEqual(self.manager.clear_finished(), [second.id])

    def test_delete_finished_tries_again_when_a_later_job_freed_space(self):
        # A quota that is used up reads as an I/O error.
        first, second = (self.job_in("done") for _ in range(2))
        delete_job = self.manager.store.delete_job

        def no_room_until_the_second_is_gone(job_id, *args):
            if job_id == first.id and second.id in self.manager.jobs:
                raise sqlite3.OperationalError("disk I/O error")
            delete_job(job_id, *args)

        with mock.patch.object(self.manager.store, "delete_job", side_effect=no_room_until_the_second_is_gone):
            self.assertEqual(self.manager.clear_finished(), [second.id, first.id])

    def test_delete_finished_stops_at_a_locked_database(self):
        # Only a full disk makes another try worth it.
        for _ in range(3):
            self.job_in("done")
        with mock.patch.object(self.manager.store, "delete_job", side_effect=self.LOCKED) as delete_job, self.assertRaisesRegex(RuntimeError, "0 jobs deleted; J1, J2, J3 could not be deleted: .*locked"):
            self.manager.clear_finished()
        delete_job.assert_called_once()

    def test_the_server_starts_on_a_full_disk_when_a_job_was_still_active(self):
        # #735: the failed write left the constructor, so the user could not delete jobs to free space.
        job, queued = (self.manager.submit("solve", {"problem": "n_queens"}, "t") for _ in range(2))
        self.manager.store.update_job(job.id, status="running")

        with mock.patch.object(Store, "update_job", side_effect=self.FULL) as update_job, self.assertLogs("sat_web.manager", "ERROR"):
            manager = self.new_manager()
        self.addCleanup(manager.store.close)

        update_job.assert_called_once()
        self.assertEqual([(s["id"], s["status"]) for s in manager.summaries()], [(job.id, "interrupted"), (queued.id, "interrupted")])
        self.assertEqual(manager.get(job.id).error, "The server stopped while this job was running.")

    PASTED = {"problem": "dimacs", "params": {"cnf": {"name": "x.cnf", "text": "p cnf 1 1\n1 0\n"}}, "solver": "cdcl", "options": {}}

    def test_a_submit_whose_formula_cannot_be_saved_leaves_no_job(self):
        # #736: the user got an error, but the job stayed queued and ran later.
        manager = self.manager
        update_job = manager.store.update_job

        def full_for_the_formula(job_id, **values):
            if "request" in values:
                raise self.FULL
            update_job(job_id, **values)

        def write_a_part(workdir, files):
            workdir.mkdir(parents=True)
            (workdir / "part").write_text("x")
            raise OSError("disk full")

        with mock.patch("sat_web.manager.write_inputs", side_effect=write_a_part):
            for name, failure in (("update_job", full_for_the_formula), ("delete_job", self.FULL)):
                # In the second round the record cannot be deleted either: the error is still the first one.
                with self.subTest(also_fails=name), mock.patch.object(manager.store, "update_job", side_effect=full_for_the_formula):
                    with mock.patch.object(manager.store, name, side_effect=failure), self.assertRaisesRegex(sqlite3.OperationalError, "full"):
                        manager.submit("solve", self.PASTED, "t")
                self.assertEqual(manager.jobs, {})
                self.assertEqual(manager.unlisted_submits, 0)
                self.assertEqual(list(manager.settings.jobs_dir.glob("*/*")), [])
                if name == "update_job":
                    self.assertEqual(manager.store.load_jobs(), [])

    def test_no_other_thread_can_start_or_renumber_a_job_while_its_formula_is_written(self):
        manager = self.manager
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)

        def another_job_ends_and_the_numbering_restarts(workdir, files):
            with mock.patch.object(manager, "_start") as start:
                manager._schedule()
            start.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "Delete every job first"):
                manager.reset_numbering()

        with mock.patch("sat_web.manager.write_inputs", side_effect=another_job_ends_and_the_numbering_restarts) as write, mock.patch.object(manager, "_start") as start:
            job = manager.submit("solve", self.PASTED, "t")
        write.assert_called_once()
        start.assert_called_once_with(job)


def send_a_large_event(_kind, _request, _workdir, event_queue, *_):
    """A worker whose event is larger than the pipe's buffer, so that it blocks until the server reads it."""

    event_queue.put(RunEvent(EVENT_LOG, "x" * 10_000_000))
    time.sleep(60)


def close_the_queue_and_exit_late(_kind, _request, _workdir, event_queue, *_):
    event_queue.put(RunEvent(EVENT_LOG, "last line"))
    event_queue.close()
    event_queue.join_thread()
    time.sleep(2.5)  # longer than the reader's join
    os._exit(7)


class TagTests(ManagerCase):
    """One interpreter per tag, checked and changed under one hold of the lock (plan tagged-benchmarks, 1, 3, 4 and 5)."""

    def benchmark(self, interpreter="python", tag=None, status="done"):
        job = self.manager.submit("benchmark", {"problems": ["n_queens"], "interpreter": interpreter}, "t", tag=tag)
        job.status = status
        return job

    def assert_mixed(self, tag, interpreter, action):
        with self.assertRaises(ParamError) as refused:
            action()
        self.assertEqual(list(refused.exception.errors), ["tag"])
        self.assertIn(f'"{tag}"', refused.exception.errors["tag"])
        self.assertIn(interpreter, refused.exception.errors["tag"])

    def test_a_start_that_would_mix_interpreters_leaves_nothing(self):
        self.benchmark("python", "encodings")

        self.assert_mixed("encodings", "Python", lambda: self.benchmark("pypy", "encodings"))

        self.assertEqual(len(self.manager.jobs), 1)
        self.assertEqual(len(self.manager.store.load_jobs()), 1)
        self.assertEqual(self.benchmark("pypy", "other").id, 2)  # the refused start used up no job number

    def test_a_tag_change_that_would_mix_interpreters_changes_nothing(self):
        self.benchmark("pypy", "speed")
        other = self.benchmark("python", "encodings")

        self.assert_mixed("speed", "PyPy", lambda: self.manager.set_tag(other.id, "speed"))

        self.assertEqual(other.tag, "encodings")
        self.assertEqual([job["tag"] for job in self.manager.store.load_jobs()], ["speed", "encodings"])

    def test_a_tag_is_free_again_once_no_benchmark_has_it(self):
        changed, deleted = self.benchmark("python", "a"), self.benchmark("python", "b")
        self.manager.set_tag(changed.id, None)
        self.manager.delete(deleted.id)

        self.assertEqual([self.benchmark("pypy", tag).tag for tag in ("a", "b")], ["a", "b"])

    def test_the_only_benchmark_of_a_tag_keeps_it_when_it_is_set_again(self):
        job = self.benchmark("python", "a")

        self.assertEqual(self.manager.set_tag(job.id, "a").tag, "a")

    def test_the_tag_of_an_active_benchmark_is_fixed(self):
        for status in ("queued", "running", "cancelling"):
            with self.subTest(status=status):
                job = self.benchmark("python", "a", status)
                for tag in ("b", None):
                    with self.assertRaisesRegex(RuntimeError, status):
                        self.manager.set_tag(job.id, tag)
                self.assertEqual(job.tag, "a")

    def test_a_job_from_before_the_interpreter_field_counts_with_the_one_it_ran_on(self):
        old = self.manager.submit("benchmark", {"problems": ["n_queens"]}, "t")
        old.status, old.environment = "done", {"python_implementation": "PyPy"}
        self.manager.set_tag(old.id, "old")

        self.assert_mixed("old", "PyPy", lambda: self.benchmark("python", "old"))

    def test_two_starts_of_a_new_tag_at_once_do_not_mix_interpreters(self):
        # Both threads are past any check made before the record is written, and only then go on.
        both = threading.Barrier(2, timeout=10)
        insert_job = self.manager.store.insert_job

        def insert_together(values):
            both.wait()
            return insert_job(values)

        results = {}
        formula = {"cnf": {"name": "a.cnf", "text": "p cnf 1 1\n1 0\n"}}  # gives each start a folder

        def start(interpreter):
            try:
                results[interpreter] = self.manager.submit("benchmark", {"problems": ["dimacs"], "segments": [formula], "interpreter": interpreter}, "t", tag="new")
            except ParamError as exc:
                results[interpreter] = exc

        with mock.patch.object(self.manager.store, "insert_job", insert_together):
            threads = [threading.Thread(target=start, args=(name,)) for name in ("python", "pypy")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)

        refused = [result for result in results.values() if isinstance(result, ParamError)]
        self.assertEqual((len(results), len(refused)), (2, 1), results)
        [kept] = self.manager.jobs.values()
        [stored] = self.manager.store.load_jobs()
        self.assertEqual((stored["id"], stored["tag"]), (kept.id, "new"))
        self.assertEqual([path.name for path in self.manager.settings.jobs_dir.glob("*")], [str(kept.id)])

    def test_only_a_benchmark_can_have_a_tag(self):
        solve = self.job_in("done")
        for tag in ("a", None):
            with self.assertRaisesRegex(ParamError, "only a benchmark"):
                self.manager.set_tag(solve.id, tag)
        for kind, request in (("solve", {"problem": "n_queens"}), ("export", {"jobs": [1], "files": []})):
            with self.assertRaisesRegex(ParamError, "only a benchmark"):
                self.manager.submit(kind, request, "t", tag="a")
        self.assertEqual(list(self.manager.jobs), [solve.id])

    def test_the_server_starts_when_the_tag_column_cannot_be_added(self):
        # The first start after the update, on a full disk (#735).
        class FullDisk(sqlite3.Connection):
            def execute(self, sql, *parameters):
                if sql.startswith("ALTER TABLE"):
                    raise sqlite3.OperationalError("database or disk is full")
                return super().execute(sql, *parameters)

        connect = sqlite3.connect
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wizsat.db"
            with mock.patch("sat_web.store.ADDED_COLUMNS", {"environment": "TEXT"}):
                before = Store(path)
            before.insert_job({"kind": "benchmark", "title": "old", "status": "done"})
            before.close()
            with mock.patch("sat_web.store.sqlite3.connect", lambda *args, **kwargs: connect(*args, factory=FullDisk, **kwargs)):
                with self.assertLogs("sat_web.store", "ERROR") as logged:
                    held = Store(path)
            self.assertIn("tag", logged.output[0])
            self.assertEqual([job["title"] for job in held.load_jobs()], ["old"])
            held.insert_job({"kind": "solve", "title": "new", "status": "done"})
            held.close()

            after = Store(path)  # the next start adds it
            self.assertEqual([job["tag"] for job in after.load_jobs()], [None, None])
            after.close()

    def test_a_tag_that_cannot_be_saved_is_not_shown(self):
        job = self.benchmark("python", "a")
        with mock.patch.object(self.manager.store, "update_job", side_effect=sqlite3.OperationalError("database or disk is full")):
            with self.assertRaises(sqlite3.OperationalError):
                self.manager.set_tag(job.id, "b")

        self.assertEqual(job.tag, "a")

    def test_a_tag_survives_a_restart(self):
        self.benchmark("python", "a")
        self.benchmark("python")

        restarted = self.new_manager()
        self.addCleanup(restarted.store.close)
        self.assertEqual([job.tag for job in restarted.jobs.values()], ["a", None])


class GroupTests(ManagerCase):
    """Many tagged benchmarks from one call, all or none (plan tagged-benchmarks, requirement 15)."""

    # A formula gives each benchmark a folder, so a leftover one shows.
    REQUEST = {"problems": ["dimacs"], "segments": [{"cnf": {"name": "a.cnf", "text": "p cnf 1 1\n1 0\n"}}], "interpreter": "python"}
    STARTS = [(REQUEST, "one"), (REQUEST, "two"), (REQUEST, "three")]

    def assert_nothing_left(self):
        self.assertEqual(self.manager.jobs, {})
        self.assertEqual(self.manager.store.load_jobs(), [])
        self.assertEqual(list(self.manager.settings.jobs_dir.glob("*")), [])
        self.assertEqual(self.manager.unlisted_submits, 0)

    def before_the_third_record(self, action):
        insert, calls = self.manager.store.insert_job, []

        def call(values):
            calls.append(values)
            if len(calls) == 3:
                action()
            return insert(values)

        return mock.patch.object(self.manager.store, "insert_job", side_effect=call)

    def test_the_jobs_are_made_in_the_order_of_the_list_and_scheduled_once(self):
        with mock.patch.object(self.manager, "_schedule", side_effect=lambda: listed.append(list(self.manager.jobs))) as schedule:
            listed = []
            jobs = self.manager.submit_group("a", self.STARTS)

        self.assertEqual([(job.id, job.title, job.tag, job.status) for job in jobs], [(1, "one", "a", "queued"), (2, "two", "a", "queued"), (3, "three", "a", "queued")])
        self.assertEqual([(job["title"], job["tag"]) for job in self.manager.store.load_jobs()], [("one", "a"), ("two", "a"), ("three", "a")])
        schedule.assert_called_once_with()
        self.assertEqual(listed, [[1, 2, 3]])

    def test_a_group_that_fails_halfway_leaves_nothing_and_starts_nothing(self):
        # The queue is free, and another thread's _schedule runs at the worst moment: just before the failure.
        self.manager.settings = dataclasses.replace(self.manager.settings, max_parallel_jobs=4)

        def fail():
            other = threading.Thread(target=self.manager._schedule)
            other.start()
            other.join(10)
            self.assertFalse(other.is_alive())
            raise sqlite3.OperationalError("database or disk is full")

        with mock.patch.object(self.manager, "_start") as start:
            with self.before_the_third_record(fail), self.assertRaisesRegex(sqlite3.OperationalError, "full"):
                self.manager.submit_group("a", self.STARTS)

        start.assert_not_called()
        self.assert_nothing_left()

    def test_a_tag_that_cannot_be_saved_leaves_no_job_and_no_record_with_the_tag(self):
        # The database refuses the tag of the third job, then also the clean-up. A record left with the tag would join its group at the next start.
        self.manager.store._db.execute(
            "CREATE TEMP TRIGGER no_third_tag BEFORE UPDATE OF tag ON jobs WHEN NEW.id = 3 BEGIN SELECT RAISE(ABORT, 'no third tag'); END"
        )
        with self.assertRaisesRegex(sqlite3.Error, "no third tag"):
            self.manager.submit_group("a", self.STARTS)
        self.assert_nothing_left()

        self.manager.store._db.execute("DROP TRIGGER no_third_tag")
        self.manager.store._db.execute(
            "CREATE TEMP TRIGGER no_sixth_tag BEFORE UPDATE OF tag ON jobs WHEN NEW.id = 6 BEGIN SELECT RAISE(ABORT, 'no sixth tag'); END"
        )
        with mock.patch.object(self.manager.store, "delete_job", side_effect=sqlite3.OperationalError("database or disk is full")):
            with self.assertLogs("sat_web.manager", "ERROR"), self.assertRaisesRegex(sqlite3.Error, "no sixth tag"):
                self.manager.submit_group("a", self.STARTS)
        self.assertEqual(self.manager.jobs, {})
        self.assertEqual([(job["id"], job["tag"]) for job in self.manager.store.load_jobs()], [(4, None), (5, None), (6, None)])

    def test_a_record_that_cannot_be_deleted_does_not_keep_the_others(self):
        delete = self.manager.store.delete_job

        def fail_for_the_first(job_id, *args):
            if job_id == 1:
                raise sqlite3.OperationalError("database or disk is full")
            return delete(job_id, *args)

        def fail():
            raise sqlite3.OperationalError("disk I/O error")

        with self.before_the_third_record(fail), mock.patch.object(self.manager.store, "delete_job", side_effect=fail_for_the_first):
            with self.assertLogs("sat_web.manager", "ERROR"), self.assertRaisesRegex(sqlite3.OperationalError, "I/O"):
                self.manager.submit_group("a", self.STARTS)

        self.assertEqual(self.manager.jobs, {})
        self.assertEqual([(job["id"], job["tag"]) for job in self.manager.store.load_jobs()], [(1, None)])

    def test_a_server_that_stops_meanwhile_keeps_the_formulas_of_the_saved_jobs(self):
        # Review of #610: a closed store deletes no record, but the clean-up removed the folder, and Rerun then found no formula.
        with self.before_the_third_record(self.manager.store.close), self.assertRaisesRegex(RuntimeError, "closed"):
            self.manager.submit_group("a", self.STARTS)

        restarted = self.new_manager()
        self.addCleanup(restarted.store.close)
        self.assertEqual([(job.title, job.status, job.tag) for job in restarted.jobs.values()], [("one", "interrupted", None), ("two", "interrupted", None)])
        for job in restarted.jobs.values():
            self.assertEqual(restarted.full_request(job), self.REQUEST)

    def test_a_full_disk_gets_the_space_of_the_files_before_the_records_are_deleted(self):
        delete, folders = self.manager.store.delete_job, self.manager.settings.jobs_dir

        def needs_space(job_id, *args):
            if (folders / str(job_id)).exists():
                raise sqlite3.OperationalError("database or disk is full")
            return delete(job_id, *args)

        def fail():
            raise sqlite3.OperationalError("database or disk is full")

        with self.before_the_third_record(fail), mock.patch.object(self.manager.store, "delete_job", side_effect=needs_space):
            with self.assertRaisesRegex(sqlite3.OperationalError, "full"):
                self.manager.submit_group("a", self.STARTS)

        self.assert_nothing_left()

    def test_the_clean_up_on_a_full_disk_accepts_a_job_without_a_folder(self):
        # A benchmark without a pasted formula has no folder before it starts.
        delete, tried = self.manager.store.delete_job, set()

        def full_at_the_first_try(job_id, *args):
            if job_id not in tried:
                tried.add(job_id)
                raise sqlite3.OperationalError("database or disk is full")
            return delete(job_id, *args)

        def fail():
            raise sqlite3.OperationalError("database or disk is full")

        starts = [({"problems": ["n_queens"], "interpreter": "python"}, title) for title in ("one", "two", "three")]
        with self.before_the_third_record(fail), mock.patch.object(self.manager.store, "delete_job", side_effect=full_at_the_first_try):
            with self.assertNoLogs("sat_web.manager", "ERROR"), self.assertRaisesRegex(sqlite3.OperationalError, "full"):
                self.manager.submit_group("a", starts)

        self.assertEqual(tried, {1, 2})
        self.assert_nothing_left()

    def test_a_tag_taken_by_another_interpreter_meanwhile_refuses_the_whole_group(self):
        def take_the_tag():
            self.manager.submit("benchmark", {"problems": ["n_queens"], "interpreter": "pypy"}, "other", tag="a")

        with self.before_the_third_record(take_the_tag), self.assertRaisesRegex(ParamError, '"a" run on PyPy'):
            self.manager.submit_group("a", self.STARTS)

        self.assertEqual([job.title for job in self.manager.jobs.values()], ["other"])
        self.assertEqual([job["title"] for job in self.manager.store.load_jobs()], ["other"])

    def test_a_tag_in_use_on_another_interpreter_uses_up_no_job_number(self):
        self.manager.submit("benchmark", {"problems": ["n_queens"], "interpreter": "pypy"}, "t", tag="a")

        with self.assertRaisesRegex(ParamError, '"a" run on PyPy'):
            self.manager.submit_group("a", self.STARTS)

        self.assertEqual([job.id for job in self.manager.submit_group("b", self.STARTS)], [2, 3, 4])


class RerunTagTests(ManagerCase):
    """A Rerun moves the tag to the new benchmark (plan tagged-benchmarks, requirements 18 and 19)."""

    REQUEST = {"problems": ["n_queens"], "interpreter": "python"}

    def benchmarks(self, *statuses, tag="a"):
        jobs = [self.manager.submit("benchmark", self.REQUEST, f"t{place}", tag=tag) for place in range(len(statuses))]
        for job, status in zip(jobs, statuses):
            job.status = status
        return jobs

    def rerun(self, job):
        return self.manager.submit("benchmark", self.REQUEST, job.title, tag=job.tag, rerun_of=job)

    def rerun_group(self, jobs, tag="a"):
        return self.manager.submit_group(tag, [(self.REQUEST, job.title) for job in jobs], rerun_of=jobs)

    def tags(self):
        """The tag of each job by number, checked to be the same in memory and in the database."""

        stored = {job["id"]: job["tag"] for job in self.manager.store.load_jobs()}
        self.assertEqual({job.id: job.tag for job in self.manager.jobs.values()}, stored)
        return stored

    def no_tag_for(self, job_id):
        """The database refuses to change the tag of this record, whatever statement does it."""

        self.manager.store._db.execute(
            f"CREATE TEMP TRIGGER fixed_tag BEFORE UPDATE OF tag ON jobs WHEN NEW.id = {job_id} BEGIN SELECT RAISE(ABORT, 'fixed tag'); END"
        )

    def before_the_first_record(self, change, job):
        """Run change(job) once, after the request is read and before the new benchmark is saved."""

        insert, changes = self.manager.store.insert_job, [change]

        def call(values):
            if changes:
                changes.pop()(job)
            return insert(values)

        return mock.patch.object(self.manager.store, "insert_job", side_effect=call)

    def test_a_rerun_moves_the_tag_to_the_new_benchmark(self):
        [old, other] = self.benchmarks("done", "done")
        rev = old.rev

        new = self.rerun(old)

        self.assertEqual(self.tags(), {old.id: None, other.id: "a", new.id: "a"})
        self.assertGreater(old.rev, rev)  # published, so open pages show it

    def test_the_tag_moves_in_one_transaction(self):
        # Whichever of the two records the database refuses, neither changes and no new job is left.
        [old] = self.benchmarks("failed")
        for refused in (old.id, old.id + 1):
            self.no_tag_for(refused)
            for start in (lambda: self.rerun(old), lambda: self.rerun_group([old])):
                with self.assertRaisesRegex(sqlite3.Error, "fixed tag"):
                    start()
                self.assertEqual(self.tags(), {old.id: "a"})
                self.manager.store._db.execute("DELETE FROM sqlite_sequence")  # the next try takes the same number
            self.manager.store._db.execute("DROP TRIGGER fixed_tag")

    def test_a_rerun_that_cannot_be_saved_leaves_the_tag(self):
        [old] = self.benchmarks("done")
        with mock.patch.object(self.manager.store, "insert_job", side_effect=sqlite3.OperationalError("database or disk is full")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "full"):
                self.rerun(old)

        self.assertEqual(self.tags(), {old.id: "a"})

    def test_a_rerun_of_an_untagged_benchmark_moves_nothing(self):
        [untagged] = self.benchmarks("done", tag=None)
        self.assertIsNone(self.rerun(untagged).tag)
        self.tags()

    def test_a_rerun_whose_benchmark_lost_its_tag_meanwhile_leaves_nothing(self):
        # As when Rerun is pressed twice: a copy without the tag would run beside the one with it.
        for change in (lambda job: self.manager.set_tag(job.id, "b"), lambda job: self.manager.set_tag(job.id, None), lambda job: self.manager.delete(job.id)):
            [old] = self.benchmarks("done")
            before = list(self.manager.jobs)
            with self.before_the_first_record(change, old), self.assertRaisesRegex(ParamError, "changed meanwhile"):
                self.rerun(old)
            self.assertLessEqual(set(self.manager.jobs), set(before))
            self.tags()

    def test_a_group_rerun_moves_every_tag_in_the_order_of_the_jobs(self):
        jobs = self.benchmarks("failed", "done", "cancelled", "interrupted")

        unfinished = self.manager.unfinished("a")
        new = self.rerun_group(unfinished)

        self.assertEqual([job.id for job in unfinished], [1, 3, 4])
        self.assertEqual([(job.id, job.title) for job in new], [(5, "t0"), (6, "t2"), (7, "t3")])
        self.assertEqual(self.tags(), {1: None, 2: "a", 3: None, 4: None, 5: "a", 6: "a", 7: "a"})
        self.assertEqual(jobs[1].status, "done")

    def test_only_the_unfinished_benchmarks_of_the_tag_are_rerun(self):
        self.benchmarks("queued", "running", "done")
        self.benchmarks("failed", "cancelling", tag="b")
        self.benchmarks("failed", tag=None)

        self.assertEqual(self.manager.unfinished("a"), [])

    def test_a_benchmark_that_is_still_being_stopped_is_not_left_out_silently(self):
        # Review of #611: Rerun unfinished right after Stop all left out the one that was running.
        self.benchmarks("failed", "cancelling", "cancelled")

        with self.assertRaisesRegex(ParamError, "J2 is still being stopped"):
            self.manager.unfinished("a")

    def test_a_group_rerun_whose_benchmarks_changed_meanwhile_leaves_nothing(self):
        # As when Rerun unfinished is pressed twice: the second call would make copies without a tag.
        for change in (lambda job: self.manager.set_tag(job.id, None), lambda job: self.manager.delete(job.id)):
            first, second = jobs = self.benchmarks("failed", "failed")
            before = len(self.manager.jobs)
            with self.before_the_first_record(change, second), self.assertRaises(ParamError) as refused:
                self.rerun_group(jobs)
            self.assertEqual(list(refused.exception.errors), ["tag"])
            self.assertEqual(first.tag, "a")
            self.assertLessEqual(len(self.manager.jobs), before)
            self.assertEqual(len(self.tags()), len(self.manager.jobs))
            self.manager.set_tag(first.id, None)


class TagQueueTests(ManagerCase):
    """At most one tagged benchmark at a time, by job number (plan tagged-benchmarks, 6 to 8; ADR 0020)."""

    def setUp(self):
        super().setUp()
        # No worker process and no reader thread: each test reports the end of a job itself.
        self.manager.context = mock.Mock()
        patcher = mock.patch("threading.Thread")
        patcher.start()
        self.addCleanup(patcher.stop)

    def queue(self, *tags, slots=4):
        """One queued benchmark per tag, None for an untagged one; then the slots open."""

        jobs = [self.manager.submit("benchmark", {"problems": ["n_queens"], "interpreter": "python"}, "t", tag=tag) for tag in tags]
        self.manager.settings = dataclasses.replace(self.manager.settings, max_parallel_jobs=slots)
        self.manager._schedule()
        return jobs

    def assert_statuses(self, jobs, *statuses):
        self.assertEqual(tuple(job.status for job in jobs), statuses)

    def test_one_tagged_benchmark_runs_at_a_time_whatever_its_tag(self):
        jobs = self.queue("a", None, "b", "a", None)
        self.assert_statuses(jobs, "running", "running", "queued", "queued", "running")

        self.manager._schedule()  # as after a submit: a free slot does not help
        self.assert_statuses(jobs, "running", "running", "queued", "queued", "running")

        jobs[0].terminal_seen = True
        self.manager._finalize(jobs[0], 0)
        self.assert_statuses(jobs, "done", "running", "running", "queued", "running")
        jobs[2].terminal_seen = True
        self.manager._finalize(jobs[2], 0)
        self.assert_statuses(jobs, "done", "running", "done", "running", "running")

    def test_a_waiting_tagged_benchmark_takes_no_slot(self):
        jobs = self.queue("a", "b", None, None, slots=2)

        self.assert_statuses(jobs, "running", "queued", "running", "queued")

    def test_a_running_tagged_benchmark_takes_one_slot(self):
        # As with a job that is submitted later: its pass finds the tagged one running already.
        jobs = self.queue("a", "a", slots=2)
        jobs += self.queue(None, slots=2)

        self.assert_statuses(jobs, "running", "queued", "running")

    def test_the_end_of_an_untagged_job_starts_no_second_tagged_benchmark(self):
        jobs = self.queue("a", None, "a")

        self.manager._finalize(jobs[1], 0)

        self.assert_statuses(jobs, "running", "failed", "queued")

    def test_the_next_one_starts_when_a_tagged_benchmark_fails(self):
        jobs = self.queue("a", "b", "a")

        self.manager._finalize(jobs[0], -9)

        self.assert_statuses(jobs, "failed", "running", "queued")

    def test_the_next_one_starts_when_a_tagged_benchmark_is_cancelled_but_not_before_its_worker_ends(self):
        jobs = self.queue("a", "b", "a")

        self.manager.cancel(jobs[0].id)
        self.manager._schedule()
        self.assert_statuses(jobs, "cancelling", "queued", "queued")

        self.manager._finalize(jobs[0], 0)
        self.assert_statuses(jobs, "cancelled", "running", "queued")

    def test_a_tagged_benchmark_cancelled_while_it_waits_is_passed_over(self):
        jobs = self.queue("a", "b", "a")

        self.manager.cancel(jobs[1].id)
        self.assert_statuses(jobs, "running", "cancelled", "queued")

        self.manager._finalize(jobs[0], 0)
        self.assert_statuses(jobs, "failed", "cancelled", "running")

    def test_a_finished_tagged_benchmark_holds_the_next_one_until_its_worker_ends(self):
        # The status changes at the final event, before the worker exits. A start then would come before
        # the end time of the one before it, and the two would share the machine.
        for event, status in ((EVENT_DONE, "done"), (EVENT_ERROR, "failed")):
            with self.subTest(status=status):
                first, second = self.queue("a", "a")
                self.manager._apply(first, RunEvent(event, "end"))
                self.manager._schedule()
                self.assert_statuses((first, second), status, "queued")

                self.manager._finalize(first, 0)
                self.assert_statuses((first, second), status, "running")
                self.assertGreaterEqual(second.started_at, first.finished_at)
                self.manager._finalize(second, 0)
                self.manager.settings = dataclasses.replace(self.manager.settings, max_parallel_jobs=0)

    def test_no_change_to_a_benchmark_whose_worker_still_ends_starts_the_next_one(self):
        # Review of #609: the tag or the job can go between the final event and the worker's exit.
        for change in (lambda job: self.manager.set_tag(job.id, None), lambda job: self.manager.delete(job.id)):
            first, second = self.queue("a", "a")
            self.manager._apply(first, RunEvent(EVENT_DONE, "end"))
            change(first)
            self.manager._schedule()
            self.assertEqual(second.status, "queued")

            self.manager._finalize(first, 0)
            self.assertEqual(second.status, "running")
            self.manager._finalize(second, 0)
            self.manager.settings = dataclasses.replace(self.manager.settings, max_parallel_jobs=0)

    def test_an_untagged_job_does_not_take_the_slot_while_the_worker_ends(self):
        # Review of #609: it would run, perhaps for hours, before the tagged one that waited longer.
        jobs = self.queue("a", "a", None, slots=1)
        self.manager._apply(jobs[0], RunEvent(EVENT_DONE, "end"))
        self.manager._schedule()
        self.assert_statuses(jobs, "done", "queued", "queued")

        self.manager._finalize(jobs[0], 0)
        self.assert_statuses(jobs, "done", "running", "queued")

    def test_a_tagged_benchmark_that_cannot_start_does_not_hold_the_next_one(self):
        self.manager.context.Process.return_value.start.side_effect = [OSError("no memory"), None]
        with self.assertLogs("sat_web.manager", "ERROR"):
            jobs = self.queue("a", "a", "a")
        self.assert_statuses(jobs, "failed", "queued", "queued")

        self.timer.call_args.args[1]()  # the start retry (#424)

        self.assert_statuses(jobs, "failed", "running", "queued")

    def test_a_tagged_benchmark_interrupted_by_a_restart_does_not_hold_the_next_one(self):
        self.queue("a")
        restarted = self.new_manager(max_parallel_jobs=1)
        self.addCleanup(restarted.store.close)
        restarted.context = mock.Mock()

        job = restarted.submit("benchmark", {"problems": ["n_queens"], "interpreter": "python"}, "t", tag="a")

        self.assert_statuses(restarted.jobs.values(), "interrupted", "running")
        self.assertEqual(job.status, "running")

    def test_stop_all_starts_no_waiting_benchmark_of_the_tag(self):
        # At the worst moment, just after each benchmark is stopped, the worker of the running one ends and the queue goes on.
        jobs = self.queue("a", "a", "b", "a", None)
        cancel, ended = self.manager.cancel, []

        def cancel_and_end(job_id):
            job = cancel(job_id)
            if not ended:
                # A real thread: threading.Thread is a mock here, and _finalize must wait for the lock as the reader does.
                ended.append(True)
                _thread.start_new_thread(end, ())
                over.wait(0.5)
            return job

        def end():
            self.manager._finalize(jobs[0], 0)
            over.set()

        over = threading.Event()
        with mock.patch.object(self.manager, "cancel", side_effect=cancel_and_end):
            stopped = self.manager.stop_group("a")
        self.assertTrue(over.wait(10))

        self.assertEqual([job.id for job in stopped], [jobs[0].id, jobs[1].id, jobs[3].id])
        self.assert_statuses(jobs, "cancelled", "cancelled", "running", "cancelled", "running")
        self.assertEqual([jobs[1].started_at, jobs[3].started_at], [None, None])

    def test_stop_all_leaves_the_finished_benchmarks_alone(self):
        jobs = self.queue("a", "a", "a")
        jobs[0].terminal_seen = True
        self.manager._finalize(jobs[0], 0)

        self.assertEqual(self.manager.stop_group("a"), jobs[1:])
        self.assert_statuses(jobs, "done", "cancelling", "cancelled")
        self.assertEqual(self.manager.stop_group("a"), [jobs[1]])  # pressed again: it is still being stopped
        self.assertEqual(self.manager.stop_group("no such tag"), [])

    def test_a_server_that_dies_during_stop_all_leaves_the_rest_interrupted(self):
        class Died(BaseException):
            pass

        jobs = self.queue("a", "a", "a", "a")
        update = self.manager.store.update_job

        def die_at_the_third(job_id, **values):
            if job_id == jobs[2].id:
                raise Died
            update(job_id, **values)

        with mock.patch.object(self.manager.store, "update_job", side_effect=die_at_the_third), self.assertRaises(Died):
            self.manager.stop_group("a")

        restarted = self.new_manager(max_parallel_jobs=4)
        self.addCleanup(restarted.store.close)
        restarted.context = mock.Mock()
        restarted._schedule()
        self.assert_statuses(restarted.jobs.values(), "interrupted", "cancelled", "interrupted", "interrupted")
        self.assertEqual([job.tag for job in restarted.jobs.values()], ["a"] * 4)


def send_done_and_hang(kind, request, workdir, event_queue, *_):
    event_queue.put(RunEvent(EVENT_DONE, "Finished."))
    time.sleep(60)


def send_error_and_hang(kind, request, workdir, event_queue, *_):
    event_queue.put(RunEvent(EVENT_ERROR, "boom"))
    time.sleep(60)


def send_done_close_the_queue_and_hang(kind, request, workdir, event_queue, *_):
    event_queue.put(RunEvent(EVENT_DONE, "Finished."))
    event_queue.close()
    event_queue.join_thread()
    time.sleep(60)


class EventPipeTests(ManagerCase):
    """#734: the server kept the write end of a job's event pipe open, so the pipe never ended."""

    def start(self, worker):
        manager = self.manager
        self.addCleanup(manager.shutdown)
        manager.settings = dataclasses.replace(manager.settings, max_parallel_jobs=1)
        # Only the first job gets `worker`: its reader needs the lock to start the next job.
        with manager.lock, mock.patch("sat_web.manager.run_job", worker):
            manager._schedule()

    def test_a_worker_terminated_in_the_middle_of_an_event_ends_its_job(self):
        first = self.manager.submit("solve", {"problem": "n_queens"}, "t")
        second = self.manager.submit("solve", {"problem": "n_queens", "params": {"size": 4}, "solver": "cdcl", "options": {}}, "t")
        read_events = self.manager._read_events

        def terminate_then_read(job, event_queue, process):
            if job is first:
                while event_queue.empty():  # until the start of the event is in the pipe
                    time.sleep(0.01)
                self.manager.cancel(job.id)
                self.timer.call_args.args[1]()  # the Stop timer fires
                process.join()
            read_events(job, event_queue, process)

        self.manager._read_events = terminate_then_read
        self.start(send_a_large_event)
        first.reader.join(30)

        self.assertFalse(first.reader.is_alive(), "the reader still waits for the rest of the event")
        self.assertEqual(first.status, "cancelled")
        second.reader.join(30)
        self.assertEqual(second.status, "done")

    def test_a_pipe_found_ended_on_windows_waits_for_the_worker_too(self):
        # There, get() raises BrokenPipeError instead of EOFError when the worker closed its end between two reads.
        events = mock.Mock()
        events.get.side_effect = BrokenPipeError
        process = mock.Mock()
        with mock.patch("sat_web.manager.connection.wait") as wait:
            self.manager._read_events(self.job_in("running"), events, process)
        wait.assert_called_once_with([process.sentinel])

    def ended_as_hanging(self, *events, alive):
        """Whether _read_events ends the worker. Each event comes with its time, and None is a read that found nothing.

        `alive` tells for each such read whether the worker still runs.
        """

        def get(timeout):
            seconds, event = next(times, (clock.return_value, None))
            clock.return_value = seconds
            if event is None:
                raise queue.Empty
            return event

        times, process = iter(events), mock.Mock()
        process.is_alive.side_effect = alive
        with mock.patch("time.monotonic", return_value=0.0) as clock, mock.patch("sat_web.manager.CANCEL_GRACE_SECONDS", 3.0):
            self.manager._read_events(self.job_in("running"), mock.Mock(get=get), process)
        return process.terminate.called

    def test_only_a_worker_that_outlives_its_final_event_by_the_limit_is_ended(self):
        done, line = RunEvent(EVENT_DONE, "end"), RunEvent(EVENT_LOG, "line")
        for case, events, alive, ended in (
            ("it exits within the limit", [(0, done), (2, None)], [True, False], False),
            ("it has exited when the limit is over", [(0, done), (4, None)], [False], False),
            ("the job still runs", [(0, line), (4, None)], [True, False], False),
            ("a later event does not extend the limit", [(0, done), (2, line), (4, None)], [True, False], True),
        ):
            with self.subTest(case):
                self.assertEqual(self.ended_as_hanging(*events, alive=alive), ended)

    def test_a_tagged_benchmark_whose_worker_hangs_after_its_end_does_not_hold_the_next_one(self):
        # Review of #609: Stop does nothing on a finished job, so the tagged queue would wait for good.
        request = {"problems": ["n_queens"], "segments": [{"size": 4}], "solvers": ["cdcl"], "interpreter": "python"}
        for worker in (send_done_and_hang, send_done_close_the_queue_and_hang):
            with self.subTest(worker=worker.__name__), mock.patch("sat_web.manager.CANCEL_GRACE_SECONDS", 0.2):
                self.manager.settings = dataclasses.replace(self.manager.settings, max_parallel_jobs=0)
                first, second = (self.manager.submit("benchmark", request, "t", tag="a") for _ in range(2))
                self.start(worker)
                first.reader.join(20)

                self.assertFalse(first.reader.is_alive(), "the reader still waits for the worker")
                self.assertEqual(first.status, "done")
                self.assertIn("did not exit", first.logs[-2][1])
                second.reader.join(20)
                self.assertEqual(second.status, "done")

    def test_an_untagged_job_whose_worker_hangs_after_its_end_gets_its_end_time(self):
        # #772: only a tagged benchmark had the limit. Stop does nothing on a finished job, so the worker ran until the server stopped.
        for worker, status in ((send_done_and_hang, "done"), (send_done_close_the_queue_and_hang, "done"), (send_error_and_hang, "failed")):
            with self.subTest(worker=worker.__name__), mock.patch("sat_web.manager.CANCEL_GRACE_SECONDS", 0.2):
                self.manager.settings = dataclasses.replace(self.manager.settings, max_parallel_jobs=0)
                job = self.manager.submit("solve", {"problem": "n_queens"}, "t")
                self.start(worker)
                process = job.process
                job.reader.join(10)

                self.assertFalse(job.reader.is_alive(), "the reader still waits for the worker")
                self.assertFalse(process.is_alive())
                self.assertEqual(job.status, status)
                self.assertIsNotNone(job.finished_at)
                self.assertIn("did not exit", job.logs[-2][1])
                saved = next(record for record in self.manager.store.load_jobs() if record["id"] == job.id)
                self.assertEqual(saved["finished_at"], job.finished_at)
                self.assertEqual(saved["logs"][-1][1], f"Job {status}.")

    def test_a_worker_that_closes_its_queue_before_it_exits_keeps_its_slot_and_its_exit_code(self):
        # The end of the pipe is not the end of the process.
        job = self.manager.submit("solve", {"problem": "n_queens"}, "t")

        self.start(close_the_queue_and_exit_late)
        job.reader.join(30)

        self.assertEqual(job.status, "failed")
        self.assertEqual(job.error, "The worker process stopped unexpectedly (exit code 7).")



class LogLimitTests(ManagerCase):
    def test_the_last_lines_of_a_chatty_job_always_stream(self):
        # #419: lines over the per-second limit are held back until a later line opens a new
        # window. Nothing logs after the end, so the notice and "Job done." went missing.
        job = self.job_in("running")
        messages = []
        self.manager.publish = messages.append
        for index in range(70):
            self.manager._apply(job, RunEvent(EVENT_LOG, f"line {index}"))
        self.manager._apply(job, RunEvent(EVENT_DONE, "finished"))
        self.manager._finalize(job, 0)

        logs = [m for m in messages if m["type"] == "log"]
        self.assertTrue(logs[-2].get("synthetic"), logs[-2])
        self.assertEqual(logs[-1]["line"][1], "Job done.")
        self.assertEqual(logs[-2]["n"], logs[-1]["n"] - 1)


class RowMemoryTests(ManagerCase):
    def test_a_benchmark_keeps_no_row_list(self):
        # A6 (#104): every opened benchmark kept its rows in memory until it was deleted.
        # A42 (#578): a running one kept them until it ended.
        job = self.job_in("running")
        for index in range(3):
            self.manager._apply(job, RunEvent(EVENT_ROW, payload={"row": {"index": index, "status": "SAT"}}))
        self.assertEqual([row["index"] for row in self.manager.rows(job)], [0, 1, 2])  # running: rows still arrive
        self.assertEqual(job.row_count, 3)
        self.assertFalse(hasattr(job, "rows"))
        self.manager._apply(job, RunEvent(EVENT_DONE, "finished"))
        self.manager._finalize(job, 0)

        first = list(self.manager.rows(job))

        self.assertEqual(job.row_count, 3)
        self.assertEqual([row["index"] for row in first], [0, 1, 2])
        self.assertEqual(list(self.manager.rows(job)), first)
        self.assertFalse(hasattr(job, "rows"))

    def test_one_row_of_a_benchmark_is_read_alone(self):
        # The case and CNF views of one row must not decode every row of a big benchmark.
        job = self.job_in("running")
        for index in range(3):
            self.manager._apply(job, RunEvent(EVENT_ROW, payload={"row": {"index": index, "status": "SAT"}}))

        with mock.patch.object(self.manager.store, "row_texts", side_effect=AssertionError("read every row")):
            self.assertEqual(self.manager.row(job, 1), {"index": 1, "status": "SAT"})  # still running
            self.manager._apply(job, RunEvent(EVENT_DONE, "finished"))
            self.manager._finalize(job, 0)
            self.assertEqual(self.manager.row(job, 2), {"index": 2, "status": "SAT"})
            self.assertIsNone(self.manager.row(job, 7))


class RowBatchTests(ManagerCase):
    """#620: a read of many rows gives the store's lock back between batches."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("sat_web.store.ROW_BATCH", 2)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.job = self.job_in("running")
        for index in (4, 0, 3, 1, 2):  # a parallel benchmark stores them out of order
            self.manager.store.add_row(self.job.id, index, {"index": index})

    def during_the_read(self, action):
        """Patch the parser of the stored rows: `action` runs once, after the first row is parsed."""
        parse, calls = json.loads, []

        def loads(text):
            calls.append(text)
            if len(calls) == 1:
                action()
            return parse(text)

        return mock.patch("sat_web.store.json.loads", side_effect=loads)

    def test_a_row_is_stored_while_the_rows_are_read_and_each_row_comes_once_in_order(self):
        with self.during_the_read(lambda: self.manager.store.add_row(self.job.id, 5, {"index": 5})):
            rows = list(self.manager.rows(self.job))

        # Row 5 can be in the answer only when the read was still going on when it was stored.
        self.assertEqual([row["index"] for row in rows], [0, 1, 2, 3, 4, 5])

    def test_a_benchmark_deleted_during_the_read_is_an_error_not_a_part_of_its_rows(self):
        self.job.status = "done"
        with self.during_the_read(lambda: self.manager.delete(self.job.id)):
            with self.assertRaises(KeyError):
                list(self.manager.rows(self.job))

    def test_a_reply_never_closes_or_goes_on_with_another_job_after_a_delete(self):
        # A closed list would look complete; a new J1 could add its own rows to the old one's.
        for renumbered in (False, True):
            with self.subTest(renumbered=renumbered):
                job = self.job if not renumbered else self.job_in("running")
                for index in range(5):
                    self.manager.store.add_row(job.id, index, {"index": index})
                job.status = "done"
                pieces = self.manager.rows_reply(job)
                sent = next(pieces) + next(pieces)
                for other in list(self.manager.jobs):
                    self.manager.delete(other)
                if renumbered:
                    self.manager.reset_numbering()
                    new = self.job_in("running")
                    self.manager.store.add_row(new.id, 7, {"index": 7})
                with self.assertRaises(KeyError):
                    for piece in pieces:
                        sent += piece
                self.assertTrue(sent.endswith('{"index": 0}, {"index": 1}'), sent)


class CsvReplyTests(ManagerCase):
    """#624: the CSV reads the rows twice, first for the columns, then for the cells."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("sat_web.store.ROW_BATCH", 2)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.job = self.job_in("running")
        for index in range(5):
            self.store_row(index, {"size": 4})

    def store_row(self, index, params, job=None):
        row = BenchmarkRow(index, index, "n_queens", "n = 4", params, 1, "cdcl", "CDCL", "SAT", 0.5, 16, 80)
        self.manager.store.add_row((job or self.job).id, index, row.to_dict())

    def test_the_text_comes_in_one_piece_per_batch(self):
        pieces = list(self.manager.csv_reply([self.job]))
        self.assertEqual([piece.count("\n") for piece in pieces], [1, 2, 2, 1])

    def cases_of(self, pieces):
        return [row["case"] for row in csv.DictReader(io.StringIO("".join(pieces)))]

    def test_the_file_of_a_running_benchmark_ends_where_the_first_read_ended(self):
        # Row 5 has no column for its parameter. With row 6 and without row 5, the file would have a gap.
        pieces = self.manager.csv_reply([self.job])
        self.store_row(5, {"size": 4, "seed": 1})
        self.store_row(6, {"size": 5})
        self.assertEqual(self.cases_of(pieces), ["1", "2", "3", "4", "5"])

    def test_a_late_row_of_a_parallel_run_is_whole_or_not_there(self):
        # A line without the value of "seed" would look like a run without it.
        self.store_row(8, {"size": 4})
        pieces = self.manager.csv_reply([self.job])
        self.store_row(5, {"size": 4, "seed": 1})
        self.store_row(6, {"size": 5})
        self.assertEqual(self.cases_of(pieces), ["1", "2", "3", "4", "5", "7", "9"])

    def test_a_benchmark_without_rows_at_the_first_read_gives_only_the_header(self):
        empty = self.job_in("running")
        pieces = self.manager.csv_reply([empty, self.job])
        self.store_row(0, {"size": 4}, empty)
        self.assertEqual(self.cases_of(pieces), ["1", "2", "3", "4", "5"])

    def test_a_benchmark_deleted_during_the_download_breaks_it_off(self):
        self.job.status = "done"
        pieces = self.manager.csv_reply([self.job])
        next(pieces), next(pieces)
        self.manager.delete(self.job.id)
        with self.assertRaises(KeyError):
            list(pieces)


class ExportEstimateTests(ManagerCase):
    """#629: the size estimate reads the rows one by one, then only the sampled ones again."""

    ROWS = 2 * ROW_BATCH + 100

    def setUp(self):
        super().setUp()
        self.job = self.manager.submit("benchmark", {"problems": ["n_queens"]}, "t")
        self.job.status, self.job.result = "done", {"cnf_features_version": 1}
        self.store_rows(self.job)

    def store_rows(self, job):
        row = BenchmarkRow(0, 0, "n_queens", "n = 4", {"size": 4}, 1, "cdcl", "CDCL", "SAT", 0.5, 16, 80).to_dict()
        rows = [(job.id, n, json.dumps({**row, "index": n, "case_index": n, "cnf_sha256": f"{n:064x}"})) for n in range(self.ROWS)]
        self.manager.store._db.executemany("INSERT INTO rows (job_id, idx, data) VALUES (?, ?, ?)", rows)

    def estimate(self):
        return export_estimate(self.manager, {"jobs": [self.job.id], "files": ["instances"]})

    def test_it_never_holds_more_than_one_batch_of_rows(self):
        class Params(dict):  # counted in place of the row: a copy of the row ({**row}) keeps them alive too
            __hash__ = object.__hash__  # so that a WeakSet can hold it

        parse, alive, most = json.loads, weakref.WeakSet(), []

        def loads(text):
            value = parse(text)
            if "case_index" in value:
                value["params"] = Params(value["params"])
                alive.add(value["params"])
                most.append(len(alive))
            return value

        with mock.patch("sat_web.store.json.loads", side_effect=loads):
            result = self.estimate()

        self.assertEqual((result["runs"], result["formulas"]), (self.ROWS, self.ROWS))
        self.assertGreaterEqual(len(most), self.ROWS)
        self.assertLessEqual(max(most), ROW_BATCH)

    def refused_when_deleted_before(self, name, renumbered=False):
        """The estimate fails when the benchmark is deleted just before the manager's method `name` runs."""

        original = getattr(self.manager, name)

        def delete_first(*args):
            if self.manager.jobs.get(self.job.id) is self.job:
                self.manager.delete(self.job.id)
                if renumbered:
                    self.manager.reset_numbering()
                    self.store_rows(self.job_in("done"))
            return original(*args)

        with mock.patch.object(self.manager, name, side_effect=delete_first):
            with self.assertRaises(ParamError) as caught:
                self.estimate()
        self.assertIn("was deleted while the estimate was being made", caught.exception.errors["jobs"])

    def test_a_benchmark_deleted_during_the_read_is_refused(self):
        self.refused_when_deleted_before("rows")

    def test_a_benchmark_deleted_before_the_sample_is_read_is_refused(self):
        self.refused_when_deleted_before("row")

    def test_a_new_job_under_the_same_number_does_not_lend_its_rows_to_the_sample(self):
        self.refused_when_deleted_before("row", renumbered=True)


class SnapshotTests(ManagerCase):
    """A49 (#710): "Start export" writes the rows to the snapshot one by one."""

    ROWS, ROW_BYTES = 20_000, 868

    def setUp(self):
        super().setUp()
        self.job = self.manager.submit("benchmark", {"problems": ["n_queens"]}, "t")
        self.job.status, self.job.result = "done", {"cnf_features_version": 1}

    def store_rows(self, count):
        row = BenchmarkRow(0, 0, "n_queens", "n = 4", {"size": 4}, 1, "cdcl", "CDCL", "SAT", 0.5, 16, 80).to_dict()
        rows = []
        for n in range(count):
            data = {**row, "index": n, "case_index": n // 4, "cnf_sha256": f"{n // 4:064x}", "note": ""}
            data["note"] = "x" * (self.ROW_BYTES - len(json.dumps(data)))
            rows.append((self.job.id, n, json.dumps(data)))
        self.assertEqual({len(text) for _, _, text in rows}, {self.ROW_BYTES})
        self.manager.store._db.executemany("INSERT INTO rows (job_id, idx, data) VALUES (?, ?, ?)", rows)

    def test_a_large_benchmark_needs_little_memory_and_gives_the_same_bytes(self):
        self.store_rows(self.ROWS)
        sources = export_sources(self.manager, {"jobs": [self.job.id]})

        tracemalloc.start()
        try:
            path, fingerprint = _write_snapshot(self.manager, sources)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

        self.assertLess(peak, 10 * 2**20)
        # The bytes of a snapshot written from a list of all rows, in index order, as before #710.
        records = self.manager.store._db.execute("SELECT data FROM rows ORDER BY idx").fetchall()
        rows = [json.loads(record["data"]) for record in records]
        expected = Path(self.folder) / "expected.jsonl"
        self.assertEqual(fingerprint, write_snapshot(expected, sources, lambda job_id: rows, self.manager.cnf_features))
        self.assertEqual(path.read_bytes(), expected.read_bytes())

    def test_a_benchmark_deleted_between_two_batches_is_refused_and_leaves_no_file(self):
        self.store_rows(5)
        sources = export_sources(self.manager, {"jobs": [self.job.id]})
        read = self.manager.store.row_texts

        def delete_after_the_first_batch(job_id):
            batches = read(job_id)
            yield next(batches)
            self.manager.delete(job_id)
            yield from batches

        with mock.patch("sat_web.store.ROW_BATCH", 2), mock.patch.object(self.manager.store, "row_texts", delete_after_the_first_batch):
            with self.assertRaises(ParamError) as caught:
                _write_snapshot(self.manager, sources)

        self.assertIn("was deleted while the export was being created", caught.exception.errors["jobs"])
        self.assertEqual([path for path in self.manager.settings.jobs_dir.iterdir() if path.is_file()], [])


class StoredParamsTests(unittest.TestCase):
    def test_no_field_before_the_params_of_a_row_can_hold_an_object(self):
        # stored_params takes the first "params" key: an object before it could have one of its own.
        fields = [(field.name, field.type) for field in dataclasses.fields(BenchmarkRow)]
        before = fields[: [name for name, _ in fields].index("params")]
        self.assertEqual(before, [("index", "int"), ("case_index", "int"), ("problem", "str"), ("case_label", "str")])

    def test_they_are_the_params_of_the_parsed_row(self):
        rows = (
            {"index": 0, "case_label": "n = 4", "params": {"size": 4, "edges": [[1, 2]], "note": None}, "stats": {"params": {"x": 1}}},
            {"index": 0, "case_label": 'a "params": {"fake": 1} label', "params": {"cnf": '}, "params": {'}},
            {"index": 0, "case_label": "\\", "params": {}},
            {"index": 0, "case_label": "a row without them"},
        )
        for row in rows:
            for text in (json.dumps(row), json.dumps(row, separators=(",", ":"))):
                with self.subTest(text=text):
                    self.assertEqual(stored_params(text), row.get("params", {}))


class DeleteTests(ManagerCase):
    def published(self):
        messages = []
        self.manager.publish = messages.append
        return messages

    def test_a_job_deleted_before_its_worker_is_finalized_is_not_published_again(self):
        # #365: the done event ends the job, the user deletes it, then the reader thread
        # finalizes it. A job event after the deleted event put the job back in the browser.
        job = self.job_in("running")
        self.manager._apply(job, RunEvent(EVENT_DONE, "finished"))
        messages = self.published()

        self.manager.delete(job.id)
        self.manager._finalize(job, 0)

        self.assertEqual([m["type"] for m in messages if m.get("job_id") == job.id or m.get("job", {}).get("id") == job.id], ["deleted"])

    def test_a_deleted_job_publishes_no_late_log_lines(self):
        # #406: the reader thread can still drain log events after the delete. In the browser,
        # such a line came back under the deleted id and hid the log of a later job with that number.
        job = self.job_in("running")
        self.manager._apply(job, RunEvent(EVENT_DONE, "finished"))
        messages = self.published()

        self.manager.delete(job.id)
        self.manager._apply(job, RunEvent(EVENT_LOG, "late line"))
        self.manager._finalize(job, 0)

        self.assertEqual([m["type"] for m in messages if m.get("job_id") == job.id], ["deleted"])

    def test_clear_with_ids_deletes_only_those_finished_jobs(self):
        # #367: one request deletes the finished jobs that the Jobs list shows.
        shown = self.job_in("done")
        hidden = self.job_in("failed")
        active = self.job_in("running")
        gone = self.job_in("done")
        self.manager.delete(gone.id)

        deleted = self.manager.clear_finished(ids=[shown.id, active.id, gone.id, 999])

        self.assertEqual(deleted, [shown.id])
        self.assertEqual(sorted(self.manager.jobs), sorted([hidden.id, active.id]))


class StartupTests(ManagerCase):
    def test_jobs_saved_as_active_come_back_interrupted(self):
        for status in ("queued", "running", "cancelling", "done", "failed"):
            self.manager.store.insert_job({"kind": "solve", "title": status, "status": status, "request": {}})

        manager = self.new_manager()
        self.addCleanup(manager.store.close)

        found = {job.title: job for job in manager.jobs.values()}
        for status in ("queued", "running", "cancelling"):
            self.assertEqual(found[status].status, "interrupted")
            reason = "before this job started" if status == "queued" else "while this job was running"
            self.assertEqual(found[status].error, f"The server stopped {reason}.")
        self.assertEqual(found["done"].status, "done")
        self.assertEqual(found["failed"].status, "failed")
        saved = {record["title"]: record["status"] for record in manager.store.load_jobs()}
        self.assertEqual(saved["running"], "interrupted")

    def data_folder_with_a_pasted_formula(self):
        """A data folder whose server has stopped, a free path for its copy or its new place, and the formula's file in it."""

        first, second = Path(self.folder) / "a", Path(self.folder) / "b"
        manager = self.new_manager(data_dir=first)
        job = manager.submit("solve", {"problem": "dimacs", "params": {"cnf": PASTED_CNF}, "solver": "cdcl"}, "t")
        # A database from before #804 holds the folder's path.
        manager.store.update_job(job.id, workdir=str(job.workdir))
        manager.store.close()
        return first, second, Path("jobs") / str(job.id) / "inputs" / "0.cnf"

    def test_a_delete_on_a_copied_data_folder_leaves_the_files_of_the_original(self):
        original, copy, formula = self.data_folder_with_a_pasted_formula()
        shutil.copytree(original, copy)
        manager = self.new_manager(data_dir=copy)
        self.addCleanup(manager.store.close)

        manager.delete(1)

        self.assertEqual(((original / formula).is_file(), (copy / formula).exists()), (True, False))

    def test_a_moved_data_folder_still_gives_the_text_of_a_pasted_formula(self):
        old, new, _ = self.data_folder_with_a_pasted_formula()
        old.rename(new)
        manager = self.new_manager(data_dir=new)
        self.addCleanup(manager.store.close)

        request = manager.full_request(manager.get(1))

        self.assertEqual(request["params"]["cnf"], PASTED_CNF)


if __name__ == "__main__":
    unittest.main()
