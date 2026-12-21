"""A formula whose variables take a measurable time to count, without millions of clauses."""

import time

COUNT_SECONDS = 0.4


class SlowToCount(list):
    """Clauses whose first pass takes COUNT_SECONDS: in run_solver that pass counts the variables."""

    counted = False

    def __iter__(self):
        if not self.counted:
            self.counted = True
            time.sleep(COUNT_SECONDS)
        return super().__iter__()
