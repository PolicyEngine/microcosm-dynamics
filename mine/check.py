"""Hold the new docstring and the description's numbers against the code."""

import ast
from datetime import date
from pathlib import Path

from populace_dynamics.open_population.entrant_histories import (
    NATURALIZED,
    Entrant,
    ask,
    dates_in,
)
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    EarningsProvenance,
    InsuredTest,
)


def code(path):
    tree = ast.parse(Path(path).read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Entrant":
            assert ast.get_docstring(node)
            node.body = node.body[1:]
    return ast.dump(tree)


new = "src/populace_dynamics/open_population/entrant_histories.py"
print(
    "apart from Entrant's docstring the module is the same:",
    code(new) == code("mine/old_module.py"),
)

FULLY, DISABILITY = InsuredTest.FULLY, InsuredTest.DISABILITY
MONTH = date(2022, 6, 1)


def quarters(count):
    return CoverageYear(EarningsProvenance.OBSERVED, qc_count=count)


def entrant(before, in_2020, births=(date(1985, 2, 2),)):
    """Four quarters in each year of ``before`` from 2015 on, 2020 open."""
    pay = {year: quarters(0) for year in range(2015, 2023)}
    pay |= {year: quarters(4) for year in range(2015, 2015 + before)}
    pay[2020] = (
        CoverageYear(EarningsProvenance.UNKNOWN)
        if in_2020 is None
        else quarters(in_2020)
    )
    return Entrant(
        person_id=1,
        weight=1,
        entry_kind="immigrant_cohort",
        entry_year=2015,
        birth_dates=births,
        citizenship=NATURALIZED,
        disability_periods=(),
        blind=None,
        pay=pay,
        months={FULLY: (MONTH,), DISABILITY: (MONTH,)},
    )


# Born in February 1985, 15 quarters are needed in June 2022.
for name, counts in (("3 or 4", (None, 3, 4)), ("0 or 1", (None, 0, 1)), ("2 or 3", (None, 2, 3))):
    print(
        f"12 quarters and {name} in 2020; unknown, fewest, most:",
        [ask(entrant(3, n), FULLY, MONTH, zero_id="zero").state for n in counts],
    )

for name, births in (("no birth date", dates_in(1985)), ("a birth date", (date(1985, 2, 2),))):
    asked = [
        len(ask(entrant(3, 3, births), DISABILITY, MONTH, zero_id=way).outcomes)
        for way in (None, "zero")
    ]
    print(f"questions for one disability month with {name}:", asked, sum(asked))
