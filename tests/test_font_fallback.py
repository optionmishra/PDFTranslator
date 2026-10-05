"""Fallback-face selection, and the shaping path for scripts the bundled Noto
faces do not cover.

Run: .venv/bin/python -m unittest discover tests
"""

import os
import unittest
from pathlib import Path

import pymupdf as fitz

from pdftranslator.fonts import FontBook
from pdftranslator.render import PdfRenderer, _LineOp

DEVA = Path("/usr/share/fonts/noto/NotoSansDevanagari-Regular.ttf")


def ink_width(page: fitz.Page) -> float:
    """Width of everything drawn on the page, whatever font it ended up under."""
    boxes = [
        s["bbox"]
        for b in page.get_text("dict")["blocks"]
        for line in b.get("lines", [])
        for s in line["spans"]
    ]
    return max(b[2] for b in boxes) - min(b[0] for b in boxes)


def line_op(text: str, *, size: float = 12.0, serif: bool = False) -> _LineOp:
    return _LineOp(
        text=text,
        point=fitz.Point(40, 60),
        fontsize=size,
        serif=serif,
        color=(0.0, 0.0, 0.0),
        mask=fitz.Rect(0, 0, 1, 1),
        bg=(1.0, 1.0, 1.0),
    )


@unittest.skipUnless(DEVA.is_file(), "Noto Sans Devanagari not installed")
class FallbackFontTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["NOTO_FONT_PATH"] = str(DEVA)
        self.book = FontBook()

    def test_mixed_script_uses_two_faces(self) -> None:
        runs = self.book.runs("गणित Chapter 1", 12.0, False)
        names = {name for _, name, _ in runs}
        self.assertEqual(len(names), 2, f"expected primary + fallback, got {sorted(names)}")
        self.assertEqual("".join(run for run, _, _ in runs), "गणित Chapter 1")

    def test_covered_text_stays_on_the_primary_face(self) -> None:
        runs = self.book.runs("Chapter 1", 12.0, False)
        self.assertEqual([name for _, name, _ in runs], [self.book.name_for(False)])

    def test_latin_runs_stay_searchable(self) -> None:
        text = "Chapter 1 — 42%"
        doc = fitz.open()
        page = doc.new_page(width=595, height=120)
        self.book.register(page)
        PdfRenderer(self.book)._draw(page, line_op(text))
        self.assertEqual(page.get_text().strip(), text)

    def test_devanagari_conjuncts_are_shaped_narrower_than_unshaped(self) -> None:
        # क्षेत्र is six codepoints but three glyphs once क्ष is fused. If GSUB
        # never ran, both pages would measure identically.
        word = "क्षेत्र"

        doc = fitz.open()
        shaped = doc.new_page(width=595, height=120)
        self.book.register(shaped)
        PdfRenderer(self.book)._draw(shaped, line_op(word))
        shaped_width = ink_width(shaped)

        doc2 = fitz.open()
        plain = doc2.new_page(width=595, height=120)
        self.book.register(plain)
        runs = self.book.runs(word, 12.0, False)
        plain.insert_text(
            fitz.Point(40, 60), word, fontname=runs[0][1], fontsize=12.0, color=(0, 0, 0)
        )
        plain_width = ink_width(plain)

        self.assertLess(
            shaped_width,
            plain_width,
            f"conjuncts not fused: shaped {shaped_width:.2f} vs unshaped {plain_width:.2f}",
        )

    def test_fallback_face_is_flagged_for_shaping(self) -> None:
        self.assertFalse(self.book.needs_shaping(self.book.name_for(False)))
        self.assertTrue(self.book.needs_shaping(self.book._names[False][1]))

    def test_measure_reports_the_shaped_advance_not_the_codepoint_sum(self) -> None:
        word = "क्षेत्र"
        shaped = self.book.measure(word, 12.0, False)
        unshaped = self.book._faces[False][1].text_length(word, fontsize=12.0)
        self.assertGreater(shaped, 0.0)
        self.assertLess(shaped, unshaped)

    def test_shaped_advance_scales_linearly_with_size(self) -> None:
        word = "संख्याएँ"
        small = self.book.measure(word, 10.0, False)
        large = self.book.measure(word, 20.0, False)
        self.assertAlmostEqual(large / small, 2.0, places=2)


if __name__ == "__main__":
    unittest.main()
