"""Cases worked out by hand; each line says ok or WRONG."""
from dataclasses import replace
from datetime import date
from fractions import Fraction as F

import numpy as np
import pandas as pd
from tests import test_track_b_ret_years as t
from tests.baselines import test_labelled_run as u

y, B, YM = t.y, t.BenefitType, t.YearMonth


def say(name, good):
    print("ok" if good else "WRONG", name, flush=True)


def why(call):
    try:
        call()
    except Exception as error:
        return getattr(error, "reason", type(error).__name__)
    return None


def wen(birth, first, amount=1000):
    return t.Member("wen", birth, (t.Benefit(B.SPOUSE, first, amount),))


# Births at the ends of months: the first whole month at 62, and the amount.
t.RETIREMENT_AGE.setdefault(1959, 802)
for birth, first, before, amount in (
    (date(1960, 2, 29), (2022, 3), (2022, 2), F("654.1")),
    (date(1959, 12, 31), (2022, 1), (2021, 12), F("662.5")),
    (date(1960, 3, 2), (2022, 3), (2022, 2), F(650)),
):
    got = t.run([t.STEADY, wen(birth, first)], [2022])
    say(f"{birth} from {first}", t.rate(got, "wen", *first) == amount)
    early = why(lambda b=birth, m=before: t.run([t.STEADY, wen(b, m)], [m[0]]))
    say(f"{birth} not from {before}", early == "claim_not_possible")

# Rae and Will: the order of people, two calls in a row, changed inputs.
people = [t.RAE, t.WILL]


def turned(record):
    return replace(record, beneficiaries=tuple(reversed(record.beneficiaries)))


years = range(2021, 2026)
plain = t.run(people, years)
say("the order of people", t.run(people, years, edit=turned) == plain)
say("two calls in a row", t.run(people, years) == plain)
say("nobody paid whole", not plain[-1].state.people["rae"].paid_whole)
say("Will's last month", plain[-1].state.people["will"].last_benefit == YM(2025, 12))
say("Rae's last month", plain[-1].state.people["rae"].last_benefit == YM(2023, 8))
joining = {"ann": y.Joining(date(1960, 1, 20), t.GraceYearState())}
ann = t.Member("ann", date(1960, 1, 20), (t.Benefit(B.RIB, (2022, 2), 1300),))
year = t.family_year(2022, [ann], joining)
opening = y.FamilyState(2021, {}, {})
one = y.run_year(opening, year, **t.SETTINGS)
joining.clear()
two = y.run_year(opening, year, **t.SETTINGS)
say("a cleared dictionary changes nothing", one == two and one.reason is None)
say("the opening state stays empty", not opening.people and not opening.claims)

# Kinds of numbers and keys.
for bad in (True, np.int64(2022), 2022.0, None, "2022"):
    say(f"year {bad!r}", why(lambda b=bad: replace(year, year=b)) == "InvalidFamilyInput")
claim = t.claims_of([ann], 2022)["ann", t.RIB]
for key in ((np.str_("ann"), t.RIB), (True, t.RIB), ("ann", "rib"), "ann"):
    say(f"key {key!r}", why(lambda k=key: replace(year, claims={k: claim})) == "InvalidFamilyInput")
for bad in (pd.NaT, float("nan"), 2023, date(2023, 9, 1), (2023, 9)):
    say(f"death {bad!r}", why(lambda b=bad: y.Joining(ann.birth, None, death=b)) == "InvalidFamilyInput")
for bad in ({None}, {True}, {"spouse"}, {B.SPOUSE}):
    say(f"whole {bad!r}", why(lambda b=bad: y.Joining(ann.birth, None, paid_whole=b)) == "InvalidFamilyInput")

# Somebody known to be dead before the run, and one who dies at its end.
dead = {"ann": y.Joining(ann.birth, t.GraceYearState(), death=YM(2021, 12))}
say("dead before the run", why(lambda: y.run_year(opening, t.family_year(2022, [ann], dead), **t.SETTINGS)) == "paid_after_death")
late = {"ann": y.Joining(ann.birth, t.GraceYearState(), death=YM(2023, 1))}
fine = y.run_year(opening, t.family_year(2022, [ann], late), **t.SETTINGS)
say("a death after the year", fine.reason is None and fine.state.people["ann"].death == YM(2023, 1))
say("and no benefit in it", why(lambda: y.run_year(fine.state, t.family_year(2023, [ann]), **t.SETTINGS)) == "paid_after_death")

# People's numbers.
r = u.labelled_run
for good in (np.int32(7), np.float32(7), 7.0, np.uint8(7)):
    say(f"number {good!r}", r._numbers([good], "x") == [7])
for bad in (np.True_, np.float32(7.5), pd.NaT, pd.NA, "7", b"7", 7 + 0j, F(15, 2)):
    say(f"no number {bad!r}", why(lambda b=bad: r._numbers([b], "x")) == "person_number_unusable")
say("7 and 7.0 are one person", why(lambda: r._numbers([7, 7.0], "x", once=True)) == "person_number_unusable")
say("a nullable column", r._numbers(pd.Series([1, 2], dtype="Int64"), "x") == [1, 2])
say("a nullable column with a gap", why(lambda: r._numbers(pd.Series([1, None], dtype="Int64"), "x")) == "person_number_unusable")
