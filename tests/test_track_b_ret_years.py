"""The earnings test through a projection, on invented families only.

The amounts in these cases were worked out by hand from the law and from
SSA's published exempt amounts. ``cut``, which prices a benefit, and
``second_calculation`` are the tests' own arithmetic.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from fractions import Fraction as F
from math import ceil, floor

import numpy as np
import pytest

from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.track_b import ret_years as y
from populace_dynamics.track_b.arf import (
    ARFBenefitKind,
    ARFClaim,
    ARFUnsupportedReason,
)
from populace_dynamics.track_b.gross_benefits import (
    InvalidFamilyInput,
    UnsupportedReason,
    YearMonth,
)
from populace_dynamics.track_b.ret_grace import (
    BenefitType,
    GraceMonth,
    GraceYearState,
    TerminationEvent,
    grace_year,
)
from populace_dynamics.track_b.ret_ledger import (
    MonthlyLimitPolicy,
    NESEProrationPolicy,
    RecordKind,
    RecordYear,
    RETBeneficiary,
    RETFamilyMonth,
    WorkEarnings,
)
from populace_dynamics.track_b.ret_params import (
    ParameterValue,
    ProjectionInputs,
    SourcePin,
    load_ret_parameters,
)
from tests.track_b_gross_benefit_support import computed_refusal, ssa_params

SSA = ssa_params()
RET = load_ret_parameters()
RIB, SPOUSE, WIDOW = (
    ARFBenefitKind.RIB,
    ARFBenefitKind.SPOUSE,
    ARFBenefitKind.WIDOW,
)
KINDS = {
    BenefitType.RIB: RIB,
    BenefitType.SPOUSE: SPOUSE,
    BenefitType.DIVORCED_SPOUSE: SPOUSE,
    BenefitType.WIDOW: WIDOW,
}
SETTINGS = {
    "key": "family",
    "weight": 1,
    "ret_parameters": RET,
    "ssa_parameters": SSA,
}
NEVER = (9999, 12)
#: Full retirement age in months by birth year (42 U.S.C. 416(l)).
RETIREMENT_AGE = {
    1911: 780,
    1936: 780,
    1955: 794,
    1956: 796,
    1957: 798,
    1958: 800,
    1959: 802,
    1960: 804,
    1962: 804,
    1980: 804,
    2003: 804,
    2006: 804,
    2012: 804,
}
#: Yearly exempt amounts as SSA published them, typed in from ret_v1.yaml:
#: the usual one and the one for the year of full retirement age.
EXEMPT = {
    2021: (18960, 50520),
    2022: (19560, 51960),
    2023: (21240, 56520),
    2024: (22320, 59520),
    2025: (23400, 62160),
    2026: (24480, 65160),
}


def index(year, month):
    return 12 * year + month - 1


def retirement_month(birth):
    """Full retirement age in the old-age sense; no birth on a 1st here."""
    return index(birth.year, birth.month) + RETIREMENT_AGE[birth.year]


def cut(kind, amount, months, span=84):
    """A benefit reduced for age, by the law's fractions."""
    if kind is WIDOW:
        return amount - F(ceil(amount * months * F(285, 1000) / span * 10), 10)
    early = F(1, 180) if kind is RIB else F(1, 144)
    share = min(months, 36) * early + max(0, months - 36) * F(1, 240)
    return F(floor(amount * (1 - share) * 10), 10)


def pay(amount, first=1, last=12):
    """The same pay in each month from ``first`` to ``last``."""
    return tuple(amount if first <= m <= last else 0 for m in range(1, 13))


@dataclass(frozen=True)
class Benefit:
    type: BenefitType
    first: tuple[int, int]
    original: object
    last: tuple[int, int] = NEVER
    reduced: bool = True
    span: int = 84


@dataclass(frozen=True)
class Member:
    name: str
    birth: date
    benefits: tuple[Benefit, ...]
    pay: dict = field(default_factory=dict)
    two_records: tuple[int, ...] = ()
    dies: tuple[int, int] | None = None

    def in_year(self, year):
        return [
            b
            for b in self.benefits
            if index(*b.first) <= index(year, 12)
            and index(*b.last) >= index(year, 1)
        ]


def beneficiary(member, year, months):
    """The member's rates that follow from the months of reduction in force."""
    types = [member.benefits[0].type] * 12
    entitled, gross, original = set(), [F(0)] * 12, [F(0)] * 12
    for benefit in member.in_year(year):
        kind = KINDS.get(benefit.type)
        for m in range(1, 13):
            if (
                not index(*benefit.first)
                <= index(year, m)
                <= index(*benefit.last)
            ):
                continue
            entitled.add(m)
            types[m - 1] = benefit.type
            original[m - 1] = F(benefit.original)
            numbers = months.get((member.name, kind))
            gross[m - 1] = (
                cut(kind, F(benefit.original), numbers[m - 1], benefit.span)
                if numbers
                else F(benefit.original)
            )
    after = retirement_month(member.birth) - index(year, 1)
    return RETBeneficiary(
        member.name,
        tuple(types),
        frozenset(entitled),
        tuple(gross),
        tuple(original),
        WorkEarnings(tuple(F(v) for v in member.pay.get(year, pay(0)))),
        fra_month=None if after > 11 else 0 if after < 0 else after + 1,
        two_record_entitlement=year in member.two_records,
        death_month=(
            member.dies[1]
            if member.dies is not None and member.dies[0] == year
            else None
        ),
    )


def claims_of(members, year, **changes):
    return {
        (m.name, KINDS[b.type]): (
            ARFClaim(
                KINDS[b.type],
                m.birth,
                YearMonth(*b.first),
                F(b.original),
                **changes,
            )
            if b.reduced
            else None
        )
        for m in members
        for b in m.in_year(year)
        if b.type in KINDS
    }


def family_year(
    year,
    members,
    joining=None,
    *,
    calls=None,
    edit=lambda record: record,
    endings=None,
    maximum_stated=True,
    **changes,
):
    """One year of an invented family; the first member is the worker.

    A first member without an old-age or disability benefit, or dead before
    the year, leaves a record of a deceased worker.
    """
    head = members[0]
    living = head.benefits[0].type in (BenefitType.RIB, BenefitType.DIB) and (
        head.dies is None or head.dies[0] >= year
    )

    def price(months):
        if calls is not None:
            calls.append((year, months))
        alive = [m for m in members if m.dies is None or m.dies[0] >= year]
        return edit(
            RecordYear(
                year,
                head.name if living else "deceased worker",
                RecordKind.RETIREMENT if living else RecordKind.DECEASED,
                tuple(beneficiary(m, year, months) for m in alive),
            )
        )

    return y.FamilyYear(
        year,
        price,
        claims_of(members, year, **changes),
        joining or {},
        endings or {},
        family_maximum_stated=maximum_stated,
    )


def run(
    members,
    years,
    *,
    grace=GraceYearState(),  # noqa: B008
    lost=None,
    weight=1,
    ret=RET,
    policies=None,
    **options,
):
    """Everybody joins in the first year, with the same earlier grace state."""
    years = list(years)
    joining = {
        m.name: y.Joining(m.birth, grace, (lost or {}).get(m.name, {}))
        for m in members
    }
    return y.run_years(
        y.FamilyState(years[0] - 1, {}, {}),
        [
            family_year(
                year, members, joining if year == years[0] else None, **options
            )
            for year in years
        ],
        key="family",
        weight=weight,
        ret_parameters=ret,
        ssa_parameters=SSA,
        **(policies or {}),
    )


def through(year):
    """Exempt amounts after 2026 from invented wage and price growth."""
    source = (
        SourcePin(
            "https://example.org/invented", "2026-01-01T00:00:00Z", "0" * 64
        ),
    )
    inputs = ProjectionInputs(
        "invented",
        {
            2024 + n: ParameterValue(70000 + 2500 * n, "projected", source)
            for n in range(1, 10)
        },
        {
            2025 + n: ParameterValue("2.5", "projected", source)
            for n in range(1, 10)
        },
    )
    return RET.project_through(year, inputs, permitted_vintage="invented")


def withheld(results, name):
    """What the test took, by month, without the months that lost nothing."""
    return {
        month.as_tuple(): amount
        for result in results
        for month, amount in y.own_withheld(result, name).items()
        if amount
    }


def rate(results, name, year, month):
    ledger = next(r.ledger for r in results if r.year == year)
    return next(
        row.gross
        for row in ledger.months
        if (row.beneficiary_id, row.month) == (name, month)
    )


def raises(results):
    return [
        (r.person_id, r.kind, r.month.as_tuple(), r.outcome.benefits.benefit)
        for result in results
        for r in result.raises
    ]


def reasons(results):
    return {r.year: r.reason for r in results}


def edited(**changes):
    """An edit of the one beneficiary on the record."""

    def edit(record):
        return replace(
            record,
            beneficiaries=(replace(record.beneficiaries[0], **changes),),
        )

    return edit


# --- Rosa: one worker -------------------------------------------------------

ROSA = Member(
    "rosa",
    date(1958, 3, 10),
    (Benefit(BenefitType.RIB, (2021, 11), 2000),),
    {
        2021: pay(5000, 1, 10),
        2022: pay(2200),
        2023: pay(5000, 7, 12),
        2024: pay(7000),
    },
)
ROSA_WITHHELD = {
    (2022, 1): 1600,
    (2022, 2): 1600,
    (2022, 3): 220,
    (2023, 1): 1600,
    (2023, 2): 1600,
    (2023, 3): 1180,
    (2024, 1): 1600,
    (2024, 2): 1600,
    (2024, 3): 293,
}


def test_rosa_loses_nine_months_and_gets_1700_from_november_2024():
    calls = []
    results = run([ROSA], range(2021, 2026), calls=calls)
    assert reasons(results) == dict.fromkeys(range(2021, 2026))
    assert [r.ledger.workers[0].excess for r in results] == [
        15520,
        3420,
        4380,
        3493,
        0,
    ]
    assert withheld(results, "rosa") == ROSA_WITHHELD
    assert raises(results) == [("rosa", RIB, (2024, 11), 1700)]
    assert rate(results, "rosa", 2024, 10) == 1600
    assert rate(results, "rosa", 2024, 11) == 1700
    assert rate(results, "rosa", 2025, 1) == 1700
    prices = Counter(year for year, _ in calls)
    assert prices == {2021: 1, 2022: 1, 2023: 1, 2024: 2, 2025: 1}
    months = [table["rosa", RIB] for year, table in calls if year >= 2024]
    assert months == [(36,) * 12, (36,) * 10 + (27,) * 2, (27,) * 12]
    lost = results[-1].state.people["rosa"].lost[RIB]
    assert {m.as_tuple() for m in lost.full | lost.partial} == set(
        ROSA_WITHHELD
    )
    assert {m.as_tuple() for m in lost.partial} == {
        (2022, 3),
        (2023, 3),
        (2024, 3),
    }
    assert not lost.unknown


def test_a_year_without_work_settles_an_unknown_grace_year():
    known = run([ROSA], range(2021, 2026))
    rested = replace(ROSA, pay={**ROSA.pay, 2021: pay(0)})
    unknown = run([rested], range(2021, 2026), grace=None)
    assert unknown[0].reason is None
    assert unknown[0].state.people["rosa"].grace.last_met_year == 2021
    assert withheld(unknown, "rosa") == ROSA_WITHHELD
    assert raises(unknown) == raises(known)
    assert [r.ledger for r in unknown[1:]] == [r.ledger for r in known[1:]]


def test_excess_pay_with_an_unknown_grace_year_is_refused():
    results = run([ROSA], [2021, 2022], grace=None)
    assert reasons(results)[2021] == "grace_history_unknown"
    # In a year with no quiet month, the grace year can't matter.
    busy = replace(ROSA, pay={2021: pay(5000), 2022: pay(2200)})
    results = run([busy], [2021, 2022], grace=None)
    assert reasons(results) == {2021: None, 2022: None}
    assert results[-1].state.people["rosa"].grace is None


USED_IN_2021 = grace_year(
    2021,
    GraceYearState(),
    [GraceMonth({BenefitType.RIB}, {BenefitType.RIB}, True)] * 12,
).next_state


def test_an_unknown_grace_year_refuses_only_a_year_that_turns_on_it():
    """The end of Mia's benefit protects January to June by itself."""
    ends = {"mia": [TerminationEvent(6, BenefitType.MOTHER_FATHER)]}
    unknown = mia_s_2022(ends, grace=None)
    known = mia_s_2022(ends)
    assert unknown.reason is None
    assert unknown.ledger.months == known.ledger.months
    assert sum(y.own_withheld(unknown, "mia").values()) == 0
    assert unknown.state.people["mia"].grace is None
    assert unknown.grace_unknown == ("mia",)
    assert known.grace_unknown == ()
    # Without the event her quiet months are safe in a grace year only.
    refused = mia_s_2022({"mia": []}, grace=None)
    assert refused.reason == "grace_history_unknown"
    assert refused.grace_unknown == ("kid", "mia")


@pytest.mark.parametrize(
    ("paid", "answered"),
    [
        # 720 of excess comes out of January, a month with work. Quiet
        # months from February on would be safe, but nothing reaches them.
        ((23760, *[0] * 11), True),
        # 720 of excess reaches January, which is quiet.
        ((0, 23760, *[0] * 10), False),
        # 1,820 of excess takes January's 1,400 and 420 of February's. That
        # month is quiet with nothing and with 1,700, and not with 1,900.
        ((25960, *[0] * 11), False),
        ((24260, 1700, *[0] * 10), False),
        ((24060, 1900, *[0] * 10), True),
    ],
)
def test_an_unknown_grace_year_that_no_deduction_reaches(paid, answered):
    ann = Member(
        "ann",
        date(1962, 1, 2),
        (Benefit(BenefitType.RIB, (2024, 1), 2000),),
        {2024: paid},
    )
    fresh, used, unknown = (
        run([ann], [2024], grace=grace)[0]
        for grace in (
            GraceYearState(),
            replace(
                USED_IN_2021, last_met_year=2023, last_processed_year=2023
            ),
            None,
        )
    )
    same = fresh.ledger.months == used.ledger.months
    assert (same, unknown.reason is None) == (answered, answered)
    if answered:
        assert unknown.ledger.months == fresh.ledger.months
        assert unknown.grace_unknown == ("ann",)


def test_no_history_protects_less_or_more_than_the_two_compared():
    """Drawn years and histories, with benefits that change and pause."""
    rng = np.random.default_rng(20261225)
    kinds = [None, *(k for k in BenefitType if k is not BenefitType.DWB)]
    seen = Counter()

    def drawn_months():
        months = []
        while len(months) < 12:
            kind = kinds[rng.integers(len(kinds))]
            months += [(kind, bool(rng.random() < 0.3))] * int(
                rng.integers(1, 9)
            )
        return [
            GraceMonth({kind}, {kind}, quiet) if kind else GraceMonth()
            for kind, quiet in months[:12]
        ]

    for _ in range(1500):
        months = drawn_months()
        person = RETBeneficiary(
            "ann",
            tuple(
                next(iter(m.entitled_types), BenefitType.RIB) for m in months
            ),
            frozenset(n for n, m in enumerate(months, 1) if m.entitled_types),
            (0,) * 12,
            (0,) * 12,
        )
        history = GraceYearState()
        for year in range(2024 - int(rng.integers(0, 5)), 2024):
            history = grace_year(year, history, drawn_months()).next_state
        most, own, least = (
            grace_year(2024, state, months).protected_months
            for state in (GraceYearState(), history, y._used_up(person, 2024))
        )
        assert least <= own <= most
        seen[bool(least), bool(own), bool(most)] += 1
    assert min(seen[case] for case in [(0, 0, 1), (0, 1, 1), (1, 1, 1)]) > 20


def test_the_monthly_limit_decides_which_year_is_the_grace_year():
    """A twelfth of 18,960 is 1,580: with that pay November 2021 is quiet."""
    grace = {}
    for amount in (1580, 1581):
        near = replace(ROSA, pay={**ROSA.pay, 2021: pay(amount)})
        results = run([near], range(2021, 2024))
        grace[amount] = results[-1].state.people["rosa"].grace.last_met_year
        assert min(withheld(results[2:], "rosa")) == (
            (2023, 1) if amount == 1580 else (2023, 7)
        )
    assert grace == {1580: 2021, 1581: 2023}

    # The same pay from a business that needs all her time is not quiet.
    def busy(record):
        months = frozenset(range(1, 13))
        work = WorkEarnings(nese=F(12000), self_employment_months=months)
        if record.year == 2021:
            work = replace(work, substantial_service_months=months)
        return edited(earnings=work)(record)

    results = run([ROSA], [2021, 2022], edit=busy)
    states = [r.state.people["rosa"].grace.last_met_year for r in results]
    assert states == [None, 2022]


def test_the_year_of_retirement_age_has_the_higher_monthly_limit():
    """A twelfth of 59,520 is 4,960, so January to March 2024 are quiet."""
    late = replace(
        ROSA,
        pay={
            **dict.fromkeys(range(2021, 2024), pay(5000)),
            2024: (4900,) * 3 + (12000,) * 9,
        },
    )
    results = run([late], range(2021, 2025))
    assert sorted(withheld(results[3:], "rosa")) == [
        (2024, m) for m in range(4, 11)
    ]


def test_no_raise_after_a_death_before_the_raise():
    dead = replace(
        ROSA,
        benefits=(replace(ROSA.benefits[0], last=(2024, 8)),),
        pay={**ROSA.pay, 2024: pay(9000, 1, 8)},
        dies=(2024, 9),
    )
    calls = []
    results = run([dead], range(2021, 2025), calls=calls)
    assert reasons(results) == dict.fromkeys(range(2021, 2025))
    assert withheld(results, "rosa")[2024, 1] == 1600
    assert raises(results) == []
    assert [table["rosa", RIB] for year, table in calls if year == 2024] == [
        (36,) * 12
    ]


def test_a_benefit_that_ends_with_the_raise_s_own_month_gets_it():
    for last, expected in [
        ((2024, 10), []),
        ((2024, 11), [("rosa", RIB, (2024, 11), 1700)]),
    ]:
        brief = replace(ROSA, benefits=(replace(ROSA.benefits[0], last=last),))
        assert raises(run([brief], range(2021, 2025))) == expected


# --- Hal and Wen: a couple --------------------------------------------------

HAL = replace(ROSA, name="hal")
WEN = Member(
    "wen",
    date(1959, 7, 20),
    (Benefit(BenefitType.SPOUSE, (2023, 5), 1000),),
    {2025: pay(2250)},
)


@pytest.mark.parametrize(
    "type_", [BenefitType.SPOUSE, BenefitType.DIVORCED_SPOUSE]
)
def test_a_couple_shares_the_worker_s_loss_and_each_gets_an_own_raise(type_):
    wife = replace(WEN, benefits=(replace(WEN.benefits[0], type=type_),))
    results = run([HAL, wife], range(2021, 2027))
    assert reasons(results) == dict.fromkeys(range(2021, 2027))
    hal, wen = withheld(results, "hal"), withheld(results, "wen")
    assert hal == {
        **{m: v for m, v in ROSA_WITHHELD.items() if m[0] < 2024},
        (2024, 1): 1600,
        (2024, 2): 795 + F(1, 3),
    }
    assert wen == {
        (2024, 1): 750,
        (2024, 2): 347 + F(2, 3),
        (2025, 1): 750,
        (2025, 2): 750,
        (2025, 3): 300,
    }
    assert raises(results) == [
        ("hal", RIB, (2024, 11), F("1688.8")),
        ("wen", SPOUSE, (2026, 5), F("784.7")),
    ]
    assert rate(results, "hal", 2024, 11) == F("1688.8")
    assert rate(results, "wen", 2026, 4) == 750
    assert rate(results, "wen", 2026, 5) == F("784.7")


def test_a_benefit_that_pauses_keeps_its_claim():
    """Wen isn't on the record of 2024 and loses three months of 2025.

    2023 was her grace year, so January to June 2025, without work, count.
    """
    wen = replace(WEN, pay={2025: pay(4500, 7, 12)})
    results = run([HAL, wen], range(2021, 2024))
    results += y.run_years(
        results[-1].state,
        [
            family_year(2024, [HAL]),
            family_year(2025, [HAL, wen]),
            family_year(2026, [HAL, wen]),
        ],
        **SETTINGS,
    )
    assert reasons(results) == dict.fromkeys(range(2021, 2027))
    assert sorted(withheld(results[4:], "wen")) == [
        (2025, 1),
        (2025, 2),
        (2025, 3),
    ]
    # 33 of 36 months are left.
    assert raises(results)[-1] == ("wen", SPOUSE, (2026, 5), F("770.8"))


def test_only_the_person_with_excess_pay_needs_a_known_grace_year():
    """Hal's pay costs Wen the same whatever her own grace year is."""
    opening = run([HAL], [2021, 2022])[-1].state
    joining = {"wen": y.Joining(WEN.birth, None, {})}
    year = family_year(2023, [HAL, WEN], joining)
    result = y.run_year(opening, year, **SETTINGS)
    assert result.ledger.workers[0].excess == 4380
    assert result.state.people["wen"].grace.last_met_year == 2023


def test_a_wife_s_own_loss_under_a_family_maximum():
    """3,500 for the family leaves 750 each for Wen and a child.

    36 months early that is 562.50 for Wen. Her 1,800 of excess earnings take
    three months and 112.50 of April 2025; the child gets what this frees, up
    to 1,000. From May 2026 she has 750 less 32/144.
    """
    calls = []

    def share(record):
        hal, *others = record.beneficiaries
        gross, facts = {"kid": [], "wen": []}, {}
        for month, early in enumerate(calls[-1][1]["wen", SPOUSE], 1):
            worker = g.OwnBenefit(g.OwnBenefitKind.OLD_AGE, F(2000))
            state = g.RecordState(
                g.FamilyKind.RETIREMENT,
                F(2000),
                F(3500),
                worker=worker,
                eligibility_year=2020,
            )
            family = (
                g.Beneficiary("kid", g.Role.CHILD),
                g.Beneficiary("wen", g.Role.SPOUSE, early),
            )
            facts[month] = RETFamilyMonth(
                state, family, SSA, dict.fromkeys(gross, "home")
            )
            paid = g.family_benefits(
                state,
                family,
                payment_month=YearMonth(record.year, month),
                params=SSA,
                standalone=True,
            )
            for row in paid.beneficiaries:
                gross[row.beneficiary_id].append(row.auxiliary_payable)
        others = [
            replace(b, gross_rates=gross[b.beneficiary_id]) for b in others
        ]
        return replace(
            record,
            beneficiaries=(hal, *others),
            family_maximum_binding_months=frozenset(facts),
            family_months=facts,
        )

    steady = replace(HAL.benefits[0], reduced=False)
    hal = replace(HAL, benefits=(steady,), pay={})
    kid = Member(
        "kid",
        date(2012, 5, 5),
        (Benefit(BenefitType.CHILD, (2021, 11), 1000),),
    )
    results = run(
        [hal, kid, WEN],
        range(2024, 2027),
        calls=calls,
        edit=share,
        lost={"wen": {SPOUSE: y.LostMonths()}},
    )
    assert reasons(results) == dict.fromkeys(range(2024, 2027))
    assert withheld(results, "wen") == {
        **{(2025, m): F("562.5") for m in (1, 2, 3)},
        (2025, 4): F("112.5"),
    }
    assert withheld(results, "kid") == {}
    child = [rate(results, "kid", 2025, m) for m in (1, 4, 5)]
    assert child == [1000, F("862.5"), 750]
    (raised,) = results[-1].raises
    assert raised.outcome.benefits.adjusted_reduction_months == 32
    assert rate(results, "wen", 2026, 4) == F("562.5")
    assert rate(results, "wen", 2026, 5) == F("583.3")


def test_two_raises_in_one_year_need_three_prices():
    """Her raise in May shortens his loss, so his raise in November changes.

    His pay costs everything from November 2021 on. In 2024 he has 14,493 of
    excess earnings. At 1,600 and 791.60 a month it would last into July.
    From May her full 1,000 counts, so it ends in June: he has lost 32 of 36
    months and gets 1,955.50, not the 1,966.60 of 33 months.
    """
    hal = replace(
        HAL,
        pay={**dict.fromkeys(range(2021, 2024), pay(9000)), 2024: pay(10300)},
    )
    ann = Member(
        "ann",
        date(1957, 11, 20),
        (Benefit(BenefitType.SPOUSE, (2021, 11), 1000),),
    )
    calls = []
    results = run([hal, ann], range(2021, 2025), calls=calls)
    assert Counter(year for year, _ in calls)[2024] == 3
    assert results[-1].ledger.workers[1].excess == 14493
    assert raises(results) == [
        ("ann", SPOUSE, (2024, 5), 1000),
        ("hal", RIB, (2024, 11), F("1955.5")),
    ]
    assert [m for _, m in withheld(results[-1:], "hal")] == [1, 2, 3, 4, 5, 6]
    assert rate(results, "hal", 2024, 12) == F("1955.5")


def test_a_loss_that_the_next_price_takes_back_refuses_nothing():
    """The same couple, and his divorced wife Eva from July 2024 on.

    At the first price the last 143.40 of his loss falls in July, all on
    her, and her claim has a condition that lets no lost month be worked out.
    With Ann's raise the loss ends in June, and Eva has lost nothing.
    """
    hal = replace(
        HAL,
        pay={**dict.fromkeys(range(2021, 2024), pay(9000)), 2024: pay(10300)},
    )
    ann = Member(
        "ann",
        date(1957, 11, 20),
        (Benefit(BenefitType.SPOUSE, (2021, 11), 1000),),
    )
    eva = Member(
        "eva",
        date(1958, 3, 25),
        (Benefit(BenefitType.DIVORCED_SPOUSE, (2024, 7), 1000),),
    )
    results = run([hal, ann], range(2021, 2024))
    calls = []
    joining = {"eva": y.Joining(eva.birth, GraceYearState(), {})}
    year = family_year(2024, [hal, ann, eva], joining, calls=calls)
    claims = dict(year.claims)
    claims["eva", SPOUSE] = replace(
        claims["eva", SPOUSE],
        conditions=frozenset({ARFUnsupportedReason.OTHER_SUSPENSION}),
    )
    result = y.run_year(
        results[-1].state,
        replace(year, claims=claims),
        **SETTINGS,
    )
    assert result.reason is None
    assert len(calls) == 2
    assert withheld([result], "eva") == {}
    assert raises([result]) == [
        ("ann", SPOUSE, (2024, 5), 1000),
        ("hal", RIB, (2024, 11), F("1955.5")),
    ]


def test_a_wife_s_lost_months_stay_out_of_her_widow_s_benefit():
    """Hal dies in March 2025. Wen's pay costs her 750, 750 and then 300.

    March is a month of her widow's benefit, 10 months early out of 78. That
    one month comes back in January 2026: 2,000 less 65.80 for nine months.
    Her benefit as a wife has ended, so it gets no raise in May 2026.
    """
    hal = replace(
        HAL,
        benefits=(replace(HAL.benefits[0], last=(2025, 2)),),
        dies=(2025, 3),
    )
    wen = replace(
        WEN,
        benefits=(
            replace(WEN.benefits[0], last=(2025, 2)),
            Benefit(BenefitType.WIDOW, (2025, 3), 2000, span=78),
        ),
    )
    results = run([hal, wen], range(2021, 2027))
    assert reasons(results) == dict.fromkeys(range(2021, 2027))
    lost = results[-1].state.people["wen"].lost
    assert {m.as_tuple() for m in lost[SPOUSE].full} == {
        (2024, 1),
        (2025, 1),
        (2025, 2),
    }
    assert {m.as_tuple() for m in lost[WIDOW].partial} == {(2025, 3)}
    assert not lost[WIDOW].full
    assert raises(results)[1:] == [("wen", WIDOW, (2026, 1), F("1934.2"))]
    assert rate(results, "wen", 2026, 12) == F("1934.2")


def test_the_rate_before_a_claim_starts_is_not_reduced_for_age():
    """Wen has a child in care until April 2023, and no reduction till May.

    Her claim is ``None`` in 2022 and starts in the middle of 2023.
    """
    early = replace(
        WEN, benefits=(replace(WEN.benefits[0], first=(2022, 11)),)
    )
    caring = replace(
        early, benefits=(replace(early.benefits[0], reduced=False),)
    )

    def whole(record):
        hal, wen = record.beneficiaries
        gross = (F(1000),) * 4 + (F(750),) * 8
        return replace(
            record, beneficiaries=(hal, replace(wen, gross_rates=gross))
        )

    opening = run([HAL, caring], [2021, 2022])[-1].state
    assert opening.claims["wen", SPOUSE] is None
    year = family_year(2023, [HAL, early], edit=whole)
    result = y.run_year(
        opening,
        replace(year, claims=claims_of([HAL, WEN], 2023)),
        **SETTINGS,
    )
    assert result.reason is None
    # 4,380 takes all of January's 2,600. February still pays 820, by their
    # original shares, so a third of that, 273⅓, is hers.
    assert withheld([result], "wen") == {
        (2023, 1): 1000,
        (2023, 2): 726 + F(2, 3),
    }


# --- A widow: two raises ----------------------------------------------------

ADA = Member(
    "ada",
    date(1962, 4, 5),
    (Benefit(BenefitType.WIDOW, (2022, 4), 1500),),
    {2022: pay(2500), 2023: pay(2500), 2025: pay(2500)},
)


def test_a_widow_s_months_count_at_62_and_later_ones_at_67():
    results = run([ADA], range(2022, 2031), ret=through(2030))
    assert reasons(results) == dict.fromkeys(range(2022, 2031))
    assert sorted(withheld(results, "ada")) == [
        *((2022, m) for m in range(4, 9)),
        *((2023, m) for m in range(1, 6)),
        *((2025, m) for m in range(1, 4)),
    ]
    assert raises(results) == [
        ("ada", WIDOW, (2024, 4), F("1123.3")),
        ("ada", WIDOW, (2029, 4), F("1138.6")),
    ]
    assert rate(results, "ada", 2024, 3) == F("1072.5")
    steady = [(2024, 4), (2026, 1), (2027, 6), (2028, 12), (2029, 3)]
    assert {rate(results, "ada", *m) for m in steady} == {F("1123.3")}
    assert rate(results, "ada", 2029, 4) == F("1138.6")
    assert rate(results, "ada", 2030, 1) == F("1138.6")


def test_a_raise_that_changes_nothing_is_not_listed():
    idle = replace(ADA, pay={2022: pay(2500), 2023: pay(2500)})
    results = run([idle], range(2022, 2030), ret=through(2029))
    assert raises(results) == [("ada", WIDOW, (2024, 4), F("1123.3"))]
    assert rate(results, "ada", 2029, 12) == F("1123.3")


def test_a_condition_refuses_the_widow_only_when_months_come_back():
    conditions = frozenset({ARFUnsupportedReason.WIDOW_RIB_LIMIT})
    results = run([ADA], range(2022, 2026), conditions=conditions)
    assert reasons(results) == {
        2022: None,
        2023: None,
        2024: "arf_widow_rib_limit",
        2025: "lost_months_unknown",
    }
    # It's the same if she loses January to March of the raise's own year.
    late = replace(ADA, pay={2024: pay(2500)})
    results = run([late], range(2022, 2025), conditions=conditions)
    assert reasons(results) == {
        2022: None,
        2023: None,
        2024: "arf_widow_rib_limit",
    }
    # Without a lost month there is nothing to work out, so no refusal.
    idle = replace(ADA, pay={})
    results = run([idle], range(2022, 2026), conditions=conditions)
    assert reasons(results) == dict.fromkeys(range(2022, 2026))


def test_months_that_count_for_other_reasons_come_back_too():
    """Two months on disability benefits, no work: 34 of 36 are left."""
    months = frozenset({YearMonth(2022, 5), YearMonth(2022, 6)})
    idle = replace(ROSA, pay={})
    results = run([idle], range(2021, 2026), simultaneous_dib_months=months)
    assert raises(results) == [("rosa", RIB, (2024, 11), F("1622.2"))]
    assert rate(results, "rosa", 2025, 1) == F("1622.2")


@pytest.mark.parametrize(
    ("member", "why", "given", "expected"),
    [
        # With a child in care a wife's benefit isn't reduced for age.
        (WEN, "child_in_care_months", 1000, ((2026, 5), F("763.8"))),
        (WEN, "nonentitlement_months", 0, ((2026, 5), F("763.8"))),
        # A mother's 1,125 is more than the widow's 1,072.50.
        (ADA, "mother_father_rate_months", 1125, ((2024, 4), F("1082.6"))),
    ],
)
def test_two_months_without_the_reduction_come_back(
    member, why, given, expected
):
    """August and September 2023; 34 of 36 or 82 of 84 months are left."""

    def edit(record):
        *others, person = record.beneficiaries
        gross, entitled = list(person.gross_rates), person.entitled_months
        if record.year == 2023:
            gross[7:9] = given, given
            entitled = entitled if given else entitled - {8, 9}
        person = replace(person, gross_rates=gross, entitled_months=entitled)
        return replace(record, beneficiaries=(*others, person))

    members = [replace(member, pay={})]
    if member is WEN:
        steady = replace(HAL.benefits[0], reduced=False)
        members.insert(0, replace(HAL, benefits=(steady,), pay={}))
    results = run(
        members,
        range(2022, 2027),
        edit=edit,
        **{why: frozenset({YearMonth(2023, 8), YearMonth(2023, 9)})},
    )
    assert reasons(results) == dict.fromkeys(range(2022, 2027))
    ((_, _, month, benefit),) = raises(results)
    assert (month, benefit) == expected
    assert rate(results, member.name, 2026, 12) == benefit


def test_a_disabled_widow_s_months_before_60_cut_nothing():
    """From January 2021 it is 99 months to 67, but at most 84 count."""
    ill = replace(
        ADA,
        benefits=(replace(ADA.benefits[0], first=(2021, 1)),),
        pay={},
    )
    results = run(
        [ill],
        [2021, 2022],
        edit=edited(gross_rates=(F("1072.5"),) * 12),
        conditions=frozenset({ARFUnsupportedReason.DISABLED_WIDOW}),
    )
    assert reasons(results) == {2021: None, 2022: None}


def test_a_benefit_whose_claim_is_none_keeps_the_rate_given():
    """Rosa passed her retirement age before the run and gets 1,700."""
    settled = replace(
        ROSA, benefits=(replace(ROSA.benefits[0], reduced=False),), pay={}
    )
    calls = []
    results = run(
        [settled],
        [2025, 2026],
        grace=None,
        calls=calls,
        edit=edited(gross_rates=(F(1700),) * 12),
    )
    assert reasons(results) == {2025: None, 2026: None}
    assert calls == [(2025, {}), (2026, {})]
    assert raises(results) == []
    assert rate(results, "rosa", 2026, 12) == 1700
    assert results[-1].state.claims == {("rosa", RIB): None}


# --- Refused years ----------------------------------------------------------


def test_a_refused_year_leaves_its_mark_on_the_later_ones():
    both = replace(ROSA, two_records=(2022,))
    results = run([both], range(2021, 2026), weight=3)
    assert reasons(results) == {
        2021: None,
        2022: "excess_earnings_on_two_records",
        2023: "grace_history_unknown",
        2024: "lost_months_unknown",
        2025: "lost_months_unknown",
    }
    assert all(r.ledger is None and r.raises == () for r in results[1:])
    after = results[1].state.people["rosa"]
    assert after.grace is None
    assert {m.as_tuple() for m in after.lost[RIB].unknown} == {
        (2022, m) for m in range(1, 13)
    }
    counts = y.count_years(results)
    assert counts[2021] == {
        "everybody": (1, 3),
        "answered": (1, 3),
        "refused": (0, 0),
    }
    assert counts[2024] == {
        "everybody": (1, 3),
        "answered": (0, 0),
        "refused": (1, 3),
        "lost_months_unknown": (1, 3),
    }
    with pytest.raises(y.EarningsTestYearsError) as caught:
        y.own_withheld(results[1], "rosa")
    assert caught.value.reason == "year_refused"


def test_families_and_their_weights_add_up():
    both = replace(ROSA, two_records=(2022,))
    results = [
        replace(result, key=str(weight))
        for family, weights in ((ROSA, (2, 3)), (both, (5, 7)))
        for weight in weights
        for result in run([family], [2021, 2022], weight=weight)
    ]
    assert y.count_years(results)[2022] == {
        "everybody": (4, 17),
        "answered": (2, 5),
        "refused": (2, 12),
        "excess_earnings_on_two_records": (2, 12),
    }


def mia_s_2022(endings, grace=GraceYearState(), **changes):  # noqa: B008
    """Mia's benefit as a mother ends when her child turns 16 in June.

    She starts to work in July and earns enough to lose all six months.
    """
    mia = Member(
        "mia",
        date(1980, 5, 5),
        (Benefit(BenefitType.MOTHER_FATHER, (2021, 1), 900, (2022, 6)),),
        {2022: pay(8000, 7, 12)},
    )
    kid = Member(
        "kid",
        date(2006, 6, 5),
        (Benefit(BenefitType.CHILD, (2021, 1), 900),),
    )
    opening = run([mia, kid], [2021], grace=grace)[-1].state
    if grace is None:
        # A year without excess pay would settle her history.
        mother = replace(opening.people["mia"], grace=None)
        people = {**opening.people, "mia": mother}
        opening = replace(opening, people=people)
    year = family_year(2022, [replace(mia, **changes), kid], endings=endings)
    return y.run_year(opening, year, **SETTINGS)


def test_the_end_of_a_mother_s_benefit_gives_her_a_grace_year():
    """Without a word the year is refused. An empty list says "no ending"."""
    ends = {"mia": [TerminationEvent(6, BenefitType.MOTHER_FATHER)]}
    unsaid, no_ending, ended = map(mia_s_2022, ({}, {"mia": []}, ends))
    assert unsaid.reason == "ending_not_stated"
    assert sum(y.own_withheld(no_ending, "mia").values()) == 6 * 900
    assert sum(y.own_withheld(ended, "mia").values()) == 0


def test_a_mother_s_death_needs_no_word_about_the_ending():
    """She dies in June, and her work until May takes all five months."""
    result = mia_s_2022(
        {},
        benefits=(
            Benefit(BenefitType.MOTHER_FATHER, (2021, 1), 900, (2022, 5)),
        ),
        pay={2022: pay(8000, 1, 5)},
        dies=(2022, 6),
    )
    assert result.reason is None
    assert sum(y.own_withheld(result, "mia").values()) == 5 * 900


def test_a_death_explains_only_an_ending_in_the_month_before_it():
    """Mia's benefit ends in June, and she dies in November."""
    facts = {"pay": {2022: pay(8000, 7, 10)}, "dies": (2022, 11)}
    assert mia_s_2022({}, **facts).reason == "ending_not_stated"
    ends = {"mia": [TerminationEvent(6, BenefitType.MOTHER_FATHER)]}
    declared = mia_s_2022(ends, **facts)
    assert sum(y.own_withheld(declared, "mia").values()) == 0
    no_ending = mia_s_2022({"mia": []}, **facts)
    assert sum(y.own_withheld(no_ending, "mia").values()) == 6 * 900


@pytest.mark.parametrize(
    ("months", "dies", "refused"),
    [
        ([(1, 6)], 7, False),
        # One month between the last benefit and the death is enough.
        ([(1, 6)], 8, True),
        # The pause in the spring had its own end, whatever came after it.
        ([(1, 3), (5, 10)], 11, True),
        ([(1, 11)], 12, False),
    ],
)
def test_every_ending_before_the_last_one_needs_a_word(months, dies, refused):
    benefits = tuple(
        Benefit(BenefitType.MOTHER_FATHER, (2022, first), 900, (2022, last))
        for first, last in months
    )
    result = mia_s_2022({}, benefits=benefits, dies=(2022, dies), pay={})
    assert result.reason == ("ending_not_stated" if refused else None)


def test_the_caller_s_list_of_endings_is_copied():
    ends = [TerminationEvent(6, BenefitType.MOTHER_FATHER)]
    year = y.FamilyYear(2022, print, {}, {}, {"mia": ends})
    ends.clear()
    assert year.endings["mia"] == (
        TerminationEvent(6, BenefitType.MOTHER_FATHER),
    )
    raised = []
    state = y.FamilyState(2022, {}, {})
    result = y.YearResult("family", F(1), 2022, None, "x", raised, state)
    raised.append(None)
    assert result.raises == ()


CHILD, CDB = BenefitType.CHILD, BenefitType.CDB


@pytest.mark.parametrize(
    ("birth", "benefits", "refused"),
    [
        (date(2006, 5, 5), [(CHILD, 1, 6)], True),
        # A year with disability benefits only has no grace year to give.
        (date(1980, 5, 5), [(CDB, 1, 6)], False),
        # Another benefit in the next month, or in a later one only.
        (date(2003, 6, 5), [(CHILD, 1, 6), (CDB, 7, 12)], False),
        (date(2003, 6, 5), [(CHILD, 1, 6), (CDB, 8, 12)], True),
        # Nothing in 2022 shows an ending in December.
        (date(2006, 5, 5), [(CHILD, 1, 12)], False),
        (date(2006, 5, 5), [(CHILD, 1, 11)], True),
        # She is 62 on 19 July, so August is the first whole month at 62.
        (date(1960, 7, 20), [(BenefitType.SPOUSE, 1, 7)], True),
        (date(1960, 7, 20), [(BenefitType.SPOUSE, 1, 8)], False),
        # Born on the 2nd or the 1st, she is 62 throughout July.
        (date(1960, 7, 2), [(BenefitType.SPOUSE, 1, 6)], True),
        (date(1960, 7, 2), [(BenefitType.SPOUSE, 1, 7)], False),
        (date(1960, 7, 1), [(BenefitType.SPOUSE, 1, 6)], True),
        (date(1960, 7, 1), [(BenefitType.SPOUSE, 1, 7)], False),
    ],
)
def test_which_endings_need_a_word(birth, benefits, refused):
    hal = replace(
        HAL, benefits=(replace(HAL.benefits[0], reduced=False),), pay={}
    )
    ida = Member(
        "ida",
        birth,
        tuple(
            Benefit(type_, (2022, first), 1000, (2022, last), reduced=False)
            for type_, first, last in benefits
        ),
    )
    reason = "ending_not_stated" if refused else None
    assert run([hal, ida], [2022])[0].reason == reason
    assert run([hal, ida], [2022], endings={"ida": []})[0].reason is None


def lowered(gross, binding=(), type_=CHILD, others=(), **facts):
    """2024 for Hal with 2,000, two children and ``others``.

    ``gross`` has the relatives' rates by name; each original one is 1,000.
    """
    hal = replace(
        HAL, benefits=(replace(HAL.benefits[0], reduced=False),), pay={}
    )
    children = [
        Member(name, date(2012, 5, 5), (Benefit(type_, (2021, 11), 1000),))
        for name in ("kay", "kit")
    ]

    def edit(record):
        worker, *family = record.beneficiaries
        family = [
            replace(
                b,
                gross_rates=(F(gross[b.beneficiary_id]),) * 12,
                **(facts if b.beneficiary_id != "wen" else {}),
            )
            for b in family
        ]
        return replace(
            record,
            beneficiaries=(worker, *family),
            family_maximum_binding_months=frozenset(binding),
        )

    return run([hal, *children, *others], [2024], edit=edit)[0]


def test_a_year_without_a_word_on_the_family_maximum_is_refused():
    """The ledger can't tell silence from "it binds in no month"."""
    stated, silent = (
        run([ROSA], [2021], maximum_stated=word)[0] for word in (True, False)
    )
    assert stated.reason is None
    assert silent.reason == "family_maximum_not_stated"
    assert y.FamilyYear(2021, print, {}).family_maximum_stated is False


def test_a_lower_child_s_rate_needs_a_named_maximum():
    """3,500 for the family leaves 750 of 1,000 for each of two children."""
    share = {"kay": 750, "kit": 750}
    unsaid = "family_maximum_not_stated"
    assert lowered(share).reason == unsaid
    assert lowered(share, range(1, 12)).reason == unsaid
    named = lowered(share, range(1, 13))
    assert named.reason is None
    assert rate([named], "kit", 2024, 1) == 750
    assert lowered({"kay": 1000, "kit": 1000}).reason is None
    # A disabled adult child's benefit has no cut for age either.
    assert lowered(share, type_=CDB).reason == unsaid
    # With Wen, who has a cut for age, it is 500 each. The year is refused
    # before her rate is compared.
    family = {"kay": 500, "kit": 500, "wen": 375}
    assert lowered(family, others=[WEN]).reason == unsaid
    assert lowered(family, range(1, 13), others=[WEN]).reason is None


def test_another_record_can_lower_a_child_s_rate_too():
    share = {"kay": 750, "kit": 750}
    assert lowered(share, two_record_entitlement=True).reason is None
    deemed = {"deemed_entitled": True, "deemed_married_to_nh": True}
    assert lowered(share, type_=CDB, **deemed).reason is None


@pytest.mark.parametrize(
    ("deemed", "binding", "reason"),
    [
        ({1}, (), "family_maximum_not_stated"),
        (range(1, 12), (), "family_maximum_not_stated"),
        ({1}, range(2, 13), None),
        ({1}, range(3, 13), "family_maximum_not_stated"),
        (range(1, 13), (), None),
    ],
)
def test_a_deemed_month_excuses_no_other_month(deemed, binding, reason):
    result = lowered(
        {"kay": 750, "kit": 750},
        binding,
        type_=CDB,
        deemed_entitled=True,
        deemed_married_to_nh=True,
        deemed_months=frozenset(deemed),
    )
    assert result.reason == reason


def test_a_lower_mother_s_rate_needs_a_named_maximum():
    mia = Member(
        "mia",
        date(1980, 5, 5),
        (Benefit(BenefitType.MOTHER_FATHER, (2021, 1), 900),),
    )
    kid = Member("kid", date(2012, 5, 5), (Benefit(CHILD, (2021, 1), 900),))
    for binding, reason in [
        ((), "family_maximum_not_stated"),
        (range(1, 13), None),
    ]:

        def edit(record, binding=binding):
            mother, child = record.beneficiaries
            mother = replace(mother, gross_rates=(F(800),) * 12)
            return replace(
                record,
                beneficiaries=(mother, child),
                family_maximum_binding_months=frozenset(binding),
            )

        assert run([mia, kid], [2022], edit=edit)[0].reason == reason


def test_what_nobody_stated_comes_before_unknown_lost_months():
    """Rosa's lost months before 2023 are unknown and matter in 2024."""
    rosa = replace(ROSA, pay={2024: pay(7000)})
    kid = Member(
        "kid",
        date(2006, 5, 5),
        (Benefit(CHILD, (2021, 11), 1000, (2024, 5)),),
    )

    def lower(binding):
        def edit(record):
            worker, child = record.beneficiaries
            gross = tuple(amount * F(3, 4) for amount in child.gross_rates)
            return replace(
                record,
                beneficiaries=(worker, replace(child, gross_rates=gross)),
                family_maximum_binding_months=frozenset(binding),
            )

        return edit

    opening = run([rosa, kid], [2023])[-1].state
    for endings, binding, reason in [
        ({}, (), "ending_not_stated"),
        ({"kid": []}, (), "family_maximum_not_stated"),
        ({"kid": []}, range(1, 13), "lost_months_unknown"),
    ]:
        year = family_year(
            2024, [rosa, kid], endings=endings, edit=lower(binding)
        )
        assert y.run_year(opening, year, **SETTINGS).reason == reason


def test_the_dead_have_no_raise_that_their_unknown_months_could_spoil():
    dead = replace(
        ROSA,
        benefits=(replace(ROSA.benefits[0], last=(2024, 8)),),
        pay={**ROSA.pay, 2024: pay(7000, 1, 8)},
        two_records=(2022,),
        dies=(2024, 9),
    )
    results = run([dead], range(2021, 2025))
    assert reasons(results)[2023] == "grace_history_unknown"
    assert reasons(results)[2024] is None


def test_an_ended_benefit_that_is_still_listed_refuses_nothing():
    """Rosa's raise of 2024 can't be worked out. She dies in January 2025."""
    dead = replace(
        ROSA,
        benefits=(replace(ROSA.benefits[0], last=(2024, 12)),),
        dies=(2025, 1),
    )
    results = run([dead], [2022, 2023, 2024])
    assert reasons(results)[2024] == "lost_months_unknown"
    year = family_year(2025, [dead])
    listed = replace(year, claims=claims_of([ROSA], 2025))
    assert y.run_year(results[-1].state, listed, **SETTINGS).reason is None


def test_years_on_two_records_without_excess_forget_only_the_grace_year():
    both = replace(ROSA, pay={}, two_records=(2022,))
    results = run([both], range(2021, 2024))
    assert reasons(results) == dict.fromkeys(range(2021, 2024))
    people = [r.state.people["rosa"] for r in results]
    assert people[0].grace.last_met_year == 2021
    assert people[1].grace is None
    assert people[2].grace.last_met_year == 2023
    # "None" is written down: a kind left out would be unknown to a reader.
    assert people[1].lost == {RIB: y.LostMonths()}


def test_a_refusal_inside_the_price_comes_first():
    refusal = computed_refusal(UnsupportedReason.GOVERNMENT_PENSION_OFFSET)

    def refuse(record):
        if record.year == 2024:
            raise refusal
        return record

    both = replace(ROSA, two_records=(2022,))
    results = run([both], range(2021, 2025), edit=refuse)
    assert reasons(results)[2024] == refusal.reason.value


def test_the_reason_of_the_raise_comes_before_the_ledger_s():
    both = replace(ADA, pay={**ADA.pay, 2024: pay(9000)}, two_records=(2024,))
    years = range(2022, 2025)
    assert reasons(run([both], years))[2024] == (
        "excess_earnings_on_two_records"
    )
    conditions = frozenset({ARFUnsupportedReason.WIDOW_RIB_LIMIT})
    results = run([both], years, conditions=conditions)
    assert reasons(results)[2024] == "arf_widow_rib_limit"


def test_the_merged_rules_refuse_years_and_births_outside_their_scope():
    old = Member(
        "old",
        date(1936, 6, 10),
        (Benefit(BenefitType.RIB, (1998, 7), 1000),),
    )
    results = run([old], [1998, 1999, 2000])
    assert reasons(results) == {
        1998: "payment_year_before_2000",
        1999: "payment_year_before_2000",
        2000: None,
    }
    # The law's two readings of this widow's retirement age leave no number
    # of months for a price.
    aged = Member(
        "aged",
        date(1911, 6, 10),
        (Benefit(BenefitType.WIDOW, (1978, 1), 1000),),
    )
    calls = []
    results = run([aged], [2021], calls=calls)
    assert reasons(results) == {2021: "arf_historical_widow_fra_conflict"}
    assert calls == []


def test_months_before_the_first_year_are_unknown_unless_given():
    late = replace(ROSA, pay={2024: pay(7000)})
    given = {
        RIB: y.LostMonths(
            full=frozenset(YearMonth(*m) for m in [(2021, 11), (2022, 1)]),
            partial=frozenset({YearMonth(2022, 2)}),
        )
    }
    used = grace_year(
        2022,
        GraceYearState(),
        [GraceMonth({BenefitType.RIB}, {BenefitType.RIB}, True)] * 12,
    ).next_state
    unknown = run([late], [2023, 2024], grace=used)
    assert reasons(unknown) == {2023: None, 2024: "lost_months_unknown"}
    assert {
        m.as_tuple() for m in unknown[0].state.people["rosa"].lost[RIB].unknown
    } == {(2021, 11), (2021, 12), *((2022, m) for m in range(1, 13))}
    known = run([late], [2023, 2024], grace=used, lost={"rosa": given})
    # Three months from before and three of 2024: 30 of 36 are left.
    assert raises(known) == [("rosa", RIB, (2024, 11), F("1666.6"))]


# --- The caller's mistakes --------------------------------------------------


def stop(opening=None, members=(ROSA,), year=2022, **options):
    """Run one year after ``opening`` and give the reason of the stop."""
    if opening is None:
        opening = run([ROSA], [2021])[0].state
    with pytest.raises(y.EarningsTestYearsError) as caught:
        y.run_year(
            opening,
            family_year(year, list(members), **options),
            **SETTINGS,
        )
    return caught.value.reason


NEWCOMER = y.Joining(ROSA.birth, GraceYearState(), {})
MARCH = frozenset({YearMonth(2022, 3)})
BLANK = grace_year(2022, GraceYearState(), [GraceMonth()] * 12)


@pytest.mark.parametrize(
    ("reason", "options"),
    [
        ("year_skipped", {"year": 2023}),
        (
            "year_skipped",
            {"edit": lambda record: replace(record, year=2023)},
        ),
        ("joined_twice", {"joining": {"rosa": NEWCOMER}}),
        ("person_unknown", {"members": (replace(ROSA, name="ida"),)}),
        (
            "person_unknown",
            {"endings": {"ida": [TerminationEvent(3, BenefitType.CHILD)]}},
        ),
        ("fra_differs", {"edit": edited(fra_month=11)}),
        ("fra_differs", {"edit": edited(fra_month=0)}),
        (
            "two_records_undeclared",
            {"edit": edited(two_record_entitlement=None)},
        ),
        ("already_filled", {"edit": edited(grace=BLANK)}),
        ("already_filled", {"edit": edited(estimated_grace=BLANK)}),
        (
            "already_filled",
            {"edit": edited(estimated_earnings=WorkEarnings())},
        ),
        ("already_filled", {"full_work_deduction_months": MARCH}),
        ("already_filled", {"partial_work_deduction_months": MARCH}),
        ("rates_differ", {"edit": edited(gross_rates=(F("1600.1"),) * 12)}),
        ("rates_differ", {"edit": edited(gross_rates=(F("1599.9"),) * 12)}),
    ],
)
def test_the_caller_s_mistakes_stop_the_run(reason, options):
    assert stop(**options) == reason


@pytest.mark.parametrize("name", ["hal", "wen", "kid"])
def test_everybody_has_to_say_if_there_is_a_second_record(name):
    kid = Member("kid", date(2012, 5, 5), (Benefit(CHILD, (2021, 11), 1000),))

    def edit(record):
        people = tuple(
            (
                replace(b, two_record_entitlement=None)
                if b.beneficiary_id == name
                else b
            )
            for b in record.beneficiaries
        )
        return replace(record, beneficiaries=people)

    family = [HAL, WEN, kid]
    opening = run(family, range(2021, 2024))[-1].state
    reason = stop(opening, family, 2024, edit=edit)
    assert reason == "two_records_undeclared"


def test_a_person_on_the_record_only_is_unknown():
    lodger = replace(
        WEN, benefits=(replace(WEN.benefits[0], first=(2022, 1)),)
    )

    def edit(record):
        extra = beneficiary(lodger, 2022, {})
        return replace(record, beneficiaries=(*record.beneficiaries, extra))

    assert stop(edit=edit) == "person_unknown"


def test_a_benefit_without_an_entry_in_the_claims_stops_the_run():
    opening = run([ROSA], [2021])[0].state
    year = family_year(2022, [ROSA])
    with pytest.raises(y.EarningsTestYearsError) as caught:
        y.run_year(
            opening,
            y.FamilyYear(2022, year.price, {}, {}, {}),
            **SETTINGS,
        )
    assert caught.value.reason == "claim_missing"


@pytest.mark.parametrize(
    "benefit",
    [
        replace(ROSA.benefits[0], first=(2021, 12)),
        replace(ROSA.benefits[0], reduced=False),
    ],
)
def test_a_claim_cannot_move_or_go_away(benefit):
    changed = replace(ROSA, benefits=(benefit,))
    assert stop(members=[changed]) == "claim_differs"


def test_a_claim_needs_the_person_s_birth_date_and_a_place_in_the_first_year():
    other = replace(ROSA, birth=date(1958, 3, 11))
    assert stop(members=[other]) == "claim_differs"
    waiting = replace(
        ROSA, benefits=(replace(ROSA.benefits[0], first=(2030, 1)),)
    )
    opening = run([waiting], [2021])[0].state
    assert not opening.claims
    assert stop(opening) == "claim_differs"


def test_a_claim_before_the_first_whole_month_at_62_stops_the_run():
    """Born on 20 January 1960, she's 62 throughout February 2022 first.

    From January she would be 60 months early and get 910 for good. From
    February it's 59 months: 1,300 less 36/180 and 23/240.
    """
    early = Member(
        "ann", date(1960, 1, 20), (Benefit(BenefitType.RIB, (2022, 1), 1300),)
    )
    opening = y.FamilyState(2021, {}, {})
    joining = {"ann": y.Joining(early.birth, GraceYearState(), {})}
    with pytest.raises(y.EarningsTestYearsError) as caught:
        y.run_year(opening, family_year(2022, [early], joining), **SETTINGS)
    assert caught.value.reason == "claim_not_possible"
    assert "minimum age" in str(caught.value)
    benefit = replace(early.benefits[0], first=(2022, 2))
    results = run([replace(early, benefits=(benefit,))], range(2022, 2024))
    assert [rate(results, "ann", 2022, m) for m in (1, 2)] == [0, F("915.4")]
    assert rate(results, "ann", 2023, 12) == F("915.4")


@pytest.mark.parametrize(
    ("type_", "birth", "first", "stopped"),
    [
        # 62 on the first of a month if born on the 2nd.
        (BenefitType.RIB, date(1960, 1, 2), (2022, 1), False),
        (BenefitType.SPOUSE, date(1960, 1, 20), (2021, 12), True),
        (BenefitType.WIDOW, date(1962, 1, 20), (2021, 12), True),
        (BenefitType.WIDOW, date(1962, 1, 20), (2022, 1), False),
    ],
)
def test_every_kind_of_claim_has_a_first_possible_month(
    type_, birth, first, stopped
):
    member = Member("ann", birth, (Benefit(type_, first, 1000),))
    claims = claims_of([member], 2022)
    joining = {"ann": y.Joining(birth, GraceYearState(), {})}
    year = y.FamilyYear(2022, print, claims, joining)
    with pytest.raises((y.EarningsTestYearsError, InvalidFamilyInput)) as got:
        y.run_year(y.FamilyState(2021, {}, {}), year, **SETTINGS)
    # The other claims get as far as the price, which isn't a record here.
    assert stopped == (type(got.value) is y.EarningsTestYearsError)


def test_a_claim_stands_under_its_own_kind_of_benefit():
    year = family_year(2021, [ROSA], {"rosa": NEWCOMER})
    claim = year.claims["rosa", RIB]
    swapped = y.FamilyYear(
        2021, year.price, {("rosa", SPOUSE): claim}, year.joining, {}
    )
    with pytest.raises(y.EarningsTestYearsError) as caught:
        y.run_year(y.FamilyState(2020, {}, {}), swapped, **SETTINGS)
    assert caught.value.reason == "claim_differs"


def test_lost_months_of_the_first_year_itself_are_not_the_caller_s():
    for months in (MARCH, frozenset({YearMonth(2022, 1)})):
        lost = {RIB: y.LostMonths(full=months)}
        joining = {"rosa": y.Joining(ROSA.birth, GraceYearState(), lost)}
        opening = y.FamilyState(2021, {}, {})
        assert stop(opening, joining=joining) == "already_filled"


def test_a_price_without_the_raise_stops_the_run():
    """Her first price of 2024 still has 36 months, the second has 27."""
    opening = run([ROSA], range(2021, 2024))[-1].state
    flat = edited(gross_rates=(F(1600),) * 12)
    assert stop(opening, year=2024, edit=flat) == "rates_differ"


def test_a_price_that_never_settles_stops_the_run():
    """This record gives Rosa more pay, and so another loss, at each call."""
    opening = run([ROSA], range(2021, 2024))[-1].state
    calls = []

    def edit(record):
        person = record.beneficiaries[0]
        wages = [F(0)] * 12
        wages[0] = 59520 + 3 * 1600 * F(1 + len(calls) % 3)
        return replace(
            record,
            beneficiaries=(replace(person, earnings=WorkEarnings(wages)),),
        )

    assert stop(opening, year=2024, edit=edit, calls=calls) == (
        "price_unsettled"
    )
    assert len(calls) == 2


def couple(amount, *, name, binding=(), **changes):
    """Whether Hal's or Wen's January rate may differ by ``amount``."""

    def edit(record):
        people = []
        for person in record.beneficiaries:
            if person.beneficiary_id == name:
                gross = list(person.gross_rates)
                gross[0] += amount
                person = replace(person, gross_rates=gross)
            people.append(person)
        return replace(
            record,
            beneficiaries=people,
            family_maximum_binding_months=frozenset(binding),
        )

    members = [HAL, replace(WEN, two_records=changes.pop("two_records", ()))]
    opening = run([HAL, WEN], range(2021, 2024))[-1].state
    year = family_year(2024, members, edit=edit)
    claims = dict(year.claims)
    claims["wen", SPOUSE] = replace(claims["wen", SPOUSE], **changes)
    result = y.run_year(opening, replace(year, claims=claims), **SETTINGS)
    assert result.reason is None


def test_the_reasons_for_which_a_rate_may_differ():
    dime = F(1, 10)
    couple(-dime, name="wen", binding=[1])
    couple(-dime, name="wen", two_records=(2024,))
    couple(
        -dime,
        name="wen",
        conditions=frozenset({ARFUnsupportedReason.OTHER_SUSPENSION}),
    )
    care = frozenset({YearMonth(2024, 1)})
    couple(dime, name="wen", child_in_care_months=care)
    for amount, options in [
        (-dime, {"name": "wen"}),
        (-dime, {"name": "wen", "binding": [2]}),
        (dime, {"name": "wen", "binding": [1]}),
        (dime, {"name": "wen", "two_records": (2024,)}),
        # The family maximum never lowers the worker's own benefit.
        (-dime, {"name": "hal", "binding": [1]}),
    ]:
        with pytest.raises(y.EarningsTestYearsError) as caught:
            couple(amount, **options)
        assert caught.value.reason == "rates_differ"


def test_delayed_credits_may_raise_a_worker_s_rate_from_retirement_age():
    opening = run([ROSA], range(2021, 2025))[-1].state

    def higher(record):
        gross = (F("1711.3"),) * 12
        return edited(gross_rates=gross)(record)

    year = family_year(2025, [ROSA], edit=higher)
    result = y.run_year(
        opening,
        year,
        **SETTINGS,
    )
    assert {row.gross for row in result.ledger.months} == {F("1711.3")}
    assert stop(opening, year=2025, edit=edited(gross_rates=(1699,) * 12)) == (
        "rates_differ"
    )


@pytest.mark.parametrize(
    "build",
    [
        lambda: y.LostMonths(full=frozenset({(2022, 1)})),
        lambda: y.Joining("1958-03-10", None, {}),
        lambda: y.Joining(ROSA.birth, True, {}),
        lambda: y.Joining(ROSA.birth, None, {RIB: MARCH}),
        lambda: y.FamilyState("2021", {}, {}),
        lambda: y.FamilyState(2021, {"rosa": ROSA}, {}),
        lambda: y.FamilyState(2021, {}, {"rosa": None}),
        lambda: y.FamilyYear(2022.0, print, {}, {}, {}),
        lambda: y.FamilyYear(2022, None, {}, {}, {}),
        lambda: y.FamilyYear(2022, print, {}, family_maximum_stated=1),
        lambda: y.FamilyYear(2022, print, {}, {"rosa": ROSA.birth}, {}),
        lambda: y.FamilyYear(2022, print, {("rosa", RIB): 36}, {}, {}),
        lambda: y.YearResult(
            "family", F(1), 2022, None, None, (), y.FamilyState(2022, {}, {})
        ),
        lambda: run([ROSA], [2021], edit=lambda record: None),
        # A reduction can't start after her retirement age, November 2024.
        lambda: run(
            [
                replace(
                    ROSA,
                    benefits=(replace(ROSA.benefits[0], first=(2024, 12)),),
                )
            ],
            [2024],
        ),
    ],
)
def test_malformed_input_is_an_input_error(build):
    with pytest.raises(InvalidFamilyInput):
        build()


def test_a_weight_is_exact_and_nobody_counts_twice():
    for weight in (1.5, -1, True):
        with pytest.raises(InvalidFamilyInput):
            run([ROSA], [2021], weight=weight)
    results = run([ROSA], [2021, 2022])
    with pytest.raises(InvalidFamilyInput):
        y.count_years([*results, results[0]])
    with pytest.raises(y.EarningsTestYearsError) as caught:
        y.own_withheld(results[0], "wen")
    assert caught.value.reason == "person_unknown"


# --- Rules that only pass through -------------------------------------------


def test_the_monthly_limit_and_the_proration_are_the_ledger_s():
    """In 2001 a twelfth of 25,000 is 2,083⅓ and SSA's chart says 2,084."""
    old = Member(
        "old",
        date(1936, 6, 10),
        (Benefit(BenefitType.RIB, (1998, 7), 1000),),
        {2001: (2084, *[9000] * 11)},
    )
    given = {"old": {RIB: y.LostMonths()}}
    by_law = run([old], [2001], lost=given)
    by_chart = run(
        [old],
        [2001],
        lost=given,
        policies={
            "monthly_limit_policy": (
                MonthlyLimitPolicy.NONSTATUTORY_CHART_CEILING
            )
        },
    )
    assert min(withheld(by_law, "old")) == (2001, 1)
    assert min(withheld(by_chart, "old")) == (2001, 2)

    def loss(record):
        person = record.beneficiaries[0]
        work = WorkEarnings(
            (9000,) * 12, F(-100), frozenset({1, 2, 3}), frozenset()
        )
        return replace(record, beneficiaries=(replace(person, earnings=work),))

    counted = [
        run([old], [2001], lost=given, edit=loss, policies=policy)[0]
        .ledger.workers[0]
        .countable_earnings
        for policy in (
            {},
            {"nese_proration_policy": NESEProrationPolicy.DROP_CENTS},
        )
    ]
    assert counted == [45000 - 102, 45000 - 99]


# --- Forty workers ----------------------------------------------------------


def forty_workers():
    rng = np.random.default_rng(20261224)
    drawn = []
    for number in range(40):
        birth = date(
            int(rng.integers(1955, 1960)),
            int(rng.integers(1, 13)),
            int(rng.integers(2, 29)),
        )
        earliest = max(
            index(2021, 1), index(birth.year, birth.month) + 62 * 12 + 1
        )
        first = int(rng.integers(earliest, retirement_month(birth)))
        wages = {}
        for year in EXEMPT:
            low, high = sorted(int(v) for v in rng.integers(0, 9001, 2))
            wages[year] = tuple(
                int(v) for v in rng.integers(low, high + 1, 12)
            )
        drawn.append(
            Member(
                f"worker {number}",
                birth,
                (
                    Benefit(
                        BenefitType.RIB,
                        (first // 12, first % 12 + 1),
                        F(int(rng.integers(8000, 30001)), 10),
                    ),
                ),
                wages,
            )
        )
    return drawn


@pytest.fixture(scope="module")
def workers():
    return forty_workers()


def second_calculation(member):
    """The dollars and lost months of one worker, without ``track_b``."""
    benefit = member.benefits[0]
    first, full = index(*benefit.first), retirement_month(member.birth)

    def reduced(months):
        share = F(min(months, 36), 180) + F(max(0, months - 36), 240)
        return F(floor(benefit.original * (1 - share) * 10), 10)

    rates, taken, lost, grace_left = {}, {}, set(), True
    for year, (usual, higher) in EXEMPT.items():
        reaches = index(year, 1) <= full <= index(year, 12)
        exempt = higher if reaches else usual
        wages = {index(year, m): member.pay[year][m - 1] for m in range(1, 13)}
        counted = sum(v for month, v in wages.items() if month < full)
        excess = max(0, counted - exempt) // (3 if reaches else 2)
        quiet = {
            month
            for month, v in wages.items()
            if first <= month < full and 12 * v <= exempt
        }
        for month in wages:
            if month < first:
                rates[month] = taken[month] = F(0)
            elif month < full:
                rates[month] = reduced(full - first)
                spared = grace_left and month in quiet
                taken[month] = 0 if spared else min(excess, rates[month])
                excess -= taken[month]
                if taken[month]:
                    lost.add(month)
            else:
                rates[month] = reduced(full - first - len(lost))
                taken[month] = F(0)
        grace_left = grace_left and not quiet
    return rates, taken, lost


def test_forty_workers_agree_with_a_second_calculation(workers):
    with_a_raise = with_a_grace_year = 0
    for member in workers:
        results = run([member], range(2021, 2027))
        rates, taken, lost = second_calculation(member)
        assert reasons(results) == dict.fromkeys(range(2021, 2027))
        rows = [row for r in results for row in r.ledger.months]
        months = [index(r.year, m) for r in results for m in range(1, 13)]
        assert dict(zip(months, (w.gross for w in rows), strict=True)) == rates
        assert (
            dict(zip(months, (w.deduction for w in rows), strict=True))
            == taken
        )
        found = results[-1].state.people[member.name].lost[RIB]
        assert {
            index(*m.as_tuple()) for m in found.full | found.partial
        } == lost
        with_a_raise += bool(raises(results))
        grace = results[-1].state.people[member.name].grace
        with_a_grace_year += grace.last_met_year is not None
    assert with_a_raise >= 30
    assert 20 <= with_a_grace_year <= 30


def test_later_years_change_no_earlier_result(workers):
    rng = np.random.default_rng(20261224)
    for member in workers:
        year = int(rng.integers(2022, 2027))
        changed = replace(
            member,
            pay={
                y_: (pay(8000) if y_ >= year else v)
                for y_, v in member.pay.items()
            },
        )
        before = run([member], range(2021, 2027))[: year - 2021]
        assert run([changed], range(2021, 2027))[: year - 2021] == before
        assert run([member], range(2021, year)) == before


def test_pay_up_to_the_exempt_amount_changes_no_rate(workers):
    for number, member in enumerate(workers):
        # Exactly the yearly amount: evenly, or all in one month.
        spread = {
            year: (
                pay(F(usual, 12))
                if number % 2
                else pay(usual, number % 12 + 1, number % 12 + 1)
            )
            for year, (usual, _) in EXEMPT.items()
        }
        results = run([replace(member, pay=spread)], range(2021, 2027))
        idle = run([replace(member, pay={})], range(2021, 2027))
        assert withheld(results, member.name) == {}
        assert raises(results) == []
        rates = [[row.gross for row in r.ledger.months] for r in results]
        assert rates == [[row.gross for row in r.ledger.months] for r in idle]
        benefit = member.benefits[0]
        months = retirement_month(member.birth) - index(*benefit.first)
        assert rates[-1][-1] == cut(RIB, benefit.original, months)


# --- SSA's own example ------------------------------------------------------


@pytest.mark.parametrize(
    ("lost_years", "benefit"),
    [((), 910), ((2024,), 975), (range(2022, 2027), 1300)],
)
def test_ssa_s_example_comes_out_of_whole_careers(lost_years, benefit):
    """1,300, 60 months early: 0, 12 or 60 lost months give these amounts.

    A lost year takes twelve times 910, half of 21,840 above the exempt amount.
    """
    career = Member(
        "career",
        date(1960, 1, 2),
        (Benefit(BenefitType.RIB, (2022, 1), 1300),),
        {year: pay(F(EXEMPT[year][0] + 21840, 12)) for year in lost_years},
    )
    results = run([career], range(2022, 2028), ret=through(2027))
    assert withheld(results, "career") == {
        (year, m): 910 for year in lost_years for m in range(1, 13)
    }
    assert rate(results, "career", 2026, 12) == 910
    assert rate(results, "career", 2027, 1) == benefit
    assert rate(results, "career", 2027, 12) == benefit
