"""Each law's own spouse's and widow(er)'s amounts are paid (issue 782).

``cola_track_a.benefits`` works both laws out in one pass and drops an
amount that is zero without the reform.  ``fra68_track.benefits`` copied
its two conditions, but works out one law in each pass: both entries of a
pair are the same law's amount, so an amount that only the later
retirement age pays stays.  These tests hold that, on INVENTED people only.
"""

from __future__ import annotations

from collections import Counter
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import scenario_benefits as sb
from populace_dynamics.cola_track_a import runner as track_runner
from populace_dynamics.cola_track_a.adapters import claiming_schedule
from populace_dynamics.cola_track_a.benefits import (
    BenefitContext,
    StateLookups,
)
from populace_dynamics.cola_track_a.config import REGISTERED_ROWS
from populace_dynamics.engine.di_entitlement import (
    fra_attainment_year,
    fra_schedule_from_parameters,
)
from populace_dynamics.fra68_track import FRA68Config
from populace_dynamics.fra68_track import runner as fra68_runner
from populace_dynamics.fra68_track.benefits import (
    PersonScenario,
    Scenario,
    ScenarioCalculator,
    scenario_benefits,
    union_benefit_rows,
)
from populace_dynamics.fra68_track.reform import SCHEDULES, reform_parameters
from tests.fra68_track.test_runner import (
    _inputs,
    _people,
    _scenario,
    _union,
    statutory_params,
)

PARAMS = statutory_params()
REFORM = reform_parameters(PARAMS, SCHEDULES["P3"])
LAWS = {
    name: Scenario(name=name, params=params, baseline_params=PARAMS)
    for name, params in (("baseline", PARAMS), ("reform", REFORM))
}


class Worker(NamedTuple):
    """An INVENTED worker with a basic amount and one kind of own benefit."""

    basic: float
    claim: int | None = None
    award: int | None = None
    birth: int = 1960


def state(worker, year, **marriage):
    """What the projection holds about a worker at the end of ``year``.

    It turns a disability benefit into a retirement benefit in the year of
    the present retirement age, which is 67 for these people.
    """
    age_67 = worker.birth + 67
    converted = age_67 if worker.award and age_67 <= year else None
    return {
        "year": year,
        "birth_year": worker.birth,
        "weight": 1.0,
        "claimed": bool(worker.claim or converted),
        "claim_year": worker.claim or converted or pd.NA,
        "di_entitled": bool(worker.award and not converted),
        "di_award_year": worker.award or pd.NA,
        "di_conversion_year": converted or pd.NA,
        "di_recovery_year": pd.NA,
        "marital_status": "never_married",
        **marriage,
    }


def table(rows):
    return pd.DataFrame.from_dict(rows, orient="index")


def cohort(births):
    """A population in which nobody had a benefit at the start."""
    persons = {
        person_id: {
            "birth_year": birth,
            "opening_status": "none",
            "ss_receipt_opening": False,
            "family_unit_id": 1,
        }
        for person_id, birth in births.items()
    }
    return SimpleNamespace(
        persons_by_id=table(persons), roster_ids={*births}, opening={}
    )


def both_laws(own, other, *, widowed=None):
    """Both laws' benefits of 2030, and the row of person 1.

    Person 1 is married to person 2, or lost person 2 in ``widowed``.  The
    calculator makes the records from the states.  Only the basic amounts
    are given, and there are no cost-of-living increases.  Amounts are
    rounded down to a dime.
    """
    pair = {1: own, 2: other}
    if widowed is None:
        final = {
            1: state(own, 2030, marital_status="married", spouse_person_id=2),
            2: state(other, 2030),
        }
        last = final
    else:
        final = {
            1: state(
                own,
                2030,
                marital_status="widowed",
                late_spouse_person_id=2,
                widowhood_year=widowed,
            )
        }
        last = {**final, 2: state(other, widowed - 1)}
    basic = {
        (
            (person_id, "retirement", worker.birth + 62)
            if worker.award is None
            else (person_id, "di", worker.award)
        ): worker.basic
        for person_id, worker in pair.items()
    }
    lookups = SimpleNamespace(
        final=table(final),
        last=table(last),
        alive=lambda person_id: person_id in final,
        death_year=lambda person_id: widowed,
    )
    people = cohort({n: worker.birth for n, worker in pair.items()})
    laws = [
        scenario_benefits(
            None,
            context=BenefitContext(
                cohort=people,
                params=scenario.params,
                baseline=SimpleNamespace(
                    rate_for_determination_year=lambda year: 0.0
                ),
                config=FRA68Config().track_a_config(),
            ),
            track_row=REGISTERED_ROWS["R0"],
            scenario=scenario,
            lookups=lookups,
            pia_cache=dict(basic),
            assumed_birth_month=7,
        )[0]
        for scenario in LAWS.values()
    ]
    row = union(*laws, people, lookups.final)[0][0]
    return *(monthly(law[1]) for law in laws), row


def monthly(person):
    return {name: round(part, 6) for name, part in person.components.items()}


def yearly(row):
    """A row's components as (present age, later age), in dollars a year."""
    return {
        name: (round(part["base"], 6), round(part["reform"], 6))
        for name, part in row["benefit_components"].items()
    }


def union(base, reform, people, final):
    rows, counters = union_benefit_rows(
        base,
        reform,
        draw=0,
        context=SimpleNamespace(cohort=people),
        lookups=SimpleNamespace(final=final),
        baseline_params=PARAMS,
        reform_params=REFORM,
    )
    check_rows(rows, base, reform)
    return rows, counters


def check_rows(rows, base, reform):
    """The rows hold what each law pays each person, and nobody is lost."""
    owed = [n for n in base if base[n].total > 0 or reform[n].total > 0]
    assert [row["person_id"] for row in rows] == sorted(owed)
    for row in rows:
        laws = {"base": base, "reform": reform}
        parts = {
            law: people[row["person_id"]].components
            for law, people in laws.items()
        }
        assert row["benefit_components"] == {
            name: {law: 12 * parts[law].get(name, 0.0) for law in laws}
            for name in {*parts["base"], *parts["reform"]}
        }
        for law, components in parts.items():
            total = sum(components.values())
            assert row[f"benefit_{law}"] == 12 * total
            assert row[f"beneficiary_{law}"] == (total > 0)


def test_the_years_in_which_disability_benefits_convert():
    """People born in July 1960 and July 1963 turn 67, then 68."""
    births = np.array([1960, 1963])
    assert [*fra_attainment_year(births, PARAMS)] == [2027, 2030]
    assert [*fra_attainment_year(births, REFORM)] == [2028, 2031]


def test_a_widows_amount_that_only_the_later_age_pays_is_kept():
    """The own benefit, claimed at 62, covers $680 only before the reform.

    $1,000 less 30 percent (60 months early) is $700, and less 35 percent
    (72 months early) $650.  Widowed at 69, nothing is taken off the $680.
    """
    base, reform, row = both_laws(
        Worker(1000.0, claim=2022), Worker(680.0, award=2020), widowed=2029
    )
    assert base == {"retired_worker": 700.0}
    assert reform == {"retired_worker": 650.0, "aged_widow": 30.0}
    assert yearly(row) == {
        "retired_worker": (8400.0, 7800.0),
        "aged_widow": (0.0, 360.0),
    }


def test_a_widows_amount_that_only_the_present_age_pays_is_kept():
    """The reform lowers the widow(er)'s amount below the own $870.

    Widowed at 64, 32 of 80 months early: $1,000 less 11.4 percent is
    $886.  With the reform, 44 of 92 months early: less 13.63 percent,
    $863.60.  The own disability benefit has become a retirement benefit
    by 2030 under both ages.
    """
    base, reform, row = both_laws(
        Worker(870.0, award=2020), Worker(1000.0, award=2020), widowed=2024
    )
    assert base == {"retired_worker": 870.0, "aged_widow": 16.0}
    assert reform == {"retired_worker": 870.0}
    assert yearly(row) == {
        "retired_worker": (10440.0, 10440.0),
        "aged_widow": (192.0, 0.0),
    }


@pytest.mark.parametrize(
    ("own", "baseline", "reform"),
    [(500.0, 26.0, 24.0), (539.0, 0.6, 0.6), (540.0, None, None)],
)
def test_both_ages_pay_a_spouse_or_neither_does(own, baseline, reform):
    """Half the worker's $1,080 less the own amount before any reduction.

    That difference doesn't depend on the retirement age.  Claimed at 62,
    it loses 35 percent (60 months early) or 40 percent (72 months).
    """
    present, later, _ = both_laws(
        Worker(own, claim=2022), Worker(1080.0, claim=2022)
    )
    assert present.get("spouse") == baseline
    assert later.get("spouse") == reform


def test_a_converted_worker_gets_the_spouses_amount_a_year_later():
    """Born in 1963: a retirement benefit from 2030, or from 2031.

    Half the worker's $1,080 less the own $500 is $40.  The model pays a
    spouse's amount only from the conversion, so under the later age it
    pays none in 2030.
    """
    base, reform, row = both_laws(
        Worker(500.0, award=2020, birth=1963), Worker(1080.0, claim=2022)
    )
    assert base == {"retired_worker": 500.0, "spouse": 40.0}
    assert reform == {"disabled_worker": 500.0}
    assert yearly(row) == {
        "retired_worker": (6000.0, 0.0),
        "spouse": (480.0, 0.0),
        "disabled_worker": (0.0, 6000.0),
    }


def test_a_widows_amount_does_not_wait_for_the_conversion():
    """The same worker as a widow(er), widowed at 66.

    12 of 84 months early: $1,000 less 4.07 percent is $959.20, $459.20
    above the own $500.  Under the later age, 24 of 96 months early: less
    7.125 percent, $928.70, so $428.70.
    """
    base, reform, _ = both_laws(
        Worker(500.0, award=2020, birth=1963),
        Worker(1000.0, award=2020),
        widowed=2029,
    )
    assert base == {"retired_worker": 500.0, "aged_widow": 459.2}
    assert reform == {"disabled_worker": 500.0, "aged_widow": 428.7}


@pytest.mark.parametrize(
    ("widowed", "baseline", "reform"),
    [(2024, 886.0, 863.6), (2029, 1000.0, 1000.0), (2030, 1000.0, 1000.0)],
)
def test_a_widow_without_an_own_benefit_gets_the_widows_amount(
    widowed, baseline, reform
):
    """Widowed at 64, 44 of 92 months early under the later age.

    At 69 or 70, in the year of the payment itself, nothing is taken off.
    """
    present, later, _ = both_laws(
        Worker(0.0), Worker(1000.0, award=2020), widowed=widowed
    )
    assert present == {"aged_widow": baseline}
    assert later == {"aged_widow": reform}


def test_a_person_paid_by_one_law_alone_stays_in_the_table():
    """Person 1 has the component under one law; 2 has it under both."""
    none, zero, nine = (
        PersonScenario(components, "projected", None, None, None)
        for components in ({}, {"aged_widow": 0.0}, {"aged_widow": 9.0})
    )
    people = cohort({1: 1960, 2: 1960, 3: 1960})
    final = table({n: state(Worker(0.0), 2030) for n in (1, 2, 3)})
    owed = {1: nine, 2: nine, 3: none}
    not_owed = {1: none, 2: zero, 3: none}
    for laws, amounts, counter in (
        ((owed, not_owed), (108.0, 0.0), "baseline_only_beneficiaries"),
        ((not_owed, owed), (0.0, 108.0), "reform_only_beneficiaries"),
    ):
        rows, counters = union(*laws, people, final)
        assert [row["person_id"] for row in rows] == [1, 2]
        assert [yearly(row) for row in rows] == [{"aged_widow": amounts}] * 2
        assert counters[counter] == 2


@pytest.fixture(scope="module")
def projections():
    """Three draws of the invented people, as the runner projects them."""
    config = FRA68Config(draw_indices=(0, 1, 2))
    inputs = _inputs()
    track_config = config.track_a_config()
    results, _ = track_runner._project_population(
        inputs.cohort,
        inputs,
        track_config,
        schedule=claiming_schedule(
            inputs.claiming_pmf, max_table_year=config.claim_table_max_year
        ),
        fra_schedule=fra_schedule_from_parameters(inputs.params),
        progress=None,
    )
    return config, [
        SimpleNamespace(
            inputs=inputs,
            cohort=inputs.cohort,
            result=result,
            lookups=StateLookups(result, 2030),
            track_config=track_config,
            base=inputs.params,
            reforms={
                sid: reform_parameters(inputs.params, schedule)
                for sid, schedule in SCHEDULES.items()
            },
            cache={},
        )
        for result in results.values()
    ]


@pytest.fixture
def paid(monkeypatch):
    """What each law owes each person, read where the oracle returns it.

    Every call has to give the same amount twice, and the calculator has
    to return it exactly if it's positive.
    """
    owed = {}
    raw = []

    def watch_oracle(name):
        path = getattr(sb, name)

        def call(**kwargs):
            amounts = path(**kwargs)
            raw.append(amounts[kwargs["horizon_year"]])
            return amounts

        monkeypatch.setattr(sb, name, call)

    def watch_calculator(method, component):
        original = getattr(ScenarioCalculator, method)

        def call(self, person_id, state, own, own_paths=None):
            raw.clear()
            arguments = [person_id, state, own]
            if component == "aged_widow":
                arguments.append(own_paths)
            found = original(self, *arguments)
            if raw:
                assert len(raw) == 2 and raw[0] == raw[1]
                excess = raw[0]
                if own_paths is not None:
                    assert own_paths[0] == own_paths[1]
                    excess -= own_paths[0][self.payment_year]
                assert (found is not None) == (excess > 0)
                owed[person_id, component] = max(excess, 0.0)
            return found

        monkeypatch.setattr(ScenarioCalculator, method, call)

    watch_oracle("spouse_excess_path")
    watch_oracle("widow_benefit_path")
    watch_calculator("_spouse_excess", "spouse")
    watch_calculator("_widow_excess", "aged_widow")
    return owed


def test_the_made_up_people_get_what_each_law_owes_them(projections, paid):
    config, draws = projections
    begins = Counter()

    def people(projection, scenario):
        paid.clear()
        found = _people(projection, scenario)
        assert paid
        for (person_id, component), amount in paid.items():
            components = found[person_id].components
            assert components.get(component, 0.0) == amount
        return found

    for projection in draws:
        base = people(projection, _scenario(projection, "baseline"))
        for row_id in config.rows_for_wave(2011):
            row = config.row(row_id)
            scenario = fra68_runner._reform_scenario(
                row, config, projection.base, projection.reforms
            )
            reform = people(projection, scenario)
            rows, _ = _union(projection, base, reform, row.schedule_id)
            check_rows(rows, base, reform)
            for item in rows:
                for component in ("spouse", "aged_widow"):
                    part = item["benefit_components"].get(component)
                    if part and part["base"] == 0 < part["reform"]:
                        begins[row_id] += 1
    # Issue 782's case does occur among these people, and isn't dropped.
    assert begins["F0"] > 0
