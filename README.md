# Bac Exercise Splitter

Splits Bacalaureat math exams into exercises so a teacher can pick some and
put them into one homework PDF. Runs fully offline on the teacher's PC.

## Start

Double-click **Start.bat**. The first start installs what it needs (about a
minute); after that the app opens in the browser at http://127.0.0.1:8765.
Keep the black window open while using the app.

The first start also adds **Bac Exercise Splitter** to the Start menu
(right-click it there to *Pin to Start* or *Pin to taskbar*). If you move the
project folder, the shortcut is updated on the next start; if you delete the
shortcut, it is not created again.

Requires Python 3.11+ (tick "Add python.exe to PATH" when installing).

## Use

1. **Exams folder** (top right, *Change*): the folder with your exam PDFs.
   Sub-folders are shown as a tree on the left (click a folder to open or
   close it); the filter box searches all of them.
2. Click an exam on the left. Each exercise has a box. Click a box to add it
   to the homework list on the right; click again to remove it.
   Exercises from several exams can be mixed.
3. **For** (above the homework list): choose the student. *Students…* adds,
   renames or deletes students and shows each one's homework history.
   With a student chosen, exercises they already received are shaded gray
   ("Given 04.12.2026") and the exam list shows how many (✓3/10). An exam
   whose exercises were all given is dimmed with "✓ Done" (folders too, once
   all their exams are done); tick *Hide finished exams* to hide them.
   Deleting a homework from the history removes its gray marks.
4. **Create PDF…** (needs a student) puts the list into one A4 PDF (optional title on top),
   as *Exercițiul 1, 2, …* in the list's order, then opens it. Exercises are
   never split across two pages, and stay sharp at any zoom.

If a box is wrong, click **Edit boxes**: drag to move, drag the handles to
resize, *+ Add box* to draw one, × to delete, double-click a label to rename.
Corrections are saved automatically; *Reset to automatic* undoes them.

Status dots in the exam list: green = split, amber = please check,
blue = corrected by hand, grey = not opened yet.

## How the split works

`app/splitter.py` reads the PDF's text layer: every exercise starts with a
bold `N.` in a fixed column and every section with `SUBIECTUL …`. The page is
cut between those markers, header/footer are left out, exercises crossing a
page break are joined, and a shared section text (as in the pedagogic paper)
is put above each of its exercises. Cuts between touching exercises are moved
to the emptiest pixel row so no descenders are clipped.

## Layout

```
app/splitter.py   automatic split (PDF -> exercise boxes)
app/render.py     page previews, thumbnails and the homework PDF
app/library.py    exams folder scan + SQLite storage (data/app.db)
app/students.py   students and the homework given to each
app/server.py     local HTTP API (127.0.0.1 only)
app/static/       browser UI
tests/            regression tests on the sample exams
```

Tests: `.venv\Scripts\python -m unittest discover -s tests`

## Roadmap

- Phase 3: JPG scans and phone photos (deskew, offline OCR).
- Phase 4: older / non-CNEE layouts, batch pre-split of the whole folder.
- Later: topic tags (logarithms, matrices, integrals…) and search.
