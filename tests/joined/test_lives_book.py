"""The month of every event, and the book of a run's lives."""

from __future__ import annotations

import pytest

from populace_dynamics.joined.lives_book import drawn_month


# Seed 10; the months were read off the hash by hand.
@pytest.mark.parametrize(
    ("kind", "people", "year", "first_draw", "second_draw"),
    [
        ("death", (1,), 2025, 7, 12),
        ("death", (2,), 2025, 12, 7),
        ("death", (14,), 2026, 10, 1),
        ("partner_death", (16,), 2026, 12, 9),
        ("recovery", (5,), 2026, 9, 2),
        ("birth", (5,), 2025, 3, None),
        ("birth", (5,), 2026, 5, None),
        ("birth", (5,), 2028, 7, None),
        ("wedding", (4, 8), 2026, 8, None),
        ("wedding", (8, 4), 2026, 8, None),
        ("divorce", (1, 2), 2025, 11, None),
        ("divorce", (2, 1), 2025, 11, None),
        ("divorce", (1, 2), 2026, 8, None),
        ("divorce", (2, 1), 2026, 8, None),
    ],
)
def test_the_table_of_months(kind, people, year, first_draw, second_draw):
    before = 12 * year - 1
    assert drawn_month(10, kind, year, *people) == before + first_draw
    if second_draw is not None:
        again = drawn_month(10, kind, year, *people, draw=1)
        assert again == before + second_draw
