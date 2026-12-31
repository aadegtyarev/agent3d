"""Workers that the free memory holds (issue 41)."""
import io
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import mock_open, patch

from agent3d import forking

GB = 2**20  # kB


def capped(workers, available_gb, total_gb, grown_gb):
    """forking._by_memory on a machine with these sizes, and what it said."""
    meminfo = f"MemTotal: {total_gb * GB} kB\nMemFree: 1 kB\nMemAvailable: {available_gb * GB} kB\n"
    said = io.StringIO()
    forking._SAID.clear()
    with patch("builtins.open", mock_open(read_data=meminfo)), redirect_stderr(said), \
            patch.object(forking.resource, "getrusage", return_value=SimpleNamespace(ru_maxrss=grown_gb * GB)):
        return forking._by_memory(workers), said.getvalue()


class ByMemory(unittest.TestCase):
    def test_workers_of_a_large_model_are_as_many_as_free_memory_holds(self):
        """45 GB free of 61, 6.1 kept: 38.9 GB hold 8 workers of 4.5 GB, not 12."""
        workers, said = capped(12, 45, 61, 4.5)
        self.assertEqual(workers, 8)
        self.assertIn("workers: 8 of 12", said)

    def test_a_small_model_keeps_the_workers_asked_and_says_nothing(self):
        self.assertEqual(capped(8, 45, 61, 0.5), (8, ""))

    def test_one_worker_at_least(self):
        self.assertEqual(capped(4, 5, 61, 4.5)[0], 1)

    def test_a_machine_that_does_not_say_its_free_memory_keeps_the_workers_asked(self):
        with patch("builtins.open", mock_open(read_data="MemTotal: 1000 kB\nOdd:\n")):
            self.assertEqual(forking._by_memory(6), 6)


if __name__ == "__main__":
    unittest.main()
