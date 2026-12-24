"""Each stop that the interface names, tried through the whole run."""

import random
from dataclasses import replace
from functools import partial

import numpy as np
import pandas as pd

import homes
import trial
from ten import RISE, listed

LUCK = random.Random(3)


def small():
    """Two couples, a carer with a child, a single man, a disabled woman."""
    p = partial(homes.person, LUCK, earnings=0.0, reports_disability=False,
                source_year=2024, weight=2.0)
    paid = dict(worker_type="retired_worker", claim_factor=1.0,
                claim_state="paid")
    rows = [
        p(80, sex="male", marital_status="married", spouse_person_id=2,
          retirement=1000.0, full_benefit=1000.0, **paid),
        p(75, sex="female", marital_status="married", spouse_person_id=1,
          dependents=400.0, family_role="adult"),
        p(40, sex="female", marital_status="widowed", survivors=500.0,
          family_role="carer", care_child_person_id=4),
        p(8, sex="male", survivors=500.0, family_role="child"),
        p(70, sex="male", marital_status="divorced", retirement=900.0,
          full_benefit=900.0, **paid),
        p(50, sex="female", marital_status="divorced", disability=800.0,
          full_benefit=800.0, worker_type="disabled_worker",
          claim_factor=1.0, claim_state="paid", di_entitled=True),
        p(66, sex="female", marital_status="married",
          no_link_reason="separated"),
    ]
    homes_ = (1, 1, 2, 2, 3, 4, 5)
    found = {}
    for n, (row, home) in enumerate(zip(rows, homes_, strict=True), start=1):
        row.update(person_id=n, household_id=home)
        found[n] = row
    return found


def change(n, **cells):
    """A change of one person's cells in a finished table."""
    def changed(t):
        t = t.copy()
        for name, value in cells.items():
            t.loc[t["person_id"] == n, name] = value
        return t
    return changed


#: The first table's and each year's faults: (what, change).
TABLE = [
    ("a missing column", lambda t: t.drop(columns="earnings")),
    ("an unknown column", lambda t: t.assign(claimed=True)),
    ("another type", lambda t: t.astype({"age": "float64"})),
    ("an unknown code", change(5, worker_type="retired")),
    ("a missing code", change(5, marital_status=None)),
    ("a repeated number", lambda t: pd.concat([t, t.iloc[[4]]])),
    ("an age that isn't year less birth year", change(5, age=71)),
    ("an age over 120", None),
    ("a link to oneself", change(1, spouse_person_id=1)),
    ("a one-sided link", change(5, spouse_person_id=1,
                                marital_status="married")),
    ("a link to nobody", change(5, spouse_person_id=99,
                                marital_status="married")),
    ("a link to somebody not married", change(1, marital_status="divorced")),
    ("married, no link, no reason", change(7, no_link_reason=None)),
    ("a reason on a linked person", change(1, no_link_reason="separated")),
    ("a reason on somebody not married",
     change(5, no_link_reason="separated")),
    ("a carer without a child", change(3, care_child_person_id=pd.NA)),
    ("a child in care of somebody else", change(5, care_child_person_id=4)),
    ("a child in another home", change(3, care_child_person_id=5)),
    ("a child who isn't there", change(3, care_child_person_id=99)),
    ("a negative amount", change(5, monthly_dependents=-1.0)),
    ("a missing amount", change(5, monthly_survivors=np.nan)),
    ("a missing weight", change(5, weight=np.nan)),
    ("an endless amount", change(5, monthly_survivors=np.inf)),
    ("di_entitled, no amount", change(5, di_entitled=True)),
    ("an amount, not di_entitled", change(6, di_entitled=False)),
    ("paid with nothing", change(4, claim_state="paid")),
    ("not paid with an amount", change(5, claim_state="not_yet")),
    ("no role with an amount", change(4, family_role="none")),
    ("a role with no amount", change(5, family_role="adult")),
    ("full benefit off by 0.01", change(5, full_benefit=1200.0)),
    ("an outcome without a year", change(5, survivor_outcome="waiting")),
    ("a year without an outcome", change(5, partner_died_year=2024)),
]


def attempt(what, first, wanted="stops", **figures):
    """1 if the run didn't do what was wanted."""
    try:
        done, _ = trial.package(first, **figures)
    except Exception as error:  # noqa: BLE001
        kind, text = type(error).__name__, str(error)
        good = wanted == "stops"
        print(f"  {'ok ' if good else 'NO '}{what}: stopped, "
              f"{kind}: {text[:110]}")
        return not good
    print(f"  {'ok ' if wanted == 'goes on' else 'NO '}{what}: went on")
    return wanted != "goes on"


def spoiled(changed, year, after=None):
    def pays(frame, context, rng, **figures):
        out = trial.pay(frame, context, rng, **figures)
        if context.year == year:
            if after:
                figures["changes"][year] = after(figures["changes"][year])
            return changed(out)
        return out
    return pays


def stops():
    table = homes.table(small(), trial.COLUMNS)
    dead = partial(listed, dead={2026: [1]})
    usual = dict(tables=trial.Figures(RISE), death_step=dead)
    bad = 0
    print("control")
    bad += attempt("nothing wrong", table, "goes on", **usual)
    print("before 2025: figures")
    for what, figures in (
        ("no increase of 2026", trial.Figures({2024: 2.0, 2025: 3.0})),
        ("an increase over 20 percent", trial.Figures({**RISE, 2026: 21.0})),
        ("an increase below 0", trial.Figures({**RISE, 2025: -0.5})),
        ("a chance above 1", trial.Figures(
            RISE, lambda y, a, s: 1.1 if (y, a) == (2027, 3) else 0.0)),
        ("a chance that is no number", trial.Figures(
            RISE, lambda y, a, s: np.nan if (y, a) == (2026, 119) else 0.0)),
    ):
        bad += attempt(what, table, **(usual | {"tables": figures}))
    from populace_dynamics.from_2024.yearly_tables import YearlyTables

    q = dict.fromkeys([(y, s) for y in trial.YEARS for s in trial.SEXES],
                      [0.01] * 120)
    for what, change_ in (
        ("no table for 2027's men", {(2027, "male"): None}),
        ("no chance at 119 in 2026", {(2026, "female"): [0.01] * 119}),
        ("none missing", {}),
    ):
        given = {k: v for k, v in (q | change_).items() if v is not None}
        tables = YearlyTables.invented(increase=RISE, death_probability=given)
        bad += attempt(what, table, "goes on" if not change_ else "stops",
                       tables=tables, death_step=trial.step(tables, trial.RATES))
    print("before 2025: the first table")
    for what, spoil in TABLE:
        spoil = spoil or change(5, age=121, birth_year=1903)
        bad += attempt(what, spoil(table), **usual)
    bad += attempt("disabled, 416(l) age in 2024", change(
        6, age=67, birth_year=1957)(table), **usual)
    bad += attempt("disabled, 416(l) age in 2025", change(
        6, age=66, birth_year=1958)(table), "goes on", **usual)
    print("during a year")

    def adds(frame, context, rng):
        out = dead(frame, context, rng)
        return pd.concat([out, out.iloc[[-1]].assign(person_id=50)],
                         ignore_index=True)

    def weighs(frame, context, rng):
        return dead(frame, context, rng).assign(weight=1.0)

    def twice(frame, context, rng):
        out = dead(frame, context, rng)
        return pd.concat([out, out.iloc[[-1]]], ignore_index=True)

    for what, step in (("deaths add somebody", adds),
                       ("deaths change a weight", weighs),
                       ("deaths repeat somebody", twice)):
        bad += attempt(what, table, **(usual | {"death_step": step}))
    for what, marks in (
        ("no mark of a death", lambda b, s, y: s),
        ("a mark on a living man's wife", lambda b, s, y: s.assign(
            partner_died_year=s["partner_died_year"].mask(
                s["person_id"].isin([1, 2]), y))),
        ("a mark on somebody unlinked", lambda b, s, y: trial.mark_deaths(
            b, s, y).pipe(change(7, partner_died_year=y))),
        ("the marks lose somebody", lambda b, s, y: trial.mark_deaths(
            b, s, y).iloc[1:]),
        ("the marks change a weight", lambda b, s, y: trial.mark_deaths(
            b, s, y).assign(weight=9.0)),
    ):
        bad += attempt(what, table, mark_deaths=marks, **usual)
    for what, spoil in (("pay loses somebody", lambda t: t.iloc[1:]),
                        ("pay adds somebody", lambda t: pd.concat(
                            [t, t.iloc[[2]].assign(person_id=50)])),
                        ("pay changes a weight", change(5, weight=3.0)),
                        ("pay swaps two numbers", lambda t: t.assign(
                            person_id=t["person_id"].replace({5: 6, 6: 5})))):
        bad += attempt(what, table, pay=spoiled(spoil, 2026), **usual)
    print("at a year's end, 2026 (the husband of person 2 is dead)")
    for what, spoil in TABLE:
        if what in ("a link to oneself", "a reason on a linked person",
                    "a link to somebody not married", "a one-sided link"):
            spoil = {  # nobody is linked any more: start from person 5
                "a link to oneself": change(
                    5, spouse_person_id=5, marital_status="married"),
                "a reason on a linked person": change(
                    7, spouse_person_id=5),
                "a link to somebody not married": change(
                    7, spouse_person_id=5, no_link_reason=None),
                "a one-sided link": change(
                    7, spouse_person_id=5, no_link_reason=None),
            }[what]
        spoil = spoil or change(5, age=121, birth_year=1905)
        bad += attempt(what, table, pay=spoiled(spoil, 2026), **usual)
    print("a partner's record that differs (the check alone)")
    done, _ = trial.package(table, **usual)
    from populace_dynamics.from_2024.columns import check_table

    good = done.tables[2025]
    check_table(good)
    for name in ("birth_year", "worker_type", "full_benefit", "claim_factor",
                 "first_paid_year", "claim_state"):
        cell = {"birth_year": 1, "worker_type": "none", "full_benefit": 1.0,
                "claim_factor": 0.5, "first_paid_year": 2000,
                "claim_state": "never"}[name]
        try:
            check_table(change(2, **{f"partner_{name}": cell})(good))
        except ValueError as error:
            print("  ok", name, "|", str(error)[:80])
        else:
            print("  NO", name)
            bad += 1
    print("after the last year: the identity")
    same = lambda t: t  # noqa: E731
    dollar = change(5, monthly_retirement=1000.0, full_benefit=1000.0)
    one = pd.DataFrame({"person_id": [5], "year": [2026],
                        "kind": ["survivors"], "reason": ["widowed"],
                        "before": [0.0], "after": [0.0]})
    for what, spoil, after in (
        ("an amount off, not listed", dollar, None),
        ("listed, not changed", same, lambda c: pd.concat([c, one])),
        ("listed twice", same, lambda c: pd.concat([c, c])),
        ("nothing listed", same, lambda c: c.iloc[:0]),
        ("one of two not listed", same, lambda c: c.iloc[1:]),
        ("an unknown reason", same, lambda c: c.assign(reason="other")),
        ("another year", same, lambda c: c.assign(year=2025)),
        ("another amount before", same,
         lambda c: c.assign(before=c["before"] + 0.01)),
        ("another amount after", same,
         lambda c: c.assign(after=c["after"] + 0.01)),
        ("the late husband's full benefit",
         change(2, partner_full_benefit=1000.0), None),
    ):
        bad += attempt(what, table, pay=spoiled(spoil, 2026, after), **usual)
    print("constant columns, no stop asked for")
    for what, cells in (("sex", {"sex": "female"}),
                        ("home", {"household_id": 77}),
                        ("earnings", {"earnings": 5.0}),
                        ("source_year", {"source_year": 1999}),
                        ("birth_year and age", {"birth_year": 1950,
                                                "age": 76}),
                        ("reports_disability", {"reports_disability": True})):
        attempt(what, table, "goes on",
                pay=spoiled(change(5, **cells), 2026), **usual)
    print(f"stops: {bad} not as wanted")
    return bad
