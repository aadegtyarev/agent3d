"""The list at the end of `check`: its other ways; the pairs of sound and
broken are in tests/faults/test_journal.py."""
import unittest

from tests.faults.test_journal import MODEL, Project


class JournalTest(Project):
    def test_not_needed_is_said_of_what_is_not_declared_too(self):
        self.file.write_text(MODEL + 'NOT_NEEDED = {"drop": "on a shelf"}\n')
        found = self.checks()
        self.assertEqual(found["not_needed"], "drop (on a shelf)")
        self.assertIn("strength", found["nothing_declared"])

    def test_a_broken_file_and_another_form_are_taken_for_nothing(self):
        self.ask("rest")
        kept = self.folder / ".cache" / "journal" / "model3d.rest.json"
        for text in (kept.read_text()[:20], "[1]", '{"": 1}'):
            kept.write_text(text)
            self.assertIn("rest (never)", self.checks()["run"])

    def test_a_journal_that_cannot_be_written_keeps_the_answer(self):
        (self.folder / ".cache").write_text("not a folder")
        found = self.ask("rest")
        self.assertEqual((found["result"], found["journal"]), ("found", "not_kept"))

    def test_every_model_has_its_list(self):
        self.file.write_text(MODEL.replace("def load", "def one") +
                             "\n\nMODELS = {'x': one, 'y': lambda: one()}\n")
        self.ask("rest", "--model", "x")
        found = self.checks()
        self.assertEqual(found["x"]["passed"], "printing, rest (read it)")
        self.assertIn("rest (never)", found["y"]["run"])


if __name__ == "__main__":
    unittest.main()
