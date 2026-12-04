"""Automatic splitting of a Bacalaureat exam PDF into exercises.

The CNEE layout is very regular:
  * a full-width horizontal rule under the page header and one above the footer;
  * each section starts with a bold "SUBIECTUL I / al II-lea / ..." line;
  * each exercise starts with a bold "N." at a fixed left position.

We find those anchors from the PDF text layer and cut the page between them.
Nothing assumes a fixed number of exercises, so other profiles and older
papers work as long as they use section headers and numbered exercises.

Coordinates are PDF points with the origin at the top-left of the page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from statistics import median

import pymupdf

SECTION_RE = re.compile(r"^\s*SUBIECTUL\s+(?:al\s+)?([IVX]+)\b", re.IGNORECASE)
MARKER_RE = re.compile(r"^\s*(?:\d+\s*p\s+)?(\d{1,2})\s*\.(?:\s|$)")
HEADER_FOOTER_RE = re.compile(
    r"Ministerul|Centrul Na[țţt]ional|Prob[ăa] scris[ăa]|Pagina\s+\d+\s+din\s+\d+",
    re.IGNORECASE,
)

PAD = 3.0          # points of breathing room around a crop
MIN_PIECE = 6.0    # a piece shorter than this is treated as empty


@dataclass
class Piece:
    page: int      # 0-based page index
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class Exercise:
    label: str                 # e.g. "II.1"
    pieces: list[Piece] = field(default_factory=list)
    stem: str | None = None    # section whose shared stem goes above it on export

    def to_dict(self) -> dict:
        return {"label": self.label, "stem": self.stem,
                "pieces": [asdict(p) for p in self.pieces]}


@dataclass
class SplitResult:
    pages: list[dict]                 # [{"w": float, "h": float}]
    exercises: list[Exercise]
    stems: dict[str, list[Piece]]     # section -> shared stem ("Se consideră ...")
    needs_check: bool
    warnings: list[str]

    def to_dict(self) -> dict:
        return {
            "pages": self.pages,
            "exercises": [e.to_dict() for e in self.exercises],
            "stems": {k: [asdict(p) for p in v] for k, v in self.stems.items()},
            "needs_check": self.needs_check,
            "warnings": self.warnings,
        }


@dataclass
class _Obj:
    y0: float
    y1: float
    x0: float
    x1: float
    text: str = ""     # empty for drawings and images


@dataclass
class _Anchor:
    kind: str          # "section" or "marker"
    page: int
    y0: float
    y1: float
    x0: float
    value: str         # roman numeral or exercise number
    bold: bool


@dataclass
class _PageInfo:
    w: float
    h: float
    top: float         # content band (between header and footer)
    bottom: float
    left: float
    right: float
    objects: list[_Obj]


def _is_bold(span: dict) -> bool:
    return bool(span["flags"] & 16) or "bold" in span.get("font", "").lower()


def _analyse_page(page: pymupdf.Page, pno: int) -> tuple[_PageInfo, list[_Anchor]]:
    w, h = page.rect.width, page.rect.height

    # Horizontal rules that frame the header and footer.
    hrules, vrules, small_drawings = [], [], []
    for d in page.get_drawings():
        r = d["rect"]
        if r.height < 2.5 and r.width > 0.6 * w:
            hrules.append(r)
        elif r.height < 2.5 and r.width > 0.35 * w:
            hrules.append(r)          # table separators: ignore for content
        elif r.width < 2.5 and r.height > 40:
            vrules.append(r)          # table column line: ignore for content
        else:
            small_drawings.append(r)  # fraction bars, radicals, arrows, ...

    # The header rule is the highest wide rule near the top and the footer rule
    # the lowest near the bottom; table separators sit between them.
    wide = [r for r in hrules if r.width > 0.6 * w]
    top_rules = [r for r in wide if r.y1 < 0.2 * h]
    bottom_rules = [r for r in wide if r.y0 > 0.8 * h]
    top = min((r.y1 for r in top_rules), default=0.0)
    bottom = max((r.y0 for r in bottom_rules), default=h)

    objects: list[_Obj] = []
    anchors: list[_Anchor] = []
    text = page.get_text("dict")
    for block in text["blocks"]:
        if block.get("type") == 1:  # image
            x0, y0, x1, y1 = block["bbox"]
            objects.append(_Obj(y0, y1, x0, x1))
            continue
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            if not spans:
                continue
            x0, y0, x1, y1 = line["bbox"]
            txt = "".join(s["text"] for s in spans).strip()

            # Header/footer text (also used when the rules are missing).
            if HEADER_FOOTER_RE.search(txt) and (y1 < 0.15 * h or y0 > 0.85 * h):
                if y1 < 0.15 * h:
                    top = max(top, y1)
                else:
                    bottom = min(bottom, y0)
                continue

            objects.append(_Obj(y0, y1, x0, x1, txt))
            bold = _is_bold(spans[0])

            m = SECTION_RE.match(txt)
            if m:
                anchors.append(_Anchor("section", pno, y0, y1, x0, m.group(1).upper(), bold))
                continue
            m = MARKER_RE.match(spans[0]["text"]) or MARKER_RE.match(txt)
            if m and x0 < 0.35 * w:
                # The number span itself gives the column position.
                num_x = x0
                for s in spans:
                    if re.match(r"^\s*\d{1,2}\s*\.", s["text"]):
                        num_x = s["bbox"][0]
                        break
                anchors.append(_Anchor("marker", pno, y0, y1, num_x, m.group(1),
                                       any(_is_bold(s) for s in spans[:2])))

    for r in small_drawings:
        objects.append(_Obj(r.y0, r.y1, r.x0, r.x1))

    objects = [o for o in objects if o.y0 >= top - 1 and o.y1 <= bottom + 1]

    # Horizontal extent: the framing rule if present, else the content.
    if wide:
        left = min(r.x0 for r in wide)
        right = max(r.x1 for r in wide)
    elif objects:
        left = min(o.x0 for o in objects)
        right = max(o.x1 for o in objects)
    else:
        left, right = 0.0, w
    if objects:
        left = min(left, min(o.x0 for o in objects))
        right = max(right, max(o.x1 for o in objects))

    return _PageInfo(w, h, top, bottom, left, right, objects), anchors


def _filter_markers(anchors: list[_Anchor]) -> tuple[list[_Anchor], float | None]:
    """Keep only markers in the exercise-number column (drops stray "2." in formulas)."""
    markers = [a for a in anchors if a.kind == "marker"]
    if not markers:
        return anchors, None
    bold = [a for a in markers if a.bold]
    pool = bold if len(bold) >= 2 else markers
    column = median(a.x0 for a in pool)
    keep = {id(a) for a in pool if abs(a.x0 - column) <= 6}
    return [a for a in anchors if a.kind == "section" or id(a) in keep], column


def _row_band(anchor: _Anchor, info: _PageInfo, floor: float) -> tuple[float, float]:
    """Vertical band of the anchor's row, extended over objects that cross its line.

    One pass only, and capped: chaining would let tall glyphs (big parentheses)
    creep upwards into the previous exercise.
    """
    top, bottom = anchor.y0, anchor.y1
    if anchor.kind == "section":
        # Same row only, e.g. "(30 de puncte)" on the right.
        for o in info.objects:
            if abs(o.y0 - anchor.y0) < 3 and abs(o.y1 - anchor.y1) < 3:
                top, bottom = min(top, o.y0), max(bottom, o.y1)
        return top, bottom
    line_h = max(anchor.y1 - anchor.y0, 8.0)
    middle = (anchor.y0 + anchor.y1) / 2
    for o in info.objects:
        # A tall formula on this row reaches across the row's middle; the
        # previous line's descenders only touch its top edge.
        # (The "5p" label sits a point or so higher than the number; ignore that.)
        crosses = o.y0 < anchor.y0 - 2.0 and o.y1 > middle
        if crosses and o.y0 >= max(floor, anchor.y0 - 1.5 * line_h):
            top = min(top, o.y0)
    return top, bottom


def _shrink(info: _PageInfo, y0: float, y1: float) -> tuple[float, float] | None:
    """Tighten a vertical band to the content inside it."""
    inside = [o for o in info.objects if o.y1 > y0 + 0.5 and o.y0 < y1 - 0.5]
    if not inside:
        return None
    a = max(y0, min(o.y0 for o in inside))
    b = min(y1, max(o.y1 for o in inside))
    if b - a < MIN_PIECE:
        return None
    return a, b


def _band_pieces(infos: list[_PageInfo], start: tuple[int, float],
                 end: tuple[int, float]) -> list[Piece]:
    """Pieces covering the content from `start` to `end`, possibly across pages."""
    pieces = []
    (p0, y0), (p1, y1) = start, end
    for p in range(p0, p1 + 1):
        info = infos[p]
        a = y0 if p == p0 else info.top
        b = y1 if p == p1 else info.bottom
        band = _shrink(info, a, b)
        if band:
            pieces.append(Piece(p, info.left, band[0], info.right, band[1]))
    return pieces


def _has_stem_text(infos: list[_PageInfo], start: tuple[int, float],
                   end: tuple[int, float], column: float | None) -> bool:
    """True if a real sentence (not just parts of a formula) starts in the number column."""
    if column is None:
        return False
    (p0, y0), (p1, y1) = start, end
    for p in range(p0, p1 + 1):
        a = y0 if p == p0 else infos[p].top
        b = y1 if p == p1 else infos[p].bottom
        for o in infos[p].objects:
            if (o.text and o.y0 >= a - 0.5 and o.y1 <= b + 0.5
                    and abs(o.x0 - column) <= 8
                    and sum(ch.isalpha() for ch in o.text) >= 4):
                return True
    return False


def _best_cut(page: pymupdf.Page, x0: float, x1: float, lo: float, hi: float, guess: float) -> float:
    """Emptiest pixel row between lo and hi (closest to `guess` on ties).

    Text boxes overlap in tight layouts (descenders of one line reach into the
    next line's box), so the cut is chosen by looking at the actual ink.
    """
    if hi - lo < 1.0 or x1 - x0 < 10:
        return guess
    dpi = 288
    pix = page.get_pixmap(clip=pymupdf.Rect(x0, lo, x1, hi), dpi=dpi,
                          colorspace=pymupdf.csGRAY, alpha=False)
    w, h, stride, data = pix.width, pix.height, pix.stride, pix.samples
    if h == 0:
        return guess
    scale = (hi - lo) / h
    best_row, best_key = 0, None
    for r in range(h):
        row = data[r * stride: r * stride + w]
        ink = sum(1 for v in row if v < 160)
        dist = abs(lo + (r + 0.5) * scale - guess)
        key = (ink, dist)
        if best_key is None or key < best_key:
            best_row, best_key = r, key
    return lo + (best_row + 0.5) * scale


def _refine_touching(doc: pymupdf.Document, infos: list[_PageInfo], pieces: list[Piece],
                     column: float | None) -> None:
    """Move every cut between two touching pieces to the emptiest pixel row."""
    by_page: dict[int, list[Piece]] = {}
    for q in pieces:
        by_page.setdefault(q.page, []).append(q)
    for pno, qs in by_page.items():
        qs.sort(key=lambda q: q.y0)
        info = infos[pno]
        x0 = (column - 2) if column is not None else info.left
        for a, b in zip(qs, qs[1:]):
            if b.y0 - a.y1 > 2.0:
                continue                     # already separated by white space
            guess = (a.y1 + b.y0) / 2
            lo = max(a.y0 + 4, guess - 7)
            hi = min(b.y1 - 4, guess + 7)
            cut = _best_cut(doc[pno], x0, info.right, lo, hi, guess)
            a.y1 = cut
            b.y0 = cut


def split_pdf(path: str) -> SplitResult:
    with pymupdf.open(path) as doc:
        return _split_doc(doc)


def _split_doc(doc: pymupdf.Document) -> SplitResult:
    infos: list[_PageInfo] = []
    anchors: list[_Anchor] = []
    for pno, page in enumerate(doc):
        info, page_anchors = _analyse_page(page, pno)
        infos.append(info)
        anchors.extend(page_anchors)

    pages = [{"w": i.w, "h": i.h} for i in infos]
    warnings: list[str] = []

    anchors, column = _filter_markers(anchors)
    anchors.sort(key=lambda a: (a.page, a.y0))

    # Row band of every anchor.  A section header's row also holds
    # "(30 de puncte)"; a marker's row may be taller than its text line.
    rows: list[tuple[float, float]] = []
    prev_bottom: dict[int, float] = {}
    for a in anchors:
        floor = prev_bottom.get(a.page, infos[a.page].top)
        top, bottom = _row_band(a, infos[a.page], floor)
        rows.append((max(top, floor), bottom))
        prev_bottom[a.page] = bottom

    # Where each anchor's region starts.  Content between a section header and
    # its first "1." is either the top of a tall formula on the "1." row (kept
    # with exercise 1) or a stem shared by the whole section ("Se consideră
    # matricele ..." in the pedagogic paper), which goes above every exercise.
    starts: list[tuple[int, float]] = []
    stems: dict[str, list[Piece]] = {}
    section_bands: list[tuple[int, float, float]] = []
    for i, a in enumerate(anchors):
        top, bottom = rows[i]
        if a.kind == "section":
            section_bands.append((a.page, top, bottom))
            starts.append((a.page, top))
            continue
        prev = anchors[i - 1] if i > 0 else None
        if prev is not None and prev.kind == "section":
            gap_start = (prev.page, rows[i - 1][1])
            gap_end = (a.page, top)
            if _has_stem_text(infos, gap_start, gap_end, column):
                stem = _band_pieces(infos, gap_start, gap_end)
                if stem:
                    stems[prev.value] = stem
                starts.append((a.page, top))
            else:
                starts.append(gap_start)
        else:
            starts.append((a.page, top))

    exercises: list[Exercise] = []
    section = ""
    expected_next = 1
    for i, a in enumerate(anchors):
        if a.kind == "section":
            section = a.value
            expected_next = 1
            continue
        if not section:
            warnings.append(f"Exercise {a.value}. found before any SUBIECTUL header")
        num = int(a.value)
        if num != expected_next:
            warnings.append(f"Section {section or '?'}: expected exercise {expected_next}, found {num}")
        expected_next = num + 1

        label = f"{section}.{a.value}" if section else a.value
        if i + 1 < len(anchors):
            end = starts[i + 1]
        else:
            end = (len(infos) - 1, infos[-1].bottom)
        ex = Exercise(label, _band_pieces(infos, starts[i], end),
                      stem=section if section in stems else None)
        if not ex.pieces:
            warnings.append(f"{label}: no content found")
            continue
        exercises.append(ex)

    # Padding: never reach into the neighbouring exercise, a stem or a header.
    all_pieces = [q for e in exercises for q in e.pieces] + [q for s in stems.values() for q in s]
    _refine_touching(doc, infos, all_pieces, column)

    # Limits are computed from the unpadded positions so the order doesn't matter.
    original = {id(q): (q.y0, q.y1) for q in all_pieces}
    for piece in all_pieces:
        info = infos[piece.page]
        y0, y1 = original[id(piece)]
        others = [original[id(q)] for q in all_pieces if q is not piece and q.page == piece.page]
        others += [(t, b) for (p, t, b) in section_bands if p == piece.page]
        lo, hi = info.top, info.bottom
        for (t, b) in others:
            if b <= y0 + 0.5:
                lo = max(lo, (b + y0) / 2)
            elif t >= y1 - 0.5:
                hi = min(hi, (y1 + t) / 2)
        piece.y0 = max(lo, y0 - PAD)
        piece.y1 = min(hi, y1 + PAD)
        piece.x0 = max(0.0, piece.x0 - PAD)
        piece.x1 = min(info.w, piece.x1 + PAD)

    sections = [a for a in anchors if a.kind == "section"]
    if not exercises:
        warnings.append("No exercises detected")
    if not sections:
        warnings.append("No SUBIECTUL headers detected")

    return SplitResult(pages, exercises, stems, needs_check=bool(warnings), warnings=warnings)


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        r = split_pdf(p)
        print(p)
        for s, ps in r.stems.items():
            print("   stem", s, [(x.page, round(x.y0), round(x.y1)) for x in ps])
        for e in r.exercises:
            print("  ", e.label, [(x.page, round(x.y0), round(x.y1)) for x in e.pieces],
                  f"+stem {e.stem}" if e.stem else "")
        for w in r.warnings:
            print("   !", w)
