"""Stand-in: made-up average wages, 3.5 percent more each year."""

from types import SimpleNamespace


def todays_law():
    return SimpleNamespace(
        nawi={year: 3_000.0 * 1.035 ** (year - 1951) for year in range(1951, 2101)}
    )
