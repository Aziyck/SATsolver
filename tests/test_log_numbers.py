"""
Every log line of a job has a number, counted from 1 (#401).

The live `log` event carries the line's number as "n"; the job detail and
GET /api/jobs/{id}/logs give the number of their first line, and their lines
are consecutive. A client merges the full log and the live lines by number.
"""

from unittest import mock

from sat_web import manager as manager_module
from test_manager_status import ManagerCase


class LogNumberTests(ManagerCase):
    def log_events(self, job, messages):
        """Log the messages and return the log events the manager published."""
        published = []
        with mock.patch.object(self.manager, "publish", side_effect=published.append):
            for message in messages:
                self.manager._log(job, message)
        return [event for event in published if event["type"] == "log"]

    def test_the_live_events_number_the_lines_from_one(self):
        job = self.job_in("running")

        events = self.log_events(job, ["a", "b", "c"])

        self.assertEqual([(event["n"], event["line"][1]) for event in events], [(1, "a"), (2, "b"), (3, "c")])

    def test_the_detail_and_the_snapshot_give_the_number_of_their_first_line(self):
        self.manager = self.new_manager(log_lines_per_job=3)
        self.addCleanup(self.manager.store.close)
        job = self.job_in("running")

        self.log_events(job, ["a", "b", "c", "d", "e"])

        # The job keeps the last three lines, numbers 3 to 5.
        first, lines = self.manager.log_snapshot(job)
        self.assertEqual((first, [text for _, text in lines]), (3, ["c", "d", "e"]))
        detail = job.detail(log_tail=2)
        self.assertEqual((detail["log_first"], [text for _, text in detail["logs"]]), (4, ["d", "e"]))

    def test_the_held_back_notice_has_the_number_of_the_last_line_it_stands_for(self):
        job = self.job_in("running")
        with mock.patch.object(manager_module, "LOG_LINES_PER_SECOND", 2), mock.patch("time.monotonic", return_value=100.0):
            first_window = self.log_events(job, ["a", "b", "c", "d"])
        with mock.patch("time.monotonic", return_value=102.0):
            second_window = self.log_events(job, ["e"])

        # Lines 3 and 4 were held back; the notice comes before line 5 and stands for them.
        self.assertEqual([event["n"] for event in first_window], [1, 2])
        notice, line = second_window
        self.assertTrue(notice["synthetic"])
        self.assertEqual((notice["n"], line["n"], line["line"][1]), (4, 5, "e"))

    def test_a_restored_job_numbers_its_stored_lines_from_one(self):
        job = self.job_in("done")
        self.log_events(job, ["a", "b"])
        job.dirty = True
        self.manager._persist(job, logs=list(job.logs))

        restored = self.new_manager()
        self.addCleanup(restored.store.close)

        self.assertEqual(restored.log_snapshot(restored.jobs[job.id]), (1, [list(line) for line in job.logs]))
