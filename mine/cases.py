"""Cases worked out by hand first: what each step or table should do."""

import numpy as np
import pandas as pd

from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    december_percents,
)
from populace_dynamics.joined.yearly_table import (
    check_rows,
    roster_from_2024,
)
from tests.joined.test_yearly_table import (
    CONVERTED,
    NONE,
    ROWS,
    WIDOWED_3,
    changed,
    check,
    check_step,
    couple,
    happened,
    newcomer,
    parted,
    rows,
    step,
    three_people,
    village,
    village_2025,
    widow_of_2,
)

A = village_2025()


def both(after, *events, before=None):
    check(after, 2025)
    return step(*events, before=before, after=after)


def wed_8(late):
    return couple(changed(A, 1, late_spouse_person_id=late, widowhood_year=NONE), 1, 8)


def out(person, table=A):
    return table[table["person_id"] != person]


W10 = {"marital_status": "widowed"}
CASES = [
    # name, expected (None passes), what
    ("dies and is divorced", None, lambda: both(changed(A, 1, marital_status="divorced", widowhood_year=NONE, late_spouse_person_id=NONE), ("divorce", 1, 2))),
    ("dies, divorced without event", "DEATH_WITHOUT_A_WIDOW DIVORCED_WITHOUT_AN_EVENT", lambda: both(changed(A, 1, marital_status="divorced", widowhood_year=NONE, late_spouse_person_id=NONE))),
    ("dies, survivor weds 8, keeps late 2", None, lambda: both(wed_8(2), ("wedding", 1, 8))),
    ("dies, survivor weds 8, late missing", None, lambda: both(wed_8(NONE), ("wedding", 1, 8))),
    ("dies, survivor weds 8, late 14", "LATE_SPOUSE_DISAGREES", lambda: both(wed_8(14), ("wedding", 1, 8))),
    ("8 weds without row and is widowed", None, lambda: both(changed(A, 8, **W10, widowhood_year=2025), ("wedding", 8, None), ("partner_death", 8, None))),
    ("the same without the year", "WIDOWHOOD_DISAGREES", lambda: both(changed(A, 8, **W10), ("wedding", 8, None), ("partner_death", 8, None))),
    ("old widow takes the dead 2", "LATE_SPOUSE_DISAGREES", lambda: both(changed(A, 4, late_spouse_person_id=2))),
    ("departs", None, lambda: both(out(8), ("departure", 8, None))),
    ("couple divorces and marries again", None, lambda: check_step(village(), village(2025), happened(("divorce", 1, 2), ("wedding", 2, 1)))),
    ("couple divorces and stays married", "MARRIED_WITHOUT_AN_EVENT", lambda: check_step(village(), village(2025), happened(("divorce", 1, 2)))),
    ("arrival weds 8", None, lambda: both(couple(newcomer(10), 8, 10), ("arrival", 10, None), ("wedding", 10, 8))),
    ("arrival weds and divorces 8", None, lambda: both(newcomer(10), ("arrival", 10, None), ("wedding", 10, 8), ("divorce", 8, 10))),
    ("infant arrives", None, lambda: check_step(village(), changed(A, 9, entry_kind="immigrant_cohort"), happened(("arrival", 9, None), ("death", 2, None)))),
    ("mother of a birth unknown", "UNKNOWN_PERSON", lambda: check_step(village(), A, happened(("birth", 9, 77), ("death", 2, None)))),
    ("divorce of the never married, unnamed", "?", lambda: both(changed(A, 5, marital_status="divorced"), ("divorce", 5, None))),
    ("divorce of the never married, no change", "?", lambda: both(A, ("divorce", 5, None))),
    ("award after the roster's year", "?", lambda: check(changed(village(), 7, di_award_year=2026, di_award_age=64))),
    ("award before birth", "?", lambda: check(changed(village(), 7, di_award_year=1960, di_award_age=-2))),
    ("only an award age, below 0", "?", lambda: check(changed(village(), 7, di_award_year=NONE, di_award_age=-2))),
    ("recovery ahead", "?", lambda: check(changed(village(), 7, di_recovery_year=2030))),
    ("late spouse 2 still there", "LATE_SPOUSE_LIVES", lambda: check(changed(village(), 4, late_spouse_person_id=2))),
    ("parent dead or gone", None, lambda: check(changed(village(), 6, parent_person_id=99))),
    ("never, 70 this December", None, lambda: check(changed(village(), 8, birth_year=1954, birth_month=12, birth_day=31, age=70))),
    ("dollars -0.0", None, lambda: check_rows("file_amounts", rows("file_amounts", ROWS["file_amounts"]).assign(dollars=-0.0))),
    ("percents with NaN as a year", "NOT_A_WHOLE_NUMBER", lambda: december_percents({2027: 2.7, float("nan"): 1.0}, 2027, 2027)),
    ("percents under np.True_", "NOT_A_WHOLE_NUMBER", lambda: december_percents({2027: 2.7, np.True_: 1.0}, 2027, 2027)),
    ("percents under a text index", "NOT_A_WHOLE_NUMBER", lambda: december_percents(pd.Series([2.7], index=["2027"]), 2027, 2027)),
]


def told(what):
    try:
        what()
    except JoinedRunError as error:
        return " ".join(sorted({p.split()[0] for p in error.detail.split("; ")})) if " in " in error.detail and "row(s)" in error.detail else error.code
    except Exception as error:
        return f"UNCODED {type(error).__name__}"
    return None


for name, expected, what in CASES:
    got = told(what)
    mark = "open " if expected == "?" else "ok   " if got == expected else "WRONG"
    print(mark, name, "->", got, "" if mark != "WRONG" else f"expected {expected}")

# Order doesn't matter: every answer is the same for shuffled rows.
for seed in range(3):
    events = happened(("birth", 9, 5), ("death", 2, None), ("wedding", 8, 4), ("divorce", 4, 8))
    a = check_step(village().sample(frac=1, random_state=seed), A.sample(frac=1, random_state=seed), events.sample(frac=1, random_state=seed))
    assert a == 0
print("shuffled: ok")
