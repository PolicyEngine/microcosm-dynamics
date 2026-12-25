"""Hand the known-answer cases to the model and bring its answers back.

The files under ``cases/`` hold invented people and the answers that the
law and the published tables give for them. Every answer was worked out
twice and without the model's code. This module only carries: it builds
the inputs that the code asks for from what a case says, calls the code,
and puts the results side by side with the answers.

It holds no answer and no rule of its own. Where it would have to work out
something that the model should, the check waits. The one thing that it
brings along is the statute's parameter bundle (:data:`STATUTE`), which
the model otherwise reads from a policyengine-us checkout.

A case's ``checks`` say in ``today`` what the code does now: ``pass``,
``fail`` or ``waits``. :class:`Known` turns these words into marks. A
repair takes a mark off by writing ``pass`` into the JSON, and because the
marks are strict, a repair that forgets it fails.
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import covered_payroll
from populace_dynamics.baselines.base import pad_to_max_age, replace_awi
from populace_dynamics.baselines.tr2026_intermediate import TR2026Intermediate
from populace_dynamics.cola_track_a import (
    INVENTED_COHORT_LABEL,
    REGISTERED_ROWS,
    TrackAConfig,
    opening,
)
from populace_dynamics.cola_track_a import benefits as yearly
from populace_dynamics.engine.loop import ProjectionResult
from populace_dynamics.estimates import career, ledgers
from populace_dynamics.estimates.parameters import (
    COLASeries,
    PayrollRateLegs,
    ReportParameters,
)
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b import gross_benefits as gross

CASES = Path(__file__).with_name("cases")
#: The steps whose checks have tests. A check of another step is listed as
#: skipped. Closed runs are step 2 and open runs step 3.
STEPS_BUILT = (1,)
#: The last year of a table that a case gives "and later".
LAST_YEAR = 2100
#: What a check may name in ``raises``.
_EXCEPTIONS = {
    "AssertionError": AssertionError,
    "FamilyConfigurationUnsupported": gross.FamilyConfigurationUnsupported,
}


class KnownAnswerError(ValueError):
    """A case, or its use, that this module can't carry to the model."""


# ---------------------------------------------------------------------------
# The cases and their marks
# ---------------------------------------------------------------------------
def _mark(check: Mapping[str, Any]) -> list:
    """The pytest marks for a check's word in ``today``."""
    label, today = check["id"], check["today"]
    if today == "pass":
        return []
    if today == "waits":
        if not check["because"]:
            raise KnownAnswerError(f"{label} waits without a reason")
        return [pytest.mark.skip(reason=f"waits: {check['because']}")]
    if today != "fail":
        raise KnownAnswerError(f"{label}: unknown word {today!r} in today")
    names = [f"fault {number}" for number in check["fault"]] + check["new"]
    raises = check.get("raises", "AssertionError")
    if not names or raises not in _EXCEPTIONS:
        raise KnownAnswerError(f"{label} fails without a known name or error")
    return [
        pytest.mark.xfail(
            strict=True, raises=_EXCEPTIONS[raises], reason=", ".join(names)
        )
    ]


class Known:
    """One file of cases, and a decorator that gives its checks to tests.

    ``@known("1.1a")`` hands a test the check and its case, under the
    names ``check`` and ``case``, with the mark that the JSON asks for.
    Get it from :func:`known`.
    """

    def __init__(self, file: str, content: Mapping | None = None) -> None:
        if content is None:
            content = json.loads((CASES / file).read_text(encoding="utf-8"))
        self.file = file
        self.shared = content["shared"]
        self.cases = {case["id"]: case for case in content["cases"]}
        self.checks = {}
        self.used: set[str] = set()
        for case in content["cases"]:
            for check in case["checks"]:
                _mark(check)
                if check["id"] in self.checks:
                    raise KnownAnswerError(f"{check['id']} is there twice")
                self.checks[check["id"]] = (case, check)

    def __call__(self, check_id: str) -> Callable:
        if check_id not in self.checks:
            raise KnownAnswerError(f"{self.file} has no check {check_id}")
        if check_id in self.used:
            raise KnownAnswerError(f"{check_id} has a test already")
        case, check = self.checks[check_id]
        if check["today"] == "waits":
            raise KnownAnswerError(f"{check_id} waits: change that word first")
        self.used.add(check_id)
        return pytest.mark.parametrize(
            ("case", "check"),
            [pytest.param(case, check, id=check_id, marks=_mark(check))],
        )

    def the_rest(self) -> Callable:
        """A test that lists what has no test, and fails if one is missing.

        Call it at the end of a module, after the last check.
        """
        listed = []
        for check_id, (_, check) in self.checks.items():
            if check["today"] == "waits":
                marks = _mark(check)
            elif check["step"] not in STEPS_BUILT:
                later = f"step {check['step']} has no tests yet"
                marks = [pytest.mark.skip(reason=later)]
            else:
                continue
            listed.append(pytest.param(check_id, id=check_id, marks=marks))
        skipped = {parameter.values[0] for parameter in listed}

        @pytest.mark.parametrize(
            "check_id", [*listed, pytest.param(None, id="all others")]
        )
        def test_the_rest(check_id):
            assert self.used.isdisjoint(skipped)
            assert not set(self.checks) - self.used - skipped

        return test_the_rest


def known(file: str) -> Known:
    """The decorator for one file of cases, such as "deaths.json"."""
    return Known(file)


def rows(block: Mapping[str, Any], *columns: str) -> list[dict[str, Any]]:
    """A table of a case as one dictionary for each row.

    With ``columns``, the table must have exactly these. So a column that
    a test doesn't know can't be passed over in silence.
    """
    if columns and tuple(block["columns"]) != columns:
        unknown = set(block["columns"]) ^ set(columns)
        raise KnownAnswerError(f"unknown or missing columns {sorted(unknown)}")
    return [
        dict(zip(block["columns"], row, strict=True)) for row in block["rows"]
    ]


# ---------------------------------------------------------------------------
# Comparing
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Near:
    """The places where an answer of the model differs. Empty is true."""

    differences: tuple[str, ...]

    def __bool__(self) -> bool:
        return not self.differences

    def __repr__(self) -> str:
        if not self.differences:
            return "<no difference>"
        more = len(self.differences) - 3
        shown = "; ".join(self.differences[:3])
        return f"<{shown}{f'; and {more} more' if more > 0 else ''}>"


def _part(tolerance: Any, key: Any) -> Any:
    if isinstance(tolerance, Mapping | list | tuple):
        return tolerance[key]
    return tolerance


def _differences(got, expected, tolerance, divide_by, where) -> Iterator[str]:
    at = f"{where}: " if where else ""
    if isinstance(expected, Mapping):
        if not isinstance(got, Mapping) or set(got) != set(expected):
            yield f"{at}got the keys {list(got)}, expected {list(expected)}"
            return
        for key, value in expected.items():
            yield from _differences(
                got[key],
                value,
                _part(tolerance, key),
                divide_by,
                f"{where}.{key}" if where else str(key),
            )
    elif isinstance(expected, list | tuple):
        if len(got) != len(expected):
            yield f"{at}got {len(got)} values, expected {len(expected)}"
            return
        for index, value in enumerate(expected):
            yield from _differences(
                got[index],
                value,
                _part(tolerance, index),
                divide_by,
                f"{where}[{index}]",
            )
    elif expected is None or isinstance(expected, str | bool):
        if got != expected:
            yield f"{at}got {got!r}, expected {expected!r}"
    else:
        aim = float(expected) / divide_by
        band = float(tolerance) / math.sqrt(divide_by)
        # The model works in binary floating point, the answers in decimals.
        noise = 1e-9 + 1e-12 * abs(aim)
        number = math.nan if got is None else float(got)
        if not abs(number - aim) <= band + noise:
            within = f" within {band:.6g}" if band else ""
            yield f"{at}got {number:.10g}, expected {aim:.10g}{within}"


def near(got: Any, expected: Any, tolerance=0, divide_by=1, at="") -> Near:
    """Whether ``got`` lies within ``tolerance`` of ``expected``.

    Both may be numbers, or lists and dictionaries of numbers of the same
    shape. For a run that is smaller by a factor of c, the case's ``size``
    gives c as ``divide_by``: counts fall by c and tolerances by its root.
    ``at`` names the month, year or family that is compared.
    """
    found = _differences(got, expected, tolerance, divide_by, str(at))
    return Near(tuple(found))


def whole_dollars(amount: Any) -> int:
    """An amount without its cents, for an answer in whole dollars.

    The yearly reader stops at the dime. The answers give what is paid.
    """
    return math.floor(float(amount) + 1e-6)


# ---------------------------------------------------------------------------
# Years, months and tables
# ---------------------------------------------------------------------------
def by_year(table: Mapping[Any, Any]) -> dict[int, Any]:
    """A table with keys such as "1977" or "1978 and later" by year."""
    out: dict[int, Any] = {}
    for key, value in table.items():
        match str(key).split():
            case [year] if year.isdigit():
                years = [int(year)]
            case [first, "and", "later"] if first.isdigit():
                years = range(int(first), LAST_YEAR + 1)
            case [first, "and", last] if first.isdigit() and last.isdigit():
                years = [int(first), int(last)]
            case _:
                raise KnownAnswerError(f"can't read {key!r} as a year")
        out.update(dict.fromkeys(years, value))
    return dict(sorted(out.items()))


def year_and_month(text: str) -> tuple[int, int]:
    """The year and the month of "2035-04" or "1965-04-02"."""
    year, month = text.split("-")[:2]
    return int(year), int(month)


def months(first: str, last: str) -> list[str]:
    """Every month from ``first`` to ``last``, both included."""
    (year, month), end = year_and_month(first), year_and_month(last)
    out = []
    while (year, month) <= end:
        out.append(f"{year:04d}-{month:02d}")
        year, month = (year, month + 1) if month < 12 else (year + 1, 1)
    return out


def months_of(year: int) -> list[str]:
    """The twelve months of a year."""
    return months(f"{year}-01", f"{year}-12")


#: The rest of the bundle that ``load_ssa_parameters`` reads: the shares of
#: the benefit formula, the full retirement ages, the reductions and the
#: credits, for births from 1943 on. An earlier birth raises KeyError.
STATUTE = {
    "pia_factors": (0.90, 0.32, 0.15),
    "fra_months_by_birth_year": [
        (1943, 792),
        (1955, 794),
        (1956, 796),
        (1957, 798),
        (1958, 800),
        (1959, 802),
        (1960, 804),
    ],
    "early_monthly_rates": (5 / 900, 5 / 1200),
    "early_first_bracket_months": 36,
    "pe_us_revision": "known-answers",
    "delayed_credit_by_birth_year": [(1943, 0.08)],
}


def parameters(
    wage_index: Mapping[Any, float], taxable_maximum: Any
) -> SSAParameters:
    """``SSAParameters`` with a case's own wage index and taxable maximum.

    The index goes in the way a baseline's does, through ``replace_awi``.
    ``taxable_maximum`` is one amount for all years, or a list by year. A
    list ends in 2026: later amounts follow from the index, and the pay
    cases test whether the model works them out.
    """
    index = by_year(wage_index)
    first = max(index)
    while first - 1 in index:
        first -= 1
    if isinstance(taxable_maximum, Mapping):
        maximum = {y: float(v) for y, v in by_year(taxable_maximum).items()}
        if max(maximum) > 2026:
            raise KnownAnswerError("hand in no taxable maximum after 2026")
    else:
        maximum = {1937: float(taxable_maximum)}
    bundle = SSAParameters(
        nawi={y: float(v) for y, v in index.items() if y < first},
        wage_base=maximum,
        **STATUTE,
    )
    return replace_awi(
        bundle,
        {year: amount for year, amount in index.items() if year >= first},
        revision_suffix="a case's own index",
    )


def increases(
    by_december: Mapping[Any, float], before=None, after=None
) -> dict[int, float]:
    """Benefit increases in percent, by the December they start with.

    ``before`` and ``after`` fill the years outside the case's table. A
    year that nobody names stays out, so that the model can't use it.
    """
    given = by_year(by_december)
    out = dict(given)
    first, last = (min(given), max(given)) if given else (LAST_YEAR, 0)
    for year in range(1979, LAST_YEAR + 1):
        if year < first and before is not None:
            out[year] = before
        elif year > last and after is not None:
            out[year] = after
    return dict(sorted(out.items()))


def exact(table: Mapping[int, Any]) -> dict[int, Fraction]:
    """The same amounts as exact numbers, which some functions insist on."""
    return {key: Fraction(str(amount)) for key, amount in table.items()}


def fractions(percents: Mapping[int, float]) -> COLASeries:
    """The same increases as a baseline hands them out: as fractions."""
    return COLASeries(
        by_determination_year={
            year: float(Fraction(str(percent)) / 100)
            for year, percent in percents.items()
        },
        provenance={"invented": True},
    )


# ---------------------------------------------------------------------------
# Chances of death
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class InventedBaseline(TR2026Intermediate):
    """The 2026 baseline with a case's own table of death chances.

    ``table(year)`` gives the chances of each sex from age 0 on. The last
    age repeats up to 120. Take a model from ``population_mortality`` and
    don't build one here: that method is where the model decides how a
    table by exact age becomes a chance for a calendar year.
    """

    table: Callable[[int], Mapping[str, Sequence[float]]] | None = None
    name: str = "invented"
    vintage: str = "invented for one case"

    def qx(self, year: int) -> dict[str, np.ndarray]:
        return {
            sex: pad_to_max_age(np.asarray(chances, dtype=np.float64))
            for sex, chances in self.table(year).items()
        }


def chances_of_death(
    baseline: InventedBaseline, people: pd.DataFrame, year: int
) -> np.ndarray:
    """Each person's chance to die in ``year``.

    ``people`` has ``sex`` and ``birth_year``. The age that goes in is the
    one of 31 December before, as the baseline asks for it.
    """
    frame = people.assign(year=year, age=year - 1 - people["birth_year"])
    model = baseline.population_mortality(range(year, year + 1))
    return model.probabilities_for_year(frame, year)


# ---------------------------------------------------------------------------
# Families, month by month
# ---------------------------------------------------------------------------
RECORD = (
    "record",
    "kind",
    "from",
    "to",
    "pia",
    "year_of_the_formula",
    "born",
    "reduction_months",
    "credit_months",
    "average",
    "reduced_benefit_he_took",
)
ROW = (
    "person",
    "record",
    "role",
    "from",
    "to",
    "reduction_months",
    "reduction_period",
    "base_with_credits",
)
_WITH_CARE_QUESTION = (
    gross.Role.WIDOW,
    gross.Role.DIVORCED_SPOUSE,
    gross.Role.SURVIVING_DIVORCED_SPOUSE,
)


@dataclass(frozen=True)
class Payment:
    """What one person gets for one month on one record."""

    person: str
    record: str
    #: "retirement", "disability" or "survivor", which settles the fund.
    kind: str
    #: "own" for the worker's own benefit, or else the role on the record.
    part: str
    dollars: int


@dataclass(frozen=True, eq=False)
class _Law:
    """Parameters and increases, compared by identity to key a cache."""

    params: SSAParameters
    percents: Mapping[int, float]


def _in_force(block: Mapping, columns: tuple[str, ...], month: str) -> list:
    return [
        row
        for row in rows(block, *columns)
        if row["from"] <= month and (row["to"] is None or month <= row["to"])
    ]


def _money(amount: Any) -> Fraction | None:
    return None if amount is None else Fraction(str(amount))


def _month(text: str) -> gross.YearMonth:
    return gross.YearMonth(*year_and_month(text))


def _named(enum: type, word: str) -> Any:
    try:
        return enum(word)
    except ValueError as error:
        raise KnownAnswerError(f"the model has no {word!r}") from error


def _household(records: list, members: list, month: str, law: _Law) -> dict:
    """One ``household_benefits`` call, as ``how_to_read_periods`` says."""
    states, starts = {}, {}
    raised = {}
    for row in records:
        kind = _named(gross.FamilyKind, row["kind"])
        colas = gross.applicable_cola_percents(
            row["year_of_the_formula"], _month(month), law.percents
        )
        raised[row["record"]] = colas
        disabled = kind is gross.FamilyKind.DISABILITY
        died = kind is gross.FamilyKind.SURVIVOR
        taken = _money(row["reduced_benefit_he_took"])
        worker = gross.WorkerRecord(
            kind=kind,
            eligibility_year=row["year_of_the_formula"],
            eligibility_pia=_money(row["pia"]),
            cola_percents=colas,
            aime=row["average"],
            first_dib_entitlement=_month(row["from"]) if disabled else None,
            worker_reduction_months=row["reduction_months"],
            worker_delayed_credit_months=row["credit_months"],
            worker_birth_year=row["born"],
            rib_lim_benefit=(
                None
                if taken is None
                else gross.increase_by_colas(taken, colas)
            ),
            insured_at_death=gross.InsuredAtDeath.FULLY if died else None,
        )
        if row["record"] in states:
            raise KnownAnswerError(f"{row['record']} has two records at once")
        states[row["record"]] = gross.record_state(worker, law.params)
        starts[row["record"]] = row
    beneficiaries: dict[str, list] = {record: [] for record in states}
    for row in members:
        if row["record"] not in states:
            raise KnownAnswerError(f"no record {row['record']} in {month}")
        role = _named(gross.Role, row["role"])
        own, first = None, None
        mine = starts.get(row["person"])
        if mine is not None and mine["kind"] != "survivor":
            own = gross.OwnBenefit(
                kind=(
                    gross.OwnBenefitKind.DISABILITY
                    if mine["kind"] == "disability"
                    else gross.OwnBenefitKind.OLD_AGE
                ),
                pia=states[row["person"]].pia,
                reduction_months=mine["reduction_months"],
                delayed_credit_months=mine["credit_months"],
                birth_year=mine["born"],
            )
            first = mine["from"] <= row["from"]
        base = _money(row["base_with_credits"])
        beside_a_child = role in _WITH_CARE_QUESTION and any(
            other["record"] == row["record"] and other["role"] == "child"
            for other in members
        )
        beneficiaries[row["record"]].append(
            gross.Beneficiary(
                row["person"],
                role,
                reduction_months=row["reduction_months"],
                reduction_period_months=row["reduction_period"],
                original_benefit_basis=(
                    None
                    if base is None
                    else gross.increase_by_colas(base, raised[row["record"]])
                ),
                own_benefit=own,
                own_benefit_first=first,
                child_in_care=False if beside_a_child else None,
            )
        )
    result = gross.household_benefits(
        {
            record: gross.HouseholdRecord(
                record, states[record], tuple(beneficiaries[record])
            )
            for record in states
        },
        payment_month=_month(month),
        params=law.params,
    )
    return dict(result.records)


def _payments(results: Mapping[str, Any]) -> tuple[Payment, ...]:
    out = []
    for record, family in results.items():
        kind = family.kind.value
        if family.worker_benefit is not None:
            paid = family.whole_dollar_worker
            out.append(Payment(record, record, kind, "own", paid))
        for row in family.beneficiaries:
            person, part = row.beneficiary_id, row.role.value
            paid = row.whole_dollar_auxiliary
            out.append(Payment(person, record, kind, part, paid))
    return tuple(out)


def _key(table: list) -> tuple:
    """Rows that can be compared. The end of a spell can't matter in it."""
    return tuple(
        tuple((name, value) for name, value in row.items() if name != "to")
        for row in table
    )


@cache
def _cached(records: tuple, members: tuple, month: str, law: _Law) -> tuple:
    return _payments(
        _household(
            [dict(row) for row in records],
            [dict(row) for row in members],
            month,
            law,
        )
    )


def law(params: SSAParameters, percents: Mapping[int, float]) -> _Law:
    """The parameters and increases of a case, for ``family_month``."""
    return _Law(params, percents)


def family_month(
    periods: Mapping[str, Any],
    month: str,
    rules: _Law,
    guards: dict[str, gross.SavingsClauseGuard] | None = None,
) -> tuple[Payment, ...]:
    """What a family gets for one month of a case's ``periods``.

    One ``household_benefits`` call. The same family in the same month is
    worked out once. With ``guards``, a dictionary that the caller keeps
    from month to month, each record goes through a guard of its own; for
    a record that was in payment before the first month, the guard learns
    that it hasn't seen the earlier ones.
    """
    records = _in_force(periods["records"], RECORD, month)
    members = _in_force(periods["beneficiaries"], ROW, month)
    if not records:
        # The module takes no household without a record. Nobody is paid.
        if members:
            raise KnownAnswerError(f"nobody has a record in {month}")
        return ()
    if guards is None:
        return _cached(_key(records), _key(members), month, rules)
    results = _household(records, members, month, rules)
    for row in records:
        record = row["record"]
        key = f"{record}, {row['kind']}"
        if key not in guards:
            guards[key] = gross.SavingsClauseGuard(
                _month(month), earlier_months_unknown=row["from"] < month
            )
        results[record] = guards[key].admit(results[record])
    return _payments(results)


def family_sums(
    periods: Mapping[str, Any],
    spell: Iterable[str],
    rules: _Law,
    *by: str,
) -> Counter:
    """Dollars over the months of ``spell``, by fields of ``Payment``.

    By one field the keys are its values, by several they are tuples.
    """
    out: Counter = Counter()
    for month in spell:
        for payment in family_month(periods, month, rules):
            key = tuple(getattr(payment, name) for name in by)
            out[key[0] if len(key) == 1 else key] += payment.dollars
    return out


# ---------------------------------------------------------------------------
# The projection's yearly benefits
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Person:
    """Somebody in the state that the yearly reader gets, built by hand.

    ``pay`` has a year for each year that somebody recorded, true zeros
    too. A year that nobody recorded is left out.
    """

    name: str
    born: str
    pay: Mapping[int, float] = field(default_factory=dict)
    claims_in: str | None = None
    disabled_from: str | None = None
    dies_in: str | None = None
    spouse: str | None = None


@dataclass(frozen=True)
class YearlyAnswer:
    """Monthly amounts by person and kind, and what the reader counted.

    Somebody without a benefit isn't in ``amounts``.
    """

    amounts: Mapping[str, Mapping[str, float]]
    counted: Mapping[str, int]

    def monthly(self, name: str) -> float:
        """All that somebody gets in a month, 0.0 without a benefit."""
        return math.fsum(self.amounts.get(name, {}).values())

    def unknown(self, name: str) -> bool:
        """Whether the reader says that it doesn't know the amount.

        Either the amount isn't a number, or there is none and a count
        says why. No amount and no word about it means that the person
        has dropped out. Ask only about somebody who is alone in a state.
        """
        if name in self.amounts:
            return math.isnan(self.monthly(name))
        return sum(self.counted.values()) > 0


def _begun(month: str | None, year: int) -> bool:
    return month is not None and year_and_month(month)[0] <= year


def _state(person: Person, year: int, people: Mapping[str, Person], ids):
    """The person's row for a year, with all the dates that a case has.

    The reader takes the years. The months, and the day of birth, stand
    beside them, so that a reader that learns to use them finds them.
    """
    birth_year, birth_month = year_and_month(person.born)
    claimed = _begun(person.claims_in, year)
    disabled = _begun(person.disabled_from, year)
    spouse = people.get(person.spouse)
    widowed = spouse is not None and _begun(spouse.dies_in, year)
    claim = year_and_month(person.claims_in) if claimed else (pd.NA, pd.NA)
    return {
        "person_id": ids[person.name],
        "year": year,
        "age": year - birth_year,
        "sex": "female",
        "birth_year": birth_year,
        "birth_month": birth_month,
        "birth_day": int(person.born.split("-")[2]),
        "weight": 1.0,
        "di_entitled": disabled,
        "di_award_year": (
            year_and_month(person.disabled_from)[0] if disabled else pd.NA
        ),
        "di_conversion_year": pd.NA,
        "di_recovery_year": pd.NA,
        "claimed": claimed,
        "claim_age": claim[0] - birth_year if claimed else pd.NA,
        "claim_year": claim[0],
        "claim_month": claim[1],
        "marital_status": (
            "widowed"
            if widowed
            else "never_married" if spouse is None else "married"
        ),
        "spouse_person_id": (
            pd.NA if spouse is None or widowed else ids[spouse.name]
        ),
        "late_spouse_person_id": ids[spouse.name] if widowed else pd.NA,
        "widowhood_year": (
            year_and_month(spouse.dies_in)[0] if widowed else pd.NA
        ),
        "widowed_in_projection": widowed,
    }


def yearly_reader(
    people: Sequence[Person],
    year: int,
    params: SSAParameters,
    percents: Mapping[int, float],
) -> YearlyAnswer:
    """What the projection's benefit code pays in ``year``, no run needed.

    It reads ``reference_benefit_rows`` on a state built by hand. The
    reader takes any year after 2010 as its reference year, so no date
    moves. Pay goes in through the projection's own career table.
    """
    by_name = {person.name: person for person in people}
    ids = {name: number for number, name in enumerate(by_name, 1)}
    initial, final = [], []
    for person in people:
        alive = not _begun(person.dies_in, year)
        last = year - 1
        if not alive:
            last = year_and_month(person.dies_in)[0] - 1
        initial.append(_state(person, last, by_name, ids))
        if alive:
            final.append(_state(person, year, by_name, ids))
    static = pd.DataFrame(
        {
            "person_id": ids[person.name],
            "family_unit_id": 1,
            "weight": 1.0,
            "sex": "female",
            "birth_year": year_and_month(person.born)[0],
            "opening_status": "none",
        }
        for person in people
    )
    static["ss_receipt_opening"] = pd.array([False] * len(static), "boolean")
    recorded = pd.DataFrame(
        [
            (ids[person.name], when, float(amount))
            for person in people
            for when, amount in person.pay.items()
        ],
        columns=["person_id", "year", "earnings"],
    )
    cohort = opening.TrackACohort(
        persons=static,
        careers=opening._careers(
            SimpleNamespace(persons=static, careers=recorded)
        ),
        initial_slice=pd.DataFrame(initial),
        opening={},
        data_provenance="invented",
        labels=(INVENTED_COHORT_LABEL,),
        diagnostics={},
    )
    found, counted = yearly.reference_benefit_rows(
        ProjectionResult(
            slices=(cohort.initial_slice, pd.DataFrame(final)),
            traces=(),
            draw_index=0,
        ),
        draw=0,
        row=REGISTERED_ROWS["R0"],
        context=yearly.BenefitContext(
            cohort=cohort,
            params=params,
            baseline=fractions(percents),
            config=TrackAConfig(reference_year=year, annual_reduction=0.0),
        ),
    )
    names = {number: name for name, number in ids.items()}
    return YearlyAnswer(
        amounts={
            names[row["person_id"]]: {
                kind: amount["base"] / 12
                for kind, amount in row["benefit_components"].items()
            }
            for row in found
        },
        counted=dict(counted),
    )


# ---------------------------------------------------------------------------
# The first award of the estimates
# ---------------------------------------------------------------------------
_AWARD_YEAR = 2019
_BASE_YEAR = 1977


def first_award(
    person: Person, params: SSAParameters, percents: Mapping[int, float]
) -> ledgers.BenefitPersonLedger:
    """A first benefit from ``estimates.career`` and ``estimates.ledgers``.

    They take claims from 2015 to 2022 only. So this reader, and no other,
    gets the whole case moved back until the claim falls in 2019: birth,
    pay, wage index, maximum and increases together, with the full age that
    the case has. Two years can't simply move along. The index of 1977 stays
    where it is, because the bend points start from it, and pay that lands
    on 1977 keeps its size relative to the index. And 2013 can't be handed
    in: the career table fills it with the mean of its neighbors, which has
    to be the pay of that year.
    """
    birth, claim = (
        year_and_month(person.born)[0],
        year_and_month(person.claims_in)[0],
    )
    back = claim - _AWARD_YEAR
    index = {year - back: value for year, value in params.nawi.items()}
    index[_BASE_YEAR] = params.nawi[_BASE_YEAR]
    pay = dict.fromkeys(range(birth + 16, claim + 4), 0.0) | dict(person.pay)
    pay = {year - back: float(amount) for year, amount in pay.items()}
    if pay.get(_BASE_YEAR):
        pay[_BASE_YEAR] *= index[_BASE_YEAR] / params.nawi[_BASE_YEAR + back]
    if not near((pay[2012] + pay[2014]) / 2, pay[2013]):
        raise KnownAnswerError("the career table can't hold the pay of 2013")
    moved = dataclasses.replace(
        params,
        nawi=index,
        wage_base={
            year - back: value for year, value in params.wage_base.items()
        },
        fra_months_by_birth_year=[(1900, params.fra_months(birth))],
    )
    seen = pd.DataFrame(
        {"person_id": 1, "period": year, "earnings": amount}
        for year, amount in pay.items()
        if 1968 <= year <= 2012
    )
    projected = pd.DataFrame(
        {"person_id": 1, "year": year, "earnings": amount}
        for year, amount in pay.items()
        if 2014 <= year <= 2022
    )
    claimant = {
        "person_id": 1,
        "birth_year": birth - back,
        "claim_age": claim - birth,
        "claim_year": _AWARD_YEAR,
        "claim_origin": "modeled_award",
        "weight": 1.0,
        "career": career.build_career(
            person_id=1,
            birth_year=birth - back,
            claim_year=_AWARD_YEAR,
            observed_earnings=seen,
            trajectory=projected,
        ),
        "presence_years": range(_AWARD_YEAR, 2023),
    }
    report = report_parameters(
        moved, {year - back: value for year, value in percents.items()}, 0
    )
    return ledgers.build_benefit_ledger(
        [claimant], report, draw_index=0
    ).people[0]


def from_1951(
    params: SSAParameters, pay: Mapping[int, float]
) -> SSAParameters:
    """The same tables with an entry for each year from 1951 on.

    The monthly recomputation wants one for every year of a record, also
    for the early ones that the cases leave out because pay in them is 0.
    What stands there can't matter then. Pay in such a year is refused.
    """
    years = range(1951, min(max(params.nawi), LAST_YEAR) + 1)
    index = {year: 1.0 for year in years if year not in params.nawi}
    maximum = dict(params.wage_base)
    first = min(maximum)
    if first > 1951:
        maximum[1951] = 1.0
    for year, amount in pay.items():
        if amount and (year in index or year < first):
            raise KnownAnswerError(f"the case has no tables for {year}")
    return dataclasses.replace(
        params, nawi=index | dict(params.nawi), wage_base=maximum
    )


def report_parameters(
    params: SSAParameters, percents: Mapping[int, float], rate_percent: float
) -> ReportParameters:
    """The estimates' bundle, with one contribution rate for all years."""
    half = {1937: float(Fraction(str(rate_percent)) / 200)}
    return ReportParameters(
        ssa=params,
        rates=PayrollRateLegs(half, half, {}),
        cola=fractions(percents),
        provenance={},
    )


# ---------------------------------------------------------------------------
# Payroll
# ---------------------------------------------------------------------------
def _cents(amount: Any) -> int:
    cents = Fraction(str(amount)) * 100
    if cents.denominator != 1:
        raise KnownAnswerError(f"{amount} isn't in whole cents")
    return int(cents)


def annual_payroll(
    groups: Iterable[tuple[int, int, Mapping[int, float]]],
    maximum: Callable[[int], float],
    rate_percent: float,
) -> dict[int, dict[str, Fraction]]:
    """``build_annual_payroll`` for wage earners, in dollars by year.

    A group is a number of people, their weight, and one person's pay by
    year. All of it is covered wages. ``rate_percent`` is what employer
    and worker pay together.
    """
    sure = covered_payroll.StatusProbabilities(
        covered_payroll.PROBABILITY_DENOMINATOR, 0, 0, 0
    )
    outcome = covered_payroll.JointOutcome(("covered_wage",), Fraction(1))
    people = [
        covered_payroll.PersonYear(
            f"{group}-{person}",
            year,
            Fraction(weight),
            (
                covered_payroll.EarningsComponent(
                    _cents(amount), sure, "ordinary"
                ),
            ),
            (outcome,),
            False,
        )
        for group, (count, weight, pay) in enumerate(groups)
        for year, amount in pay.items()
        for person in range(count)
    ]
    rate = Fraction(str(rate_percent)) / 100
    rules = {
        year: covered_payroll.PayrollParameters(
            _cents(maximum(year)), rate / 2, rate / 2, rate, Fraction(0), 0, 0
        )
        for year in {person.year for person in people}
    }
    return {
        row.year: {
            "total_pay": row.total_earnings / 100,
            "taxable_payroll": row.weighted_taxable_payroll / 100,
            "contributions": row.total_contributions / 100,
        }
        for row in covered_payroll.build_annual_payroll(people, rules)
    }
