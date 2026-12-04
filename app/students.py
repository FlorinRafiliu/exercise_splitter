"""Students and the homework given to each of them.

Every export is stored as an *assignment*: which student, when, the PDF's
title and file, and the exercises in order.  From that history the UI shades
exercises a student has already received.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from .library import Library, display_name

SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    id       INTEGER PRIMARY KEY,
    name     TEXT NOT NULL,
    created  TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS students_name ON students(name COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS assignments (
    id          INTEGER PRIMARY KEY,
    student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    created     TEXT NOT NULL,          -- local time, ISO 8601
    title       TEXT NOT NULL DEFAULT '',
    file        TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS assignment_items (
    assignment_id  INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    position       INTEGER NOT NULL,
    exam_id        INTEGER NOT NULL REFERENCES exams(id),
    label          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS assignment_items_exam ON assignment_items(exam_id, label);
"""


class StudentError(ValueError):
    pass


class Students:
    def __init__(self, lib: Library):
        self._db: sqlite3.Connection = lib._db
        self._lock = lib._lock
        with self._lock:
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.executescript(SCHEMA)
            self._db.commit()

    # ---------- students ----------
    def list(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT s.id, s.name, COUNT(a.id) AS homework_count, MAX(a.created) AS last_homework "
                "FROM students s LEFT JOIN assignments a ON a.student_id = s.id "
                "GROUP BY s.id ORDER BY s.name COLLATE NOCASE").fetchall()
        return [dict(r) for r in rows]

    def create(self, name: str) -> dict:
        name = _clean_name(name)
        with self._lock:
            try:
                cur = self._db.execute("INSERT INTO students(name, created) VALUES(?, ?)",
                                       (name, _now()))
            except sqlite3.IntegrityError:
                raise StudentError(f"There is already a student called {name}.")
            self._db.commit()
        return {"id": cur.lastrowid, "name": name, "homework_count": 0, "last_homework": None}

    def rename(self, student_id: int, name: str) -> None:
        name = _clean_name(name)
        with self._lock:
            self._require(student_id)
            try:
                self._db.execute("UPDATE students SET name=? WHERE id=?", (name, student_id))
            except sqlite3.IntegrityError:
                raise StudentError(f"There is already a student called {name}.")
            self._db.commit()

    def delete(self, student_id: int) -> None:
        """Delete a student together with their homework history."""
        with self._lock:
            self._require(student_id)
            self._db.execute("DELETE FROM students WHERE id=?", (student_id,))
            self._db.commit()

    def name_of(self, student_id: int) -> str:
        with self._lock:
            return self._require(student_id)["name"]

    def _require(self, student_id: int) -> sqlite3.Row:
        row = self._db.execute("SELECT * FROM students WHERE id=?", (student_id,)).fetchone()
        if not row:
            raise KeyError(student_id)
        return row

    # ---------- homework ----------
    def record(self, student_id: int, items: list[dict], title: str, file: str) -> int:
        """Store an exported homework. `items` are {exam_id, label} in PDF order."""
        with self._lock:
            self._require(student_id)
            cur = self._db.execute(
                "INSERT INTO assignments(student_id, created, title, file) VALUES(?, ?, ?, ?)",
                (student_id, _now(), title, file))
            aid = cur.lastrowid
            self._db.executemany(
                "INSERT INTO assignment_items(assignment_id, position, exam_id, label) VALUES(?, ?, ?, ?)",
                [(aid, i, int(it["exam_id"]), str(it["label"])) for i, it in enumerate(items, start=1)])
            self._db.commit()
        return aid

    def history(self, student_id: int) -> list[dict]:
        """The student's homework, newest first."""
        with self._lock:
            self._require(student_id)
            assignments = self._db.execute(
                "SELECT id, created, title, file FROM assignments WHERE student_id=? "
                "ORDER BY created DESC, id DESC", (student_id,)).fetchall()
            items = self._db.execute(
                "SELECT i.assignment_id, i.position, i.exam_id, i.label, e.rel_path "
                "FROM assignment_items i JOIN assignments a ON a.id = i.assignment_id "
                "LEFT JOIN exams e ON e.id = i.exam_id "
                "WHERE a.student_id=? ORDER BY i.assignment_id, i.position", (student_id,)).fetchall()
        by_assignment: dict[int, list[dict]] = {}
        for it in items:
            exam = display_name(it["rel_path"]) if it["rel_path"] else {"title": "(missing exam)"}
            by_assignment.setdefault(it["assignment_id"], []).append({
                "exam_id": it["exam_id"], "label": it["label"],
                "exam": exam.get("short") or exam["title"]})
        return [{**dict(a), "items": by_assignment.get(a["id"], [])} for a in assignments]

    def given(self, student_id: int) -> list[dict]:
        """Every exercise the student has received: when (first and last) and how many times."""
        with self._lock:
            self._require(student_id)
            rows = self._db.execute(
                "SELECT i.exam_id, i.label, MIN(a.created) AS first, MAX(a.created) AS last, "
                "COUNT(*) AS times FROM assignment_items i JOIN assignments a ON a.id = i.assignment_id "
                "WHERE a.student_id=? GROUP BY i.exam_id, i.label", (student_id,)).fetchall()
        return [dict(r) for r in rows]

    def delete_assignment(self, assignment_id: int) -> None:
        with self._lock:
            cur = self._db.execute("DELETE FROM assignments WHERE id=?", (assignment_id,))
            if cur.rowcount == 0:
                raise KeyError(assignment_id)
            self._db.commit()


def _clean_name(name: str) -> str:
    name = " ".join(str(name).split())
    if not name:
        raise StudentError("Please type a name.")
    if len(name) > 80:
        raise StudentError("The name is too long.")
    return name


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")
