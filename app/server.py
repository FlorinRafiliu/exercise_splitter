"""Local HTTP server: JSON API + static UI. Listens on 127.0.0.1 only."""

from __future__ import annotations

import json
import os
import threading
import traceback
from collections import OrderedDict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .library import Library
from .render import build_homework_pdf, render_exercise, render_page_png
from .students import Students

STATIC = Path(__file__).parent / "static"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png"}


class _Cache:
    """Small LRU for rendered images."""

    def __init__(self, size: int = 200):
        self._d: OrderedDict = OrderedDict()
        self._size = size
        self._lock = threading.Lock()

    def get(self, key, make):
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        value = make()
        with self._lock:
            self._d[key] = value
            while len(self._d) > self._size:
                self._d.popitem(last=False)
        return value


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _tk_root():
    import tkinter

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    return root


def _choose_folder(initial: str | None) -> str | None:
    """Native Windows folder picker (runs in the server process, which is on the teacher's PC)."""
    from tkinter import filedialog

    root = _tk_root()
    try:
        path = filedialog.askdirectory(parent=root, initialdir=initial or None,
                                       title="Choose the exams folder", mustexist=True)
    finally:
        root.destroy()
    return path or None


def _choose_save_file(initial: str | None) -> str | None:
    """Native Windows "Save as" dialog for the homework PDF."""
    from tkinter import filedialog

    root = _tk_root()
    try:
        start = Path(initial) if initial else None
        path = filedialog.asksaveasfilename(
            parent=root, title="Save the homework PDF",
            initialdir=str(start.parent) if start else None,
            initialfile=start.name if start else None,
            defaultextension=".pdf", filetypes=[("PDF", "*.pdf")], confirmoverwrite=False)
    finally:
        root.destroy()
    return path or None


def export_homework(lib: Library, file: str, items: list[dict], title: str, overwrite: bool) -> Path:
    """Write the selected exercises, in order, into one PDF."""
    if not items:
        raise ApiError(400, "The homework list is empty.")
    target = Path(file).expanduser()
    if not target.is_absolute():
        raise ApiError(400, "Please give a full path, e.g. D:\\Teme\\Tema_1.pdf.")
    if target.suffix.lower() != ".pdf":
        target = target.with_name(target.name + ".pdf")
    if target.exists() and not overwrite:
        raise ApiError(409, f"exists:{target.name}")
    sources = []
    for item in items:
        try:
            pieces = lib.exercise_pieces(int(item["exam_id"]), str(item["label"]))
            path = lib.path_of(int(item["exam_id"]))
        except (KeyError, ValueError):
            raise ApiError(409, f"Exercise {item.get('label')} no longer exists in that exam. "
                                "Remove it from the list and add it again.")
        sources.append((str(path), pieces))
    data = build_homework_pdf(sources, title=title[:120])
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        target.write_bytes(data)
    except PermissionError:
        raise ApiError(409, f"Could not write {target.name}. Is it open in a PDF viewer? Close it and try again.")
    return target


def make_handler(lib: Library, students: Students):
    pages = _Cache(120)
    thumbs = _Cache(300)

    class Handler(BaseHTTPRequestHandler):
        server_version = "BacSplitter/1.0"

        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        # ---------- plumbing ----------
        def _send(self, status: int, body: bytes, ctype: str, cache: bool = False):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, status: int = 200):
            self._send(status, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            try:
                return json.loads(self.rfile.read(n).decode("utf-8"))
            except json.JSONDecodeError:
                raise ApiError(400, "Invalid JSON")

        def _dispatch(self, method: str):
            url = urlparse(self.path)
            path = unquote(url.path)
            query = {k: v[-1] for k, v in parse_qs(url.query).items()}
            try:
                if not path.startswith("/api/"):
                    if method != "GET":
                        raise ApiError(405, "Method not allowed")
                    return self._static(path)
                return self._api(method, path, query)
            except ApiError as e:
                self._json({"error": str(e)}, e.status)
            except KeyError:
                self._json({"error": "Not found"}, 404)
            except ValueError as e:
                self._json({"error": str(e)}, 400)
            except Exception as e:  # pragma: no cover - surfaced to the UI
                traceback.print_exc()
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_DELETE(self):
            self._dispatch("DELETE")

        def do_PUT(self):
            self._dispatch("PUT")

        # ---------- static ----------
        def _static(self, path: str):
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            file = (STATIC / rel).resolve()
            if STATIC.resolve() not in file.parents or not file.is_file():
                raise ApiError(404, "Not found")
            self._send(200, file.read_bytes(), CONTENT_TYPES.get(file.suffix, "application/octet-stream"))

        # ---------- API ----------
        def _api(self, method: str, path: str, q: dict):
            parts = path.strip("/").split("/")[1:]  # drop "api"

            if parts == ["settings"]:
                if method == "GET":
                    default_export = str(Path.home() / "Documents" / "Teme")
                    return self._json({"library_dir": str(lib.root),
                                       "export_parent": lib.get_setting("last_export_dir") or default_export})
                if method == "POST":
                    body = self._body()
                    d = str(body.get("library_dir", "")).strip()
                    if not d or not Path(d).is_dir():
                        raise ApiError(400, f"Folder not found: {d}")
                    lib.set_setting("library_dir", d)
                    return self._json({"library_dir": d})

            if parts == ["exams"] and method == "GET":
                return self._json({"library_dir": str(lib.root), "exams": lib.scan()})

            if len(parts) >= 2 and parts[0] == "exams":
                exam_id = int(parts[1])
                if len(parts) == 2 and method == "GET":
                    return self._json(lib.get(exam_id))
                if len(parts) == 2 and method == "PUT":
                    body = self._body()
                    return self._json(lib.save(exam_id, body.get("exercises", []), body.get("stems", {})))
                if parts[2:] == ["reset"] and method == "POST":
                    return self._json(lib.reset(exam_id))
                if len(parts) == 4 and parts[2] == "page" and method == "GET":
                    page_no = int(parts[3].removesuffix(".png"))
                    src = lib.path_of(exam_id)
                    key = (str(src), src.stat().st_mtime, page_no)
                    png = pages.get(key, lambda: render_page_png(str(src), page_no, dpi=110))
                    return self._send(200, png, "image/png", cache=True)
                if len(parts) == 4 and parts[2] == "exercise" and method == "GET":
                    label = parts[3].removesuffix(".png")
                    src = lib.path_of(exam_id)
                    rev = lib.get(exam_id)["rev"]
                    key = (exam_id, rev, label)
                    pieces = lib.exercise_pieces(exam_id, label)
                    png = thumbs.get(key, lambda: render_exercise(str(src), pieces, dpi=72))
                    return self._send(200, png, "image/png")

            if parts == ["browse"] and method == "POST":
                body = self._body()
                try:
                    if body.get("mode") == "save":
                        chosen = _choose_save_file(body.get("initial"))
                    else:
                        chosen = _choose_folder(body.get("initial"))
                except Exception as e:
                    raise ApiError(501, f"File picker unavailable ({e}). Type the path instead.")
                return self._json({"path": chosen})

            # ---- students and their homework history
            if parts == ["students"]:
                if method == "GET":
                    return self._json({"students": students.list()})
                if method == "POST":
                    return self._json(students.create(self._body().get("name", "")))
            if len(parts) >= 2 and parts[0] == "students":
                sid = int(parts[1])
                if len(parts) == 2 and method == "PUT":
                    students.rename(sid, self._body().get("name", ""))
                    return self._json({"ok": True})
                if len(parts) == 2 and method == "DELETE":
                    students.delete(sid)
                    return self._json({"ok": True})
                if parts[2:] == ["history"] and method == "GET":
                    return self._json({"history": students.history(sid)})
                if parts[2:] == ["given"] and method == "GET":
                    return self._json({"given": students.given(sid)})
            if len(parts) == 2 and parts[0] == "assignments" and method == "DELETE":
                students.delete_assignment(int(parts[1]))
                return self._json({"ok": True})

            if parts == ["export"] and method == "POST":
                body = self._body()
                try:
                    student_id = int(body.get("student_id"))
                    students.name_of(student_id)
                except (TypeError, ValueError, KeyError):
                    raise ApiError(400, "Choose the student this homework is for.")
                items = body.get("items", [])
                title = str(body.get("title", ""))
                target = export_homework(lib, str(body.get("file", "")).strip(), items,
                                         title, bool(body.get("overwrite")))
                aid = students.record(student_id, items, title.strip(), str(target))
                lib.set_setting("last_export_dir", str(target.parent))
                if body.get("open_file", True) and hasattr(os, "startfile"):
                    try:
                        os.startfile(target)  # type: ignore[attr-defined]
                    except OSError:
                        pass
                return self._json({"file": str(target), "assignment_id": aid})

            raise ApiError(404, "Not found")

    return Handler


def serve(lib: Library, students: Students, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(lib, students))
    httpd.daemon_threads = True
    return httpd
