"""Who is outside the disability model, and the checks around it.

Every rate, person, weight and retirement age here is INVENTED.
"""

from __future__ import annotations

import hashlib
import pickle
import warnings
from functools import partial

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine import di_entitlement as di
from populace_dynamics.engine import entrant_domains as edm
from populace_dynamics.engine.claiming import apply_claiming
from populace_dynamics.engine.di_entitlement_rates import (
    SINGLE_YEAR_AGE_BANDS,
    DIEntitlementRates,
    DIEntitlementSpec,
)
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_COLUMN,
    ENTRY_KIND_IMMIGRANT,
    ENTRY_KIND_INCUMBENT,
    ENTRY_KIND_REALIZED_OPENER,
)
from populace_dynamics.engine.loop import (
    SCHEDULED_ENTRIES_KEY,
    PeriodModules,
    ProjectionEngine,
)
from populace_dynamics.engine.steps import (
    ClaimingSchedule,
    advance_age,
    apply_mortality,
)
from tests.test_m6_engine_di_entitlement import (
    _cohort,
    _marital,
    flat_mortality,
    invented_fra,
    invented_rates,
    keyed_context,
)

EXPLICIT = DIEntitlementSpec(
    death_mode="explicit", non_di_mortality="population_total"
)
MARKER = "out_of_domain_disability"


def people(
    ids, birth_year, *, year, kind=None, sex="female", weight=1.0, **columns
) -> pd.DataFrame:
    """INVENTED people with a DI state and, for newcomers, an entry kind."""
    ids = list(ids)
    frame = pd.DataFrame(
        {
            "person_id": ids,
            "year": year,
            "sex": sex,
            "birth_year": birth_year,
            "weight": weight,
            "di_entitled": False,
        }
    )
    frame["age"] = year - frame["birth_year"]
    for name, value in columns.items():
        frame[name] = value
    frame = di.prepare_opening_di_state(
        frame, rates=invented_rates(), fra_schedule=invented_fra
    )
    frame["di_event"] = "none"
    frame[ENTRY_KIND_COLUMN] = pd.Series([kind] * len(frame), dtype=object)
    frame["synthetic_entry"] = kind is not None
    return frame


def step(frame, year, *, incidence=1.0, log=None, keyed=True, seed=0, **rates):
    context = keyed_context(frame["person_id"], year=year)
    if not keyed:
        context = type(context)(1, year, 0, {})
    extra = {} if log is None else {"outside_log": log}
    return di.apply_di_entitlement(
        frame,
        context,
        np.random.default_rng(seed),
        rates=invented_rates(incidence=incidence, **rates),
        fra_schedule=invented_fra,
        **extra,
    )


def run(opening, end_year, rates, entries=None, *, mortality=0.0, claim=False):
    """The real loop; returns its slices, the outside log and the deaths."""
    outside, deaths = {}, {}

    def claiming(frame, context, rng):
        if not claim:
            return frame.copy()
        schedule = ClaimingSchedule(
            pmf={(s, 2030): {62: 1.0} for s in ("female", "male")}
        )
        return edm.EntrantClaimingAdapter(
            partial(apply_claiming, schedule=schedule)
        )(frame, context, rng)

    def same(frame, *_):
        return frame.copy()

    modules = PeriodModules(
        mortality=partial(
            di.apply_di_aware_mortality,
            population_model=flat_mortality(mortality),
            rates=rates,
            death_log=deaths,
            weight_column="weight",
        ),
        aging=advance_age,
        marital_core=_marital,
        fertility=same,
        disability=partial(
            di.apply_di_entitlement,
            rates=rates,
            fra_schedule=invented_fra,
            outside_log=outside,
        ),
        earnings=same,
        claiming=claiming,
        household_composition=same,
    )
    result = ProjectionEngine(modules).project(
        opening,
        end_year=end_year,
        draw_index=0,
        metadata={SCHEDULED_ENTRIES_KEY: entries or {}},
    )
    return result.slices, outside, deaths


def rows(log) -> list[tuple]:
    return [
        (r.start_age, r.sex, r.people, r.weight)
        for r in log.itertuples(index=False)
    ]


# --- hand cases: nobody outside gets an award -----------------------------


def test_case_1_immigrants_of_40_get_no_award_and_are_logged():
    frame = people(
        range(1000), 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT, weight=3.0
    )
    log = {}
    out = step(frame, 2026, incidence=0.015, log=log)
    assert not out["di_entitled"].any()
    assert set(out["di_event"]) == {"none"}
    assert rows(log[2026]) == [(40, "female", 1000, 3000.0)]


def test_case_2_a_cohort_reaches_full_retirement_age_without_a_stop():
    resident = people([1], 1990, year=2024)
    arrivals = people(
        range(100, 1600), 1966, year=2024, kind=ENTRY_KIND_IMMIGRANT
    )
    slices, log, _ = run(
        resident,
        2034,
        invented_rates(incidence=0.01, spec=EXPLICIT),
        {2025: arrivals},
        mortality=0.01,
        claim=True,
    )
    for frame in slices[1:]:
        year = int(frame["year"].iloc[0])
        alive = int((frame[ENTRY_KIND_COLUMN] == ENTRY_KIND_IMMIGRANT).sum())
        entrants = frame[frame[ENTRY_KIND_COLUMN] == ENTRY_KIND_IMMIGRANT]
        assert not entrants["di_entitled"].any()
        assert not entrants["claimed"].any()
        # Born in 1966 they reach 67 in 2033, and leave the exposed ages.
        assert log[year]["people"].sum() == (alive if year < 2033 else 0)


def test_case_3_a_girl_born_in_the_run_is_logged_at_18():
    girl = people([1], 2025, year=2044, kind=ENTRY_KIND_BIRTH)
    log = {}
    out = step(girl, 2044, log=log)
    assert out["di_event"].tolist() == ["none"]
    assert rows(log[2044]) == [(18, "female", 1, 1.0)]


def test_case_4_a_false_marker_admits_nobody():
    frame = people([1], 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT)
    frame[MARKER] = pd.array([False], dtype="boolean")
    log = {}
    assert step(frame, 2026, log=log)["di_event"].tolist() == ["none"]
    assert log[2026]["people"].sum() == 1


def test_a_true_marker_or_a_lost_entry_kind_is_outside_too():
    marked = people([1], 1985, year=2026)
    marked[MARKER] = True
    lost = people([2], 1985, year=2026)
    lost["synthetic_entry"] = True
    for frame in (marked, lost):
        log = {}
        assert step(frame, 2026, log=log)["di_event"].tolist() == ["none"]
        assert log[2026]["people"].sum() == 1


def test_an_entrant_on_disability_keeps_recovering_and_converting():
    frame = people(
        [1, 2],
        [1985, 1959],
        year=2025,
        kind=ENTRY_KIND_IMMIGRANT,
        di_entitled=True,
    ).assign(year=2026, age=[41, 67])
    log = {}
    out = step(frame, 2026, recovery=1.0, log=log)
    assert out["di_event"].tolist() == ["recovery", "conversion"]
    assert log[2026].empty


# --- the log -----------------------------------------------------------------


def test_somebody_outside_without_a_log_stops_the_step():
    frame = people([1], 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT)
    with pytest.raises(di.DIDomainError) as error:
        step(frame, 2026)
    assert error.value.code == "OUTSIDE_LOG_MISSING"
    # A child has no award to miss, so no log is asked for.
    child = people([1], 2015, year=2026, kind=ENTRY_KIND_BIRTH)
    assert step(child, 2026)["di_event"].tolist() == ["none"]


def test_a_second_call_in_one_year_adds_rows():
    log = {}
    for sex in ("female", "male"):
        frame = people(
            [1, 2], 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT, sex=sex
        )
        step(frame, 2026, log=log)
    assert rows(log[2026]) == [(40, "female", 2, 2.0), (40, "male", 2, 2.0)]


def test_an_empty_year_is_in_the_log():
    log = {}
    step(people([1], 1985, year=2026), 2026, log=log)
    step(people([1], 1985, year=2027).iloc[:0], 2027, log=log)
    assert [len(log[year]) for year in (2026, 2027)] == [0, 0]
    assert list(log[2026]) == list(di.OUTSIDE_LOG_COLUMNS)


def test_a_call_that_fails_leaves_nothing_in_the_log():
    frame = people([1], 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT)
    spoiled = frame.assign(di_award_year=pd.Series([2020.5], dtype=object))
    log = {}
    with pytest.raises(ValueError, match="di_award_year"):
        step(spoiled, 2026, log=log)
    assert log == {}
    step(frame, 2026, log=log)
    assert rows(log[2026]) == [(40, "female", 1, 1.0)]
    with pytest.raises(ValueError, match="di_award_year"):
        step(spoiled, 2026, log=log)
    assert rows(log[2026]) == [(40, "female", 1, 1.0)]


def test_the_cell_log_is_written_after_the_last_refusal():
    frame = people([1, 2], 1985, year=2025, di_entitled=[True, False])
    rates = invented_rates(
        death=0.9, spec=DIEntitlementSpec(death_mode="explicit")
    )
    cells = {}
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(RuntimeWarning, match="expected deaths exceed"):
            die(frame, flat_mortality(0.01), rates=rates, cells=cells)
    assert cells == {}
    with pytest.warns(RuntimeWarning, match="expected deaths exceed"):
        die(frame, flat_mortality(0.01), rates=rates, cells=cells)
    assert cells[2026]["infeasible"].tolist() == [True]


def test_a_child_needs_neither_a_log_nor_a_weight():
    # At the start of 2026 the older one is 17, a year below the first award.
    child = people([1, 2], [2008, 2015], year=2026, kind=ENTRY_KIND_BIRTH)
    child = child.drop(columns="weight")
    log = {}
    for asked in (None, log):
        out = step(child, 2026, log=asked)
        assert out["di_event"].tolist() == ["none", "none"]
    assert log[2026].empty


def a_woman_and_a_child(**columns):
    """A woman of 40 with weight 6 held out, and a child of 17 without one."""
    return pd.concat(
        [
            people(
                [1], 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT, weight=6.0
            ),
            people([2], 2008, year=2026, kind=ENTRY_KIND_BIRTH, weight=np.nan),
        ],
        ignore_index=True,
    ).assign(**columns)


@pytest.mark.parametrize("turn", [1, -1])
def test_a_child_without_a_weight_stops_nobody_elses_count(turn):
    frame = a_woman_and_a_child().iloc[::turn]
    log = {}
    step(frame, 2026, log=log)
    assert rows(log[2026]) == [(40, "female", 1, 6.0)]
    # A year later the child is 18 at the start, counted, and needs one.
    older = frame.assign(year=2027, age=frame["age"] + 1)
    with pytest.raises(ValueError, match="weight"):
        step(older, 2027, log=log)
    assert list(log) == [2026]


def test_the_log_reads_no_weight_of_residents_or_the_retired():
    frame = pd.concat(
        [
            people([1], 1985, year=2026, weight=np.nan),
            people(
                [2], 1950, year=2026, kind=ENTRY_KIND_IMMIGRANT, weight=np.nan
            ),
            people(
                [3], 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT, weight=6.0
            ),
        ],
        ignore_index=True,
    )
    log = {}
    step(frame, 2026, log=log)
    assert rows(log[2026]) == [(40, "female", 1, 6.0)]


@pytest.mark.parametrize("turn", [1, -1])
def test_the_tables_read_the_weights_of_the_entitled_only(turn):
    before = a_woman_and_a_child(di_entitled=[True, False]).iloc[::turn]
    after = before.assign(year=2027, age=before["age"] + 1)
    after["di_event"] = np.where(after["di_entitled"], "continuing", "none")
    table = di.di_stock_flow(
        [before, after], weight_column="weight", death_log=None
    )
    assert table["stock_start_weighted"].tolist() == [6.0]
    assert table["stock_end_weighted"].tolist() == [6.0]
    # The later weight of somebody who was there before is not used either.
    lost = after.assign(weight=np.nan)
    again = di.di_stock_flow(
        [before, lost], weight_column="weight", death_log=None
    )
    pd.testing.assert_frame_equal(table, again)
    share = di.di_prevalence(
        before, age_groups=[("all", 0, None)], weight_column="weight"
    ).set_index("sex")
    assert share["weighted"].to_dict() == {"female": 6.0, "male": 0.0}
    # Somebody who is new and entitled is counted by the later weight.
    alone = before[before["person_id"] == 2]
    with pytest.raises(ValueError, match="weight"):
        di.di_stock_flow([alone, lost], weight_column="weight", death_log=None)
    table = di.di_stock_flow(
        [alone, after], weight_column="weight", death_log=None
    )
    assert table["entrants_entitled_weighted"].tolist() == [6.0]


def test_a_log_needs_weights():
    frame = people([1], 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT)
    with pytest.raises(ValueError, match="weight"):
        step(frame.drop(columns="weight"), 2026, log={})


def test_the_log_equals_a_count_made_from_the_frames():
    """Counted from the slices, without the module's own rule."""
    opening = _cohort(200)
    opening = opening.assign(year=2025, birth_year=opening["birth_year"] + 15)
    opening = di.prepare_opening_di_state(
        opening.assign(age=2025 - opening["birth_year"]),
        rates=invented_rates(),
        fra_schedule=invented_fra,
    )
    entries = {}
    draw = np.random.default_rng(7)
    for year in range(2026, 2031):
        first = 1000 * (year - 2025)
        born = draw.integers(year - 70, year - 1, 60)
        entries[year] = pd.concat(
            [
                people(
                    range(first, first + 60),
                    born,
                    year=year - 1,
                    kind=ENTRY_KIND_IMMIGRANT,
                    weight=2.5,
                ),
                people(
                    range(first + 60, first + 80),
                    draw.integers(year - 30, year - 1, 20),
                    year=year - 1,
                    kind=ENTRY_KIND_BIRTH,
                    sex="male",
                ),
            ]
        )
    slices, log, _ = run(
        opening,
        2030,
        invented_rates(incidence=0.05, recovery=0.05, spec=EXPLICIT),
        entries,
        mortality=0.03,
    )
    for frame in slices[1:]:
        year = int(frame["year"].iloc[0])
        birth = frame["birth_year"]
        # Everybody is taken to be born in July: 66 before 1955, then 67.
        retirement = birth + np.where(birth < 1955, 66, 67)
        counted = frame[
            frame[ENTRY_KIND_COLUMN].notna()
            & (frame["age"] - 1 >= 18)
            & (year < retirement)
        ]
        assert len(counted) > 0
        assert log[year]["people"].sum() == len(counted)
        assert log[year]["weight"].sum() == pytest.approx(
            counted["weight"].sum()
        )
        by_age = counted.groupby(
            ["sex", (counted["age"] - 1).rename("start_age")]
        ).size()
        logged = log[year].set_index(["sex", "start_age"])["people"]
        assert logged.sort_index().to_dict() == by_age.to_dict()


# --- properties ----------------------------------------------------------


#: Hashes of the closed roster's outcome, taken from the step before anybody
#: could be outside (commit 367a0ef). Integers, words and one binary fraction
#: written in full, so they don't depend on the platform.
CLOSED = {
    True: ("bc3cac39731fcef64805894bb4f549ae355d360d742b08acc787d1c936f128b7"),
    False: (
        "a6875604e6875c925ed350be8b5387706cf3e07448128c2671a46831c7756d5f"
    ),
}


@pytest.mark.parametrize("keyed", [True, False])
def test_a_closed_roster_is_unchanged(keyed):
    frame = di.prepare_opening_di_state(
        _cohort(), rates=invented_rates(), fra_schedule=invented_fra
    ).sample(frac=1, random_state=1)
    frame = frame.assign(year=2011, age=frame["age"] + 1)
    out = step(frame, 2011, incidence=0.1, recovery=0.2, keyed=keyed)
    text = out.to_csv(lineterminator="\n").encode()
    assert hashlib.sha256(text).hexdigest() == CLOSED[keyed]


def mixed(n=300) -> pd.DataFrame:
    draw = np.random.default_rng(3)
    born = draw.integers(1950, 2010, n)
    residents = people(range(n), born, year=2025)
    residents["di_entitled"] = (born == 1959) | (
        (draw.random(n) < 0.2) & (born > 1959)
    )
    newcomers = pd.concat(
        [
            people(range(n, n + 80), draw.integers(1950, 2020, 80), year=2025)
            .assign(synthetic_entry=True)
            .assign(**{ENTRY_KIND_COLUMN: kind})
            .assign(person_id=lambda f, k=k: f["person_id"] + 80 * k)
            for k, kind in enumerate((ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH))
        ]
    )
    out = pd.concat([residents, newcomers], ignore_index=True)
    return out.assign(year=2026, age=2026 - out["birth_year"])


#: Hashes of the mixed frame's outcome, whose newcomers have the higher
#: numbers, as people born in a run have. Taken from commit 95e32bb, which
#: drew in the order of the numbers alone.
MIXED = {
    True: ("6dc6086d0038a09d7487a2e2071142f40439d632422191b41bf2693d46e19ef0"),
    False: (
        "bbdb51e4fcd617ab38683a811f3b2b93935dd4443f1256ea47a8020bcea96a0d"
    ),
}


@pytest.mark.parametrize("keyed", [True, False])
def test_newcomers_with_higher_numbers_draw_as_before(keyed):
    out = step(mixed(), 2026, incidence=0.3, recovery=0.4, log={}, keyed=keyed)
    text = out.to_csv(lineterminator="\n").encode()
    assert hashlib.sha256(text).hexdigest() == MIXED[keyed]


def numbered(where) -> pd.DataFrame:
    """The mixed frame, its newcomers numbered below, among or above."""
    frame = mixed()
    joined = frame["synthetic_entry"].to_numpy()
    rank = np.where(joined, joined.cumsum(), (~joined).cumsum())
    numbers = {
        "lower": np.where(joined, rank, 1000 + rank),
        "interleaved": np.where(joined, 2 * rank, 2 * rank + 1),
        "higher": np.where(joined, 1000 + rank, rank),
    }
    return frame.assign(person_id=numbers[where])


@pytest.mark.parametrize(
    ("keyed", "where"),
    [
        (True, "higher"),
        (False, "higher"),
        (False, "lower"),
        (False, "interleaved"),
    ],
)
def test_newcomers_change_no_resident(keyed, where):
    frame = numbered(where)
    residents = frame[~frame["synthetic_entry"]]
    rates = {"incidence": 0.3, "recovery": 0.4, "keyed": keyed}
    alone = step(residents, 2026, **rates)
    together = step(frame, 2026, log={}, **rates)
    pd.testing.assert_frame_equal(alone, together.iloc[: len(residents)])
    assert {"award", "recovery", "conversion"} <= set(alone["di_event"])


@pytest.mark.parametrize("synthetic", [True, False])
def test_a_resident_draws_first_beside_an_immigrant_with_a_lower_number(
    synthetic,
):
    resident = people([2], 1985, year=2026)
    immigrant = people([1], 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT)
    immigrant["synthetic_entry"] = synthetic
    # Seed 0 gives 0.637 and then 0.270: no award first, an award second.
    alone = step(resident, 2026, incidence=0.5, keyed=False)
    both = pd.concat([immigrant, resident], ignore_index=True)
    beside = step(both, 2026, incidence=0.5, keyed=False, log={})
    assert alone["di_event"].tolist() == ["none"]
    assert beside["di_event"].tolist() == ["none", "none"]


def survivors(frame):
    context = type(keyed_context([1], year=2026))(1, 2026, 0, {})
    out = di.apply_di_aware_mortality(
        frame.assign(year=2025, age=2025 - frame["birth_year"]),
        context,
        np.random.default_rng(5),
        population_model=flat_mortality(0.4),
        rates=invented_rates(death=0.6, spec=EXPLICIT),
    )
    return set(out["person_id"])


@pytest.mark.parametrize("where", ["lower", "interleaved", "higher"])
def test_newcomers_change_no_residents_death_without_a_registry(where):
    frame = numbered(where)
    residents = frame[~frame["synthetic_entry"]]
    alone = survivors(residents)
    assert 0 < len(alone) < len(residents)
    assert survivors(frame) & set(residents["person_id"]) == alone


def test_people_with_higher_numbers_draw_as_in_the_plain_mortality_step():
    frame = numbered("higher").assign(di_entitled=False, year=2025)
    frame["di_conversion_year"] = pd.array([pd.NA] * len(frame), "Int64")
    frame["age"] = 2025 - frame["birth_year"]
    context = type(keyed_context([1], year=2026))(1, 2026, 0, {})
    plain = apply_mortality(
        frame, context, np.random.default_rng(5), model=flat_mortality(0.4)
    )
    assert survivors(frame) == set(plain["person_id"])


def events_in_the_loop(numbers, newcomer=None):
    """Everybody is the same woman of 39, so only the draws differ."""
    entries = {}
    if newcomer is not None:
        entries[2026] = people(
            [newcomer], 1985, year=2025, kind=ENTRY_KIND_IMMIGRANT
        )
    slices, _, _ = run(
        people(numbers, 1985, year=2024),
        2027,
        invented_rates(incidence=0.5, recovery=0.5, spec=EXPLICIT),
        entries,
    )
    return [
        frame.set_index("person_id")["di_event"].loc[list(numbers)].tolist()
        for frame in slices[1:]
    ]


def test_in_the_loop_a_higher_number_moves_no_resident():
    numbers = range(100, 160)
    alone = events_in_the_loop(numbers)
    assert events_in_the_loop(numbers, 900) == alone
    assert {"award", "none"} == set(alone[0])


def test_today_a_lower_number_in_the_loop_moves_every_residents_draw():
    # The loop ranks everybody together before the first year. The immigrant
    # comes in the second, and each resident has the next one's draw already
    # in the first.
    numbers = range(100, 160)
    alone = events_in_the_loop(numbers)[0]
    moved = events_in_the_loop(numbers, 1)[0]
    assert moved[:-1] == alone[1:]
    assert moved != alone


def test_the_exposed_and_those_outside_are_the_old_exposed():
    frame = mixed()
    log = {}
    now = step(frame, 2026, log=log)
    old = step(
        frame.drop(columns=[ENTRY_KIND_COLUMN, "synthetic_entry"]), 2026
    )

    def by_age(out):
        awarded = out[out["di_event"] == "award"]
        return awarded.groupby(
            ["sex", (awarded["age"] - 1).rename("start_age")]
        ).size()

    outside = log[2026].set_index(["sex", "start_age"])["people"]
    total = by_age(now).add(outside, fill_value=0).astype(int)
    assert total.sort_index().to_dict() == by_age(old).to_dict()


# --- who is outside --------------------------------------------------------


def test_outside_process_reads_kind_marker_and_lost_kind():
    kinds = [
        None,
        ENTRY_KIND_INCUMBENT,
        ENTRY_KIND_REALIZED_OPENER,
        ENTRY_KIND_IMMIGRANT,
        ENTRY_KIND_BIRTH,
        None,
        None,
    ]
    frame = pd.DataFrame(
        {
            ENTRY_KIND_COLUMN: pd.Series(kinds, dtype=object),
            "synthetic_entry": [False, False, True, True, True, True, False],
        }
    )
    for process in ("disability", "claiming", "earnings"):
        marker = pd.array([pd.NA] * 6 + [True], dtype="boolean")
        marked = frame.assign(**{f"out_of_domain_{process}": marker})
        expected = [False, False, False, True, True, True, True]
        assert edm.outside_process(marked, process).tolist() == expected
        order = np.random.default_rng(1).permutation(len(frame))
        shuffled = edm.outside_process(marked.iloc[order], process)
        assert shuffled.tolist() == np.array(expected)[order].tolist()
    # Another process's marker says nothing about this one.
    other = frame.assign(out_of_domain_claiming=True)
    assert edm.outside_process(other, "disability").sum() == 3


def test_a_frame_without_the_columns_has_nobody_outside():
    frame = pd.DataFrame({"person_id": [1, 2]})
    assert edm.outside_process(frame, "disability").tolist() == [False] * 2
    assert edm.outside_process(frame.iloc[:0], "claiming").shape == (0,)


@pytest.mark.parametrize("process", ["fertility", "marital", "death", None])
def test_other_processes_are_refused(process):
    with pytest.raises(ValueError, match="process"):
        edm.outside_process(pd.DataFrame({"person_id": [1]}), process)


@pytest.mark.parametrize("value", ["False", 1, 0, 1.0, "yes"])
def test_an_unclear_marker_is_refused(value):
    frame = people([1], 1985, year=2026)
    frame[MARKER] = pd.Series([value], dtype=object)
    with pytest.raises(ValueError, match=MARKER):
        edm.outside_process(frame, "disability")


def test_the_id_sets_read_the_rule_unless_kinds_are_named():
    frame = pd.concat(
        [
            people([1], 1985, year=2026),
            people([2], 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT),
            people([3], 2025, year=2026, kind=ENTRY_KIND_BIRTH),
        ],
        ignore_index=True,
    )
    for ids in (edm.excluded_disability_ids, edm.excluded_claiming_ids):
        assert ids(frame) == {2, 3}
        assert ids(frame, entry_kinds=(ENTRY_KIND_BIRTH,)) == {3}
    assert edm.excluded_fertility_ids(frame) == {2}


# --- a way in ----------------------------------------------------------------


def newcomers() -> pd.DataFrame:
    """A resident, an immigrant, a child of the run and a lost kind."""
    frame = pd.concat(
        [
            people([1], 1960, year=2026),
            people([2], 1960, year=2026, kind=ENTRY_KIND_IMMIGRANT),
            people([3], 1960, year=2026, kind=ENTRY_KIND_BIRTH),
            people([4], 1960, year=2026).assign(synthetic_entry=True),
        ],
        ignore_index=True,
    )
    return frame


def test_admitted_lets_a_newcomer_into_the_named_process_only():
    frame = newcomers()
    for process in ("disability", "claiming", "earnings"):
        for column in (ENTRY_KIND_COLUMN, None):
            seen = frame if column else frame.drop(columns=ENTRY_KIND_COLUMN)
            before = edm.outside_process(seen, process)
            assert before[3]
            everybody = seen.assign(**{f"admitted_{process}": True})
            assert not edm.outside_process(everybody, process).any()
            for other in {"disability", "claiming", "earnings"} - {process}:
                np.testing.assert_array_equal(
                    edm.outside_process(everybody, other),
                    edm.outside_process(seen, other),
                )
            nobody = seen.assign(**{f"admitted_{process}": False})
            np.testing.assert_array_equal(
                edm.outside_process(nobody, process), before
            )


def test_somebody_let_into_claiming_is_still_outside_disability():
    frame = people([2], 1960, year=2026, kind=ENTRY_KIND_IMMIGRANT)
    frame["admitted_claiming"] = pd.array([True], dtype="boolean")
    assert edm.excluded_claiming_ids(frame) == set()
    assert edm.excluded_disability_ids(frame) == {2}
    asked = []

    def claim(rows, context, rng):
        asked.extend(rows["person_id"])
        return rows

    edm.EntrantClaimingAdapter(claim)(
        frame, keyed_context([2], year=2026), np.random.default_rng(0)
    )
    assert asked == [2]
    log = {}
    assert step(frame, 2026, log=log)["di_event"].tolist() == ["none"]
    assert log[2026]["people"].sum() == 1
    frame["admitted_disability"] = True
    out = step(frame, 2026, log=log)
    assert out["di_event"].tolist() == ["award"]


def test_an_admission_that_is_missing_or_contradicted_is_refused():
    newcomer_rows = (1, 2, 3)
    for row in newcomer_rows:
        for others in (True, False):
            admitted = pd.array([others] * 4, dtype="boolean")
            admitted[row] = pd.NA
            frame = newcomers().assign(admitted_disability=admitted)
            for seen in (frame, frame.drop(columns=ENTRY_KIND_COLUMN)):
                with pytest.raises(edm.EntrantDomainError) as caught:
                    edm.outside_process(seen, "disability")
                assert isinstance(caught.value, ValueError)
                assert caught.value.code == "ADMISSION_MISSING"
                assert str(caught.value).startswith("ADMISSION_MISSING: 1 ")
    for row in range(4):
        frame = newcomers().assign(admitted_disability=False)
        frame[MARKER] = False
        assert edm.outside_process(frame, "disability").sum() == 3
        frame.loc[row, ["admitted_disability", MARKER]] = True
        with pytest.raises(edm.EntrantDomainError) as caught:
            edm.outside_process(frame, "disability")
        assert caught.value.code == "ADMISSION_CONTRADICTED"
        assert str(caught.value).startswith("ADMISSION_CONTRADICTED: 1 ")


def test_each_newcomer_is_let_in_alone():
    frame = pd.concat(
        [
            people([1], 1985, year=2026, kind=ENTRY_KIND_IMMIGRANT),
            people([2], 1985, year=2026, kind=ENTRY_KIND_BIRTH),
        ],
        ignore_index=True,
    )
    for process in ("disability", "claiming", "earnings"):
        for admitted in ([True, False], [False, True]):
            asked = frame.assign(**{f"admitted_{process}": admitted})
            for seen in (asked, asked.drop(columns=ENTRY_KIND_COLUMN)):
                outside = edm.outside_process(seen, process)
                assert outside.tolist() == [not one for one in admitted]
    log = {}
    out = step(frame.assign(admitted_disability=[True, False]), 2026, log=log)
    assert out["di_event"].tolist() == ["award", "none"]
    assert log[2026]["people"].tolist() == [1]


@pytest.mark.parametrize("kind", [edm.EntrantDomainError, di.DIDomainError])
def test_an_error_survives_a_worker_process(kind):
    error = kind("ADMISSION_MISSING", "one newcomer")
    again = pickle.loads(pickle.dumps(error))
    assert type(again) is kind
    assert again.code == "ADMISSION_MISSING"
    assert str(again) == str(error) == "ADMISSION_MISSING: one newcomer"


def unsaid(kind, **columns):
    """A resident and somebody of 41 whose disability nobody recorded."""
    frame = two_people(**columns).assign(synthetic_entry=[False, True])
    frame["di_entitled"] = pd.Series([False, None], dtype=object)
    frame[ENTRY_KIND_COLUMN] = pd.Series([None, kind], dtype=object)
    return frame


def test_an_immigrant_held_outside_starts_as_not_entitled():
    frame = unsaid(ENTRY_KIND_IMMIGRANT)
    for seen in (frame, frame.assign(admitted_disability=False)):
        log = {}
        out = step(seen, 2026, log=log)
        assert out["di_event"].tolist() == ["award", "none"]
        assert out["di_entitled"].tolist() == [True, False]
        assert log[2026]["people"].tolist() == [1]
        assert not ENTRANCES["deaths"](seen)["di_entitled"].any()


@pytest.mark.parametrize("mark", [False, None])
@pytest.mark.parametrize("kind", [ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH])
def test_only_a_synthetic_row_starts_as_not_entitled(kind, mark):
    frame = unsaid(kind)
    frame["synthetic_entry"] = pd.Series([False, mark], dtype=object)
    for seen in (frame, frame.drop(columns="synthetic_entry")):
        for call in (lambda f: step(f, 2026, log={}), ENTRANCES["deaths"]):
            with pytest.raises(ValueError, match="without a DI state"):
                call(seen)


@pytest.mark.parametrize("entrance", ["awards", "deaths"])
@pytest.mark.parametrize(
    "kind", [ENTRY_KIND_IMMIGRANT, ENTRY_KIND_REALIZED_OPENER, None]
)
def test_whoever_is_let_in_says_whether_they_are_entitled(kind, entrance):
    frame = unsaid(kind).assign(admitted_disability=True)
    with pytest.raises(di.DIDomainError) as caught:
        ENTRANCES[entrance](frame)
    assert caught.value.code == "ENTITLEMENT_MISSING"
    assert str(caught.value).startswith("ENTITLEMENT_MISSING: 1 ")
    for said in (True, False):
        frame["di_entitled"] = [False, said]
        ENTRANCES[entrance](frame)


def test_the_refusal_counts_everybody_who_does_not_say():
    frame = unsaid(ENTRY_KIND_IMMIGRANT).assign(admitted_disability=True)
    more = frame.iloc[[1, 1]].assign(person_id=[3, 4])
    more[ENTRY_KIND_COLUMN] = [ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH]
    everybody = pd.concat([frame, more], ignore_index=True)
    with pytest.raises(di.DIDomainError, match="^ENTITLEMENT_MISSING: 2 "):
        step(everybody, 2026)


def test_a_birth_that_is_let_in_starts_as_not_entitled():
    frame = unsaid(ENTRY_KIND_BIRTH).assign(admitted_disability=True)
    assert not ENTRANCES["deaths"](frame)["di_entitled"].any()
    assert step(frame, 2026)["di_event"].tolist() == ["award", "award"]


def test_deaths_ask_for_an_admission_only_beside_a_missing_entitlement():
    frame = unsaid(ENTRY_KIND_IMMIGRANT)
    frame["admitted_disability"] = pd.array([pd.NA, pd.NA], "boolean")
    with pytest.raises(edm.EntrantDomainError) as caught:
        ENTRANCES["deaths"](frame)
    assert caught.value.code == "ADMISSION_MISSING"
    frame["di_entitled"] = [False, False]
    assert len(ENTRANCES["deaths"](frame)) == 2


def test_today_an_admission_in_a_later_year_finds_the_default():
    frame = unsaid(ENTRY_KIND_IMMIGRANT, sex="male")
    out = step(frame, 2026, incidence=0.0, log={})
    later = out.assign(year=2027, age=42, admitted_disability=True)
    assert step(later, 2027)["di_event"].tolist() == ["award", "award"]


def test_without_the_column_nothing_changes():
    draw = np.random.default_rng(754)
    kinds = [
        *(None, ENTRY_KIND_INCUMBENT, ENTRY_KIND_REALIZED_OPENER),
        *(ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH),
    ]
    size = 500
    kind = [kinds[k] for k in draw.integers(0, 5, size)]
    synthetic = draw.random(size) < 0.5
    marked = draw.random(size) < 0.2
    frame = pd.DataFrame(
        {
            ENTRY_KIND_COLUMN: pd.Series(kind, dtype=object),
            "synthetic_entry": synthetic,
            MARKER: marked,
        }
    )
    expected = [
        bool(m)
        or k in (ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH)
        or (bool(s) and k is None)
        for k, s, m in zip(kind, synthetic, marked, strict=True)
    ]
    assert edm.outside_process(frame, "disability").tolist() == expected
    # Another process's column is no column of this one.
    other = frame.assign(admitted_claiming=pd.NA)
    assert edm.outside_process(other, "disability").tolist() == expected


def test_a_missing_admission_means_nothing_on_other_rows():
    kinds = [None, ENTRY_KIND_INCUMBENT, ENTRY_KIND_REALIZED_OPENER, None]
    frame = pd.DataFrame(
        {
            ENTRY_KIND_COLUMN: pd.Series(kinds, dtype=object),
            "synthetic_entry": [False, False, True, False],
            MARKER: [False, False, False, True],
            "admitted_disability": pd.array([pd.NA] * 4, dtype="boolean"),
        }
    )
    assert edm.outside_process(frame, "disability").tolist() == [
        False,
        False,
        False,
        True,
    ]


# --- claiming --------------------------------------------------------------


def test_case_8_an_immigrant_on_disability_converts_and_stays_claimed():
    resident = people([1], 1990, year=2027)
    arrival = people(
        [9], 1963, year=2027, kind=ENTRY_KIND_IMMIGRANT, di_entitled=True
    )
    slices, _, _ = run(
        resident,
        2032,
        invented_rates(spec=EXPLICIT),
        {2028: arrival},
        claim=True,
    )
    seen = {}
    for frame in slices[1:]:
        row = frame[frame["person_id"] == 9].iloc[0]
        assert pd.isna(row["claim_age"])
        year = None if pd.isna(row["claim_year"]) else int(row["claim_year"])
        seen[int(row["year"])] = (bool(row["claimed"]), year)
    assert seen == {
        2028: (False, None),
        2029: (False, None),
        2030: (True, 2030),
        2031: (True, 2030),
        2032: (True, 2030),
    }


def test_an_immigrant_who_recovered_does_not_convert():
    slices, _, _ = run(
        people([1], 1990, year=2027),
        2032,
        invented_rates(recovery=1.0, spec=EXPLICIT),
        {
            2028: people(
                [9],
                1963,
                year=2027,
                kind=ENTRY_KIND_IMMIGRANT,
                di_entitled=True,
            )
        },
        claim=True,
    )
    seen = pd.concat(slices[1:])
    seen = seen[seen["person_id"] == 9]
    # Full retirement age is in 2030.
    assert seen["year"].tolist() == [2028, 2029, 2030, 2031, 2032]
    assert seen["di_event"].tolist() == ["recovery"] + ["none"] * 4
    assert seen["di_conversion_year"].isna().all()
    assert not seen["claimed"].astype(bool).any()


def test_the_adapter_holds_out_children_born_in_the_run():
    frame = pd.concat(
        [
            people([1], 1960, year=2026),
            people([2], 1960, year=2026, kind=ENTRY_KIND_BIRTH),
        ],
        ignore_index=True,
    )
    seen = []

    def claim(incumbents, context, rng):
        seen.extend(incumbents["person_id"])
        return incumbents.assign(
            claim_age=62, claimed=True, claim_year=2026, flag=True, count=4
        )

    out = edm.EntrantClaimingAdapter(claim)(
        frame, keyed_context([1, 2], year=2026), np.random.default_rng(0)
    )
    assert seen == [1]
    held = out[out["person_id"] == 2].iloc[0]
    assert not held["claimed"] and not held["flag"]
    assert pd.isna(held["count"]) and pd.isna(held["claim_age"])
    assert out["flag"].dtype == bool
    assert out["count"].dtype == "Int64"


@pytest.mark.parametrize(
    "columns",
    [
        {"claim_year": 2029, "claimed": True},
        {"claim_year": 2029, "claimed": False},
        {"claim_age": 62},
        {"di_conversion_year": 2031},
        {"di_conversion_year": pd.NA, "di_converted": True},
    ],
)
def test_a_claim_that_the_conversion_does_not_explain_is_refused(columns):
    frame = people(
        [9], 1963, year=2030, kind=ENTRY_KIND_IMMIGRANT, di_entitled=False
    ).assign(di_conversion_year=pd.array([2030], dtype="Int64"))
    frame = frame.assign(**columns)
    with pytest.raises(ValueError, match="excluded entrants have"):
        edm.EntrantClaimingAdapter(lambda *a: a[0])(
            frame, keyed_context([9], year=2030), np.random.default_rng(0)
        )


# --- weights and ages in the mortality step --------------------------------


class InventedModel:
    """Women of 80 in two groups, the light one at risk 2.5, the other at 1.

    As in ``DifferentialMortality``, the groups' chances keep the cell's
    deaths at 0.05 per person, counted in the model's own weights.
    """

    bands = SINGLE_YEAR_AGE_BANDS

    def __init__(self, weight_column):
        self.weight_column = weight_column

    def __call__(self, frame, context):
        weight = (
            np.ones(len(frame))
            if self.weight_column is None
            else frame[self.weight_column].to_numpy()
        )
        risk = np.where(frame["weight"] == 500.0, 2.5, 1.0)
        return 0.05 * risk * weight.sum() / (weight * risk).sum()


def women_of_80():
    frame = people([1, 2], 1945, year=2025, weight=[500.0, 2500.0])
    return pd.concat([frame], ignore_index=True)


def die(frame, model, *, weight_column="weight", rates=None, cells=None):
    return di.apply_di_aware_mortality(
        frame,
        keyed_context(frame["person_id"], year=2026),
        np.random.default_rng(0),
        population_model=model,
        rates=rates or invented_rates(),
        weight_column=weight_column,
        cell_log=cells,
    )


def test_case_5_the_model_and_the_step_count_with_one_weight():
    frame = women_of_80()
    with pytest.raises(di.DIDomainError) as error:
        die(frame, InventedModel(None))
    assert error.value.code == "MORTALITY_WEIGHTS_DIFFER"
    with pytest.raises(di.DIDomainError):
        die(frame, InventedModel("weight"), weight_column=None)
    cells = {}
    die(frame, InventedModel("weight"), cells=cells)
    deaths = cells[2026]["expected_deaths_population_model"]
    assert deaths.tolist() == [pytest.approx(150.0)]
    # The hand number of the mismatch: heads in the model, weight here.
    chances = InventedModel(None)(frame, None)
    assert (chances * frame["weight"]).sum() == pytest.approx(107.142857)


def test_weights_are_compared_only_where_the_step_nets_by_cell():
    total = invented_rates(
        spec=DIEntitlementSpec(non_di_mortality="population_total")
    )
    die(women_of_80(), InventedModel(None), rates=total)
    die(women_of_80(), flat_mortality(0.0))


def _footed(rates, footing) -> DIEntitlementRates:
    from dataclasses import replace

    return replace(rates, provenance={"population_reference_age": footing})


def test_case_7_the_ages_of_the_model_and_the_rates_must_agree():
    model = InventedModel("weight")
    model.age_footing = "last_birthday"
    with pytest.raises(di.DIDomainError) as error:
        die(women_of_80(), model)
    assert error.value.code == "AGE_FOOTINGS_DIFFER"
    die(women_of_80(), model, rates=_footed(invented_rates(), "last_birthday"))
    # The baseline's word counts where the model has none of its own.
    wrapped = InventedModel("weight")
    wrapped.baseline = model
    with pytest.raises(di.DIDomainError):
        die(women_of_80(), wrapped)
    wrapped.age_footing = "exact"
    die(women_of_80(), wrapped)
    with pytest.raises(di.DIDomainError):
        die(
            women_of_80(),
            InventedModel("weight"),
            rates=_footed(invented_rates(), "last_birthday"),
        )
    # Explicit death rates take no multiplier, so no base age is read.
    die(
        women_of_80(),
        model,
        rates=invented_rates(spec=DIEntitlementSpec(death_mode="explicit")),
    )


# --- the stock table ---------------------------------------------------------


def leaver():
    before = people(
        [1, 2], 1985, year=2025, weight=100.0, di_entitled=[True, False]
    )
    after = before.iloc[1:].assign(year=2026, age=41)
    return [before, after]


def test_case_6_an_emigrant_is_no_death():
    flows = di.di_stock_flow(
        leaver(),
        weight_column="weight",
        death_log=None,
        emigrants={2026: [1]},
    ).iloc[0]
    assert (flows["deaths"], flows["deaths_weighted"]) == (0, 0.0)
    assert (flows["emigrations"], flows["emigrations_weighted"]) == (1, 100.0)
    assert (flows["stock_start"], flows["stock_end"]) == (1, 0)
    # An empty death log agrees: nobody died.
    di.di_stock_flow(leaver(), death_log={}, emigrants={2026: {1}})


def test_an_emigrant_without_disability_is_not_in_the_table():
    before, after = leaver()
    both_left = [before, after.iloc[:0]]
    flows = di.di_stock_flow(
        both_left, death_log=None, emigrants={2026: [1, 2]}
    ).iloc[0]
    assert (flows["emigrations"], flows["deaths"]) == (1, 0)


def test_the_emigration_columns_exist_only_when_asked_for():
    plain = di.di_stock_flow(leaver(), death_log=None)
    assert plain["deaths"].tolist() == [1]
    assert not [name for name in plain if name.startswith("emigrations")]
    asked = di.di_stock_flow(leaver(), death_log=None, emigrants={})
    assert asked["emigrations"].tolist() == [0]
    assert asked["deaths"].tolist() == [1]


def test_nobody_dies_and_emigrates_in_one_year_or_leaves_and_stays():
    dead = pd.DataFrame({"person_id": [1], "di_entitled": [True]})
    with pytest.raises(ValueError, match="death log and among the emigrants"):
        di.di_stock_flow(
            leaver(), death_log={2026: dead}, emigrants={2026: [1]}
        )
    with pytest.raises(ValueError, match="still in the frame"):
        di.di_stock_flow(leaver(), death_log=None, emigrants={2026: [2]})


@pytest.mark.parametrize("bad", [True, 1.0, "1", None, 2**63], ids=repr)
def test_an_id_in_the_death_log_is_a_whole_number(bad):
    def flows(ids, entitled):
        dead = pd.DataFrame(
            {
                "person_id": pd.Series(ids, dtype=object),
                "di_entitled": entitled,
            }
        )
        return di.di_stock_flow(leaver(), death_log={2026: dead})

    assert flows([1], [True])["deaths"].tolist() == [1]
    # Also for a death that no flow of the table counts.
    for ids, entitled in (([bad], [True]), ([1, bad], [True, False])):
        with pytest.raises(edm.EntrantDomainError) as caught:
            flows(ids, entitled)
        assert caught.value.code == "PERSON_ID_INVALID"
        assert "death log of 2026: 1 person_id" in str(caught.value)
    with pytest.raises(edm.EntrantDomainError, match="PERSON_ID_TWICE"):
        flows([1, 1], [True, True])


def test_a_year_without_deaths_may_have_a_log_without_columns():
    before, _ = leaver()
    stayed = before.assign(year=2026, age=41, di_event=["continuing", "none"])
    for emigrants in (None, {2026: []}):
        flows = di.di_stock_flow(
            [before, stayed],
            death_log={2026: pd.DataFrame()},
            emigrants=emigrants,
        )
        assert flows["deaths"].tolist() == [0]


def test_the_stock_table_asks_for_the_death_log_by_name():
    with pytest.raises(TypeError, match="death_log"):
        di.di_stock_flow(leaver())


# --- what the frames may hold -------------------------------------------------

BAD_IDS = [
    True,
    1.0,
    "1",
    None,
    np.nan,
    pd.NA,
    " ",
    np.timedelta64(1, "D"),
    2**63,
]


def with_ids(frame, ids):
    return frame.assign(
        person_id=pd.Series(ids, index=frame.index, dtype=object)
    )


def two_people(**columns):
    return people([1, 2], 1985, year=2026, **columns)


#: Every function that takes a frame of people, on a frame of two.
ENTRANCES = {
    "opening": lambda f: di.prepare_opening_di_state(
        f, rates=invented_rates(), fra_schedule=invented_fra
    ),
    "awards": lambda f: di.apply_di_entitlement(
        f,
        keyed_context([1, 2], year=2026),
        np.random.default_rng(0),
        rates=invented_rates(),
        fra_schedule=invented_fra,
    ),
    "deaths": lambda f: di.apply_di_aware_mortality(
        f,
        keyed_context([1, 2], year=2027),
        np.random.default_rng(0),
        population_model=flat_mortality(0.0),
        rates=invented_rates(),
        weight_column=None,
    ),
    "stock": lambda f: di.di_stock_flow([f], death_log=None),
    "ids": edm.excluded_disability_ids,
    "ids of a kind": lambda f: edm.excluded_disability_ids(
        f, entry_kinds=(ENTRY_KIND_BIRTH,)
    ),
    "claims": lambda f: edm.EntrantClaimingAdapter(lambda x, *_: x)(
        f, keyed_context([1, 2], year=2026), np.random.default_rng(0)
    ),
}


@pytest.mark.parametrize("entrance", ENTRANCES)
@pytest.mark.parametrize("bad", BAD_IDS, ids=repr)
def test_an_id_is_a_whole_number(entrance, bad):
    with pytest.raises(edm.EntrantDomainError) as caught:
        ENTRANCES[entrance](with_ids(two_people(), [7031, bad]))
    assert caught.value.code == "PERSON_ID_INVALID"
    assert ": 1 person_id value(s)" in str(caught.value)
    assert "7031" not in str(caught.value)


@pytest.mark.parametrize("entrance", ENTRANCES)
@pytest.mark.parametrize("dtype", ["uint64", "UInt64"])
def test_an_unsigned_id_above_the_signed_range_is_refused(entrance, dtype):
    frame = two_people()
    for ids in ([7031, 2**63], [2**64 - 1, 7031]):
        with pytest.raises(edm.EntrantDomainError) as caught:
            ENTRANCES[entrance](
                frame.assign(person_id=pd.array(ids, dtype=dtype))
            )
        assert caught.value.code == "PERSON_ID_INVALID"
        assert ": 1 person_id value(s)" in str(caught.value)


@pytest.mark.parametrize("dtype", ["uint64", "UInt64", object])
def test_the_highest_signed_id_is_taken(dtype):
    frame = two_people()
    ids = pd.Series([1, 2**63 - 1], dtype=dtype)
    out = di.prepare_opening_di_state(
        frame.assign(person_id=ids),
        rates=invented_rates(),
        fra_schedule=invented_fra,
    )
    assert out["person_id"].tolist() == [1, 2**63 - 1]


@pytest.mark.parametrize("entrance", ENTRANCES)
def test_nobody_stands_twice(entrance):
    with pytest.raises(edm.EntrantDomainError) as caught:
        ENTRANCES[entrance](with_ids(two_people(), [7031, 7031]))
    assert caught.value.code == "PERSON_ID_TWICE"
    assert "7031" not in str(caught.value)


@pytest.mark.parametrize("dtype", ["int32", "Int64", "uint64", object])
def test_whole_ids_of_every_kind_are_taken(dtype):
    for entrance in ENTRANCES.values():
        frame = two_people()
        entrance(frame.assign(person_id=frame["person_id"].astype(dtype)))


@pytest.mark.parametrize("column", ["birth_year", "birth_month", "year"])
@pytest.mark.parametrize(
    "bad", [0.5, True, "3", np.timedelta64(3, "D"), np.inf, None], ids=repr
)
@pytest.mark.parametrize("entrance", ["opening", "awards", "deaths"])
def test_a_date_is_no_fraction_text_or_boolean(entrance, column, bad):
    frame = two_people(birth_month=3).drop(columns="age")
    good = int(frame[column].iloc[0])
    if entrance == "deaths" and column == "birth_month":
        return  # deaths don't ask for the month
    value = good + bad if bad == 0.5 else bad
    frame[column] = pd.Series([good, value], dtype=object)
    with pytest.raises(ValueError, match=column):
        ENTRANCES[entrance](frame)


def test_an_award_or_conversion_year_is_no_fraction():
    for column in ("di_award_year", "di_conversion_year", "di_recovery_year"):
        for bad in (2020.5, True, "2020"):
            frame = two_people()
            frame[column] = pd.Series([bad, None], dtype=object)
            for entrance in ("opening", "awards"):
                with pytest.raises(ValueError, match=column):
                    ENTRANCES[entrance](frame)


def test_the_retirement_age_is_whole_months():
    for bad in (799.5, "800", np.nan, True):
        with pytest.raises(ValueError, match="FRA"):
            di.fra_attainment_year(np.array([1960]), lambda year, b=bad: b)
    with pytest.raises(ValueError, match="birth_month"):
        di.fra_attainment_year(
            np.array([1960]), invented_fra, birth_month=np.array([6.5])
        )
    hidden = np.ma.array([1960, 1961], mask=[False, True])
    with pytest.raises(ValueError, match="birth_year"):
        di.fra_attainment_year(hidden, invented_fra)


def test_a_text_is_no_disability_beside_a_newborn():
    frame = two_people()
    frame["di_entitled"] = pd.Series(["False", None], dtype=object)
    frame["synthetic_entry"] = [False, True]
    frame[ENTRY_KIND_COLUMN] = [None, ENTRY_KIND_BIRTH]
    for entrance in ("awards", "deaths"):
        with pytest.raises(ValueError, match="di_entitled"):
            ENTRANCES[entrance](frame)
    frame["di_entitled"] = pd.Series([False, None], dtype=object)
    frame["synthetic_entry"] = pd.Series([False, "False"], dtype=object)
    for entrance in ("awards", "deaths"):
        with pytest.raises(ValueError, match="synthetic_entry"):
            ENTRANCES[entrance](frame)


@pytest.mark.parametrize("bad", [np.nan, np.inf, -1.0, "1", True, None])
def test_a_weight_is_a_finite_number(bad):
    weight = pd.Series([1.0, bad], dtype=object)
    frame = two_people(kind=ENTRY_KIND_IMMIGRANT).assign(weight=weight)
    entitled = frame.assign(di_entitled=True, di_event="continuing")
    calls = [
        lambda: step(frame, 2026, log={}),
        lambda: di.di_stock_flow(
            [entitled, entitled.assign(year=2027)],
            weight_column="weight",
            death_log=None,
        ),
        lambda: di.di_prevalence(
            entitled, age_groups=[("all", 0, None)], weight_column="weight"
        ),
        lambda: deaths_by_weight(frame),
    ]
    for call in calls:
        with pytest.raises(ValueError, match="weight"):
            call()


def deaths_by_weight(frame):
    return di.apply_di_aware_mortality(
        frame,
        keyed_context([1, 2], year=2027),
        np.random.default_rng(0),
        population_model=flat_mortality(0.0),
        rates=invented_rates(),
        weight_column="weight",
    )


def test_the_log_asks_for_weights_in_its_own_name():
    frame = two_people(kind=ENTRY_KIND_IMMIGRANT).drop(columns="weight")
    with pytest.raises(ValueError, match="outside_log is missing .*weight"):
        step(frame, 2026, log={})


@pytest.mark.parametrize(
    "chances",
    [
        np.ma.array([0.1, 0.9], mask=[False, True]),
        [True, False],
        ["0.1", "0.2"],
        pd.array([0.1, None], dtype="Float64"),
        [np.nan, 0.1],
    ],
    ids=["mask", "boolean", "text", "missing", "nan"],
)
def test_a_chance_of_death_is_a_number_that_is_there(chances):
    with pytest.raises(ValueError, match="population mortality"):
        di.apply_di_aware_mortality(
            two_people(),
            keyed_context([1, 2], year=2027),
            np.random.default_rng(0),
            population_model=lambda frame, context: chances,
            rates=invented_rates(spec=EXPLICIT),
        )


def test_prevalence_reads_no_unknown_sex_age_or_state():
    groups = [("20-61", 20, 61), ("62+", 62, None)]
    frame = people(
        [1, 2, 3],
        [1965, 1964, 1964],
        year=2026,
        di_entitled=True,
        weight=[1.0, 3.0, 0.0],
    )
    table = di.di_prevalence(frame, age_groups=groups, weight_column="weight")
    women = table[table["sex"] == "female"]
    assert women["count"].tolist() == [1, 2]
    assert women["share_of_sex_stock"].tolist() == [0.25, 0.75]
    for column, bad in (
        ("sex", "Female"),
        ("age", 61.5),
        ("di_entitled", np.nan),
    ):
        spoiled = frame.assign(
            **{column: frame[column].astype(object)}
        ).reset_index(drop=True)
        spoiled.loc[0, column] = bad
        with pytest.raises(ValueError, match=column):
            di.di_prevalence(spoiled, age_groups=groups)


# --- the stock table's years and people --------------------------------------


def test_the_stock_table_takes_consecutive_years():
    before, after = leaver()
    with pytest.raises(ValueError, match="consecutive"):
        di.di_stock_flow([before, after.assign(year=2027)], death_log=None)
    with pytest.raises(ValueError, match="consecutive"):
        di.di_stock_flow([after, before], death_log=None)
    mixed_years = before.assign(year=[2025, 2026])
    with pytest.raises(ValueError, match="one year"):
        di.di_stock_flow([mixed_years, after], death_log=None)


def test_years_without_anybody_keep_counting():
    before, after = leaver()
    nobody = after.iloc[:0]
    flows = di.di_stock_flow([before, nobody, nobody], death_log=None)
    assert flows["year"].tolist() == [2026, 2027]
    assert flows["deaths"].tolist() == [1, 0]
    with pytest.raises(ValueError, match="which year"):
        di.di_stock_flow([nobody, nobody], death_log=None)
    assert di.di_stock_flow([], death_log=None).empty


def test_a_missing_disability_state_is_no_disability():
    before, after = leaver()
    unsure = before.assign(di_entitled=pd.Series([True, np.nan], dtype=object))
    with pytest.raises(ValueError, match="di_entitled"):
        di.di_stock_flow([unsure, after], death_log=None)
    unsure = after.assign(di_entitled=pd.Series([np.nan], index=after.index))
    with pytest.raises(ValueError, match="di_entitled"):
        di.di_stock_flow([before, unsure], death_log=None)


@pytest.mark.parametrize("bad", [["1"], [1.0], [True], [None], "1"], ids=repr)
def test_an_emigrant_who_matches_nobody_by_kind_is_refused(bad):
    # "1" would match nobody, and person 1 would count as a death.
    with pytest.raises(ValueError, match="emigrants"):
        di.di_stock_flow(leaver(), death_log=None, emigrants={2026: bad})


def test_the_years_of_emigrants_are_numbers():
    with pytest.raises(ValueError, match="years of emigrants"):
        di.di_stock_flow(leaver(), death_log=None, emigrants={"2026": [1]})
    once = {2026: iter([1])}
    flows = di.di_stock_flow(leaver(), death_log=None, emigrants=once)
    assert flows["emigrations"].tolist() == [1]


# --- the adapter and the inventory -------------------------------------------


def beside_a_newcomer():
    frame = pd.concat(
        [
            people([3], 1960, year=2026),
            people([1], 1961, year=2026),
            people([2], 1960, year=2026, kind=ENTRY_KIND_IMMIGRANT),
        ],
        ignore_index=True,
    )
    return frame.assign(asked=pd.array([True, False, pd.NA], "boolean"))


def adapt(step, frame):
    return edm.EntrantClaimingAdapter(step)(
        frame, keyed_context([1, 2, 3], year=2026), np.random.default_rng(0)
    )


def test_a_step_that_sorts_its_rows_writes_no_other_column():
    for back in (
        lambda f, *_: f,
        lambda f, *_: f.sort_values("person_id"),
        lambda f, *_: f.sort_values("person_id").reset_index(drop=True),
    ):
        out = adapt(back, beside_a_newcomer())
        assert out["person_id"].tolist() == [1, 2, 3]
        assert out["asked"].isna().tolist() == [False, True, False]


def test_a_step_that_loses_or_changes_somebody_is_refused():
    frame = beside_a_newcomer()
    for wrong in (
        lambda f, *_: f.iloc[1:],
        lambda f, *_: f.assign(person_id=[8, 9]),
    ):
        with pytest.raises(ValueError, match="other people"):
            adapt(wrong, frame)
    with pytest.raises(edm.EntrantDomainError, match="PERSON_ID_TWICE"):
        adapt(lambda f, *_: f.assign(person_id=3), frame)


def test_a_lost_resident_is_missed_also_if_nobody_is_held_out():
    residents = beside_a_newcomer().iloc[:2]
    for wrong, count in (
        (lambda f, *_: f.iloc[1:], "1 lost, 0 added"),
        (lambda f, *_: f.iloc[:0], "2 lost, 0 added"),
        (lambda f, *_: f.assign(person_id=[3, 9]), "1 lost, 1 added"),
        (
            lambda f, *_: pd.concat([f, f.iloc[:1].assign(person_id=9)]),
            "0 lost, 1 added",
        ),
    ):
        for frame in (residents, beside_a_newcomer()):
            with pytest.raises(edm.EntrantDomainError) as caught:
                adapt(wrong, frame)
            assert caught.value.code == "PEOPLE_CHANGED"
            assert str(caught.value).endswith(count)
    with pytest.raises(edm.EntrantDomainError, match="PERSON_ID_TWICE"):
        adapt(lambda f, *_: f.assign(person_id=3), residents)
    turned = adapt(lambda f, *_: f.iloc[::-1], residents)
    pd.testing.assert_frame_equal(turned, residents.iloc[::-1])
    nobody = residents.iloc[:0]
    assert adapt(lambda f, *_: f, nobody).empty


def ask(frame, *_):
    return frame.assign(asked=True, amount=3)


def test_what_somebody_held_out_brings_into_a_written_column_is_refused():
    frame = beside_a_newcomer().assign(asked=False, amount=4)
    for column, brought, allowed in (
        ("asked", True, "false or missing"),
        ("asked", 0, "false or missing"),
        ("amount", 5, "missing"),
        ("amount", 0, "missing"),
        ("amount", False, "missing"),
    ):
        fine = {"asked": False, "amount": None}
        for name, value in (fine | {column: brought}).items():
            frame[name] = pd.Series(
                [*frame[name].tolist()[:2], value], dtype=object
            )
        kept = frame.copy(deep=True)
        with pytest.raises(edm.EntrantDomainError) as caught:
            adapt(ask, frame)
        assert caught.value.code == "HELD_OUT_VALUE"
        assert f"writes {column!r}, and 1 excluded" in str(caught.value)
        assert str(caught.value).endswith(f"must be {allowed}")
        pd.testing.assert_frame_equal(frame, kept)


def test_a_step_that_only_fills_a_gap_writes_the_column():
    frame = beside_a_newcomer()
    more = frame.iloc[[2]].assign(person_id=4)
    frame = pd.concat([frame, more], ignore_index=True)
    frame["amount"] = pd.array([4, pd.NA, 5, 6], "Int64")
    frame["day"] = pd.to_datetime(["2026-01-02", None, None, None])

    def fill(seen, *_):
        day = seen["day"].fillna(pd.Timestamp("2026-03-04"))
        return seen.assign(amount=seen["amount"].fillna(3), day=day)

    with pytest.raises(edm.EntrantDomainError) as caught:
        adapt(fill, frame)
    assert "writes 'amount', and 2 excluded" in str(caught.value)
    frame["amount"] = pd.array([4, pd.NA, pd.NA, pd.NA], "Int64")
    out = adapt(fill, frame).set_index("person_id")
    assert out["amount"].dropna().to_dict() == {1: 3, 3: 4}
    assert out["day"].isna().tolist() == [False, True, False, True]


@pytest.mark.parametrize("asked", [False, None])
@pytest.mark.parametrize("dtype", ["boolean", object])
def test_false_or_missing_may_stand_in_a_written_column(asked, dtype):
    frame = beside_a_newcomer()
    frame["asked"] = pd.Series([False, False, asked], dtype=dtype)
    frame["amount"] = pd.array([4, 4, pd.NA], "Int64")
    out = adapt(ask, frame).set_index("person_id")
    assert out["asked"].tolist() == [True, False, True]
    assert out["amount"].isna().tolist() == [False, True, False]


def test_booleans_are_known_by_their_values_where_the_type_says_nothing():
    def blur(frame, *_):
        said = pd.Series([True, None], index=frame.index, dtype=object)
        return frame.assign(asked=said, added=said)

    def clear(frame, *_):
        none = pd.Series([None, None], index=frame.index, dtype=object)
        return frame.assign(asked=none)

    for brought in (False, None):
        frame = beside_a_newcomer()
        frame["asked"] = pd.Series([False, False, brought], dtype=object)
        out = adapt(blur, frame).set_index("person_id")
        for column in ("asked", "added"):
            assert out[column].isna().tolist() == [True, False, False]
            assert out[column].tolist()[1:] == [False, True]
        # The step empties the column; what stood there says what it holds.
        emptied = adapt(clear, frame).set_index("person_id")
        assert emptied["asked"].isna().tolist() == [True, False, True]
        assert not emptied["asked"].loc[2]


def _numpy_gap(frame):
    """Clear person 3 only; NumPy makes 0.0, 1.0 and NaN of the column."""
    kept = frame["asked"].to_numpy(dtype=float, na_value=np.nan)
    return np.where(frame["person_id"] == 3, np.nan, kept)


CLEARINGS = {
    "nan": lambda frame: np.nan,
    "None": lambda frame: None,
    "NA": lambda frame: pd.NA,
    "object": lambda frame: pd.Series(np.nan, frame.index, dtype=object),
    "nullable": lambda frame: pd.Series(pd.NA, frame.index, dtype="boolean"),
    "one of two": _numpy_gap,
    "where": lambda frame: frame["asked"].where(frame["person_id"] != 3),
}


@pytest.mark.parametrize("clearing", CLEARINGS)
@pytest.mark.parametrize(
    ("dtype", "brought"),
    [
        (bool, False),
        ("boolean", False),
        ("boolean", None),
        (object, False),
        (object, None),
    ],
)
@pytest.mark.parametrize("turn", [1, -1])
def test_a_flag_that_the_step_clears_is_a_flag_next_year(
    clearing, dtype, brought, turn
):
    def clear(frame, *_):
        return frame.assign(asked=CLEARINGS[clearing](frame))

    frame = beside_a_newcomer()
    frame["asked"] = pd.Series([False, True, brought], dtype=dtype)
    frame = frame.iloc[::turn]
    for _ in range(2):
        frame = adapt(clear, frame)
        assert frame["asked"].dtype == "boolean"
        said = frame.set_index("person_id")["asked"]
        assert pd.isna(said[3])
        if clearing in ("one of two", "where"):
            assert said[1]
        else:
            assert pd.isna(said[1])
        assert said[2] is not pd.NA and not said[2]
        frame = adapt(ask, frame)
        assert frame["asked"].tolist() == [True, False, True]


@pytest.mark.parametrize("dtype", [bool, "boolean", object])
@pytest.mark.parametrize("number", [float, "Float64", int, "Int64"])
def test_a_step_that_only_makes_numbers_of_flags_stops_no_later_year(
    dtype, number
):
    frame = beside_a_newcomer()
    frame["asked"] = pd.Series([False, True, False], dtype=dtype)
    frame = adapt(
        lambda f, *_: f.assign(asked=f["asked"].astype(number)), frame
    )
    assert frame["asked"].tolist() == [True, False, False]
    assert adapt(ask, frame)["asked"].tolist() == [True, False, True]


def test_a_flag_that_no_step_clears_keeps_its_type():
    frame = beside_a_newcomer()
    frame["asked"] = [False, True, False]
    for _ in range(3):
        frame = adapt(lambda f, *_: f.assign(asked=~f["asked"]), frame)
        assert frame["asked"].dtype == bool
        assert not frame.set_index("person_id")["asked"].loc[2]


def test_a_cleared_claim_and_a_new_flag_with_a_gap_are_nullable_too():
    def clear(frame, *_):
        new = pd.Series([True, None], index=frame.index, dtype=object)
        return frame.assign(claimed=np.nan, added=new)

    out = adapt(clear, beside_a_newcomer().assign(claimed=False))
    for column in ("claimed", "added"):
        assert out[column].dtype == "boolean"
        assert not out.set_index("person_id")[column].loc[2]
    again = adapt(lambda f, *_: f.assign(claimed=True, added=True), out)
    for column in ("claimed", "added"):
        assert again[column].tolist() == [True, False, True]


def test_a_number_beside_a_gap_makes_no_flag():
    def count(frame, *_):
        return frame.assign(asked=[3.0, np.nan])

    frame = beside_a_newcomer()
    out = adapt(count, frame).set_index("person_id")
    assert pd.isna(out["asked"].loc[2])
    frame["asked"] = [False, True, False]
    with pytest.raises(edm.EntrantDomainError, match="must be missing"):
        adapt(count, frame)


def test_a_column_of_booleans_and_numbers_is_no_column_of_booleans():
    def mix(frame, *_):
        said = pd.Series([True, 3], index=frame.index, dtype=object)
        return frame.assign(asked=said, added=said)

    frame = beside_a_newcomer()
    out = adapt(mix, frame).set_index("person_id")
    assert out[["asked", "added"]].loc[2].isna().all()
    frame["asked"] = pd.Series([False, False, False], dtype=object)
    with pytest.raises(edm.EntrantDomainError, match="must be missing"):
        adapt(mix, frame)


def test_an_earlier_conversion_stays_claimed_while_residents_claim():
    years = pd.array([pd.NA, pd.NA, 2025], "Int64")
    frame = beside_a_newcomer().assign(
        claimed=[False, False, True],
        claim_year=years,
        di_conversion_year=years,
    )
    out = adapt(lambda f, *_: f.assign(claimed=True, claim_year=2026), frame)
    assert out["claimed"].tolist() == [True, True, True]
    assert out["claim_year"].tolist() == [2026, 2025, 2026]


def test_a_column_that_the_step_leaves_alone_may_hold_anything():
    def types_only(frame, *_):
        return frame.assign(amount=frame["amount"].astype(float))

    frame = beside_a_newcomer().assign(asked=True, amount=[4, 4, 5])
    for back in (lambda f, *_: f, types_only):
        out = adapt(back, frame)
        assert out["asked"].tolist() == [True] * 3
        assert out["amount"].tolist() == [4, 5, 4]


def test_a_second_year_takes_the_adapters_own_output():
    seen = beside_a_newcomer().drop(columns="asked")
    for year, amount in ((2026, 3), (2027, 4), (2028, 5)):

        def claim(frame, context, rng, year=year, amount=amount):
            return frame.assign(
                claim_age=62,
                claimed=True,
                claim_year=2026,
                asked=year != 2027,
                amount=amount,
                note=str(year),
            )

        seen = adapt(claim, seen.assign(year=year))
        held = seen[seen["person_id"] == 2].iloc[0]
        assert not held["claimed"] and not held["asked"]
        assert held[["claim_age", "claim_year", "amount", "note"]].isna().all()
        others = seen[seen["person_id"] != 2]
        assert others["amount"].tolist() == [amount, amount]


def test_the_adapter_leaves_the_callers_frame_alone():
    def spoil(frame, *_):
        frame["asked"] = True
        return frame

    for frame in (beside_a_newcomer(), beside_a_newcomer().iloc[:2]):
        kept = frame.copy(deep=True)
        adapt(spoil, frame)
        pd.testing.assert_frame_equal(frame, kept)


@pytest.mark.parametrize("bad", [2026.5, "2026", True])
def test_a_claim_year_held_out_is_a_whole_number(bad):
    for column in ("di_conversion_year", "claim_year"):
        frame = beside_a_newcomer()
        frame[column] = pd.Series([None, None, bad], dtype=object)
        with pytest.raises(ValueError, match=column):
            adapt(lambda f, *_: f, frame)


def test_the_inventory_counts_people_born_in_the_run_where_they_stay_out():
    frame = newcomers().iloc[:3]
    record = edm.exclusion_report(frame).as_dict()
    assert record["n_entrants"] == 1
    excluded = record["excluded_domains"]
    assert {name: row["n_excluded"] for name, row in excluded.items()} == {
        "fertility_risk": 1,
        "claiming_eligibility": 2,
        "disability_panel": 2,
        "earnings_domain": 2,
    }
    claims = excluded["claiming_eligibility"]
    assert claims["n_would_have_drawn_a_claim_age"] == 2
    assert excluded["earnings_domain"]["n_checked_out_of_domain"] == 2
    let_in = edm.exclusion_report(frame.assign(admitted_claiming=True))
    assert let_in.excluded["claiming_eligibility"]["n_excluded"] == 0


def test_the_inventory_says_what_it_cannot_count():
    frame = newcomers().iloc[:3]
    for seen in (
        frame.drop(columns="age"),
        frame.assign(age=pd.array([66, pd.NA, 66], "Int64")),
    ):
        excluded = edm.exclusion_report(seen).excluded
        claims = excluded["claiming_eligibility"]
        assert claims["n_would_have_drawn_a_claim_age"] is None
        assert "an unknown number of entrant rows" in claims["counterfactual"]
        assert excluded["fertility_risk"]["n_would_have_been_at_risk"] is None
    excluded = edm.exclusion_report(frame.drop(columns="sex")).excluded
    assert excluded["fertility_risk"]["n_would_have_been_at_risk"] is None


def test_nobody_born_in_the_run_is_inside_the_earnings_domain():
    frame = newcomers().iloc[:3].assign(person_id=[7031, 7032, 7033])
    column = edm.EARNINGS_DOMAIN_COLUMN
    frame[column] = [True, False, True]
    with pytest.raises(ValueError, match="^1 .*fitted earnings") as caught:
        edm.assert_entrants_out_of_earnings_domain(frame)
    assert "7033" not in str(caught.value)
    frame[column] = pd.Series([True, False, "False"], dtype=object)
    with pytest.raises(ValueError, match=column):
        edm.assert_entrants_out_of_earnings_domain(frame)
    frame[column] = [True, False, False]
    assert edm.assert_entrants_out_of_earnings_domain(frame) == 2


def test_one_name_is_no_list_of_benefit_columns():
    frame = newcomers().iloc[:3].assign(aime=100.0)
    with pytest.raises(ValueError, match="collection"):
        edm.suppress_entrant_benefit_outputs(frame, columns="aime")
    out = edm.suppress_entrant_benefit_outputs(frame, columns=["aime"])
    assert out["aime"].isna().tolist() == [False, True, False]


def test_a_process_that_is_no_word_is_refused():
    with pytest.raises(ValueError, match="process"):
        edm.outside_process(newcomers(), ["disability"])


# --- born on the 1st of a month ----------------------------------------------

#: Full retirement ages by year of birth, 42 USC 416(l), in months.
BY_LAW = {
    1954: 792,
    1955: 794,
    1956: 796,
    1957: 798,
    1958: 800,
    1959: 802,
    1960: 804,
}


def by_law(birth_year):
    return BY_LAW[birth_year]


def attained(year, month, day, **options):
    return di.fra_attainment_year(
        np.array([year]),
        by_law,
        birth_month=None if month is None else np.array([month]),
        birth_day=pd.Series([day], dtype=object),
        **options,
    ).tolist()


@pytest.mark.parametrize(
    ("born", "year"),
    [
        ((1958, 5, 1), 2024),  # April 1958 and 66 years 8 months
        ((1958, 5, 2), 2025),
        ((1958, 5, 31), 2025),
        ((1960, 1, 1), 2026),  # December 1959 and 66 years 10 months
        ((1960, 1, 2), 2027),
        ((1955, 1, 1), 2020),  # December 1954 and 66 years, not 66 and 2
        ((1955, 1, 2), 2021),
        ((1957, 7, 1), 2023),
        ((1957, 7, 2), 2024),
        ((1958, 12, 1), 2025),
    ],
)
def test_somebody_born_on_the_1st_counts_as_born_the_month_before(born, year):
    assert attained(*born) == [year]


def test_every_birthday_from_1955_to_1960_agrees_with_the_calendar():
    # The day before the birthday, and from there the months of that year.
    born = pd.date_range("1955-01-01", "1960-12-31")
    eve = born - pd.Timedelta(days=1)
    months = eve.month - 1 + eve.year.map(BY_LAW)
    year = di.fra_attainment_year(
        born.year.to_numpy(),
        by_law,
        birth_month=born.month.to_numpy(),
        birth_day=born.day.to_numpy(),
    )
    assert year.tolist() == (eve.year + months // 12).tolist()


def test_a_missing_day_is_refused_only_beside_a_known_month():
    with pytest.raises(di.DIDomainError) as caught:
        attained(1958, 5, None)
    assert caught.value.code == "BIRTH_DAY_MISSING"
    assert str(caught.value).startswith("BIRTH_DAY_MISSING: 1 row(s)")
    # The month is assumed to be July: 66 years 6 months later is January.
    assert attained(1957, None, None) == [2024]
    assert attained(1957, None, 2) == [2024]
    assert attained(1957, None, 1) == [2023]
    assert attained(1955, None, 1, assumed_birth_month=1) == [2020]


@pytest.mark.parametrize("bad", [0, 32, 1.5, "1", True])
def test_a_day_is_a_whole_number_up_to_31(bad):
    with pytest.raises(ValueError, match="birth_day"):
        attained(1958, 5, bad)


def born_in_may(year, **columns):
    """Two women born on 1 and 2 May 1958, and one born on 1 January 1960."""
    frame = pd.DataFrame(
        {
            "person_id": [1, 2, 3],
            "year": year,
            "sex": "female",
            "birth_year": [1958, 1958, 1960],
            "birth_month": [5, 5, 1],
            "birth_day": [1, 2, 1],
        }
    )
    return frame.assign(**columns)


def opened(frame):
    return di.prepare_opening_di_state(
        frame, rates=invented_rates(), fra_schedule=by_law
    )


def awards_by_law(frame, year):
    return di.apply_di_entitlement(
        frame.assign(year=year),
        keyed_context([1, 2, 3], year=year),
        np.random.default_rng(0),
        rates=invented_rates(incidence=1.0),
        fra_schedule=by_law,
    )


def test_the_step_converts_in_the_year_that_the_day_gives():
    seen = opened(born_in_may(2023, di_entitled=True))
    events = {}
    for year in (2024, 2025, 2026):
        seen = awards_by_law(seen, year)
        events[year] = seen["di_event"].tolist()
    assert events == {
        2024: ["conversion", "continuing", "continuing"],
        2025: ["none", "conversion", "continuing"],
        2026: ["none", "none", "conversion"],
    }
    seen = opened(
        born_in_may(2023, di_entitled=True).drop(columns="birth_day")
    )
    for year in (2024, 2025, 2026):
        seen = awards_by_law(seen, year)
    assert seen["di_conversion_year"].isna().tolist() == [False, False, True]
    assert seen["di_conversion_year"].tolist()[:2] == [2025, 2025]


def test_nobody_gets_an_award_in_the_year_that_the_day_gives():
    out = awards_by_law(opened(born_in_may(2023, di_entitled=False)), 2024)
    assert out["di_event"].tolist() == ["none", "award", "award"]
    # Born on 1 January 1960: ages count from 1960, not from the day before.
    assert out["di_award_age"].tolist()[1:] == [66, 64]


def test_the_step_and_the_opening_refuse_a_missing_day_by_name():
    frame = born_in_may(2023, di_entitled=False)
    gap = pd.array([1, None, None], "Int64")
    for call in (
        lambda: opened(frame.assign(birth_day=gap)),
        lambda: awards_by_law(opened(frame).assign(birth_day=gap), 2024),
    ):
        with pytest.raises(di.DIDomainError, match="^BIRTH_DAY_MISSING: 2 "):
            call()
    no_month = frame.assign(birth_day=gap).drop(columns="birth_month")
    awards_by_law(opened(no_month), 2024)


def test_an_opening_conversion_is_checked_against_the_day():
    frame = born_in_may(2024, di_entitled=False).iloc[:2]
    converted = pd.array([2024, 2024], "Int64")
    with pytest.raises(ValueError, match="^1 opening conversion"):
        opened(frame.assign(di_conversion_year=converted))
    unsure = frame.drop(columns="birth_day")
    out = opened(unsure.assign(di_conversion_year=converted))
    assert out["di_conversion_year"].tolist() == [2024, 2024]
    # A day without a month: she may be born early in the year.
    day_only = frame.drop(columns="birth_month")
    out = opened(day_only.assign(di_conversion_year=converted))
    assert out["di_conversion_year"].tolist() == [2024, 2024]
    # Born on 1 January 1955: 66 years after December 1954.
    first = frame.iloc[:1].assign(
        birth_year=1955, birth_month=1, di_conversion_year=2020
    )
    assert opened(first)["di_conversion_year"].tolist() == [2020]


def converted(birth_year, conversion_year, year=2030, **birthday):
    """People who converted at some time before ``year``."""
    return pd.DataFrame(
        {
            "person_id": range(1, len(birth_year) + 1),
            "year": year,
            "sex": "female",
            "birth_year": birth_year,
            "di_entitled": False,
            "di_conversion_year": pd.array(conversion_year, dtype="Int64"),
            **birthday,
        }
    )


def refused(frame):
    """How many conversions the opening refuses, and how many the step."""
    good = opened(frame.assign(di_conversion_year=pd.NA))
    good["di_conversion_year"] = frame["di_conversion_year"]
    counts = []
    for call, label in (
        (lambda: opened(frame), "opening conversion"),
        (lambda: awards_by_law(good, 2031), "conversion"),
    ):
        try:
            call()
        except ValueError as error:
            count, _, rest = str(error).partition(" ")
            assert rest.startswith(f"{label} years precede the earliest")
            counts.append(int(count))
        else:
            counts.append(0)
    return counts


@pytest.mark.parametrize(
    ("birth_year", "day", "earliest"),
    [
        (1960, 1, 2026),  # December 1959 and 66 years 10 months
        (1960, 2, 2027),
        (1955, 1, 2020),  # December 1954 and 66 years
        (1955, 2, 2021),
        (1960, None, 2026),
        (1955, None, 2020),
    ],
)
def test_a_known_day_moves_the_earliest_conversion(birth_year, day, earliest):
    days = pd.array([day], dtype="Int64")
    for year, count in ((earliest - 1, 1), (earliest, 0), (earliest + 1, 0)):
        frame = converted([birth_year], [year], birth_day=days)
        assert refused(frame) == [count, count]
    if day is None:
        no_column = converted([birth_year], [earliest])
        assert refused(no_column) == [0, 0]
        no_column["di_conversion_year"] -= 1
        assert refused(no_column) == [1, 1]


@pytest.mark.parametrize("turn", [1, -1])
def test_days_known_and_unknown_stand_side_by_side(turn):
    frame = converted(
        [1960, 1960, 1960, 1955],
        [2026, 2026, 2026, 2020],
        birth_day=pd.array([1, 2, None, 1], dtype="Int64"),
    ).iloc[::turn]
    assert refused(frame) == [1, 1]


def by_calendar(year, month=None, day=None):
    """The earliest year among the real birthdays that fit."""
    born = pd.date_range(f"{year}-01-01", f"{year}-12-31")
    if month is not None:
        born = born[born.month == month]
    if day is not None:
        born = born[born.day == day]
    eve = born - pd.Timedelta(days=1)
    months = eve.month - 1 + eve.year.map(BY_LAW)
    return int((eve.year + months // 12).min())


@pytest.mark.parametrize("month_known", [True, False])
@pytest.mark.parametrize("day_known", [True, False])
def test_the_earliest_conversion_agrees_with_the_calendar(
    month_known, day_known
):
    births = [
        (year, month, day)
        for year in range(1955, 1961)
        for month in (range(1, 13) if month_known else [None])
        for day in ((1, 2, 15, 28) if day_known else [None])
    ]
    known = {}
    if month_known:
        known["birth_month"] = [month for _, month, _ in births]
    if day_known:
        known["birth_day"] = [day for _, _, day in births]
    earliest = np.array([by_calendar(*birth) for birth in births])
    years = [year for year, _, _ in births]
    assert refused(converted(years, earliest, **known)) == [0, 0]
    everybody = len(births)
    early = converted(years, earliest - 1, **known)
    assert refused(early) == [everybody, everybody]


@pytest.mark.parametrize("day", [None, 1, 2, 31])
def test_the_opening_takes_every_year_that_the_step_gives(day):
    years = np.arange(1955, 1961)
    days = pd.array([day] * len(years), dtype="Int64")
    for month in range(1, 13):
        given = di.fra_attainment_year(
            years, by_law, assumed_birth_month=month, birth_day=days
        )
        assert refused(converted(years, given, birth_day=days)) == [0, 0]


def test_a_birth_in_january_without_a_day_may_be_on_the_1st():
    frame = converted([1955], [2020], birth_month=1)
    assert refused(frame) == [0, 0]
    assert refused(frame.assign(di_conversion_year=2019)) == [1, 1]


def test_days_other_than_the_1st_change_nothing():
    frame = mixed().assign(birth_month=6)
    log, same = {}, {}
    plain = step(frame, 2026, incidence=0.3, recovery=0.4, log=log)
    dated = step(
        frame.assign(birth_day=15), 2026, incidence=0.3, recovery=0.4, log=same
    )
    pd.testing.assert_frame_equal(plain, dated.drop(columns="birth_day"))
    pd.testing.assert_frame_equal(log[2026], same[2026])
