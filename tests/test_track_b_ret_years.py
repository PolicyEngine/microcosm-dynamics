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
    TerminationReason,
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
NEVER = (2199, 12)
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
    1967: 804,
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


def also_paid(name, months, gross, original=None):
    """An edit that lists ``name`` with a benefit in these months too."""

    def edit(record):
        people = []
        for person in record.beneficiaries:
            if person.beneficiary_id == name:
                rates = list(person.gross_rates), list(person.original_rates)
                for month in months:
                    rates[0][month - 1] = gross
                    rates[1][month - 1] = original or gross
                person = replace(
                    person,
                    entitled_months=person.entitled_months | set(months),
                    gross_rates=rates[0],
                    original_rates=rates[1],
                )
            people.append(person)
        return replace(record, beneficiaries=people)

    return edit


def not_paid(name, months):
    """An edit that takes these months from ``name``."""

    def edit(record):
        people = []
        for person in record.beneficiaries:
            if person.beneficiary_id == name:
                gross = [
                    0 if month in months else rate
                    for month, rate in enumerate(person.gross_rates, 1)
                ]
                person = replace(
                    person,
                    entitled_months=person.entitled_months - set(months),
                    gross_rates=gross,
                )
            people.append(person)
        return replace(record, beneficiaries=people)

    return edit


def error_of(opening, year):
    """The error that stops this one year."""
    with pytest.raises(y.EarningsTestYearsError) as caught:
        y.run_year(opening, year, **SETTINGS)
    return caught.value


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


# --- The dead ---------------------------------------------------------------

RAE = replace(
    ROSA,
    name="rae",
    benefits=(replace(ROSA.benefits[0], last=(2023, 8)),),
    pay={**ROSA.pay, 2023: pay(5000, 1, 8)},
    dies=(2023, 9),
)
#: Rae as somebody lists her who doesn't know that she died.
RAE_LISTED = replace(ROSA, name="rae")
WILL = Member(
    "will", date(1962, 7, 20), (Benefit(BenefitType.WIDOW, (2023, 9), 2000),)
)


def with_date_of_death(year, day, member=RAE):
    """The year with a claim for ``member`` that has a date of death."""
    claim = replace(claims_of([member], 2023)[member.name, RIB])
    claims = {
        **year.claims,
        (member.name, RIB): replace(claim, death_date=day),
    }
    return replace(year, claims=claims)


def test_the_dead_are_not_paid_in_a_later_year():
    """Rae dies in September 2023 and has lost nine months by then.

    Listed again in January 2024 she would get 1,600, and more from
    November on. Her widower goes on without her.
    """
    results = run([RAE, WILL], range(2021, 2024))
    assert reasons(results) == dict.fromkeys(range(2021, 2024))
    assert len(withheld(results, "rae")) == 9
    state = results[-1].state
    error = error_of(state, family_year(2024, [RAE_LISTED]))
    assert error.reason == "paid_after_death"
    assert "2023-09" in str(error) and "2024-01" in str(error)
    assert state.people["rae"].death == YearMonth(2023, 9)
    after = y.run_years(
        state, [family_year(n, [RAE, WILL]) for n in (2024, 2025)], **SETTINGS
    )
    assert reasons(after) == {2024: None, 2025: None}
    assert after[-1].state.people["rae"].death == YearMonth(2023, 9)
    # 70 of 84 months early: 2,000 less 475.
    assert rate(after, "will", 2024, 1) == rate(after, "will", 2025, 12)
    assert rate(after, "will", 2024, 1) == 1525


def test_a_dead_worker_whose_claim_is_still_listed_has_no_raise():
    """The claim alone pays nothing, also in the month of the raise."""
    state = run([RAE, WILL], range(2021, 2024))[-1].state
    year = family_year(2024, [RAE, WILL])
    for day in (None, date(2023, 9, 30)):
        result = y.run_year(state, with_date_of_death(year, day), **SETTINGS)
        assert (result.reason, result.raises) == (None, ())


@pytest.mark.parametrize("month", [9, 10])
def test_a_claim_s_date_of_death_stops_later_months_of_the_same_year(month):
    """Rae's claim says 14 September 2023, and the record pays on.

    The month of death itself has no benefit either.
    """
    opening = run([RAE_LISTED], [2021, 2022])[-1].state
    unsaid = replace(RAE, dies=None)
    listed = family_year(
        2023, [unsaid], edit=also_paid("rae", [month], 1600, 2000)
    )
    error = error_of(opening, with_date_of_death(listed, date(2023, 9, 14)))
    assert error.reason == "paid_after_death"
    assert f"benefit in 2023-{month:02}" in str(error)


@pytest.mark.parametrize(
    ("death_month", "reason"),
    [(9, None), (10, "death_differs"), (None, "death_differs")],
)
def test_the_record_and_the_claim_name_the_same_month_of_death(
    death_month, reason
):
    """The ledger goes by the record, so silence there isn't enough."""
    opening = run([RAE_LISTED], [2021, 2022])[-1].state
    year = with_date_of_death(
        family_year(2023, [RAE], edit=edited(death_month=death_month)),
        date(2023, 9, 14),
    )
    if reason is None:
        result = y.run_year(opening, year, **SETTINGS)
        assert result.state.people["rae"].death == YearMonth(2023, 9)
    else:
        assert error_of(opening, year).reason == reason


def test_a_claim_s_date_of_death_agrees_with_the_state():
    state = run([RAE, WILL], range(2021, 2024))[-1].state
    year = family_year(2024, [RAE, WILL])
    error = error_of(state, with_date_of_death(year, date(2023, 10, 1)))
    assert error.reason == "death_differs"
    assert "2023-09" in str(error) and "2023-10" in str(error)


@pytest.mark.parametrize("month", [9, 12])
def test_a_death_before_a_month_already_paid_stops_the_run(month):
    """All of 2023 is paid, and then a claim says that Rae died in it."""
    will = replace(
        WILL, benefits=(replace(WILL.benefits[0], first=(2024, 1)),)
    )
    state = run([RAE_LISTED, will], range(2021, 2024))[-1].state
    assert state.people["rae"].death is None
    assert state.people["rae"].last_benefit == YearMonth(2023, 12)
    year = family_year(2024, [RAE, will])
    error = error_of(state, with_date_of_death(year, date(2023, month, 14)))
    assert error.reason == "paid_after_death"
    assert f"died in 2023-{month:02} and had" in str(error)
    assert "a benefit in 2023-12" in str(error)
    # A death in January explains the last month paid.
    known = with_date_of_death(year, date(2024, 1, 14))
    result = y.run_year(state, known, **SETTINGS)
    assert result.state.people["rae"].death == YearMonth(2024, 1)


def test_a_year_without_a_benefit_keeps_the_last_month_paid():
    """Nothing is paid in 2022, and then a claim says June 2021."""
    rae = replace(
        RAE_LISTED, benefits=(replace(ROSA.benefits[0], last=(2021, 12)),)
    )
    state = run([rae], [2021, 2022])[-1].state
    assert state.people["rae"].last_benefit == YearMonth(2021, 12)
    year = with_date_of_death(family_year(2023, [rae]), date(2021, 6, 14))
    error = error_of(state, year)
    assert error.reason == "paid_after_death"
    assert "2021-06" in str(error) and "2021-12" in str(error)


def test_a_refused_year_remembers_a_death_too():
    opening = run([RAE_LISTED], [2021, 2022])[-1].state
    year = family_year(2023, [RAE], maximum_stated=False)
    refused = y.run_year(opening, year, **SETTINGS)
    assert refused.reason == "family_maximum_not_stated"
    assert refused.state.people["rae"].death == YearMonth(2023, 9)
    error = error_of(refused.state, family_year(2024, [RAE_LISTED]))
    assert error.reason == "paid_after_death"


def test_a_dead_wife_is_not_paid_on_her_husband_s_record():
    steady = replace(
        HAL, benefits=(replace(HAL.benefits[0], reduced=False),), pay={}
    )
    wen = replace(
        WEN,
        benefits=(replace(WEN.benefits[0], last=(2024, 5)),),
        pay={},
        dies=(2024, 6),
    )
    state = run([steady, wen], [2023, 2024])[-1].state
    error = error_of(state, family_year(2025, [steady, WEN]))
    assert error.reason == "paid_after_death"
    assert "wen" in str(error)


def test_a_dead_worker_s_record_is_a_survivors_record():
    """In 2024 Rae isn't a living worker with a divorced husband."""
    state = run([RAE], range(2021, 2024))[-1].state
    alf = Member(
        "alf",
        date(1960, 3, 25),
        (Benefit(BenefitType.DIVORCED_SPOUSE, (2024, 1), 1000),),
    )
    joining = {"alf": y.Joining(alf.birth, GraceYearState())}
    year = family_year(2024, [replace(RAE, dies=None), alf], joining)
    error = error_of(state, year)
    assert error.reason == "death_differs"
    assert "2023-09" in str(error)


def test_a_survivors_record_says_that_its_worker_is_dead():
    """Nobody gives Rae's month of death, but Will is paid from January."""
    will = replace(
        WILL, benefits=(replace(WILL.benefits[0], first=(2024, 1)),)
    )
    state = run([RAE_LISTED, will], range(2021, 2024))[-1].state

    def of_rae(record):
        return replace(record, nh_id="rae")

    year = family_year(2024, [RAE, will], edit=of_rae)
    after = y.run_year(state, year, **SETTINGS)
    assert after.state.people["rae"].death is None
    assert after.state.people["rae"].dead_by == YearMonth(2024, 1)
    error = error_of(after.state, family_year(2025, [RAE_LISTED]))
    assert error.reason == "paid_after_death"
    assert "died by 2024-01" in str(error)
    # A worker who dies in September isn't dead all year.
    late = with_date_of_death(year, date(2024, 9, 14))
    assert error_of(state, late).reason == "death_differs"


def dying(month):
    """The end of an old-age benefit in ``month``, by death."""
    return [
        TerminationEvent(
            month, BenefitType.RIB, reason=TerminationReason.DEATH
        )
    ]


#: 22 months early: 1,800 less 220. She loses six months of 2023.
RAE_2023 = replace(
    RAE_LISTED,
    benefits=(Benefit(BenefitType.RIB, (2023, 1), 1800),),
    pay={2023: pay(3350)},
)


def test_a_death_that_ends_a_benefit_in_december_counts_in_january():
    """Relisted in 2024 she'd get 1,580, and 1,640 from November on."""
    results = run([RAE_2023], [2023], endings={"rae": dying(12)})
    assert withheld(results, "rae") == {(2023, m): 1580 for m in range(1, 7)}
    state = results[-1].state
    assert state.people["rae"].death == YearMonth(2024, 1)
    error = error_of(state, family_year(2024, [RAE_2023]))
    assert error.reason == "paid_after_death"
    assert "2024-01" in str(error)
    # Without the word on her death she goes on, as before.
    alive = run([RAE_2023], [2023, 2024])
    assert rate(alive, "rae", 2024, 10) == 1580
    assert rate(alive, "rae", 2024, 11) == 1640
    # Another ending in December isn't a death.
    normal = [TerminationEvent(12, BenefitType.RIB)]
    other = run([RAE_2023], [2023], endings={"rae": normal})
    assert other[-1].state.people["rae"].death is None


def test_a_death_that_ends_a_benefit_agrees_with_the_record_and_the_claim():
    opening = run([RAE_LISTED], [2021, 2022])[-1].state
    agreed = family_year(2023, [RAE], endings={"rae": dying(8)})
    result = y.run_year(opening, agreed, **SETTINGS)
    assert result.reason is None
    assert result.state.people["rae"].death == YearMonth(2023, 9)
    silent = family_year(
        2023, [replace(RAE, dies=None)], endings={"rae": dying(8)}
    )
    assert error_of(opening, silent).reason == "death_differs"
    for day, reason in [
        (date(2023, 9, 14), None),
        (date(2023, 10, 14), "death_differs"),
    ]:
        year = with_date_of_death(agreed, day)
        if reason is None:
            assert y.run_year(opening, year, **SETTINGS).reason is None
        else:
            assert error_of(opening, year).reason == reason


def test_a_refused_year_remembers_a_death_that_ended_a_benefit():
    refused = run(
        [RAE_2023], [2023], endings={"rae": dying(12)}, maximum_stated=False
    )[-1]
    assert refused.reason == "family_maximum_not_stated"
    assert refused.state.people["rae"].death == YearMonth(2024, 1)


WILL_2024 = replace(
    WILL, benefits=(replace(WILL.benefits[0], first=(2024, 1)),)
)


def on_rae_s_record(record):
    return replace(record, nh_id="rae")


def test_a_worker_who_never_joined_stays_dead():
    """Will's record of 2024 names Rae, and nobody has given her history."""
    results = run([WILL_2024], [2024, 2025], edit=on_rae_s_record)
    assert [r.state.dead for r in results] == [{"rae": YearMonth(2024, 1)}] * 2
    state = results[0].state
    living = replace(
        RAE_LISTED,
        benefits=(replace(ROSA.benefits[0], original=1800, reduced=False),),
        pay={},
    )

    def joined_as(history):
        return family_year(2025, [living], {"rae": history})

    error = error_of(state, joined_as(y.Joining(RAE.birth, None)))
    assert error.reason == "paid_after_death"
    assert "died by 2024-01" in str(error) and "2025-01" in str(error)
    for facts, reason in [
        ({"death": YearMonth(2024, 2)}, "death_differs"),
        ({"last_benefit": YearMonth(2024, 1)}, "paid_after_death"),
    ]:
        history = y.Joining(RAE.birth, None, **facts)
        assert error_of(state, joined_as(history)).reason == reason
    # Her history can come later, with a date or without one.
    for facts, death, dead_by in [
        ({}, None, YearMonth(2024, 1)),
        ({"dead_by": YearMonth(2023, 11)}, None, YearMonth(2023, 11)),
        ({"dead_by": YearMonth(2024, 5)}, None, YearMonth(2024, 1)),
        ({"death": YearMonth(2023, 9)}, YearMonth(2023, 9), None),
        ({"death": YearMonth(2024, 1)}, YearMonth(2024, 1), None),
    ]:
        joining = {"rae": y.Joining(RAE.birth, None, **facts)}
        year = family_year(2025, [WILL_2024], joining, edit=on_rae_s_record)
        after = y.run_year(state, year, **SETTINGS).state
        assert after.dead == {}
        rae = after.people["rae"]
        assert (rae.death, rae.dead_by) == (death, dead_by)


@pytest.mark.parametrize(
    ("day", "reason"),
    [
        (date(2023, 9, 14), None),
        # A death in January leaves no benefit in the year either.
        (date(2024, 1, 14), None),
        (date(2024, 2, 14), "death_differs"),
    ],
)
def test_a_date_of_death_can_come_after_the_survivors_record(day, reason):
    """The run opens in 2024, and Rae's date is known in 2025.

    Will gets 2,000 less 447.90, 66 of 84 months early, whatever the date is.
    """
    rae = replace(
        RAE, benefits=(replace(ROSA.benefits[0], last=(2023, 8)),), pay={}
    )
    joining = {
        m.name: y.Joining(m.birth, GraceYearState()) for m in (rae, WILL)
    }
    years = {
        n: family_year(
            n,
            [WILL_2024],
            joining if n == 2024 else None,
            edit=on_rae_s_record,
        )
        for n in (2024, 2025, 2026)
    }
    listed = claims_of([rae], 2023)
    first = replace(years[2024], claims={**years[2024].claims, **listed})
    opening = y.FamilyState(2023, {}, {})
    state = y.run_year(opening, first, **SETTINGS).state
    dated = with_date_of_death(years[2025], day)
    if reason is not None:
        error = error_of(state, dated)
        assert error.reason == reason
        assert "died by 2024-01" in str(error)
        return
    results = y.run_years(state, [dated, years[2026]], **SETTINGS)
    assert reasons(results) == {2025: None, 2026: None}
    month = YearMonth(day.year, day.month)
    assert results[-1].state.people["rae"].death == month
    assert results[-1].state.people["rae"].dead_by is None
    assert {rate(results, "will", 2025, m) for m in range(1, 13)} == {
        F("1552.1")
    }


def test_a_family_that_learns_of_a_death_two_years_late():
    """2022 to 2025. Rae's benefit stops in August 2023, and nobody says why.

    Will is a widower on her record from January 2024 on, and a claim gives
    the day of her death in 2025.
    """
    rae = replace(RAE, dies=None)
    joining = {
        m.name: y.Joining(m.birth, GraceYearState()) for m in (rae, WILL_2024)
    }
    years = [
        family_year(2022, [rae], joining),
        family_year(2023, [rae]),
        family_year(2024, [WILL_2024], edit=on_rae_s_record),
    ]
    opening = y.FamilyState(2021, {}, {})
    results = y.run_years(opening, years, **SETTINGS)
    known = [r.state.people["rae"] for r in results]
    assert [p.last_benefit for p in known] == [
        YearMonth(2022, 12),
        YearMonth(2023, 8),
        YearMonth(2023, 8),
    ]
    assert [p.dead_by for p in known] == [None, None, YearMonth(2024, 1)]
    assert [p.death for p in known] == [None] * 3
    last = family_year(2025, [WILL_2024], edit=on_rae_s_record)
    state = results[-1].state
    result = y.run_year(
        state, with_date_of_death(last, date(2023, 9, 14)), **SETTINGS
    )
    assert result.reason is None
    assert result.state.people["rae"].death == YearMonth(2023, 9)
    assert rate([result], "will", 2025, 12) == rate(results, "will", 2024, 1)
    for day, reason in [
        (date(2023, 8, 31), "paid_after_death"),
        (date(2024, 2, 1), "death_differs"),
    ]:
        assert error_of(state, with_date_of_death(last, day)).reason == reason
    # On the list of 2025 without a word on her death, she stops the run.
    assert error_of(state, family_year(2025, [RAE_LISTED])).reason == (
        "paid_after_death"
    )


def test_nobody_claims_after_the_month_of_death():
    """As in ``arf``: a claim can start in the month of death, not later."""
    state = run([RAE], range(2021, 2024))[-1].state
    year = family_year(2024, [WILL], {"will": y.Joining(WILL.birth, None)})

    def claimed(first):
        claim = ARFClaim(WIDOW, RAE.birth, YearMonth(*first), F(900))
        return replace(year, claims={**year.claims, ("rae", WIDOW): claim})

    late = replace(state, people={"rae": state.people["rae"]})
    error = error_of(late, claimed((2024, 3)))
    assert error.reason == "claim_not_possible"
    assert "2023-09" in str(error) and "2024-03" in str(error)
    # The same in the year of the death itself.
    opening = run([RAE_LISTED], [2021, 2022])[-1].state
    year = family_year(2023, [RAE])
    assert error_of(opening, claimed((2023, 10))).reason == (
        "claim_not_possible"
    )
    assert y.run_year(opening, claimed((2023, 9)), **SETTINGS).reason is None


@pytest.mark.parametrize(
    ("month", "silent"), [((2024, 3), "death_differs"), (None, None)]
)
def test_a_living_worker_s_record_names_a_death_known_only_roughly(
    month, silent
):
    """Somebody knows that Rae died by June 2024, and has no date."""
    by = None if month is None else YearMonth(2024, 6)
    history = y.Joining(RAE.birth, GraceYearState(), dead_by=by)
    rae = replace(
        RAE_LISTED,
        benefits=(replace(ROSA.benefits[0], last=(2024, 2)),),
        pay={},
    )
    opening = y.FamilyState(2023, {}, {})
    year = family_year(2024, [rae], {"rae": history})
    if silent is None:
        assert y.run_year(opening, year, **SETTINGS).reason is None
        return
    assert error_of(opening, year).reason == silent
    named = family_year(2024, [replace(rae, dies=month)], {"rae": history})
    person = y.run_year(opening, named, **SETTINGS).state.people["rae"]
    assert (person.death, person.dead_by) == (YearMonth(*month), None)
    late = family_year(2024, [replace(rae, dies=(2024, 7))], {"rae": history})
    assert error_of(opening, late).reason == "death_differs"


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


# The first month of a claim, and the months before it


def joined(member, year, **options):
    """The first year of one person, who joins in it."""
    joining = {member.name: y.Joining(member.birth, GraceYearState())}
    return family_year(year, [member], joining, **options)


@pytest.mark.parametrize(
    ("type_", "birth", "benefit"),
    [
        # 62 on 19 January, so throughout February first: 59 months early.
        (BenefitType.RIB, date(1960, 1, 20), F("915.4")),
        # 60 on 19 February: 84 months early.
        (BenefitType.WIDOW, date(1962, 2, 20), F("929.5")),
    ],
)
def test_no_worker_or_widow_is_paid_before_the_claim(type_, birth, benefit):
    """The claim starts in February 2022, and the record in January."""
    ann = Member("ann", birth, (Benefit(type_, (2022, 2), 1300),))
    opening = y.FamilyState(2021, {}, {})
    early = joined(ann, 2022, edit=also_paid("ann", [1], 1300))
    error = error_of(opening, early)
    assert error.reason == "paid_before_claim"
    for fact in ("1 person", "ann", "2022-01", "2022-02"):
        assert fact in str(error)
    result = y.run_year(opening, joined(ann, 2022), **SETTINGS)
    assert [rate([result], "ann", 2022, m) for m in (1, 2)] == [0, benefit]


def test_everybody_paid_before_the_claim_is_counted():
    """Two widows, one a year ahead of a claim that is listed already."""
    beth = Member(
        "beth",
        date(1962, 2, 20),
        (Benefit(BenefitType.WIDOW, (2022, 2), 900),),
    )
    cora = replace(
        beth,
        name="cora",
        benefits=(replace(beth.benefits[0], first=(2023, 5)),),
    )
    joining = {
        m.name: y.Joining(m.birth, GraceYearState()) for m in (beth, cora)
    }

    def edit(record):
        record = also_paid("beth", [1], 900)(record)
        return also_paid("cora", [6, 7], 900)(record)

    year = family_year(2022, [beth, cora], joining, edit=edit)
    ahead = claims_of([cora], 2023)
    year = replace(year, claims={**year.claims, **ahead})
    error = error_of(y.FamilyState(2021, {}, {}), year)
    assert error.reason == "paid_before_claim"
    for fact in ("2 people", "2022-01", "2022-02", "2022-06", "2023-05"):
        assert fact in str(error)


SPOUSES = (BenefitType.SPOUSE, BenefitType.DIVORCED_SPOUSE)
STEADY = replace(
    HAL, benefits=(replace(HAL.benefits[0], reduced=False),), pay={}
)


@pytest.mark.parametrize(
    ("type_", "care", "possible"),
    [
        (BenefitType.SPOUSE, [(2022, 1)], True),
        # A child in care before the first benefit, or after it.
        (BenefitType.SPOUSE, [(2021, 6), (2022, 5)], False),
        (BenefitType.SPOUSE, [(2022, 2)], False),
        (BenefitType.SPOUSE, [], False),
        (BenefitType.DIVORCED_SPOUSE, [(2022, 1)], False),
        (BenefitType.DIVORCED_SPOUSE, [], False),
    ],
)
def test_only_a_child_in_care_pays_a_spouse_before_her_claim(
    type_, care, possible
):
    """Wen gets 1,000 in January and claims the reduced benefit later.

    Without a child in care in January, her first month is the claim's. A
    divorced spouse can't use a child in care at all.
    """
    wen = Member("wen", date(1960, 1, 20), (Benefit(type_, (2022, 2), 1000),))
    options = {
        "edit": also_paid("wen", [1], 1000),
        "child_in_care_months": frozenset(YearMonth(*m) for m in care),
    }
    if possible:
        results = run([STEADY, wen], [2022], **options)
        assert reasons(results) == {2022: None}
        rates = [rate(results, "wen", 2022, m) for m in (1, 2)]
        assert rates == [1000, F("654.1")]
        return
    with pytest.raises(y.EarningsTestYearsError) as caught:
        run([STEADY, wen], [2022], **options)
    assert caught.value.reason == "paid_before_claim"
    for fact in ("1 person", "wen", "2022-01", "2022-02", "child in care"):
        assert fact in str(caught.value)


def test_a_widow_s_condition_changes_nothing_for_a_worker():
    """Ann's claim starts in February 2022, and the record in January."""
    ann = Member(
        "ann", date(1960, 1, 20), (Benefit(BenefitType.RIB, (2022, 2), 1300),)
    )
    flag = {"conditions": frozenset({ARFUnsupportedReason.DISABLED_WIDOW})}
    opening = y.FamilyState(2021, {}, {})
    early = joined(ann, 2022, edit=also_paid("ann", [1], 1300), **flag)
    error = error_of(opening, early)
    assert error.reason == "paid_before_claim"
    assert "2022-01" in str(error) and "2022-02" in str(error)
    # Nor does it excuse a rate below the 915.40 of 59 months.
    low = [0, *[900] * 11]
    lower = joined(ann, 2022, edit=edited(gross_rates=low), **flag)
    assert error_of(opening, lower).reason == "rates_differ"
    # A whole benefit doesn't become a reduced one either.
    whole = replace(ann, benefits=(replace(ann.benefits[0], reduced=False),))
    state = run([whole], [2022])[-1].state
    later = replace(ann, benefits=(replace(ann.benefits[0], first=(2023, 1)),))
    assert error_of(state, family_year(2023, [later], **flag)).reason == (
        "claim_differs"
    )


def test_a_widow_whose_disability_is_gone_from_the_claim_stops_the_run():
    """She's paid in 2022 as a disabled widow, ahead of the claim."""
    ill = Member(
        "ill",
        date(1962, 2, 20),
        (Benefit(BenefitType.WIDOW, (2023, 2), 1500),),
    )
    flag = {"conditions": frozenset({ARFUnsupportedReason.DISABLED_WIDOW})}
    paid = also_paid("ill", range(1, 13), F("1072.5"), 1500)
    year = joined(ill, 2022, edit=paid)
    year = replace(year, claims=claims_of([ill], 2023, **flag))
    state = y.run_year(y.FamilyState(2021, {}, {}), year, **SETTINGS).state
    kept = y.run_year(state, family_year(2023, [ill], **flag), **SETTINGS)
    assert kept.reason is None
    assert error_of(state, family_year(2023, [ill])).reason == "claim_differs"


def test_a_disabled_widow_is_paid_before_the_months_that_count():
    """Her months of reduction start at 60, whenever she was entitled."""
    ill = Member(
        "ill",
        date(1962, 2, 20),
        (Benefit(BenefitType.WIDOW, (2022, 2), 1500),),
    )
    results = run(
        [ill],
        [2022],
        edit=also_paid("ill", [1], F("1072.5"), 1500),
        conditions=frozenset({ARFUnsupportedReason.DISABLED_WIDOW}),
    )
    assert reasons(results) == {2022: None}


@pytest.mark.parametrize(
    ("type_", "birth"),
    [
        (BenefitType.RIB, date(1958, 3, 10)),
        (BenefitType.WIDOW, date(1960, 3, 10)),
    ],
)
def test_a_whole_benefit_does_not_become_a_reduced_one(type_, birth):
    """Paid whole in 2021, and then claimed from January 2022.

    Only a spouse can choose the reduced benefit after months of a whole one.
    """
    before = Benefit(type_, (2021, 11), 1300, reduced=False)
    opening = run([Member("ann", birth, (before,))], [2021])[-1].state
    after = Member("ann", birth, (Benefit(type_, (2022, 1), 1300),))
    error = error_of(opening, family_year(2022, [after]))
    assert error.reason == "claim_differs"
    assert "2022-01" in str(error)


@pytest.mark.parametrize("type_", SPOUSES)
@pytest.mark.parametrize(
    ("day", "first", "benefit"),
    [
        # Born on the 1st, she is 62 on 31 December and not all that month.
        (1, (2022, 1), F("662.5")),
        (1, (2021, 12), None),
        (2, (2022, 1), 650),
        (2, (2021, 12), None),
        (20, (2022, 2), F("654.1")),
        (20, (2022, 1), None),
    ],
)
def test_by_age_alone_a_spouse_starts_in_the_first_whole_month_at_62(
    type_, day, first, benefit
):
    wen = Member("wen", date(1960, 1, day), (Benefit(type_, first, 1000),))
    if benefit is not None:
        results = run([STEADY, wen], [2022])
        assert rate(results, "wen", *first) == benefit
        return
    with pytest.raises(y.EarningsTestYearsError) as caught:
        run([STEADY, wen], [first[0]])
    assert caught.value.reason == "claim_not_possible"
    whole = "2022-02" if day == 20 else "2022-01"
    assert whole in str(caught.value)


@pytest.mark.parametrize(
    ("care", "possible"),
    [
        ([(2022, 1)], True),
        ([(2021, 12)], False),
        ([(2020, 3)], False),
        ([(2022, 2)], False),
        ([], False),
    ],
)
def test_a_child_in_care_lets_a_spouse_start_in_the_month_she_is_62(
    care, possible
):
    """Only a child in care in January 2022 itself opens that month."""
    wen = Member(
        "wen",
        date(1960, 1, 20),
        (Benefit(BenefitType.SPOUSE, (2022, 1), 1000),),
    )
    months = frozenset(YearMonth(*month) for month in care)
    if possible:
        results = run([STEADY, wen], [2022, 2023], child_in_care_months=months)
        assert reasons(results) == {2022: None, 2023: None}
        return
    with pytest.raises(y.EarningsTestYearsError) as caught:
        run([STEADY, wen], [2022], child_in_care_months=months)
    assert caught.value.reason == "claim_not_possible"


def test_a_history_can_name_a_whole_benefit_before_the_run():
    """Wen had her child in care and a whole benefit in 2021, says 2022."""
    wen = Member(
        "wen",
        date(1960, 1, 20),
        (Benefit(BenefitType.SPOUSE, (2022, 1), 1000),),
    )
    whole = y.Joining(wen.birth, GraceYearState(), paid_whole={SPOUSE})
    joining = {"hal": y.Joining(STEADY.birth, GraceYearState()), "wen": whole}
    year = family_year(2022, [STEADY, wen], joining)
    result = y.run_year(y.FamilyState(2021, {}, {}), year, **SETTINGS)
    assert rate([result], "wen", 2022, 1) == 650


def test_a_child_in_care_before_the_benefit_began_proves_nothing():
    """Hal starts in July 2022, the month in which Wen turns 62.

    Her child was in care in March, when nobody had a benefit. So she starts
    in August, 59 months early, and not in July for 650.
    """
    hal = replace(
        HAL, benefits=(replace(HAL.benefits[0], first=(2022, 7)),), pay={}
    )
    wen = Member(
        "wen",
        date(1960, 7, 20),
        (Benefit(BenefitType.SPOUSE, (2022, 7), 1000),),
    )

    def starting(first):
        """Wen's first claim, which names her child in March only."""
        wife = replace(wen, benefits=(replace(wen.benefits[0], first=first),))
        joining = {
            m.name: y.Joining(m.birth, GraceYearState()) for m in (hal, wife)
        }
        year = family_year(2022, [hal, wife], joining)
        claim = replace(
            year.claims["wen", SPOUSE],
            child_in_care_months=frozenset({YearMonth(2022, 3)}),
        )
        return replace(year, claims={**year.claims, ("wen", SPOUSE): claim})

    opening = y.FamilyState(2021, {}, {})
    error = error_of(opening, starting((2022, 7)))
    assert error.reason == "claim_not_possible"
    assert "2022-08" in str(error)
    result = y.run_year(opening, starting((2022, 8)), **SETTINGS)
    assert rate([result], "wen", 2022, 8) == F("654.1")


def ahead_in_2021(member, **changes):
    """2021 with Hal's benefit, and ``member``'s claim listed ahead."""
    joining = {
        m.name: y.Joining(m.birth, GraceYearState()) for m in (STEADY, member)
    }
    year = family_year(2021, [STEADY, member], joining)
    ahead = claims_of([member], 2022, **changes)
    year = replace(year, claims={**year.claims, **ahead})
    return y.run_year(y.FamilyState(2020, {}, {}), year, **SETTINGS).state


JANUARY = frozenset({YearMonth(2022, 1)})


def test_a_child_expected_in_care_who_is_gone_opens_no_month():
    """In 2021 the claim of January 2022 expects a child in care."""
    wen = Member(
        "wen",
        date(1960, 1, 20),
        (Benefit(BenefitType.SPOUSE, (2022, 1), 1000),),
    )
    state = ahead_in_2021(wen, child_in_care_months=JANUARY)
    error = error_of(state, family_year(2022, [STEADY, wen]))
    assert error.reason == "claim_not_possible"
    assert "2022-02" in str(error)
    # The claim can move to the first whole month at 62.
    later = replace(wen, benefits=(replace(wen.benefits[0], first=(2022, 2)),))
    moved = y.run_year(state, family_year(2022, [STEADY, later]), **SETTINGS)
    assert rate([moved], "wen", 2022, 2) == F("654.1")
    # With the child still there, January stands, and has to stand in 2023.
    care = {"child_in_care_months": JANUARY}
    there = y.run_year(
        state, family_year(2022, [STEADY, wen], **care), **SETTINGS
    )
    assert rate([there], "wen", 2022, 1) == 650
    after = family_year(2023, [STEADY, wen], **care)
    assert y.run_year(there.state, after, **SETTINGS).reason is None
    error = error_of(there.state, family_year(2023, [STEADY, wen]))
    assert error.reason == "claim_not_possible"


def test_a_claim_listed_ahead_moves_until_the_year_of_its_first_month():
    """Ann's claim of March 2022 is listed in 2021."""
    ann = Member(
        "ann", date(1958, 3, 10), (Benefit(BenefitType.RIB, (2022, 3), 1300),)
    )
    state = ahead_in_2021(ann)
    for first in [(2022, 1), (2022, 6)]:
        moved = replace(ann, benefits=(replace(ann.benefits[0], first=first),))
        result = y.run_year(state, family_year(2022, [moved]), **SETTINGS)
        assert result.reason is None
        # From 2023 on it stands.
        assert error_of(result.state, family_year(2023, [ann])).reason == (
            "claim_differs"
        )
    past = replace(ann, benefits=(replace(ann.benefits[0], first=(2021, 12)),))
    assert error_of(state, family_year(2022, [past])).reason == (
        "claim_differs"
    )


def test_a_claim_left_out_in_its_first_year_never_began():
    """Ann's claim of March 2022 is listed in 2021, and not in 2022."""
    ann = Member(
        "ann", date(1958, 3, 10), (Benefit(BenefitType.RIB, (2022, 3), 1300),)
    )
    state = ahead_in_2021(ann)
    assert ("ann", RIB) in state.claims
    state = y.run_year(state, family_year(2022, [STEADY]), **SETTINGS).state
    assert ("ann", RIB) not in state.claims
    assert error_of(state, family_year(2023, [ann])).reason == (
        "claim_differs"
    )
    later = replace(ann, benefits=(replace(ann.benefits[0], first=(2023, 5)),))
    result = y.run_year(state, family_year(2023, [later]), **SETTINGS)
    # 18 months early: 1,300 less 130.
    assert rate([result], "ann", 2023, 5) == 1170


def test_a_claim_that_rests_on_a_child_starts_with_a_benefit():
    """The claim names January 2022, and the record starts in February.

    That would be 60 months early for good, and not 59.
    """
    wen = Member(
        "wen",
        date(1960, 1, 20),
        (Benefit(BenefitType.SPOUSE, (2022, 1), 1000),),
    )
    with pytest.raises(y.EarningsTestYearsError) as caught:
        run(
            [STEADY, wen],
            [2022],
            edit=not_paid("wen", [1]),
            child_in_care_months=JANUARY,
        )
    assert caught.value.reason == "claim_not_possible"
    assert "2022-01" in str(caught.value)


def test_a_claim_ahead_that_a_death_overtakes_refuses_nothing():
    """Hal dies in June 2022. Wen would have claimed as a wife from July."""
    hal = replace(
        STEADY,
        benefits=(replace(STEADY.benefits[0], last=(2022, 5)),),
        dies=(2022, 6),
    )
    wen = Member(
        "wen",
        date(1960, 7, 20),
        (
            Benefit(BenefitType.SPOUSE, (2022, 1), 1000, (2022, 5)),
            Benefit(BenefitType.WIDOW, (2022, 6), 2000, span=80),
        ),
    )
    joining = {
        m.name: y.Joining(m.birth, GraceYearState()) for m in (hal, wen)
    }
    year = family_year(2022, [hal, wen], joining)
    care = frozenset(YearMonth(2022, m) for m in range(1, 8))
    ahead = ARFClaim(
        SPOUSE,
        wen.birth,
        YearMonth(2022, 7),
        F(1000),
        child_in_care_months=care,
    )
    year = replace(year, claims={**year.claims, ("wen", SPOUSE): ahead})
    result = y.run_year(y.FamilyState(2021, {}, {}), year, **SETTINGS)
    assert result.reason is None


# --- A divorced spouse and a child in care ----------------------------------


def with_a_child(type_, birth, years, first, **facts):
    """Hal, and Wen with her child of ten in care all the time."""
    wen = Member("wen", birth, (Benefit(type_, first, 1000, **facts),))
    care = frozenset(YearMonth(n, m) for n in years for m in range(1, 13))
    return run([STEADY, wen], years, child_in_care_months=care)


def test_a_divorced_spouse_of_55_with_a_child_gets_nothing():
    facts = date(1967, 3, 20), [2022], (2022, 1)
    results = with_a_child(BenefitType.SPOUSE, *facts, reduced=False)
    assert {rate(results, "wen", 2022, m) for m in range(1, 13)} == {1000}
    with pytest.raises(y.EarningsTestYearsError) as caught:
        with_a_child(BenefitType.DIVORCED_SPOUSE, *facts, reduced=False)
    assert caught.value.reason == "claim_not_possible"
    for fact in ("wen", "divorced", "2022-01", "2029-04"):
        assert fact in str(caught.value)


def test_a_child_in_care_opens_no_month_of_62_for_a_divorced_spouse():
    facts = date(1960, 1, 20), [2022], (2022, 1)
    results = with_a_child(BenefitType.SPOUSE, *facts)
    assert reasons(results) == {2022: None}
    with pytest.raises(y.EarningsTestYearsError) as caught:
        with_a_child(BenefitType.DIVORCED_SPOUSE, *facts)
    assert caught.value.reason == "claim_not_possible"
    assert "2022-02" in str(caught.value)


def test_a_divorced_spouse_has_a_whole_benefit_from_retirement_age_only():
    """Born on 20 January 1957, Wen is 66 and six months in July 2023."""
    born, type_ = date(1957, 1, 20), BenefitType.DIVORCED_SPOUSE
    wen = Member(
        "wen", born, (Benefit(type_, (2023, 7), 1000, reduced=False),)
    )
    results = run([STEADY, wen], [2023])
    assert rate(results, "wen", 2023, 7) == 1000
    early = replace(wen, benefits=(replace(wen.benefits[0], first=(2023, 6)),))
    with pytest.raises(y.EarningsTestYearsError) as caught:
        run([STEADY, early], [2023])
    assert caught.value.reason == "paid_before_claim"
    assert "2023-06" in str(caught.value) and "2023-07" in str(caught.value)
    # A married one can have had a child in care.
    married = replace(
        early,
        benefits=(replace(early.benefits[0], type=BenefitType.SPOUSE),),
    )
    assert reasons(run([STEADY, married], [2023])) == {2023: None}


def test_a_divorce_ends_a_benefit_that_rested_on_a_child():
    """Wen is 60, has a child of ten and gets 1,000. She divorces in June.

    Her last month is May 2020. From February 2022, the first month that she
    is 62 throughout, she gets the benefit 59 months early.
    """
    born = date(1960, 1, 20)
    hal = replace(
        STEADY,
        birth=date(1955, 3, 10),
        benefits=(replace(STEADY.benefits[0], first=(2017, 5)),),
    )
    wife = Benefit(BenefitType.SPOUSE, (2020, 1), 1000, (2020, 5), False)
    wen = Member("wen", born, (wife,))
    end = TerminationEvent(5, BenefitType.SPOUSE, young_spouse=True)
    results = run([hal, wen], [2020, 2021], endings={})
    assert reasons(results)[2020] == "ending_not_stated"
    joining = {
        m.name: y.Joining(m.birth, GraceYearState()) for m in (hal, wen)
    }
    results = y.run_years(
        y.FamilyState(2019, {}, {}),
        [
            family_year(2020, [hal, wen], joining, endings={"wen": [end]}),
            family_year(2021, [hal]),
        ],
        **SETTINGS,
    )
    assert reasons(results) == {2020: None, 2021: None}
    state = results[-1].state
    assert state.people["wen"].last_benefit == YearMonth(2020, 5)
    # The benefit can't go on after the divorce.
    longer = Benefit(
        BenefitType.DIVORCED_SPOUSE, (2020, 6), 1000, reduced=False
    )
    both = replace(wen, benefits=(wife, longer))
    with pytest.raises(y.EarningsTestYearsError) as caught:
        run([hal, both], [2020])
    assert caught.value.reason == "claim_not_possible"
    assert "2020-06" in str(caught.value)

    def divorced(first):
        benefit = Benefit(BenefitType.DIVORCED_SPOUSE, first, 1000)
        return family_year(2022, [hal, replace(wen, benefits=(benefit,))])

    # The whole benefit as a wife opens no earlier month, and no whole one.
    assert error_of(state, divorced((2022, 1))).reason == "claim_not_possible"
    year = divorced((2022, 3))
    price = also_paid("wen", [2], 1000)
    early = replace(year, price=lambda months: price(year.price(months)))
    assert error_of(state, early).reason == "paid_before_claim"
    result = y.run_year(state, divorced((2022, 2)), **SETTINGS)
    assert rate([result], "wen", 2022, 2) == F("654.1")


def test_no_month_of_a_child_in_care_counts_for_a_divorced_spouse():
    """Otherwise the month would come back at full retirement age."""
    wen = Member(
        "wen",
        date(1960, 1, 20),
        (Benefit(BenefitType.DIVORCED_SPOUSE, (2022, 2), 1000),),
    )
    may = {"child_in_care_months": frozenset({YearMonth(2022, 5)})}
    with pytest.raises(y.EarningsTestYearsError) as caught:
        run([STEADY, wen], [2022], **may)
    assert caught.value.reason == "claim_not_possible"
    assert "2022-05" in str(caught.value)
    # A later year can't bring the month in either.
    state = run([STEADY, wen], [2022])[-1].state
    assert len(state.people["wen"].divorced) == 11
    later = family_year(2023, [STEADY, wen], **may)
    assert error_of(state, later).reason == "claim_not_possible"
    # January 2022, before the benefit, takes no month away.
    before = {"child_in_care_months": JANUARY}
    assert reasons(run([STEADY, wen], [2022], **before)) == {2022: None}


def test_a_child_in_care_opens_no_month_before_62():
    wen = Member(
        "wen",
        date(1960, 1, 20),
        (Benefit(BenefitType.SPOUSE, (2021, 12), 1000),),
    )
    care = frozenset({YearMonth(2021, 11), YearMonth(2021, 12)})
    with pytest.raises(y.EarningsTestYearsError) as caught:
        run([STEADY, wen], [2021], child_in_care_months=care)
    assert caught.value.reason == "claim_not_possible"
    assert "minimum age" in str(caught.value)


def test_a_whole_benefit_before_shows_that_a_spouse_had_a_child_in_care():
    """Wen has a whole benefit in 2021, at 61, so not by age."""
    caring = Member(
        "wen",
        date(1960, 1, 20),
        (Benefit(BenefitType.SPOUSE, (2021, 11), 1000, reduced=False),),
    )
    claimed = replace(
        caring, benefits=(Benefit(BenefitType.SPOUSE, (2022, 1), 1000),)
    )
    state = run([STEADY, caring], [2021])[-1].state
    assert state.people["wen"].paid_whole == {SPOUSE}
    years = [family_year(n, [STEADY, claimed]) for n in (2022, 2023)]
    results = y.run_years(state, years, **SETTINGS)
    assert reasons(results) == {2022: None, 2023: None}
    assert rate(results, "wen", 2022, 1) == 650


def test_a_whole_benefit_goes_on_until_a_claim_listed_ahead():
    """Whole since 2021, and from 2022 on the claim of March 2023 is listed."""
    caring = Member(
        "wen",
        date(1960, 1, 20),
        (Benefit(BenefitType.SPOUSE, (2021, 11), 1000, reduced=False),),
    )
    claimed = replace(
        caring, benefits=(Benefit(BenefitType.SPOUSE, (2023, 3), 1000),)
    )
    ahead = claims_of([claimed], 2023)
    state = run([STEADY, caring], [2021])[-1].state
    whole = family_year(2022, [STEADY, caring])
    years = [
        replace(whole, claims={**whole.claims, **ahead}),
        family_year(
            2023, [STEADY, claimed], edit=also_paid("wen", [1, 2], 1000)
        ),
    ]
    results = y.run_years(state, years, **SETTINGS)
    assert reasons(results) == {2022: None, 2023: None}
    # 46 months early: 1,000 less 291.7.
    rates = [rate(results, "wen", 2023, m) for m in (2, 3)]
    assert rates == [1000, F("708.3")]


def test_a_whole_benefit_with_a_claim_ahead_counts_a_year_later_too():
    """The claim of March 2023 names the child in 2022, and not again."""
    wen = Member(
        "wen",
        date(1960, 1, 20),
        (Benefit(BenefitType.SPOUSE, (2023, 3), 1000),),
    )
    joining = {
        m.name: y.Joining(m.birth, GraceYearState()) for m in (STEADY, wen)
    }
    first = family_year(
        2022,
        [STEADY, wen],
        joining,
        edit=also_paid("wen", range(1, 13), 1000),
    )
    care = frozenset({YearMonth(2022, 1)})
    ahead = claims_of([wen], 2023, child_in_care_months=care)
    first = replace(first, claims={**first.claims, **ahead})
    second = family_year(
        2023, [STEADY, wen], edit=also_paid("wen", [1, 2], 1000)
    )
    opening = y.FamilyState(2021, {}, {})
    results = y.run_years(opening, [first, second], **SETTINGS)
    assert reasons(results) == {2022: None, 2023: None}
    assert results[0].state.people["wen"].paid_whole == {SPOUSE}


def test_a_benefit_that_nobody_paid_shows_no_child_in_care():
    """Wen has an entry in 2021, and no month with a benefit."""
    wen = Member(
        "wen",
        date(1960, 1, 20),
        (Benefit(BenefitType.SPOUSE, (2022, 1), 1000),),
    )
    joining = {
        m.name: y.Joining(m.birth, GraceYearState()) for m in (STEADY, wen)
    }
    year = family_year(2021, [STEADY, wen], joining)
    year = replace(year, claims={**year.claims, ("wen", SPOUSE): None})
    state = y.run_year(y.FamilyState(2020, {}, {}), year, **SETTINGS).state
    assert state.people["wen"].last_benefit is None
    error = error_of(state, family_year(2022, [STEADY, wen]))
    assert error.reason == "claim_not_possible"
    # A child in care in 2021, without a benefit then, isn't enough.
    for month, reason in [
        ((2021, 11), "claim_not_possible"),
        ((2022, 1), None),
    ]:
        care = frozenset({YearMonth(*month)})
        named = family_year(2022, [STEADY, wen], child_in_care_months=care)
        if reason is None:
            assert y.run_year(state, named, **SETTINGS).reason is None
        else:
            assert error_of(state, named).reason == reason


def test_an_own_benefit_shows_no_child_in_care():
    """In 2022 Wen gets her old-age benefit, and nothing as a wife.

    So her spouse's benefit of January 2023 needs a claim from January.
    """
    own = Member(
        "wen",
        date(1957, 11, 20),
        (Benefit(BenefitType.RIB, (2022, 1), 900, last=(2022, 12)),),
    )
    wife = replace(
        own, benefits=(Benefit(BenefitType.SPOUSE, (2023, 3), 1000),)
    )
    joining = {
        m.name: y.Joining(m.birth, GraceYearState()) for m in (STEADY, own)
    }
    year = family_year(2022, [own], joining)
    year = replace(year, claims={**year.claims, ("wen", SPOUSE): None})
    state = y.run_year(y.FamilyState(2021, {}, {}), year, **SETTINGS).state
    assert state.people["wen"].last_benefit == YearMonth(2022, 12)
    assert state.people["wen"].paid_whole == frozenset()
    early = also_paid("wen", [1, 2], 1000)
    error = error_of(state, family_year(2023, [STEADY, wife], edit=early))
    assert error.reason == "paid_before_claim"
    assert "wen" in str(error) and "child in care" in str(error)


@pytest.mark.parametrize(
    ("type_", "birth", "span", "benefit"),
    [
        # 34 months early.
        (BenefitType.RIB, date(1958, 3, 10), 84, F("1054.4")),
        # A widow's own full retirement age is 66 and 8 months, so 58 of 80
        # months early: 1,300 less 268.7.
        (BenefitType.WIDOW, date(1960, 3, 10), 80, F("1031.3")),
    ],
)
def test_an_entry_that_nobody_paid_leaves_the_claim_open(
    type_, birth, span, benefit
):
    """Ann has an entry in 2021, and no month with a benefit before 2022."""
    benefits = (Benefit(type_, (2022, 1), 1300, span=span),)
    ann = Member("ann", birth, benefits)
    year = joined(ann, 2021)
    year = replace(year, claims={("ann", KINDS[type_]): None})
    state = y.run_year(y.FamilyState(2020, {}, {}), year, **SETTINGS).state
    result = y.run_year(state, family_year(2022, [ann]), **SETTINGS)
    assert result.reason is None
    assert rate([result], "ann", 2022, 1) == benefit


def test_a_history_keeps_its_own_kinds_of_whole_benefits():
    kinds = {SPOUSE}
    person = y.Joining(WEN.birth, None, paid_whole=kinds)
    kinds.add(RIB)
    assert person.paid_whole == {SPOUSE}


def test_a_spouse_s_claim_from_retirement_age_needs_no_child():
    wen = Member(
        "wen",
        date(1957, 11, 20),
        (Benefit(BenefitType.SPOUSE, (2024, 5), 1000),),
    )
    results = run([STEADY, wen], [2024])
    assert rate(results, "wen", 2024, 5) == 1000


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
        lambda: y.Joining(ROSA.birth, None, {}, date(2023, 9, 14)),
        lambda: y.Joining(ROSA.birth, None, {}, None, (2023, 8)),
        # Dead before the birth, and paid in the month of death.
        lambda: y.Joining(ROSA.birth, None, {}, YearMonth(1958, 2)),
        lambda: y.Joining(
            ROSA.birth, None, {}, YearMonth(2023, 9), YearMonth(2023, 9)
        ),
        lambda: y.Joining(ROSA.birth, None, paid_whole={"spouse"}),
        lambda: y.Joining(ROSA.birth, None, divorced={(2022, 1)}),
        lambda: y.Joining(ROSA.birth, None, dead_by=(2023, 9)),
        lambda: y.Joining(
            ROSA.birth,
            None,
            last_benefit=YearMonth(2023, 9),
            dead_by=YearMonth(2023, 9),
        ),
        lambda: y.Joining(
            ROSA.birth,
            None,
            death=YearMonth(2023, 9),
            dead_by=YearMonth(2023, 9),
        ),
        lambda: y.FamilyState(2021, {}, {}, {"rosa": date(2020, 5, 1)}),
        lambda: y.FamilyState(2021, {}, {}, {7: YearMonth(2020, 5)}),
        # Somebody with a history has the month there.
        lambda: y.FamilyState(
            2021, {"rosa": NEWCOMER}, {}, {"rosa": YearMonth(2020, 5)}
        ),
        lambda: y.FamilyYear(2022, print, {}, {}, {"rosa": [6]}),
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
