"""Puts the small change for a dead parent's child into the module."""

from pathlib import Path

CODE = Path("src/populace_dynamics/from_2024/in_payment.py")
OLD = "    stops = child & recovery_at_home & ~paid_at_home\n"
NEW = """    widowed = table["partner_died_year"].notna()
    widowed_at_home = widowed.groupby(home).transform("any")
    stops = child & recovery_at_home & ~paid_at_home & ~widowed_at_home
"""


def fixed(text):
    assert text.count(OLD) == 1
    return text.replace(OLD, NEW)


if __name__ == "__main__":
    CODE.write_text(fixed(CODE.read_text()))
