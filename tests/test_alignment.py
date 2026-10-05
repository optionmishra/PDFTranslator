"""Alignment detection, including inside multi-column boxes.

Run: .venv/bin/python -m unittest discover tests
"""

import unittest

from pdftranslator.models import Line
from pdftranslator.scanner import DocumentScanner

# Text column measured on the source pages this is modelled on.
TEXT_LEFT, TEXT_RIGHT = 76.0, 585.0


def line(*, left: float, right: float, baseline: float, size: float = 12.0) -> Line:
    return Line(
        spans=[],
        text="x",
        bbox=(left, baseline - size, right, baseline),
        baseline_y=baseline,
        left_x=left,
        right_x=right,
        size=size,
        serif=False,
        bold=False,
        color=0,
        align="left",
    )


def align_all(lines: list[Line]) -> list[str]:
    return [DocumentScanner._alignment(ln, TEXT_LEFT, TEXT_RIGHT, lines) for ln in lines]


class AlignmentTest(unittest.TestCase):
    def test_right_column_line_ending_at_the_margin_is_left_aligned(self) -> None:
        # Two bullet columns. The second column reaches further right than the
        # first, so its longest entry ends 6pt from the page margin and looks
        # right-aligned to a margin-only heuristic.
        lines = [
            line(left=76.0, right=145.0, baseline=229.0),
            line(left=76.0, right=242.0, baseline=247.0),
            line(left=362.0, right=486.0, baseline=229.0),
            line(left=362.0, right=579.0, baseline=247.0),
            line(left=362.0, right=495.0, baseline=265.0),
        ]
        self.assertEqual(align_all(lines), ["left"] * 5)

    def test_page_numbers_sharing_both_edges_stay_right_aligned(self) -> None:
        # Contents page: each entry repeats the same left *and* right edge, so
        # the ragged-right test must not claim it.
        lines = [
            line(left=257.0, right=416.0, baseline=158.0),
            line(left=556.0, right=594.0, baseline=158.0),
            line(left=257.0, right=416.0, baseline=192.0),
            line(left=556.0, right=594.0, baseline=192.0),
        ]
        self.assertEqual(align_all(lines), ["center", "right", "center", "right"])

    def test_line_far_below_does_not_rescue_the_right_verdict(self) -> None:
        # An answer rule 300pt down ends at the same margin. Counting its edge
        # would leave the bullet line looking right-aligned; scoping evidence to
        # nearby baselines is what makes the bullet line "left".
        lines = [
            line(left=362.0, right=486.0, baseline=229.0),
            line(left=362.0, right=579.0, baseline=247.0),
            line(left=465.0, right=585.0, baseline=581.0),
        ]
        self.assertEqual(align_all(lines), ["left", "left", "right"])


if __name__ == "__main__":
    unittest.main()