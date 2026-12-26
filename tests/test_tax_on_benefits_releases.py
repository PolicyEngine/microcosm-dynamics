"""Comparing two releases' tax on benefits. No engine runs here.

Every household and every engine answer is invented. Only the tests that
read the committed record use the real runs.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import compare_tax_on_benefits_releases as c  # noqa: E402

from populace_dynamics import tax_on_benefits as tob  # noqa: E402
from populace_dynamics.bridge import policyengine_us as bridge  # noqa: E402
from populace_dynamics.section86 import section86_inclusions  # noqa: E402
from tests import test_tax_on_benefits_oracle as oracle  # noqa: E402

# The fixture that the units were copied from. It asks no engine here.
fixture_units = oracle.results

CURRENT = c.EngineRelease("2.300.0", "3.50.0", "a" * 64, "b" * 64)
STATES = ("none", "pre_1993", "current")
UNITS = {worked.name: worked for worked in c.worked_units()}


def state(tax, *, credit=0, niit=0, before=None):
    """One liability state; both definitions hold unless told otherwise."""
    after = tax + niit if before is None else before
    return dict.fromkeys(tob.LIABILITY_VARIABLES, 0) | {
        "income_tax_before_credits": tax,
        "net_investment_income_tax": niit,
        "income_tax_before_refundable_credits": after,
        "income_tax_refundable_credits": credit,
        "income_tax": after - credit,
    }


def engine(benefits, magi, states, *, total=1, shift=0, seen=None, own=None):
    """Answer the adapter's two requests in place of an engine.

    The answers come from the installation that's there at that moment.
    """
    inclusions = section86_inclusions(benefits, magi, "SINGLE")
    baseline = dict.fromkeys(tob.TAXABILITY_VARIABLES, 0) | {
        "tax_unit_social_security_for_taxability": benefits,
        "taxable_ss_magi": magi,
        "tax_unit_taxable_social_security_pre_1993": inclusions.pre_1993,
        "tax_unit_taxable_social_security": inclusions.current + shift,
        "tob_revenue_total": total,
    }
    baseline |= own or {}

    def run(cases, *, variables, **request):
        if seen is not None:
            seen.append(request)
        runs = {}
        for case in cases:
            label = case.case_id.split("_", 3)[3]
            values = baseline if label == "baseline" else states[label]
            runs[case.case_id] = SimpleNamespace(
                values={name: (float(values[name]),) for name in variables}
            )
        installed = c.inspect_installation(request["python"])
        return SimpleNamespace(runs=runs, installation=installed, source={})

    return run


def answer(monkeypatch, name, run, release=c.PINNED):
    installed = SimpleNamespace(core_version=release.core_version)
    monkeypatch.setattr(c, "inspect_installation", lambda python: installed)
    monkeypatch.setattr(tob.named_bridge, "run_policyengine_us_variables", run)
    return c.run_unit(UNITS[name], release, "python")


SINGLE = dict(zip(STATES, map(state, (585, 1354, 1606)), strict=True))


def fund(outcome, reading="primary"):
    return [outcome.values[f"{reading}.{x}"] for x in ("oasdi", "hi", "total")]


def changed(rows):
    return {row.value: row.change for row in rows if row.result == "CHANGED"}


def test_single_filer_by_hand(monkeypatch):
    # Interest 30,000 less deductions of 24,150 leaves 5,850; 10 percent
    # up to 12,400, then 12.
    def tax(benefits):
        income = Decimal(30_000 - 24_150 + benefits)
        low = min(income, Decimal(12_400))
        return low / 10 + (income - low) * 12 / 100

    assert [tax(b) for b in (0, 7500, 9600)] == [585, 1354, 1606]
    old = answer(monkeypatch, "base", engine(20_000, 30_000, SINGLE))
    assert (old.status, old.message) == ("OK", "")
    assert len(old.values) == 58
    assert old.values["inclusion.pre_1993"] == 7500
    assert old.values["inclusion.current"] == 9600
    assert fund(old) == fund(old, "netted") == [769, 252, 1021]

    later = SINGLE | {"current": state(1630)}
    new = answer(monkeypatch, "base", engine(20_000, 30_000, later), CURRENT)
    rows = c.compare({"base": old}, {"base": new})
    assert len(rows) == 58
    moved = changed(rows)
    assert moved["primary.hi"] == moved["primary.total"] == 24
    assert "primary.oasdi" not in moved
    assert moved["current.income_tax"] == 24
    hand = {row.value: row.hand for row in rows if row.hand is not None}
    assert hand == {
        "primary.oasdi": 769,
        "primary.hi": 252,
        "primary.total": 1021,
    }


def test_investment_income_by_hand(monkeypatch):
    states = {
        "none": state(33_842),
        "pre_1993": state(38_642, niit=380),
        "current": state(42_328, niit=912),
    }
    outcome = answer(monkeypatch, "niit", engine(40_000, 190_000, states))
    assert outcome.status == "OK"
    assert fund(outcome) == [4800, 3686, 8486]
    before = "income_tax_before_refundable_credits"
    assert states["current"][before] == 43_240
    assert c.definition_gaps(states["current"]) == ()
    gap = state(42_328, niit=912, before=43_265)
    assert c.definition_gaps(gap) == (before,)


def test_earned_income_credit_by_hand(monkeypatch):
    states = {
        "none": state(500, credit=300),
        "pre_1993": state(800, credit=100),
        "current": state(800, credit=100),
    }
    run = engine(31_117.77777777778, 14_669.869281045752, states)
    outcome = answer(monkeypatch, "eitc", run)
    assert fund(outcome) == [300, 0, 300]
    assert fund(outcome, "netted") == [500, 0, 500]


def test_each_of_the_58_values_has_its_own_source(monkeypatch):
    own = {
        "tax_unit_social_security_for_taxability": 20_000,
        "taxable_ss_magi": 30_000,
        "tax_unit_taxable_social_security_pre_1993": 7500,
        "tax_unit_taxable_social_security": 9600,
        "taxable_social_security_tier_1": 4500,
        "tob_revenue_total": 1021,
        "tob_revenue_oasdi": 769,
        "tob_revenue_medicare_hi": 252,
    }
    expected = {f"pe_us.{name}": amount for name, amount in own.items()}
    expected |= {"inclusion.pre_1993": 7500, "inclusion.current": 9600}
    # A state's amounts are 1 to 12 times its size. So no two are equal
    # within a state, and none is the same in two states.
    names = (
        *("income_tax", "income_tax_refundable_credits"),
        *("income_tax_before_refundable_credits", "income_tax_before_credits"),
        "income_tax_capped_non_refundable_credits",
        *("recapture_of_investment_credit", "qualified_retirement_penalty"),
        *("refundable_ctc", "eitc", "refundable_american_opportunity_credit"),
        *("net_investment_income_tax", "unreported_payroll_tax"),
    )
    states = {}
    for label, size in zip(STATES, (1000, 3000, 7000), strict=True):
        states[label] = {n: size * k for k, n in enumerate(names, 1)}
        expected |= {f"{label}.{n}": one for n, one in states[label].items()}
        # Less 11 and 12 times the size, which aren't Chapter 1 taxes.
        expected[f"{label}.before_refundable_credits"] = (3 - 23) * size
        expected[f"{label}.netted_sensitivity"] = (1 - 23) * size
    for reading, by_size in (("primary", -20), ("netted", -22)):
        for one, sizes in (("oasdi", 2000), ("hi", 4000), ("total", 6000)):
            expected[f"{reading}.{one}"] = by_size * sizes
    assert len(expected) == 58
    run = engine(20_000, 30_000, states, own=own)
    assert answer(monkeypatch, "base", run).values == expected


@pytest.mark.parametrize("label", STATES)
def test_a_new_tax_term_is_noticed(monkeypatch, label):
    # A release that adds a tax we don't ask for breaks the first identity.
    tax = SINGLE[label]["income_tax"]
    states = SINGLE | {label: state(tax, before=tax + 25)}
    outcome = answer(monkeypatch, "base", engine(20_000, 30_000, states))
    assert outcome.status == "DEFINITION_DRIFT"
    assert outcome.message == f"{label}: income_tax_before_refundable_credits"
    assert len(outcome.values) == 58


@pytest.mark.parametrize("name", c.FIRST_IDENTITY + c.SECOND_IDENTITY)
def test_every_term_of_both_identities_counts(name):
    components = state(40_000, credit=300, niit=500)
    components[name] += 1
    assert c.definition_gaps(components)


def test_an_ignored_inclusion_is_not_ok(monkeypatch):
    states = dict.fromkeys(STATES, state(585))
    for total in (1, -1):
        run = engine(20_000, 30_000, states, total=total)
        outcome = answer(monkeypatch, "base", run)
        assert outcome.status == "INCLUSION_IGNORED"
        assert len(outcome.values) == 58
    no_tax = engine(20_000, 30_000, states, total=0)
    assert answer(monkeypatch, "base", no_tax).status == "OK"


@pytest.mark.parametrize(
    "taxes", [(585, 585, 1606), (585, 1606, 1606), (585, 1606, 585)]
)
def test_two_equal_states_are_no_ignored_inclusion(monkeypatch, taxes):
    states = dict(zip(STATES, map(state, taxes), strict=True))
    outcome = answer(monkeypatch, "base", engine(20_000, 30_000, states))
    assert outcome.status == "OK"


def test_drift_comes_before_an_ignored_inclusion(monkeypatch):
    states = dict.fromkeys(STATES, state(585, before=600))
    outcome = answer(monkeypatch, "base", engine(20_000, 30_000, states))
    assert outcome.status == "DEFINITION_DRIFT"


def _failing(error):
    def run(cases, **_):
        raise error

    return run


def test_units_without_an_answer(monkeypatch):
    timed_out = bridge.PolicyEngineUSUnavailable("stopped")
    timed_out.__cause__ = subprocess.TimeoutExpired("python", 1800)
    malformed = bridge.PolicyEngineUSUnavailable("malformed result")
    malformed.__cause__ = ValueError("other variables")
    for run, status in (
        (engine(20_000, 30_000, SINGLE, shift=5), "SECTION_86_MISMATCH"),
        (_failing(timed_out), "TIMED_OUT"),
        (_failing(malformed), "ENGINE_FAILED"),
        (
            _failing(bridge.PolicyEngineUSUnavailable("no such variable")),
            "ENGINE_FAILED",
        ),
    ):
        outcome = answer(monkeypatch, "base", run)
        assert outcome.status == status
        assert outcome.message
        assert outcome.values == {}


@pytest.mark.parametrize(
    "error",
    [
        bridge.UnpublishedSourceError("another release"),
        ValueError("garbled output"),
    ],
)
def test_other_errors_end_the_run(monkeypatch, error):
    with pytest.raises(type(error), match=str(error)):
        answer(monkeypatch, "base", _failing(error))


def test_a_failed_unit_is_not_unchanged(monkeypatch):
    good = answer(monkeypatch, "base", engine(20_000, 30_000, SINGLE))
    failed = c.UnitOutcome("base", "ENGINE_FAILED", "stopped", {})
    for old, new in ((good, failed), (failed, good), (failed, failed)):
        rows = c.compare({"base": old}, {"base": new})
        assert [row.result for row in rows] == ["NOT_COMPARED"]
        assert rows[0].value is None and rows[0].change is None


@pytest.mark.parametrize("status", ["DEFINITION_DRIFT", "INCLUSION_IGNORED"])
def test_a_failed_unit_that_kept_its_amounts_is_not_compared(
    monkeypatch, status
):
    good = answer(monkeypatch, "base", engine(20_000, 30_000, SINGLE))
    amounts = good.values | {"primary.hi": good.values["primary.hi"] - 25}
    failed = replace(good, status=status, values=amounts)
    for old, new in ((failed, good), (good, failed), (failed, failed)):
        rows = c.compare({"base": old}, {"base": new})
        assert [row.result for row in rows] == ["NOT_COMPARED"]
        assert rows[0].value is None and rows[0].change is None


@pytest.mark.parametrize(
    "change",
    [
        {"status": "ok"},
        {"name": "niit"},
        {"values": {}},
        {"values": {"primary.hi": Decimal(1)}},
        {"status": "ENGINE_FAILED"},
        *(
            {"add": {name: value}}
            for name in ("primary.hi", "current.income_tax")
            for value in (
                *map(Decimal, ("NaN", "sNaN", "Infinity", "-Infinity")),
                *(1.0, True, None),
            )
        ),
        {"add": {"primary.other": Decimal(1)}},
    ],
)
def test_an_outcome_must_fit_its_status(change):
    (good,) = drawn_outcomes(1).values()
    change = dict(change)
    if "add" in change:
        change["values"] = good.values | change.pop("add")
    bad = replace(good, **change)
    for old, new in ((good, bad), (bad, good)):
        with pytest.raises(c.ReleaseRecordError):
            c.compare({"unit-0": old}, {"unit-0": new})


def test_the_callers_decimal_context_changes_nothing():
    old = c.UnitOutcome(
        "unit", "OK", "", dict.fromkeys(c.VALUE_NAMES, Decimal("41234.56"))
    )
    moved = {"netted.hi": Decimal("12345.67")}
    new = replace(old, values=old.values | moved)
    values = {
        f"{label}.{name}": Decimal(amount)
        for label, tax in zip(STATES, (41_234, 41_236, 41_238), strict=True)
        for name, amount in state(tax, credit=17, niit=912).items()
    } | {"pe_us.tob_revenue_total": Decimal(4)}
    # Just beyond the tolerance of 0.015625, which three digits would hide.
    apart = {
        f"{label}.{name}": Decimal(amount)
        for label, tax in zip(
            STATES, ("40000", "40000", "40000.0156251"), strict=True
        )
        for name, amount in state(Decimal(tax)).items()
    } | {"pe_us.tob_revenue_total": Decimal(4)}

    def asked():
        rows = c.compare({"unit": old}, {"unit": new})
        return (
            changed(rows),
            c.settle(values),
            c.settle(apart),
            c.tolerance(old.values),
        )

    usual = asked()
    assert usual[0] == {"netted.hi": Decimal("-28888.89")}
    assert usual[1] == usual[2] == ("OK", "")
    with localcontext() as context:
        context.prec = 3
        assert asked() == usual


def test_the_callers_flags_and_traps_stay_as_they_were():
    record = json.loads(c.RECORD_PATH.read_text())["outcomes"]
    values = c.read_outcomes(record["old"])["base"].values
    terms = {
        name.partition(".")[2]: amount
        for name, amount in values.items()
        if name.startswith("current.")
    }
    bad = {"base": record["old"]["base"] | {"values": {"primary.hi": "many"}}}
    with localcontext() as context:
        context.clear_flags()
        for signal in context.traps:
            context.traps[signal] = signal is not InvalidOperation
        context.prec = 3
        before = context.copy()
        sides = [c.read_outcomes(record[side]) for side in ("old", "new")]
        assert len(c.compare(*sides)) == 13 * 58 == 754
        assert c.settle(values) == ("OK", "")
        assert c.definition_gaps(terms) == ()
        assert c.tolerance(values) == Decimal("0.01")
        with pytest.raises(c.ReleaseRecordError):
            c.read_outcomes(bad)
        assert context.flags == before.flags
        assert not any(context.flags.values())
        assert (context.traps, context.prec) == (before.traps, 3)


def test_a_negative_income_is_refused_only_in_the_input(monkeypatch):
    for income in ("interest_income", "employment_income"):
        with pytest.raises(ValueError, match="nonnegative"):
            bridge.BridgePerson("p", 70, **{income: -1})
    facts = {"p": {"taxable_interest_income": -1}}
    loss = replace(UNITS["base"].unit, person_inputs=facts)
    with pytest.raises(ValueError, match="nonnegative"):
        tob._prepare_situation(loss, 2026)
    # An income that the engine works out may be negative.
    states = dict.fromkeys(STATES, state(0))
    run = engine(20_000, -1000, states, total=0)
    outcome = answer(monkeypatch, "base", run)
    assert outcome.status == "OK"
    assert outcome.values["pe_us.taxable_ss_magi"] == -1000
    assert outcome.values["inclusion.current"] == 0


def test_both_releases_must_have_answered_the_same_units():
    unit = c.UnitOutcome("base", "OK", "", {})
    with pytest.raises(c.ReleaseRecordError):
        c.compare({"base": unit}, {})


def test_each_run_asks_for_its_own_release(monkeypatch):
    seen = []
    run = engine(20_000, 30_000, SINGLE, seen=seen)
    for release in (c.PINNED, CURRENT):
        answer(monkeypatch, "base", run, release)
    asked = [
        (one["required_version"], one["expected_package_record_digest"])
        for one in seen
    ]
    pinned = (tob.PE_US_VERSION, tob.PE_US_PACKAGE_RECORD_DIGEST)
    assert asked == [pinned] * 2 + [("2.300.0", "a" * 64)] * 2


def test_a_unit_runs_for_its_own_year_on_the_given_engine(monkeypatch):
    for name, year in (("base", 2026), ("eitc", 2024)):
        seen = []
        run = engine(20_000, 30_000, SINGLE, seen=seen)
        answer(monkeypatch, name, run)
        assert [(one["year"], one["python"]) for one in seen] == [
            (year, "python")
        ] * 2


def test_the_release_is_restored_after_an_error():
    before = tob.PE_US_VERSION, tob.PE_US_PACKAGE_RECORD_DIGEST
    with pytest.raises(RuntimeError):
        with c.use_release(CURRENT):
            assert tob.PE_US_VERSION == "2.300.0"
            assert tob.PE_US_PACKAGE_RECORD_DIGEST == "a" * 64
            raise RuntimeError
    assert (tob.PE_US_VERSION, tob.PE_US_PACKAGE_RECORD_DIGEST) == before
    assert before[0] == c.PINNED.version == "2.61.0"


def test_worked_units():
    names = {
        2026: "base niit payroll JOINT HEAD_OF_HOUSEHOLD SEPARATE replay",
        2024: "signed-0 signed-250 signed-1000 signed-2000 actc eitc",
    }
    assert [(w.year, w.name) for w in c.worked_units()] == [
        (year, name) for year in names for name in names[year].split()
    ]
    for worked in c.worked_units():
        oasdi, hi, total = worked.hand
        assert oasdi + hi == total
        assert all(isinstance(one, Decimal) for one in worked.hand)
        # The adapter accepts each unit's facts.
        assert tob._prepare_situation(worked.unit, worked.year)


def test_worked_units_are_the_fixtures(monkeypatch, fixture_units):
    asked = {}

    def record(units, year, *, python):
        asked.update({name: (year, unit) for name, unit in units.items()})
        return units

    monkeypatch.setattr(oracle, "tax_on_benefits_batch", record)
    for worked in c.worked_units():
        assert fixture_units[worked.name]
        assert asked[worked.name] == (worked.year, worked.unit)


def drawn_outcomes(count=200):
    rng = np.random.default_rng(20261224)
    names = [f"unit-{n}" for n in range(count)]
    template = c.VALUE_NAMES
    outcomes = {}
    for name in names:
        cents = rng.integers(0, 5_000_000, len(template))
        values = {
            value: Decimal(int(cent)) / 100
            for value, cent in zip(template, cents, strict=True)
        }
        outcomes[name] = c.UnitOutcome(name, "OK", "", values)
    return outcomes


def test_an_outcome_against_itself_is_the_same():
    outcomes = drawn_outcomes()
    rows = c.compare(outcomes, outcomes)
    assert len(rows) == 200 * 58
    assert {row.result for row in rows} == {"SAME"}
    assert {row.change for row in rows} == {0}


def test_swapping_the_releases_flips_every_change():
    old = drawn_outcomes()
    new = dict(zip(old, reversed(old.values()), strict=True))
    new = {name: replace(one, name=name) for name, one in new.items()}
    there, back = c.compare(old, new), c.compare(new, old)
    assert [row.result for row in there] == [row.result for row in back]
    assert [row.change for row in there] == [-row.change for row in back]
    assert "CHANGED" in {row.result for row in there}


def test_one_dollar_marks_only_its_own_row():
    rng = np.random.default_rng(1)
    old = drawn_outcomes()
    for name, outcome in old.items():
        value = c.VALUE_NAMES[rng.integers(58)]
        values = dict(outcome.values)
        values[value] += 1
        rows = c.compare(
            {name: outcome}, {name: replace(outcome, values=values)}
        )
        assert changed(rows) == {value: 1}


def test_tolerance_grows_with_the_largest_liability():
    small = {"current.income_tax": Decimal(100)}
    large = {"current.income_tax": Decimal(200_000)}
    assert c.tolerance(small) == Decimal("0.01")
    # float32 values lie 1/64 apart from 131,072 to 262,144.
    assert c.tolerance(small, large) == Decimal("0.0625")
    # A negative liability counts by its size.
    refund = {"current.income_tax": Decimal(-200_000)}
    assert c.tolerance(small, refund) == Decimal("0.0625")
    # Benefits aren't liabilities.
    assert c.tolerance({"pe_us.taxable_ss_magi": Decimal(200_000)}) == Decimal(
        "0.01"
    )


@pytest.mark.parametrize(
    "largest, allowed",
    [
        (Decimal(100), Decimal("0.01")),
        # Four float32 steps are 1/64 of a dollar at 40,000 dollars.
        (Decimal(40_000), Decimal("0.015625")),
    ],
)
def test_the_tolerance_to_the_last_fraction(monkeypatch, largest, allowed):
    beyond = allowed + Decimal("0.000001")
    values = dict.fromkeys(c.VALUE_NAMES, Decimal(0))
    values["current.income_tax"] = largest
    old = c.UnitOutcome("unit", "OK", "", values)
    for change, moved in ((allowed, {}), (beyond, {"netted.hi": beyond})):
        new = replace(old, values=values | {"netted.hi": change})
        assert changed(c.compare({"unit": old}, {"unit": new})) == moved
    gap = ("income_tax_before_refundable_credits",)
    for more, gaps in ((allowed, ()), (beyond, gap)):
        assert c.definition_gaps(state(largest, before=largest + more)) == gaps
    # Taxes that far apart are equal, and a total that small is zero.
    for apart, total, status in (
        (allowed, beyond, "INCLUSION_IGNORED"),
        (beyond, beyond, "OK"),
        (allowed, allowed, "OK"),
    ):
        states = dict.fromkeys(STATES, state(largest))
        states["current"] = state(largest + apart)
        run = engine(20_000, 30_000, states, total=total)
        assert answer(monkeypatch, "base", run).status == status


def test_either_release_can_set_the_tolerance():
    (small,) = drawn_outcomes(1).values()
    small = replace(small, values=dict.fromkeys(c.VALUE_NAMES, Decimal(3)))
    # Four float32 steps are 1/32 of a dollar at 70,000 dollars.
    moved = small.values | {
        "current.income_tax": Decimal(70_000),
        "pe_us.taxable_ss_magi": Decimal("3.03"),
    }
    large = replace(small, values=moved)
    for old, new in ((small, large), (large, small)):
        rows = c.compare({"unit-0": old}, {"unit-0": new})
        assert list(changed(rows)) == ["current.income_tax"]


GOOD = {
    "version": "2.238.5",
    "core_version": "3.40.0",
    "package_record_digest": "0" * 64,
    "wheel_sha256": "1" * 64,
}


def _written(path, content):
    path.write_text(json.dumps(content))
    return path


def test_current_release_file(tmp_path):
    release = c.read_release(_written(tmp_path / "r.json", GOOD))
    assert release == c.EngineRelease(*GOOD.values())
    committed = c.read_release(c.CURRENT_RELEASE_PATH)
    assert committed.version != c.PINNED.version
    with pytest.raises(FrozenInstanceError):
        release.version = "2.300.0"


@pytest.mark.parametrize(
    "change",
    [
        {"version": None},
        {"core_version": " "},
        {"package_record_digest": "0" * 63},
        {"wheel_sha256": "g" * 64},
        {"wheel_sha256": "1" * 65},
        {"version": "2.238.4"},
        # Another text for a release would count as another release.
        {"version": "2.238.05"},
        {"version": "٢.٢٣٨.٥"},
        {"version": "2.238.5\n"},
        # As text it would sort after 2.238.5.
        {"version": "2.61.0"},
        {"version": "2.239.0rc1"},
    ],
)
def test_bad_release_files(tmp_path, change):
    path = _written(tmp_path / "r.json", GOOD | change)
    with pytest.raises(c.ReleaseRecordError):
        c.read_release(path)


@pytest.mark.parametrize("name", GOOD)
def test_release_fields_must_be_there(tmp_path, name):
    content = {key: value for key, value in GOOD.items() if key != name}
    with pytest.raises(c.ReleaseRecordError):
        c.read_release(_written(tmp_path / "r.json", content))


def saved(outcome):
    return c._as_json({outcome.name: outcome})[outcome.name]


def test_a_damaged_file_is_refused_by_name(monkeypatch, tmp_path):
    path = tmp_path / "file.json"
    unit = saved(answer(monkeypatch, "base", engine(20_000, 30_000, SINGLE)))

    def refused(text, *readers):
        path.write_text(text if isinstance(text, str) else json.dumps(text))
        for reader in readers:
            with pytest.raises(c.ReleaseRecordError):
                reader(path)

    for text in ("", "{", "[]", "null", '{"version": "1", "version": "2"}'):
        refused(text, c.read_release, c.read_run)
    run = {"release": GOOD, "outcomes": {"base": unit}}
    assert c.read_run(_written(path, run))[1]["base"].status == "OK"
    twice = json.dumps(run)[:-2] + f', "base": {json.dumps(unit)}' + "}}"
    assert json.loads(twice) == run
    refused(twice, c.read_run)
    for change in (
        {"release": None},
        {"outcomes": None},
        {"outcomes": []},
        {"outcomes": {"base": None}},
        *({"outcomes": {"base": unit | {key: None}}} for key in unit),
        {"outcomes": {"base": unit | {"status": "ok"}}},
        {"outcomes": {"another": unit}},
    ):
        refused(run | change, c.read_run)
    for amount in ("NaN", "Infinity", "many", "", 0.1, None, True):
        values = unit["values"] | {"primary.hi": amount}
        with pytest.raises(c.ReleaseRecordError, match="base: primary.hi"):
            c.read_outcomes({"base": unit | {"values": values}})


#: Amounts of the engine that no other value of a unit follows from.
UNCHECKED = {
    "pe_us.taxable_social_security_tier_1",
    "pe_us.tob_revenue_total",
    "pe_us.tob_revenue_oasdi",
    "pe_us.tob_revenue_medicare_hi",
    *(
        f"{label}.{credit}"
        for label in STATES
        for credit in (
            "refundable_ctc",
            "eitc",
            "refundable_american_opportunity_credit",
        )
    ),
}


def test_which_damaged_amounts_are_noticed(monkeypatch):
    # The tax of the current law from 1,606 to 1,631 dollars, for example.
    unit = saved(answer(monkeypatch, "base", engine(20_000, 30_000, SINGLE)))
    assert unit["values"]["current.income_tax"] == "1606.0"
    unnoticed = set()
    for name, amount in unit["values"].items():
        values = unit["values"] | {name: str(Decimal(amount) + 25)}
        try:
            c.read_outcomes({"base": unit | {"values": values}})
        except c.ReleaseRecordError as error:
            assert str(error).startswith("base: ")
        else:
            unnoticed.add(name)
    assert unnoticed == UNCHECKED
    assert len(c.VALUE_NAMES) - len(unnoticed) == 45


def test_a_missing_amount_is_refused(monkeypatch):
    unit = saved(answer(monkeypatch, "base", engine(20_000, 30_000, SINGLE)))
    for name in c.VALUE_NAMES:
        values = {k: one for k, one in unit["values"].items() if k != name}
        with pytest.raises(c.ReleaseRecordError, match=f"base: .*{name}"):
            c.read_outcomes({"base": unit | {"values": values}})


def test_damage_to_several_amounts_that_fit_each_other(monkeypatch):
    unit = saved(answer(monkeypatch, "base", engine(20_000, 30_000, SINGLE)))
    benefits = "pe_us.tax_unit_social_security_for_taxability"
    for damage in (
        # Taxable benefits that don't follow from benefits and income.
        {
            "inclusion.current": "9625",
            "pe_us.tax_unit_taxable_social_security": "9625",
        },
        {"primary.hi": "277", "primary.total": "1046"},
        {benefits: "-1"},
    ):
        values = unit["values"] | damage
        with pytest.raises(c.ReleaseRecordError, match="^base: "):
            c.read_outcomes({"base": unit | {"values": values}})


def _with_status(monkeypatch, status):
    if status == "ENGINE_FAILED":
        run = _failing(bridge.PolicyEngineUSUnavailable("stopped"))
    else:
        states = {
            "OK": SINGLE,
            "DEFINITION_DRIFT": SINGLE | {"current": state(1606, before=1631)},
            "INCLUSION_IGNORED": dict.fromkeys(STATES, state(585)),
        }[status]
        run = engine(20_000, 30_000, states, total=700.000244140625)
    outcome = answer(monkeypatch, "base", run)
    assert outcome.status == status
    return outcome


STATUSES = ("OK", "DEFINITION_DRIFT", "INCLUSION_IGNORED", "ENGINE_FAILED")


@pytest.mark.parametrize("status", STATUSES)
def test_a_saved_status_is_the_one_its_amounts_give(monkeypatch, status):
    unit = saved(_with_status(monkeypatch, status))
    for other in STATUSES:
        content = {"base": unit | {"status": other}}
        if other == status:
            assert c.read_outcomes(content)["base"].status == status
            continue
        with pytest.raises(c.ReleaseRecordError, match="^base: "):
            c.read_outcomes(content)


@pytest.fixture
def machine(monkeypatch, tmp_path):
    """The command line with an invented installation and invented runs."""
    monkeypatch.setattr(
        c, "CURRENT_RELEASE_PATH", _written(tmp_path / "current.json", GOOD)
    )
    monkeypatch.setattr(c, "RECORD_PATH", tmp_path / "record.json")
    made = SimpleNamespace(core=c.PINNED.core_version, ran=[], statuses={})
    monkeypatch.setattr(
        c,
        "inspect_installation",
        lambda python: SimpleNamespace(core_version=made.core),
    )
    real = c.run_unit

    def run_unit(worked, release, python):
        made.ran.append(worked.name)
        status = made.statuses.get(worked.name, "OK")
        if status != "OK":
            return c.UnitOutcome(worked.name, status, "", {})
        # Other taxes for each unit, so the two releases differ. Without
        # benefits, nothing is taxable under any filing status.
        size = 100 * len(made.ran)
        states = {
            label: state(size * place) for place, label in enumerate(STATES, 1)
        }
        monkeypatch.setattr(
            tob.named_bridge,
            "run_policyengine_us_variables",
            engine(0, 0, states),
        )
        return real(worked, release, python)

    monkeypatch.setattr(c, "run_unit", run_unit)

    def run(release, out):
        made.core = c.PINNED.core_version if release == "pinned" else "3.40.0"
        c.main(
            ["run", "--release", release, "--python", "p", "--out", str(out)]
        )

    made.run = run
    made.path = tmp_path
    return made


def test_another_core_is_refused(machine):
    machine.core = "3.33.13"
    out = machine.path / "old.json"
    arguments = ["--release", "pinned", "--python", "p", "--out", str(out)]
    with pytest.raises(c.CoreVersionError):
        c.main(["run", *arguments])
    assert machine.ran == [] and not out.exists()


def test_a_unit_asks_for_the_core(monkeypatch):
    seen, cores = [], ["3.33.13"]
    monkeypatch.setattr(
        c,
        "inspect_installation",
        lambda python: SimpleNamespace(core_version=cores[-1]),
    )
    invented = engine(20_000, 30_000, SINGLE, seen=seen)

    def run_on(run):
        monkeypatch.setattr(
            tob.named_bridge, "run_policyengine_us_variables", run
        )
        return c.run_unit(UNITS["base"], c.PINNED, "python")

    with pytest.raises(c.CoreVersionError, match="3.33.13, not 3.33.12"):
        run_on(invented)
    assert seen == []
    cores.append("3.33.12")
    assert run_on(invented).status == "OK"

    # Another core that comes while the unit is running.
    stopped = _failing(bridge.PolicyEngineUSUnavailable("stopped"))
    for answered in (
        invented,
        stopped,
        engine(20_000, 30_000, SINGLE, shift=5),
    ):
        cores[:] = ["3.33.12"]

        def replaced(cases, answered=answered, **request):
            cores.append("3.33.13")
            return answered(cases, **request)

        with pytest.raises(c.CoreVersionError):
            run_on(replaced)


def test_a_core_that_changes_after_the_third_unit(machine, monkeypatch):
    invented = c.run_unit

    def run_unit(worked, release, python):
        if len(machine.ran) == 3:
            machine.core = "3.33.13"
        return invented(worked, release, python)

    monkeypatch.setattr(c, "run_unit", run_unit)
    out = machine.path / "old.json"
    with pytest.raises(c.CoreVersionError):
        machine.run("pinned", out)
    release, outcomes = c.read_run(out)
    assert release == c.PINNED
    assert list(outcomes) == ["base", "niit", "payroll"]
    assert {one.status for one in outcomes.values()} == {"OK"}


def test_a_run_hands_on_its_release_and_interpreter(machine, monkeypatch):
    seen = []

    def inspect(python):
        seen.append(python)
        return SimpleNamespace(core_version=machine.core)

    def run_unit(worked, release, python):
        seen.append((release, python))
        return c.UnitOutcome(worked.name, "ENGINE_FAILED", "stopped", {})

    monkeypatch.setattr(c, "inspect_installation", inspect)
    monkeypatch.setattr(c, "run_unit", run_unit)
    current = c.EngineRelease(**GOOD)
    for name, release in (("pinned", c.PINNED), ("current", current)):
        seen.clear()
        machine.run(name, machine.path / f"{name}-run.json")
        assert seen == ["p"] + [(release, "p")] * 13


def test_a_run_goes_on_where_it_stopped(machine):
    out = machine.path / "old.json"
    machine.statuses = {"niit": "TIMED_OUT", "actc": "ENGINE_FAILED"}
    machine.run("pinned", out)
    assert machine.ran == list(UNITS)
    machine.ran.clear()
    machine.statuses = {}
    machine.run("pinned", out)
    assert machine.ran == ["niit"]
    release, outcomes = c.read_run(out)
    assert release == c.PINNED
    assert list(outcomes) == list(UNITS)
    assert outcomes["actc"].status == "ENGINE_FAILED"


def test_an_error_keeps_the_units_before_it(machine, monkeypatch):
    invented = c.run_unit

    def run_unit(worked, release, python):
        if worked.name == "payroll":
            raise bridge.UnpublishedSourceError("another release")
        return invented(worked, release, python)

    monkeypatch.setattr(c, "run_unit", run_unit)
    out = machine.path / "old.json"
    with pytest.raises(bridge.UnpublishedSourceError):
        machine.run("pinned", out)
    assert list(c.read_run(out)[1]) == ["base", "niit"]


@pytest.mark.parametrize("status", STATUSES)
def test_an_outcome_comes_back_from_its_file(monkeypatch, tmp_path, status):
    outcomes = {"base": _with_status(monkeypatch, status)}
    path = _written(tmp_path / "o.json", c._as_json(outcomes))
    content = json.loads(path.read_text())
    if status != "ENGINE_FAILED":
        total = content["base"]["values"]["pe_us.tob_revenue_total"]
        assert total == "700.000244140625"
    assert c.read_outcomes(content) == outcomes


def test_a_damaged_run_is_neither_continued_nor_compared(machine):
    old, new = machine.path / "old.json", machine.path / "new.json"
    machine.run("pinned", old)
    machine.run("current", new)
    machine.ran.clear()
    for path, release in ((old, "pinned"), (new, "current")):
        sound = path.read_text()
        for name, change in (
            ("current.income_tax", lambda text: str(Decimal(text) + 25)),
            ("primary.total", None),
        ):
            content = json.loads(sound)
            values = content["outcomes"]["eitc"]["values"]
            text = values.pop(name)
            if change is not None:
                values[name] = change(text)
            _written(path, content)
            with pytest.raises(c.ReleaseRecordError, match="^eitc: "):
                machine.run(release, path)
            with pytest.raises(c.ReleaseRecordError, match="^eitc: "):
                _compare(old, new)
            assert json.loads(path.read_text()) == content
        path.write_text(sound)
    assert machine.ran == [] and not c.RECORD_PATH.exists()
    _compare(old, new)
    assert c.RECORD_PATH.exists()


def test_a_file_of_another_release_is_refused(machine):
    out = machine.path / "old.json"
    machine.run("pinned", out)
    with pytest.raises(c.ReleaseRecordError):
        machine.run("current", out)
    # The same release with another core is another run as well.
    content = json.loads(out.read_text())
    content["release"]["core_version"] = "3.33.13"
    _written(out, content)
    with pytest.raises(c.ReleaseRecordError):
        machine.run("pinned", out)


def _compare(old, new):
    c.main(
        ["compare", "--old", str(old), "--new", str(new)]
        + ["--out", str(c.RECORD_PATH)]
    )


def test_two_files_of_one_version_are_refused(machine):
    old, new = machine.path / "old.json", machine.path / "new.json"
    machine.run("pinned", old)
    machine.run("pinned", new)
    with pytest.raises(c.ReleaseRecordError):
        _compare(old, new)
    # The version decides, whatever the core.
    content = json.loads(new.read_text())
    content["release"]["core_version"] = "3.33.13"
    _written(new, content)
    with pytest.raises(c.ReleaseRecordError, match="both files come from"):
        _compare(old, new)
    assert not c.RECORD_PATH.exists()


def test_swapped_files_are_refused(machine):
    # The new release of a comparison has to be a current one.
    old, new = machine.path / "old.json", machine.path / "new.json"
    machine.run("pinned", old)
    machine.run("current", new)
    with pytest.raises(c.ReleaseRecordError):
        _compare(new, old)
    assert not c.RECORD_PATH.exists()


def test_an_older_release_is_not_the_new_one(machine):
    # Both are current, so only their order tells that they're swapped.
    paths = []
    for version in ("2.250.0", "2.249.12"):
        _written(c.CURRENT_RELEASE_PATH, GOOD | {"version": version})
        paths.append(machine.path / f"{version}.json")
        machine.run("current", paths[-1])
    with pytest.raises(c.ReleaseRecordError, match="swapped"):
        _compare(*paths)
    assert not c.RECORD_PATH.exists()
    _compare(*reversed(paths))
    assert c.RECORD_PATH.exists()


def test_the_record_replaces_no_run_file(machine, monkeypatch):
    old, new = machine.path / "old.json", machine.path / "new.json"
    machine.run("pinned", old)
    machine.run("current", new)
    before = old.read_bytes(), new.read_bytes()
    for path in (old, new):
        monkeypatch.setattr(c, "RECORD_PATH", path)
        with pytest.raises(c.ReleaseRecordError, match="is a run file"):
            _compare(old, new)
    assert (old.read_bytes(), new.read_bytes()) == before


def test_a_run_file_by_another_name_is_still_a_run_file(machine, monkeypatch):
    # One file with two names, as Old.json and old.json are on some disks.
    old, new = machine.path / "old.json", machine.path / "new.json"
    machine.run("pinned", old)
    machine.run("current", new)
    for number, path in enumerate((old, new)):
        other = machine.path / f"other-{number}.json"
        other.hardlink_to(path)
        monkeypatch.setattr(c, "RECORD_PATH", other)
        with pytest.raises(c.ReleaseRecordError, match="is a run file"):
            _compare(old, new)
        assert other.samefile(path)


def test_the_temporary_file_is_nobody_elses(machine):
    # Both runs have names that a temporary file might get.
    old = machine.path / "record.json.partial"
    new = machine.path / "record.json.tmp"
    machine.run("pinned", old)
    machine.run("current", new)
    before = {path: path.read_bytes() for path in machine.path.iterdir()}
    _compare(old, new)
    after = {path: path.read_bytes() for path in machine.path.iterdir()}
    assert len(json.loads(after.pop(c.RECORD_PATH))["compared"]) == 13
    assert after == before


def test_a_taken_temporary_name_is_left_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(c, "uuid4", lambda: SimpleNamespace(hex="taken"))
    out, taken = tmp_path / "run.json", tmp_path / "run.json.taken.partial"
    taken.write_text("another file")
    with pytest.raises(FileExistsError):
        c._write(out, {})
    assert taken.read_text() == "another file" and not out.exists()


def test_a_failed_write_leaves_nothing_behind(monkeypatch, tmp_path):
    out = tmp_path / "run.json"
    c._write(out, {"a": 1})
    before = out.read_bytes()
    with pytest.raises(TypeError):
        c._write(out, {"a": object()})
    assert [*tmp_path.iterdir()] == [out]

    def stop(path, target):
        raise KeyboardInterrupt

    monkeypatch.setattr(Path, "replace", stop)
    with pytest.raises(KeyboardInterrupt):
        c._write(out, {"a": 2})
    assert [*tmp_path.iterdir()] == [out] and out.read_bytes() == before


def test_a_run_file_with_a_value_missing_makes_no_record(machine):
    old, new = machine.path / "old.json", machine.path / "new.json"
    machine.run("pinned", old)
    machine.run("current", new)
    content = json.loads(new.read_text())
    del content["outcomes"]["eitc"]["values"]["primary.hi"]
    _written(new, content)
    with pytest.raises(c.ReleaseRecordError, match="eitc"):
        _compare(old, new)
    assert not c.RECORD_PATH.exists()


def test_the_record_holds_thirteen_units(machine, capsys):
    old, new = machine.path / "old.json", machine.path / "new.json"
    machine.run("pinned", old)
    machine.statuses = {"niit": "ENGINE_FAILED"}
    machine.run("current", new)
    began = date.today()
    _compare(old, new)
    record = json.loads(c.RECORD_PATH.read_text())
    assert capsys.readouterr().out.splitlines()[-1] == (
        f"12 units compared, 1 not; {len(record['changed'])} values changed"
    )
    assert record["compared"] == [name for name in UNITS if name != "niit"]
    assert record["not_compared"] == ["niit"]
    assert record["releases"]["old"] == asdict(c.PINNED)
    assert record["releases"]["new"] == GOOD
    assert began <= date.fromisoformat(record["date"]) <= date.today()
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
    )
    assert record["commit"] == head.stdout.strip()
    assert {row["unit"] for row in record["changed"]} == {*record["compared"]}
    check_record(record)


def test_compare_writes_where_it_is_told(machine):
    old, new = machine.path / "old.json", machine.path / "new.json"
    machine.run("pinned", old)
    machine.run("current", new)
    out = machine.path / "elsewhere.json"
    c.main(
        ["compare", "--old", str(old), "--new", str(new), "--out", str(out)]
    )
    assert len(json.loads(out.read_text())["compared"]) == 13
    assert not c.RECORD_PATH.exists()


def test_an_unfinished_run_makes_no_record(machine):
    old, new = machine.path / "old.json", machine.path / "new.json"
    machine.run("pinned", old)
    machine.statuses = {"niit": "TIMED_OUT"}
    machine.run("current", new)
    with pytest.raises(c.ReleaseRecordError):
        _compare(old, new)
    content = json.loads(old.read_text())
    del content["outcomes"]["base"]
    _written(old, content)
    machine.statuses = {}
    machine.run("current", new)
    with pytest.raises(c.ReleaseRecordError):
        _compare(old, new)


def check_record(record):
    """Work out again what the record compares, and its changes."""
    sides = {
        side: c.read_outcomes(record["outcomes"][side])
        for side in ("old", "new")
    }
    for outcomes in sides.values():
        assert list(outcomes) == list(UNITS)
        for outcome in outcomes.values():
            if outcome.values:
                assert set(outcome.values) == set(c.VALUE_NAMES)
    moved, skipped = [], []
    for name in UNITS:
        old, new = sides["old"][name], sides["new"][name]
        if not old.status == new.status == "OK":
            skipped.append(name)
            continue
        liabilities = [
            abs(amount)
            for one in (old, new)
            for value, amount in one.values.items()
            if value.split(".")[0] in STATES
        ]
        step = bridge.float32_step(float(max(liabilities)))
        allowed = max(Decimal("0.01"), Decimal(4 * step))
        by_hand = {
            f"primary.{one}": str(amount)
            for one, amount in zip(
                ("oasdi", "hi", "total"), UNITS[name].hand, strict=True
            )
        }
        for value in c.VALUE_NAMES:
            change = new.values[value] - old.values[value]
            if abs(change) > allowed:
                moved.append(
                    {
                        "unit": name,
                        "value": value,
                        "hand": by_hand.get(value),
                        "old": str(old.values[value]),
                        "new": str(new.values[value]),
                        "change": str(change),
                    }
                )
    assert record["not_compared"] == skipped
    assert record["compared"] == [n for n in UNITS if n not in skipped]
    assert moved == record["changed"]
    return sides


def test_one_changed_tax_in_the_committed_record_is_refused():
    outcomes = json.loads(c.RECORD_PATH.read_text())["outcomes"]["new"]
    values = outcomes["base"]["values"]
    assert values["current.income_tax"] == "1606.0"
    values["current.income_tax"] = "1631.0"
    with pytest.raises(c.ReleaseRecordError, match="^base: "):
        c.read_outcomes(outcomes)


def test_committed_record():
    record = json.loads(c.RECORD_PATH.read_text())
    assert c.EngineRelease(**record["releases"]["old"]) == c.PINNED
    current = c.read_release(c.CURRENT_RELEASE_PATH)
    assert c.EngineRelease(**record["releases"]["new"]) == current
    sides = check_record(record)
    for outcomes in sides.values():
        for outcome in outcomes.values():
            assert outcome.status != "TIMED_OUT"
            if outcome.values:
                again = c.settle(outcome.values)
                assert again == (outcome.status, outcome.message)
    # The releases' own totals: 2.61.0's as tests/test_tax_on_benefits_oracle.py
    # has them, and the current release's, which equal the hand values.
    for side, totals in (("old", (9398, 700, 500)), ("new", (8486, 0, 300))):
        for name, total in zip(("niit", "actc", "eitc"), totals, strict=True):
            own = sides[side][name].values["pe_us.tob_revenue_total"]
            assert abs(own - total) <= Decimal("0.01")
    assert date.fromisoformat(record["date"])
    assert len(record["commit"]) == 40
    for name, worked in UNITS.items():
        old = sides["old"][name]
        assert old.status == "OK"
        for found, hand in zip(fund(old), worked.hand, strict=True):
            assert abs(found - hand) <= Decimal("0.01")
