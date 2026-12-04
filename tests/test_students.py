"""Students and homework history (uses a throw-away database)."""

import shutil
import tempfile
import unittest
from pathlib import Path

from app.library import Library
from app.students import StudentError, Students

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


class StudentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lib = Library(self.tmp / "data", default_library=SAMPLES)
        self.students = Students(self.lib)
        exams = self.lib.scan()
        self.assertTrue(exams, "sample exams are needed")
        self.exam_a, self.exam_b = exams[0]["id"], exams[-1]["id"]

    def tearDown(self):
        self.lib._db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_names(self):
        a = self.students.create("  Ana   Popescu ")
        self.assertEqual(a["name"], "Ana Popescu")
        with self.assertRaises(StudentError):
            self.students.create("ana popescu")      # same name, other case
        with self.assertRaises(StudentError):
            self.students.create("   ")
        b = self.students.create("Mihai")
        with self.assertRaises(StudentError):
            self.students.rename(b["id"], "ANA POPESCU")
        self.students.rename(b["id"], "Mihai Ionescu")
        self.assertEqual([s["name"] for s in self.students.list()], ["Ana Popescu", "Mihai Ionescu"])

    def test_given_is_per_student(self):
        ana = self.students.create("Ana")["id"]
        mihai = self.students.create("Mihai")["id"]
        self.students.record(ana, [{"exam_id": self.exam_a, "label": "I.1"},
                                   {"exam_id": self.exam_b, "label": "III.2"}], "Tema 1", "C:/x/t1.pdf")
        self.students.record(ana, [{"exam_id": self.exam_a, "label": "I.1"}], "Tema 2", "C:/x/t2.pdf")

        given = {(g["exam_id"], g["label"]): g for g in self.students.given(ana)}
        self.assertEqual(set(given), {(self.exam_a, "I.1"), (self.exam_b, "III.2")})
        self.assertEqual(given[(self.exam_a, "I.1")]["times"], 2)
        self.assertEqual(self.students.given(mihai), [])

        history = self.students.history(ana)
        self.assertEqual([h["title"] for h in history], ["Tema 2", "Tema 1"])     # newest first
        self.assertEqual([i["label"] for i in history[1]["items"]], ["I.1", "III.2"])  # PDF order
        listing = {s["name"]: s for s in self.students.list()}
        self.assertEqual(listing["Ana"]["homework_count"], 2)
        self.assertEqual(listing["Mihai"]["homework_count"], 0)

    def test_deleting_homework_removes_marks(self):
        ana = self.students.create("Ana")["id"]
        aid = self.students.record(ana, [{"exam_id": self.exam_a, "label": "II.1"}], "", "")
        self.assertEqual(len(self.students.given(ana)), 1)
        self.students.delete_assignment(aid)
        self.assertEqual(self.students.given(ana), [])
        with self.assertRaises(KeyError):
            self.students.delete_assignment(aid)

    def test_deleting_student_removes_history(self):
        ana = self.students.create("Ana")["id"]
        self.students.record(ana, [{"exam_id": self.exam_a, "label": "II.1"}], "", "")
        self.students.delete(ana)
        self.assertEqual(self.students.list(), [])
        left = self.lib._db.execute("SELECT COUNT(*) FROM assignment_items").fetchone()[0]
        self.assertEqual(left, 0)
        with self.assertRaises(KeyError):
            self.students.given(ana)


if __name__ == "__main__":
    unittest.main()
