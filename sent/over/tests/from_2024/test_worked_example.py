"""The worked example through the real steps, from 2024 to 2027.

It needs ``in_payment`` and ``widowing``. Until both modules exist there is
nothing to run; once they do, nothing here can be skipped.
"""

from __future__ import annotations

from functools import partial
from importlib import import_module
from importlib.util import find_spec

import pandas as pd
import pytest
from stand_ins import (
    InventedTables,
    listed_deaths,
    recovery_rates,
    todays_law,
)

from populace_dynamics.from_2024.families import (
    DEATHS,
    NUMBERS,
    worked_example,
)
from populace_dynamics.from_2024.runner import Projection, run

PACKAGE = "populace_dynamics.from_2024"
MISSING = [
    name
    for name in ("in_payment", "widowing")
    if find_spec(f"{PACKAGE}.{name}") is None
]
pytestmark = pytest.mark.skipif(
    bool(MISSING), reason=f"not written yet: {', '.join(MISSING)}"
)

# Monthly retirement, disability, survivors and dependents, then the role and
# what became of a survivor's benefit. With increases of 2, 3 and 5 percent,
# 1,000 becomes 1,020, 1,050.60 and 1,103.13. The survivors' benefits, for
# widows whose cut runs over the 84 months before 67, 42 U.S.C. 402(q)(1):
#   Dora 2025, 62: 1,326 x (1 - 0.285 x 60/84) = 1,056.06, less her 918.
#   Cora 2027, 65: 1,654.695 x (1 - 0.285 x 24/84) = 1,519.96.
#   Edna 2025, 63: 1,326 x (1 - 0.285 x 48/84) = 1,110.05, below her 1,122;
#        2026, 64: 1,365.78 x (1 - 0.285 x 36/84) = 1,198.96, less 1,155.66.
#   Wilma 2026, 60: 1,575.90 x 0.715 = 1,126.77. Hilda is past full age.
AMOUNTS = """
2024 Ada       0       0       0     700    adult -
2024 Bert   1600       0       0       0    none  -
2024 Carl      0    1500       0       0    none  -
2024 Cora      0       0       0       0    none  -
2024 Dora      0     900       0       0    none  -
2024 Dirk   1300       0       0       0    none  -
2024 Finn      0       0       0     400    child -
2024 Frank     0    1600       0       0    none  -
2024 Fay       0       0       0     400    carer -
2024 Gail      0       0     900       0    carer -
2024 Gwen      0       0     900       0    child -
2024 Gus       0       0     900       0    child -
2024 Gabe      0       0     900       0    child -
2024 Hugo   2000       0       0       0    none  -
2024 Hilda     0       0       0       0    none  -
2024 Ines      0       0       0     650    adult -
2024 Ivo    1500       0       0       0    none  -
2024 Jo      900       0     400       0    adult -
2024 Edna   1100       0       0       0    none  -
2024 Edgar  1300       0       0       0    none  -
2024 Lena      0       0     800       0    adult -
2024 Leo       0       0       0       0    none  -
2024 Wilma     0       0       0       0    none  -
2024 Walt   1500       0       0       0    none  -
2025 Carl      0    1530       0       0    none  -
2025 Cora      0       0       0       0    none  -
2025 Dora      0     918     138.06    0    adult started
2025 Finn      0       0       0     408    child -
2025 Frank     0    1632       0       0    none  -
2025 Fay       0       0       0     408    carer -
2025 Gail      0       0     918       0    carer -
2025 Gus       0       0     918       0    child -
2025 Gabe      0       0       0       0    none  -
2025 Hugo   2040       0       0       0    none  -
2025 Hilda     0       0       0       0    none  -
2025 Ines      0       0       0     663    adult -
2025 Ivo    1530       0       0       0    none  -
2025 Jo      918       0     408       0    adult -
2025 Edna   1122       0       0       0    none  own_is_larger
2025 Lena      0       0     816       0    adult -
2025 Leo       0       0       0       0    none  -
2025 Wilma     0       0       0       0    none  waiting
2026 Carl   1575.90    0       0       0    none  -
2026 Cora      0       0       0       0    none  -
2026 Dora      0       0    1087.75    0    adult started
2026 Finn      0       0       0       0    none  -
2026 Frank     0       0       0       0    none  -
2026 Fay       0       0       0       0    none  -
2026 Gail      0       0     945.54    0    carer -
2026 Gus       0       0     945.54    0    child -
2026 Gabe      0       0       0       0    none  -
2026 Hilda     0       0    2101.20    0    adult started
2026 Ines      0       0     682.89    0    adult no_link
2026 Ivo    1575.90    0       0       0    none  -
2026 Jo      945.54    0     420.24    0    adult -
2026 Edna   1155.66    0      43.30    0    adult started
2026 Lena      0       0     840.48    0    adult -
2026 Leo       0       0       0       0    none  -
2026 Wilma     0       0    1126.77    0    adult started
2027 Cora      0       0    1519.96    0    adult started
2027 Dora      0       0    1142.13    0    adult started
2027 Finn      0       0       0       0    none  -
2027 Frank     0       0       0       0    none  -
2027 Fay       0       0       0       0    none  -
2027 Gail      0       0     992.82    0    carer -
2027 Gus       0       0     992.82    0    child -
2027 Gabe      0       0       0       0    none  -
2027 Hilda     0       0    2206.26    0    adult started
2027 Ines      0       0     717.03    0    adult no_link
2027 Ivo    1654.695   0       0       0    none  -
2027 Jo      992.82    0     441.25    0    adult -
2027 Edna   1213.44    0      45.46    0    adult started
2027 Lena      0       0     882.50    0    adult -
2027 Leo       0       0       0       0    none  -
2027 Wilma     0       0    1183.11    0    adult started
"""
# Last year's amount, raised, and the new one.
CHANGES = """
2025 Dora  survivors  widowed            0      138.06
2025 Gabe  survivors  reached_18       918        0
2026 Carl  retirement converted          0     1575.90
2026 Carl  disability converted       1575.90     0
2026 Dora  disability recovered        945.54     0
2026 Dora  survivors  own_ended        142.21  1087.75
2026 Finn  dependents worker_not_paid  420.24     0
2026 Frank disability recovered       1680.96     0
2026 Fay   dependents worker_not_paid  420.24     0
2026 Hilda survivors  widowed            0     2101.20
2026 Ines  survivors  kept               0      682.89
2026 Ines  dependents worker_died      682.89     0
2026 Edna  survivors  widowed            0       43.30
2026 Wilma survivors  widowed            0     1126.77
2027 Cora  survivors  widowed            0     1519.96
"""
# The figures above are rounded to cents.
CENT = 0.00501


def iness_husband(year: int, age: int, sex: str) -> float:
    return float((year, age, sex) == (2026, 79, "male"))


def project(first: pd.DataFrame, seed: int = 0) -> Projection:
    in_payment = import_module(f"{PACKAGE}.in_payment")
    widowing = import_module(f"{PACKAGE}.widowing")
    return run(
        first,
        tables=InventedTables({2024: 2, 2025: 3, 2026: 5}, iness_husband),
        death_step=partial(listed_deaths, deaths=DEATHS),
        mark_deaths=widowing.mark_deaths,
        marriage_step=widowing.marriage_step,
        pay=in_payment.pay,
        new_widow=widowing.new_widow,
        params=todays_law(),
        di_rates=recovery_rates(women=[62], men=[50]),
        seed=seed,
    )


@pytest.fixture(scope="module")
def done() -> Projection:
    return project(worked_example())


def lines(text: str) -> list[list[str]]:
    return [line.split() for line in text.strip().splitlines()]


def test_everybodys_amounts_roles_and_outcomes(done):
    rows = pd.concat(done.tables.values()).set_index(["year", "person_id"])
    expected = lines(AMOUNTS)
    assert len(rows) == len(expected)
    for year, name, *amounts, role, outcome in expected:
        row = rows.loc[int(year), NUMBERS[name]]
        paid = [
            row[f"monthly_{kind}"]
            for kind in ("retirement", "disability", "survivors", "dependents")
        ]
        want = pytest.approx([float(a) for a in amounts], abs=CENT)
        assert paid == want, (year, name)
        assert row["family_role"] == role, (year, name)
        got = row["survivor_outcome"]
        assert ("-" if pd.isna(got) else got) == outcome, (year, name)


def test_the_list_of_changes(done):
    names = {number: name for name, number in NUMBERS.items()}
    got = {
        (str(row.year), names[row.person_id], row.kind, row.reason): (
            row.before,
            row.after,
        )
        for year in done.changes.values()
        for row in year.itertuples()
    }
    expected = {
        tuple(key): pytest.approx([float(a) for a in amounts], abs=CENT)
        for *key, before, after in lines(CHANGES)
        for amounts in [(before, after)]
    }
    assert got.keys() == expected.keys()
    for key, amounts in expected.items():
        assert list(got[key]) == amounts, key


def test_who_is_widowed_and_whose_record_stays(done):
    last = done.tables[2027].set_index("person_id")
    late = last["late_spouse_person_id"].dropna()
    couples = [
        ("Cora", "Carl", 2027, 1654.695, "retired_worker"),
        ("Dora", "Dirk", 2025, 1434.069, "retired_worker"),
        ("Hilda", "Hugo", 2026, 2206.26, "retired_worker"),
        ("Edna", "Edgar", 2025, 1434.069, "retired_worker"),
        ("Wilma", "Walt", 2025, 1654.695, "retired_worker"),
    ]
    assert late.to_dict() == {
        NUMBERS[widow]: NUMBERS[dead] for widow, dead, *_ in couples
    }
    for widow, _, year, full, worker_type in couples:
        row = last.loc[NUMBERS[widow]]
        assert row["marital_status"] == "widowed"
        assert row["partner_died_year"] == year
        assert row["partner_full_benefit"] == pytest.approx(full)
        assert row["partner_worker_type"] == worker_type
    ines, ivo = last.loc[NUMBERS["Ines"]], last.loc[NUMBERS["Ivo"]]
    assert [ines["marital_status"], ivo["marital_status"]] == [
        "widowed",
        "married",
    ]
    assert ines["partner_died_year"] == 2026
    assert pd.isna(ines["no_link_reason"])


def test_own_records(done):
    rows = pd.concat(done.tables.values()).set_index(["person_id", "year"])
    for name, year, worker_type, state in (
        ("Carl", 2025, "disabled_worker", "paid"),
        ("Carl", 2026, "retired_worker", "paid"),
        ("Dora", 2025, "disabled_worker", "paid"),
        ("Dora", 2026, "none", "not_yet"),
        ("Frank", 2027, "none", "not_yet"),
        ("Hilda", 2027, "none", "not_yet"),
        ("Ines", 2027, "none", "never"),
    ):
        row = rows.loc[(NUMBERS[name], year)]
        assert row["worker_type"] == worker_type, (name, year)
        assert row["claim_state"] == state, (name, year)
    child = "care_child_person_id"
    assert rows.loc[(NUMBERS["Gail"], 2024), child] == NUMBERS["Gwen"]
    for year in (2025, 2026, 2027):
        assert rows.loc[(NUMBERS["Gail"], year), child] == NUMBERS["Gus"]
    assert pd.isna(rows.loc[(NUMBERS["Fay"], 2026), child])


def test_another_order_of_rows_and_another_seed_change_nothing(done):
    turned = worked_example().sample(frac=1, random_state=3)
    again = project(turned, seed=9)
    for year, table in done.tables.items():
        pd.testing.assert_frame_equal(again.tables[year], table)
