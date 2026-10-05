"""Bundled-font resolution and registration.

Earlier versions shipped NotoSans/NotoSerif TTFs in the repo but never used
them, rendering instead with the PyMuPDF base-14 fonts (Helvetica / Times),
which only cover Latin-1. That is why diacritics and display text turned into
tofu/garbage. We register the Noto faces and render everything with them; Noto
Sans/Serif Regular cover Latin (incl. Lithuanian), Cyrillic and Greek.
"""

from __future__ import annotations
import logging
import os
from html import escape as _escape
from pathlib import Path

import fitz

logger = logging.getLogger(__name__)

# Registered (page-scoped) font names we use when calling insert_text.
SANS = "ptsans"
SERIF = "ptserif"

_SANS_FILE = "NotoSans-Regular.ttf"
_SERIF_FILE = "NotoSerif-Regular.ttf"

# Extra faces tried when the primary one lacks a glyph (Devanagari for Hindi).
# os.pathsep-separated so one variable can carry several files.
_FALLBACK_ENV = "NOTO_FONT_PATH"

# Shaped advances are linear in font size, so runs are measured once at a
# reference size in a scratch document and scaled from there.
_SHAPE_REF_SIZE = 40.0
_SHAPE_SCRATCH_W = 2400.0
_SHAPE_SCRATCH_H = 240.0


def _fallback_paths() -> list[Path]:
    out: list[Path] = []
    for spec in os.environ.get(_FALLBACK_ENV, "").split(os.pathsep):
        spec = spec.strip()
        if not spec:
            continue
        path = Path(spec).expanduser()
        if path.is_file():
            out.append(path)
        else:
            logger.warning("%s: not a file: %s", _FALLBACK_ENV, path)
    return out


def _find_font(filename: str) -> Path:
    """Locate a bundled font file.

    Looks next to the repo root (two levels up from this file under src/), then
    the current working directory. Raises if not found so the failure is loud.
    """
    candidates = [
        Path(__file__).resolve().parents[2] / filename,  # repo root (src/pdftranslator/..)
        Path.cwd() / filename,
    ]
    for c in candidates:
        if c.is_file():
            return c
    raise FileNotFoundError(
        f"Bundled font {filename!r} not found. Looked in: "
        + ", ".join(str(c) for c in candidates)
    )


class FontBook:
    """Holds the font files and provides accurate text measurement.

    A single instance is reused across the whole document. ``fitz.Font`` objects
    measure text width precisely for the actual face being drawn, which is what
    the line shrink-to-fit logic relies on.
    """

    def __init__(self) -> None:
        self.sans_path = _find_font(_SANS_FILE)
        self.serif_path = _find_font(_SERIF_FILE)
        self._faces = {
            False: [fitz.Font(fontfile=str(self.sans_path))],
            True: [fitz.Font(fontfile=str(self.serif_path))],
        }
        self._paths = {False: [self.sans_path], True: [self.serif_path]}
        self._names = {False: [SANS], True: [SERIF]}
        for path in _fallback_paths():
            face = fitz.Font(fontfile=str(path))
            name = f"ptfb{len(self._paths[False])}"
            for serif in (False, True):
                self._faces[serif].append(face)
                self._paths[serif].append(path)
                self._names[serif].append(name)
        self._pick: dict[tuple[bool, int], int] = {}
        self._shape_css: dict[str, str] = {}
        dirs: set[Path] = set()
        for i, name in enumerate(self._names[False]):
            if i == 0:
                continue  # the primary faces cover simple scripts; no shaping
            path = self._paths[False][i]
            dirs.add(path.parent)
            self._shape_css[name] = (
                f"@font-face {{font-family: {name}; src: url({path.name});}}"
                f"div {{font-family: {name}; line-height: 1; margin: 0; "
                "padding: 0; white-space: pre;}"
            )
        self.archive = fitz.Archive(*[str(d) for d in sorted(dirs)]) if dirs else None

        # Scratch document used only to measure shaped runs (see shaped_width).
        self._scratch = fitz.open() if self._shape_css else None
        self._shaped: dict[tuple[str, str], float] = {}

    def register(self, page: fitz.Page) -> None:
        """Register every face on a freshly created output page."""
        seen: set[str] = set()
        for serif in (False, True):
            for name, path in zip(self._names[serif], self._paths[serif]):
                if name not in seen:
                    seen.add(name)
                    page.insert_font(fontname=name, fontfile=str(path))


    def needs_shaping(self, name: str) -> bool:
        """True when the face is drawn through the shaping path.

        ``insert_text`` maps each codepoint straight through the font's cmap and
        never runs OpenType GSUB, so क + virama + ष comes out as three full
        glyphs instead of the क्ष conjunct. Only MuPDF's Story engine reaches
        HarfBuzz, so those faces go through ``insert_htmlbox`` instead.
        """
        return name in self._shape_css

    def shape_css(self, name: str) -> str:
        return self._shape_css[name]

    def shaped_width(self, text: str, name: str, fontsize: float) -> float:
        """Advance of ``text`` once the shaper has fused its conjuncts.

        ``text_length`` counts one advance per codepoint, so क्षेत्र measures
        six glyphs wide where the shaper emits three. Advances are exactly
        linear in font size (verified 10-30pt), so one scratch render at a
        reference size is enough and a textbook repeats its vocabulary.
        """
        if self._scratch is None:
            return self._faces[0][0].text_length(text, fontsize=fontsize)
        key = (name, text)
        per_pt = self._shaped.get(key)
        if per_pt is None:
            per_pt = self._render_shaped(text, name) / _SHAPE_REF_SIZE
            self._shaped[key] = per_pt
        return per_pt * fontsize

    def _render_shaped(self, text: str, name: str) -> float:
        """Lay ``text`` out in the scratch document and measure the ink."""
        page = self._scratch.new_page(width=_SHAPE_SCRATCH_W, height=_SHAPE_SCRATCH_H)
        try:
            page.insert_htmlbox(
                fitz.Rect(0, 0, _SHAPE_SCRATCH_W, _SHAPE_SCRATCH_H),
                f'<div style="font-size:{_SHAPE_REF_SIZE}px;white-space:pre">'
                f"{_escape(text)}</div>",
                css=self._shape_css[name],
                archive=self.archive,
            )
            boxes = [
                s["bbox"]
                for b in page.get_text("dict")["blocks"]
                for line in b.get("lines", [])
                for s in line["spans"]
            ]
            if not boxes:
                return 0.0
            # A wrapped run no longer reports its true advance; fall back rather
            # than poison the cache with a truncated width.
            if len({round(b[1], 1) for b in boxes}) > 1:
                return _SHAPE_SCRATCH_W
            return max(b[2] for b in boxes) - min(b[0] for b in boxes)
        finally:
            self._scratch.delete_page(len(self._scratch) - 1)

    def name_for(self, serif: bool) -> str:
        return self._names[serif][0]

    def _face_index(self, codepoint: int, serif: bool) -> int:
        """First face covering ``codepoint``; -1 when none does."""
        key = (serif, codepoint)
        idx = self._pick.get(key)
        if idx is None:
            idx = next(
                (i for i, f in enumerate(self._faces[serif]) if f.has_glyph(codepoint)),
                -1,
            )
            self._pick[key] = idx
        return idx

    def runs(self, text: str, fontsize: float, serif: bool) -> list[tuple[str, str, float]]:
        """Split ``text`` into ``(substring, face name, width)`` runs, switching
        face wherever the current one lacks the glyph. Mixed-script lines need
        this: no single Noto face covers Latin and Devanagari.
        """
        faces, names = self._faces[serif], self._names[serif]
        grouped: list[list] = []  # [face index, chars]
        for ch in text:
            idx = self._face_index(ord(ch), serif)
            if grouped and grouped[-1][0] == idx:
                grouped[-1][1].append(ch)
            else:
                grouped.append([idx, [ch]])
        out = []
        for idx, chars in grouped:
            run = "".join(chars)
            name = names[idx]
            width = (
                self.shaped_width(run, name, fontsize)
                if self.needs_shaping(name)
                else faces[idx].text_length(run, fontsize=fontsize)
            )
            out.append((run, name, width))
        return out

    def measure(self, text: str, fontsize: float, serif: bool) -> float:
        """Width of ``text`` in points at the given size, across fallback faces."""
        if not text:
            return 0.0
        return sum(width for _, _, width in self.runs(text, fontsize, serif))
