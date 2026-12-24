"""The worked example, typed from the page of interfaces, against a run.

One cell is another than there: Dora's survivors' amount of 2025, 324.94 and not
138.06, because beside a disability benefit the cut for age is on the rest alone.

Each entry: the person, then by year the four amounts that aren't 0, the role
and the outcome. Whoever isn't named in a year has no row.
"""
import sys
from functools import partial

import pandas as pd

sys.path.insert(0, "tests/from_2024")
from from_2024_figures import InventedTables, listed_deaths, recovery_rates, todays_law

from populace_dynamics.from_2024.families import DEATHS, NUMBERS, worked_example
from populace_dynamics.from_2024.in_payment import pay
from populace_dynamics.from_2024.runner import run
from populace_dynamics.from_2024.widowing import mark_deaths, marriage_step, new_widow

UNPAID = ({}, "none", None)


def kept(kind, *amounts, role="adult", outcome=None):
    return [({kind: a}, role if kind in ("surv", "dep") else "none", outcome) for a in amounts]


def surv(amount, outcome="started", role="adult"):
    return {"surv": amount}, role, outcome


CELLS = {
    # name: born, factor, [2024, 2025, 2026, 2027]
    "Ada": (1951, None, kept("dep", 700)),
    "Bert": (1949, 0.8, kept("ret", 1600)),
    "Carl": (1959, 1, [({"dis": 1500}, "none", None), ({"dis": 1530}, "none", None), ({"ret": 1575.90}, "none", None)]),
    "Cora": (1962, None, [UNPAID] * 3 + [surv(1519.96)]),
    "Dora": (1963, 1, [({"dis": 900}, "none", None), ({"dis": 918, "surv": 324.94}, "adult", "started"), surv(1087.75), surv(1142.13)]),
    "Dirk": (1950, 1, kept("ret", 1300)),
    "Finn": (2012, None, kept("dep", 400, 408, role="child") + [UNPAID] * 2),
    "Frank": (1975, 1, kept("dis", 1600, 1632) + [UNPAID] * 2),
    "Fay": (1977, None, kept("dep", 400, 408, role="carer") + [UNPAID] * 2),
    "Gail": (1980, None, kept("surv", 900, 918, 945.54, 992.82, role="carer")),
    "Gwen": (2016, None, kept("surv", 900, role="child")),
    "Gus": (2014, None, kept("surv", 900, 918, 945.54, 992.82, role="child")),
    "Gabe": (2007, None, kept("surv", 900, role="child") + [UNPAID] * 3),
    "Hugo": (1934, 1, kept("ret", 2000, 2040)),
    "Hilda": (1958, None, [UNPAID] * 2 + [surv(2101.20), surv(2206.26)]),
    "Ines": (1948, None, kept("dep", 650, 663) + [surv(682.89, "no_link"), surv(717.03, "no_link")]),
    "Ivo": (1946, 1, kept("ret", 1500, 1530, 1575.90, 1654.695)),
    "Jo": (1945, 0.9, [({"ret": r, "surv": s}, "adult", None) for r, s in ((900, 400), (918, 408), (945.54, 420.24), (992.82, 441.25))]),
    "Edna": (1962, 0.7, [({"ret": 1100}, "none", None), ({"ret": 1122}, "none", "own_is_larger"), ({"ret": 1155.66, "surv": 43.30}, "adult", "started"), ({"ret": 1213.44, "surv": 45.46}, "adult", "started")]),
    "Edgar": (1950, 1, kept("ret", 1300)),
    "Lena": (1969, None, kept("surv", 800, 816, 840.48, 882.50)),
    "Leo": (2010, None, [UNPAID] * 4),
    "Wilma": (1966, None, [UNPAID, ({}, "none", "waiting"), surv(1126.77), surv(1183.11)]),
    "Walt": (1950, 1, kept("ret", 1500)),
}
REASONS = {
    (2025, "Dora", "survivors"): "widowed", (2026, "Dora", "survivors"): "own_ended", (2026, "Dora", "disability"): "recovered",
    (2025, "Gabe", "survivors"): "reached_18", (2026, "Carl", "retirement"): "converted", (2026, "Carl", "disability"): "converted",
    (2027, "Cora", "survivors"): "widowed", (2026, "Finn", "dependents"): "worker_not_paid", (2026, "Fay", "dependents"): "worker_not_paid",
    (2026, "Frank", "disability"): "recovered", (2026, "Hilda", "survivors"): "widowed", (2026, "Ines", "survivors"): "kept",
    (2026, "Ines", "dependents"): "worker_died", (2026, "Edna", "survivors"): "widowed", (2026, "Wilma", "survivors"): "widowed",
}
SPOUSE = {"Ada": "Bert", "Carl": "Cora", "Dora": "Dirk", "Frank": "Fay", "Hugo": "Hilda", "Edna": "Edgar", "Wilma": "Walt"}
DIED = {"Ada": 2025, "Bert": 2025, "Dirk": 2025, "Gwen": 2025, "Edgar": 2025, "Walt": 2025, "Hugo": 2026, "Carl": 2027}
STATUS = dict.fromkeys("Finn Gwen Gus Gabe Leo".split(), "never_married") | dict.fromkeys("Gail Jo Lena".split(), "widowed")
RAISE = {2024: 1, 2025: 1.02, 2026: 1.02 * 1.03, 2027: 1.02 * 1.03 * 1.05}
COLUMN = {"ret": "monthly_retirement", "dis": "monthly_disability", "surv": "monthly_survivors", "dep": "monthly_dependents"}

done = run(
    worked_example(),
    tables=InventedTables({2024: 2, 2025: 3, 2026: 5}, lambda *cell: float(cell == (2026, 79, "male"))),
    death_step=partial(listed_deaths, deaths=DEATHS), mark_deaths=mark_deaths, marriage_step=marriage_step, pay=pay, new_widow=new_widow,
    params=todays_law(), di_rates=recovery_rates(women=[62], men=[50]), seed=0,
)
looked, wrong = 0, []


def look(what, got, want, within=0.0):
    global looked
    looked += 1
    missing = got is None or pd.isna(got)
    good = missing if want is None else not missing and (abs(got - want) <= within if within else got == want)
    if not good:
        wrong.append(f"{what}: {got}, not {want}")


couples = SPOUSE | {b: a for a, b in SPOUSE.items()}
care = {("Fay", 2024): "Finn", ("Fay", 2025): "Finn", ("Gail", 2024): "Gwen"} | {("Gail", y): "Gus" for y in (2025, 2026, 2027)}
rows = {y: t.set_index("person_id") for y, t in done.tables.items()}
expected_people = {y: {n for n, (_, _, years) in CELLS.items() if len(years) > y - 2024} for y in rows}
for year, table in rows.items():
    look(f"{year}: who has a row", sorted(table.index) == sorted(NUMBERS[n] for n in expected_people[year]), True)
for name, (born, factor, years) in CELLS.items():
    for year, (paid, role, outcome) in enumerate(years, start=2024):
        row, at = rows[year].loc[NUMBERS[name]], f"{year} {name}"
        for short, column in COLUMN.items():
            look(f"{at} {column}", row[column], float(paid.get(short, 0)), 0.0051)
        look(f"{at} role", row["family_role"], role)
        look(f"{at} outcome", row["survivor_outcome"], outcome)
        look(f"{at} age", row["age"], year - born)
        look(f"{at} born", row["birth_year"], born)
        own = paid.get("ret", 0) + paid.get("dis", 0)
        look(f"{at} factor", row["claim_factor"], factor if own else None, 1e-12)
        look(f"{at} full benefit", row["full_benefit"], own / factor if own else None, 0.0151)
        look(f"{at} worker", row["worker_type"], "disabled_worker" if paid.get("dis") else "retired_worker" if own else "none")
        look(f"{at} state", row["claim_state"], "paid" if own else "never" if year == 2024 and 2024 - born >= 70 else ("never" if 2024 - born >= 70 else "not_yet"))
        child = care.get((name, year))
        look(f"{at} care", row["care_child_person_id"], NUMBERS[child] if child else None)
        spouse, lost = couples.get(name), None
        if spouse and DIED.get(spouse, 9999) <= year:
            lost, spouse = spouse, None
        alone = {"Ines", "Ivo"}
        gone = name == "Ines" and year >= 2026
        look(f"{at} spouse", row["spouse_person_id"], NUMBERS[spouse] if spouse else None)
        look(f"{at} late spouse", row["late_spouse_person_id"], NUMBERS[lost] if lost else None)
        look(f"{at} partner's death", row["partner_died_year"], DIED[lost] if lost else 2026 if gone else None)
        look(f"{at} status", row["marital_status"], STATUS.get(name, "widowed" if lost or gone else "married"))
        look(f"{at} no link", row["no_link_reason"], "separated" if name in alone and not gone else None)
        if lost:
            b, f, paid_then = CELLS[lost]
            last = paid_then[0][0]
            full = (last.get("ret", 0) + last.get("dis", 0)) / f * RAISE[year]
            look(f"{at} late spouse's record", row["partner_full_benefit"], full, 0.0051)
            look(f"{at} late spouse's factor", row["partner_claim_factor"], f, 1e-12)
            look(f"{at} late spouse's birth", row["partner_birth_year"], b)
got = {(y, {v: k for k, v in NUMBERS.items()}[r.person_id], r.kind): r.reason for y, t in done.changes.items() for r in t.itertuples()}
look("the list of changes", got == REASONS, True)
print("\n".join(wrong) or "no cell differs")
print("CELLS:", len(CELLS), "people,", looked, "comparisons,", len(wrong), "differ")
sys.exit(bool(wrong))
