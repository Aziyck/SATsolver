"""A formula that takes a measurable time to walk, without millions of clauses."""

import time

COUNT_SECONDS = 0.4


class SlowToCount(list):
    """Clauses whose first pass takes COUNT_SECONDS."""

    counted = False

    def __iter__(self):
        if not self.counted:
            self.counted = True
            time.sleep(COUNT_SECONDS)
        return super().__iter__()
