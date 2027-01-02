"""The ways of knots.py, made of what each two bodies meet along each axis.

A pair meets the same whichever of the two is moved (the other way round), so
it is judged once, of the two bodies alone, and kept in a file by their
versions: an unchanged pair is never judged again. First only yes or no, of
every two bodies (no clearance is looked at, so nothing is `clear` yet); then
the gap, only of the pairs asked for, those of the ways that are free.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import fcntl
import json
import os
from dataclasses import replace
from itertools import combinations

from agent3d.cachedir import shared
from agent3d.boxes import AXES, along, box_gap, opposite, swept_box
from agent3d import forking
from agent3d.forking import forked, took_kept
from agent3d.operation import Step
from agent3d.part_key import checks_hash
from agent3d.scene import TOUCH
from .disassemble import _mated, _snap_depth, _stroke
from .knots import units
from .memo import UNUSED_HOURS, hour
from .prints import print_of
from .engine import (FREE, RISK, UNRESOLVED, WITNESS, _far, _judge, _leaving, _mates,
                     _needs, _pair, unscrews)

STILL = (0.0, 0.0, 0.0)
PAIRS = "pairs judged"


class Kept:
    """The answers kept in a file, one for all states of a model: those found
    there and those this run asked for. No key holds the stroke of a way, which
    differs between states: it is past every body of the state that judges, so
    past both bodies of a pair, and nothing more is met beyond."""

    def __init__(self, file):
        self.file, self.asked = file, {}
        self.old, self.hours = _read(file)

    def __contains__(self, key):
        return key in self.asked or key in self.old

    def take(self, key):
        """A kept answer, now one that was asked for."""
        value = self.asked[key] = self.asked[key] if key in self.asked else self.old[key]
        return value

    def save(self, *, prune=False):
        """Every answer keeps the hour it was last used; one unused for UNUSED_HOURS is dropped.
        The file is read again under a lock and this run's answers join what other runs wrote
        since. prune: all states were asked, so what this run found there at its start and did not
        ask goes too, unless another worktree may need it. `--estimate` writes nothing."""
        if not self.file or forking.ESTIMATING:
            return
        now = hour()
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            lock = open(f"{self.file}.lock", "w")
        except OSError:  # a folder that cannot be written keeps nothing
            return
        with lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            fresh, fresh_hours = _read(self.file)
            found = {**fresh, **self.asked}
            if prune and not shared(self.file.parent.parent):
                found = {key: met for key, met in found.items() if key in self.asked or key not in self.old}
            hours = {key: now if key in self.asked else fresh_hours.get(key, now) for key in found}
            hours = {key: day for key, day in hours.items() if day > now - UNUSED_HOURS}
            found = {key: found[key] for key in hours}
            if (found, hours) != (fresh, fresh_hours):
                _write(self.file, found, hours)


class Pairs:
    """What the bodies of a state meet."""

    def __init__(self, scene, state, order, *, kept, workers, timeout, closed=(), eager=True):
        self.scene, self.state, self.order, self.kept = scene, state, order, kept
        self.running = dict(workers=workers, timeout=timeout)
        self.parts = {part.id: part for part in scene.instances}
        self.prints = {part.id: print_of(part) for part in scene.instances}
        # One stroke per body and axis: the space it passes is then computed once.
        self.strokes = {(key, axis): _stroke(scene, order, (key,), axis)
                        for key in order for axis in AXES}
        self.matrix = {}
        self.snaps = {frozenset((p.part, p.to)) for p in scene.pairs if p.kind == "snaps"}
        mated = set(map(frozenset, state.mated))
        always = _mates(scene, state, ())  # those that no thread holds
        self.mated, self.always = mated, always
        # What is glued moves as one: of such a pair nothing is asked, unless a
        # group of the project parts them (_way asks then).
        unit = units(order, scene.pairs, closed)
        if eager:  # else a way asks its own pairs
            self._ask(self._ways(pair for pair in combinations(order, 2)
                                 if pair[1] not in unit[pair[0]]))

    def _ways(self, pairs):
        """What is asked of every pair: (kind, one, other, axis)."""
        return ((kind, one, other, axis) for one, other in pairs for axis in AXES
                for kind in (("mated",) if frozenset((one, other)) in self.mated else ())
                + (() if frozenset((one, other)) in self.always else ("overlap",)))

    def judge_gaps(self, wanted):
        """The gaps of these (moving, obstacle, axis): judged as `ready` judges a
        way, clearance and seats included."""
        known = set(map(frozenset, self.state.mated))  # no clearance is asked
        known |= {frozenset((p.part, p.to)) for p in self.scene.pairs if p.kind in TOUCH}
        self._ask(("gap", one, other, axis) for one, other, axis in wanted
                  if frozenset((one, other)) not in known)

    def computed(self, groups):
        """{(group, axis): way} for knots.solve."""
        return {(group, axis): self._way(group, axis) for group in groups for axis in AXES}

    def gap(self, one, other, axis):
        """The evidence of a gap that is short or undecided, or None."""
        return self.matrix.get(("gap", one, other, axis))

    def _way(self, group, axis):
        open_mates = _mates(self.scene, self.state, group)  # a thread holds as in `ready`
        blocked, risked = {}, {}
        self._ask(self._ways((one, other) for one in group for other in self.order
                             if other not in group))
        for one in group:
            for other in self.order:
                if other in group:
                    continue
                kind = "mated" if frozenset((one, other)) in open_mates else "overlap"
                if met := self.matrix[kind, one, other, axis]:
                    if met.get("risk"):
                        risked[one, other] = met["why"]
                    else:
                        blocked[one, other] = met
                if short := self.gap(one, other, axis):
                    reason = short.get("reason")
                    risked[one, other] = (reason if reason not in (None, "no_overlap")
                                          else "gap below the clearance")
        return dict(stroke=_stroke(self.scene, self.order, group, axis), risked=risked,
                    seen=blocked, blocked={pair: met["why"] for pair, met in blocked.items()})

    def _ask(self, wanted):
        """Fill the matrix for (kind, moving, obstacle, axis), both ways round."""
        jobs = {}
        for kind, first, second, axis in wanted:
            one, other = sorted((first, second), key=lambda key: (self.prints[key] or "", key))
            axis = axis if one == first else opposite(axis)
            places = (kind, one, other, axis), (kind, other, one, opposite(axis))
            if places[0] in self.matrix:
                continue
            known = self.prints[one] and self.prints[other]
            key = f"{kind} {self.prints[one]} {self.prints[other]} {axis}" if known else None
            if key and kind == "overlap" and frozenset((one, other)) in self.snaps:
                key += " snaps"  # its depth is kept with it
            if key and kind == "mated" and unscrews(self.scene, one, other, axis):
                key += " unscrews"
            if key and kind == "gap":  # and what the two need, not how they are made
                need = _needs(self.parts[one], self.parts[other])
                key += f" {need['need'] and round(need['need'], 6)} {need['missing']} {need['threaded']}"
            if key and key in self.kept:
                took_kept(PAIRS)
                self._put(key, places, self.kept.take(key))
            elif self._apart(kind, one, other, axis):
                self._put(key, places, None)
            else:
                jobs.setdefault((one, other), {})[kind, axis] = key, places
        if not jobs:
            return
        done = {}
        try:
            done = forked(lambda pair: [self._meet(kind, *pair, axis) for kind, axis in jobs[pair]],
                          list(jobs), what=PAIRS, **self.running)
        except BaseException as error:  # stuck, a dead worker, Ctrl-C, the run's timeout
            done = getattr(error, "done", {})
            raise
        finally:  # a run that is cut short keeps what it has
            for pair, found in done.items():
                for (key, places), met in zip(jobs[pair].values(), found):
                    self._put(key, places, met)
            self.kept.save()

    def _put(self, key, places, met):
        """met is of the first place; the second is the same seen the other way round."""
        first, second = places
        self.matrix.update({first: met, second: _reversed(met, first[3])})
        if key:
            self.kept.asked[key] = met

    def _apart(self, kind, one, other, axis):
        """The boxes alone say that nothing is met."""
        one, other, step = self.parts[one], self.parts[other], self._step(one, axis)
        if kind == "overlap":
            return box_gap(swept_box(one.bounds, axis, step.stroke), other.bounds) > 0
        return kind == "gap" and _far(_pair(one, other, step))

    def _step(self, one, axis):
        return Step(axis, self.strokes[one, axis])

    def _meet(self, kind, one, other, axis):
        """What one body alone meets of one other alone, or None."""
        step = self._step(one, axis)
        one, other = self.parts[one], self.parts[other]
        if kind == "mated":
            return _mated(one, other, axis, step.stroke,
                          screw=unscrews(self.scene, one.id, other.id, axis))
        if kind == "gap":
            return _gap(one, other, step)
        found, row = _judge(replace(one, body=None), replace(other, body=None), step, 0.0,
                            _probe(upto=0.0), STILL)
        if found is FREE:
            return None
        met = (dict(why="overlap", **_of(row, "overlap_mm3", "offset_mm", "at"))
               if found == WITNESS
               else dict(why=row["reason"]))
        if frozenset((one.id, other.id)) in self.snaps:
            met["depth_mm"] = _snap_depth(one, other, axis, step.stroke)
        return met


def _reversed(met, axis):
    """The evidence with the other body moving: its point is in the body that
    stays, one travel back. Without the travel no point is said."""
    if not met or "at" not in met:
        return met
    said = {key: value for key, value in met.items() if key != "at"}
    if "offset_mm" in met:
        said["at"] = [round(value - step, 2) + 0.0
                      for value, step in zip(met["at"], along(axis, met["offset_mm"]))]
    return said


def _gap(one, other, step):
    """Is the gap of a free way short, as `ready` would say of a path?"""
    # Up to twice the need the gap tells how the body leaves a seat (_leaving).
    need = _needs(one, other)["need"]
    probe = _probe() if need is None else _probe(upto=2 * need + 0.1)
    found, row = _judge(one, other, step, 0.0, probe, STILL)
    if found == RISK:
        found, row = _leaving(one, other, step, 0.0, probe, row)
    result = {WITNESS: "blocked", RISK: "at_risk", UNRESOLVED: "unknown"}.get(found)
    return result and dict(result=result, **_of(row, "overlap_mm3", "offset_mm", "at", "reason",
                                                "gap_mm", "required_mm", "after_mm"))


def _of(row, *keys):
    return {key: row[key] for key in keys if key in row}


def _probe(**upto):
    """The probe of the CAD kernel, loaded only when a solid asks for it."""
    def probe(*pair):
        from .probe import probe as solid
        return solid(*pair, **upto)
    return probe


def _read(file):
    """The kept answers of this very tool and these packages."""
    try:
        found = json.loads(file.read_text(encoding="utf-8")) if file else {}
        if found.get("tool") != checks_hash():
            return {}, {}
        return found["pairs"], found.get("hours", {})  # none: used now
    except (OSError, ValueError, KeyError, AttributeError):
        return {}, {}


def _write(file, answers, hours):
    whole(file, dict(tool=checks_hash(), pairs=answers, hours=hours))


def whole(file, data):
    """Write JSON whole or not at all: another run may read it meanwhile. A folder that
    cannot be written keeps nothing: the answers are then judged again."""
    part = file.with_name(f"{file.name}.{os.getpid()}")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        part.write_text(json.dumps(data), encoding="utf-8")
        part.replace(file)
    except OSError:
        pass
