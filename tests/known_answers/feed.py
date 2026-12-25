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

Whole projections go through :func:`closed_run`, where nobody arrives
unless a case says so, and :func:`open_run`, with births, arrivals and
departures. Both give a :class:`Run`: what each year ends with, and who
died, came or went.

A case's ``checks`` say in ``today`` what the code does now: ``pass``,
``fail`` or ``waits``. :class:`Known` turns these words into marks. A
repair takes a mark off by writing ``pass`` into the JSON, and because the
marks are strict, a repair that forgets it fails. But a mark sees only the
code that its test calls: a repair that comes as a new function has to be
called from here too, or its marks stay as they are.
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cache, partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest
from populace_dynamics.claiming_by_month import claim_by_month

from populace_dynamics import claim_months, covered_payroll
from populace_dynamics.baselines.base import pad_to_max_age
from populace_dynamics.baselines.fertility import AsfrFertilityStep
from populace_dynamics.baselines.tr2026_intermediate import TR2026Intermediate
from populace_dynamics.cola_track_a import (
    INVENTED_COHORT_LABEL,
    REGISTERED_ROWS,
    TrackAConfig,
    adapters,
    opening,
)
from populace_dynamics.cola_track_a import benefits as yearly
from populace_dynamics.engine import di_entitlement_rates, steps
from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.loop import (
    PeriodModules,
    ProjectionEngine,
    ProjectionResult,
)
from populace_dynamics.engine.rng import ProjectionModule
from populace_dynamics.estimates import career, ledgers
from populace_dynamics.estimates.parameters import (
    COLASeries,
    PayrollRateLegs,
    ReportParameters,
)
from populace_dynamics.models.family_transitions.components import fertility
from populace_dynamics.open_population import conventions, exit_law
from populace_dynamics.open_population import inflow_controls as inflow
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.live_fertility import (
    BirthDecadeRule,
    LaterGenerationUndefined,
    LiveRosterFertility,
)
from populace_dynamics.open_population.newborn import (
    NewbornPacketStep,
    SexRatioPin,
)
from populace_dynamics.open_population.relational import (
    ExitAwareMaritalStep,
    RecordedDeathMaritalStep,
)
from populace_dynamics.open_population.streams import DirectRNGStreams
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b import gross_benefits as gross

CASES = Path(__file__).with_name("cases")
#: The steps whose checks have tests. A check of another step is listed as
#: skipped. Closed runs are step 2 and open runs step 3.
STEPS_BUILT = (1, 2, 3)
#: The last year of a table that a case gives "and later".
LAST_YEAR = 2100
#: What a check may name in ``raises``.
_EXCEPTIONS = {
    "AssertionError": AssertionError,
    "FamilyConfigurationUnsupported": gross.FamilyConfigurationUnsupported,
    "LaterGenerationUndefined": LaterGenerationUndefined,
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


def within(got: Any, bands: Any, at="") -> Near:
    """Whether counts lie in their bands of a smallest and a largest count.

    ``got`` is a list or a dictionary of counts, ``bands`` has a pair for
    each of them.
    """
    if isinstance(bands, Mapping):
        middle = {key: sum(pair) / 2 for key, pair in bands.items()}
        half = {key: (pair[1] - pair[0]) / 2 for key, pair in bands.items()}
    else:
        middle = [sum(pair) / 2 for pair in bands]
        half = [(pair[1] - pair[0]) / 2 for pair in bands]
    return near(got, middle, half, at=at)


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
#: the benefit formula, the full retirement ages for births from 1900 on, the
#: reductions, and the credits for births from 1943 on. A birth before these
#: years raises KeyError.
STATUTE = {
    "pia_factors": (0.90, 0.32, 0.15),
    "fra_months_by_birth_year": [
        (1900, 780),
        (1938, 782),
        (1939, 784),
        (1940, 786),
        (1941, 788),
        (1942, 790),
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
    wage_index: Mapping[Any, float],
    taxable_maximum: Any,
    percents: Mapping[int, float] | None = None,
) -> SSAParameters:
    """``SSAParameters`` with a case's own wage index and taxable maximum.

    They come from ``ssa_parameters`` of an :class:`InventedBaseline`, the
    way a run gets them. ``taxable_maximum`` is one amount for all years,
    or a list by year. A list ends in 2026: later amounts follow from the
    index and from the benefit increases, ``percents``. The pay cases test
    whether the model works them out.
    """
    index = by_year(wage_index)
    first = max(index)
    while first - 1 in index:
        first -= 1
    if isinstance(taxable_maximum, Mapping):
        maximum = {y: float(v) for y, v in by_year(taxable_maximum).items()}
        if max(maximum) > 2026:
            raise KnownAnswerError("hand in no taxable maximum after 2026")
        if percents is None:
            raise KnownAnswerError("a list of maxima needs the increases")
    else:
        maximum = {1937: float(taxable_maximum)}
        # Without increases the maximum stays at its one amount.
        percents = increases({}, after=0) if percents is None else percents
    baseline = InventedBaseline(
        index={year: v for year, v in index.items() if year >= first},
        percents=percents,
    )
    return baseline.ssa_parameters(
        SSAParameters(
            nawi={year: float(v) for year, v in index.items()},
            wage_base=maximum,
            **STATUTE,
        )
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
    """The 2026 baseline with a case's own tables.

    ``table(year)`` gives the chances of death of each sex from age 0 on.
    The last age repeats up to 120. Take a model from
    ``population_mortality`` and don't build one here: that method is where
    the model decides how a table by exact age becomes a chance for a
    calendar year. ``index`` is a wage index and ``percents`` are benefit
    increases. Take them from ``ssa_parameters``, which :func:`parameters`
    does: later taxable maxima have to come from there.
    """

    table: Callable[[int], Mapping[str, Sequence[float]]] | None = None
    index: Mapping[int, float] | None = None
    percents: Mapping[int, float] | None = None
    name: str = "invented"
    vintage: str = "invented for one case"

    def qx(self, year: int) -> dict[str, np.ndarray]:
        return {
            sex: pad_to_max_age(np.asarray(chances, dtype=np.float64))
            for sex, chances in self.table(year).items()
        }

    def awi(self, first: int, last: int) -> dict[int, float]:
        """The case's index. It has no other years than the case."""
        return {y: v for y, v in self.index.items() if first <= y <= last}

    def cola_rates(self, first: int, last: int) -> COLASeries:
        """The case's increases, as fractions."""
        return fractions(self.percents)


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


def deaths_by(spells: Iterable[Mapping[str, Any]]) -> Callable:
    """The chances of death that a case lists in ``q``, and 0 elsewhere.

    A spell has ``sex`` ("both" for all), ``year`` ("all" for every year),
    the first and the last of its ``ages``, and ``q``.
    """
    spells = [dict(spell) for spell in spells]
    for spell in spells:
        if set(spell) != {"sex", "year", "ages", "q"}:
            raise KnownAnswerError(f"can't read {spell} as chances of death")

    def table(year: int) -> dict[str, np.ndarray]:
        out = {sex: np.zeros(121) for sex in ("female", "male")}
        for spell in spells:
            first, last = spell["ages"]
            for sex in out:
                if spell["sex"] in ("both", sex) and spell["year"] in (
                    "all",
                    year,
                ):
                    out[sex][first : last + 1] = spell["q"]
        return out

    return table


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------
#: Columns of an open run: the marital state, the household, the parents, a
#: woman's children so far, and whether somebody was born abroad.
#: ``married_since`` is the one that no step knows; it has to stay as it is.
OPEN_COLUMNS = (
    "person_id",
    "year",
    "age",
    "sex",
    "birth_year",
    "weight",
    *opening.MARITAL_COLUMNS,
    "household_id",
    "parent_person_id",
    conventions.SECOND_PARENT_COLUMN,
    conventions.PARITY_COLUMN,
    conventions.FOREIGN_BORN_COLUMN,
    "married_since",
)
_USUAL = {
    "weight": 1.0,
    "marital_status": "never_married",
    "di_entitled": False,
    "claimed": False,
    "widowed_in_projection": False,
    conventions.FOREIGN_BORN_COLUMN: False,
}
_SOURCE = conventions.ConventionSource(
    "a known-answer case", conventions.ConventionStatus.INVENTED
)
_SEX_COUNT = len(di_entitlement_rates.SEXES)


def people(
    year: int,
    columns: Mapping[str, Any],
    names: tuple[str, ...] = opening.INITIAL_SLICE_COLUMNS,
) -> pd.DataFrame:
    """People on 31 December of ``year``, as a run takes them.

    ``columns`` has a list for each column that a case names, ``sex`` and
    ``birth_year`` at least. In the other columns everybody is single, has
    weight 1, no benefit and no children, and the numbers start at 1. The
    columns are the closed run's, or with ``OPEN_COLUMNS`` the open run's.
    """
    unknown = set(columns) - set(names)
    if unknown:
        raise KnownAnswerError(f"a run has no place for {sorted(unknown)}")
    size = len(columns["birth_year"])
    born = np.array(columns["birth_year"], dtype=np.int64)
    usual = _USUAL | {
        "person_id": np.arange(1, size + 1),
        "year": year,
        "age": year - born,
    }
    out = {}
    for name in names:
        values = columns.get(name, usual.get(name))
        if values is None or np.ndim(values) == 0:
            values = [values] * size
        if len(values) != size:
            raise KnownAnswerError(f"{name} isn't there for everybody")
        if name in ("person_id", "year", "age", "birth_year"):
            out[name] = np.array(values, dtype=np.int64)
        elif name == "weight":
            out[name] = np.array(values, dtype=np.float64)
        elif name in ("sex", "marital_status"):
            out[name] = pd.Series(list(values), dtype=object)
        elif usual.get(name) is False:
            out[name] = np.array(values, dtype=bool)
        else:
            whole = [pd.NA if value is None else value for value in values]
            out[name] = pd.array(whole, dtype="Int64")
    return pd.DataFrame(out)


@dataclass(frozen=True)
class Run:
    """What a run leaves behind, by year.

    ``slices`` has the people of each 31 December, the start's too.
    ``deaths`` and ``cells`` are the logs of the closed run's death step,
    ``events`` is the open run's ledger of who came and went.
    """

    slices: Mapping[int, pd.DataFrame]
    deaths: Mapping[int, pd.DataFrame] = field(default_factory=dict)
    cells: Mapping[int, pd.DataFrame] = field(default_factory=dict)
    events: tuple = ()

    @property
    def years(self) -> list[int]:
        """The projected years."""
        return sorted(self.slices)[1:]

    def numbers_given_out(self) -> set[int]:
        """Everybody's number, also of those who died or left."""
        numbers = {event.person_id for event in self.events}
        for people in self.slices.values():
            numbers.update(people["person_id"].tolist())
        return numbers

    def new_claims(self, year: int) -> pd.DataFrame:
        """Those who are claimants at the end of a year and weren't before.

        The run has to date these claims to the year: benefits go by the
        claim year that stands beside a person.
        """
        now, before = self.slices[year], self.slices[year - 1]
        old = before.loc[before["claimed"].astype(bool), "person_id"]
        claimed = now["claimed"].astype(bool)
        new = now.loc[claimed & ~now["person_id"].isin(old)]
        dated = {_whole_year(when) for when in new["claim_year"].unique()}
        assert dated <= {year}, f"new claims of {year} are dated {dated}"
        return new

    def changed_claims(self) -> int:
        """How often a claim ends or gets another year while somebody lives.

        So a person who claims twice counts here.
        """
        changed = 0
        for year in self.years:
            before = self.slices[year - 1].set_index("person_id")
            before = before.loc[before["claimed"].astype(bool)]
            now = self.slices[year].set_index("person_id")
            now = now.loc[now.index.isin(before.index)]
            same = now["claim_year"] == before["claim_year"].reindex(now.index)
            kept = now["claimed"].astype(bool) & same.fillna(False)
            changed += int((~kept.astype(bool)).sum())
        return changed

    def flows(self, kind: str, year: int | None = None) -> list:
        """The ledger's births, deaths, arrivals or departures."""
        wanted = {
            "births": PopulationEventKind.BIRTH,
            "deaths": PopulationEventKind.DEATH,
            "arrivals": PopulationEventKind.SCHEDULED_ENTRY,
            "departures": PopulationEventKind.EMIGRATION,
        }[kind]
        return [
            event
            for event in self.events
            if event.kind == wanted and year in (None, event.year)
        ]


def _whole_year(year: Any) -> int | None:
    return None if pd.isna(year) else int(year)


def saved(run: Run, without: Sequence[str] = ()) -> pd.DataFrame:
    """A run's last year, saved, to start another run from.

    Today a run leaves nothing else that it could be started from again. A
    model that saves the count of years hands it on through here. The
    numbers that are taken go to :func:`open_run` as ``taken``.
    """
    frame = run.slices[max(run.slices)]
    dropped = set(without)
    if "claim_age" in dropped:
        # The claim plan's age, and the months that say the same.
        dropped |= {"claim_age_months", "claim_at_fra", "claim_plan"}
    return frame.drop(columns=sorted(dropped & set(frame.columns)))


def _with_direct_streams(
    modules: PeriodModules, seed: int, periods: int
) -> PeriodModules:
    """The same steps, with the open run's random streams.

    They give the numbers of the loop's own registry, and don't build the
    streams of all years for each draw. With tens of thousands of people
    that's minutes. ``test_feed.py`` compares the two.
    """
    streams = DirectRNGStreams(seed, periods)

    def wrapped(step: Callable) -> Callable:
        def run(frame, context, *more):
            context = dataclasses.replace(context, rng_registry=streams)
            return step(frame, context, *more)

        return run

    return dataclasses.replace(
        modules,
        **{
            slot.name: wrapped(getattr(modules, slot.name))
            for slot in dataclasses.fields(PeriodModules)
            if slot.name != "initialize"
        },
    )


def claiming_step(
    shares: Mapping[str, Mapping[int, float]], first_year: int, seed: int = 0
) -> Callable:
    """The model's claiming step, on a case's shares by whole age.

    The step wants a row of the published table, with a pile of claims at
    full retirement age. The cases have none and count claims by whole age,
    so all claims at 66 go in as claims after it. Within an age, every month
    gets the same share: with birthdays early in January that can't move a
    claim to another year. The shares hold in every year. Somebody's year
    of age can begin in the year before the first, so there are two rows.
    """

    def row(by_age: Mapping[int, float]) -> claim_months.ClaimMonths:
        share = {age: by_age.get(age, 0) for age in range(62, 71)}
        late = {age: Fraction(str(share[age])) for age in (67, 68, 69)}
        total = sum(late.values())
        return claim_months.quiet_months(
            {
                "age62": share[62],
                "age63": share[63],
                "age64": share[64],
                "age65_before_fra": share[65],
                "age66_at_fra": 0,
                "age66_after_fra": share[66],
                "age67_69": share[67] + share[68] + share[69],
                "age70plus": share[70],
            },
            dict.fromkeys(range(62, 70), claim_months.EVEN_12)
            | {66: claim_months.EVEN_11},
            first_age=744,
            late_ages=(
                {age: part / total for age, part in late.items()}
                if total
                else claim_months.EVEN_LATE_AGES
            ),
            source="a known-answer case",
        )

    return partial(
        claim_by_month,
        months={
            (sex, year): row(by_age)
            for sex, by_age in shares.items()
            for year in (first_year - 1, first_year)
        },
        last_row=first_year,
        seed=seed,
        fra_schedule=parameters({"1977 and later": 1.0}, 1.0),
    )


def closed_run(
    start: pd.DataFrame,
    last_year: int,
    *,
    deaths: Callable[[int], Mapping] | None = None,
    mortality: Any = None,
    disabled_deaths: float = 0.0,
    claim_shares: Mapping[str, Mapping[int, float]] | None = None,
    birthday: tuple[int, int] = (1, 2),
    births: Mapping[int, float] | None = None,
    arrivals: Mapping[int, pd.DataFrame] | None = None,
    seed: int = 0,
    direct: bool = True,
) -> Run:
    """The closed cohort's projection from ``start`` to ``last_year``.

    ``deaths`` is a table as :func:`deaths_by` makes it, for a baseline of
    the test's own; ``mortality`` is another death model in its place.
    Disabled workers die with the chance ``disabled_deaths``. There are no
    awards and no recoveries, and nobody claims without ``claim_shares``,
    which hold in every year; ``birthday`` is then everybody's month and day
    of birth, 2 January in most of the cases. ``births`` are births per
    woman by her age on the day of the birth, as published rates are, for
    the step that draws them, without a marital reader. Only the people of
    ``start`` are on the roster that the marital step gets. With
    ``arrivals`` the model refuses that step: the run then goes through the
    open population's harness, with its step for recorded deaths.
    """
    first = int(start["year"].iloc[0]) + 1
    if mortality is None:
        baseline = InventedBaseline(table=deaths or deaths_by([]))
        mortality = baseline.population_mortality(range(first, last_year + 1))
    shape = (_SEX_COUNT, di_entitlement_rates.MAX_AGE + 1)
    death_log: dict[int, pd.DataFrame] = {}
    cell_log: dict[int, pd.DataFrame] = {}
    modules = adapters.build_period_modules(
        roster_ids=frozenset(start["person_id"].tolist()),
        population_model=mortality,
        di_rates=di_entitlement_rates.DIEntitlementRates(
            spec=di_entitlement_rates.DIEntitlementSpec(death_mode="explicit"),
            incidence=np.zeros(shape),
            recovery_attained=np.zeros(shape),
            death_attained=np.full(shape, disabled_deaths),
            population_reference_death=np.ones(shape),
            recovery_select=None,
            death_select=None,
            recovery_level_factor=1.0,
            death_level_factor=1.0,
        ),
        fra_schedule=parameters({"1977 and later": 1.0}, 1.0),
        # The step by whole ages, which isn't used here.
        schedule=steps.ClaimingSchedule({}),
        death_log=death_log,
        cell_log=cell_log,
    )
    if claim_shares is None:
        claiming = adapters.no_earnings
    else:
        claiming = claiming_step(claim_shares, first, seed)
        month, day = birthday
        start = start.assign(birth_month=month, birth_day=day)
    modules = dataclasses.replace(modules, claiming=claiming)
    if births is not None:
        by_age = {int(age): rate for age, rate in births.items()}
        modules = dataclasses.replace(
            modules,
            fertility=AsfrFertilityStep(
                asfr=lambda year: by_age, rates_by="age_at_birth"
            ),
        )
    entries = {
        year: modules.initialize(frame)
        for year, frame in (arrivals or {}).items()
    }
    if entries:
        result = run_gate(
            start,
            dataclasses.replace(
                modules,
                marital_core=RecordedDeathMaritalStep(),
                # Newcomers get no award, and the step wants to say so.
                disability=partial(modules.disability, outside_log={}),
            ),
            GateRunRequest(last_year, draw_index=seed, start_year=first - 1),
            scheduled_entries=entries,
            reserved_real_ids=(),
        ).projection
    else:
        if direct:
            modules = _with_direct_streams(
                modules, seed, last_year - first + 1
            )
        result = ProjectionEngine(modules).project(
            start, end_year=last_year, draw_index=seed
        )
    years = range(first - 1, last_year + 1)
    slices = dict(zip(years, result.slices, strict=True))
    return Run(slices, death_log, cell_log)


def birth_table(rate: Callable[[int, int, int], float]) -> dict:
    """The open run's births per woman, for every cell that it may read.

    ``rate`` gets the age that a woman reaches in the year, her children so
    far (3 for more), and the decade of her birth.
    """
    ages = range(fertility.FERTILITY_AGE_LO, fertility.FERTILITY_AGE_HI + 1)
    return {
        (age, children, decade): float(rate(age, children, decade))
        for age in ages
        for children in range(4)
        for decade in range(1900, LAST_YEAR, 10)
    }


def donors(pool: pd.DataFrame, number_by_year: Mapping[int, float]):
    """Arrivals made by the donor builder, sized to a number of people.

    ``pool`` is a frame of :func:`people` with ``OPEN_COLUMNS``. All of it
    goes in but the families: the builder refuses their columns, because it
    can't carry them, and nothing here links them afterwards. One thing is
    put in afterwards: a woman's children so far, because the birth step
    refuses her without them.
    """
    children = dict(
        zip(pool["person_id"], pool[conventions.PARITY_COLUMN], strict=True)
    )
    families = (
        "marital_status",
        "spouse_person_id",
        "parent_person_id",
        conventions.SECOND_PARENT_COLUMN,
        "household_id",
        conventions.PARITY_COLUMN,
    )
    donor = pool.drop(columns=list(families)).assign(
        entry_age=pool["age"],
        is_female=(pool["sex"] == "female").to_numpy(dtype=bool),
        source_year=pool["year"],
        peinusyr=0,
        prcitshp=0,
        penatvty=0,
        foreign_born=True,
    )

    def nobody(frame, year):
        return [0.0] * len(frame)

    builder = inflow.inflow_schedule_builder(
        donor,
        conventions.ComponentControls(
            {
                (year, "all"): number / 1000
                for year, number in number_by_year.items()
            },
            conventions.ControlDirection.INFLOW,
            conventions.ControlUniverse.RESIDENT_ROSTER,
            _SOURCE,
        ),
        list(number_by_year),
        bridge=inflow.TimingBridge(
            {"all": 1.0},
            conventions.ExitTimingConvention(0, _SOURCE),
            _SOURCE,
        ),
        mortality_probability=nobody,
        annual_exit_probability=nobody,
        control_provenance={"table": "invented"},
        donor_provenance={"pool": "invented"},
        production=False,
        # A pool stands on 31 December before the year of arrival.
        entry_age_as_of=inflow.ENTRY_AGE_AS_OF,
    )

    def build(allocator):
        frames = builder(allocator).frames
        for frame in frames.values():
            frame[conventions.PARITY_COLUMN] = pd.array(
                [children[int(number)] for number in frame["donor_person_id"]],
                dtype="Int64",
            )
        return frames

    return build


def open_run(
    start: pd.DataFrame,
    first_year: int,
    last_year: int,
    *,
    births: Mapping[tuple[int, int, int], float] | None = None,
    girls: float = 0.5,
    deaths: Callable[[int], Mapping] | None = None,
    leaving: Callable | None = None,
    arrivals: Mapping[int, pd.DataFrame] | None = None,
    builders: Sequence[Callable] = (),
    taken: Iterable[int] = (),
    seed: int = 0,
) -> Run:
    """The open population's run over ``first_year`` to ``last_year``.

    ``births`` is a :func:`birth_table`, ``deaths`` a table as
    :func:`deaths_by` makes it. ``leaving`` gives each survivor's chance to
    leave, from the frame and the context of the year. People arrive as
    finished rows by year, with their numbers, or through the ``builders``
    of :func:`donors`. ``taken`` has the numbers that a run before this one
    gave out. The step order, the births, the newborn's row, the
    exits and the marital step are the model's. Disability, pay and claims
    are switched off: no case of an open run compares them.
    """
    baseline = InventedBaseline(table=deaths or deaths_by([]))
    chances = baseline.population_mortality(range(first_year, last_year + 1))

    def mortality(frame, context, rng):
        model = SimpleNamespace(
            probabilities=lambda alive: chances(alive, context)
        )
        return steps.apply_mortality(frame, context, rng, model=model)

    newborn = NewbornPacketStep(SexRatioPin(float(1 - girls), _SOURCE))

    def append(frame, born, context, marital, rng):
        marital = dataclasses.replace(marital, births=born)
        return newborn(frame, context, marital, rng)

    table = birth_table(lambda *cell: 0) if births is None else dict(births)
    modules = PeriodModules(
        mortality=mortality,
        aging=steps.advance_age,
        marital_core=ExitAwareMaritalStep(RecordedDeathMaritalStep()),
        fertility=LiveRosterFertility(
            SimpleNamespace(fertility=table),
            BirthDecadeRule("refuse", _SOURCE),
            append,
        ),
        disability=adapters.no_earnings,
        earnings=adapters.no_earnings,
        claiming=adapters.no_earnings,
        household_composition=adapters.no_household_composition,
    )

    def build(allocator):
        frames = {}
        for builder in builders:
            made = builder(allocator)
            if set(made) & set(frames):
                raise KnownAnswerError("two builders fill the same year")
            frames |= made
        return frames

    result = run_gate(
        start,
        modules,
        GateRunRequest(last_year, draw_index=seed, start_year=first_year - 1),
        scheduled_entries=arrivals,
        schedule_builder=build if builders else None,
        emigration_hazard=leaving,
        reserved_real_ids=sorted(taken),
    )
    years = range(first_year - 1, last_year + 1)
    slices = dict(zip(years, result.projection.slices, strict=True))
    return Run(slices, events=result.events)


def leaving_at_a_total(
    number_by_year: Mapping[int, float], entry_year_share: float
):
    """The model's law for departures that have to add up to a total.

    Every age, sex and length of stay has the same shape, so the total is
    spread evenly. ``entry_year_share`` is the part of a year's risk that
    somebody faces in the year of arrival.
    """
    shape = pd.DataFrame(
        [
            [0, 200, sex, abroad, *((0, 200) if abroad else (None, None)), 0.1]
            for sex in ("female", "male")
            for abroad in (False, True)
        ],
        columns=[
            "age_lo",
            "age_hi",
            "sex",
            "foreign_born",
            "years_since_entry_lo",
            "years_since_entry_hi",
            "probability",
        ],
    )
    return exit_law.AlignedExitLaw(
        exit_law.ExitLawShape(shape, _SOURCE),
        conventions.ComponentControls(
            {
                (year, "all"): number / 1000
                for year, number in number_by_year.items()
            },
            conventions.ControlDirection.OUTFLOW,
            conventions.ControlUniverse.RESIDENT_ROSTER,
            _SOURCE,
        ),
        exit_law.ExitUnitRule(None, _SOURCE),
        exit_law.ExitCategoryRule.pooled(("all",), _SOURCE),
        conventions.ExitTimingConvention(entry_year_share, _SOURCE),
    )


def spared_on_arrival(chance: float) -> Callable:
    """One chance to leave for all, and none in the year of arrival."""
    timing = conventions.ExitTimingConvention(0, _SOURCE)

    def hazard(frame, context):
        annual = np.full(len(frame), chance)
        entered = (frame["entry_year"] == context.year).fillna(False)
        return np.where(
            entered.to_numpy(dtype=bool),
            timing.entry_year_probability(annual),
            annual,
        )

    return hazard


def one_draw_each(count: int, seed: int = 0) -> np.ndarray:
    """A standard normal number for each person, from the stream for pay."""
    streams = DirectRNGStreams(seed, 1)
    return np.array(
        [
            streams.person_generator(
                1, ProjectionModule.EARNINGS, person
            ).standard_normal()
            for person in range(count)
        ]
    )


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
