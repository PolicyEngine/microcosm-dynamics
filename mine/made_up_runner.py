"""A stand-in for the helpers of the neighboring runner tests: invented couples."""
import random
from types import SimpleNamespace

import numpy as np
import pandas as pd

from populace_dynamics.cola_track_a import runner as track_runner
from populace_dynamics.cola_track_a.config import REGISTERED_ROWS
from populace_dynamics.engine.di_entitlement import fra_attainment_year
from populace_dynamics.fra68_track import runner as fra68_runner
from populace_dynamics.fra68_track.benefits import Scenario, union_benefit_rows
from populace_dynamics.ss.params import SSAParameters

COUPLES = 300


def statutory_params():
    ages = [(1900, 780), (1938, 782), (1939, 784), (1940, 786), (1941, 788)]
    ages += [(1942, 790), (1943, 792), (1955, 794), (1956, 796)]
    ages += [(1957, 798), (1958, 800), (1959, 802), (1960, 804)]
    return SSAParameters(
        nawi={y: 3000.0 * 1.045 ** (y - 1951) for y in range(1951, 2036)},
        wage_base={y: 3600.0 * 1.06 ** (y - 1951) for y in range(1937, 2036)},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=ages,
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        pe_us_revision="made-up",
        delayed_credit_by_birth_year=[(1900, 0.08)],
    )


def _person(rng, birth, params):
    who = {"birth": birth, "claim": None, "award": None, "death": None}
    if rng.random() < 0.3:
        who["award"] = rng.randint(max(2011, birth + 45), birth + 62)
    elif rng.random() < 0.95:
        who["claim"] = birth + rng.randint(62, 69)
    if rng.random() < 0.3:
        who["death"] = rng.randint(2018, 2030)
    who["converts"] = int(fra_attainment_year(np.array([birth]), params)[0])
    return who


def _state(person_id, who, year, **marriage):
    awarded = who["award"] is not None and who["award"] <= year
    converted = awarded and who["converts"] <= year
    claimed = who["claim"] is not None and who["claim"] <= year
    return {
        "person_id": person_id, "year": year, "birth_year": who["birth"], "weight": 1.0,
        "claimed": claimed or converted,
        "claim_year": who["claim"] if claimed else who["converts"] if converted else pd.NA,
        "di_entitled": awarded and not converted,
        "di_award_year": who["award"] if awarded else pd.NA,
        "di_conversion_year": who["converts"] if converted else pd.NA,
        "di_recovery_year": pd.NA, "marital_status": "never_married",
        "spouse_person_id": pd.NA, "late_spouse_person_id": pd.NA, "widowhood_year": pd.NA,
        **marriage,
    }


def _inputs():
    rng = random.Random(796)
    params = statutory_params()
    births, careers = {}, {}
    for person_id in range(1, 2 * COUPLES + 1):
        births[person_id] = rng.randint(1949, 1966)
        pay = rng.choice([0.0, 4000.0, 15000.0, 40000.0, 90000.0])
        careers[person_id] = {y: pay * rng.uniform(0.7, 1.3) for y in range(births[person_id] + 22, 2011)}
    persons = pd.DataFrame(
        {"birth_year": births, "opening_status": "none", "ss_receipt_opening": False, "family_unit_id": 1}
    )
    cohort = SimpleNamespace(
        persons_by_id=persons, roster_ids=frozenset(births), opening={}, careers=careers, start_year=2010, anchor_wave=2011
    )
    return SimpleNamespace(
        cohort=cohort, params=params, claiming_pmf={(s, 2008): {62: 1.0} for s in ("female", "male")},
        baseline=SimpleNamespace(rate_for_determination_year=lambda year: 0.02),
    )


def _project(cohort, inputs, config, **_):
    results = {}
    for draw in config.draw_indices:
        rng = random.Random(1000 + draw)
        whole = {n: _person(rng, int(b), inputs.params) for n, b in cohort.persons_by_id["birth_year"].items()}
        final, gone = [], []
        for one in range(1, 2 * COUPLES, 2):
            for person_id, other in ((one, one + 1), (one + 1, one)):
                who, dead = whole[person_id], whole[other]["death"]
                married = {"marital_status": "married", "spouse_person_id": other}
                if dead is not None:
                    married = {"marital_status": "widowed", "late_spouse_person_id": other, "widowhood_year": dead}
                if who["death"] is None:
                    final.append(_state(person_id, who, 2030, **married))
                else:
                    gone.append(_state(person_id, who, who["death"] - 1))
        final = pd.DataFrame(final)
        results[draw] = SimpleNamespace(slices=[final], panel=pd.concat([final, pd.DataFrame(gone)], ignore_index=True))
    return results, {}


track_runner._project_population = _project


def _scenario(projection, name):
    return Scenario(name=name, params=projection.base, baseline_params=projection.base)


def _people(projection, scenario):
    return fra68_runner._compute_scenario(
        scenario, cohort=projection.cohort, inputs=projection.inputs, track_config=projection.track_config,
        track_row=REGISTERED_ROWS["R0"], result=projection.result, lookups=projection.lookups,
        pia_cache=projection.cache, assumed_birth_month=7,
    )[0]


def _union(projection, base, reform, schedule_id):
    return union_benefit_rows(
        base, reform, draw=0, context=SimpleNamespace(cohort=projection.cohort), lookups=projection.lookups,
        baseline_params=projection.base, reform_params=projection.reforms[schedule_id],
    )
