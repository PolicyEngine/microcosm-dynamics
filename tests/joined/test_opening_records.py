"""Going back from the file's amounts of 2024 to the workers' records."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import date
from fractions import Fraction
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.joined.opening_records import (
    ALL_CREDITS_AT_ONCE,
    BEGAN_FIVE_MONTHS_BEFORE_AWARD,
    DISABLED_OF_62_AND_OVER,
    IN_PAYMENT_IS_FULLY_INSURED,
    average_pay_behind,
    eligibility_amount,
    most_below,
    opening_records,
    raised,
)
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    as_share,
    cohort_year,
    first_full_month,
    month_index,
    month_reached,
    year_month,
)
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    TABLES,
    check_rows,
)
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.starting_stock.pia import (
    benefit_from_pia,
    retired_worker_claim_factor,
)
from populace_dynamics.track_b.gross_benefits import (
    FamilyKind,
    WorkerRecord,
    applicable_cola_percents,
    own_monthly_benefit,
    record_state,
)
from populace_dynamics.track_b.recompute import exact_pia

TWO = dict.fromkeys(range(1983, 2027), 2)
FIRST = {
    "person_id": "int64",
    "worker_type": "object",
    "full_benefit": "float64",
    "claim_factor": "float64",
    "monthly_retirement": "float64",
    "monthly_disability": "float64",
    "di_conversion_year": "Int64",
}


def todays_law() -> SSAParameters:
    """Invented wages with the full retirement ages of 42 U.S.C. 416(l).

    The monthly rates are 5/900 and 5/1200, rounded to eight decimals as the
    stored law has them.
    """
    full_age = {1900: 780, 1938: 782, 1939: 784, 1940: 786, 1941: 788}
    full_age |= {1942: 790, 1943: 792, 1955: 794, 1956: 796, 1957: 798}
    full_age |= {1958: 800, 1959: 802, 1960: 804}
    credit = {1900: 0.01, 1917: 0.03, 1925: 0.035, 1927: 0.04, 1929: 0.045}
    credit |= {1931: 0.05, 1933: 0.055, 1935: 0.06, 1937: 0.065}
    credit |= {1939: 0.07, 1941: 0.075, 1943: 0.08}
    return SSAParameters(
        nawi={y: 2800 * 1.04 ** (y - 1951) for y in range(1951, 2061)},
        wage_base={1951: 1e9},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=list(full_age.items()),
        early_monthly_rates=(0.00555556, 0.00416667),
        early_first_bracket_months=36,
        delayed_credit_by_birth_year=list(credit.items()),
        pe_us_revision="INVENTED DATA - NOT A COMPARISON",
    )


LAW = todays_law()


# Made-up people


def person(kind, born, full=None, factor=None, **more):
    """Somebody with one own amount, by default the full one's share."""
    year, month, day = born
    own = more.pop("own", None)
    if own is None:
        own = 0.0 if full is None else full * factor
    return {
        "worker_type": kind,
        "born": date(year, month, day),
        "full_benefit": full,
        "claim_factor": factor,
        "monthly_retirement": 0.0 if kind == "disabled_worker" else own,
        "monthly_disability": own if kind == "disabled_worker" else 0.0,
        **more,
    }


def retired(born, months, full, factor, **more):
    return person("retired_worker", born, full, factor, months=months, **more)


def disabled(born, award, full, **more):
    more = {"award": month_index(*award) if award else None, **more}
    return person("disabled_worker", born, full, 1.0, **more)


def converted(born, award, full, year=2024, **more):
    more = {"award": month_index(*award) if award else None, **more}
    more["di_conversion_year"] = year
    return person("retired_worker", born, full, 1.0, **more)


def typed(rows, columns):
    kinds = {
        name: "object" if kind.startswith("text") else kind
        for name, kind in columns.items()
    }
    return pd.DataFrame(rows).reindex(columns=list(kinds)).astype(kinds)


def tables(people):
    """The first table, the roster and the awards of these people."""
    first, roster, awards = [], [], []
    for number, who in enumerate(people, 1):
        born, months = who["born"], who.get("months")
        first.append({"person_id": number, **who})
        plan = who.get("plan", "file" if months is not None else None)
        when = (
            month_reached(born, months) // 12 if months is not None else None
        )
        is_disabled = who.get("entitled", who["monthly_disability"] > 0)
        no_plan = is_disabled or who.get("di_conversion_year") is not None
        come = plan == "file" or (plan == "drawn" and when <= 2024)
        award = who.get("award")
        awarded = None if award is None else award // 12
        roster.append(
            {
                **{"person_id": number, "year": 2024, "sex": "female"},
                **{"birth_year": born.year, "birth_month": born.month},
                **{"birth_day": born.day, "birth_date_drawn": True},
                **{"age": 2024 - born.year, "household_id": number},
                **{"weight": who.get("weight", 100.1)},
                **{"entry_kind": "incumbent", "di_entitled": is_disabled},
                **{"di_award_year": who.get("award_year", awarded)},
                **{"di_conversion_year": who.get("di_conversion_year")},
                **{"di_converted": False, "di_event": "opening"},
                **{"claim_plan": plan, "claim_age_months": months},
                **{"claimed": come and not no_plan, "claim_year": when},
            }
        )
        if award is not None:
            awards.append({"person_id": number, "award_month": award})
    groups = ROSTER["core"] | ROSTER["disability"] | ROSTER["claims"]
    table = typed(first, FIRST)
    if any("cut" in who for who in people):
        table["cut_by_earnings_test"] = [
            who.get("cut", False) for who in people
        ]
    return table, typed(roster, groups), typed(awards, TABLES["awards"])


def opened(*people, increases=TWO, law=LAW):
    return opening_records(*tables(people), law=law, increases=increases)


def only(found):
    """The one row of a table."""
    assert len(found) == 1
    return found.iloc[0]


def refused(code, *people, increases=TWO):
    with pytest.raises(JoinedRunError) as caught:
        opened(*people, increases=increases)
    assert caught.value.code == code, str(caught.value)
    return caught.value.detail


def state_of(record, year, increases, cohort):
    """The record's state in a November, built here from its row alone."""
    month = year_month(month_index(year, 11))
    first = int(record["eligibility_year"])
    start = record["first_disability_month"]
    pay = record["aime"]
    return record_state(
        WorkerRecord(
            kind=FamilyKind(record["kind"]),
            eligibility_year=first,
            eligibility_pia=Fraction(int(record["eligibility_dimes"]), 10),
            cola_percents=applicable_cola_percents(first, month, increases),
            aime=None if pd.isna(pay) else int(pay),
            first_dib_entitlement=(
                None if pd.isna(start) else year_month(start)
            ),
            worker_reduction_months=int(record["reduction_months"]),
            worker_delayed_credit_months=int(record["credit_months"]),
            worker_birth_year=cohort,
        ),
        LAW,
    )


def paid(record, year, increases, cohort):
    """The amount for a November before whole dollars."""
    state = state_of(record, year, increases, cohort)
    if state.worker is None:
        return state.pia
    return own_monthly_benefit(state.worker, LAW)[1]


# Going back


@pytest.mark.parametrize(
    ("full", "percents", "before"),
    [
        (800.00, [20], "666.7"),
        (800.96, [20], "667.4"),
        (1667.00, [2, 2], "1602.4"),
        (1667.00, [2, 2, 2], "1571"),
    ],
)
def test_the_largest_amount_that_fits(full, percents, before):
    first = 2024 - len(percents)
    increases = dict(zip(range(first, 2024), percents, strict=True))
    increases[2024] = 5  # Paid from December 2024 on, so not in the file.
    found = eligibility_amount(full, first, increases)
    assert found == Fraction(before)
    assert raised(found, percents) <= Fraction(repr(full))
    assert raised(found + Fraction(1, 10), percents) > Fraction(repr(full))


@pytest.mark.parametrize(
    ("full", "before"),
    [
        (479.99999999999994, "480"),
        (480.0000000000001, "480"),
        (Fraction("479.999999"), "480"),
        (Fraction("479.9999989"), "479.9"),
        (479.9999, "479.9"),
        (480.0001, "480"),
        (479.95, "479.9"),
    ],
)
def test_only_what_the_computer_lost_is_rounded(full, before):
    assert eligibility_amount(full, 2024, TWO) == Fraction(before)
    # An increase of 20 percent makes 480 out of 400, and 479.90 out of
    # 399.90, which gives 479.88 and is cut to 479.80.
    old = {"480": "400", "479.9": "399.9"}[before]
    assert eligibility_amount(full, 2023, {2023: 20}) == Fraction(old)


@pytest.mark.parametrize(
    ("amount", "pay"),
    [
        ("900", 1000),
        ("996", 1300),
        ("996.1", 1301),
        ("2500", 6000),
        ("2500.1", 6001),
        # 1,000 dollars above the second bend point give 150.
        ("2650", 7000),
        # 1,301 gives 996.32, and so 996.30. 1,302 gives 996.60.
        ("996.31", 1302),
        ("0.1", 1),
    ],
)
def test_average_pay_behind_an_amount(amount, pay):
    amount, bends = Fraction(amount), (1000, 6000)
    assert average_pay_behind(amount, bends) == pay
    # A full benefit is cut to the dime.
    less, enough = (10 * exact_pia(p, bends) // 1 for p in (pay - 1, pay))
    assert less < 10 * amount <= enough


# Records, by hand

EARLY = retired((1949, 7, 2), 756, 2000.0, 0.8)
LATE = retired((1950, 3, 2), 840, 1000.0, 1.32)
THIS_YEAR = retired((1954, 3, 2), 840, 1000.0, 1.32)
NOVEMBER = retired((1962, 11, 2), 744, 1500.0, 0.7)
MAY_1980 = (1980, 5, 2)


@pytest.mark.parametrize(
    ("who", "year", "dimes", "early", "late", "first", "amount", "below"),
    [
        (EARLY, 2011, 15466, 36, 0, (2012, 7), 1600, "0.08"),
        (LATE, 2012, 7890, 0, 48, (2020, 3), 1320, "0.132"),
        # All credits count at once, also those of 2024 itself.
        (THIS_YEAR, 2016, 8538, 0, 48, (2024, 3), 1320, "0.132"),
        # The last month that the table can know of.
        (NOVEMBER, 2024, 15000, 60, 0, (2024, 11), 1050, "0.07"),
    ],
)
def test_retired_workers(who, year, dimes, early, late, first, amount, below):
    record = only(opened(who).records)
    assert (record["basis"], record["kind"]) == ("file", "retirement")
    assert record["insured"] == "fully"
    assert record["eligibility_year"] == year
    assert record["eligibility_dimes"] == dimes
    assert (record["reduction_months"], record["credit_months"]) == (
        early,
        late,
    )
    assert record["first_month"] == month_index(*first)
    assert pd.isna(record["aime"])
    assert pd.isna(record["first_disability_month"])
    assert paid(record, 2024, TWO, year - 62) == amount
    limit = most_below(
        record, who["claim_factor"], 2024, law=LAW, increases=TWO
    )
    assert limit == Fraction(below)


@pytest.mark.parametrize(
    ("who", "kind", "year", "dimes", "pay"),
    [
        (
            disabled(MAY_1980, (2022, 9), 1667.0),
            "disability",
            *(2022, 16024, 3246),
        ),
        (
            disabled(MAY_1980, (2022, 5), 1667.0),
            "disability",
            *(2021, 15710, 3215),
        ),
        (
            disabled((1960, 8, 2), (2023, 10), 1500.0),
            "disability",
            *(2022, 14418, 2744),
        ),
        (
            converted((1957, 8, 2), (2015, 3), 1500.0),
            "retirement",
            *(2014, 12308, 2560),
        ),
    ],
    ids=["September", "May: began in December", "62 first", "converted"],
)
def test_records_after_a_disability(who, kind, year, dimes, pay):
    record = only(opened(who).records)
    assert (record["kind"], record["insured"]) == (kind, "fully")
    assert record["eligibility_year"] == year
    assert record["eligibility_dimes"] == dimes
    assert record["aime"] == pay
    assert record["first_month"] == who["award"]
    assert record["first_disability_month"] == who["award"]
    assert (record["reduction_months"], record["credit_months"]) == (0, 0)
    assert paid(record, 2024, TWO, None) == who["full_benefit"]


def test_a_converted_worker_has_a_retirement_records_maximum():
    record = only(opened(converted((1957, 8, 2), (2015, 3), 1500.0)).records)
    assert state_of(record, 2024, TWO, None).family_maximum == 2730
    record["kind"] = "disability"
    assert state_of(record, 2024, TWO, None).family_maximum == 2250


def test_an_award_after_november_2024_is_refused():
    # The table has December's payments, which are those for November.
    last = opened(disabled(MAY_1980, (2024, 11), 1500.0))
    assert only(last.records)["first_month"] == month_index(2024, 11)
    for month in ((2024, 12), (2025, 1), (2100, 5), (2100, 6)):
        who = disabled(MAY_1980, month, 1500.0)
        found = refused("AWARD_AFTER_THE_FILE", who, LATE, who)
        assert found == "AWARD_AFTER_THE_FILE: 2 people"


@pytest.mark.parametrize(
    ("born", "months"),
    [
        # 62 in December 2024, and in January 2025.
        ((1962, 12, 2), 744),
        ((1963, 1, 1), 745),
        ((1963, 3, 2), 744),
        # 745 months in December 2024.
        ((1962, 11, 15), 745),
        ((1954, 12, 2), 840),
    ],
)
def test_a_claim_after_november_2024_is_refused(born, months):
    factor = retired_worker_claim_factor(months, born[0], LAW)
    who = retired(born, months, 1500.0, factor)
    for case in (
        who,
        who | {"cut": True},
        who | {"worker_type": "two_worker_amounts", "monthly_disability": 9.0}
        # On the roster somebody with a disability benefit has no claim.
        | {"entitled": False},
    ):
        found = refused("CLAIM_AFTER_THE_FILE", case, LATE, case)
        assert found == "CLAIM_AFTER_THE_FILE: 2 people"


def test_a_plan_of_somebody_who_isnt_paid_on_a_claim():
    # Paid before 62; not paid at all; converted. Their plans say nothing
    # about the amounts of December.
    later = {"months": 744, "plan": "file"}
    before_62 = person("retirement_before_62", (1970, 3, 2), own=700.0)
    nobody = person("none", (1970, 3, 2))
    changed = converted((1957, 8, 2), (2015, 3), 1500.0)
    found = opened(before_62 | later, nobody | later, changed)
    assert only(found.file_amounts)["reason"] == "retirement_before_62"
    late = changed | {"months": 840, "plan": "file"}
    record = only(opened(late).records)
    assert record["first_month"] == month_index(2015, 3)


def test_who_is_counted_as_disabled_at_62_or_over():
    # 62 by December 2024 or not.
    found = opened(
        disabled((1962, 12, 2), (2024, 11), 1500.0),
        disabled((1963, 1, 2), (2024, 11), 1500.0),
    )
    people = found.counts.set_index("what")["people"]
    assert people[DISABLED_OF_62_AND_OVER] == 1


def test_births_on_the_first_belong_to_the_month_and_year_before():
    record = only(opened(retired((1950, 1, 1), 792, 1000.0, 1.0)).records)
    assert record["eligibility_year"] == 2011
    assert record["first_month"] == month_index(2015, 12)
    assert (record["reduction_months"], record["credit_months"]) == (0, 0)


def test_a_dime_lost_by_the_computer_doesnt_cost_a_dollar():
    # 59 months early: 1 - 36 x 5/900 - 23 x 5/1200 = 169/240, and 169/240
    # of $480 is $338.
    factor = float(Fraction(169, 240))
    who = retired((1962, 4, 15), 745, 479.99999999999994, factor, own=338.0)
    record = only(opened(who).records)
    assert record["reduction_months"] == 59
    assert record["eligibility_dimes"] == 4800
    assert paid(record, 2024, TWO, 1962) == 338


@pytest.mark.parametrize(
    ("day", "months", "first"),
    [
        (1, 744, None),
        (1, 745, (2024, 4)),
        (2, 744, (2024, 4)),
        (3, 744, None),
        (15, 744, None),
        (15, 745, (2024, 5)),
    ],
)
def test_the_first_month_throughout_which_somebody_is_62(day, months, first):
    early = Fraction(7, 10) if months == 744 else Fraction(169, 240)
    who = retired((1962, 4, day), months, 1500.0, float(early))
    if first is None:
        refused("NOT_62_THROUGHOUT", who)
    else:
        record = only(opened(who).records)
        assert record["first_month"] == month_index(*first)
        assert record["reduction_months"] == 804 - months


# No record


NAN = float("nan")
BEFORE_1983 = (1920, 12, 31)
TWO_AMOUNTS = person("two_worker_amounts", (1950, 3, 2), own=900.0) | {
    "monthly_disability": 350.5
}


@pytest.mark.parametrize(
    ("who", "reason", "dollars"),
    [
        (
            TWO_AMOUNTS,
            "two_worker_amounts",
            1250.5,
        ),
        (
            person("retirement_before_62", (1970, 3, 2), own=700.0),
            "retirement_before_62",
            700.0,
        ),
        (
            person("retired_worker", (1960, 3, 2), own=663.0, cut=True),
            "cut_by_earnings_test",
            663.0,
        ),
        (
            retired(BEFORE_1983, 780, 800.0, 1.0),
            "eligible_before_1983",
            800.0,
        ),
        (
            disabled((1958, 3, 2), (1982, 12), 800.0),
            "eligible_before_1983",
            800.0,
        ),
        (
            disabled((1960, 3, 2), (1980, 6), 800.0),
            "disabled_before_july_1980",
            800.0,
        ),
        (
            disabled((1960, 3, 2), (1980, 7), 800.0),
            "eligible_before_1983",
            800.0,
        ),
        (
            # The conversion doesn't change when the disability began.
            converted((1955, 3, 2), (1980, 6), 800.0, year=2021),
            "disabled_before_july_1980",
            800.0,
        ),
        (
            converted((1955, 3, 2), (1980, 7), 800.0, year=2021),
            "eligible_before_1983",
            800.0,
        ),
        (
            # 62 before 1983, whenever the claim or the award was.
            retired(BEFORE_1983, None, 800.0, 1.0),
            "eligible_before_1983",
            800.0,
        ),
        (
            converted(BEFORE_1983, None, 800.0, year=1985),
            "eligible_before_1983",
            800.0,
        ),
        (
            # Two reasons: the kind of worker is asked first.
            TWO_AMOUNTS | {"cut": True},
            "two_worker_amounts",
            1250.5,
        ),
    ],
)
def test_who_gets_no_record_keeps_the_files_dollars(who, reason, dollars):
    found = opened(who, EARLY)
    assert found.records["worker_id"].tolist() == [2]
    row = only(found.file_amounts)
    assert (row["person_id"], row["kind"], row["role"]) == (1, "own", "worker")
    assert (row["dollars"], row["reason"]) == (dollars, reason)
    assert (
        row[["worker_id", "care_child_person_id", "last_month"]].isna().all()
    )


def test_the_first_years_that_the_rules_know():
    # Born in 1921, eligible in 1983; benefits from June 1983, disabled since
    # January.
    found = opened(
        retired((1921, 1, 2), 780, 800.0, 1.0),
        disabled((1960, 3, 2), (1983, 6), 800.0),
    )
    assert found.records["eligibility_year"].tolist() == [1983, 1983]


def test_nobody_without_an_own_amount_and_nobody_at_all():
    for people in ([person("none", (1980, 1, 2))], []):
        found = opened(*people)
        assert found.records.empty and found.file_amounts.empty
        assert (found.counts["people"] == 0).all()


def test_the_counts_of_each_rule():
    found = opened(
        EARLY | {"weight": 0.1},
        LATE | {"weight": 0.2},
        NOVEMBER | {"weight": 0.4},
        disabled((1960, 8, 2), (2023, 10), 1500.0, weight=0.8),
        disabled(MAY_1980, (2022, 9), 1667.0, weight=1.6),
        converted((1957, 8, 2), (2015, 3), 1500.0, weight=3.2),
        person("retirement_before_62", (1970, 3, 2), own=700.0, weight=6.4),
    )
    counts = found.counts.set_index("what")
    right = {
        IN_PAYMENT_IS_FULLY_INSURED: (6, 6.3),
        BEGAN_FIVE_MONTHS_BEFORE_AWARD: (3, 5.6),
        ALL_CREDITS_AT_ONCE: (1, 0.2),
        DISABLED_OF_62_AND_OVER: (1, 0.8),
        "two_worker_amounts": (0, 0.0),
        "retirement_before_62": (1, 6.4),
        "cut_by_earnings_test": (0, 0.0),
        "disabled_before_july_1980": (0, 0.0),
        "eligible_before_1983": (0, 0.0),
    }
    assert dict(
        zip(counts.index, counts.to_numpy().tolist(), strict=True)
    ) == {name: list(row) for name, row in right.items()}


# Refusals


@pytest.mark.parametrize(
    ("code", "who"),
    [
        ("CLAIM_MONTH_MISSING", EARLY | {"months": None}),
        ("CLAIM_MONTH_MISSING", EARLY | {"months": None, "plan": "file"}),
        ("CLAIM_MONTH_MISSING", EARLY | {"plan": "drawn"}),
        ("AWARD_MISSING", disabled(MAY_1980, None, 1667.0)),
        ("AWARD_MISSING", converted((1957, 8, 2), None, 1500.0)),
        # 62 in 1983, and the disability could have begun before.
        ("AWARD_MISSING", converted((1921, 1, 2), None, 800.0, year=1986)),
        ("AWARD_MISSING", disabled(BEFORE_1983, None, 800.0)),
        ("FULL_BENEFIT_MISSING", EARLY | {"full_benefit": None}),
        ("NOT_62_THROUGHOUT", NOVEMBER | {"born": date(1962, 11, 3)}),
        # The rule by which 62 is reached in the month before the birthday
        # would start this benefit a month before the law does.
        ("NOT_62_THROUGHOUT", NOVEMBER | {"born": date(1962, 11, 1)}),
        ("NOT_62_THROUGHOUT", EARLY | {"months": 743}),
        ("FACTOR_DISAGREES", EARLY | {"claim_factor": 0.8 + 2e-9}),
        # 36 months early with stored rates allow 0.00000018 less, not more.
        ("FACTOR_DISAGREES", EARLY | {"claim_factor": 0.8 - 1.9e-7}),
        ("FACTOR_DISAGREES", EARLY | {"claim_factor": None}),
        ("FACTOR_DISAGREES", EARLY | {"claim_factor": float("inf")}),
        ("FACTOR_DISAGREES", LATE | {"claim_factor": 1.32 - 2e-9}),
        ("FACTOR_DISAGREES", EARLY | {"months": 757}),
        (
            "FACTOR_DISAGREES",
            disabled(MAY_1980, (2022, 9), 1000.0) | {"claim_factor": 0.9},
        ),
        ("AMOUNT_DISAGREES", EARLY | {"full_benefit": 2001.0}),
        ("AMOUNT_DISAGREES", EARLY | {"full_benefit": 0.0}),
        ("AMOUNT_MISSING", EARLY | {"monthly_disability": NAN}),
        ("AMOUNT_MISSING", TWO_AMOUNTS | {"monthly_disability": NAN}),
        ("AMOUNT_MISSING", TWO_AMOUNTS | {"monthly_retirement": NAN}),
        # Two amounts are both above 0.
        ("WORKER_TYPE_DISAGREES", TWO_AMOUNTS | {"monthly_disability": 0.0}),
        ("WORKER_TYPE_DISAGREES", TWO_AMOUNTS | {"monthly_retirement": 0.0}),
        (
            "DISABLED_NOT_ENTITLED",
            disabled(MAY_1980, (2022, 9), 1667.0, entitled=False),
        ),
        (
            "AWARD_YEAR_MISSING",
            disabled(MAY_1980, (2022, 9), 1667.0, award_year=None),
        ),
        ("WORKER_TYPE_DISAGREES", EARLY | {"worker_type": "none"}),
        ("WORKER_TYPE_DISAGREES", EARLY | {"worker_type": "widow"}),
        ("WORKER_TYPE_DISAGREES", EARLY | {"monthly_retirement": 0.0}),
        ("WORKER_TYPE_DISAGREES", EARLY | {"monthly_disability": 1.0}),
        (
            "WORKER_TYPE_DISAGREES",
            disabled(MAY_1980, (2022, 9), 1.0) | {"di_conversion_year": 2024},
        ),
        (
            "WORKER_TYPE_DISAGREES",
            disabled(MAY_1980, (2022, 9), 1.0) | {"monthly_retirement": 1.0},
        ),
    ],
)
def test_refusals_count_people_and_name_nobody(code, who):
    assert refused(code, *[LATE] * 6, who) == f"{code}: 1 people"


def test_two_refusals_come_in_one_order():
    late = EARLY | {"months": None}
    other = EARLY | {"claim_factor": 0.9}
    for people in ((late, other, other), (other, late, other)):
        assert refused("CLAIM_MONTH_MISSING", *people) == (
            "CLAIM_MONTH_MISSING: 1 people; FACTOR_DISAGREES: 2 people"
        )


def test_a_factor_within_the_tolerance_passes():
    for factor in (0.8 + 2e-10, 0.8 - 1.8e-7):
        who = retired((1949, 7, 2), 756, 2000.0, factor)
        assert len(opened(who).records) == 1


@pytest.mark.parametrize(
    ("year", "months", "factor", "dollars", "below"),
    [
        # 36 x 0.00555556 = 0.20000016 and 24 x 0.00416667 = 0.10000008.
        # The amount of a dime more is 2,000.10 x 0.79999984 = 1600.07968 or
        # 2,000.10 x 0.69999976 = 1400.06952.
        (1960, 768, 0.79999984, 1600, 0.079679984),
        (1960, 744, 0.69999976, 1400, 0.069519976),
        (1950, 792, 1.0, 2000, 0.1),
        # 2,000.10 x (1 + 0.08 / 12) = 2013.434.
        (1950, 793, 1 + 0.08 / 12, 2013, 0.434),
    ],
)
def test_the_factor_that_the_starting_stock_writes(
    year, months, factor, dollars, below
):
    written = retired_worker_claim_factor(months, year, LAW)
    assert abs(written - factor) < 1e-15
    flat = dict.fromkeys(TWO, 0)
    who = retired((year, 3, 2), months, 2000.0, written)
    record = only(opened(who, increases=flat).records)
    assert record["eligibility_dimes"] == 20_000
    assert paid(record, 2024, flat, year) // 1 == dollars
    limit = most_below(record, written, 2024, law=LAW, increases=flat)
    assert abs(limit - Fraction(repr(below))) < 1e-9


@pytest.mark.parametrize(
    ("months", "credited"), [(827, 47), (828, 48), (829, 48), (840, 48)]
)
def test_credits_stop_where_the_files_factor_stops(months, credited):
    # Born in March 1930, 65 in March 1995, with 4.5 percent a year. The
    # stored law has credits for four years at most: 1 + 4 x 0.045 = 1.18.
    written = retired_worker_claim_factor(months, 1930, LAW)
    assert abs(written - (1 + credited * 0.045 / 12)) < 1e-15
    flat = dict.fromkeys(TWO, 0)
    who = retired((1930, 3, 2), months, 1000.0, written)
    found = opened(who, increases=flat)
    record = only(found.records)
    assert record["credit_months"] == credited
    assert record["first_month"] == month_index(1930, 3) + months
    dollars = {47: 1176, 48: 1180}[credited]
    assert paid(record, 2024, flat, 1930) // 1 == dollars


def test_no_factor_passes_for_that_of_a_month_more_or_less():
    # Born in March 1950, with a full retirement age of 66.
    cases = [
        retired((1950, 3, 2), months, 1000.0, factor)
        for months in range(745, 840)
        for factor in (
            retired_worker_claim_factor(months - 1, 1950, LAW),
            retired_worker_claim_factor(months + 1, 1950, LAW),
        )
    ]
    assert refused("FACTOR_DISAGREES", *cases) == (
        "FACTOR_DISAGREES: 190 people"
    )
    right = [
        retired(
            (1950, 3, 2),
            months,
            1000.0,
            retired_worker_claim_factor(months, 1950, LAW),
        )
        for months in range(744, 841)
    ]
    assert len(opened(*right).records) == 97


def test_an_unknown_cut_isnt_taken_for_none():
    first, roster, awards = tables([EARLY | {"cut": True}, LATE])
    cut = first["cut_by_earnings_test"].astype("boolean")
    first["cut_by_earnings_test"] = cut.mask([False, True])
    with pytest.raises(JoinedRunError) as caught:
        opening_records(first, roster, awards, law=LAW, increases=TWO)
    assert caught.value.code == "EARNINGS_TEST_UNKNOWN"


def test_a_missing_increase_is_named():
    lacking = {y: p for y, p in TWO.items() if y != 2013}
    assert "2013" in refused("INCREASE_MISSING", EARLY, increases=lacking)
    record = only(opened(EARLY).records)
    without = {y: p for y, p in TWO.items() if y != 2025}
    ask = {"law": LAW, "increases": without}
    most_below(record, 0.8, 2025, **ask)
    with pytest.raises(JoinedRunError, match="INCREASE_MISSING.*2025"):
        most_below(record, 0.8, 2026, **ask)


def test_other_people():
    first, roster, awards = tables(
        [EARLY, LATE, disabled(MAY_1980, (2022, 9), 1.0)]
    )
    stranger = awards.assign(person_id=4)
    for wrong in (
        (first.iloc[1:], roster, awards),
        (first, roster.iloc[1:], awards),
        (first, roster, pd.concat([awards, stranger])),
        # Whoever has an award is missing twice, but is one person.
        (first.iloc[:2], roster, awards),
        (first, roster.iloc[:2], awards),
    ):
        with pytest.raises(JoinedRunError) as caught:
            opening_records(*wrong, law=LAW, increases=TWO)
        assert str(caught.value) == "OTHER_PEOPLE: OTHER_PEOPLE: 1 people"
    with pytest.raises(JoinedRunError) as caught:
        opening_records(
            first.iloc[1:2],
            roster,
            pd.concat([awards, stranger]),
            law=LAW,
            increases=TWO,
        )
    # The first person, the third with an award, and the stranger.
    assert caught.value.detail == "OTHER_PEOPLE: 3 people"
    for wrong, code in (
        ((first.iloc[[0, 0, 1, 2]], roster, awards), "REPEATED_PERSON"),
        (
            (first.drop(columns="full_benefit"), roster, awards),
            "WRONG_COLUMNS",
        ),
        ((first, roster.drop(columns="weight"), awards), "WRONG_COLUMNS"),
        ((first, roster, awards.iloc[[0, 0]]), "REPEATED_KEY"),
    ):
        with pytest.raises(JoinedRunError) as caught:
            opening_records(*wrong, law=LAW, increases=TWO)
        assert caught.value.code == code


def test_two_tables_that_say_different_things_of_the_same_people():
    first, roster, awards = tables(
        [EARLY, LATE, converted((1957, 8, 2), (2015, 3), 1500.0)]
    )
    more = ["year", "birth_year", "weight"]
    first = first.assign(**{name: roster[name] for name in more})
    ask = {"law": LAW, "increases": TWO}
    shuffled = first.iloc[::-1]
    assert len(opening_records(shuffled, roster, awards, **ask).records) == 3
    # The table of a year later, with its amounts, would pass otherwise.
    later = first.assign(year=2025)
    later[["full_benefit", "monthly_retirement"]] *= 1.02
    other = first.assign(weight=[100.1, 100.2, 100.1])
    never = first.assign(di_conversion_year=pd.array([pd.NA] * 3, "Int64"))
    for wrong, detail in (
        (later, "year: 3 people"),
        (other, "weight: 1 people"),
        (never, "di_conversion_year: 1 people"),
        (first.assign(birth_year=1950), "birth_year: 2 people"),
    ):
        with pytest.raises(JoinedRunError) as caught:
            opening_records(wrong, roster, awards, **ask)
        assert caught.value.code == "TABLES_DISAGREE"
        assert caught.value.detail == detail


def stopped(code, function, *arguments, **named):
    with pytest.raises(JoinedRunError) as caught:
        function(*arguments, **named)
    assert caught.value.code == code, str(caught.value)
    return caught.value.detail


def test_a_first_table_of_other_types():
    # A table that isn't one, an id of 1.0, a factor as text, a missing
    # amount as None, a year as text, a column that stands there twice.
    first, roster, awards = tables([EARLY, LATE])
    ask = {"law": LAW, "increases": TWO}
    text = first["claim_factor"].astype("str")
    unknown = first["monthly_disability"].astype("object").mask([True, False])
    for wrong, named in (
        (None, "table"),
        ([], "table"),
        (first.astype({"person_id": "float64"}), "person_id"),
        (first.astype({"person_id": "object"}), "person_id"),
        (first.assign(claim_factor=text), "claim_factor"),
        (first.assign(monthly_disability=unknown), "monthly_disability"),
        (first.astype({"full_benefit": "float32"}), "full_benefit"),
        (first.assign(year="2024"), "year"),
        (first.assign(weight=100), "weight"),
        (pd.concat([first, first[["claim_factor"]]], axis=1), "claim_factor"),
        # Text, and numbers, aren't an answer to a question of yes or no.
        (first.assign(cut_by_earnings_test="False"), "cut_by_earnings_test"),
        (first.assign(cut_by_earnings_test=0.0), "cut_by_earnings_test"),
    ):
        found = stopped(
            "WRONG_COLUMNS", opening_records, wrong, roster, awards, **ask
        )
        assert named in found
    for wrong in (None, []):
        for given in ((first, wrong, awards), (first, roster, wrong)):
            stopped("WRONG_COLUMNS", opening_records, *given, **ask)


def test_labels_of_rows_do_not_matter_and_nothing_is_changed():
    given = tables([EARLY, LATE, disabled(MAY_1980, (2022, 9), 1667.0)])
    ask = {"law": LAW, "increases": TWO}
    found = opening_records(*given, **ask)
    first, roster, awards = given
    odd = (
        first.set_index("person_id", drop=False),
        roster.set_axis([0, 0, 0]),
        awards.set_index("person_id", drop=False),
    )
    copies = [table.copy() for table in odd]
    again = opening_records(*odd, **ask)
    for name in ("records", "file_amounts", "counts"):
        pd.testing.assert_frame_equal(
            getattr(found, name), getattr(again, name)
        )
    for now, then in zip(odd, copies, strict=True):
        pd.testing.assert_frame_equal(now, then)


def test_an_award_before_the_birth():
    # 2022 is a year, not a month; it would pass for an award of year 168.
    for month in (2022, 0, month_index(1980, 4)):
        who = disabled(MAY_1980, None, 1667.0) | {"award": month}
        found = refused("AWARD_BEFORE_BIRTH", LATE, who)
        assert found == "AWARD_BEFORE_BIRTH: 1 people"
    who = disabled(MAY_1980, (1980, 5), 1667.0)
    assert only(opened(who).file_amounts)["reason"] == (
        "disabled_before_july_1980"
    )


#: Who gets no record whatever the award's month is, or has no use for it.
WITHOUT_USE = {
    "cut": disabled(MAY_1980, None, 1667.0, cut=True),
    "two amounts": TWO_AMOUNTS | {"born": date(*MAY_1980)},
    "converted and cut": converted(MAY_1980, None, 900.0, cut=True),
    "none": person("none", MAY_1980),
}


@pytest.mark.parametrize("who", WITHOUT_USE.values(), ids=WITHOUT_USE)
def test_the_dates_of_an_award_are_checked_for_everybody(who):
    for code, month in (
        ("AWARD_BEFORE_BIRTH", (1980, 4)),
        ("AWARD_AFTER_THE_FILE", (2024, 12)),
    ):
        wrong = who | {"award": month_index(*month)}
        assert refused(code, wrong, LATE, wrong) == f"{code}: 2 people"
    for month in ((1980, 5), (2022, 9), (2024, 11)):
        opened(who | {"award": month_index(*month)}, LATE)


def test_the_dates_of_an_award_of_somebody_eligible_before_1983():
    who = converted(BEFORE_1983, None, 800.0, year=1985)
    retiree = retired(BEFORE_1983, 780, 800.0, 1.0)
    for code, month in (
        ("AWARD_BEFORE_BIRTH", (1920, 11)),
        # 65 on 30 December 1985.
        ("AWARD_AFTER_FULL_AGE", (1985, 12)),
        ("AWARD_AFTER_THE_FILE", (2024, 12)),
    ):
        for case in (who, retiree):
            wrong = case | {"award": month_index(*month)}
            assert refused(code, wrong, LATE) == f"{code}: 1 people"
    wrong = who | {"award": month_index(1986, 1)}
    refused("AWARD_AFTER_CONVERSION", wrong)
    good = who | {"award": month_index(1985, 11)}
    assert only(opened(good).file_amounts)["reason"] == "eligible_before_1983"


@pytest.mark.parametrize(
    ("born", "month"),
    [
        # 66 years and 6 months for births of 1957.
        ((1957, 8, 2), (2024, 2)),
        ((1957, 8, 31), (2024, 2)),
        # The day before the birthday counts.
        ((1957, 8, 1), (2024, 1)),
        # 1 January belongs to the cohort of the year before: 66 and 4.
        ((1957, 1, 1), (2023, 4)),
    ],
)
def test_an_award_at_or_after_full_retirement_age(born, month):
    reached = month_index(*month)
    for make in (disabled, converted):
        for award in (reached, reached + 1):
            who = make(born, None, 1500.0) | {"award": award}
            found = refused("AWARD_AFTER_FULL_AGE", who, LATE, who)
            assert found == "AWARD_AFTER_FULL_AGE: 2 people"
        who = make(born, None, 1500.0) | {"award": reached - 1}
        assert only(opened(who).records)["first_month"] == reached - 1


def test_an_award_month_in_another_year_than_the_rosters():
    # September 2022, but the roster says 2021 or 2023.
    who = disabled(MAY_1980, (2022, 9), 1667.0)
    for year in (2021, 2023):
        found = refused(
            "AWARD_YEAR_DISAGREES", LATE, who, who | {"award_year": year}
        )
        assert found == "AWARD_YEAR_DISAGREES: 1 people"
    # A year ends with its December. August 2022 is five months before
    # January 2023.
    for month, year in (((2022, 12), 2022), ((2023, 1), 2023)):
        who = disabled(MAY_1980, month, 1667.0, award_year=year)
        record = only(opened(who).records)
        assert record["first_month"] == month_index(*month)
        assert record["eligibility_dimes"] == 16024
        for other in (year - 1, year + 1):
            refused("AWARD_YEAR_DISAGREES", who | {"award_year": other})


def test_the_award_year_of_a_converted_worker_and_of_an_unused_award():
    was = converted((1957, 8, 2), (2015, 3), 1500.0, award_year=2014)
    unused = EARLY | {"award": month_index(2009, 5), "award_year": 2010}
    found = refused("AWARD_YEAR_DISAGREES", was, unused, LATE)
    assert found == "AWARD_YEAR_DISAGREES: 2 people"
    record = only(opened(unused | {"award_year": 2009}).records)
    pd.testing.assert_series_equal(record, only(opened(EARLY).records))


def test_a_missing_award_year_isnt_only_asked_of_who_is_paid_on_it():
    unused = EARLY | {"award": month_index(2009, 5), "award_year": None}
    found = refused("AWARD_YEAR_MISSING", unused, LATE)
    assert found == "AWARD_YEAR_MISSING: 1 people"


def test_an_award_after_the_conversion():
    # A benefit can begin and convert in one year, but not the other way
    # round.
    born = (1957, 8, 2)
    assert len(opened(converted(born, (2024, 1), 1500.0)).records) == 1
    late = converted(born, (2024, 1), 1500.0, year=2023)
    found = refused("AWARD_AFTER_CONVERSION", late, LATE)
    assert found == "AWARD_AFTER_CONVERSION: 1 people"


@pytest.mark.parametrize("kind", ["object", "str", "string"])
def test_a_missing_kind_of_worker_in_every_text_type(kind):
    first, roster, awards = tables([EARLY, LATE])
    ask = {"law": LAW, "increases": TWO}
    good = first.astype({"worker_type": kind})
    assert len(opening_records(good, roster, awards, **ask).records) == 2
    words = pd.array(["retired_worker", None], dtype=kind)
    wrong = first.assign(worker_type=words)
    found = stopped(
        "WORKER_TYPE_DISAGREES", opening_records, wrong, roster, awards, **ask
    )
    assert found == "WORKER_TYPE_DISAGREES: 1 people"


def test_a_law_that_isnt_one_or_doesnt_know_the_births():
    record = only(opened(EARLY).records)
    for law in (None, {}, LAW.nawi):
        stopped("NOT_A_LAW", opened, law=law)
        ask = {"law": law, "increases": TWO}
        stopped("NOT_A_LAW", most_below, record, 0.8, 2024, **ask)
    later = replace(LAW, fra_months_by_birth_year=[(1950, 792)])
    no_credit = replace(LAW, delayed_credit_by_birth_year=[])
    no_wages = replace(LAW, nawi={2000: 1000.0})
    for who, law, year in (
        (EARLY, later, "1949"),
        (LATE, no_credit, "1950"),
    ):
        assert year in stopped("LAW_LACKS_A_YEAR", opened, who, law=law)
        record = only(opened(who).records)
        factor = who["claim_factor"]
        for lacking in (law, no_wages):
            ask = {"law": lacking, "increases": TWO}
            stopped(
                "LAW_LACKS_A_YEAR", most_below, record, factor, 2024, **ask
            )
    who = disabled(MAY_1980, (2022, 9), 1667.0)
    stopped("REFUSED_BY_THE_RULES", opened, who, law=no_wages)
    wrong = replace(LAW, early_monthly_rates=(0.01, 0.01))
    stopped("REFUSED_BY_THE_RULES", opened, EARLY, law=wrong)


@pytest.mark.parametrize(
    "wrong",
    [
        {"fra_months_by_birth_year": [1900]},
        {"delayed_credit_by_birth_year": [(1900,)]},
        {"nawi": None},
    ],
    ids=["ages", "credits", "wages"],
)
def test_a_law_whose_figures_cant_be_read(wrong):
    # It's refused even if nobody is there to need the figures.
    law = replace(LAW, **wrong)
    for people in ([], [LATE], [disabled(MAY_1980, (2022, 9), 1667.0)]):
        stopped("REFUSED_BY_THE_RULES", opened, *people, law=law)
    record = only(opened(LATE).records)
    ask = {"law": law, "increases": TWO}
    stopped("REFUSED_BY_THE_RULES", most_below, record, 1.32, 2024, **ask)


def test_a_full_retirement_age_of_68():
    # 72 months early: 1 - 36 x 5/900 - 36 x 5/1200 = 0.65, and 0.65 x 1,500
    # = 975. A dime more gives 975.065.
    law = replace(LAW, fra_months_by_birth_year=[(1900, 792), (1960, 816)])
    # 36 x 0.00555556 + 36 x 0.00416667 = 0.35000028.
    written = retired_worker_claim_factor(744, 1962, law)
    assert abs(written - 0.64999972) < 1e-15
    who = retired((1962, 11, 2), 744, 1500.0, written)
    record = only(opened(who, law=law).records)
    assert (record["reduction_months"], record["credit_months"]) == (72, 0)
    limit = most_below(record, 0.65, 2024, law=law, increases=TWO)
    assert limit == Fraction("0.065")


class ChangesItsMind(dict):
    """Increases that are 2 percent when first asked for, and then 1."""

    def __init__(self, given):
        super().__init__(given)
        self.asked = set()

    def __getitem__(self, year):
        found = 1 if year in self.asked else 2
        self.asked.add(year)
        return found


def test_each_increase_is_asked_for_once():
    found = opened(EARLY, EARLY, increases=ChangesItsMind(TWO))
    assert found.records["eligibility_dimes"].tolist() == [15466, 15466]
    record = found.records.iloc[0]
    limit = most_below(
        record, 0.8, 2024, law=LAW, increases=ChangesItsMind(TWO)
    )
    assert limit == Fraction("0.08")
    # Without them there's no answer, not even for nobody.
    for wrong in (None, [2, 2]):
        stopped("NOT_A_MAPPING", opened, increases=wrong)
        ask = {"law": LAW, "increases": wrong}
        stopped("NOT_A_MAPPING", most_below, record, 0.8, 2024, **ask)


def test_a_conversion_after_2024_hasnt_happened():
    who = converted((1958, 8, 2), (2015, 3), 1500.0, year=2025)
    found = refused("WORKER_TYPE_DISAGREES", who)
    assert found == "WORKER_TYPE_DISAGREES: 1 people"


def test_increases_come_in_an_order():
    for good in (
        (3, 2),
        [3, 2],
        iter([3, 2]),
        {2023: 3, 2024: 2}.values(),
        np.array([3, 2]),
    ):
        # 13.20 x 1.03 = 13.596 and 13.50 x 1.02 = 13.77; the other way
        # round it's 13.80.
        assert raised(Fraction("13.2"), good) == Fraction("13.7")
    table = pd.DataFrame({3: [2020], 2: [2021]})
    for wrong in (
        None,
        2,
        "22",
        b"\x03\x02",
        {3, 2},
        {3: 2020, 2: 2021},
        table,
        np.array(2),
        np.array([[3, 2]]),
    ):
        stopped("NOT_IN_ORDER", raised, 1000, wrong)


def test_a_record_that_most_below_cant_take():
    record = only(opened(EARLY).records)
    ask = {"law": LAW, "increases": TWO}
    cells = record.to_dict()
    assert most_below(cells, 0.8, 2024, **ask) == Fraction("0.08")
    for factor in (0, -1, 1.0, 0.5, 0.8 + 2e-9):
        stopped("FACTOR_DISAGREES", most_below, record, factor, 2024, **ask)
    both = cells | {"credit_months": 5}
    stopped("FACTOR_DISAGREES", most_below, both, 0.8, 2024, **ask)
    whole = cells | {"reduction_months": 0}
    assert most_below(whole, 1, 2024, **ask) == Fraction("0.1")
    for kind in ("widow", "survivor", None, pd.NA):
        wrong = cells | {"kind": kind}
        stopped("BAD_WORD", most_below, wrong, 0.8, 2024, **ask)
    late = cells | {"eligibility_year": 2025}
    stopped("ELIGIBLE_AFTER_THE_FILE", most_below, late, 0.8, 2024, **ask)
    for name in ("kind", "aime", "eligibility_dimes", "reduction_months"):
        lacking = record.drop(name)
        found = stopped("WRONG_COLUMNS", most_below, lacking, 0.8, 2024, **ask)
        assert name in found
    stopped("WRONG_COLUMNS", most_below, None, 0.8, 2024, **ask)


def test_cells_of_a_record_that_most_below_cant_read():
    record = only(opened(EARLY).records)
    ask = {"law": LAW, "increases": TWO | dict.fromkeys(range(1975, 1983), 2)}
    cells = record.to_dict()
    for missing in (None, pd.NA, float("nan")):
        more = {"aime": missing, "first_disability_month": missing}
        assert most_below(cells | more, 0.8, 2024, **ask) == Fraction("0.08")
    for name in ("aime", "first_disability_month"):
        for cell in ([1, 2], pd.NaT, "1", True, 1.0):
            wrong = cells | {name: cell}
            stopped("NOT_A_WHOLE_NUMBER", most_below, wrong, 0.8, 2024, **ask)
        twice = pd.concat([record, record[[name]]])
        stopped("NOT_A_WHOLE_NUMBER", most_below, twice, 0.8, 2024, **ask)


def test_a_record_that_the_payment_rules_refuse():
    cells = only(opened(EARLY).records).to_dict()
    ask = {"law": LAW, "increases": TWO | dict.fromkeys(range(1975, 1983), 2)}
    whole = cells | {"reduction_months": 0}
    disability = whole | {"kind": "disability", "aime": 3000}
    june_1980 = month_index(1980, 6)
    # The rules credit the months late to the amount after the cut, so 36
    # months early and 5 late give 0.8 x (1 + 1/30) and not 0.8 + 1/30.
    both = cells | {"credit_months": 5}
    stopped("EARLY_AND_LATE", most_below, both, Fraction(5, 6), 2024, **ask)
    # The wrong sign; 60 months late; first eligible in 1982; a disability
    # without pay, without a month, with months early, and one before July
    # 1980.
    for wrong, factor in (
        (cells | {"reduction_months": -1}, 1),
        (whole | {"credit_months": -3}, 0.98),
        (whole | {"credit_months": 60}, 1.4),
        (whole | {"eligibility_year": 1982}, 1),
        (disability | {"first_disability_month": 24_000, "aime": None}, 1),
        (disability, 1),
        (
            disability
            | {"first_disability_month": 24_000}
            | {"reduction_months": 36},
            0.8,
        ),
        (disability | {"first_disability_month": june_1980}, 1),
    ):
        stopped("REFUSED_BY_THE_RULES", most_below, wrong, factor, 2024, **ask)
    good = disability | {"first_disability_month": june_1980 + 1}
    assert most_below(good, 1, 2024, **ask) == Fraction("0.1")


def test_amounts_and_years_that_cant_be():
    for code, function, arguments in (
        ("AMOUNT_BELOW_ZERO", eligibility_amount, (-0.1, 2020, TWO)),
        ("AMOUNT_BELOW_ZERO", average_pay_behind, (-1, (1000, 6000))),
        ("AMOUNT_BELOW_ZERO", raised, (-0.1, [2])),
        ("NOT_IN_DIMES", raised, (0.05, [2])),
        ("REFUSED_BY_THE_RULES", average_pay_behind, (900, (6000, 1000))),
        ("REFUSED_BY_THE_RULES", average_pay_behind, (900, None)),
        ("NOT_A_NUMBER", eligibility_amount, (float("nan"), 2020, TWO)),
        ("ELIGIBLE_AFTER_THE_FILE", eligibility_amount, (10, 2025, TWO)),
    ):
        with pytest.raises(JoinedRunError) as caught:
            function(*arguments)
        assert caught.value.code == code
    record = only(opened(EARLY).records)
    with pytest.raises(JoinedRunError, match="WRONG_YEAR"):
        most_below(record, 0.8, 2023, law=LAW, increases=TWO)
    # Nothing is an amount too.
    assert eligibility_amount(0, 2020, TWO) == raised(0, [2]) == 0
    assert average_pay_behind(0, (1000, 6000)) == 0


# Drawn workers


def share(months, cohort):
    """The exact factor of a claim, worked out here.

    Credits stop after 48 months, as in the stored law.
    """
    gap = min(months - LAW.fra_months(cohort), 48)
    if gap > 0:
        rate = Fraction(repr(LAW.delayed_credit_annual_rate(cohort)))
        return 1 + gap * rate / 12
    first, later = min(-gap, 36), max(-gap - 36, 0)
    return 1 - Fraction(5 * first, 900) - Fraction(5 * later, 1200)


LAST = month_index(2024, 11)


def drawn(draw):
    """Somebody with an own amount, and the exact factor and cohort."""
    kind = draw.choice(["retired"] * 3 + ["disabled", "converted", "early"])
    full = draw.randint(10_000, 450_000) / 100
    day, month = draw.randint(1, 28), draw.randint(1, 12)
    weight = draw.randint(1, 10**7) / 10**4
    if kind == "early":
        own = person("retirement_before_62", (1970, month, day), own=full)
        return own | {"weight": weight}, None, None
    if kind == "retired":
        born = date(draw.randint(1919, 1961), month, day)
        cohort = cohort_year(born)
        least = 744 + (month_reached(born, 744) < first_full_month(born, 744))
        # 70 at most, and claimed by November 2024.
        most = min(840, LAST - month_reached(born, 0))
        months = draw.randint(least, most)
        factor = retired_worker_claim_factor(months, cohort, LAW)
        born = (born.year, month, day)
        who = retired(born, months, full, factor, weight=weight)
        return who, share(months, cohort), cohort
    old = kind == "converted"
    born = (draw.randint(1945, 1957) if old else draw.randint(1959, 2000),)
    born = (*born, month, day)
    award = draw.randint(born[0] + 22, min(born[0] + 64, 2024))
    award = (award, draw.randint(1, 11 if award == 2024 else 12))
    make = converted if old else disabled
    who = make(born, award, full, weight=weight)
    return who, Fraction(1), cohort_year(date(*born))


@pytest.fixture(scope="module")
def two_thousand():
    draw = random.Random(20241225)
    increases = {y: draw.randint(0, 90) / 10 for y in range(1983, 2027)}
    people = [drawn(draw) for _ in range(2000)]
    parts = tables([who for who, _, _ in people])
    found = opening_records(*parts, law=LAW, increases=increases)
    return people, parts, increases, found


def test_going_back_and_forth_for_drawn_workers(two_thousand):
    people, _, increases, found = two_thousand
    assert len(found.records) > 1500
    widest = 0
    for _, record in found.records.iterrows():
        who, exact, cohort = people[record["worker_id"] - 1]
        full = Fraction(repr(who["full_benefit"]))
        first = record["eligibility_year"]
        before = [increases[y] for y in range(first, 2024)]
        amount = Fraction(record["eligibility_dimes"], 10)
        assert raised(amount, before) <= full
        assert full < raised(amount + Fraction(1, 10), before)
        factor = Fraction(repr(who["claim_factor"]))
        shares = {y: as_share(p) for y, p in increases.items()}
        for year in range(2024, 2028):
            dollars = int(paid(record, year, increases, cohort))
            limit = most_below(
                record, factor, year, law=LAW, increases=increases
            )
            # A factor made from stored rates can be too small, and then the
            # payment can lie above the amount, by less than a cent.
            least = full * (factor - exact)
            assert -0.01 < least <= full * factor - dollars < limit
            widest = max(widest, full * factor - dollars)
            # The starting stock's own way from the eligibility amount.
            assert dollars == benefit_from_pia(
                amount,
                cola_rates=shares,
                eligibility_year=int(first),
                payment_year=year,
                claim_factor=exact,
                statutory_rounding=True,
            )
            if year < 2027:
                full *= 1 + as_share(increases[year])
    assert widest > 1  # No fixed limit of a dollar would do.


@pytest.mark.parametrize(
    "rates",
    [LAW.early_monthly_rates, (5 / 900, 5 / 1200)],
    ids=["stored", "exact"],
)
def test_whole_dimes_come_back_from_a_division_in_floating_point(rates):
    draw = random.Random(480)
    law = replace(LAW, early_monthly_rates=rates)
    increases = {y: draw.randint(0, 90) / 10 for y in range(1983, 2027)}
    people, right, lost = [], [], 0
    for number in range(2000):
        # Every month from 62 to 70 comes up at least 20 times.
        months = 744 + number % 97
        birth = draw.randint(month_index(1943, 1), LAST - months)
        year, month = birth // 12, birth % 12 + 1
        # Only those born on the 2nd can be paid for the month of 744. The
        # 1st is left out, because its month is the one before.
        born = (year, month, 2 if months == 744 else draw.randint(2, 28))
        dimes = draw.randint(1000, 40_000)
        before = [increases[y] for y in range(year + 62, 2024)]
        full = raised(Fraction(dimes, 10), before)
        own = float(full * share(months, year))
        factor = retired_worker_claim_factor(months, year, law)
        divided = own / factor
        lost += Fraction(repr(divided)) < full
        people.append(retired(born, months, divided, factor, own=own))
        right.append(dimes)
    assert lost > 100
    found = opened(*people, increases=increases, law=law)
    assert found.records["eligibility_dimes"].tolist() == right


def test_everybody_once_in_any_order(two_thousand):
    people, parts, increases, found = two_thousand
    everybody = [
        *found.records["worker_id"],
        *found.file_amounts["person_id"],
    ]
    assert sorted(everybody) == list(range(1, len(people) + 1))
    check_rows("records", found.records)
    check_rows("file_amounts", found.file_amounts)
    shuffled = (part.sample(frac=1, random_state=3) for part in parts)
    again = opening_records(*shuffled, law=LAW, increases=increases)
    for name in ("records", "file_amounts", "counts"):
        pd.testing.assert_frame_equal(
            getattr(found, name), getattr(again, name)
        )


# The invented file


def test_the_invented_file(monkeypatch):
    pytest.importorskip("populace_dynamics.from_2024")
    scripts = Path(__file__).parents[2] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    invented = pytest.importorskip("joined_run.invented_opening")
    from joined_run_invented.families import todays_law as made_up_law

    law = made_up_law()
    start = invented.invented_opening(60, 10, law, plans_through=2027)
    found = opening_records(
        start.first_table,
        start.roster,
        start.awards,
        law=law,
        increases=TWO | dict.fromkeys(range(1951, 1983), 2),
    )
    records = found.records
    assert len(records) == 26
    assert records["eligibility_dimes"].sum() == 392_407
    assert records["reduction_months"].sum() == 526
    assert records["credit_months"].sum() == 242
    assert found.file_amounts.empty
