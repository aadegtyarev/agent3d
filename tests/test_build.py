"""The cache of the parts: a part is built again when anything it reaches changed.

Every part here returns a random number too, so two equal results mean that
the second one came from the cache.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import os
import pickle
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from agent3d.build import build
from agent3d.checks.memo import UNUSED_HOURS
from agent3d.part_key import Unfollowable, part_key
from agent3d.project import open_project

PART = """
import functools
import types
import uuid

WIDTH = 1


def inner():
    return WIDTH


def helper():
    return inner()


def scaled(factor):
    return factor * 2


TWICE = functools.partial(scaled, 3)


def part(depth=2):
    return helper(), depth, TWICE(), uuid.uuid4().hex


def load():
    pass
"""


# (what, the files of a project with a part p, the files the edit replaces)
STALE = [
    ("a value put among the built-in names",
     {"model3d.py": "import builtins\nbuiltins.K_OF_TEST=1\ndef p(): return K_OF_TEST"},
     {"model3d.py": "import builtins\nbuiltins.K_OF_TEST=2\ndef p(): return K_OF_TEST"}),
    ("which module a name points to",
     {"model3d.py": "import small,large\nD=small\ndef p(): return D.W",
      "small.py": "W=1", "large.py": "W=2"},
     {"model3d.py": "import small,large\nD=large\ndef p(): return D.W"}),
    ("which module a name of a helper points to",
     {"model3d.py": "import h\ndef p(): return h.size.W", "h.py": "import small,large\nsize=small",
      "small.py": "W=1", "large.py": "W=2"}, {"h.py": "import small,large\nsize=large"}),
    ("a module first imported by a helper",
     {"model3d.py": "def cfg():\n  import dims\n  return dims\ndef p(): return cfg().W",
      "dims.py": "W=1"}, {"dims.py": "W=2"}),
    ("a field of a format",
     {"model3d.py": "import dims\ndef p(): return '{0.W}'.format(dims)", "dims.py": "W=1"},
     {"dims.py": "W=2"}),
    ("a reader of a mesh file",
     {"model3d.py": "import types\nbd=types.SimpleNamespace(Mesher=list)\ndef p(): return bd.Mesher()"}, {}),
    ("a zip archive", {"model3d.py": "import zipfile\ndef p(): return zipfile.ZipFile('a.3mf')"}, {}),
    ("the names of a module", {"model3d.py": "import math\ndef p(): return dir(math)"}, {}),
    ("__getattr__ of a module",
     {"model3d.py": "import dims\ndef p(): return dims.W",
      "dims.py": "T={'W':1}\ndef __getattr__(n): return T[n]"},
     {"dims.py": "T={'W':2}\ndef __getattr__(n): return T[n]"}),
    ("a library setting read through a module of the project",
     {"model3d.py": "import h\ndef p(): return h.math.K", "h.py": "import math\nmath.K=1"},
     {"h.py": "import math\nmath.K=2"}),
    ("a function inside a set",
     {"model3d.py": "S={'a': {lambda: 1}}\ndef p(): return [f() for f in S['a']]"},
     {"model3d.py": "S={'a': {lambda: 2}}\ndef p(): return [f() for f in S['a']]"}),
    ("a method of a stored value",
     {"model3d.py": "G={'a':1}.get\ndef p(): return G('a')"},
     {"model3d.py": "G={'a':2}.get\ndef p(): return G('a')"}),
    ("the size of a file",
     {"model3d.py": "import os\ndef p(): return os.path.getsize(__file__)"}, {}),
    ("a function inside a library object",
     {"model3d.py": "import types\nT=types.SimpleNamespace(s=lambda: 1)\ndef p(): return T.s()"},
     {"model3d.py": "import types\nT=types.SimpleNamespace(s=lambda: 2)\ndef p(): return T.s()"}),
    ("which of two closures of one function",
     {"model3d.py": "def m(n): return lambda: n\nA=m(1)\nB=m(2)\nC=A\ndef p(): return A(),B(),C()"},
     {"model3d.py": "def m(n): return lambda: n\nA=m(1)\nB=m(2)\nC=B\ndef p(): return A(),B(),C()"}),
    ("a list inside a library module",
     {"model3d.py": "import math\nmath.K=[1]\ndef p(): return math.K"},
     {"model3d.py": "import math\nmath.K=[2]\ndef p(): return math.K"}),
    ("the second submodule imported at once",
     {"model3d.py": "def p():\n  from geo import o, dims\n  return dims.A",
      "geo/__init__.py": "", "geo/o.py": "", "geo/dims.py": "A=1"}, {"geo/dims.py": "A=2"}),
    ("submodule passed on by attribute",
     {"model3d.py": "import geo.dims\ndef g(m): return m.A\ndef p(): return g(geo.dims)",
      "geo/__init__.py": "", "geo/dims.py": "A=1"}, {"geo/dims.py": "A=2"}),
    ("deep module under another name",
     {"model3d.py": "def g(m): return m.A\ndef p():\n  import geo.sub.dims as d\n  return g(d)",
      "geo/__init__.py": "", "geo/sub/__init__.py": "", "geo/sub/dims.py": "A=1"},
     {"geo/sub/dims.py": "A=2"}),
    ("call moved from try to else",
     {"model3d.py": "def a(): pass\ndef b(): raise ValueError\ndef q():\n  try:\n    a()\n    b()\n"
                   "  except ValueError: return 2\n  return 1\ndef p():\n  try: return q()\n"
                   "  except ValueError: return 3"},
     {"model3d.py": "def a(): pass\ndef b(): raise ValueError\ndef q():\n  try:\n    a()\n"
                   "  except ValueError: return 2\n  else: b()\n  return 1\ndef p():\n  try: return q()\n"
                   "  except ValueError: return 3"}),
    ("function attribute", {"model3d.py": "def p(): return p.w\np.w=1"},
     {"model3d.py": "def p(): return p.w\np.w=2"}),
    ("which names share a value",
     {"model3d.py": "A=(1,2)\nB=(3,4)\nC=A\ndef p(): return A,B,C"},
     {"model3d.py": "A=(1,2)\nB=(3,4)\nC=B\ndef p(): return A,B,C"}),
    ("nesting of a list", {"model3d.py": "H=[[10,20],30]\ndef p(): return H"},
     {"model3d.py": "H=[[10],20,30]\ndef p(): return H"}),
    ("module as argument",
     {"model3d.py": "import dims\ndef g(m): return m.W\ndef p(): return g(dims)", "dims.py": "W=1"},
     {"dims.py": "W=2"}),
    ("module read by attrgetter",
     {"model3d.py": "import dims,operator\ng=operator.attrgetter('W')\ndef p(): return g(dims)",
      "dims.py": "W=1"}, {"dims.py": "W=2"}),
    ("attributes of a submodule in two functions",
     {"model3d.py": "import geo.dims\ndef a(): return geo.dims.A\ndef b(): return geo.dims.B\n"
                   "def p(): return a(),b()", "geo/__init__.py": "", "geo/dims.py": "A=1\nB=1"},
     {"geo/dims.py": "A=1\nB=2"}),
    ("from package import submodule inside",
     {"model3d.py": "def p():\n  from geo import dims\n  return dims.A",
      "geo/__init__.py": "", "geo/dims.py": "A=1"}, {"geo/dims.py": "A=2"}),
    ("a module imported inside and passed on",
     {"model3d.py": "def g(m): return m.A\ndef p():\n  from geo import dims\n  return g(dims)",
      "geo/__init__.py": "", "geo/dims.py": "A=1"}, {"geo/dims.py": "A=2"}),
    ("parameter names",
     {"model3d.py": "def f(w,h): return w-h\ndef p(): return f(w=5,h=2)"},
     {"model3d.py": "def f(h,w): return h-w\ndef p(): return f(w=5,h=2)"}),
    ("a decorator that is an object",
     {"model3d.py": "import functools\nclass D:\n  def __init__(s,f): functools.update_wrapper(s,f)\n"
                   "  def __call__(s): return s.__wrapped__()*2\n@D\ndef p(): return 1"},
     {"model3d.py": "import functools\nclass D:\n  def __init__(s,f): functools.update_wrapper(s,f)\n"
                   "  def __call__(s): return s.__wrapped__()*3\n@D\ndef p(): return 1"}),
    ("a reader imported under another name",
     {"model3d.py": "from os import getenv as rd\ndef p(): return rd('W')"}, {}),
    ("the time", {"model3d.py": "import datetime\ndef p(): return datetime.datetime.now()"}, {}),
    ("a setting of a library module", {"model3d.py": "import math\nmath.K=1\ndef p(): return math.K"},
     {"model3d.py": "import math\nmath.K=2\ndef p(): return math.K"}),
    ("a relative import", {"model3d.py": "def p():\n  from .dims import A\n  return A"}, {}),
    ("an import that fails", {"model3d.py": "def p():\n  import nope_of_test\n"}, {}),
]


class Cache(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def module(self, source):
        """The source as the model3d.py of a folder of its own, the only
        project loaded, as in a run of a command."""
        for name in [name for name in sys.modules if name.startswith("model3d_")]:
            del sys.modules[name]
        folder = Path(tempfile.mkdtemp(dir=self.root))
        (folder / "model3d.py").write_text(source)
        return open_project(folder)

    def built(self, source=PART):
        return build({"part": self.module(source).part}, cache=self.root / "cache")["part"]

    def test_a_module_in_a_sub_folder_keeps_its_pieces_beside_model3d(self):
        folder = self.root
        (folder / "model3d.py").write_text("")
        (folder / "robot").mkdir()
        (folder / "robot" / "wheel.py").write_text(
            "from agent3d.build import build\n\n"
            "def tyre():\n    return 60\n\n"
            "def wheel():\n    return build({'tyre': tyre})['tyre']\n")
        sys.path.insert(0, str(folder))
        self.addCleanup(sys.path.remove, str(folder))
        from robot.wheel import wheel
        self.addCleanup(lambda: [sys.modules.pop(name) for name in ("robot", "robot.wheel")])
        self.assertEqual(wheel(), 60)
        self.assertTrue(list((folder / ".cache").glob("tyre.*.pkl")))
        self.assertFalse((folder / "robot" / ".cache").exists())

    def test_without_model3d_in_the_repository_the_pieces_stay_beside_the_module(self):
        from agent3d.build import _cache_of
        (self.root / "model3d.py").write_text("")  # above the repository: not this project's
        (self.root / "repo" / "parts").mkdir(parents=True)
        (self.root / "repo" / "pyproject.toml").write_text("")
        module = self.root / "repo" / "parts" / "wheel.py"
        self.assertEqual(_cache_of(module), module.parent / ".cache")

    def test_an_unchanged_part_is_not_built_again(self):
        self.assertEqual(self.built(), self.built())

    def test_an_edit_of_anything_the_part_reaches_builds_it_again(self):
        first = self.built()
        for what, old, new in (
                ("a constant", "WIDTH = 1", "WIDTH = 5"),
                ("a helper two calls deep", "return WIDTH", "return WIDTH + 1"),
                ("a default argument", "depth=2", "depth=3"),
                ("an argument of a partial", "partial(scaled, 3)", "partial(scaled, 4)"),
                ("the function of a partial", "factor * 2", "factor * 3")):
            with self.subTest(what):
                self.assertIn(old, PART)
                self.assertNotEqual(self.built(PART.replace(old, new))[3], first[3])

    def test_a_module_of_the_project_is_followed_also_from_inside_a_function(self):
        source = PART.replace("return WIDTH", "import sizes_of_test\n    return sizes_of_test.W")
        sizes = self.module("def load():\n    pass\n")  # puts a folder on the path
        neighbour = Path(sizes.__file__).parent / "sizes_of_test.py"
        neighbour.write_text("W = 1\n")
        function = self.module(source).part
        first = part_key(function)
        self.assertIsNotNone(first)
        import sizes_of_test
        sizes_of_test.W = 2
        self.assertNotEqual(part_key(function), first)

    def test_what_cannot_be_followed_is_built_every_time(self):
        for what, old, new in (
                ("a class that uses getattr", "return WIDTH",
                 "return Size().width()\n\n\nclass Size:\n    def width(self):\n"
                 "        return getattr(self, 'x', 1)"),
                ("an object that cannot be pickled", "WIDTH = 1",
                 "import threading\n\n\nclass Size:\n    lock = threading.Lock()\n\n\nWIDTH = Size()"),
                ("getattr", "return WIDTH", "return getattr(uuid, 'NAMESPACE_DNS')"),
                ("a file", "return WIDTH",
                 "with open(__file__) as text:\n        return text.name"),
                ("the environment", "return WIDTH",
                 "import os\n    return os.environ.get('W')")):
            with self.subTest(what):
                source = PART.replace(old, new)
                with self.assertRaises(Unfollowable):
                    part_key(self.module(source).part)
                self.assertNotEqual(self.built(source)[3], self.built(source)[3])

    def test_a_word_in_a_docstring_is_no_use_of_it(self):
        def told():
            """The {slots} stay open all the time."""
            return 1

        def used():
            """Opens."""
            return "{0} open"

        def read():
            """{0.WIDTH}"""
            return read.__doc__.format(os)

        self.assertTrue(part_key(told))
        for one in (used, read):
            with self.subTest(one.__name__), self.assertRaises(Unfollowable):
                part_key(one)

    def test_no_edit_that_changes_the_result_keeps_the_key(self):
        for what, files, edited in STALE:
            with self.subTest(what):
                self.assertNotEqual(*self.keys(files, edited, none=("before", "after")))

    def keys(self, files, edited, none):
        """The key of p() before and after the edit; one that cannot be said
        counts as different."""
        out = []
        for side, sources in zip(none, (files, {**files, **edited})):
            folder = Path(tempfile.mkdtemp(dir=self.root))
            for name, source in sources.items():
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_text(source + "\ndef load():\n    pass\n")
            loaded = set(sys.modules)
            function = open_project(folder).p
            try:
                out.append(part_key(function))
            except Unfollowable:
                out.append(side)
            for name in set(sys.modules) - loaded:
                if str(folder) in str(getattr(sys.modules[name], "__file__", None)) or \
                        name.partition(".")[0] == "geo":
                    del sys.modules[name]
            sys.path.remove(str(folder))
        return out

    def test_the_key_is_the_same_in_every_process(self):
        folder = Path(self.module(
            "H = {'h': {'aa', 'bb', 'cc', 'dd'}}\nG = {'a': 1}.get\ndef load():\n    pass\n\n\n"
            "def p(s=frozenset({'ee', 'ff', 'gg'})):\n    return H, G, s, 'x' in {'x', 'y', 'z'}\n").__file__)
        script = ("import sys\nfrom agent3d.project import open_project\n"
                  "from agent3d.part_key import part_key\n"
                  "print(part_key(open_project(sys.argv[1]).p))")
        keys = {subprocess.run([sys.executable, "-c", script, str(folder)], check=True,
                               capture_output=True, text=True, cwd=Path(__file__).parents[1],
                               env={**os.environ, "PYTHONHASHSEED": seed}).stdout
                for seed in ("0", "7", "11")}
        self.assertEqual(len(keys), 1)

    def test_a_class_of_the_project_is_followed_by_its_code(self):
        """A dataclass, a NamedTuple and a plain class: the same key in two processes, and
        another when a method or an attribute of the class changes."""
        classes = {
            "dataclass": "from dataclasses import dataclass\n\n\n@dataclass(frozen=True)\n"
                         "class Fit:\n    width: float\n    gap: float = GAP\n\n"
                         "    def total(self):\n        return self.width + self.gap\n\n\n"
                         "def p():\n    return Fit(1.0).total()\n",
            "NamedTuple": "from typing import NamedTuple\n\n\nclass Fit(NamedTuple):\n"
                          "    width: float\n    gap: float = GAP\n\n    def total(self):\n"
                          "        return self.width + self.gap\n\n\ndef p():\n    return Fit(1.0).total()\n",
            "plain": "class Fit:\n    gap = GAP\n\n    def __init__(self, width):\n"
                     "        self.width = width\n\n    def total(self):\n"
                     "        return self.width + self.gap\n\n\ndef p():\n    return Fit(1.0).total()\n"}
        script = ("import sys\nfrom agent3d.project import open_project\n"
                  "from agent3d.part_key import part_key\nprint(part_key(open_project(sys.argv[1]).p))")

        folder = Path(tempfile.mkdtemp(dir=self.root))  # the module is named by its path

        def key(source):
            (folder / "model3d.py").write_text("GAP = 0.2\n" + source + "\ndef load():\n    pass\n")
            return subprocess.run([sys.executable, "-c", script, str(folder)], check=True, capture_output=True,
                                  text=True, cwd=Path(__file__).parents[1]).stdout

        for name, source in classes.items():
            with self.subTest(name):
                same = key(source)
                self.assertEqual(same, key(source))
                self.assertNotEqual(same, key(source.replace("self.width + self.gap", "self.width - self.gap")))  # a method
                self.assertNotEqual(same, key(source.replace("= GAP", "= 0.5")))  # an attribute
                self.assertNotEqual(same, key(source.replace("(1.0)", "(2.0)")))  # a value built in the part

    def test_a_class_key_has_the_metaclass_and_slots_but_not_the_path_of_the_project(self):
        script = ("import sys\nfrom agent3d.project import open_project\n"
                  "from agent3d.part_key import part_key\nprint(part_key(open_project(sys.argv[1]).p))")
        meta = ("class Meta(type):\n    def __call__(cls, *a):\n        return super().__call__(*a)\n\n\n"
                "class Fit(metaclass=Meta):\n    pass\n\n\ndef p():\n    return Fit()\n")
        slots = ("from dataclasses import dataclass\n\n\nclass A:\n    __slots__ = ('x',)\n\n\n"
                 "@dataclass(slots=True)\nclass B:\n    y: int = 1\n\n\ndef p():\n    return A(), B()\n")

        def key(source):
            folder = Path(tempfile.mkdtemp(dir=self.root))
            (folder / "model3d.py").write_text(source + "\ndef load():\n    pass\n")
            return subprocess.run([sys.executable, "-c", script, str(folder)], check=True, capture_output=True,
                                  text=True, cwd=Path(__file__).parents[1]).stdout

        self.assertEqual(key(meta), key(meta))  # another folder
        self.assertNotEqual(key(meta), key(meta.replace("super().__call__(*a)", "super().__call__()")))
        self.assertEqual(key(slots), key(slots))
        dataclass = ("from dataclasses import dataclass\n\n\n@dataclass\nclass B:\n    y: int = 1\n\n\n"
                     "def p():\n    return B()\n")
        self.assertEqual(key(dataclass), key(dataclass))

    def test_the_first_build_returns_what_the_file_holds(self):
        """A later run reads the file, and a solid's version must not differ."""
        made = ["built"]
        with tempfile.TemporaryDirectory() as temp:
            first = build({"p": lambda: made}, cache=temp)["p"]
        self.assertEqual(first, made)
        self.assertIsNot(first, made)

    def test_two_parts_never_share_a_file(self):
        build({"a-b": self.module(PART).part, "a_b": self.module(PART).helper},
              cache=self.root / "cache", workers=1)
        self.assertEqual(len(list((self.root / "cache").iterdir())), 2)

    def test_a_cache_file_that_cannot_be_read_is_built_again(self):
        first = self.built()
        file, = (self.root / "cache").glob("part.*.pkl")
        file.write_bytes(b"half a file")
        second = self.built()
        self.assertNotEqual(second, first)
        self.assertEqual(self.built(), second)

    def test_another_version_of_a_part_stays_while_it_is_read_and_goes_unused(self):
        self.built()
        old, = (self.root / "cache").glob("part.*.pkl")
        self.built(PART.replace("WIDTH = 1", "WIDTH = 5"))
        self.assertEqual(len(list((self.root / "cache").iterdir())), 2)  # both are fresh
        long_ago = time.time() - (UNUSED_HOURS + 1) * 3600
        os.utime(old, (long_ago, long_ago))
        self.built(PART.replace("WIDTH = 1", "WIDTH = 7"))
        self.assertFalse(old.exists())
        self.assertEqual(len(list((self.root / "cache").iterdir())), 2)

    def test_a_read_touches_the_file_once_an_hour(self):
        self.built()
        file, = (self.root / "cache").glob("part.*.pkl")
        long_ago = time.time() - 2 * 3600
        os.utime(file, (long_ago, long_ago))
        self.built()
        self.assertGreater(file.stat().st_mtime, long_ago + 3600)

    def test_parts_are_built_side_by_side(self):
        module = self.module(PART)
        out = build({"a": module.part, "b": module.helper},
                    cache=self.root / "cache", workers=2)
        self.assertEqual((out["a"][:3], out["b"]), ((1, 2, 6), 1))


class Measures(unittest.TestCase):
    """The version and bounds of a cached shape come from its file, not measured again (#49)."""

    def test_a_cached_shape_is_not_measured_again(self):
        from unittest import mock

        from build123d import Box

        from agent3d import cad

        def parts():
            return {"a": Box(10, 20, 30), "b": [Box(1, 2, 3)]}

        with tempfile.TemporaryDirectory() as folder:
            first = build({"p": parts}, cache=folder)["p"]
            known = cad.measures(first["a"]), cad.measures(first["b"][0])
            cad._KNOWN.clear()
            with mock.patch.object(cad, "version", side_effect=AssertionError("measured")), \
                    mock.patch.object(cad, "bounds", side_effect=AssertionError("measured")):
                again = build({"p": parts}, cache=folder)["p"]
                self.assertEqual(known, (cad.measures(again["a"]), cad.measures(again["b"][0])))
            self.assertEqual(known[0], (cad.version(again["a"]), cad.bounds(again["a"])))

    def test_a_file_that_does_not_match_is_built_again(self):
        from build123d import Box

        calls = []

        def parts():
            calls.append(1)
            return {"a": Box(1, 1, 1)}

        with tempfile.TemporaryDirectory() as folder:
            build({"p": parts}, cache=folder)
            (file,) = Path(folder).glob("p.*.pkl")
            file.write_bytes(pickle.dumps((pickle.dumps(parts()), [])))  # no measures for the shape
            calls.clear()
            build({"p": parts}, cache=folder)
            self.assertEqual(calls, [1])



class Slow(unittest.TestCase):
    def test_a_large_piece_that_takes_long_is_said_to_be_split_by_node(self):
        import contextlib
        import io
        from unittest import mock
        from agent3d import build as building
        from agent3d import cad
        many = lambda: [cad.box(0, 1, 0, 1, 0, 1) for _ in range(3)]
        with tempfile.TemporaryDirectory() as folder:
            for slow, said in ((0.0, True), (1e9, False)):
                with self.subTest(slow=slow), mock.patch.multiple(building, SLOW_S=slow, MANY=3), \
                        contextlib.redirect_stderr(io.StringIO()) as err:
                    build({"robot": many}, cache=Path(folder) / str(slow))
                self.assertEqual("robot (3 bodies) built in" in err.getvalue(), said, err.getvalue())


if __name__ == "__main__":
    unittest.main()
