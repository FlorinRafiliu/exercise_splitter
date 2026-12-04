"""Regression tests for the automatic splitter on the sample exams.

Run:  .venv\\Scripts\\python -m unittest discover -s tests
"""

import unittest
from pathlib import Path

from app.splitter import split_pdf

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def sample(name: str) -> Path:
    """A sample exam by file name, wherever it sits under samples/."""
    found = next(SAMPLES.rglob(name), None)
    return found if found else SAMPLES / name

STANDARD = [f"I.{n}" for n in range(1, 7)] + ["II.1", "II.2", "III.1", "III.2"]
PEDAGOGIC = [f"{s}.{n}" for s in ("I", "II", "III") for n in range(1, 7)]

EXPECTED = {
    "2020_E_c_Matematica_S2_M_tehnologic_Subiect_03_LRO.pdf": (STANDARD, set()),
    "2023_E_c_Matematica_S2_M_pedagogic_Subiect_07_LRO.pdf": (PEDAGOGIC, {"II", "III"}),
    "2023_E_c_Matematica_SS_M_st-nat_Subiect_06_LRO.pdf": (STANDARD, set()),
    "2025_E_c_Matematica_S2_M_mate-info_Subiect_09_LRO.pdf": (STANDARD, set()),
}


class SplitterTest(unittest.TestCase):
    def test_samples(self):
        for name, (labels, stems) in EXPECTED.items():
            path = sample(name)
            if not path.exists():
                self.skipTest(f"missing sample {name}")
            with self.subTest(exam=name):
                r = split_pdf(str(path))
                self.assertEqual([e.label for e in r.exercises], labels)
                self.assertEqual(set(r.stems), stems)
                self.assertFalse(r.needs_check, r.warnings)
                for e in r.exercises:
                    self.assertEqual(e.stem is not None, e.label.split(".")[0] in stems)

                # No two boxes on a page overlap, and every box has a sensible height.
                boxes = [p for e in r.exercises for p in e.pieces] + \
                        [p for ps in r.stems.values() for p in ps]
                for p in boxes:
                    self.assertGreater(p.y1 - p.y0, 8)
                by_page = {}
                for p in boxes:
                    by_page.setdefault(p.page, []).append(p)
                for ps in by_page.values():
                    ps.sort(key=lambda p: p.y0)
                    for a, b in zip(ps, ps[1:]):
                        self.assertLessEqual(a.y1, b.y0 + 0.01)

    def test_page_break(self):
        # In the 2025 paper, III.2 is the only exercise on page 2.
        r = split_pdf(str(sample("2025_E_c_Matematica_S2_M_mate-info_Subiect_09_LRO.pdf")))
        last = r.exercises[-1]
        self.assertEqual(last.label, "III.2")
        self.assertEqual([p.page for p in last.pieces], [1])

    def test_part_c_kept(self):
        # Regression: II.2 c) sits right above "SUBIECTUL al III-lea" and was once cut off.
        r = split_pdf(str(sample("2020_E_c_Matematica_S2_M_tehnologic_Subiect_03_LRO.pdf")))
        ii2 = next(e for e in r.exercises if e.label == "II.2")
        self.assertGreater(ii2.pieces[-1].y1, 510)


class HomeworkPdfTest(unittest.TestCase):
    def test_exercises_in_order_and_not_split(self):
        from dataclasses import asdict

        import pymupdf

        from app.render import build_homework_pdf

        path = str(sample("2025_E_c_Matematica_S2_M_mate-info_Subiect_09_LRO.pdf"))
        r = split_pdf(path)
        items = [(path, [asdict(p) for p in e.pieces]) for e in r.exercises]  # all 10
        doc = pymupdf.open(stream=build_homework_pdf(items, title="Temă"))
        self.assertGreater(doc.page_count, 1)
        captions = []
        for pno, page in enumerate(doc):
            for n in range(1, len(items) + 1):
                if page.search_for(f"Exercițiul {n}\n") or f"Exercițiul {n}\n" in page.get_text():
                    captions.append((n, pno))
        self.assertEqual([n for n, _ in captions], list(range(1, len(items) + 1)))
        self.assertIn("Temă", doc[0].get_text())
        # Every exercise's own text is on the same page as its caption.
        page_of = dict(captions)
        self.assertIn("Arătați că", doc[page_of[1]].get_text())


if __name__ == "__main__":
    unittest.main()
