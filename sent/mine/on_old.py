"""Runs the tests on the older program in mine/old.

Names that the older program lacks are added empty, so that a test fails for
what the program does and not for a missing name.
"""
import sys
from pathlib import Path

import pytest

OLD = Path(__file__).resolve().parent / "old" / "scripts"
sys.path.insert(0, str(OLD))
from joined_run_invented import book, checks, price, run

for module in (book, checks, price, run):
    assert Path(module.__file__).is_relative_to(OLD), module.__file__
book.family_of = lambda number: number // 10
price.reduction_months = None


class OldReadme:
    @staticmethod
    def pytest_collection_modifyitems(items):
        folder = OLD / "joined_run_invented"
        items[0].module.README = folder / "README.md"


NAMES = """
stops_paying any_earlier settles open_choice starts_again_keeps
divorce_does_not caregiver married_child credits_and_a_child june_1978
after_a_gap outlasts_a_gap everybody_leaves small_child credits_by_year
numbers_of_its_own dollars_of_another refused_on_another without_a_reason
change_of_law over_the_ceiling names_the_departures
""".split()
code = pytest.main(
    ["-q", "-p", "no:cacheprovider", "--tb=line", "-rA", "tests"]
    + ["-k", " or ".join(NAMES)],
    plugins=[OldReadme()],
)
print("pytest exit", int(code))
