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
from functools import cache, partial, wraps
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
from populace_dynamics.cola_track_a import benefits as shared_benefits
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
from populace_dynamics.cola_track_a.opening import OpeningStockRecord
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
    error = refused(
        lambda: run_labelled(TR2026, TrackAConfig(), no_increase=rule),
        "no_increase_rule_missing",
    )
    assert "less than or equal to the cut" in str(error)


@pytest.mark.parametrize(
    ("rate", "stopped"), [(0.01, True), (0.0101, False), (0.0099, True)]
)
def test_refuse_stops_at_an_increase_up_to_the_cut(rate, stopped):
    """An increase of 1 percent leaves nothing after a cut of 1 point."""
    source = SimpleNamespace(rate_for_determination_year=lambda year: rate)
    config = TrackAConfig(rows=("R0",), reference_year=2011)

    def years(policy):
        return labelled_run._increase_years_by_row(source, config, policy)

    assert [item.year for item in years(FLOOR)["R0"]] == [2009, 2010, 2011]
    if stopped:
        error = refused(lambda: years(REFUSE), "increase_too_small")
        assert error.years == (2009, 2010, 2011)
    else:
        assert years(REFUSE) == years(FLOOR)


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


def two_small_passes():
    """Rows and a calculator for 101 and 102, who get 1,200 and 2,400."""
    amounts = {101: (100.0, 95.0), 102: (200.0, 190.0)}
    rows = [
        {
            "person_id": person_id,
            "basis": "projected",
            "benefit_base": 12 * base,
            "benefit_reform": 12 * base,
            "benefit_components": {
                "retired_worker": {"base": 12 * base, "reform": 12 * base}
            },
        }
        for person_id, (base, _) in amounts.items()
    ]
    made = SimpleNamespace(
        ctx=SimpleNamespace(cohort=SimpleNamespace(opening={})),
        lookups=SimpleNamespace(final=pd.DataFrame(index=list(amounts))),
        projected_person=lambda person_id, state: (
            {"retired_worker": amounts[person_id]},
            1,
        ),
    )
    return rows, made


LAWS = {"base": "without the cut", "reform": "with the cut"}


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
@pytest.mark.parametrize("part", ["total", "component"])
@pytest.mark.parametrize("law", LAWS)
@pytest.mark.parametrize("which", ["first", "second"])
def test_an_amount_that_is_no_number_is_refused_in_each_place(
    monkeypatch, which, law, part, bad
):
    """Eight places: two passes, two laws, the total and a component."""
    rows, made = two_small_passes()
    if which == "first" and part == "total":
        rows[0][f"benefit_{law}"] = bad
    elif which == "first":
        rows[0]["benefit_components"]["retired_worker"][law] = bad
    else:
        name = "_totals" if part == "total" else "_yearly"
        original = getattr(labelled_run, name)
        calls = []

        def changed(components):
            """The first person's amounts with ``bad`` under this law."""
            amounts = dict(original(components))
            calls.append(components)
            if len(calls) == 1:
                amounts[law] = (
                    bad if part == "total" else {"retired_worker": bad}
                )
            return amounts

        monkeypatch.setattr(labelled_run, name, changed)
        if part == "component":
            # The total stays a number, so that the component alone stops it.
            totals = {"base": 1200.0, "reform": 1140.0}
            monkeypatch.setattr(labelled_run, "_totals", lambda _: totals)
    error = refused(
        lambda: labelled_run._reformed_rows(rows, made, row_id="R0"),
        "amount_not_finite",
    )
    assert error.person_ids == (101,)
    assert f"{which} pass, {LAWS[law]}: 1 person;" in f"{error};"


def test_every_place_with_a_bad_amount_is_told_apart():
    rows, made = two_small_passes()
    rows[0]["benefit_reform"] = float("nan")
    rows[1]["benefit_reform"] = float("inf")
    part = rows[1]["benefit_components"]["retired_worker"]
    part["base"] = float("-inf")
    error = refused(
        lambda: labelled_run._reformed_rows(rows, made, row_id="R0"),
        "amount_not_finite",
    )
    assert error.person_ids == (101, 102)
    assert "first pass, with the cut: 2 people" in str(error)
    assert "first pass, without the cut: 1 person" in str(error)


def test_two_good_passes_give_the_reformed_amounts():
    rows, made = two_small_passes()
    out = labelled_run._reformed_rows(rows, made, row_id="R0")
    assert [row["benefit_base"] for row in out] == [1200, 2400]
    assert [row["benefit_reform"] for row in out] == [1140, 2280]
    parts = [row["benefit_components"]["retired_worker"] for row in out]
    assert [part["reform"] for part in parts] == [1140, 2280]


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


def checked(**change):
    """Four people lists: 1 dies in 2011, and 2 and 3 live on."""
    lists = {
        "opening": [1, 2, 3],
        "years": {2010: [1, 2, 3], 2011: [2, 3], 2012: [2, 3]},
        "died": {2011: [1], 2012: []},
        "paid": [2],
    }
    lists |= change
    return labelled_run._check_people(
        [{"person_id": person_id} for person_id in lists["paid"]],
        row_id="R0",
        opening_ids=lists["opening"],
        ids_by_year=lists["years"],
        death_log={
            year: pd.DataFrame({"person_id": ids})
            for year, ids in lists["died"].items()
        },
    )


def test_four_lists_that_agree_give_the_counts():
    assert checked() == {
        "opening": 3,
        "died": 1,
        "alive": 2,
        "with_benefit": 1,
        "without_benefit": 1,
    }
    # The years can come in any order.
    years = {2012: [2, 3], 2010: [1, 2, 3], 2011: [2, 3]}
    assert checked(years=years) == checked()


@pytest.mark.parametrize(
    ("change", "fault", "years"),
    [
        ({"opening": [1, 2, 3, 3]}, "1 at the start more than once", ()),
        (
            {"years": {2010: [1, 2, 3], 2011: [2, 3, 3], 2012: [2, 3]}},
            "1 alive more than once",
            (),
        ),
        ({"died": {2011: [1, 1]}}, "1 died more than once", ()),
        ({"paid": [2, 2]}, "1 paid more than once", ()),
        # Person 4 is lost before the first year, which has the other three.
        (
            {"opening": [1, 2, 3, 4]},
            "1 at the start and not in the first year",
            (),
        ),
        ({"opening": [1, 2]}, "1 in the first year and not at the start", ()),
        (
            {"years": {2010: [1, 2, 3], 2011: [2, 3], 2012: [2, 3, 4]}},
            "1 new in a later year",
            (2012,),
        ),
        ({"died": {2011: []}}, "1 gone without a death in that year", (2011,)),
        ({"died": {}}, "1 gone without a death in that year", (2011,)),
        (
            {"died": {2011: [1], 2012: [3]}},
            "1 dead without going in that year",
            (2012,),
        ),
        # A stranger's death, also in a year that nobody projected.
        (
            {"died": {2011: [1, 9]}},
            "1 dead without going in that year",
            (2011,),
        ),
        (
            {"died": {2011: [1], 2013: [2]}},
            "1 dead without going in that year",
            (2013,),
        ),
        ({"paid": [1, 2]}, "1 paid without being alive", ()),
    ],
)
def test_each_break_in_the_identities_stops_the_run(change, fault, years):
    """One fault in each case, so no check hides another."""
    error = refused(lambda: checked(**change), "people_do_not_add_up")
    assert str(error).split("; ")[1] == fault
    assert error.years == years


def test_each_death_is_in_the_year_in_which_the_person_goes():
    """3 goes in 2011 and 1 in 2012, and not the other way round."""
    years = {2010: [1, 2, 3], 2011: [1, 2], 2012: [2]}
    assert checked(years=years, died={2011: [3], 2012: [1]})["died"] == 2
    error = refused(
        lambda: checked(years=years, died={2011: [1], 2012: [3]}),
        "people_do_not_add_up",
    )
    assert "2 gone without a death in that year" in str(error)
    assert "2 dead without going in that year" in str(error)
    assert error.years == (2011, 2012)


#: What isn't a person's number: ``int`` would cut 101.7 to 101 and read
#: ``True`` as 1.
NO_NUMBERS = [101.7, float("nan"), float("inf"), None, pd.NA, True, "101"]


@pytest.mark.parametrize("bad", NO_NUMBERS, ids=repr)
@pytest.mark.parametrize("where", ["opening", "years", "died", "paid"])
def test_only_whole_numbers_name_people(where, bad):
    lists = {
        "opening": [101, 102, bad],
        "years": {2010: [101, 102, bad], 2011: [102]},
        "died": {2011: pd.Series([101, bad], dtype=object)},
        "paid": [102, bad],
    }
    good = {
        "opening": [101, 102],
        "years": {2010: [101, 102], 2011: [102]},
        "died": {2011: [101]},
        "paid": [102],
    }
    assert checked(**good)["alive"] == 1
    error = refused(
        lambda: checked(**good | {where: lists[where]}),
        "person_number_unusable",
    )
    assert "1 of" in str(error)
    assert error.person_ids == ()


def test_the_review_s_stranger_in_the_death_log_is_refused():
    """101 and 102 at the start, 102 alive, and 101.7 dead."""
    error = refused(
        lambda: checked(
            opening=[101, 102],
            years={2010: [101, 102], 2011: [102]},
            died={2011: [101.7]},
            paid=[102],
        ),
        "person_number_unusable",
    )
    assert "deaths of 2011" in str(error)


def test_whole_numbers_of_every_kind_name_people():
    counts = checked(
        opening=np.array([1, 2, 3], dtype=np.int32),
        years={
            2010: pd.Series([1, 2, 3], dtype="Int64"),
            2011: pd.Series([2.0, 3.0]),
        },
        died={2011: np.array([1], dtype=np.int64)},
        paid=[2],
    )
    assert counts["alive"] == 2


# --- a whole run of three people --------------------------------------------


class TinyRun:
    """A run of three retired workers from 2010 to 2012, without a projection.

    104 dies in 2011 and 101 in 2012. A test can change what the projection
    gives back (``slices`` and ``log``) and what it starts from (``persons``,
    ``opening``, ``records`` and ``careers``).
    """

    config = TrackAConfig(rows=("R0",), draw_indices=(0,), reference_year=2012)
    ids = {2010: [101, 102, 104], 2011: [101, 102], 2012: [102]}
    deaths = {2011: [104], 2012: [101]}

    def __init__(self):
        self.persons = pd.DataFrame(
            {
                "person_id": [101, 102, 104],
                "family_unit_id": [7, 7, 8],
                "birth_year": 1944,
                "ss_receipt_opening": True,
            }
        )
        self.opening = self.slice(2010)
        self.careers = {}
        self.records = {
            person_id: OpeningStockRecord(
                person_id=person_id,
                status="retired_worker",
                component="retired_worker",
                observed_annual_amount=12000.0,
                clock_year=2006,
                clock_rule="INVENTED",
                entitlement_year=2006,
                entitlement_clamped=False,
            )
            for person_id in (101, 102, 104)
        }
        self.slices = [self.slice(year) for year in self.ids]
        self.log = {
            year: pd.DataFrame({"person_id": ids})
            for year, ids in self.deaths.items()
        }

    def slice(self, year):
        frame = pd.DataFrame({"person_id": self.ids[year]})
        return frame.assign(
            year=year, birth_year=1944, weight=1.5, spouse_person_id=None
        )

    def run(self, monkeypatch):
        baseline = get_baseline(TR2026)
        cohort = SimpleNamespace(
            persons=self.persons,
            persons_by_id=self.persons.set_index("person_id", drop=False),
            initial_slice=self.opening,
            opening=self.records,
            careers=self.careers,
            start_year=2010,
        )
        model = SimpleNamespace(provenance={"age_convention": "INVENTED"})
        inputs = SimpleNamespace(
            baseline=cola_2026(),
            params=None,
            population_mortality=model,
            provenance={"baseline": "INVENTED"},
            cohorts_by_wave=lambda: {2011: cohort},
        )

        def project(inputs, config, *, draw_index, death_log):
            death_log[2011] = self.log
            panel = pd.concat(self.slices, ignore_index=True)
            slices = tuple(self.slices)
            return {2011: SimpleNamespace(slices=slices, panel=panel)}

        monkeypatch.setattr(labelled_run, "_project", project)
        monkeypatch.setattr(
            labelled_run, "check_mortality", lambda *_: {2012: "INVENTED"}
        )
        return labelled_run._run_inputs(baseline, inputs, self.config, FLOOR)


def test_three_people_run_through(monkeypatch):
    run = TinyRun().run(monkeypatch)
    (row,) = run.rows["R0"].to_dict("records")
    # No increase in 2009 or 2010, and 3.6 percent, less the cut, in 2011.
    assert row["person_id"] == 102
    assert row["benefit_base"] == pytest.approx(12 * 1036)
    assert row["benefit_reform"] == pytest.approx(12 * 1026)
    counts = run.record["people"]["R0"]["0"]
    assert (counts["opening"], counts["died"], counts["alive"]) == (3, 2, 1)


def test_the_first_year_is_compared_with_the_cohort_s_own_start(monkeypatch):
    """105 is at the start and in no simulated year, nor among the dead."""
    tiny = TinyRun()
    lost = tiny.opening.iloc[[0]].assign(person_id=105)
    tiny.opening = pd.concat([tiny.opening, lost], ignore_index=True)
    error = refused(lambda: tiny.run(monkeypatch), "people_do_not_add_up")
    assert "4 at the start" in str(error)
    assert "1 at the start and not in the first year" in str(error)
    assert error.row == "R0"


def test_a_run_compares_the_deaths_year_by_year(monkeypatch):
    tiny = TinyRun()
    tiny.log = {2011: tiny.log[2012], 2012: tiny.log[2011]}
    error = refused(lambda: tiny.run(monkeypatch), "people_do_not_add_up")
    assert error.years == (2011, 2012)


def test_a_year_with_nobody_left_is_the_next_year(monkeypatch):
    """The empty table of 2012 can't say its year, and two died in it."""
    tiny = TinyRun()
    tiny.slices[2] = tiny.slices[2].iloc[:0]
    tiny.log[2012] = pd.DataFrame({"person_id": [102, 101]})
    run = tiny.run(monkeypatch)
    counts = run.record["people"]["R0"]["0"]
    assert (counts["opening"], counts["died"], counts["alive"]) == (3, 3, 0)
    assert run.rows["R0"].empty


def test_a_year_without_a_table_isn_t_passed_over(monkeypatch):
    """The slice of 2011 is missing, and with it the year 104 went."""
    tiny = TinyRun()
    del tiny.slices[1]
    error = refused(lambda: tiny.run(monkeypatch), "people_do_not_add_up")
    assert "dead without going in that year" in str(error)


def put(frame, column, value):
    """The table with ``value`` in the first row of ``column``."""
    frame = frame.astype({column: object})
    frame.iloc[0, frame.columns.get_loc(column)] = value
    return frame


@pytest.mark.parametrize(
    ("table", "column", "value", "text"),
    [
        ("persons", "person_id", 101.7, "the people's table"),
        ("persons", "person_id", 102, "1 more than once"),
        ("persons", "family_unit_id", 7.5, "family_unit_id"),
        ("persons", "family_unit_id", None, "family_unit_id"),
        ("opening", "person_id", True, "the start"),
        ("opening", "person_id", 102, "1 more than once"),
        ("year", "person_id", 101.7, "the year 2011"),
        ("year", "person_id", 102, "1 more than once"),
        ("year", "spouse_person_id", 102.7, "spouse_person_id"),
        ("deaths", "person_id", 101.7, "the deaths of 2011"),
        ("deaths", "person_id", None, "the deaths of 2011"),
    ],
)
def test_every_table_with_people_is_checked_at_the_entry(
    monkeypatch, table, column, value, text
):
    tiny = TinyRun()
    if table == "year":
        tiny.slices[1] = put(tiny.slices[1], column, value)
    elif table == "deaths":
        tiny.log[2011] = put(tiny.log[2011], column, value)
    else:
        setattr(tiny, table, put(getattr(tiny, table), column, value))
    error = refused(lambda: tiny.run(monkeypatch), "person_number_unusable")
    assert text in str(error)


@pytest.mark.parametrize("bad", [101.7, True, None, "101"], ids=repr)
@pytest.mark.parametrize(
    ("table", "text"),
    [("careers", "the careers"), ("records", "the benefits at the start")],
)
def test_the_keys_of_careers_and_first_benefits_are_checked(
    monkeypatch, table, text, bad
):
    """Under 101.7 nobody finds 101's pay, which would count as none."""
    tiny = TinyRun()
    tiny.careers = {101: {1990: 20000.0}}
    entries = dict(getattr(tiny, table))
    entries[bad] = entries.pop(101)
    setattr(tiny, table, entries)
    error = refused(lambda: tiny.run(monkeypatch), "person_number_unusable")
    assert f"{text}: 1 of {len(entries)}" in str(error)


@pytest.mark.parametrize("table", ["persons", "opening", "year", "deaths"])
def test_a_table_without_person_ids_is_refused(monkeypatch, table):
    tiny = TinyRun()
    if table == "year":
        tiny.slices[1] = tiny.slices[1].rename(columns={"person_id": "id"})
    elif table == "deaths":
        tiny.log[2011] = pd.DataFrame({"id": [104]})
    else:
        frame = getattr(tiny, table).rename(columns={"person_id": "id"})
        if table == "persons":
            # The lookup by number needs the column, the check comes first.
            frame["person_id"] = None
        setattr(tiny, table, frame)
    refused(lambda: tiny.run(monkeypatch), "person_number_unusable")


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


def exact(value):
    """The same value with every float written out to its last digit."""
    if isinstance(value, float):
        return value.hex()
    if isinstance(value, dict):
        return {key: exact(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [exact(item) for item in value]
    return value


def fingerprint(rows, counters):
    """The SHA-256 of whole rows and counters, with nothing rounded."""
    text = json.dumps(exact([rows, counters]), sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


#: ``cola_track_a/benefits.py`` as it stood before it got ``AuxiliaryRule``
#: (the file with SHA-256 fd346c15) gave these numbers, once, on macOS with
#: Python 3.14: people, and the fingerprint of its rows and counters.  The
#: wage index comes from a power, whose last digit can differ on another
#: system.  Nothing here needs a margin for it: the average pay is cut to
#: whole dollars and the benefit to dimes, and moving every wage index and
#: every year of pay by one last digit changed none of the eight.
REGISTERED_ROWS_EXACTLY = {
    ("R0", 0): (
        113,
        "c25b8989575194f2a40b37c98ca24d2742ddf7c0a3b4710c8d1607ed143d36f4",
    ),
    ("R0", 1): (
        100,
        "565d1fcdb5e0d4ef669d83a225a8d6c8489a273ff7cf0aecc3db203bbd394d55",
    ),
    ("R1", 0): (
        113,
        "226e37b25ac4b97fd3a08f5f4be6fa1da5a03b1afd175b8fdb04c1a65c7dc211",
    ),
    ("R1", 1): (
        100,
        "704058faef375cba3a36ea5bea4b89dbb06c92490d3eeb70eb1d66347f0a6ec4",
    ),
    ("R2", 0): (
        113,
        "9d6ffec2237b4721a87bd1d85ddd80f9f9d6758e5e4d3b70bd337405c8e6a0f2",
    ),
    ("R2", 1): (
        100,
        "a3849c01306e946a29e5d9ebae95b6791288f809592e0cb2ffe148a29485d86a",
    ),
    ("R6", 0): (
        110,
        "b35bf27a084a8e1c00dc7dcafd01a7e7f75d6bcbeff38ca1c2b1c3470acc722c",
    ),
    ("R6", 1): (
        97,
        "da1e5adb054e1b3d04fe6fb4145d4812fb2ab9ecff254be19e4636d2b404756d",
    ),
}


@cache
def projected_in_2008(rows, draw):
    """One population's draw under the 2008 baseline, and its context."""
    _, config, inputs = built(LEGACY["name"], rows, LEGACY["draws"])
    ((wave, result),) = labelled_run._project(
        inputs, config, draw_index=draw, death_log={}
    ).items()
    return result, BenefitContext(
        cohort=inputs.cohorts_by_wave()[wave],
        params=inputs.params,
        baseline=inputs.baseline,
        config=config,
    )


@pytest.mark.parametrize(("row_id", "draw"), REGISTERED_ROWS_EXACTLY)
def test_the_registered_calculator_computes_what_it_did(row_id, draw):
    """All eight row and draw pairs of the finished runs, to the last digit."""
    population = ("R6",) if row_id == "R6" else ("R0", "R1", "R2")
    result, context = projected_in_2008(population, draw)
    rows, counters = reference_benefit_rows(
        result, draw=draw, row=REGISTERED_ROWS[row_id], context=context
    )
    found = len(rows), fingerprint(rows, counters)
    assert found == REGISTERED_ROWS_EXACTLY[row_id, draw]


OLDER_STATUS = {
    "retired_worker": ("retired_worker", "retired_worker"),
    "disabled_worker": ("disabled_worker", "disabled_worker"),
    "survivor": ("survivor", "aged_widow"),
    None: ("none", None),
}


def older_people(row_id, draw):
    """Sixty made-up people in 2030, or dead by then, without a projection.

    Thirty couples: both alive, or one of them dead since 2012 or later. The
    first of each couple can have a benefit already at the start.
    """
    rng = np.random.default_rng([2008, draw])
    start = REGISTERED_ROWS[row_id].population.start_year
    persons, states, careers, opening = [], [], {}, {}
    for couple in range(30):
        widowed = couple % 3 == 0
        went = int(rng.integers(2012, 2030))
        pay = int(rng.integers(8_000, 40_000))
        for second in (False, True):
            person_id = 2 * couple + 1 + second
            other_id = person_id + (-1 if second else 1)
            had = None if second else list(OLDER_STATUS)[min(couple % 6, 3)]
            low, high = (1936, 1945) if had else (1946, 1952)
            if second:
                low, high = 1953, 1967
            birth = int(rng.integers(low, high))
            awarded = not had and couple % 7 == second
            if awarded:
                # Disabled in 2030, or retired by then and disabled before.
                birth = 1965 if couple < 15 else 1955
            status, component = OLDER_STATUS[had]
            # The first retires first, on a tenth to half of the other's pay.
            # So a cut from the claim on can bring a spouse's amount.
            share = 100 if second else int(rng.integers(10, 50))
            careers[person_id] = {
                year: float((pay + 700 * (year - 1950)) * share // 100)
                for year in range(birth + 22, 2011)
            }
            claimed = birth + int(rng.integers(62, 70))
            persons.append(
                {
                    "person_id": person_id,
                    "family_unit_id": 500 + couple,
                    "birth_year": birth,
                    "opening_status": status,
                    "ss_receipt_opening": bool(had),
                }
            )
            if had:
                clock = min(birth + 62, start - 1 - couple % 5)
                monthly = int(rng.integers(300_000, 2_500_000)) / 1000
                opening[person_id] = OpeningStockRecord(
                    person_id=person_id,
                    status=status,
                    component=component,
                    observed_annual_amount=12 * monthly,
                    clock_year=clock,
                    clock_rule="INVENTED",
                    entitlement_year=min(clock + couple % 3, start),
                    entitlement_clamped=couple % 6 == 0,
                )
            disabled = had == "disabled_worker"
            recovers = disabled and couple % 4 == 1
            dead = widowed and second
            states.append(
                {
                    "person_id": person_id,
                    "year": went - 1 if dead else 2030,
                    "weight": int(rng.integers(1_000, 9_000)) / 7,
                    "birth_year": birth,
                    "marital_status": "widowed" if widowed else "married",
                    "spouse_person_id": None if widowed else other_id,
                    "late_spouse_person_id": other_id if widowed else None,
                    "widowhood_year": went if widowed else None,
                    "di_entitled": awarded and birth == 1965,
                    "di_award_year": 2011 if awarded else None,
                    "di_conversion_year": (
                        birth + 66
                        if (awarded and birth == 1955)
                        or (disabled and not recovers)
                        else None
                    ),
                    "di_recovery_year": start + 2 if recovers else None,
                    "claimed": claimed <= (went - 1 if dead else 2030),
                    "claim_year": claimed,
                }
            )
    persons, states = pd.DataFrame(persons), pd.DataFrame(states)
    final = states[states["year"] == 2030].reset_index(drop=True)
    return SimpleNamespace(slices=(final,), panel=states), SimpleNamespace(
        persons_by_id=persons.set_index("person_id", drop=False),
        careers=careers,
        opening=opening,
        start_year=start,
        roster_ids=frozenset(persons["person_id"]),
    )


def older_rows(module, row_id, draw):
    """Rows and counters of the older people under a benefit module."""
    baseline = get_baseline(LEGACY["name"])
    result, cohort = older_people(row_id, draw)
    context = module.BenefitContext(
        cohort=cohort,
        params=baseline.ssa_parameters(invented_base_params()),
        baseline=baseline.cola_rates(2008, 2030),
        config=TrackAConfig(rows=(row_id,), draw_indices=(draw,)),
    )
    return module.reference_benefit_rows(
        result, draw=draw, row=REGISTERED_ROWS[row_id], context=context
    )


#: The same earlier module's fingerprints for the sixty people above.
OLDER_ROWS_EXACTLY = {
    ("R0", 0): (
        47,
        "9317effdbc031d666bfb01edcbc0375ba12d94355f772629d3de633e7447b0c9",
    ),
    ("R0", 1): (
        49,
        "db499015006c3c5718ec71a212246fde6f419ab468d8896b6b9f2f26f4ebc458",
    ),
    ("R1", 0): (
        47,
        "70a9f701abcf2d42d7e28613babdf1b7a7ceee734a8f678b3d341f6f268a314c",
    ),
    ("R1", 1): (
        49,
        "aae6e2c35fb2bf45dc2087846c65688dfc3085fa71be07f43bd39a7c87100bfd",
    ),
    ("R2", 0): (
        47,
        "d734157decaf716ebba275a1c32f07e49edd7f2c0256884888bbac1ba5e7a3e3",
    ),
    ("R2", 1): (
        49,
        "7834e5412646fe9ec9e64bad0c2628b7300a66e1bd29d33d2cfecc5d500d316e",
    ),
    ("R6", 0): (
        47,
        "09c2e3396c9a8e0cdb4bca1fbd978474f440430fa56ee4622d3e7bcd2ca1f00e",
    ),
    ("R6", 1): (
        49,
        "1575e9a151a1cc008e0088d42eb98071f14df00f6c1b5275240bb915816ce8bc",
    ),
}


@pytest.mark.parametrize(("row_id", "draw"), REGISTERED_ROWS_EXACTLY)
def test_sixty_people_keep_every_digit_of_the_earlier_module(row_id, draw):
    """The same eight pairs without a projection, so within seconds."""
    rows, counters = older_rows(shared_benefits, row_id, draw)
    paid = Counter(name for row in rows for name in row["benefit_components"])
    assert set(paid) == {
        *("retired_worker", "disabled_worker"),
        *("spouse", "aged_widow"),
    }
    assert {row["basis"] for row in rows} == {"opening_stock", "projected"}
    found = len(rows), fingerprint(rows, counters)
    assert found == OLDER_ROWS_EXACTLY[row_id, draw]


def test_the_sixty_people_would_show_another_rule_for_spouses(monkeypatch):
    """One of them has an amount that begins with the cut under R2."""
    rows, _ = older_rows(shared_benefits, "R2", 1)
    keeping = partial(
        shared_benefits._Calculator,
        auxiliaries=AuxiliaryRule.KEEP_IF_PAID_UNDER_EITHER_LAW,
    )
    monkeypatch.setattr(shared_benefits, "_Calculator", keeping)
    kept, _ = older_rows(shared_benefits, "R2", 1)
    assert sum(a != b for a, b in zip(rows, kept, strict=True)) == 1


@pytest.mark.parametrize("change", ["a_tenth_of_a_cent", "the_last_digit"])
def test_the_fingerprint_sees_the_smallest_change(change):
    """100.001 dollars are not 100.002, though both are 100 to the cent."""
    before = [{"person_id": 1, "benefit_components": {"spouse": 100.001}}]
    other = {
        "a_tenth_of_a_cent": 100.002,
        "the_last_digit": float(np.nextafter(100.001, 101)),
    }[change]
    after = [{"person_id": 1, "benefit_components": {"spouse": other}}]
    assert round(other, 2) == round(100.001, 2)
    assert fingerprint(before, {}) == fingerprint(before, {})
    assert fingerprint(before, {}) != fingerprint(after, {})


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
