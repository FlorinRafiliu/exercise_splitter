"""Rendering: page previews for the UI, exercise thumbnails and the homework PDF."""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf

GAP = 6.0  # points between stitched pieces of an exercise that spans pages

# Homework PDF layout (A4, points)
A4_W, A4_H = 595.0, 842.0
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 40.0, 42.0, 40.0
TITLE_SIZE, CAPTION_SIZE = 15.0, 10.5
CAPTION_H = 15.0        # caption line above each exercise
EXERCISE_GAP = 16.0     # space between exercises

_FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


def _font(bold: bool) -> tuple[str, str | None]:
    """A Times font with Romanian diacritics (ă â î ș ț), falling back to the built-in one."""
    for name in (("timesbd.ttf", "arialbd.ttf") if bold else ("times.ttf", "arial.ttf")):
        f = _FONT_DIR / name
        if f.is_file():
            return ("hwB" if bold else "hwR"), str(f)
    return ("tibo" if bold else "tiro"), None


def _ascii(text: str) -> str:
    """Strip diacritics for the built-in fallback font, which lacks ș and ț."""
    table = str.maketrans("ăâîșşțţĂÂÎȘŞȚŢ", "aaissttAAISSTT")
    return text.translate(table)


def _put_text(page: pymupdf.Page, pos: tuple[float, float], text: str, size: float,
              bold: bool = False, color=(0, 0, 0)) -> None:
    name, file = _font(bold)
    if file is None:
        text = _ascii(text)
    page.insert_text(pos, text, fontname=name, fontfile=file, fontsize=size, color=color)


def build_homework_pdf(items: list[tuple[str, list[dict]]], title: str = "") -> bytes:
    """One A4 PDF with the exercises one after another.

    `items` is a list of (source PDF path, pieces) in the order chosen by the
    teacher.  Exercises are copied as vector content, so text stays sharp at
    any zoom.  An exercise is never split across two pages; one taller than a
    whole page is scaled down to fit.
    """
    if not items:
        raise ValueError("no exercises")
    sources: dict[str, pymupdf.Document] = {}
    out = pymupdf.open()
    try:
        content_w = A4_W - 2 * MARGIN_X
        page_bottom = A4_H - MARGIN_BOTTOM
        page = None
        y = 0.0

        def new_page():
            nonlocal page, y
            page = out.new_page(width=A4_W, height=A4_H)
            y = MARGIN_TOP

        new_page()
        title = title.strip()
        if title:
            _put_text(page, (MARGIN_X, y + TITLE_SIZE), title, TITLE_SIZE, bold=True)
            y += TITLE_SIZE + 14
            page.draw_line((MARGIN_X, y - 7), (A4_W - MARGIN_X, y - 7), color=(0.6, 0.6, 0.6), width=0.6)

        for n, (path, pieces) in enumerate(items, start=1):
            if not pieces:
                continue
            src = sources.get(path)
            if src is None:
                src = sources[path] = pymupdf.open(path)
            clips = [pymupdf.Rect(p["x0"], p["y0"], p["x1"], p["y1"]) for p in pieces]
            width = max(c.width for c in clips)
            body_h = sum(c.height for c in clips) + GAP * (len(clips) - 1)

            scale = min(1.0, content_w / width)
            full_h = CAPTION_H + body_h * scale
            max_h = page_bottom - MARGIN_TOP
            if full_h > max_h:                       # taller than a page: shrink to fit
                scale = (max_h - CAPTION_H) / body_h
                full_h = max_h
            if y + full_h > page_bottom and y > MARGIN_TOP + 1:
                new_page()

            _put_text(page, (MARGIN_X, y + CAPTION_SIZE), f"Exercițiul {n}", CAPTION_SIZE,
                      bold=True, color=(0.25, 0.25, 0.25))
            y += CAPTION_H
            for c, p in zip(clips, pieces):
                target = pymupdf.Rect(MARGIN_X, y, MARGIN_X + c.width * scale, y + c.height * scale)
                page.show_pdf_page(target, src, p["page"], clip=c)
                y += c.height * scale + GAP * scale
            y += EXERCISE_GAP - GAP * scale

        # Page numbers when there is more than one page.
        if out.page_count > 1:
            for i, pg in enumerate(out, start=1):
                label = f"{i} / {out.page_count}"
                _put_text(pg, (A4_W / 2 - 10, A4_H - 20), label, 9, color=(0.45, 0.45, 0.45))

        out.subset_fonts()  # embed only the glyphs used (keeps the file small)
        return out.tobytes(garbage=4, deflate=True, deflate_fonts=True)
    finally:
        out.close()
        for d in sources.values():
            d.close()


def render_page_png(path: str, page_no: int, dpi: int = 110) -> bytes:
    with pymupdf.open(path) as doc:
        pix = doc[page_no].get_pixmap(dpi=dpi, alpha=False)
        return pix.tobytes("png")


def render_exercise(path: str, pieces: list[dict], dpi: int = 200, fmt: str = "png") -> bytes:
    """Render an exercise as one image, stacking its pieces top to bottom.

    The pieces are placed as vector content on a fresh page and rendered once,
    so text stays sharp and pieces from different pages line up.
    """
    if not pieces:
        raise ValueError("exercise has no pieces")
    with pymupdf.open(path) as src:
        width = max(p["x1"] - p["x0"] for p in pieces)
        height = sum(p["y1"] - p["y0"] for p in pieces) + GAP * (len(pieces) - 1)
        out = pymupdf.open()
        try:
            page = out.new_page(width=width, height=height)
            y = 0.0
            for p in pieces:
                clip = pymupdf.Rect(p["x0"], p["y0"], p["x1"], p["y1"])
                target = pymupdf.Rect(0, y, clip.width, y + clip.height)
                page.show_pdf_page(target, src, p["page"], clip=clip)
                y += clip.height + GAP
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            if fmt in ("jpg", "jpeg"):
                return pix.tobytes("jpeg", jpg_quality=92)
            return pix.tobytes("png")
        finally:
            out.close()
