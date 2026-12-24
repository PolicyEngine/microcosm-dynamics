"""The proposed changes to runner.py and its test. Usage: fix.py FOLDER"""

import sys
from pathlib import Path

top = Path(sys.argv[1])
runner = top / "src/populace_dynamics/from_2024/runner.py"
tests = top / "tests/from_2024/test_from_2024_runner.py"

EDITS = {
    runner: [
        # 1. An unlinked spouse's own row
        ("""\
- The age and sex of a spouse who isn't linked are assumed. If that spouse
  has a row, it lives on, and a recovery on it ends nothing for the partner.
""", """\
- The age and sex of a spouse who isn't linked are assumed, and the death is
  drawn for the partner alone. If that spouse has a row, it lives on then, and
  a recovery on it ends nothing for the partner. Nor does a death on it: the
  partner stays married, and a dependent's amount goes on.
"""),
        # 2. The first year that pays more, for every new widow(er)
        ("""\
- A widow or widower with a larger own benefit claims the survivor's benefit
  as soon as it would pay more.
""", """\
- A new widow or widower takes the survivor's benefit in the first year, from
  60 on, in which it pays more than they have. By law, waiting for it up to
  full retirement age can pay more a month.
"""),
        # 3. Work while paid
        ("""\
  disability award, marries, divorces, is born, arrives, leaves or moves.
  Earnings stay the same.
""", """\
  disability award, marries, divorces, is born, arrives, leaves or moves.
  Earnings stay the same, and nobody's benefit is worked out again for the
  years in which they go on earning, as the law does.
"""),
        # 4. Paid beside a spouse who isn't
        ("""\
  young for an adult's benefit (c). Adults under 62 who are paid as
  dependents, without a child in care, go on being paid while the worker is
  (c).
""", """\
  young for an adult's benefit (c). Adults under 62 who are paid as
  dependents, without a child in care, go on being paid until the worker dies
  or recovers (c). So does whoever is paid beside a spouse who isn't.
"""),
        # 5. An own amount under 18
        ("""\
- A child's amount ends at 18, for pupils too. An own amount of somebody under
  18 doesn't end (c).
""", """\
- A child's amount ends at 18, for pupils too. An own amount of somebody under
  18 doesn't end then (c).
"""),
        # 6. The two docstrings
        ("""\
calls these steps in each year Y and stops if one of them loses or adds
anybody or changes a weight:
""", """\
calls these steps in each year Y. It stops if one of them adds anybody or
changes a weight, or if one after the deaths loses anybody:
"""),
        ("""\
    the order of rows changes nothing, but one more person moves the luck of
    everybody with a higher number.
""", """\
    the order of rows changes nothing, but one more person moves the luck of
    everybody with a higher number. In an age and sex with disabled workers
    one more person moves the others' chances of death too, whatever the
    number.
"""),
    ],
    tests: [
        ("""\
        "a recovery on it ends nothing",
""", """\
        "a recovery on it ends nothing",
        "Nor does a death on it",
        "takes the survivor's benefit in the first year",
        "worked out again",
        "paid beside a spouse who isn't",
"""),
        ("""\
def test_what_the_run_leaves_out_is_counted_and_printed(capsys):
""", """\
def test_a_death_on_a_separated_husbands_row_reaches_nobody():
    \"\"\"As the printed list says: no link leads from Ines to Ivo.\"\"\"
    done = project(people("Ines", "Ivo"), deaths={2025: [NUMBERS["Ivo"]]})
    rows = [row(table, "Ines") for table in done.tables.values()]
    assert {cells["marital_status"] for cells in rows} == {"married"}
    # 650 x 1.02 x 1.03 x 1.05
    paid = [cells["monthly_dependents"] for cells in rows]
    assert paid == pytest.approx([650, 663, 682.89, 717.0345])


def test_a_disabled_person_moves_the_chances_of_lower_numbers():
    \"\"\"Everybody else of the age and sex has what the table leaves over.\"\"\"
    tables = YearlyTables.invented(
        increase=PERCENT,
        death_probability=dict.fromkeys(EVERY_TABLE, np.full(120, 0.3)),
    )
    rates = load_di_entitlement_rates()
    given = {
        "tables": tables,
        "di_rates": rates,
        "death_step": partial(death_step, tables=tables, rates=rates),
    }
    mary = near_full_age().iloc[:1]
    well = mary.assign(
        monthly_disability=0.0,
        full_benefit=np.nan,
        claim_factor=np.nan,
        claim_state="not_yet",
        worker_type="none",
        di_entitled=False,
    )
    several = pd.concat([well] * 200, ignore_index=True)
    several["person_id"] = several["household_id"] = range(1, 201)
    # She weighs as much as all of them, and her chance is higher.
    last = mary.assign(person_id=201, household_id=201, weight=200.0)
    alone = project(several, **given).tables[2025]
    more = project(pd.concat([several, last]), **given).tables[2025]
    assert (more["person_id"] <= 200).sum() > len(alone)


def test_what_the_run_leaves_out_is_counted_and_printed(capsys):
"""),
    ],
}
for path, edits in EDITS.items():
    text = path.read_text()
    for old, new in edits:
        assert text.count(old) == 1, (path.name, old)
        text = text.replace(old, new)
    path.write_text(text)
print("changed", *(p.name for p in EDITS))
