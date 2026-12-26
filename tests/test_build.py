"""The cache of the parts: a part is built again when anything it reaches changed.

Every part here returns a random number too, so two equal results mean that
the second one came from the cache.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import sys
import tempfile
import unittest
from pathlib import Path

from model_assembly_checker.build import build, key
from model_assembly_checker.project import open_project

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
    ("the second submodule imported at once",
     {"checks.py": "def p():\n  from geo import o, dims\n  return dims.A",
      "geo/__init__.py": "", "geo/o.py": "", "geo/dims.py": "A=1"}, {"geo/dims.py": "A=2"}),
    ("submodule passed on by attribute",
     {"checks.py": "import geo.dims\ndef g(m): return m.A\ndef p(): return g(geo.dims)",
      "geo/__init__.py": "", "geo/dims.py": "A=1"}, {"geo/dims.py": "A=2"}),
    ("deep module under another name",
     {"checks.py": "def g(m): return m.A\ndef p():\n  import geo.sub.dims as d\n  return g(d)",
      "geo/__init__.py": "", "geo/sub/__init__.py": "", "geo/sub/dims.py": "A=1"},
     {"geo/sub/dims.py": "A=2"}),
    ("call moved from try to else",
     {"checks.py": "def a(): pass\ndef b(): raise ValueError\ndef q():\n  try:\n    a()\n    b()\n"
                   "  except ValueError: return 2\n  return 1\ndef p():\n  try: return q()\n"
                   "  except ValueError: return 3"},
     {"checks.py": "def a(): pass\ndef b(): raise ValueError\ndef q():\n  try:\n    a()\n"
                   "  except ValueError: return 2\n  else: b()\n  return 1\ndef p():\n  try: return q()\n"
                   "  except ValueError: return 3"}),
    ("function attribute", {"checks.py": "def p(): return p.w\np.w=1"},
     {"checks.py": "def p(): return p.w\np.w=2"}),
    ("which names share a value",
     {"checks.py": "A=(1,2)\nB=(3,4)\nC=A\ndef p(): return A,B,C"},
     {"checks.py": "A=(1,2)\nB=(3,4)\nC=B\ndef p(): return A,B,C"}),
    ("nesting of a list", {"checks.py": "H=[[10,20],30]\ndef p(): return H"},
     {"checks.py": "H=[[10],20,30]\ndef p(): return H"}),
    ("module as argument",
     {"checks.py": "import dims\ndef g(m): return m.W\ndef p(): return g(dims)", "dims.py": "W=1"},
     {"dims.py": "W=2"}),
    ("module read by attrgetter",
     {"checks.py": "import dims,operator\ng=operator.attrgetter('W')\ndef p(): return g(dims)",
      "dims.py": "W=1"}, {"dims.py": "W=2"}),
    ("attributes of a submodule in two functions",
     {"checks.py": "import geo.dims\ndef a(): return geo.dims.A\ndef b(): return geo.dims.B\n"
                   "def p(): return a(),b()", "geo/__init__.py": "", "geo/dims.py": "A=1\nB=1"},
     {"geo/dims.py": "A=1\nB=2"}),
    ("from package import submodule inside",
     {"checks.py": "def p():\n  from geo import dims\n  return dims.A",
      "geo/__init__.py": "", "geo/dims.py": "A=1"}, {"geo/dims.py": "A=2"}),
    ("a module imported inside and passed on",
     {"checks.py": "def g(m): return m.A\ndef p():\n  from geo import dims\n  return g(dims)",
      "geo/__init__.py": "", "geo/dims.py": "A=1"}, {"geo/dims.py": "A=2"}),
    ("parameter names",
     {"checks.py": "def f(w,h): return w-h\ndef p(): return f(w=5,h=2)"},
     {"checks.py": "def f(h,w): return h-w\ndef p(): return f(w=5,h=2)"}),
    ("a decorator that is an object",
     {"checks.py": "import functools\nclass D:\n  def __init__(s,f): functools.update_wrapper(s,f)\n"
                   "  def __call__(s): return s.__wrapped__()*2\n@D\ndef p(): return 1"},
     {"checks.py": "import functools\nclass D:\n  def __init__(s,f): functools.update_wrapper(s,f)\n"
                   "  def __call__(s): return s.__wrapped__()*3\n@D\ndef p(): return 1"}),
    ("a reader imported under another name",
     {"checks.py": "from os import getenv as rd\ndef p(): return rd('W')"}, {}),
    ("the time", {"checks.py": "import datetime\ndef p(): return datetime.datetime.now()"}, {}),
    ("a setting of a library module", {"checks.py": "import math\nmath.K=1\ndef p(): return math.K"},
     {"checks.py": "import math\nmath.K=2\ndef p(): return math.K"}),
    ("a relative import", {"checks.py": "def p():\n  from .dims import A\n  return A"}, {}),
    ("an import that fails", {"checks.py": "def p():\n  import nope_of_test\n"}, {}),
]


class Cache(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def module(self, source):
        """The source as the checks.py of a folder of its own."""
        folder = Path(tempfile.mkdtemp(dir=self.root))
        (folder / "checks.py").write_text(source)
        return open_project(folder)

    def built(self, source=PART):
        return build({"part": self.module(source).part}, cache=self.root / "cache")["part"]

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
        first = key(function)
        self.assertIsNotNone(first)
        import sizes_of_test
        sizes_of_test.W = 2
        self.assertNotEqual(key(function), first)

    def test_what_cannot_be_followed_is_built_every_time(self):
        for what, old, new in (
                ("a class of the project", "return WIDTH",
                 "return Size.width\n\n\nclass Size:\n    width = 1\n\n\ndef unused():\n    pass"),
                ("a subclass of a tuple", "WIDTH = 1",
                 "class Size(tuple):\n    pass\n\n\nWIDTH = Size((1,))"),
                ("an object of one", "WIDTH = 1",
                 "class Size:\n    pass\n\n\nWIDTH = Size()"),
                ("a function inside a library object", "WIDTH = 1",
                 "WIDTH = types.SimpleNamespace(size=lambda: 1)"),
                ("getattr", "return WIDTH", "return getattr(uuid, 'NAMESPACE_DNS')"),
                ("a file", "return WIDTH",
                 "with open(__file__) as text:\n        return text.name"),
                ("the environment", "return WIDTH",
                 "import os\n    return os.environ.get('W')")):
            with self.subTest(what):
                source = PART.replace(old, new)
                self.assertIsNone(key(self.module(source).part))
                self.assertNotEqual(self.built(source)[3], self.built(source)[3])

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
            out.append(key(open_project(folder).p) or side)
            for name in set(sys.modules) - loaded:
                if str(folder) in str(getattr(sys.modules[name], "__file__", None)) or \
                        name.partition(".")[0] == "geo":
                    del sys.modules[name]
            sys.path.remove(str(folder))
        return out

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

    def test_only_the_newest_file_of_a_part_stays(self):
        self.built()
        self.built(PART.replace("WIDTH = 1", "WIDTH = 5"))
        self.assertEqual(len(list((self.root / "cache").iterdir())), 1)

    def test_parts_are_built_side_by_side(self):
        module = self.module(PART)
        out = build({"a": module.part, "b": module.helper},
                    cache=self.root / "cache", workers=2)
        self.assertEqual((out["a"][:3], out["b"]), ((1, 2, 6), 1))


if __name__ == "__main__":
    unittest.main()
