"""SSI through policyengine.py's public annual calculation interfaces.

Invariants: every chain input is explicit or an opted-in named assumption;
ownership stays on people; unsupported configurations refuse before any
calculation, apart from a year the pinned engine cannot calculate, whose
worker error ends as a counted refusal, and from the two checks named
below, which need a result; every attempted case remains in the
denominator; versions are checked inside the separate interpreter before
importing policyengine.
Federal rules are never reproduced here. Results include potential SSI and
SSI conditional on the explicit take-up flag under a frozen annual state;
neither measures observed payments or December receipt.

``EARLY_CHECKS`` and ``LATE_CHECKS`` hold the households that the pinned
engine is known to get wrong, or can't be told enough about. A check goes
when the pinned version repairs its fault. The two late checks read a
result: a couple with one spouse on the facility rate whose joint income is
too high, and a benefit under a dollar. For the first, the runner asks the
engine again with both spouses at home. That request is no case: it's
never counted, recorded or named in a message.

A marital unit with one spouse on the facility rate, which takes both
``FACILITY_RATE_INPUTS``, says that the stay is temporary, as 20 CFR
416.1149(c)(1)(i) defines it: the spouse intends to return, and drew no
benefits under 20 CFR 416.212 during the stay. No input holds this, so
nothing checks it. The contract says so beside the fields. Spouses parted
for good are two individuals (20 CFR 416.1830(a)). Give them separate
marital units and separate tax units.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from numbers import Real
from pathlib import Path
from typing import Any

from .contract import ContractRefusal, resolve_inputs
from .pinning import load_pin
from .records import (
    Accounting,
    BatchResult,
    Case,
    CountedRefusal,
    Household,
    MaritalUnit,
    Person,
    Refusal,
    RetirementAccount,
    SSIResult,
)

# Contains the existing tier classifier's oracle substring, while keeping
# this environment separate from the older bridge's interpreter.
PYTHON_ENV = "POPULACE_DYNAMICS_PE_US_PYTHON_SSI0"
DEFAULT_PYTHON = Path("~/.venvs/policyengine-py-6.10.2/bin/python")
CHILD = Path(__file__).with_name("_child.py")
OUTPUTS = (
    "ssi",
    "ssi_if_takes_up",
    "ssi_amount_if_eligible",
    "ssi_countable_income",
    "ssi_countable_resources",
    "ssi_earned_income",
    "ssi_unearned_income",
    "is_ssi_eligible",
    "meets_ssi_resource_test",
    "ssi_couple_computation_applies",
)
OVERRIDABLE_PARAMETERS = frozenset(
    {
        "gov.ssa.ssi.amount.individual",
        "gov.ssa.ssi.amount.couple",
        "gov.ssa.ssi.eligibility.resources.limit.individual",
        "gov.ssa.ssi.eligibility.resources.limit.couple",
        "gov.ssa.ssi.income.exclusions.general",
        "gov.ssa.ssi.income.exclusions.earned",
        "gov.ssa.ssi.income.exclusions.earned_share",
    }
)
# Each list of inputs is in the contract's order, which a refusal keeps.
UNEARNED_INPUTS = (
    "alimony_income",
    "child_support_received",
    "disability_benefits",
    "dividend_income",
    "financial_assistance",
    "gi_cash_assistance",
    "interest_income",
    "pension_income",
    "rental_income",
    "retirement_distributions",
    "social_security",
    "survivor_benefits",
    "unemployment_compensation",
    "veterans_benefits",
    "workers_compensation",
)
FOOD_INPUTS = ("ssi_others_pay_all_meals", "ssi_receives_food_from_others")
SHELTER_INPUTS = (
    "ssi_lives_in_another_persons_household",
    "ssi_others_pay_all_meals",
    "ssi_receives_food_from_others",
    "ssi_receives_outside_shelter_support",
    "ssi_receives_shelter_from_others_in_household",
    "ssi_shelter_support_value",
)
FACILITY = "ssi_lives_in_medical_treatment_facility"
# Both must hold for the $30 rate of 20 CFR 416.414.
FACILITY_RATE_INPUTS = (FACILITY, "ssi_medicaid_pays_majority_of_care")
STATUSES_THAT_NEED_MORE_FACTS = frozenset(
    {
        "REFUGEE",
        "ASYLEE",
        "DEPORTATION_WITHHELD",
        "CUBAN_HAITIAN_ENTRANT",
        "CONDITIONAL_ENTRANT",
        "PAROLED_ONE_YEAR",
    }
)


def _refuse(condition: str, detail: str, *inputs: str) -> None:
    raise ContractRefusal(condition, tuple(inputs), detail)


def _refuse_if_any(
    checks: Sequence[tuple[str, Callable[..., tuple[str, ...]]]],
    *facts: Any,
) -> None:
    """Refuse on the first check that names an input."""
    for detail, inputs_met in checks:
        inputs = inputs_met(*facts)
        if inputs:
            _refuse("RULES_ENGINE_GAP", detail, *inputs)


def _met_by_anyone(
    job: dict, names: Sequence[str], test: Callable[[Any], bool]
) -> tuple[str, ...]:
    """The inputs that pass ``test`` for anybody in the household."""
    return tuple(
        name
        for name in names
        if any(test(person.get(name, 0)) for person in job["people"])
    )


def _positive(value: float) -> bool:
    return value > 0


def _couples(job: dict) -> list[tuple[int, int]]:
    """Each two-person marital unit, as positions in ``people``."""
    units: dict[str, list[int]] = {}
    for position, links in enumerate(job["person_links"]):
        units.setdefault(links["person_marital_unit_id"], []).append(position)
    return [(pair[0], pair[1]) for pair in units.values() if len(pair) == 2]


def _on_facility_rate(person: Mapping[str, Any]) -> bool:
    return all(person.get(name) is True for name in FACILITY_RATE_INPUTS)


def _statuses(job: dict) -> tuple[str, ...]:
    """The law asks for more than the status that the engine reads.

    Four of the six have seven years, counted from a date that no input
    holds: 8 U.S.C. 1612(a)(2)(A). Parole and conditional entry alone
    bring no exception: 1612(a)(1). The engine passes all six.
    """
    return _met_by_anyone(
        job,
        ("immigration_status",),
        STATUSES_THAT_NEED_MORE_FACTS.__contains__,
    )


def _negative_unearned(job: dict) -> tuple[str, ...]:
    """Unearned income stops at zero: 20 CFR 416.1124(a).

    The engine lets a loss enlarge the exclusion on wages.
    """
    return _met_by_anyone(job, UNEARNED_INPUTS, lambda value: value < 0)


def _interest(job: dict) -> tuple[str, ...]:
    """Interest and dividends on countable resources don't count.

    20 CFR 416.1124(c)(22). The engine counts them. The refusal names both
    inputs, whichever of them is above zero.
    """
    names = ("interest_income", "dividend_income")
    return names if _met_by_anyone(job, names, _positive) else ()


def _veterans(job: dict) -> tuple[str, ...]:
    """Need-based benefits get no $20 exclusion: 20 CFR 416.1124(c)(12).

    No input says whether a benefit is need-based, or holds aid and
    attendance, which isn't income (416.1103(b)(1)).
    """
    return _met_by_anyone(job, ("veterans_benefits",), _positive)


def _withdrawals(job: dict) -> tuple[str, ...]:
    """No input says whether the money came from a countable resource.

    If it did, we read 20 CFR 416.1207(e) to say that it isn't income.
    The engine counts every withdrawal.
    """
    return _met_by_anyone(job, ("retirement_distributions",), _positive)


def _food_in_2024(job: dict) -> tuple[str, ...]:
    """Food stopped counting on 30 September 2024: 89 FR 21199.

    The engine reads the rule once, on 1 January.
    """
    if job["year"] != 2024:
        return ()
    return _met_by_anyone(job, FOOD_INPUTS, bool)


def _shelter_inputs_differ(job: dict) -> tuple[str, ...]:
    """A couple's help has one value for both: 20 CFR 416.1147(c).

    That doesn't hold when one is on the facility rate: 416.1147(d)(1).
    Food counts as such help until 2024.
    """
    pairs = [
        (job["people"][first], job["people"][second])
        for first, second in _couples(job)
    ]
    return tuple(
        name
        for name in SHELTER_INPUTS
        if (name != "ssi_receives_food_from_others" or job["year"] < 2024)
        and any(
            first.get(name) != second.get(name)
            for first, second in pairs
            if not (_on_facility_rate(first) or _on_facility_rate(second))
        )
    )


# Run in this order, after every other check in ``prepare``.
EARLY_CHECKS = (
    ("Immigration status needs facts the contract lacks", _statuses),
    ("Negative unearned income unsupported", _negative_unearned),
    ("Interest and dividend exclusion absent", _interest),
    ("Veterans benefit basis unrecorded", _veterans),
    ("Retirement withdrawal source unrecorded", _withdrawals),
    ("Food rule changes during 2024", _food_in_2024),
    ("Spouses' shelter inputs differ", _shelter_inputs_differ),
)


def _one_in_facility(job: dict) -> list[tuple[int, int]]:
    """Couples with one spouse on the facility rate: that one, the other."""
    pairs = []
    for first, second in _couples(job):
        away = [_on_facility_rate(job["people"][n]) for n in (first, second)]
        if away == [True, False]:
            pairs.append((first, second))
        elif away == [False, True]:
            pairs.append((second, first))
    return pairs


def _both_at_home(job: dict) -> dict | None:
    """The same request with every such couple at home, or None.

    The spouse in the facility leaves it and gets the shelter inputs of
    the other. The engine then values shelter help at the couple's figure,
    which is never below the individual's, so no couple over the limit is
    missed. Some just under it are refused though the engine is right.
    """
    pairs = _one_in_facility(job)
    if not pairs:
        return None
    people = list(job["people"])
    for away, home in pairs:
        people[away] = {
            **people[away],
            **dict.fromkeys(
                (*FACILITY_RATE_INPUTS, "is_in_medicaid_facility"), False
            ),
            **{name: people[home][name] for name in SHELTER_INPUTS},
        }
    return {**job, "people": people}


def _monthly_cents(annual: float) -> int:
    """Dollars a year in whole cents a month, to the nearest cent."""
    return round(annual * 100 / 12)


def _joint_income(
    job: dict, first: list[dict], at_home: list[dict] | None
) -> tuple[str, ...]:
    """A couple is due nothing if its joint income is over its rate.

    42 U.S.C. 1382(a)(2)(A). With one spouse on the facility rate, the
    engine pays each on their own income and leaves the test out. So a
    couple that is paid something, but nothing with both at home, is
    refused. One that is paid nothing already isn't. ``at_home`` is None
    only when no couple has one spouse on that rate.
    """
    if at_home is None:
        return ()

    def paid(values: list[dict], pair: tuple[int, int]) -> int:
        return _monthly_cents(sum(values[n]["ssi_if_takes_up"] for n in pair))

    if any(
        paid(first, pair) > 0 and paid(at_home, pair) == 0
        for pair in _one_in_facility(job)
    ):
        return (FACILITY,)
    return ()


def _under_a_dollar(
    job: dict, first: list[dict], at_home: list[dict] | None
) -> tuple[str, ...]:
    """A benefit above $0 and under $1 is paid as $1: 20 CFR 416.503.

    For a couple, the regulation doesn't settle whether the $1 is for each
    spouse or for both. The check reads each person's benefit, so it refuses
    under either reading.
    The runner has no input for a state supplement, which could lift the
    total above $1 and so end the need for the minimum.
    """
    small = any(
        1 <= _monthly_cents(person["ssi_if_takes_up"]) <= 99
        for person in first
    )
    return ("ssi",) if small else ()


# Run in this order, on a result that is good in every other way.
LATE_CHECKS = (
    (
        "Joint income test absent with one spouse in a facility",
        _joint_income,
    ),
    ("Positive benefit below the one-dollar minimum", _under_a_dollar),
)


def _finite(values: Any) -> bool:
    if isinstance(values, dict):
        return all(_finite(value) for value in values.values())
    if isinstance(values, (tuple, list)):
        return all(_finite(value) for value in values)
    return not isinstance(values, float) or math.isfinite(values)


def prepare(case: Case) -> tuple[dict, tuple[str, ...]]:
    """Validate links and resolve every contract input before making JSON."""
    if not isinstance(case.case_id, str) or not case.case_id:
        _refuse("INPUT_CONTRACT_GAP", "A nonempty case ID is required")
    if not isinstance(case.population, str) or not case.population.strip():
        _refuse("INPUT_CONTRACT_GAP", "A starting population is required")
    if (
        isinstance(case.period, bool)
        or not str(case.period).isdigit()
        or len(str(case.period)) != 4
    ):
        _refuse(
            "RULES_ENGINE_GAP",
            "Public calculate_household supports calendar years only",
            "period",
        )
    if case.timing != "frozen_annual_state_equal_twelfths":
        _refuse(
            "INPUT_CONTRACT_GAP",
            "Select the registered frozen annual state timing convention",
            "timing_convention",
        )
    if not isinstance(case.parameter_overrides, Mapping):
        _refuse("INPUT_CONTRACT_GAP", "Overrides must be a mapping")
    for name, value in case.parameter_overrides.items():
        if name not in OVERRIDABLE_PARAMETERS:
            _refuse(
                "RULES_ENGINE_GAP",
                "Override is outside the certified scalar SSI parameters",
                name,
            )
        if (
            isinstance(value, bool)
            or not isinstance(value, Real)
            or not math.isfinite(value)
            or value < 0
        ):
            _refuse(
                "INPUT_CONTRACT_GAP",
                "Annual overrides must be finite nonnegative scalars",
                name,
            )
        if name.endswith("earned_share") and value > 1:
            _refuse(
                "INPUT_CONTRACT_GAP",
                "An exclusion share must be between zero and one",
                name,
            )
    household = case.household
    if not isinstance(household, Household):
        _refuse("INPUT_CONTRACT_GAP", "A typed household record is required")
    people = household.people
    if (
        not isinstance(people, (tuple, list))
        or any(not isinstance(person, Person) for person in people)
        or not isinstance(household.marital_units, (tuple, list))
        or any(
            not isinstance(unit, MaritalUnit)
            for unit in household.marital_units
        )
    ):
        _refuse(
            "INPUT_CONTRACT_GAP", "Typed people and marital units required"
        )
    if any(
        not isinstance(values, Mapping)
        for values in (
            household.tax_units,
            household.inputs,
            household.tax_unit_inputs,
            household.family_inputs,
            household.spm_unit_inputs,
            *(person.inputs for person in people),
            *(unit.inputs for unit in household.marital_units),
        )
    ):
        _refuse("INPUT_CONTRACT_GAP", "Entity inputs and links need mappings")
    if any(
        not isinstance(person.retirement_accounts, (tuple, list))
        or any(
            not isinstance(account, RetirementAccount)
            for account in person.retirement_accounts
        )
        for person in people
    ):
        _refuse("INPUT_CONTRACT_GAP", "Typed retirement accounts required")
    ids = tuple(person.person_id for person in people)
    if (
        not ids
        or any(not isinstance(pid, str) or not pid for pid in ids)
        or len(ids) != len(set(ids))
    ):
        _refuse("INPUT_CONTRACT_GAP", "Person IDs must be nonempty and unique")
    if household.resource_ownership_validated is not True:
        condition = (
            "FRAME_LACKS_RESOURCES"
            if case.population.lower() in ("frame", "microcosm")
            else "INPUT_CONTRACT_GAP"
        )
        _refuse(
            condition,
            "Validate resources for each owner",
            "resource_ownership",
        )
    marital_groups = {
        unit.unit_id: unit.members for unit in household.marital_units
    }
    if len(marital_groups) != len(household.marital_units):
        _refuse("INPUT_CONTRACT_GAP", "Marital unit IDs must be unique")
    for groups, attribute in (
        (marital_groups, "marital_unit_id"),
        (household.tax_units, "tax_unit_id"),
    ):
        flattened = [pid for members in groups.values() for pid in members]
        if (
            not groups
            or any(
                not isinstance(key, str) or not key or not members
                for key, members in groups.items()
            )
            or len(flattened) != len(ids)
            or set(flattened) != set(ids)
            or any(
                person.person_id
                not in groups.get(getattr(person, attribute), ())
                for person in people
            )
        ):
            _refuse(
                "INPUT_CONTRACT_GAP",
                "Entity links must partition the household",
            )
    if (
        not isinstance(household.household_id, str)
        or not household.household_id
    ):
        _refuse("INPUT_CONTRACT_GAP", "A nonempty household ID is required")
    assumptions: set[str] = set()

    def resolved(entity: str, values: Any) -> dict:
        result = resolve_inputs(
            case.population,
            values,
            entity=entity,
            enabled_assumptions=case.enabled_assumptions,
        )
        assumptions.update(result.assumptions)
        return result.values

    person_values = [resolved("Person", person.inputs) for person in people]
    geography = resolve_inputs(
        case.population,
        {},
        entity="Context",
        enabled_assumptions=case.enabled_assumptions,
        input_names=("interface_geography",),
    )
    assumptions.update(geography.assumptions)
    by_id = dict(zip(ids, person_values, strict=True))
    person_by_id = {person.person_id: person for person in people}
    for members in marital_groups.values():
        values = [by_id[pid] for pid in members]
        if len(members) > 2:
            _refuse(
                "INPUT_CONTRACT_GAP", "A marital unit has one or two members"
            )
        if len(members) == 2:
            if any(
                value["age"] < 65
                or value.get("immigration_status") != "CITIZEN"
                or value.get("takes_up_ssi_if_eligible") is not True
                for value in values
            ):
                _refuse(
                    "RULES_ENGINE_GAP",
                    "Resource deeming absent; spousal-income cap and take-up classification unresolved (#10138, #10243)",
                    "resource_ownership",
                )
            if any(
                not (
                    value.get("is_tax_unit_head")
                    or value.get("is_tax_unit_spouse")
                )
                for value in values
            ):
                _refuse(
                    "RULES_ENGINE_GAP",
                    "Joint SSI claims for tax dependents are unsupported",
                )
    for members in household.tax_units.values():
        heads = [
            pid
            for pid in members
            if by_id[pid].get("is_tax_unit_head") is True
        ]
        spouses = [
            pid
            for pid in members
            if by_id[pid].get("is_tax_unit_spouse") is True
        ]
        if len(heads) != 1 or len(spouses) > 1 or set(heads) & set(spouses):
            _refuse(
                "INPUT_CONTRACT_GAP",
                "A tax unit needs one head and at most one distinct spouse",
            )
        if (
            spouses
            and person_by_id[heads[0]].marital_unit_id
            != person_by_id[spouses[0]].marital_unit_id
        ):
            _refuse(
                "INPUT_CONTRACT_GAP", "Tax spouses must share a marital unit"
            )
    if any(value["age"] < 65 for value in person_values):
        _refuse(
            "RULES_ENGINE_GAP",
            "Blind and disabled recipients below age 65 await SSI7",
            "meets_ssi_disability_criteria",
        )
    for person in people:
        for account in person.retirement_accounts:
            if any(
                not isinstance(value, bool)
                for value in (
                    account.lump_sum_access,
                    account.periodic_payment_eligible,
                    account.employment_exit_required,
                )
            ):
                _refuse(
                    "INPUT_CONTRACT_GAP",
                    "All retirement account statuses must be explicit booleans",
                )
            amounts = (
                account.balance,
                account.withdrawal_penalty,
                account.taxes,
            )
            if any(
                isinstance(x, bool)
                or not isinstance(x, Real)
                or not math.isfinite(x)
                or x < 0
                for x in amounts
            ):
                _refuse(
                    "INPUT_CONTRACT_GAP", "Invalid retirement account amounts"
                )
            if account.balance > 0 or account.periodic_payment_eligible:
                _refuse(
                    "RULES_ENGINE_GAP",
                    "Retirement-fund access and periodic-payment rules unresolved",
                    "retirement_accounts",
                )
    job = {
        "case_id": case.case_id,
        "people": person_values,
        "marital_unit": resolved(
            "MaritalUnit", household.marital_units[0].inputs
        ),
        "tax_unit": resolved("TaxUnit", household.tax_unit_inputs),
        "family": resolved("Family", household.family_inputs),
        "spm_unit": resolved("SPMUnit", household.spm_unit_inputs),
        "household": resolved("Household", household.inputs),
        "year": int(case.period),
        "reform": dict(case.parameter_overrides),
        "extra_variables": list(OUTPUTS),
        "spm": {"geography_kind": geography.values["interface_geography"]},
        "backend": "household",
    }
    family_id = household.household_id + ":family"
    spm_id = household.household_id + ":spm"
    job.update(
        {
            "person_links": [
                {
                    "person_id": person.person_id,
                    "person_marital_unit_id": person.marital_unit_id,
                    "person_tax_unit_id": person.tax_unit_id,
                    "person_household_id": household.household_id,
                    "person_family_id": family_id,
                    "person_spm_unit_id": spm_id,
                }
                for person in people
            ],
            "marital_unit_records": [
                {
                    "marital_unit_id": unit.unit_id,
                    **resolved("MaritalUnit", unit.inputs),
                }
                for unit in household.marital_units
            ],
            "tax_unit_records": [
                {"tax_unit_id": unit_id, **job["tax_unit"]}
                for unit_id in household.tax_units
            ],
            "household_id": household.household_id,
            "family_id": family_id,
            "spm_unit_id": spm_id,
        }
    )
    if len(marital_groups) > 1 or len(household.tax_units) > 1:
        job["backend"] = "dataset"
    if not _finite(job):
        _refuse(
            "INPUT_CONTRACT_GAP", "Non-finite inputs cannot enter a situation"
        )
    _refuse_if_any(EARLY_CHECKS, job)
    return job, tuple(sorted(assumptions))


def _read_people(item: Any, count: int) -> list[dict]:
    """One calculation's people, or an error if it can't be trusted."""
    if not isinstance(item, dict):
        raise ValueError("Malformed rules result")
    if "error" in item:
        raise ValueError(item["error"])
    values = item["person"]
    if len(values) != count or not _finite(values):
        raise ValueError("Wrong person count or non-finite rules output")
    if any(
        not (
            0
            <= p["ssi"]
            <= p["ssi_if_takes_up"]
            <= p["ssi_amount_if_eligible"] + 0.01
        )
        for p in values
    ):
        raise ValueError(
            "Federal SSI violates the engine's own applicable FBR bounds"
        )
    return values


class SSIRunner:
    """Run independent cases; refusals count once, alongside successful cases."""

    def __init__(
        self, python: str | Path | None = None, *, timeout: float = 1800
    ):
        self.python = Path(
            python or os.environ.get(PYTHON_ENV, DEFAULT_PYTHON)
        ).expanduser()
        self.timeout = timeout
        self.accounting = Accounting()

    def run(self, case: Case) -> SSIResult:
        outcome = self.run_many([case]).outcomes[0]
        if isinstance(outcome, Refusal):
            raise CountedRefusal(outcome)
        return outcome

    def run_many(self, cases: Sequence[Case]) -> BatchResult:
        duplicates = {
            case_id
            for case_id, count in Counter(
                case.case_id for case in cases if isinstance(case.case_id, str)
            ).items()
            if count > 1
        }
        outcomes: dict[int, SSIResult | Refusal] = {}
        jobs = []
        prepared = []
        for index, case in enumerate(cases):
            self.accounting.attempted += 1
            try:
                if case.case_id in duplicates:
                    _refuse(
                        "INPUT_CONTRACT_GAP",
                        "Case IDs must be unique in a batch",
                    )
                job, assumptions = prepare(case)
            except (
                ContractRefusal,
                ValueError,
                TypeError,
                OverflowError,
                AttributeError,
                KeyError,
            ) as error:
                refusal = Refusal(
                    case.case_id,
                    getattr(error, "condition", "INPUT_CONTRACT_GAP"),
                    str(error),
                    getattr(error, "inputs", ()),
                )
                self.accounting.refusals[refusal.condition] += 1
                outcomes[index] = refusal
            else:
                jobs.append(job)
                prepared.append((index, case, assumptions))
        if jobs:
            # Asked again with both spouses at home, by place in ``jobs``.
            # These follow every case's own request and are never counted.
            at_home = {
                place: again
                for place, job in enumerate(jobs)
                if (again := _both_at_home(job)) is not None
            }
            requests = [*jobs, *at_home.values()]
            try:
                if not self.python.is_file():
                    raise ValueError(
                        f"Rules interpreter absent: {self.python}"
                    )
                process = subprocess.run(
                    [str(self.python), str(CHILD)],
                    input=json.dumps({"pin": load_pin(), "cases": requests}),
                    text=True,
                    capture_output=True,
                    timeout=self.timeout,
                    check=False,
                )
                if process.returncode:
                    raise ValueError("Separate rules interpreter failed")
                payload = json.loads(process.stdout)
                raw = payload["cases"]
                if not isinstance(raw, list) or len(raw) != len(requests):
                    raise ValueError(
                        "Rules interpreter returned an incomplete batch"
                    )
            except (
                ValueError,
                KeyError,
                TypeError,
                OSError,
                subprocess.TimeoutExpired,
            ) as error:
                raw = [{"error": str(error)} for _ in requests]
                payload = {}
            again = dict(zip(at_home, raw[len(jobs) :], strict=True))
            for place, (index, case, assumptions) in enumerate(prepared):
                count = len(case.household.people)
                try:
                    values = _read_people(raw[place], count)
                    outcome = SSIResult(
                        case.case_id,
                        int(case.period),
                        tuple(p.person_id for p in case.household.people),
                        tuple(float(p["ssi"]) for p in values),
                        {
                            name: tuple(p[name] for p in values)
                            for name in OUTPUTS
                        },
                        assumptions,
                        payload["versions"],
                    )
                    _refuse_if_any(
                        LATE_CHECKS,
                        jobs[place],
                        values,
                        (
                            _read_people(again[place], count)
                            if place in again
                            else None
                        ),
                    )
                except ContractRefusal as error:
                    # A ``ValueError`` too, so this must come first: the
                    # engine worked, and the refusal keeps its inputs.
                    outcome = Refusal(
                        case.case_id,
                        error.condition,
                        str(error),
                        error.inputs,
                        after_result=True,
                    )
                    self.accounting.refusals[outcome.condition] += 1
                except (
                    KeyError,
                    ValueError,
                    TypeError,
                    OverflowError,
                ) as error:
                    outcome = Refusal(
                        case.case_id, "RULES_ENGINE_GAP", str(error)
                    )
                    self.accounting.refusals[outcome.condition] += 1
                else:
                    self.accounting.accepted += 1
                outcomes[index] = outcome
        assert self.accounting.attempted == (
            self.accounting.accepted + self.accounting.refused
        )
        return BatchResult(
            tuple(outcomes[index] for index in range(len(cases)))
        )
