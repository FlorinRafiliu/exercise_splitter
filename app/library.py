"""Exam library: scanning the teacher's folder and storing splits in SQLite.

Each exam keeps two splits:
  * auto   - what the splitter produced (used by "Reset to automatic");
  * current - what the teacher sees, including manual corrections.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from pathlib import Path

from .splitter import split_pdf

SUPPORTED = {".pdf"}  # JPG/PNG support arrives in phase 3

NAME_RE = re.compile(
    r"(?P<year>\d{4})_E_c_Matematica_(?P<session>[A-Za-z0-9]+)_M_(?P<profile>[^_]+)_Subiect_(?P<var>\d+)",
    re.IGNORECASE,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exams (
    id          INTEGER PRIMARY KEY,
    rel_path    TEXT UNIQUE NOT NULL,
    mtime       REAL,
    size        INTEGER,
    auto_json   TEXT,
    split_json  TEXT,
    edited      INTEGER NOT NULL DEFAULT 0,
    rev         INTEGER NOT NULL DEFAULT 0
);
"""


def display_name(rel_path: str) -> dict:
    """Readable name and metadata from a CNEE file name (falls back to the file name)."""
    stem = Path(rel_path).stem
    m = NAME_RE.search(stem)
    if not m:
        return {"title": stem, "year": None, "profile": None, "variant": None}
    profile = m.group("profile")
    variant = int(m.group("var"))
    return {
        "title": f"{m.group('year')} · {profile} · Varianta {variant}",
        "short": f"{m.group('year')} {profile} V{variant:02d}",
        "year": int(m.group("year")),
        "profile": profile,
        "variant": variant,
    }


class Library:
    def __init__(self, data_dir: Path, default_library: Path):
        data_dir.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(data_dir / "app.db", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(SCHEMA)
            self._db.commit()
        if not self.get_setting("library_dir"):
            self.set_setting("library_dir", str(default_library))

    # ---------- settings ----------
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
            self._db.commit()

    @property
    def root(self) -> Path:
        return Path(self.get_setting("library_dir") or ".")

    # ---------- exams ----------
    def scan(self) -> list[dict]:
        """List exam files on disk, registering new ones in the database."""
        root = self.root
        found = []
        if root.is_dir():
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames.sort()
                for fn in sorted(filenames):
                    if Path(fn).suffix.lower() in SUPPORTED:
                        found.append(Path(dirpath, fn).relative_to(root).as_posix())
        with self._lock:
            for rel in found:
                self._db.execute("INSERT OR IGNORE INTO exams(rel_path) VALUES(?)", (rel,))
            self._db.commit()
            rows = {r["rel_path"]: r for r in self._db.execute(
                "SELECT id, rel_path, split_json, edited FROM exams")}
        out = []
        for rel in found:
            r = rows[rel]
            status = "new"
            if r["split_json"]:
                status = "edited" if r["edited"] else (
                    "check" if json.loads(r["split_json"]).get("needs_check") else "ok")
            folder = str(Path(rel).parent.as_posix())
            out.append({"id": r["id"], "rel_path": rel, "folder": "" if folder == "." else folder,
                        "status": status, **display_name(rel)})
        return out

    def path_of(self, exam_id: int) -> Path:
        with self._lock:
            row = self._db.execute("SELECT rel_path FROM exams WHERE id=?", (exam_id,)).fetchone()
        if not row:
            raise KeyError(exam_id)
        root = self.root.resolve()
        path = (root / row["rel_path"]).resolve()
        if root not in path.parents or not path.is_file():
            raise KeyError(exam_id)
        return path

    def get(self, exam_id: int) -> dict:
        """The exam's current split, splitting it now if needed."""
        path = self.path_of(exam_id)
        st = path.stat()
        with self._lock:
            row = self._db.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone()
            changed = row["mtime"] != st.st_mtime or row["size"] != st.st_size
            if row["split_json"] is None or (changed and not row["edited"]):
                auto = json.dumps(split_pdf(str(path)).to_dict())
                self._db.execute(
                    "UPDATE exams SET auto_json=?, split_json=?, mtime=?, size=?, edited=0, rev=rev+1 "
                    "WHERE id=?", (auto, auto, st.st_mtime, st.st_size, exam_id))
                self._db.commit()
                row = self._db.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone()
        data = json.loads(row["split_json"])
        data.update(id=exam_id, rel_path=row["rel_path"], edited=bool(row["edited"]),
                    rev=row["rev"], **display_name(row["rel_path"]))
        return data

    def save(self, exam_id: int, exercises: list[dict], stems: dict) -> dict:
        """Store the teacher's corrected boxes."""
        current = self.get(exam_id)
        data = {
            "pages": current["pages"],
            "exercises": _clean_exercises(exercises, len(current["pages"])),
            "stems": {str(k): _clean_pieces(v, len(current["pages"])) for k, v in stems.items()},
            "needs_check": False,
            "warnings": [],
        }
        with self._lock:
            self._db.execute("UPDATE exams SET split_json=?, edited=1, rev=rev+1 WHERE id=?",
                             (json.dumps(data), exam_id))
            self._db.commit()
        return self.get(exam_id)

    def reset(self, exam_id: int) -> dict:
        """Throw away manual corrections and re-run the automatic split."""
        with self._lock:
            self._db.execute("UPDATE exams SET split_json=NULL, edited=0 WHERE id=?", (exam_id,))
            self._db.commit()
        return self.get(exam_id)

    def exercise_pieces(self, exam_id: int, label: str) -> list[dict]:
        """Pieces to render for one exercise: its section stem (if any) then its own boxes."""
        data = self.get(exam_id)
        for ex in data["exercises"]:
            if ex["label"] == label:
                stem = data.get("stems", {}).get(ex.get("stem") or "", [])
                return list(stem) + list(ex["pieces"])
        raise KeyError(label)


def _clean_pieces(pieces, n_pages: int) -> list[dict]:
    out = []
    for p in pieces:
        page = int(p["page"])
        x0, y0, x1, y1 = (float(p[k]) for k in ("x0", "y0", "x1", "y1"))
        if not 0 <= page < n_pages:
            raise ValueError("page out of range")
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        out.append({"page": page, "x0": x0, "y0": y0, "x1": x1, "y1": y1})
    out.sort(key=lambda p: (p["page"], p["y0"]))
    return out


def _clean_exercises(exercises, n_pages: int) -> list[dict]:
    out, seen = [], set()
    for ex in exercises:
        label = str(ex["label"]).strip()[:20]
        if not label or label in seen:
            raise ValueError(f"duplicate or empty label: {label!r}")
        seen.add(label)
        pieces = _clean_pieces(ex["pieces"], n_pages)
        if pieces:
            out.append({"label": label, "stem": ex.get("stem"), "pieces": pieces})
    return out
