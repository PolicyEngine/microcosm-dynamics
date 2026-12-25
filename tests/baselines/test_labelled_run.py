"""The labelled run on invented people under any registered baseline.

INVENTED DATA - NOT A COMPARISON.  The people are the invented
generator's, and the oracle's parameters are ``invented_base_params``.
The baselines' own committed inputs are read through their accessors.
"""

from __future__ import annotations

import dataclasses
import hashlib
import inspect
import json
import re
from collections import Counter
from fractions import Fraction
from functools import cache, wraps
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import scenario_benefits as sb
from populace_dynamics.baselines import (
    BASELINE_NAMES,
    INVENTED_SEED,
    build_track_a_inputs,
    get_baseline,
    labelled_run,
    track_a_config_for,
)
from populace_dynamics.baselines.labelled_run import (
    IncreaseStatus,
    LabelledRunRefusal,
    check_mortality,
    increase_years,
    run_labelled,
)
from populace_dynamics.cola_track_a import run_track_a
from populace_dynamics.cola_track_a.benefits import (
    AuxiliaryRule,
    BenefitContext,
    PiaRecord,
    StateLookups,
    _Calculator,
    reference_benefit_rows,
)
from populace_dynamics.cola_track_a.config import (
    INVENTED_COHORT_LABEL,
    REGISTERED_ROWS,
    TRACK_A_LABELS,
    TrackAConfig,
)
from populace_dynamics.cola_track_a.runner import a1_parameter_block
from populace_dynamics.estimates.cola_age_profile import (
    ColaAgeProfileConfig,
    tabulate_cola_age_profile,
)
from tests.baselines.test_invented_smoke import invented_base_params

REFUSE = sb.NegativeRatePolicy.REFUSE
FLOOR = sb.NegativeRatePolicy.FLOOR_AT_ZERO
TR2026, CBO2026 = "tr2026_intermediate", "cbo2026_long_term"

#: The 2026 Trustees baseline's increases in percent, 2009 to 2030, as
#: the brief gives them: the oracle for every number worked out by hand.
PERCENT = dict(
    zip(
        range(2009, 2031),
        [
            *("0", "0", "3.6", "1.7", "1.5", "1.7", "0", "0.3", "2.0"),
            *("2.8", "1.6", "1.3", "5.9", "8.7", "3.2", "2.5", "2.8"),
            *("2.7", "2.4", "2.4", "2.4", "2.4"),
        ],
        strict=True,
    )
)


def cola_2026(last=2030):
    return get_baseline(TR2026).cola_rates(2008, last)


def refused(call, reason):
    with pytest.raises(LabelledRunRefusal) as caught:
        call()
    assert isinstance(caught.value, ValueError)
    assert caught.value.reason == reason
    return caught.value


@cache
def built(name, rows=("R0",), draws=(0,), seed=INVENTED_SEED):
    """Baseline, configuration and inputs, built once for the module."""
    baseline = get_baseline(name)
    config = track_a_config_for(
        TrackAConfig(rows=rows, draw_indices=draws), baseline
    )
    inputs = build_track_a_inputs(
        config,
        baseline,
        data_provenance="invented",
        base_params=invented_base_params(),
        invented_seed=seed,
    )
    return baseline, config, inputs


@cache
def evaluated(name, *, policy=FLOOR, cut=0.01, **options):
    baseline, config, inputs = built(name, **options)
    config = dataclasses.replace(config, annual_reduction=cut)
    return labelled_run._run_inputs(baseline, inputs, config, policy)


# --- the years -------------------------------------------------------------


def test_years_say_which_increases_the_cut_reaches():
    years = increase_years(
        cola_2026(), sb.COLAReform(negative_rate_policy=REFUSE), last=2030
    )
    assert [item.year for item in years] == list(range(2009, 2031))
    for item in years:
        printed = float(PERCENT[item.year]) / 100
        assert item.baseline == pytest.approx(printed, abs=1e-15)
        assert item.reformed == pytest.approx(max(printed - 0.01, 0))
        assert item.taken == pytest.approx(min(printed, 0.01))
    by_status = {
        status: [item.year for item in years if item.status is status]
        for status in IncreaseStatus
    }
    assert by_status[IncreaseStatus.NO_INCREASE] == [2009, 2010, 2015]
    assert by_status[IncreaseStatus.CUT_IN_PART] == [2016]
    assert len(by_status[IncreaseStatus.CUT_IN_FULL]) == 18
    in_2016 = next(item for item in years if item.year == 2016)
    assert (in_2016.taken, in_2016.reformed) == (0.003, 0.0)


def test_an_increase_equal_to_the_cut_is_cut_in_full():
    source = SimpleNamespace(rate_for_determination_year=lambda year: 0.01)
    reform = sb.COLAReform(first_reduced_determination_year=2020)
    (item,) = increase_years(source, reform, last=2020)
    assert item.status is IncreaseStatus.CUT_IN_FULL
    assert (item.reformed, item.taken) == (0.0, 0.01)


@pytest.mark.parametrize(
    "cut, years",
    [(0.01, (2009, 2010, 2015, 2016)), (0.0, (2009, 2010, 2015))],
)
def test_refuse_names_the_row_and_its_years(cut, years):
    error = refused(
        lambda: run_labelled(
            TR2026,
            TrackAConfig(
                rows=("R0",), draw_indices=(0,), annual_reduction=cut
            ),
            no_increase="refuse",
            base_params=invented_base_params(),
        ),
        "increase_too_small",
    )
    assert (error.row, error.years) == ("R0", years)


@pytest.mark.parametrize("first", [2020, 2021])
def test_an_increase_below_zero_is_refused(first):
    """The law knows none, so the baseline that gives one is wrong."""
    rates = {2020: 0.02, 2021: -0.01, 2022: 0.0, 2023: -0.001}
    source = SimpleNamespace(rate_for_determination_year=rates.__getitem__)
    reform = sb.COLAReform(
        first_reduced_determination_year=first, negative_rate_policy=FLOOR
    )
    error = refused(
        lambda: increase_years(source, reform, last=2023),
        "increase_below_zero",
    )
    assert error.years == (2021, 2023)


def test_an_increase_below_zero_before_the_first_cut_is_refused():
    """2008's is paid in every baseline amount, though no row cuts it."""
    baseline, config, inputs = built(TR2026)
    cola = inputs.baseline

    def rate(year):
        return (
            -0.01 if year == 2008 else cola.rate_for_determination_year(year)
        )

    changed = dataclasses.replace(
        inputs, baseline=SimpleNamespace(rate_for_determination_year=rate)
    )
    error = refused(
        lambda: labelled_run._run_inputs(baseline, changed, config, FLOOR),
        "increase_below_zero",
    )
    assert error.years == (2008,)


@pytest.mark.parametrize("rule", [None, "", "floor", 0, True, ["refuse"]])
def test_the_rule_for_no_increase_has_to_be_named(rule):
    refused(
        lambda: run_labelled(TR2026, TrackAConfig(), no_increase=rule),
        "no_increase_rule_missing",
    )


# --- one benefit -----------------------------------------------------------


def calculator(cola, policy=FLOOR, *, row="R0", cut=0.01, reference=2030):
    config = TrackAConfig(reference_year=reference, annual_reduction=cut)
    context = BenefitContext(
        cohort=SimpleNamespace(persons_by_id=None),
        params=None,
        baseline=cola,
        config=config,
    )
    return labelled_run._PolicyCalculator(
        context, REGISTERED_ROWS[row], None, Counter(), {}, policy=policy
    )


def pia_record(eligibility=2009, amount=1000.0, factor=1.0):
    return PiaRecord(
        person_id=1,
        kind="retired",
        component="retired_worker",
        basis=sb.EligibilityBasis.AGE_62,
        eligibility_year=eligibility,
        entitlement_year=eligibility,
        eligibility_pia=amount,
        claim_age_factor=factor,
        level_basis="INVENTED",
    )


def test_one_benefit_by_hand():
    made = calculator(cola_2026())
    base, reform = made._worker_paths(pia_record(), 2009)
    years = (2016, 2017, 2018)
    assert [base[year] for year in years] == [1087.5, 1090.7, 1112.5]
    assert [reform[year] for year in years] == [1045.4, 1045.4, 1055.8]


def test_reduced_count_leaves_out_years_without_an_increase():
    assert calculator(cola_2026()).reduced_count(2009, 2009) == 18


@pytest.mark.parametrize("policy", [REFUSE, FLOOR])
def test_a_cut_of_zero_reduces_no_increase(policy):
    made = calculator(cola_2026(), policy, cut=0.0)
    assert made.reduced_count(2009, 2009) == 0


# --- a spouse's or widow(er)'s amount that only one law pays ----------------


def married_or_widowed(own, other, status, make):
    """The components of person 1, born 1944, beside person 2.

    One increase, 10 percent for 2010, which a cut of 5 points halves.
    So in 2012 a worker eligible in 2009 has 1.10 times the first amount,
    or 1.05 times with the cut, and one eligible in 2011 has it unchanged.
    From 66 on nothing is taken off for age.
    """
    records = {1: own, 2: other}
    context = BenefitContext(
        cohort=SimpleNamespace(
            persons_by_id=pd.DataFrame({"birth_year": {1: 1944, 2: 1944}}),
            roster_ids={1, 2},
        ),
        params=invented_base_params(),
        baseline=SimpleNamespace(
            rate_for_determination_year=lambda year: 0.1 * (year == 2010)
        ),
        config=TrackAConfig(reference_year=2012, annual_reduction=0.05),
    )
    lookups = SimpleNamespace(
        final=pd.DataFrame({"person_id": {1: 1, 2: 2}}),
        alive=lambda person_id: True,
        death_year=lambda person_id: 2011,
    )
    made = make(context, REGISTERED_ROWS["R0"], lookups, Counter(), {})
    made.worker_record = lambda person_id, state: records[person_id]
    made.deceased_record = records.__getitem__
    state = {
        "marital_status": status,
        "spouse_person_id": 2,
        "late_spouse_person_id": 2,
        "widowhood_year": 2011,
    }
    components, _ = made.projected_person(1, state)
    return {
        name: tuple(round(amount, 6) for amount in amounts)
        for name, amounts in components.items()
    }


def labelled_calculator(*args):
    return labelled_run._PolicyCalculator(*args, policy=FLOOR)


def registered_calculator(*args):
    """The registered calculator, which years without an increase stop."""
    made = _Calculator(*args)
    made.reform = dataclasses.replace(made.reform, negative_rate_policy=FLOOR)
    return made


#: Own and other worker's record, and the amounts of 2012 by hand.
ONE_LAW_CASES = {
    "spouse_only_without_the_cut": (
        "married",
        pia_record(2011, 540.0),
        pia_record(2009, 1000.0),
        {"retired_worker": (540.0, 540.0), "spouse": (10.0, 0.0)},
    ),
    "spouse_only_with_the_cut": (
        "married",
        pia_record(2009, 500.0),
        pia_record(2011, 1080.0),
        {"retired_worker": (550.0, 525.0), "spouse": (0.0, 15.0)},
    ),
    "widow_only_without_the_cut": (
        "widowed",
        pia_record(2011, 1060.0),
        pia_record(2009, 1000.0),
        {"retired_worker": (1060.0, 1060.0), "aged_widow": (40.0, 0.0)},
    ),
    "widow_only_with_the_cut": (
        "widowed",
        pia_record(2009, 1000.0),
        pia_record(2011, 1080.0),
        {"retired_worker": (1100.0, 1050.0), "aged_widow": (0.0, 30.0)},
    ),
}


@pytest.mark.parametrize("case", ONE_LAW_CASES)
def test_an_amount_that_one_law_pays_is_kept(case):
    status, own, other, expected = ONE_LAW_CASES[case]
    assert (
        married_or_widowed(own, other, status, labelled_calculator) == expected
    )


@pytest.mark.parametrize("case", ONE_LAW_CASES)
def test_the_registered_calculator_drops_what_only_the_cut_pays(case):
    """The fault stays the default: finished runs were computed with it."""
    status, own, other, expected = ONE_LAW_CASES[case]
    kept = {name: pair for name, pair in expected.items() if pair[0] > 0}
    assert (
        married_or_widowed(own, other, status, registered_calculator) == kept
    )


def test_the_labelled_run_offers_no_other_rule_for_spouses():
    for call in (run_labelled, labelled_run._run_inputs):
        assert not any(
            "auxiliar" in name for name in inspect.signature(call).parameters
        )
    with pytest.raises(TypeError):
        labelled_run._PolicyCalculator(
            None,
            None,
            None,
            None,
            None,
            policy=FLOOR,
            auxiliaries=AuxiliaryRule.DROP_IF_ZERO_WITHOUT_THE_REFORM,
        )


def drawn_series(rng, rates, years):
    return SimpleNamespace(
        rate_for_determination_year=dict(
            zip(years, rates.tolist(), strict=True)
        ).__getitem__
    )


def test_drawn_paths_never_pay_less_for_a_cut_than_nothing():
    rng = np.random.default_rng(20261224)
    years = range(2009, 2031)
    zeros = 0
    for _ in range(500):
        rates = np.round(rng.uniform(0.0, 0.05, len(years)), 4)
        rates[rng.random(len(years)) < 1 / 3] = 0.0
        zeros += int((rates == 0).sum())
        cut = float(rng.uniform(0.0, 0.03))
        cola = drawn_series(rng, rates, years)
        reform = sb.COLAReform(
            annual_reduction=cut, negative_rate_policy=FLOOR
        )
        for item in increase_years(cola, reform, last=2030):
            assert 0.0 <= item.reformed <= item.baseline
            assert item.reformed + item.taken == pytest.approx(item.baseline)
        record = pia_record(amount=float(rng.uniform(300, 3000)))
        base, cut_path = calculator(cola, cut=cut)._worker_paths(record, 2009)
        for path in (base, cut_path):
            amounts = [path[year] for year in sorted(path)]
            assert amounts == sorted(amounts)
        assert all(cut_path[year] <= base[year] for year in base)
    assert zeros > 3000


def test_both_policies_agree_where_every_increase_exceeds_the_cut():
    rng = np.random.default_rng(20261224)
    years = range(2009, 2031)
    for _ in range(200):
        cola = drawn_series(
            rng, np.round(rng.uniform(0.011, 0.09, len(years)), 4), years
        )
        record = pia_record(amount=float(rng.uniform(300, 3000)))
        paths = [
            calculator(cola, policy)._worker_paths(record, 2009)
            for policy in (REFUSE, FLOOR)
        ]
        assert paths[0] == paths[1]


# --- deaths ----------------------------------------------------------------


def test_deaths_come_from_the_baseline_named():
    baseline = get_baseline(TR2026)
    years = range(2024, 2028)
    qx = baseline.qx(2026)
    assert (qx["male"][65], qx["female"][65]) == (0.015998, 0.009809)
    model = baseline.population_mortality(years)
    assert check_mortality(baseline, model, years) == dict.fromkeys(
        years, "tr2026_death_probs_alt2"
    )

    changed = {
        year: {sex: q.copy() for sex, q in model.qx_by_year[year].items()}
        for year in years
    }
    changed[2026]["male"][65] = 0.015999
    error = refused(
        lambda: check_mortality(
            baseline, dataclasses.replace(model, qx_by_year=changed), years
        ),
        "mortality_differs",
    )
    assert error.years == (2026,)


@pytest.mark.parametrize("sex", ["male", "female"])
@pytest.mark.parametrize("age", [0, 120])
def test_one_other_chance_of_either_sex_is_refused(sex, age):
    baseline = get_baseline(TR2026)
    model = baseline.population_mortality(range(2026, 2027))
    changed = {s: q.copy() for s, q in model.qx_by_year[2026].items()}
    changed[sex][age] /= 2
    other = dataclasses.replace(model, qx_by_year={2026: changed})
    error = refused(
        lambda: check_mortality(baseline, other, [2026]), "mortality_differs"
    )
    assert error.years == (2026,)


class OtherAgeFooting:
    """A baseline whose model has half the chances that ``qx`` gives."""

    def __init__(self, baseline):
        self.baseline = baseline
        self.name = baseline.name

    def qx(self, year):
        return self.baseline.qx(year)

    def value_sources(self, year):
        return self.baseline.value_sources(year)

    def population_mortality(self, years):
        halves = {
            year: {sex: q / 2 for sex, q in self.qx(year).items()}
            for year in years
        }
        return dataclasses.replace(
            self.baseline.population_mortality(years), qx_by_year=halves
        )


def test_deaths_are_compared_with_the_baselines_own_model():
    """``qx`` is the chance at an exact age, which isn't people's age."""
    baseline = OtherAgeFooting(get_baseline(TR2026))
    years = range(2024, 2028)
    model = baseline.population_mortality(years)
    for year in years[1:]:
        for sex, chances in model.qx_by_year[year].items():
            before = model.qx_by_year[year - 1][sex]
            assert not np.array_equal(chances, before)
    assert set(check_mortality(baseline, model, years)) == set(years)
    of_qx = dataclasses.replace(
        model, qx_by_year={year: baseline.qx(year) for year in years}
    )
    error = refused(
        lambda: check_mortality(baseline, of_qx, years), "mortality_differs"
    )
    assert error.years == tuple(years)


@pytest.mark.parametrize("name", BASELINE_NAMES)
def test_the_record_names_its_rules_under_every_baseline(name):
    legacy = name == LEGACY["name"]
    run = evaluated(**LEGACY, policy=FLOOR) if legacy else evaluated(name)
    assert run.record["rules"] == {
        "claiming": "old_whole_ages",
        "benefits": "reference_benefit_rows",
        "auxiliaries": "keep_if_paid_under_either_law",
    }
    assert run.record["no_increase"]["next_increase_from"] == "published_base"


def test_the_run_passes_its_claiming_rule(monkeypatch):
    project = labelled_run.project_track_a
    named = []

    def with_a_claiming_rule(
        inputs, config, *, draw_index, death_log, claiming=None
    ):
        named.append(claiming)
        if "claiming" in inspect.signature(project).parameters:
            return project(
                inputs,
                config,
                draw_index=draw_index,
                death_log=death_log,
                claiming=claiming,
            )
        return project(
            inputs, config, draw_index=draw_index, death_log=death_log
        )

    monkeypatch.setattr(labelled_run, "project_track_a", with_a_claiming_rule)
    run = run_built()
    assert named == ["old_whole_ages"]
    assert run.record == evaluated(TR2026).record


def test_a_run_refuses_another_baselines_deaths():
    baseline, config, inputs = built(TR2026)
    other = get_baseline("tr2008_intermediate").population_mortality(
        range(2011, 2031)
    )
    error = refused(
        lambda: labelled_run._run_inputs(
            baseline,
            dataclasses.replace(inputs, population_mortality=other),
            config,
            FLOOR,
        ),
        "mortality_differs",
    )
    assert error.years == tuple(range(2011, 2031))


# --- the record ------------------------------------------------------------


@pytest.mark.parametrize("name", [TR2026, CBO2026])
def test_labels_name_the_baseline_that_ran(name):
    baseline, config, _ = built(name)
    run = evaluated(name)
    record = run.record
    assert json.loads(json.dumps(record)) == record
    assert record["data_provenance"] == "invented"
    assert record["labels"] == [
        INVENTED_COHORT_LABEL,
        *TRACK_A_LABELS[1:],
        "not a registered comparison",
    ]
    assert record["baseline"] == {"name": name, "vintage": baseline.vintage}
    assert record["rate_path"] == name
    moved = {
        "tr2008_alternative": "intermediate",
        "tr2008_first_rate_year": 2008,
        "mortality_base_year": 2004,
    }
    assert record["config_not_used"] == moved
    whole = json.loads(json.dumps(config.as_dict()))
    assert {**record["config"], **moved} == whole
    assert not set(record["config"]) & set(moved)
    shown = {
        key: value
        for key, value in record.items()
        if key not in ("inputs", "config_not_used")
    }
    text = json.dumps(shown).lower()
    for spelling in ("tr2008", "tr 2008", "tr-2008", "tr_2008"):
        assert spelling not in text

    rule = record["no_increase"]
    assert (rule["policy"], rule["cut"]) == ("floor_at_zero", 0.01)
    status = {
        item["year"]: item["status"]
        for item in rule["increase_years"]["R0"]
        if item["year"] <= 2025
    }
    expected = dict.fromkeys(range(2009, 2026), "cut_in_full")
    expected.update(dict.fromkeys((2009, 2010, 2015), "no_increase"))
    expected[2016] = "cut_in_part"
    assert status == expected

    mortality = record["mortality"]
    assert mortality["class"] == "BaselineYearAwareMortality"
    assert mortality["year_axis"] is True
    model = baseline.population_mortality(range(2011, 2012))
    assert mortality["age_convention"] == model.provenance["age_convention"]
    assert set(mortality["sources"]) == {str(y) for y in range(2011, 2031)}
    if name == TR2026:
        assert mortality["sources"]["2023"] == "tr2026_death_probs_historical"
        assert mortality["sources"]["2024"] == "tr2026_death_probs_alt2"
    assert record["inputs"]["name"] == name


def test_everybody_is_counted_once():
    _, _, inputs = built(TR2026)
    run = evaluated(TR2026)
    counts = run.record["people"]["R0"]["0"]
    logged = sum(len(frame) for frame in run.death_logs[0][2011].values())
    assert counts["opening"] == len(inputs.cohort.initial_slice)
    assert counts["died"] == logged > 0
    assert counts["alive"] == counts["opening"] - logged
    assert counts["with_benefit"] == len(run.rows["R0"]) > 0
    assert (
        counts["without_benefit"] == counts["alive"] - counts["with_benefit"]
    )
    rows = run.rows["R0"]
    assert rows.columns.tolist() == [
        *("draw", "person_id", "family_unit_id", "weight", "birth_year"),
        *("beneficiary_base", "beneficiary_reform"),
        *("benefit_base", "benefit_reform", "benefit_components", "basis"),
        *("reduced_increases", "age_reference"),
    ]
    assert (rows["age_reference"] == 2030 - rows["birth_year"]).all()
    opening = rows[rows["basis"] == "opening_stock"]
    assert set(opening["reduced_increases"]) == {18}
    for row in rows.itertuples():
        for side in ("base", "reform"):
            assert sum(
                part[side] for part in row.benefit_components.values()
            ) == pytest.approx(getattr(row, f"benefit_{side}"))


def one_law_people(rows):
    return {
        row.person_id
        for row in rows.itertuples()
        for part in row.benefit_components.values()
        if (part["base"] > 0) != (part["reform"] > 0)
    }


def test_benefits_that_begin_only_with_the_cut_are_paid():
    """The outside review's three people under the entitlement clock."""
    run = evaluated(TR2026, rows=("R2",))
    rows = run.rows["R2"].set_index("person_id")
    amounts = {109602: 22113.6, 102102: 20041.2, 113001: 13280.4}
    for person_id, amount in amounts.items():
        assert rows.at[person_id, "benefit_reform"] == pytest.approx(amount)
    parts = rows["benefit_components"]
    # By hand: 1,842.80 for the widow(er), who has 1,687.40 of their own;
    # half of 2,766.00, less 1,381.40, for the spouse.
    widow = parts[109602]["aged_widow"]
    assert widow["base"] == 0
    assert widow["reform"] == pytest.approx(12 * (1842.8 - 1687.4))
    spouse = parts[113001]["spouse"]
    assert spouse["base"] == 0
    assert spouse["reform"] == pytest.approx(12 * 1.6)
    one_law = one_law_people(run.rows["R2"])
    assert set(amounts) <= one_law
    counts = run.record["people"]["R2"]["0"]
    assert counts["paid_by_one_law_only"] == len(one_law)


def test_nobody_is_paid_for_the_cut_alone():
    """So the people of the first pass are everybody that either law pays."""
    _, config, inputs = built(TR2026, rows=("R2",))
    run = evaluated(TR2026, rows=("R2",))
    result = labelled_run._project(inputs, config, draw_index=0, death_log={})[
        2011
    ]
    lookups = StateLookups(result, 2030)
    made = labelled_calculator(
        BenefitContext(
            cohort=inputs.cohorts_by_wave()[2011],
            params=inputs.params,
            baseline=inputs.baseline,
            config=config,
        ),
        REGISTERED_ROWS["R2"],
        lookups,
        Counter(),
        {},
    )
    others = set(lookups.final.index) - set(run.rows["R2"]["person_id"])
    assert len(others) > 10
    for person_id in others:
        parts, _ = made.projected_person(
            person_id, lookups.final.loc[person_id]
        )
        assert sum(reform for _, reform in parts.values()) == 0


def test_a_row_of_workers_counts_its_own_people():
    run = evaluated(TR2026, rows=("R0", "R5"))
    counts = run.record["people"]
    assert counts["R0"]["0"]["in_row"] == counts["R0"]["0"]["with_benefit"]
    paid = [set(parts) for parts in run.rows["R5"]["benefit_components"]]
    workers = [p for p in paid if p & {"retired_worker", "disabled_worker"}]
    assert counts["R5"]["0"]["with_benefit"] == len(paid)
    assert counts["R5"]["0"]["in_row"] == len(workers) < len(paid)


def test_a_cut_of_zero_reports_no_reduced_increase():
    rows = evaluated(TR2026, cut=0.0).rows["R0"]
    assert set(rows["reduced_increases"]) == {0}


def test_the_entry_point_gives_the_private_steps_result():
    run = run_labelled(
        TR2026,
        TrackAConfig(rows=("R0",), draw_indices=(0,)),
        no_increase="floor_at_zero",
        base_params=invented_base_params(),
    )
    same = evaluated(TR2026)
    assert run.record == same.record
    pd.testing.assert_frame_equal(run.rows["R0"], same.rows["R0"])


# --- refusals of the results -----------------------------------------------


def changed_opening(monkeypatch, change):
    original = labelled_run._PolicyCalculator.opening_person

    def opening_person(self, record, state):
        components, count = original(self, record, state)
        return {
            name: change(*amounts) for name, amounts in components.items()
        }, count

    monkeypatch.setattr(
        labelled_run._PolicyCalculator, "opening_person", opening_person
    )


def run_built():
    baseline, config, inputs = built(TR2026)
    return labelled_run._run_inputs(baseline, inputs, config, FLOOR)


def openers():
    rows = evaluated(TR2026).rows["R0"]
    found = rows.loc[rows["basis"] == "opening_stock", "person_id"]
    assert len(found) > 10
    return tuple(found)


def test_two_passes_have_to_agree_on_the_baseline(monkeypatch):
    first, *_ = openers()
    changed_opening(monkeypatch, lambda base, reform: (base + 0.1, reform))
    error = refused(run_built, "baseline_amount_differs")
    assert (error.row, error.person_ids) == ("R0", openers())
    assert str(first) in str(error)


def test_everybody_without_a_reformed_benefit_is_named(monkeypatch):
    # Before the change, which would also stop the run behind openers().
    everybody = openers()
    changed_opening(monkeypatch, lambda base, reform: (base, 0.0))
    error = refused(run_built, "no_reformed_benefit")
    assert (error.row, error.person_ids) == ("R0", everybody)


def changed_first_pass(monkeypatch, change):
    """Let ``change`` alter the first pass's list of rows in place."""
    original = labelled_run.reference_benefit_rows

    def changed(*args, **options):
        rows, counters = original(*args, **options)
        change(rows)
        return rows, counters

    monkeypatch.setattr(labelled_run, "reference_benefit_rows", changed)


def total(rows):
    rows[0]["benefit_base"] -= 120


def component(rows):
    next(iter(rows[0]["benefit_components"].values()))["base"] -= 120


def missing_component(rows):
    rows[0]["benefit_components"].clear()


@pytest.mark.parametrize("change", [total, component, missing_component])
def test_components_and_totals_both_have_to_agree(monkeypatch, change):
    first = int(evaluated(TR2026).rows["R0"]["person_id"].iloc[0])
    changed_first_pass(monkeypatch, change)
    error = refused(run_built, "baseline_amount_differs")
    assert error.person_ids == (first,)


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
@pytest.mark.parametrize("side", [0, 1])
def test_a_second_pass_amount_that_is_no_number_is_refused(
    monkeypatch, bad, side
):
    everybody = openers()

    def change(*amounts):
        return tuple(
            bad if at == side else amount for at, amount in enumerate(amounts)
        )

    changed_opening(monkeypatch, change)
    error = refused(run_built, "amount_not_finite")
    assert (error.row, error.person_ids) == ("R0", everybody)


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
@pytest.mark.parametrize("where", ["total", "component"])
def test_a_first_pass_amount_that_is_no_number_is_refused(
    monkeypatch, bad, where
):
    first = int(evaluated(TR2026).rows["R0"]["person_id"].iloc[0])

    def change(rows):
        if where == "total":
            rows[0]["benefit_base"] = bad
        else:
            next(iter(rows[0]["benefit_components"].values()))["base"] = bad

    changed_first_pass(monkeypatch, change)
    error = refused(run_built, "amount_not_finite")
    assert error.person_ids == (first,)


def people_refused(call):
    """The refusal gives counts, and nobody's number."""
    error = refused(call, "people_do_not_add_up")
    assert error.row == "R0"
    assert error.person_ids == ()
    _, _, inputs = built(TR2026)
    numbers = {str(i) for i in inputs.cohort.initial_slice["person_id"]}
    assert not numbers & set(re.findall(r"\d+", str(error)))
    return str(error)


def changed_deaths(monkeypatch, change):
    """Let ``change`` replace the death log's frames of the first wave."""
    project = labelled_run.project_track_a

    @wraps(project)
    def changing(*args, death_log, **options):
        results = project(*args, death_log=death_log, **options)
        change(death_log[2011])
        return results

    monkeypatch.setattr(labelled_run, "project_track_a", changing)


def years_with_deaths(log):
    return [year for year, frame in log.items() if len(frame)]


def lose(log):
    year = years_with_deaths(log)[0]
    log[year] = log[year].iloc[1:]


def swap_for_a_survivor(log):
    year = years_with_deaths(log)[0]
    log[year] = log[year].copy()
    log[year].iloc[0, log[year].columns.get_loc("person_id")] = 109602


def swap_for_a_stranger(log):
    year = years_with_deaths(log)[0]
    log[year] = log[year].copy()
    log[year].iloc[0, log[year].columns.get_loc("person_id")] = 987654


def die_twice(log):
    first, second = years_with_deaths(log)[:2]
    log[second] = log[second].copy()
    column = log[second].columns.get_loc("person_id")
    log[second].iloc[0, column] = log[first].iloc[0, column]


@pytest.mark.parametrize(
    "change", [lose, swap_for_a_survivor, swap_for_a_stranger, die_twice]
)
def test_everybody_at_the_start_died_or_lives_once(monkeypatch, change):
    _, _, inputs = built(TR2026)
    changed_deaths(monkeypatch, change)
    text = people_refused(run_built)
    assert f"{len(inputs.cohort.initial_slice)} at the start" in text


def test_a_benefit_for_somebody_dead_is_refused(monkeypatch):
    run = evaluated(TR2026)
    dead = next(
        int(frame["person_id"].iloc[0])
        for frame in run.death_logs[0][2011].values()
        if len(frame)
    )
    changed_first_pass(
        monkeypatch, lambda rows: rows[0].update(person_id=dead)
    )
    assert "1 paid without being alive" in people_refused(run_built)


def test_a_person_paid_twice_is_refused(monkeypatch):
    changed_first_pass(monkeypatch, lambda rows: rows.append(dict(rows[3])))
    assert "1 paid more than once" in people_refused(run_built)


@pytest.mark.parametrize(
    ("change", "fault"),
    [
        ({}, None),
        ({"opening": [1, 2, 3, 3]}, "1 at the start more than once"),
        ({"alive": [2, 3, 3]}, "1 alive more than once"),
        ({"died": [1, 1]}, "1 died more than once"),
        ({"paid": [2, 2]}, "1 paid more than once"),
        ({"died": [1, 2]}, "1 both dead and alive"),
        ({"alive": [2]}, "1 at the start and neither dead nor alive"),
        ({"opening": [1, 2]}, "1 dead or alive and not at the start"),
        ({"paid": [1, 2]}, "1 paid without being alive"),
    ],
)
def test_each_break_in_the_identities_stops_the_run(change, fault):
    """Four people lists with one fault each, so no check hides another."""
    lists = {"opening": [1, 2, 3], "died": [1], "alive": [2, 3], "paid": [2]}
    lists |= change

    def check():
        return labelled_run._check_people(
            [{"person_id": person_id} for person_id in lists["paid"]],
            row_id="R0",
            opening_ids=lists["opening"],
            alive_ids=lists["alive"],
            death_log={
                2012 + n: pd.DataFrame({"person_id": [person_id]})
                for n, person_id in enumerate(lists["died"])
            },
        )

    if fault is None:
        assert check()["without_benefit"] == 1
    else:
        error = refused(check, "people_do_not_add_up")
        assert str(error).endswith(f"; {fault}")


# --- the 2008 baseline stays as it is --------------------------------------

LEGACY = {
    "name": "tr2008_intermediate",
    "rows": ("R0", "R1", "R2", "R6"),
    "draws": (0, 1),
}


@cache
def registered_run():
    _, config, inputs = built(**LEGACY)
    return run_track_a(inputs, config=config)


#: Rows of the registered calculator, to the cent, as 367a0efc gave them:
#: people, and the start of the hash of their amounts and the counters.
REGISTERED_AMOUNTS = {
    ("R0", 0): (113, "ae1f6913c08b9872"),
    ("R1", 0): (113, "2b971d867e53fa8e"),
    ("R2", 0): (113, "b1eda035e2ee04d1"),
    ("R6", 0): (110, "7d7daecd3d27a006"),
    ("R0", 1): (100, "b28660f1b82241d5"),
    ("R1", 1): (100, "f9998948e3b3bbc1"),
    ("R2", 1): (100, "6729a08d9b281ab8"),
    ("R6", 1): (97, "ba22c2c4f00bd280"),
}


def test_the_registered_calculator_computes_what_it_did():
    _, config, inputs = built(**LEGACY)
    found = {}
    for draw in config.draw_indices:
        results = labelled_run._project(
            inputs, config, draw_index=draw, death_log={}
        )
        for wave, result in results.items():
            context = BenefitContext(
                cohort=inputs.cohorts_by_wave()[wave],
                params=inputs.params,
                baseline=inputs.baseline,
                config=config,
            )
            for row_id in config.rows_for_wave(wave):
                rows, counters = reference_benefit_rows(
                    result,
                    draw=draw,
                    row=REGISTERED_ROWS[row_id],
                    context=context,
                )
                amounts = [
                    [
                        row["person_id"],
                        row["basis"],
                        row["reduced_increases"],
                        {
                            name: [
                                round(part["base"], 2),
                                round(part["reform"], 2),
                            ]
                            for name, part in row["benefit_components"].items()
                        },
                    ]
                    for row in rows
                ]
                text = json.dumps([amounts, counters], sort_keys=True)
                digest = hashlib.sha256(text.encode()).hexdigest()
                found[row_id, draw] = (len(rows), digest[:16])
    assert found == REGISTERED_AMOUNTS


def without_what_only_the_cut_pays(rows):
    """The registered calculator's rows: it drops those components."""
    out = rows.copy()
    out["benefit_components"] = [
        {name: part for name, part in parts.items() if part["base"] > 0}
        for parts in rows["benefit_components"]
    ]
    changed = [
        len(kept) < len(parts)
        for kept, parts in zip(
            out["benefit_components"], rows["benefit_components"], strict=True
        )
    ]
    out.loc[changed, "benefit_reform"] = [
        sum(part["reform"] for part in parts.values())
        for parts in out.loc[changed, "benefit_components"]
    ]
    return out, sum(changed)


@pytest.mark.parametrize("policy", [REFUSE, FLOOR])
def test_the_2008_baseline_gives_the_registered_tables(policy):
    _, config, _ = built(**LEGACY)
    run = evaluated(**LEGACY, policy=policy)
    expected = registered_run()["rows"]
    dropped = {}
    assert set(run.rows) == set(config.rows)
    for row_id in config.rows:
        row = REGISTERED_ROWS[row_id]
        population = row.population
        rows, dropped[row_id] = without_what_only_the_cut_pays(
            run.rows[row_id]
        )
        tabulation = tabulate_cola_age_profile(
            rows,
            data_provenance="invented",
            config=ColaAgeProfileConfig(
                reference_year=config.reference_year,
                components=row.components,
                benefit_period=row.tabulation_benefit_period,
                headline_statistic=row.headline_statistic,
                draw_indices=config.draw_indices,
                floor_seeds=config.floor_seeds,
            ),
            registration_pointer=None,
            labels=(INVENTED_COHORT_LABEL, *TRACK_A_LABELS[1:]),
            upstream_conventions={
                "row": row_id,
                "field_changed": row.field_changed,
                "first_reduced_determination_year": (
                    row.first_reduced_determination_year
                ),
                "exposure_clock": row.exposure_clock.value,
                "benefit_period": row.benefit_period.value,
                "benefit_scale": "annual_12_times_monthly",
                "rate_path": f"TR2008 {config.tr2008_alternative}",
                "behavior": "fixed_paths_shared_draws",
                "population_wave": population.anchor_wave,
                "population_weight": population.weight_variable,
                "population_start_year": population.start_year,
                "population_periods": population.periods(
                    config.reference_year
                ),
                "family_unit_id": population.family_unit_variable,
            },
            specification=a1_parameter_block(),
        )
        assert expected[row_id]["tabulation"] is not None
        assert json.dumps(tabulation, sort_keys=True) == json.dumps(
            expected[row_id]["tabulation"], sort_keys=True
        )
        assert (
            dict(run.counters[row_id]) == expected[row_id]["benefit_counters"]
        )
    # On these draws an excess begins with the cut under R2's clock only.
    assert dropped.pop("R2") > 0
    assert set(dropped.values()) == {0}
    # Both directions count: in draw 1 an excess of R0 ends with the cut.
    counted = {}
    for row_id, rows in run.rows.items():
        for draw, people in run.record["people"][row_id].items():
            counted[row_id, draw] = people["paid_by_one_law_only"]
            in_draw = rows[rows["draw"] == int(draw)]
            assert counted[row_id, draw] == len(one_law_people(in_draw))
    assert counted["R0", "1"] == 1
    assert run.record["config_not_used"] == {}
    assert run.record["config"] == json.loads(json.dumps(config.as_dict()))


# --- properties of whole runs ----------------------------------------------


@pytest.mark.parametrize("seed", [20261224, 20261225, 20261226])
def test_the_cut_changes_neither_deaths_nor_baseline_amounts(seed):
    runs = {
        cut: evaluated(TR2026, seed=seed, cut=cut) for cut in (0.0, 0.01, 0.02)
    }
    without = runs[0.0].rows["R0"]
    assert (without["benefit_base"] == without["benefit_reform"]).all()
    for cut in (0.01, 0.02):
        rows = runs[cut].rows["R0"]
        assert rows["person_id"].equals(without["person_id"])
        assert rows["benefit_base"].equals(without["benefit_base"])
        assert (rows["benefit_reform"] <= rows["benefit_base"]).all()
        logs, others = (runs[c].death_logs[0][2011] for c in (cut, 0.0))
        assert list(logs) == list(others)
        for year in logs:
            pd.testing.assert_frame_equal(logs[year], others[year])


def test_opening_benefits_fall_by_the_product_of_the_cut_increases():
    expected = Fraction(1)
    for year in range(2009, 2030):
        baseline = Fraction(PERCENT[year]) / 100
        reformed = max(baseline - Fraction(1, 100), Fraction(0))
        expected *= (1 + reformed) / (1 + baseline)
    assert float(expected) == pytest.approx(0.844449, abs=5e-7)
    rows = evaluated(TR2026).rows["R0"]
    kept = rows[rows["basis"] == "opening_stock"]
    assert len(kept) > 10
    ratio = kept["benefit_reform"] / kept["benefit_base"]
    assert np.abs(ratio - float(expected)).max() < 1e-12
