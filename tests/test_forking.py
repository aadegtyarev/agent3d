"""Workers that the free memory holds (issue 41)."""
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from contextlib import redirect_stderr, redirect_stdout, suppress
from functools import partial
from io import StringIO
from types import SimpleNamespace
from unittest.mock import mock_open, patch

from agent3d import answer, forking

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
        """25 GB free of 61, 6.1 kept, half of 18.9 is 9.45 GB: 5 workers of 0.4 * 4.5 = 1.8 GB, not 12."""
        workers, said = capped(12, 25, 61, 4.5)
        self.assertEqual(workers, 5)
        self.assertIn("workers: 5 of 12", said)

    def test_a_small_model_keeps_the_workers_asked_and_says_nothing(self):
        self.assertEqual(capped(8, 45, 61, 0.5), (8, ""))

    def test_one_worker_at_least(self):
        self.assertEqual(capped(4, 5, 61, 4.5)[0], 1)

    def test_a_machine_that_does_not_say_its_free_memory_keeps_the_workers_asked(self):
        with patch("builtins.open", mock_open(read_data="MemTotal: 1000 kB\nOdd:\n")):
            self.assertEqual(forking._by_memory(6), 6)


class Estimate(unittest.TestCase):
    def line(self, done, total, elapsed, workers=3):
        said = io.StringIO()
        forking._SAID.clear()
        forking._SAID.update({"paths judged"} if done else ())  # the stage began long ago
        with patch("sys.stderr", said), patch.object(forking.time, "monotonic", return_value=1000 + elapsed):
            forking._last = 0.0
            forking.progress(done, total, "paths judged", workers, 1000)
        return said.getvalue().splitlines()

    def test_the_first_line_says_the_workers(self):
        self.assertEqual(self.line(0, 340, 0), ["agent3d: paths judged: 340, at 3 workers"])
        self.assertEqual(self.line(0, 340, 0, workers=1), ["agent3d: paths judged: 340, at 1 worker"])

    def test_a_line_says_the_minutes_left_from_the_time_per_item_done(self):
        """120 done in 20 min of 340: 220 left at 10 s each, 36.7 min."""
        self.assertEqual(self.line(120, 340, 1200)[-1], "agent3d: paths judged: 120 of 340 done, ~37 min left")

    def test_under_a_minute_it_says_seconds(self):
        self.assertEqual(self.line(30, 40, 60)[-1], "agent3d: paths judged: 30 of 40 done, ~20 s left")

    def test_no_estimate_before_an_item_is_done_or_before_ten_seconds(self):
        self.assertNotIn("left", self.line(0, 340, 50)[-1])
        self.assertNotIn("left", self.line(5, 340, 9)[-1])


RUN = """
import sys, time
from agent3d import answer, forking
forking.MEMINFO = sys.argv[1]
def work(name):
    time.sleep(float(sys.argv[2]))
    return name
print(forking.forked(work, ["a", "b"], workers=2))
"""


class OneHeavyRun(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.env = {**os.environ, "XDG_CACHE_HOME": self.folder.name}

    def machine(self, total_kb):
        """A fake /proc/meminfo with plenty free, so only the lock is in question."""
        path = Path(self.folder.name, f"meminfo{total_kb}")
        path.write_text(f"MemTotal: {total_kb} kB\nMemAvailable: 100000000000 kB\n")
        return str(path)

    def start(self, total_kb, sleep):
        return subprocess.Popen([sys.executable, "-c", RUN, self.machine(total_kb), str(sleep)], env=self.env,
                                stderr=subprocess.PIPE, text=True, stdout=subprocess.PIPE)

    def test_a_second_heavy_run_waits_for_the_first_and_says_who_has_it(self):
        """Two workers of tens of MB over a quarter of a 1 MB machine."""
        first = self.start(1000, 3)
        note = Path(self.folder.name, "agent3d", "heavy.holder")
        for _ in range(100):
            if note.exists():
                break
            time.sleep(0.1)
        second = self.start(1000, 0)
        out, error = second.communicate(timeout=60)
        first.communicate(timeout=60)
        self.assertEqual(second.returncode, 0, error)
        self.assertIn(f"waiting: another agent3d run (pid {first.pid}, `-c", error)
        self.assertIn("since ", error)
        self.assertFalse(note.exists())

    def test_the_lock_and_the_workers_go_with_the_parent(self):
        first = subprocess.Popen([sys.executable, "-c", RUN, self.machine(1000), "30"], env=self.env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(_kill_group, first.pid)
        note = Path(self.folder.name, "agent3d", "heavy.holder")
        for _ in range(100):
            if note.exists():
                break
            time.sleep(0.1)
        time.sleep(1)  # the workers are forked
        first.kill()
        first.wait()
        for _ in range(50):  # the workers die with their parent (PR_SET_PDEATHSIG), not live on as orphans
            try:
                os.killpg(first.pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            self.fail("the workers outlived their parent")
        second = self.start(1000, 0)
        self.assertEqual(second.communicate(timeout=20)[1].count("Traceback"), 0)
        self.assertEqual(second.returncode, 0)

    def test_a_small_run_neither_waits_nor_takes_the_lock(self):
        first = self.start(10**12, 3)
        time.sleep(1)
        second = self.start(10**12, 0)
        self.assertEqual(second.communicate(timeout=60)[1].count("waiting"), 0)
        first.communicate(timeout=60)
        self.assertFalse(Path(self.folder.name, "agent3d").exists())

    def test_the_note_of_a_dead_run_is_ignored(self):
        note = Path(self.folder.name, "note")
        note.write_text(json.dumps(dict(pid=999999999, command="agent3d ready", since=0)))
        self.assertEqual(forking._holder(note), ": another agent3d run")
        note.write_text(json.dumps(dict(pid=os.getpid(), started=forking._started(os.getpid()),
                                        command="agent3d ready", since=3600 * 9.25)))
        since = time.strftime("%H:%M", time.localtime(3600 * 9.25))
        self.assertEqual(forking._holder(note), f": another agent3d run (pid {os.getpid()}, `agent3d ready`, since {since})")
        note.write_text(json.dumps(dict(pid=os.getpid(), started=1, command="agent3d ready", since=0)))  # the PID, reused
        self.assertEqual(forking._holder(note), ": another agent3d run")

    def test_a_run_killed_without_a_word_is_named_by_the_next_heavy_run(self):
        folder = Path(self.folder.name, "agent3d")
        folder.mkdir()
        (folder / "heavy.holder").write_text(json.dumps(dict(
            pid=999999999, command="agent3d ready --model dock", since=0, progress="plugin snapfit")))
        _, err = self.start(1000, 0).communicate(timeout=120)
        self.assertIn("the last heavy run did not end: `agent3d ready --model dock`", err)
        self.assertIn("killed during: plugin snapfit", err)


class Stopped(unittest.TestCase):
    def test_a_run_stopped_by_a_signal_says_what_it_was_doing(self):
        run = subprocess.Popen([sys.executable, "-c", STOPPED], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True)
        run.stderr.readline()  # the stage is said: the handler is in place
        run.send_signal(signal.SIGTERM)
        out, err = run.communicate(timeout=60)
        self.assertEqual(run.returncode, 128 + signal.SIGTERM)
        self.assertIn("stopped by SIGTERM during: judging pairs", err)


class StoppedWithWorkers(unittest.TestCase):
    def test_a_stop_does_not_wait_for_the_running_tasks_of_the_workers(self):
        run = subprocess.Popen([sys.executable, "-c", WORKING], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        run.stderr.readline()  # the progress line: the workers run
        started = time.monotonic()
        run.send_signal(signal.SIGTERM)
        out, err = run.communicate(timeout=60)
        self.assertEqual(run.returncode, 128 + signal.SIGTERM)
        self.assertLess(time.monotonic() - started, 20)  # the tasks take 60 s


WORKING = """
import time
from agent3d import answer, forking
forking.LOCK = False
command = lambda args: forking.forked(lambda name: time.sleep(60), ["a", "b"], workers=2)
raise SystemExit(answer.run_command(command, None, readable=True))
"""


class NeverHangs(unittest.TestCase):
    def test_an_item_past_its_time_is_killed_and_named_and_the_rest_is_answered(self):
        run = subprocess.run([sys.executable, "-c", SPINNING], capture_output=True, text=True, timeout=120)
        said = run.stdout + run.stderr  # a refusal goes where the command's errors go
        self.assertEqual(run.returncode, 2, said)
        self.assertIn("status: stuck", said)
        self.assertIn("spins: b did not finish in 2 s", said)
        self.assertIn("done ['a', 'c']", said)

    def test_whatever_ends_a_run_its_error_holds_what_was_done(self):
        with patch.object(forking, "LOCK", False), redirect_stderr(StringIO()):
            with self.assertRaises(TimeoutError) as late:
                forking.forked(lambda name: time.sleep(60) if name == "b" else name, ["a", "b"], workers=2,
                               timeout=3)
            self.assertEqual(str(late.exception), "the run did not finish in 3 s")
            self.assertEqual(late.exception.done, {"a": "a"})
            with self.assertRaises(TimeoutError) as own:  # the function's own is not the run's
                forking.forked(_own_timeout, ["a"], workers=1)
            self.assertEqual(own.exception.args, ())

    def test_a_process_silent_past_its_watch_prints_where_it_stood_and_ends(self):
        run = subprocess.run([sys.executable, "-c", SILENT], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 1)
        self.assertIn("Timeout", run.stderr)
        self.assertIn("silent", run.stderr)  # the function it stood in


def _kill_group(pid):
    with suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGKILL)


def _own_timeout(name):
    raise TimeoutError


SPINNING = """
import signal, sys
from agent3d import answer, forking
forking.LOCK, forking.ITEM_S = False, 2

def spin(name):
    signal.signal(signal.SIGTERM, lambda *_: None)  # as deaf as the kernel in a loop of its own
    while name == "b":
        pass
    return name

def command(args):
    try:
        return forking.forked(spin, ["a", "b", "c"], workers=3, what="spins")
    except forking.Stuck as stuck:
        print("done", sorted(stuck.done), file=sys.stderr)
        raise
raise SystemExit(answer.run_command(command, None, readable=True))
"""

SILENT = """
import time
from agent3d import answer, forking
forking.WATCH_S = 2

def silent(args):
    time.sleep(60)
raise SystemExit(answer.run_command(silent, None, readable=True))
"""


class Report(unittest.TestCase):
    def test_a_running_command_says_where_it_is_on_sigusr1(self):
        run = subprocess.run([sys.executable, "-c", WHERE], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0)
        self.assertIn("most recent call first", run.stderr)

    def test_a_failure_with_no_line_of_the_project_is_named_a_bug_of_the_tool(self):
        def project(args):
            raise ValueError("a mistake of the project")
        slip = partial(forking.progress, None, None, None, None)  # fails inside agent3d itself
        for command, said in ((slip, True), (json.loads, False), (project, False), (partial(Path("/nonexistent/x").read_text), False)):
            with self.subTest(getattr(command, '__name__', repr(command))), redirect_stdout(StringIO()), redirect_stderr(StringIO()) as err:
                self.assertEqual(answer.run_command(command, None, readable=True), 2)
                self.assertEqual("likely a bug of agent3d" in err.getvalue(), said)


WHERE = """
import os, signal
from agent3d import answer
raise SystemExit(answer.run_command(lambda args: os.kill(os.getpid(), signal.SIGUSR1) or {}, None, readable=True))
"""


STOPPED = """
import time
from agent3d import answer, forking
def command(args):
    forking.say("judging pairs")
    time.sleep(60)
raise SystemExit(answer.run_command(command, None, readable=True))
"""


if __name__ == "__main__":
    unittest.main()
