"""Run the worked tax-on-benefits units on two PolicyEngine-US releases.

``populace_dynamics.tax_on_benefits`` splits a household's income tax on
Social Security between the trust funds, and accepts only the release that
it's pinned to. This script runs its thirteen worked units on that release
and on the current one, and records which numbers moved. It changes
nothing in the adapter: whether to move the pin is somebody else's choice.

Each release needs an interpreter of its own, with the release installed
from PyPI by name::

    python scripts/compare_tax_on_benefits_releases.py run \
        --release pinned --python OLD/bin/python --out old.json
    python scripts/compare_tax_on_benefits_releases.py run \
        --release current --python NEW/bin/python --out new.json
    python scripts/compare_tax_on_benefits_releases.py compare \
        --old old.json --new new.json --out RECORD

``run`` saves after each unit and goes on where it stopped. It asks for the
installed core before each unit. A saved outcome is worked out again from
the engine's amounts before it counts, and a damaged one is refused. An
amount that nothing else follows from, such as the release's own tax on
benefits, can't be checked that way.

The current release is the one in
``docs/design/tax_on_benefits_current_release.json``, which was committed
before the first run. All units are invented.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from populace_dynamics import tax_on_benefits as tob  # noqa: E402
from populace_dynamics.bridge.policyengine_us import (  # noqa: E402
    BridgeHousehold,
    BridgePerson,
    PolicyEngineUSUnavailable,
    float32_step,
    inspect_installation,
)
from populace_dynamics.section86 import (  # noqa: E402
    exact_decimal_context,
    section86_inclusions,
)

CURRENT_RELEASE_PATH = (
    ROOT / "docs" / "design" / "tax_on_benefits_current_release.json"
)
RECORD_PATH = (
    ROOT / "docs" / "design" / "tax_on_benefits_release_comparison.json"
)

#: The first release that bounds each spouse's share.
OLDEST_CURRENT = (2, 238, 5)

STATES = ("none", "pre_1993", "current")
_FUNDS = ("oasdi", "hi", "total")
_READINGS = ("before_refundable_credits", "netted_sensitivity")

#: The 58 values of a unit, in the order of the record.
VALUE_NAMES = (
    "inclusion.pre_1993",
    "inclusion.current",
    *(f"primary.{fund}" for fund in _FUNDS),
    *(f"netted.{fund}" for fund in _FUNDS),
    *(
        f"{state}.{name}"
        for state in STATES
        for name in (*_READINGS, *tob.LIABILITY_VARIABLES)
    ),
    *(f"pe_us.{name}" for name in tob.TAXABILITY_VARIABLES),
)

#: Statuses that keep their values, and those of a unit without any.
_WITH_VALUES = ("OK", "DEFINITION_DRIFT", "INCLUSION_IGNORED")
_WITHOUT_VALUES = ("SECTION_86_MISMATCH", "TIMED_OUT", "ENGINE_FAILED")

#: Each identity's result, then its terms. The last one is subtracted.
FIRST_IDENTITY = (
    "income_tax_before_refundable_credits",
    "income_tax_before_credits",
    "net_investment_income_tax",
    "recapture_of_investment_credit",
    "unreported_payroll_tax",
    "qualified_retirement_penalty",
    "income_tax_capped_non_refundable_credits",
)
SECOND_IDENTITY = (
    "income_tax",
    "income_tax_before_refundable_credits",
    "income_tax_refundable_credits",
)


class ReleaseRecordError(ValueError):
    """A release or run file is incomplete, or belongs to another run."""


class CoreVersionError(RuntimeError):
    """The interpreter has another policyengine-core than the release."""


def _version_numbers(version: str) -> tuple[int, ...]:
    # Plain digits without a leading zero, so that one release has one text.
    number = r"(?:0|[1-9][0-9]*)"
    if re.fullmatch(rf"{number}\.{number}\.{number}", version) is None:
        raise ReleaseRecordError(f"{version!r} isn't a published version")
    return tuple(int(part) for part in version.split("."))


@dataclass(frozen=True)
class EngineRelease:
    """One published policyengine-us release and the core it runs on."""

    version: str
    core_version: str
    package_record_digest: str
    wheel_sha256: str

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if not isinstance(value, str) or not value.strip():
                raise ReleaseRecordError(f"{name} is missing or blank")
        _version_numbers(self.version)
        for name in ("package_record_digest", "wheel_sha256"):
            if re.fullmatch(r"[0-9a-f]{64}", getattr(self, name)) is None:
                raise ReleaseRecordError(f"{name} isn't 64 hexadecimal digits")


#: The adapter's own release, from docs/design/f1_tax_on_benefits.md.
PINNED = EngineRelease(
    version=tob.PE_US_VERSION,
    core_version="3.33.12",
    package_record_digest=tob.PE_US_PACKAGE_RECORD_DIGEST,
    wheel_sha256=(
        "069b150a34e569ce2fb19744e382947036546dae580b5b7d610acedd86c84679"
    ),
)


def _read_json(path: Path) -> dict[str, Any]:
    """The object in a file; a name that stands twice is refused."""

    def once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        content = dict(pairs)
        if len(content) != len(pairs):
            raise ReleaseRecordError(f"{path} holds a name twice")
        return content

    try:
        content = json.loads(Path(path).read_text(), object_pairs_hook=once)
    except json.JSONDecodeError as error:
        raise ReleaseRecordError(f"{path} isn't JSON: {error}") from error
    if not isinstance(content, dict):
        raise ReleaseRecordError(f"{path} holds no JSON object")
    return content


def _release_from(content: Any) -> EngineRelease:
    if not isinstance(content, Mapping):
        raise ReleaseRecordError("the release is missing")
    return EngineRelease(
        **{field.name: content.get(field.name) for field in fields(PINNED)}
    )


def _require_current(release: EngineRelease) -> None:
    if _version_numbers(release.version) < OLDEST_CURRENT:
        raise ReleaseRecordError(
            f"{release.version} is older than 2.238.5, so it isn't current"
        )


def read_release(path: Path) -> EngineRelease:
    """The current release, as committed before the first run."""
    release = _release_from(_read_json(path))
    _require_current(release)
    return release


@contextmanager
def use_release(release: EngineRelease) -> Iterator[None]:
    """Point the adapter at a release, and back again at the end."""
    before = tob.PE_US_VERSION, tob.PE_US_PACKAGE_RECORD_DIGEST
    try:
        tob.PE_US_VERSION = release.version
        tob.PE_US_PACKAGE_RECORD_DIGEST = release.package_record_digest
        yield
    finally:
        tob.PE_US_VERSION, tob.PE_US_PACKAGE_RECORD_DIGEST = before


@dataclass(frozen=True)
class WorkedUnit:
    """One invented unit, with the split worked out by hand.

    ``hand`` holds the primary OASDI, HI and total amounts, in dollars.
    """

    name: str
    year: int
    unit: tob.TaxOnBenefitsInput
    hand: tuple[Decimal, Decimal, Decimal]


def _household(
    benefits: float,
    *,
    age: int = 70,
    joint: bool = False,
    wages: float = 0,
    child: bool = False,
    interest: float = 0,
) -> BridgeHousehold:
    people = [
        BridgePerson(
            "p",
            age,
            social_security_retirement=benefits if age >= 62 else 0,
            social_security_disability=benefits if age < 62 else 0,
            employment_income=wages,
            interest_income=interest,
        )
    ]
    if joint:
        people.append(BridgePerson("spouse", 70))
    if child:
        people.append(BridgePerson("child", 5))
    ids = tuple(person.person_id for person in people)
    marital_units = (("p", "spouse"),) if joint else (("p",),)
    if child:
        marital_units += (("child",),)
    return BridgeHousehold(
        "h", "TX", tuple(people), (ids,), (ids,), marital_units
    )


def _plain(
    benefits: float = 20_000,
    interest: float = 30_000,
    status: str = "SINGLE",
    **facts: float,
) -> tob.TaxOnBenefitsInput:
    return tob.TaxOnBenefitsInput(
        _household(benefits, joint=status == "JOINT", interest=interest),
        status,
        lived_apart_all_year=True if status == "SEPARATE" else None,
        tax_unit_inputs=facts,
    )


def worked_units() -> tuple[WorkedUnit, ...]:
    """The thirteen units of ``tests/test_tax_on_benefits_oracle.py``."""
    itemizes = {
        "tax_unit_itemizes": True,
        "itemized_medical_expenses": 0,
        "salt_deduction": 0,
    }
    gifts = {
        "taxable_interest_income": 11_500,
        "tax_exempt_interest_income": 23_000,
        "charitable_cash_donations": 20_000,
    }

    def signed(benefits: int) -> tob.TaxOnBenefitsInput:
        return tob.TaxOnBenefitsInput(
            _household(benefits, age=67),
            "SINGLE",
            person_inputs={"p": gifts},
            tax_unit_inputs=itemizes,
        )

    replay = tob.TaxOnBenefitsInput(
        _household(20_000),
        "SINGLE",
        person_inputs={"p": {"taxable_interest_income": 30_000}},
    )
    payroll = _plain(
        unreported_payroll_tax=900,
        recapture_of_investment_credit=50,
        qualified_retirement_penalty=100,
    )
    child_credit = tob.TaxOnBenefitsInput(
        _household(11_937.254901960784, age=40, wages=17_600, child=True),
        "SINGLE",
        person_inputs={
            "p": {"taxable_interest_income": 12_000},
            "child": {"is_tax_unit_dependent": True},
        },
        tax_unit_inputs={"foreign_tax_credit": 1268},
    )
    earned_credit = tob.TaxOnBenefitsInput(
        _household(31_117.77777777778, age=40, wages=14_669.869281045752),
        "SINGLE",
        person_inputs={"p": {"charitable_cash_donations": 3756.143790849673}},
        tax_unit_inputs=itemizes | {"foreign_tax_credit": 591.372549019608},
    )
    head = "HEAD_OF_HOUSEHOLD"
    listed = (
        ("base", 2026, _plain(), "769 252 1021"),
        ("niit", 2026, _plain(40_000, 190_000), "4800 3686 8486"),
        ("payroll", 2026, payroll, "769 252 1021"),
        ("JOINT", 2026, _plain(40_000, 60_000, "JOINT"), "2154 1680 3834"),
        (head, 2026, _plain(status=head), "530 210 740"),
        ("SEPARATE", 2026, _plain(status="SEPARATE"), "897 252 1149"),
        ("replay", 2026, replay, "769 252 1021"),
        ("signed-0", 2024, signed(0), "0 0 0"),
        ("signed-250", 2024, signed(250), "-4.375 -3.0625 -7.4375"),
        ("signed-1000", 2024, signed(1000), "-17.5 -12.25 -29.75"),
        ("signed-2000", 2024, signed(2000), "-35 -24.5 -59.5"),
        ("actc", 2024, child_credit, "0 0 0"),
        ("eitc", 2024, earned_credit, "300 0 300"),
    )
    return tuple(
        WorkedUnit(name, year, unit, tuple(map(Decimal, hand.split())))
        for name, year, unit, hand in listed
    )


@dataclass(frozen=True)
class UnitOutcome:
    """What one release said about one unit.

    ``status`` is ``OK`` or says why there's no sound answer. ``values``
    is empty where the release gave none, never zeros.
    """

    name: str
    status: str
    message: str
    values: Mapping[str, Decimal]


def _check_values(outcome: UnitOutcome) -> None:
    """Refuse an outcome whose values don't fit its status.

    ``NaN`` compares as false, so it could count as no change.
    """
    if outcome.status not in (*_WITH_VALUES, *_WITHOUT_VALUES):
        raise ReleaseRecordError(
            f"{outcome.name}: {outcome.status!r} is no status"
        )
    expected = VALUE_NAMES if outcome.status in _WITH_VALUES else ()
    if set(outcome.values) != set(expected):
        raise ReleaseRecordError(
            f"{outcome.name}: {outcome.status} needs {len(expected)} values, "
            f"and these are missing or too many: "
            f"{sorted(set(outcome.values) ^ set(expected))}"
        )
    for name, amount in outcome.values.items():
        if not isinstance(amount, Decimal) or not amount.is_finite():
            raise ReleaseRecordError(
                f"{outcome.name}: {name} isn't a finite decimal"
            )


def tolerance(*sides: Mapping[str, Decimal]) -> Decimal:
    """What float32 rounding can explain, from the largest liability.

    Each side holds a unit's values. The larger of one cent and four times
    the step between float32 numbers at that size.
    """
    return _allowance(
        amount
        for values in sides
        for name, amount in values.items()
        if name.partition(".")[0] in STATES
    )


def _allowance(liabilities: Iterator[Decimal]) -> Decimal:
    largest = max((amount.copy_abs() for amount in liabilities), default=0)
    # Decimal(float) would set a flag in the caller's decimal context.
    step = Decimal.from_float(4 * float32_step(float(largest)))
    return max(Decimal("0.01"), step)


def definition_gaps(components: Mapping[str, Any]) -> tuple[str, ...]:
    """The identities behind ``chapter1_liability`` that don't hold.

    A release that adds a term to its income tax breaks one of them, and
    then our reading of the liability no longer covers it. The tolerance
    goes by the largest of these amounts, since this sees only one state.
    """
    amounts = {
        name: Decimal(str(components[name]))
        for name in tob.LIABILITY_VARIABLES
    }
    gaps = []
    # Exact, whatever the caller's decimal context rounds to.
    with localcontext(exact_decimal_context(*amounts.values())):
        allowed = _allowance(iter(amounts.values()))
        for total, *added, less in (FIRST_IDENTITY, SECOND_IDENTITY):
            expected = sum(amounts[name] for name in added) - amounts[less]
            if abs(amounts[total] - expected) > allowed:
                gaps.append(total)
    return tuple(gaps)


def settle(values: Mapping[str, Decimal]) -> tuple[str, str]:
    """Whether a unit's values can be used: a status and its message."""
    gaps = [
        f"{state}: {gap}"
        for state in STATES
        for gap in definition_gaps(
            {
                name: values[f"{state}.{name}"]
                for name in tob.LIABILITY_VARIABLES
            }
        )
    ]
    if gaps:
        return "DEFINITION_DRIFT", "; ".join(gaps)
    taxes = [values[f"{state}.income_tax"] for state in STATES]
    allowed = tolerance(values)
    native = values["pe_us.tob_revenue_total"]
    with localcontext(exact_decimal_context(*taxes)):
        spread = max(taxes) - min(taxes)
    if spread <= allowed < native.copy_abs():
        return (
            "INCLUSION_IGNORED",
            "income_tax is the same with and without taxable benefits, but "
            f"the release's own tax on benefits is {native}",
        )
    return "OK", ""


def _derived(
    inclusions: tob.Section86Inclusions,
    liabilities: Mapping[str, tob.Chapter1Liability],
    primary: tob.FundAllocation,
    netted: tob.FundAllocation,
) -> dict[str, Decimal]:
    """The 14 values that the adapter works out from the engine's amounts."""
    values = {
        "inclusion.pre_1993": inclusions.pre_1993,
        "inclusion.current": inclusions.current,
    }
    for reading, split in (("primary", primary), ("netted", netted)):
        for fund in _FUNDS:
            values[f"{reading}.{fund}"] = getattr(split, fund)
    for state in STATES:
        for reading in _READINGS:
            values[f"{state}.{reading}"] = getattr(liabilities[state], reading)
    return values


def _values(result: tob.TaxOnBenefits) -> dict[str, Decimal]:
    values = _derived(
        result.inclusions,
        result.liabilities,
        result.primary,
        result.refundable_credits_netted_sensitivity,
    )
    for state in STATES:
        for name in tob.LIABILITY_VARIABLES:
            values[f"{state}.{name}"] = result.liabilities[state].components[
                name
            ]
    for name in tob.TAXABILITY_VARIABLES:
        values[f"pe_us.{name}"] = result.pe_us[name]
    return {name: values[name] for name in VALUE_NAMES}


def _derived_again(
    unit: tob.TaxOnBenefitsInput, values: Mapping[str, Decimal]
) -> dict[str, Decimal]:
    """The same 14 values, from the engine's amounts in a saved outcome."""
    liabilities = {
        state: tob.chapter1_liability(
            {
                name: values[f"{state}.{name}"]
                for name in tob.LIABILITY_VARIABLES
            }
        )
        for state in STATES
    }
    primary, netted = (
        tob.allocate_liabilities(
            *(getattr(liabilities[state], reading) for state in STATES)
        )
        for reading in _READINGS
    )
    inclusions = section86_inclusions(
        values["pe_us.tax_unit_social_security_for_taxability"],
        values["pe_us.taxable_ss_magi"],
        unit.filing_status,
        lived_apart_all_year=unit.lived_apart_all_year,
    )
    return _derived(inclusions, liabilities, primary, netted)


def _other_inclusions(values: Mapping[str, Decimal]) -> list[str]:
    """The engine's taxable benefits that differ from section 86's.

    The adapter gives no values for such a unit, by the same allowance.
    """
    others = []
    for rule, native in (
        ("pre_1993", "pe_us.tax_unit_taxable_social_security_pre_1993"),
        ("current", "pe_us.tax_unit_taxable_social_security"),
    ):
        expected = values[f"inclusion.{rule}"]
        with localcontext(exact_decimal_context(values[native], expected)):
            gap = abs(values[native] - expected)
        if gap > _allowance(iter((expected,))):
            others.append(native)
    return others


def _check_saved(outcome: UnitOutcome, worked: WorkedUnit) -> None:
    """Refuse a saved outcome that a run can't have written.

    Its values have to fit its status, the adapter's own values have to
    follow from the engine's, and the status has to be the one that
    ``settle`` gives.
    """
    _check_values(outcome)
    values = outcome.values
    if not values:
        return
    try:
        again = _derived_again(worked.unit, values)
        wrong = [name for name in again if values[name] != again[name]]
        wrong += _other_inclusions(values)
        status, _ = settle(values)
    except ValueError as error:
        raise ReleaseRecordError(f"{outcome.name}: {error}") from error
    if wrong:
        raise ReleaseRecordError(
            f"{outcome.name}: these don't follow from the other amounts: "
            f"{wrong}"
        )
    if status != outcome.status:
        raise ReleaseRecordError(
            f"{outcome.name}: it says {outcome.status}, and its amounts give "
            f"{status}"
        )


def _require_core(installed: str | None, release: EngineRelease) -> None:
    if installed != release.core_version:
        raise CoreVersionError(
            f"policyengine-core is {installed}, not {release.core_version}"
        )


def run_unit(
    worked: WorkedUnit, release: EngineRelease, python: str | os.PathLike
) -> UnitOutcome:
    """Work one unit out on one release.

    Only a section 86 mismatch and an engine without an answer become a
    status here. Any other error ends the run, such as an interpreter with
    another release, or a ``CoreVersionError`` for another core. The core is
    asked for before the unit. Afterwards it has to be the one that the
    answer came from, or that's still there when no answer came.
    """
    _require_core(inspect_installation(python).core_version, release)
    try:
        with use_release(release):
            result = tob.tax_on_benefits_batch(
                {worked.name: worked.unit}, worked.year, python=python
            )[worked.name]
    except (tob.Section86MismatchError, PolicyEngineUSUnavailable) as error:
        _require_core(inspect_installation(python).core_version, release)
        if isinstance(error, tob.Section86MismatchError):
            status = "SECTION_86_MISMATCH"
        elif isinstance(error.__cause__, subprocess.TimeoutExpired):
            status = "TIMED_OUT"
        else:
            status = "ENGINE_FAILED"
        return UnitOutcome(worked.name, status, str(error), {})
    _require_core(result.installation.core_version, release)
    values = _values(result)
    return UnitOutcome(worked.name, *settle(values), values)


@dataclass(frozen=True)
class ComparisonRow:
    """One value of one unit on both releases.

    ``result`` is ``SAME`` or ``CHANGED``. A unit without a sound answer on
    either side gets a single ``NOT_COMPARED`` row without a value.
    """

    unit: str
    value: str | None
    hand: Decimal | None
    old: Decimal | None
    new: Decimal | None
    change: Decimal | None
    result: str


def compare(
    old: Mapping[str, UnitOutcome], new: Mapping[str, UnitOutcome]
) -> list[ComparisonRow]:
    """A row for each unit and value, or one for a unit left out."""
    if set(old) != set(new):
        raise ReleaseRecordError(
            f"only one release answered {sorted(set(old) ^ set(new))}"
        )
    by_hand = {
        (worked.name, f"primary.{fund}"): amount
        for worked in worked_units()
        for fund, amount in zip(_FUNDS, worked.hand, strict=True)
    }
    rows = []
    for unit, before in old.items():
        after = new[unit]
        if not before.name == after.name == unit:
            raise ReleaseRecordError(f"{unit} holds another unit's outcome")
        _check_values(before)
        _check_values(after)
        if not before.status == after.status == "OK":
            rows.append(
                ComparisonRow(
                    unit, None, None, None, None, None, "NOT_COMPARED"
                )
            )
            continue
        allowed = tolerance(before.values, after.values)
        exact = exact_decimal_context(
            *before.values.values(), *after.values.values()
        )
        for name in VALUE_NAMES:
            change = exact.subtract(after.values[name], before.values[name])
            rows.append(
                ComparisonRow(
                    unit,
                    name,
                    by_hand.get((unit, name)),
                    before.values[name],
                    after.values[name],
                    change,
                    "CHANGED" if change.copy_abs() > allowed else "SAME",
                )
            )
    return rows


def _as_json(outcomes: Mapping[str, UnitOutcome]) -> dict[str, Any]:
    return {
        name: {
            "status": outcome.status,
            "message": outcome.message,
            "values": {key: str(one) for key, one in outcome.values.items()},
        }
        for name, outcome in outcomes.items()
    }


def _amount(text: Any, label: str) -> Decimal:
    try:
        # Bad text would set a flag in the caller's decimal context.
        with localcontext(exact_decimal_context()):
            amount = Decimal(text) if isinstance(text, str) else None
    except InvalidOperation:
        amount = None
    if amount is None or not amount.is_finite():
        raise ReleaseRecordError(f"{label} isn't a finite decimal as text")
    return amount


def read_outcomes(content: Mapping[str, Any]) -> dict[str, UnitOutcome]:
    """Outcomes from a run file or the record, each worked out again."""
    units = {worked.name: worked for worked in worked_units()}
    outcomes = {}
    for name, one in content.items():
        if name not in units:
            raise ReleaseRecordError(f"{name} is none of the thirteen units")
        if (
            not isinstance(one, Mapping)
            or one.get("status") not in (*_WITH_VALUES, *_WITHOUT_VALUES)
            or not isinstance(one.get("message"), str)
            or not isinstance(one.get("values"), Mapping)
        ):
            raise ReleaseRecordError(
                f"{name} lacks a known status, a message or its values"
            )
        outcomes[name] = UnitOutcome(
            name,
            one["status"],
            one["message"],
            {
                key: _amount(text, f"{name}: {key}")
                for key, text in one["values"].items()
            },
        )
        _check_saved(outcomes[name], units[name])
    return outcomes


def read_run(path: Path) -> tuple[EngineRelease, dict[str, UnitOutcome]]:
    """The release and the outcomes of a run file."""
    content = _read_json(path)
    outcomes = content.get("outcomes")
    if not isinstance(outcomes, Mapping):
        raise ReleaseRecordError(f"{path} holds no outcomes")
    return _release_from(content.get("release")), read_outcomes(outcomes)


def _write(path: Path, content: Mapping[str, Any]) -> None:
    """Replace the file in one step, so that a stop can't cut it short.

    The temporary file is a new one beside it. ``x`` refuses a name that's
    taken, so it can't be another run's file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.{uuid4().hex}.partial")
    file = partial.open("x")
    try:
        with file:
            file.write(json.dumps(content, indent=1) + "\n")
        partial.replace(path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


def _run(release: EngineRelease, python: str, out: Path) -> None:
    outcomes: dict[str, UnitOutcome] = {}
    if out.exists():
        started, outcomes = read_run(out)
        if started != release:
            raise ReleaseRecordError(
                f"{out} belongs to {started.version} with core "
                f"{started.core_version}"
            )
    # A wrong installation stops here, even if no unit is left to run.
    _require_core(inspect_installation(python).core_version, release)
    for worked in worked_units():
        done = outcomes.get(worked.name)
        if done is not None and done.status != "TIMED_OUT":
            continue
        outcome = run_unit(worked, release, python)
        outcomes[worked.name] = outcome
        print(f"{release.version} {worked.name}: {outcome.status}", flush=True)
        _write(
            out,
            {"release": asdict(release), "outcomes": _as_json(outcomes)},
        )


def _finished_run(path: Path) -> tuple[EngineRelease, dict[str, UnitOutcome]]:
    release, outcomes = read_run(path)
    names = [worked.name for worked in worked_units()]
    unfinished = [
        name
        for name in names
        if name not in outcomes or outcomes[name].status == "TIMED_OUT"
    ]
    if unfinished or set(outcomes) != set(names):
        raise ReleaseRecordError(
            f"{path} isn't a finished run of the thirteen units; to run: "
            f"{unfinished}"
        )
    return release, {name: outcomes[name] for name in names}


def _write_record(old_path: Path, new_path: Path, out: Path) -> None:
    # samefile also knows a file by another name, as on a disk that takes
    # Old.json for old.json.
    if out.exists() and any(map(out.samefile, (old_path, new_path))):
        raise ReleaseRecordError(f"{out} is a run file, not the record")
    old_release, old = _finished_run(old_path)
    new_release, new = _finished_run(new_path)
    if old_release.version == new_release.version:
        raise ReleaseRecordError(f"both files come from {old_release.version}")
    _require_current(new_release)
    if _version_numbers(new_release.version) < _version_numbers(
        old_release.version
    ):
        raise ReleaseRecordError(
            f"{old_release.version} is newer than {new_release.version}: "
            "the two files are swapped"
        )
    rows = compare(old, new)
    left_out = [row.unit for row in rows if row.result == "NOT_COMPARED"]
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    _write(
        out,
        {
            "about": (
                "Thirteen invented tax units on two PolicyEngine-US "
                "releases, from scripts/compare_tax_on_benefits_releases.py"
            ),
            "date": date.today().isoformat(),
            "commit": commit,
            "releases": {
                "old": asdict(old_release),
                "new": asdict(new_release),
            },
            "compared": [name for name in old if name not in left_out],
            "not_compared": left_out,
            "changed": [
                {
                    "unit": row.unit,
                    "value": row.value,
                    "hand": None if row.hand is None else str(row.hand),
                    "old": str(row.old),
                    "new": str(row.new),
                    "change": str(row.change),
                }
                for row in rows
                if row.result == "CHANGED"
            ],
            "outcomes": {"old": _as_json(old), "new": _as_json(new)},
        },
    )
    print(
        f"{len(old) - len(left_out)} units compared, {len(left_out)} not; "
        f"{sum(row.result == 'CHANGED' for row in rows)} values changed"
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run the units on one release")
    run.add_argument("--release", choices=("pinned", "current"), required=True)
    run.add_argument("--python", required=True)
    run.add_argument("--out", type=Path, required=True)
    both = commands.add_parser("compare", help="write the record")
    both.add_argument("--old", type=Path, required=True)
    both.add_argument("--new", type=Path, required=True)
    both.add_argument("--out", type=Path, default=RECORD_PATH)
    options = parser.parse_args(argv)
    if options.command == "run":
        release = (
            PINNED
            if options.release == "pinned"
            else read_release(CURRENT_RELEASE_PATH)
        )
        _run(release, options.python, options.out)
    else:
        _write_record(options.old, options.new, options.out)


if __name__ == "__main__":
    main()
