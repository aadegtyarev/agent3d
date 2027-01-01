"""Run a function in forked children, also in a process that uses the CAD kernel.

A child that inherits a parent which has done CAD operations with running
threads may hang on them, so the thread pool of the kernel is set to one
thread while children are forked.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import ctypes
import faulthandler
import fcntl
import json
import multiprocessing
import os
import resource
import signal
import sys
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, wait
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager, suppress
from pathlib import Path

from pebble import ProcessExpired, ProcessPool

WORKERS = min(8, os.cpu_count() or 1)
RESERVE = 0.1
"""the share of the machine's memory that workers leave free"""
SHARE = 0.5
"""the share of the free memory (beyond the reserve) that workers may take together"""
CHILD = 0.4
"""what a worker adds, as a share of what the main process has grown to: it shares the pages it
does not write, and grew by 0.25 to 0.4 of them in a few hundred jobs (a large robot, `ready`)"""
HEAVY = 0.25
"""a parallel phase whose workers together may take more of the machine's memory than this
share runs alone on the machine"""
MEMINFO = "/proc/meminfo"

# Inherited by the children, so the function needs no pickling.
_FUNCTION = None
_SAID = set()
QUIET_S = 20
# One item of a run (a pair, a path, a body): past it the geometry kernel is taken to spin on
# something it cannot do, and its worker is killed; nothing of agent3d waits without an end.
ITEM_S = 600
# The process itself with no line for so long is stuck where no child could be killed for it:
# it prints where it stood and ends (exit 1).
WATCH_S = 3 * ITEM_S
_WATCHING = False
"""a stage says where it is after this long without a line"""
ESTIMATE_AFTER_S = 10
"""a line says how long is left only after this long"""
_last = 0.0
LOCK = True
"""False: the run takes no heavy lock and waits for none (`quick`)"""
WAITED = 0.0
"""seconds this run has waited for the lock"""
_NOTE = None
"""the holder note of this run while it holds the heavy lock"""
STAGE = ""
"""what the run does now: the last stage or progress said"""

ESTIMATING = None
"""`--estimate`: "build" until the model is built (common.build), then "count": the first stage that
has jobs to compute stops the run with Estimate"""
STAGES, KEPT = [], Counter()
"""what this run did, for the time of the next one (journal.after): a line per stage with the
jobs it computed and its seconds; the jobs that a stage took from what is kept"""


class Estimate(BaseException):
    """A run that only counts: the stage `what` has `jobs` to compute (None, 0: all is kept).
    Not an Exception, so that no `except Exception` of a command swallows it."""

    def __init__(self, what, jobs):
        super().__init__(what, jobs)
        self.what, self.jobs = what, jobs


def stop_if_estimating():
    """Nothing is left to compute here: an estimate needs no more."""
    if ESTIMATING == "count":
        raise Estimate(None, 0)


def took_kept(what, count=1):
    """`count` jobs of the stage `what` were taken from what is kept."""
    KEPT[what] += count


def say(stage, detail=""):
    """One line on stderr, once per stage of a run: what is being done."""
    global _last, STAGE
    STAGE = stage
    _note(progress=stage)
    _alive()
    if stage not in _SAID:
        _SAID.add(stage)
        _last = time.monotonic()
        print(f"agent3d: {stage}{detail}", file=sys.stderr, flush=True)


def _left(done, total, started):
    """, ~35 min left (seconds under a minute): the time so far per item done, for the items
    left. Nothing before one item is done and 10 s have passed: no history is kept."""
    elapsed = time.monotonic() - started
    if not done or done == total or elapsed < ESTIMATE_AFTER_S:
        return ""
    seconds = elapsed / done * (total - done)
    return f", ~{round(seconds / 60)} min left" if seconds >= 60 else f", ~{round(seconds)} s left"


def progress(done, total, what, workers, started):
    """One line on stderr that a person watching a long run sees change; where
    nobody watches, that the stage has begun (with its workers) and then a line every QUIET_S.
    Past ESTIMATE_AFTER_S with something done a line says how long is left."""
    global _last, STAGE
    left = _left(done, total, started)
    STAGE = f"{what}: {done} of {total}"
    _alive()
    _note(progress=f"{what}: {done} of {total}{left}")
    if not sys.stderr.isatty():
        if total > 1:
            say(what, f": {total}, at {workers} worker{'s' * (workers > 1)}")
        if time.monotonic() - _last >= QUIET_S:
            _last = time.monotonic()
            print(f"agent3d: {what}: {done} of {total} done{left}", file=sys.stderr, flush=True)
    elif total > 1:
        print(f"\r{what}: {done} of {total} done{left or f', {total - done} left'} ", end="\n" if
              done == total else "", file=sys.stderr, flush=True)


def forked(function, names, *, workers=WORKERS, timeout=None, what="computing", item_s=None):
    """{name: function(name)}, computed in forked children. A run past the timeout kills them;
    an item past item_s (ITEM_S) kills its child and ends in Stuck, a child that dies in BrokenProcessPool,
    both after the rest has ended. Whatever ends the run, its error holds the answers so far in `done`."""
    global _FUNCTION
    if ESTIMATING == "count" and names:
        raise Estimate(what, len(names))
    _FUNCTION = function
    try:
        workers = max(1, min(workers, len(names)))
        with _single_threaded_cad(), _alone_if_heavy(workers):
            workers = _by_memory(workers)
            pool = ProcessPool(workers, context=multiprocessing.get_context("fork"),
                               initializer=_worker, initargs=(workers > 1,))
            started, done, stuck, died = time.monotonic(), {}, [], []
            item_s = item_s or ITEM_S
            try:
                runs = {pool.schedule(_call, (name,), timeout=item_s): name for name in names}
                show = lambda: progress(len(done) + len(stuck) + len(died), len(runs), what, workers, started)
                show()
                for run in _as_they_end(runs, timeout, show):
                    try:
                        done[runs[run]] = run.result()
                    except TimeoutError as error:
                        if error.args[:1] != ("Task timeout",):  # the function's own
                            raise
                        stuck.append(runs[run])
                    except ProcessExpired:
                        died.append(runs[run])
                    show()
                STAGES.append(dict(what=what, jobs=len(names),
                                   seconds=round(time.monotonic() - started, 1)))
                if stuck:
                    raise Stuck(what, stuck, item_s, died)
                if died:
                    raise BrokenProcessPool(f"a worker died on {_named(died)}: out of memory or killed")
                return {name: done[name] for name in names}
            except _RunOut:
                raise _holding(TimeoutError(f"the run did not finish in {timeout} s"), done) from None
            except BaseException as error:  # a stop, Ctrl-C, a dead worker or the function's own error
                raise _holding(error, done)
            finally:
                pool.stop()  # kills what still runs: a stop, Ctrl-C or the run's timeout
                pool.join()
    finally:
        _FUNCTION = None


def _holding(error, done):
    error.done = done
    return error


class _RunOut(TimeoutError):
    """The run's own time is over (not an item's, not the function's)."""


class Stuck(TimeoutError):
    """Items that did not end in their time; `done` holds the answers of the rest."""

    def __init__(self, what, items, seconds, died=()):
        super().__init__(f"{what}: {_named(items)} did not finish in {seconds:g} s: the geometry kernel spins "
                         "on something it cannot do, most often a face thinner than 0.05 mm left where a cut "
                         "met an old edge. The rest is answered"
                         + (f"; a worker died on {_named(died)}" if died else ""))
        self.items, self.done = items, {}


def _named(items, most=5):
    names = ["/".join(map(str, item)) if isinstance(item, tuple) else str(item) for item in items]
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _memory():
    """(MemTotal, MemAvailable, what this process has grown to), kB; None when not known."""
    try:
        with open(MEMINFO) as file:
            info = dict(line.split()[:2] for line in file
                        if line.startswith(("MemTotal:", "MemAvailable:")))
        return (int(info["MemTotal:"]), int(info["MemAvailable:"]),
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)  # the most so far
    except (OSError, ValueError, KeyError):
        return None


def _by_memory(workers):
    """As many workers as half of the free memory holds, each taken as CHILD of what this
    process has grown to. Not known: as asked."""
    if not (memory := _memory()):
        return workers
    total, available, grown = memory
    room, each = SHARE * (available - RESERVE * total), CHILD * grown
    fits = max(1, int(room // each))
    if fits < workers:
        say(f"workers: {fits} of {workers}", f", as many as {max(room, 0) / 2**20:.1f} GB (half of the "
                                             f"free memory) holds at up to {each / 2**20:.1f} GB each")
    return min(workers, fits)


def _folder():
    """Where the heavy lock and its holder note are: the user's cache."""
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "agent3d"


def _note(**fields):
    """Add to the holder note of this run (`agent3d ps` reads it); nothing when it holds none."""
    if _NOTE:
        try:
            _write(_NOTE, {**json.loads(_NOTE.read_text()), **fields})
        except (OSError, ValueError):
            pass


def _write(note, row):
    """The note as a whole or not at all: `agent3d ps` may read it at any time."""
    new = note.with_suffix(f".{os.getpid()}")
    try:
        new.write_text(json.dumps(row))
        new.replace(note)
    finally:
        new.unlink(missing_ok=True)


def _started(pid):
    """When the process began (clock ticks after boot, /proc/PID/stat); None when not known. With
    the PID it tells a run from another one that got the number later."""
    try:
        return int((Path("/proc") / str(pid) / "stat").read_text().rpartition(")")[2].split()[19])
    except (OSError, ValueError, IndexError):
        return None


@contextmanager
def _alone_if_heavy(workers):
    """One heavy run of this machine at a time (two of them ran it out of memory): a lock in
    the user cache, taken by the top process only (a child never waits), and only when the
    workers together may take over HEAVY of the memory. Small runs do not wait. A waiting
    run says who has the lock; the lock goes with its process (a POSIX one: a forked worker does not keep it), a note of a dead one is ignored."""
    global _NOTE, WAITED
    memory = _memory()
    if not LOCK or multiprocessing.parent_process() or not memory or workers * memory[2] <= HEAVY * memory[0]:
        yield
        return
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    note = folder / "heavy.holder"
    with open(folder / "heavy.lock", "w") as lock:
        if not _took(lock):
            say("waiting", _holder(note))
            waiting = time.monotonic()
            while not _took(lock):
                _alive()  # waiting is not hanging: the watchdog does not count it
                time.sleep(QUIET_S)
            WAITED += time.monotonic() - waiting
        _say_dead(note)
        _write(note, dict(pid=os.getpid(), started=_started(os.getpid()),
                          command=" ".join([Path(sys.argv[0]).name, *sys.argv[1:]])[:300],
                          cwd=os.getcwd(), since=time.time(), progress=""))
        _NOTE = note
        try:
            yield
        finally:  # the note first: a run that answered leaves none
            note.unlink(missing_ok=True)
            _NOTE = None


def _say_dead(note):
    """A note left behind when the lock is free: its run was killed without a word (out of memory,
    SIGKILL, the machine went down). Say so, once."""
    try:
        row = json.loads(note.read_text())
        told = (f": `{row['command'][:120]}` (pid {row['pid']}, since "
                f"{time.strftime('%d.%m %H:%M', time.localtime(row['since']))}) was killed during: "
                f"{row.get('progress') or 'the start'}; out of memory, SIGKILL or the machine went down")
    except (OSError, ValueError, TypeError, KeyError):  # none, or not a note of ours
        return
    say("the last heavy run did not end", told)


def _read(note):
    """The note of a run that is alive, else an OSError, ValueError or KeyError."""
    row = json.loads(note.read_text())
    os.kill(row["pid"], 0)
    if row.get("started") != _started(row["pid"]):
        raise ValueError("the PID is another process now")
    return row


def _holder(note):
    """: another agent3d run (pid N, `COMMAND`, since HH:MM); what is known of the one that holds the lock."""
    try:
        row = _read(note)
        return f": another agent3d run (pid {row['pid']}, `{row['command'][:80]}`, since {time.strftime('%H:%M', time.localtime(row['since']))})"
    except (OSError, ValueError, KeyError, TypeError):  # no note, or the note of a dead process
        return ": another agent3d run"


def running():
    """The heavy runs of this machine that hold the lock: the holder note of each (pid, command,
    cwd, since, progress) with `memory_mb`, the memory of the run and its workers (proportional:
    a page that forked workers share is counted once). One lock, so at most one."""
    try:
        row = _read(_folder() / "heavy.holder")
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [dict(row, memory_mb=_memory_mb(row["pid"]))]


def _memory_mb(pid):
    """The proportional memory of a process and of its descendants, MB."""
    parent = {}
    for one in Path("/proc").glob("[0-9]*"):
        try:
            parent[int(one.name)] = int((one / "stat").read_text().rpartition(")")[2].split()[1])
        except (OSError, ValueError, IndexError):
            pass
    family, new = {pid}, {pid}
    while new:
        new = {one for one, up in parent.items() if up in new} - family
        family |= new
    kilobytes = 0
    for one in family:
        try:
            kilobytes += sum(int(line.split()[1]) for line in
                             Path(f"/proc/{one}/smaps_rollup").read_text().splitlines() if line.startswith("Pss:"))
        except (OSError, ValueError, IndexError):
            pass
    return round(kilobytes / 1024)


def _as_they_end(runs, timeout, waiting):
    """as_completed that also calls `waiting` every QUIET_S with nothing ended."""
    end = time.monotonic() + timeout if timeout else float("inf")
    pending = set(runs)
    while pending:
        ready, pending = wait(pending, min(QUIET_S, max(end - time.monotonic(), 0)),
                              return_when=FIRST_COMPLETED)
        if not ready:
            if time.monotonic() >= end:
                raise _RunOut
            waiting()
        yield from ready


def _one_thread():
    """Manifold takes a thread per core it sees at its first boolean; children
    that all did would mostly wait for each other. It has no setting for it."""
    from manifold3d import Manifold
    cores = os.sched_getaffinity(0)
    os.sched_setaffinity(0, {min(cores)})
    ball = Manifold.sphere(1.0, 100)
    (ball - ball.translate((0.5, 0.0, 0.0))).volume()
    os.sched_setaffinity(0, cores)


def _took(lock):
    """lockf, not flock: the workers inherit the file and would keep an flock when the parent dies."""
    try:
        fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:  # held (EACCES or EAGAIN)
        return False


def watch(on):
    """While a command runs, a process silent for WATCH_S ends with where it stood."""
    global _WATCHING
    _WATCHING = on and sys.__stderr__ is not None
    if _WATCHING:
        _alive()
    else:
        faulthandler.cancel_dump_traceback_later()


def _alive():
    if _WATCHING:
        faulthandler.dump_traceback_later(WATCH_S, exit=True, file=sys.__stderr__)


def _worker(shared):
    """A child dies on SIGTERM even inside the kernel, where no handler of Python runs;
    its time is watched by the parent (the watch thread did not come with the fork: no cancel)."""
    global _WATCHING
    _WATCHING = False
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, signal.SIG_DFL)
    with suppress(OSError, AttributeError):  # Linux: dies with the parent, even one the watchdog ended
        ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
    if shared:
        _one_thread()


def _call(name):
    return _FUNCTION(name)


@contextmanager
def _single_threaded_cad():
    """One CAD thread inside the block; nothing to do without the kernel."""
    try:
        from nanocct.OSD import OSD_ThreadPool
    except ImportError:
        yield
        return
    pool = OSD_ThreadPool.DefaultPool_s()
    count = pool.NbThreads()
    pool.Init(1)
    try:
        yield
    finally:
        pool.Init(count)
