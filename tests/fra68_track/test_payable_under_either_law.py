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

import pandas as pd
import pytest

from populace_dynamics import claiming
from populace_dynamics import scenario_benefits as sb
from populace_dynamics.cola_track_a import runner as track_runner
from populace_dynamics.cola_track_a.adapters import claiming_schedule
from populace_dynamics.cola_track_a.benefits import (
    BenefitContext,
    PiaRecord,
    StateLookups,
)
from populace_dynamics.cola_track_a.config import REGISTERED_ROWS
from populace_dynamics.engine.di_entitlement import (
    fra_schedule_from_parameters,
)
from populace_dynamics.fra68_track import FRA68Config
from populace_dynamics.fra68_track import runner as fra68_runner
from populace_dynamics.fra68_track.benefits import (
    PersonScenario,
    Scenario,
    ScenarioCalculator,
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

BIRTH = 1960
PARAMS = statutory_params()
REFORM = reform_parameters(PARAMS, SCHEDULES["P3"])
LAWS = {
    name: Scenario(name=name, params=params, baseline_params=PARAMS)
    for name, params in (("baseline", PARAMS), ("reform", REFORM))
}


def record(person_id, pia, *, kind="retired", claim_age=None, params=PARAMS):
    """An INVENTED record of somebody born in 1960, eligible in 2022."""
    return PiaRecord(
        person_id=person_id,
        kind=kind,
        component=(
            "disabled_worker" if kind == "disabled" else "retired_worker"
        ),
        basis=sb.EligibilityBasis.AGE_62,
        eligibility_year=2022,
        entitlement_year=BIRTH + (claim_age or 62),
        eligibility_pia=pia,
        claim_age_factor=(
            1.0
            if claim_age is None
            else claiming.benefit_factor(12 * claim_age, BIRTH, params)
        ),
        level_basis="INVENTED",
    )


def components(law, status, own, other, *, widowed=2029):
    """Person 1's monthly amounts of 2030 beside person 2, no increases."""
    scenario = LAWS[law]
    records = {1: own(scenario.params), 2: other(scenario.params)}
    context = BenefitContext(
        cohort=SimpleNamespace(
            persons_by_id=pd.DataFrame({"birth_year": {1: BIRTH, 2: BIRTH}}),
            roster_ids={1, 2},
        ),
        params=scenario.params,
        baseline=SimpleNamespace(rate_for_determination_year=lambda year: 0.0),
        config=FRA68Config().track_a_config(),
    )
    lookups = SimpleNamespace(
        final=pd.DataFrame({"person_id": {1: 1, 2: 2}}),
        alive=lambda person_id: True,
        death_year=lambda person_id: widowed,
    )
    made = ScenarioCalculator(
        context,
        REGISTERED_ROWS["R0"],
        lookups,
        Counter(),
        {},
        scenario,
        assumed_birth_month=7,
    )
    made.worker_record = lambda person_id, state: records[person_id]
    made._decedent = lambda person_id: (records[person_id], False)
    state = {
        "marital_status": status,
        "spouse_person_id": 2,
        "late_spouse_person_id": 2,
        "widowhood_year": widowed,
        "birth_year": BIRTH,
        "claim_year": BIRTH + 62,
        "di_conversion_year": pd.NA,
    }
    pairs, _ = made.projected_person(1, state)
    for name, pair in pairs.items():
        assert pair[0] == pair[1], name
    return {name: round(pair[0], 6) for name, pair in pairs.items()}


def early(pia):
    return lambda params: record(1, pia, claim_age=62, params=params)


def unreduced(person_id, pia, kind="disabled"):
    return lambda params: record(person_id, pia, kind=kind)


def test_a_widows_amount_that_only_the_later_age_pays_is_kept():
    """The own benefit, claimed at 62, covers $680 only before the reform.

    $1,000 less 30 percent (60 months early) is $700, and less 35 percent
    (72 months early) $650.  Widowed at 69, nothing is taken off the $680.
    """
    case = ("widowed", early(1000.0), unreduced(2, 680.0))
    assert components("baseline", *case) == {"retired_worker": 700.0}
    assert components("reform", *case) == {
        "retired_worker": 650.0,
        "aged_widow": 30.0,
    }


def test_a_widows_amount_that_only_the_present_age_pays_is_kept():
    """The reform lowers the widow(er)'s amount below the own $870.

    Widowed at 64, 32 of 80 months early: $1,000 less 11.4 percent is
    $886.  With the reform, 46 of 94 months early: less 13.95 percent,
    $860.50.
    """
    case = ("widowed", unreduced(1, 870.0), unreduced(2, 1000.0))
    assert components("baseline", *case, widowed=2024) == {
        "disabled_worker": 870.0,
        "aged_widow": 16.0,
    }
    assert components("reform", *case, widowed=2024) == {
        "disabled_worker": 870.0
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
    case = ("married", early(own), unreduced(2, 1080.0, "retired"))
    assert components("baseline", *case).get("spouse") == baseline
    assert components("reform", *case).get("spouse") == reform


def test_a_person_paid_by_one_law_alone_stays_in_the_table():
    people = {
        1: PersonScenario({"aged_widow": 0.0}, "projected", None, None, None),
        2: PersonScenario({"aged_widow": 9.0}, "projected", None, None, None),
    }
    swapped = {1: people[2], 2: people[1]}
    persons = pd.DataFrame(
        {"ss_receipt_opening": False, "family_unit_id": 1}, index=[1, 2]
    )
    rows, counters = union_benefit_rows(
        people,
        swapped,
        draw=0,
        context=SimpleNamespace(
            cohort=SimpleNamespace(persons_by_id=persons, opening={})
        ),
        lookups=SimpleNamespace(
            final=pd.DataFrame(
                {"birth_year": BIRTH, "weight": 1.0}, index=[1, 2]
            )
        ),
        baseline_params=PARAMS,
        reform_params=REFORM,
    )
    assert [(r["benefit_base"], r["benefit_reform"]) for r in rows] == [
        (0.0, 108.0),
        (108.0, 0.0),
    ]
    assert counters["reform_only_beneficiaries"] == 1
    assert counters["baseline_only_beneficiaries"] == 1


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
            for item in rows:
                for component in ("spouse", "aged_widow"):
                    part = item["benefit_components"].get(component)
                    if part and part["base"] == 0 < part["reform"]:
                        begins[row_id] += 1
    # Issue 782's case does occur among these people, and isn't dropped.
    assert begins["F0"] > 0
