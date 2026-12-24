"""Names nobody yet."""

from fractions import Fraction

import pandas as pd
from joined_run_invented.price import (  # noqa: F401
    AGE_62,
    TEN_YEARS,
    record_kind,
    small_child_year,
)

NINE_MONTHS, ONE_YEAR, TWO_YEARS = 9, 12, 24
COLUMNS = ("family", "reason", "person_id", "month")


def own_amount(case, person, now):
    return Fraction(0)


def amounts_while_disabled(case, person, now):
    return []


def amount_from_a_claim(case, worker, now):
    return Fraction(0)


def still_tied(link, now):
    return True


def child_together(case, one, other, now):
    return False


def not_covered(lives, laws, increases, first, last):
    return pd.DataFrame([], columns=list(COLUMNS))
