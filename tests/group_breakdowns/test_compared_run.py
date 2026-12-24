"""Invented cohorts and disclosure tests for the registered report."""

# ruff: noqa: E402

import copy
import hashlib
import json
import os
import sys
from collections import Counter
from dataclasses import replace
from itertools import combinations, product
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import min_benefit_groups_dry_run as minimum
import projection_groups_dry_run as projection
import run_compared_groups_registered as cli
import run_projection_groups_registered as legacy
import run_track_u_groups_registered as track

from populace_dynamics.cohorts import (
    age67,
    psid2010,
)
from populace_dynamics.cohorts import (
    group_attributes as ga,
)
from populace_dynamics.cola_track_a import opening
from populace_dynamics.cola_track_a import runner as tr2008_runner
from populace_dynamics.estimates import (
    uniform_cut_tabulation as ut,
)
from populace_dynamics.group_breakdowns import (
    common,
    compared_tables,
    min_benefit,
    uniform_cut,
)
from populace_dynamics.group_breakdowns import (
    compared_run as cr,
)
from populace_dynamics.scenario_benefits import COLAReform
from populace_dynamics.uniform_cut_track_u import runner

SEED = 319027073
INPUT_SEED = SEED % 1000
# Disclosure limits and the two halves of the registered split.
PEOPLE, FAMILIES, EVENTS = 100, 50, 10
HALVES = 2
FIRST = 0
# Report dates and earnings window from the registration.
START, WAVE, END = 2010, 2011, 2030
FIRST_AGE, INDEX_AGE, LAST_AGE = 22, 60, 62
WINDOW = LAST_AGE - FIRST_AGE + 1
# Tables use percentages and counts rounded to the nearest 50.
PERCENT, ROUND_TO = 100, 50


def random_stream(number):
    return np.random.default_rng([319027073, number])


@pytest.fixture(scope="module")
def register():
    return compared_tables.load_register()


@pytest.fixture(scope="module")
def inputs():
    return projection.build_invented_inputs(INPUT_SEED)


@pytest.fixture(scope="module", params=cr.PROJECTIONS)
def projected(request, inputs):
    data, raw = inputs
    # The two draws of projection_groups_dry_run.dry_run.
    draws = tuple(range(2))
    if request.param == "cola":
        config = projection.TrackAConfig(draw_indices=draws)
        original, repeat = projection.run_track_a, projection.reproduce_cola
    else:
        config = projection.FRA68Config(draw_indices=draws)
        original, repeat = projection.run_fra68, projection.reproduce_fra68
    with cr.guide_guard(ROOT):
        parent = original(data, config=config)
        replay = repeat(data, config=config)
        common.verify_reproduction(replay, parent)
        pop = cr.people(replay, data, config=config, raw_inputs=raw)
    return config, parent, replay, pop


def checked_document(results, register):
    marks = cr.suppress(results)
    document = cr.public_document(results, marks, register)
    cr.check_public(document, results, register)
    return document


def test_projection_copies_and_new_fifths(projected, register):
    config, parent, replay, pop = projected
    settings = cr.SETTINGS[replay.exercise]
    cr.check_policy(settings, config)
    assert pop.frame.age.eq(END - pop.frame.birth_year).all()
    results = cr.tabulate(pop, settings, register)
    assert {b.option for b in results.blocks} == {
        cr.MAIN,
        cr.POOLED,
        cr.ALL,
        cr.OWN_ONLY,
    }
    document = checked_document(results, register)
    assert set(document["tables"]) == {cr.FIG2, cr.FIG3}
    assert parent["rows"].keys() == replay.benefit_rows.keys()
    assert "timing" not in document
    for table in document["tables"].values():
        note = table["timing"]
        assert (
            f"Our {config.reference_year} is the year in which benefits are "
            f'paid. The report says only "{END}".'
        ) in note
        if replay.exercise == "cola":
            assert (
                "year of determination, ours starts one year earlier." in note
            )
        else:
            assert "Ours first rises for people turning 62" in note
    assert all(b.copied == (b.table == cr.FIG2) for b in results.blocks)


def test_ranks_precede_recipient_selection(projected, register):
    *_, pop = projected
    rng = random_stream(1)
    people = pop.frame.person_id.unique()
    kept = rng.choice(people, size=len(people) // HALVES, replace=False)
    reduced = replace(pop, frame=pop.frame[pop.frame.person_id.isin(kept)])
    full = cr.Assignments(register, pop)
    subset = cr.Assignments(register, reduced)
    for option in (cr.MAIN, cr.POOLED):
        ranks = full.build(cr.SHARED, option).frame
        assert set(ranks.person_id) == set(pop.pool.person_id)
        assert ranks.equals(subset.build(cr.SHARED, option).frame)
        a = full.assign(cr.FIG3, option)
        b = subset.assign(cr.FIG3, option)
        for row in register.groups[cr.SHARED].rows:
            assert np.array_equal(
                a.mask(cr.SHARED, row.key)[pop.frame.person_id.isin(kept)],
                b.mask(cr.SHARED, row.key),
            )


def test_projection_reader(projected, inputs, register, monkeypatch):
    config, parent, replay, pop = projected
    settings = cr.SETTINGS[replay.exercise]
    # Stand in for the registered file, sidecar, specification and loaders.
    monkeypatch.setattr(legacy, "_check_specification", lambda *a: None)
    monkeypatch.setattr(common, "assert_sha256", lambda *a: None)
    monkeypatch.setattr(legacy, "_parent", lambda test: (parent, {}, None))
    monkeypatch.setattr(
        legacy,
        "build_registered_inputs",
        lambda *a, **kw: (inputs[0], {}, inputs[1], {}),
    )
    monkeypatch.setattr(cli, "_binding", lambda *a: None)
    monkeypatch.setattr(
        cr, "tabulate", lambda population, *a, **kw: population
    )
    from populace_dynamics import cola_track_a, fra68_track
    from populace_dynamics.group_breakdowns import cola, fra68

    monkeypatch.setattr(cola_track_a, "TrackAConfig", lambda: config)
    monkeypatch.setattr(fra68_track, "FRA68Config", lambda: config)

    def repeat(*a, **kw):
        assert "progress" not in kw
        return replay

    monkeypatch.setattr(cola, "reproduce_cola", repeat)
    monkeypatch.setattr(fra68, "reproduce_fra68", repeat)
    results, _ = cli._projection(
        settings,
        SimpleNamespace(registration_pointer=None),
        register,
        lambda name: None,
    )
    assert results.frame.equals(pop.frame)
    wrong = copy.deepcopy(parent)
    wrong["rows"].pop(settings["row"])
    monkeypatch.setattr(legacy, "_parent", lambda test: (wrong, {}, None))
    monkeypatch.setattr(
        cr, "people", lambda *a, **kw: pytest.fail("attributes read")
    )
    with pytest.raises(common.ReproductionMismatch, match="reproduction"):
        cli._projection(settings, state(), register, lambda name: None)


@pytest.fixture(scope="module")
def cut_inputs():
    return runner.invented.invented_age67_inputs(
        seed=INPUT_SEED, supplement_waves_staged=True
    )


@pytest.fixture(scope="module")
def cut(cut_inputs):
    rng = random_stream(2)
    spec = age67.Age67Spec()
    members = age67.income_rows(
        age67.build_age67_cohort(cut_inputs, spec), cut_inputs
    )
    # Adjusted income schema. Only the two flags enter the tabulation.
    adjusted = members[["observation_id", "family_unit_id"]].copy()
    for name in (
        "money_income asset_income_reported retirement_account_income_removed "
        "farm_asset_income_removed asset_income_removed employer_dc_added "
        "financial_assets annuity_factor annuity baseline_income social_security "
        "cut ssi_offset ssi_new reform_income threshold"
    ).split():
        adjusted[name] = rng.random(len(members))
    adjusted["unit_size"] = members.fu_size
    adjusted["income_basis"] = "family_unit"
    adjusted["annuity_basis"] = rng.choice(["single", "joint"], len(members))
    adjusted["threshold_cell"] = rng.choice(["three", "four"], len(members))
    for name in ("cut_applies", "poor_baseline", "poor_reform"):
        adjusted[name] = rng.choice([True, False], len(members))
    design = runner.design_frame(cut_inputs, spec)
    tabulation = ut.tabulate_uniform_cut(
        ut.tabulation_rows(members, adjusted),
        data_provenance=cr.gb.INVENTED,
        design=design,
    )
    return uniform_cut.ReplayedRow(
        {"row": {"row": spec.row}, "tabulation": tabulation},
        members,
        adjusted,
        design,
    )


def supply_attributes(monkeypatch, members):
    # The 2013 wave is the first with both birthplace and Spanish descent.
    side = common.invented_group_attribute_inputs(
        members[["person_id"]].assign(role="head"), wave=2013, seed=INPUT_SEED
    )
    monkeypatch.setattr(ga, "load_group_attribute_inputs", lambda: side)


@pytest.fixture(scope="module")
def poverty(cut, cut_inputs, inputs, register):
    with pytest.MonkeyPatch.context() as patch, cr.guide_guard(ROOT):
        supply_attributes(patch, cut.members)
        pop = cr.people(cut, cut_inputs, params=inputs[0].params)
        results = cr.tabulate(pop, cut_settings(), register)
    return pop, results


def test_poverty_both_tables(poverty, register, cut):
    pop, results = poverty
    doc = checked_document(results, register)
    frame = ut.tabulation_rows(cut.members, cut.adjusted)
    pairs = ["stratum", "cluster"]
    clusters = pd.MultiIndex.from_frame(cut.design[pairs].drop_duplicates())
    assert "timing" not in doc
    assert doc["people"] == "People is the count, to the nearest 50."
    years = cut.members.income_year
    for table, flag, statistic in (
        (cr.T19, "poor_baseline", "poverty_rate_current_law"),
        (cr.T21, "poor_reform", "poverty_rate_proposal"),
    ):
        blocks = [
            b
            for b in results.blocks
            if b.table == table and b.option == cr.MAIN
        ]
        # The registration identifies 15 copied and 21 new rows.
        assert sum(len(b.cells) for b in blocks if b.copied) == 15
        assert sum(len(b.cells) for b in blocks if not b.copied) == 21
        entry = doc["tables"][table]
        rate = cut_settings()["model"]["rate"] * PERCENT
        assert entry["timing"] == (
            "The report cuts benefits by 13 percent, beginning in 2004. "
            f"We cut them by {rate:g} percent in one year for each person: "
            "the year that their reported income is for. Those years run "
            f"from {years.min()} to {years.max()}."
        )
        total = next(g for g in entry["groups"] if g["group"] == cr.TOTAL)
        row = total["rows"][FIRST]

        # The total is a weighted fraction. Sum the cluster residuals'
        # sample variances times the number of clusters in each stratum.
        def fraction(part, column=flag):
            return np.average(part[column], weights=part.weight)

        mean = fraction(frame)
        residual = frame.weight * (frame[flag] - mean) / frame.weight.sum()
        sums = frame.assign(z=residual).groupby(pairs).z.sum()
        strata = sums.reindex(clusters, fill_value=FIRST).groupby(level=FIRST)
        se = np.sqrt((strata.var() * strata.size()).sum())
        # One observation per person, so families are the split units.
        gaps = []
        for seed in cut.result["tabulation"]["config"]["floor_seeds"]:
            a, b = ut.split_panel_by_person(
                frame, "family_unit_id", fraction=1 / HALVES, seed=seed
            )
            gaps.append(abs(fraction(a) - fraction(b)))
        assert row["people"] == round(len(frame) / ROUND_TO) * ROUND_TO
        assert row["results"] == {
            statistic: {
                "percent": round(PERCENT * mean, 1),
                "design_se": round(PERCENT * se, 2),
                "half_sample_gap": round(PERCENT * np.mean(gaps), 2),
            }
        }
    assert set(results.years) == set(pop.frame.income_year)
    assert {cr.COLLEGE, cr.BOUNDS, cr.ALL, cr.OWN_ONLY} <= {
        b.option for b in results.blocks
    }


def test_copied_cell_bit_change(poverty, register):
    pop, _ = poverty
    changed = copy.deepcopy(pop.tabulation)
    total = cr._single(changed["cells"], cell="all")
    total["baseline_rate"] = float(
        np.nextafter(total["baseline_rate"], np.inf)
    )
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.tabulate(
            replace(pop, tabulation=changed),
            cr.SETTINGS["uniform_cut"],
            register,
        )


def test_copied_age_row_change(projected, register):
    *_, replay, pop = projected
    row = register.groups[cr.AGE].rows[FIRST]

    def refused(change):
        tabulation = copy.deepcopy(pop.tabulation)
        change(
            cr._single(tabulation["groups"], lower=row.lower, upper=row.upper)
        )
        with pytest.raises(common.GroupBreakdownRefusal):
            cr.tabulate(
                replace(pop, tabulation=tabulation),
                cr.SETTINGS[replay.exercise],
                register,
            )

    def mean(group):
        result = group["mean_of_individual_ratios"]
        result["mean"] = float(np.nextafter(result["mean"], np.inf))

    def people(group):
        group["cells"][FIRST]["n_base"] += 1

    refused(mean)
    refused(people)


def test_unknown_sex_total_only(
    cut, cut_inputs, inputs, register, monkeypatch
):
    supply_attributes(monkeypatch, cut.members)
    members = cut.members.copy()
    i = random_stream(3).choice(members.index)
    members.loc[i, "sex"] = "unknown"
    pop = cr.people(
        replace(cut, members=members), cut_inputs, params=inputs[0].params
    )
    pos = pop.frame.observation_id.eq(
        members.loc[i, "observation_id"]
    ).to_numpy()
    assert pop.frame.sex[pos].isna().all()
    assignment = cr.Assignments(register, pop).assign(cr.T19, cr.MAIN)
    assert assignment.mask(cr.TOTAL, cr.TOTAL)[pos].all()
    for group in register.tables[cr.T19].groups:
        assert assignment.unclassified_mask(group)[pos].all()


def test_replay_before_attributes(
    cut, cut_inputs, inputs, register, monkeypatch
):
    committed = fake_track(monkeypatch, cut, cut_inputs, inputs[0].params)
    changed = copy.deepcopy(committed)
    row = changed["rows"][changed["headline"]["row"]]
    row["tabulation"]["cells"][FIRST]["baseline_rate"] = random_stream(
        4
    ).random()
    monkeypatch.setattr(
        uniform_cut, "load_committed_artifact", lambda: changed
    )
    seen = []
    monkeypatch.setattr(
        ga, "load_group_attribute_inputs", lambda: seen.append("attributes")
    )
    with pytest.raises(common.GroupBreakdownRefusal):
        cli._uniform_cut(cut_settings(), state(), register, lambda name: None)
    assert not seen


@pytest.fixture(scope="module")
def minimum_parent():
    params, cola = minimum.invented.invented_parameters()
    frames = minimum.invented_psid.invented_cohort_inputs(
        seed=INPUT_SEED, n_family_units=minimum.DEFAULT_FAMILY_UNITS
    )
    return minimum.invented_parent(frames, params, cola)


def test_option_by_number(minimum_parent, register):
    document = copy.deepcopy(minimum_parent.document)
    cells = document["rows"]["MS0"]["tabulation"]["cells"]
    rng = random_stream(5)
    for cell in cells:
        if cell["defined"]:
            cell["share_percent"] = rng.random() * PEOPLE
    expected = {(c["option"], c["row"]): c.get("share_percent") for c in cells}
    rng.shuffle(cells)
    blocks = cr.minimum_blocks(document, register)
    for b in blocks:
        for cell in b.cells:
            key = "all" if cell.key == cr.TOTAL else cell.key
            for e in cell.estimates:
                assert (
                    e.value
                    == expected[int(e.statistic.removeprefix("option_")), key]
                )
    report = checked_document(
        cr.Results(cr.SETTINGS["minimum_benefit"], blocks, None, {}), register
    )
    assert "is not equivalent" in report["receiving"]
    income_year = cr.policy.SNAPSHOT_INCOME_YEAR
    assert report["tables"][cr.T6]["timing"] == (
        f"{income_year} incomes, three years before the table's "
        f"{register.tables[cr.T6].period}"
    )
    removed = cells.pop()
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.minimum_blocks(document, register)
    cells.extend([removed, removed])
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.minimum_blocks(document, register)


# Invented registration labels have the SHA lengths required by preflight.
DIGEST = hashlib.sha256(random_stream(6).bytes(32)).hexdigest()
COMMIT = DIGEST[:40]
POINTER = (
    "https://github.com/PolicyEngine/microcosm-dynamics/issues/42"
    f"#issuecomment-{random_stream(7).integers(PEOPLE)}"
)


def state():
    return SimpleNamespace(
        registration_pointer=POINTER,
        registered_commit=COMMIT,
        output_path=Path("invented" + cli.SUFFIX),
    )


def cut_settings():
    settings = copy.deepcopy(cr.SETTINGS["uniform_cut"])
    settings.update(
        parent_sha256=DIGEST,
        environment_sha256=DIGEST,
    )
    return settings


def fake_track(patch, cut, data, params):
    name = cut.result["row"]["row"]
    digest = age67.input_frames_sha256(data)
    evidence = dict(
        cohort_provenance=dict(input_frames_sha256=digest),
        psid_files_sha256={},
        input_checks={},
        rows={name: cut.result},
        headline=dict(row=name),
        parameters={},
        f17_diagnostics={},
    )
    replay = uniform_cut.Replay(evidence, {name: cut})
    committed = dict(
        evidence,
        registration_pointer=None,
        data_provenance=cr.gb.REGISTERED_REAL,
        checks=dict(specification_rows={}, max_rulings={}),
        specification=dict(sha256=DIGEST),
    )
    patch.setattr(uniform_cut, "load_committed_artifact", lambda: committed)
    patch.setattr(uniform_cut, "INPUT_FRAMES_SHA256", digest)
    patch.setattr(uniform_cut, "BASE_ARTIFACT_SHA256", DIGEST)
    patch.setattr(uniform_cut, "REGISTERED_ROWS", {name: None})
    patch.setattr(uniform_cut, "reexecute_track_u", lambda *a, **kw: replay)
    sidecar = SimpleNamespace(
        read_text=lambda: json.dumps(dict(environment={}))
    )
    patch.setattr(
        uniform_cut,
        "BASE_ARTIFACT",
        SimpleNamespace(with_suffix=lambda s: sidecar),
    )
    verify = common.assert_sha256
    patch.setattr(
        common,
        "assert_sha256",
        lambda path, pin: (
            verify(path, pin) if path == ga.SCHEMES_PATH else DIGEST
        ),
    )
    patch.setattr(
        cr.rows,
        "specification_block",
        lambda: dict(cut=cut_settings()["model"]),
    )
    patch.setattr(cr.rows, "check_rows_against_block", lambda block: {})
    patch.setattr(cr.rows, "check_rulings_against_block", lambda block: {})
    script = SimpleNamespace(
        check_specification_ratified=lambda block: None,
        check_headline=lambda *args: None,
    )
    patch.setattr(legacy, "_script_module", lambda name: script)
    patch.setattr(track, "check_parameter_checkout", lambda: COMMIT)
    patch.setattr(track.ss_params, "load_ssa_parameters", lambda: params)
    patch.setattr(track, "check_environment", lambda *args: None)
    patch.setattr(common, "environment", lambda **kw: {})
    patch.setattr(track.ap, "load_poverty_thresholds", lambda: None)
    patch.setattr(runner, "committed_parameters", lambda thresholds: None)
    patch.setattr(
        age67,
        "load_age67_inputs",
        lambda: replace(
            data, provenance=dict(data.provenance, psid_files_sha256={})
        ),
    )
    return committed


def command(test):
    return [
        "--test",
        test,
        "--registration-pointer",
        POINTER,
        "--registered-commit",
        COMMIT,
    ]


def test_guide_stays_shut(cut, cut_inputs, inputs, monkeypatch, capsys):
    fake_track(monkeypatch, cut, cut_inputs, inputs[0].params)
    supply_attributes(monkeypatch, cut.members)
    monkeypatch.setitem(cr.SETTINGS, "uniform_cut", cut_settings())
    monkeypatch.setattr(common, "preflight", lambda **kw: state())
    written = []
    monkeypatch.setattr(
        common,
        "write_artifact_pair",
        lambda **kw: written.append(kw["artifact"]),
    )
    paths = []
    active = True

    def record(event, args):
        if active and event == "open" and not isinstance(args[0], int):
            paths.append(Path(os.fsdecode(args[0])).resolve())

    sys.addaudithook(record)
    try:
        code = cli.main(command("uniform_cut"))
    finally:
        active = False
    out, err = capsys.readouterr()
    assert (ROOT / cr.gb.MINT8_GUIDE_FILE).resolve() not in paths
    assert ga.SCHEMES_PATH in paths
    assert code == 0, err
    assert written and out.splitlines()[-1] == "write"
    assert "weight_total" not in json.dumps(written)
    with pytest.raises(PermissionError), cr.guide_guard(ROOT):
        sys.audit(
            "open", os.fsencode(ROOT / cr.gb.MINT8_GUIDE_FILE), "r", FIRST
        )


def test_minimum_reader(minimum_parent, monkeypatch, register):
    import run_min_benefit_groups_registered as script

    settings = dict(
        cr.SETTINGS["minimum_benefit"],
        parent_sha256=DIGEST,
        environment_sha256=DIGEST,
    )
    environment = dict(policyengine_us_parameters=dict(revision=COMMIT))
    parent = replace(
        minimum_parent,
        path=Path("invented.json"),
        sha256=DIGEST,
        sidecar=dict(environment=environment),
    )
    monkeypatch.setattr(min_benefit, "load_parent_artifact", lambda: parent)
    monkeypatch.setattr(
        min_benefit, "check_parent_binding", lambda *a, **kw: None
    )
    monkeypatch.setattr(common, "assert_sha256", lambda *args: DIGEST)
    monkeypatch.setattr(common, "file_sha256", lambda *args: DIGEST)
    monkeypatch.setattr(script, "m1_parameter_block", lambda: {})
    monkeypatch.setattr(
        script, "check_specification_for_registered_run", lambda *args: None
    )
    monkeypatch.setattr(script, "check_environment", lambda *args: None)
    monkeypatch.setattr(common, "environment", lambda **kw: environment)
    results, _ = cli._minimum(settings, state(), register, lambda name: None)
    assert results.sample is None
    checked_document(results, register)


def test_blank_stops_before_preflight(monkeypatch, capsys):
    settings = cut_settings()
    settings["model"]["rate"] = None
    monkeypatch.setitem(cr.SETTINGS, "uniform_cut", settings)
    monkeypatch.setattr(
        common, "preflight", lambda **kw: pytest.fail("preflight ran")
    )
    assert cli.main(command("uniform_cut")) == 1
    assert capsys.readouterr().err.split() == [
        "settings",
        "GroupBreakdownRefusal",
    ]


def test_registered_policy_years():
    settings = cr.SETTINGS["cola"]
    row = cr.REGISTERED_ROWS["R0"]
    config = projection.TrackAConfig()
    cr.check_policy(settings, config)
    year = row.first_reduced_determination_year
    paid = COLAReform(
        first_reduced_determination_year=year
    ).first_reduced_payment_month
    # R0 is determined a year before the report start and paid that January.
    assert year + 1 == paid.year == START
    assert cr.REGISTERED_ROWS["R1"].first_reduced_determination_year == START
    assert row.tabulation_benefit_period == "calendar_year_payments"
    note = cr.timing(settings)
    assert (
        f"is determined in {year}, takes effect in December {year} and is "
        f"first paid in January {paid.year}. If the report means the year "
        "of payment, ours starts in the same year. If it means the year of "
        "determination, ours starts one year earlier."
    ) in note
    later = dict(settings, model=dict(settings["model"], start_year=WAVE))
    assert "payment, ours starts two years later" in cr.timing(later)
    assert "determination, ours starts one year later" in cr.timing(later)

    settings = cr.SETTINGS["fra68"]
    config = projection.FRA68Config()
    cr.check_policy(settings, config)
    schedule = cr.reform.SCHEDULES[config.row("F0").schedule_id]
    start = cr.reform.FIRST_OPTION_YEAR
    target = cr.reform.FINAL_YEAR_TURNING_62
    months = schedule.months_by_year_turning_62
    assert months[start] > cr.reform.BASE_FRA_MONTHS
    assert months[target - 1] < months[target] == cr.reform.TARGET_FRA_MONTHS
    assert f"turning 62 in {target}: the same year." in cr.timing(settings)
    assert f"first rises for people turning 62 in {start}." in cr.timing(
        settings
    )
    # F1 delays only the start, F2 advances only the target.
    for name, first, last, start_gap, target_gap in (
        ("F1", start + 1, target, "one year later", "the same year"),
        ("F2", start, target - 1, "in the same year", "one year earlier"),
    ):
        model = dict(settings["model"], start_year=first, target_year=last)
        alternative = dict(settings, row=name, model=model)
        cr.check_policy(alternative, config)
        note = cr.timing(alternative)
        assert f"turning 62 in {last}: {target_gap}." in note
        assert f"ours starts {start_gap}." in note


def test_cut_policy(monkeypatch):
    settings = cut_settings()
    monkeypatch.setattr(
        cr.rows, "specification_block", lambda: dict(cut=settings["report"])
    )
    cr.check_policy(settings)
    for k, v in (("start_year", WAVE), ("rate", random_stream(8).random())):
        with pytest.raises(common.GroupBreakdownRefusal):
            cr.check_policy(
                dict(settings, model=dict(settings["model"], **{k: v}))
            )


def example_careers(params):
    rng = random_stream(9)
    # One person per case, plus a complete couple and spouse links.
    ids = rng.permutation(PEOPLE).tolist()
    no_pay, absent, unknown, multiple, unavailable, gap, conflict, index = ids[
        : len(cr.CASES)
    ]
    # The remaining labels identify three spouse records and a control couple.
    partner, other, disagree, known, spouse, *_ = ids[len(cr.CASES) :]
    population = [*ids[: len(cr.CASES)], known]
    # A birth at the end of the registered 1936–45 cohort with one
    # missing age-60 index. Everyone else is born at the start.
    birth, later = 1936, 1945
    year = birth + FIRST_AGE
    persons = pd.DataFrame(dict(person_id=population, birth_year=birth))
    persons.loc[persons.person_id == index, "birth_year"] = later
    params = replace(
        params,
        nawi={k: v for k, v in params.nawi.items() if k != later + INDEX_AGE},
    )
    careers = pd.DataFrame(
        [
            (pid, later + FIRST_AGE if pid == index else year, rng.random())
            for pid in [*population, partner, disagree, spouse]
            if pid != no_pay
        ]
        + [(pid, year + 1, rng.random()) for pid in (other, spouse)],
        columns=["person_id", "year", "earnings"],
    )
    # Marriage orders are the first and second episodes in the history.
    episodes = pd.DataFrame(
        [
            (unknown, 1, None, pd.NA),
            (multiple, 1, year, partner),
            (multiple, 2, year, partner),
            (unavailable, 1, year, None),
            (gap, 1, year, other),
            (conflict, 1, year, disagree),
            (disagree, 1, year, partner),
            (known, 1, year, spouse),
        ],
        columns=[
            "person_id",
            "marriage_order",
            "start_year",
            "spouse_person_id",
        ],
    )
    episodes["episode_end_year"] = pd.NA
    episodes["how_ended"] = "intact"
    return (
        (careers, persons, params, (episodes, set(population) - {absent})),
        known,
        spouse,
    )


def test_all_cases(inputs):
    args, known, _ = example_careers(inputs[0].params)
    for option in (cr.MAIN, cr.ALL, cr.OWN_ONLY):
        out = cr.averages(*args, option)
        assert out[list(cr.CASES)].to_numpy().tolist() == (
            np.eye(len(cr.CASES), dtype=bool).tolist()
            + [[False] * len(cr.CASES)]
        )
        # Case numbers 3, 5 and 6 are retained under OWN_ONLY.
        kept = {3, 5, 6} if option == cr.OWN_ONLY else set()
        for case, blank in enumerate(out.shared.isna().iloc[:-1], start=1):
            assert blank == (case not in kept)
        assert out[out.person_id == known].shared.notna().all()
        # Only cases 1 and 8 exclude an own average.
        assert set(np.flatnonzero(out.own.isna()) + 1) == {1, 8}


def test_all_ages_keeps_main_and_zeros_gaps(inputs, monkeypatch):
    args, known, spouse = example_careers(inputs[0].params)
    main = cr.averages(*args)
    calls = []
    measure = cr.lm.report_average_indexed_earnings_22_62

    def inspect(*a, **kw):
        calls.append(kw["conventions"])
        return measure(*a, **kw)

    monkeypatch.setattr(
        cr.lm, "report_average_indexed_earnings_22_62", inspect
    )
    all_ages = cr.averages(*args, cr.ALL, main=main)
    assert not calls
    assert main.shared.isna().equals(all_ages.shared.isna())
    # One covered year. Ignore the spouse's following year in the gap.
    careers, persons, params, _ = args
    year = careers.year.min()
    amounts = careers[careers.year == year].set_index("person_id").earnings
    index = persons.birth_year.min() + INDEX_AGE
    factor = params.nawi[index] / params.nawi[year]
    shared = (amounts[known] + amounts[spouse]) / HALVES
    target = all_ages.person_id == known
    assert all_ages.shared[target].item() == pytest.approx(
        shared * factor / WINDOW, rel=1e-12
    )
    assert all_ages.own[target].item() == pytest.approx(
        amounts[known] * factor / WINDOW, rel=1e-12
    )
    assert spouse not in set(main.person_id)


def test_all_ages_extra_missing_index(inputs):
    args, known, _ = example_careers(inputs[0].params)
    careers, persons, params, marriages = args
    # The spouse has the next year but the focal person does not.
    year = careers.year.min() + 1
    params = replace(
        params, nawi={k: v for k, v in params.nawi.items() if k != year}
    )
    main = cr.averages(careers, persons, params, marriages)
    extended = cr.averages(
        careers, persons, params, marriages, cr.ALL, main=main
    )
    target = main.person_id == known
    assert main.shared[target].notna().all()
    assert extended.shared[target].notna().all()
    assert not extended[cr.CASES[-1]][target].any()


def test_separated_at_observation(inputs):
    args, known, _ = example_careers(inputs[0].params)
    episodes = args[-1][0].copy()
    episodes.loc[episodes.person_id == known, "how_ended"] = "divorce"
    episodes["separation_year"] = START
    episodes["episode_end_year"] = WAVE
    frame = pd.DataFrame(
        dict(
            person_id=[known, known],
            income_year=[2009, START],
            marital_status_4="married",
        )
    )
    assert cr._separated(frame, episodes).tolist() == [False, True]


def synthetic_group(register, rng):
    keys = list(cr._rows(register, cr.COUPLE))
    sizes = rng.integers(PEOPLE, PEOPLE + FAMILIES, size=len(keys))
    ids = rng.permutation(sum(sizes))
    masks = [
        np.isin(ids, part)
        for part in np.split(np.arange(len(ids)), sizes.cumsum()[:-1])
    ]
    frame = pd.DataFrame(
        dict(person_id=ids, family_unit_id=ids, weight=rng.random(len(ids)))
    )
    domain = (np.ones(len(ids), dtype=bool),)
    sample = cr.Sample(frame, domain, domain)
    cells = [
        cr.Cell(
            key,
            sample.counts(mask),
            (
                cr.Estimate(
                    cr.gb.POVERTY_RATE_CURRENT_LAW,
                    rng.random(),
                    rng.random(),
                    rng.random(),
                ),
            ),
            mask,
        )
        for key, mask in zip(keys, masks, strict=True)
    ]
    return sample, cr.Block(cr.T19, cr.COUPLE, cr.MAIN, cells, {})


def test_secondary_suppression(register):
    rng = random_stream(10)
    for _ in range(PEOPLE):
        sample, block = synthetic_group(register, rng)
        cells = block.cells
        victim = rng.choice(cells)
        # Force one failure of one of the three disclosure limits.
        n = int(rng.integers(PEOPLE))
        family = int(rng.integers(FAMILIES))
        event = int(rng.integers(1, EVENTS))
        victim.counts = (
            rng.choice(
                [
                    cr.Counts(n, FAMILIES),
                    cr.Counts(PEOPLE, family),
                    cr.Counts(PEOPLE, FAMILIES, (event,)),
                ]
            ),
        )
        second = min((c for c in cells if c is not victim), key=lambda c: c.n)
        assert cr.hide([block], sample)[FIRST] == {victim.key, second.key}
        # More than half hidden closes the group.
        for cell in cells[: len(cells) // HALVES + 1]:
            cell.counts = victim.counts
        assert cr.hide([block], sample)[FIRST] == {c.key for c in cells}


def test_alternative_differences(register):
    rng = random_stream(11)
    sample, block = synthetic_group(register, rng)
    for count in (FIRST, int(rng.integers(1, PEOPLE)), PEOPLE):
        changed = copy.deepcopy(block)
        changed.option = cr.ALL
        row, second = changed.cells[:2]
        idx = rng.choice(
            np.flatnonzero(second.mask), size=count, replace=False
        )
        # They move there from the second row.
        row.mask[idx] = True
        second.mask[idx] = False
        for cell in (row, second):
            cell.counts = sample.counts(cell.mask)
        marks = cr.suppress(cr.Results({}, [block, changed], sample, {}))
        assert ((block.group, cr.ALL) in marks.dropped) == (
            FIRST < count < PEOPLE
        )


def test_rank_rejects_reconstruction(register):
    sample, block = synthetic_group(register, random_stream(12))
    masks = [c.mask for c in block.cells]
    first, *rest = masks
    cr._check_span(rest, [first])
    with pytest.raises(common.GroupBreakdownRefusal):
        cr._check_span([*rest, *sample.domains], [first])


def test_every_row(poverty, register):
    _, results = poverty
    doc = checked_document(results, register)
    assert len(doc["closed"]) == len(register.not_covered)
    assert doc["other_tables"] == cr.CLOSED
    for table, data in doc["tables"].items():
        expected = {
            (g, k)
            for g in cr._groups(register, table)
            for k in cr._rows(register, g)
        }
        actual = {
            (b["group"], r["key"])
            for b in data["groups"]
            if b["option"] == cr.MAIN
            for r in b["rows"]
            if r.get("reason") or r.get("results")
        }
        assert actual == expected
    doc["tables"][cr.T19]["groups"].pop()
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.check_public(doc, results, register)


def test_no_private_counts(minimum_parent, register, capsys, monkeypatch):
    rng = random_stream(13)
    planted = int(rng.integers(PEOPLE, PEOPLE * PEOPLE)) * FAMILIES + 1
    doc = copy.deepcopy(minimum_parent.document)
    for cell in doc["rows"]["MS0"]["tabulation"]["cells"]:
        if cell["defined"]:
            cell.update(
                unweighted_n=planted,
                unweighted_receiving=planted // HALVES,
                weighted_n=float(planted),
            )
    blocks = cr.minimum_blocks(doc, register)
    results = cr.Results(cr.SETTINGS["minimum_benefit"], blocks, None, {})
    public = checked_document(results, register)
    encoded = json.dumps(public)
    assert str(planted) not in encoded and "weighted_n" not in encoded
    public["tables"][cr.T6]["groups"][FIRST]["rows"][FIRST][
        "numerator"
    ] = planted
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.check_public(public, results, register)

    def error(**kwargs):
        print(planted)
        raise ValueError(str(planted))

    monkeypatch.setitem(cr.SETTINGS, "uniform_cut", cut_settings())
    monkeypatch.setattr(common, "preflight", error)
    assert cli.main(command("uniform_cut")) == 1
    out, err = capsys.readouterr()
    assert str(planted) not in out + err
    assert err.split() == ["preflight", "ValueError"]


@pytest.mark.skipif(
    not os.environ.get("GITHUB_ACTIONS"), reason="runs on GitHub"
)
def test_real_calculation_on_github(cut_inputs, inputs, register, monkeypatch):
    with cr.guide_guard(ROOT):
        parameters = runner.committed_parameters(
            runner.invented.invented_poverty_thresholds()
        )
        parent = runner.run_track_u(
            cut_inputs, parameters, data_provenance=cr.gb.INVENTED
        )
        row = cr.checked_cut(cut_inputs, parameters, parent, cr.gb.INVENTED)
        supply_attributes(monkeypatch, row.members)
        pop = cr.people(row, cut_inputs, params=inputs[0].params)
        results = cr.tabulate(pop, cut_settings(), register)
        checked_document(results, register)


def test_both_poverty_columns_and_draw_minimum(register):
    rng = random_stream(14)
    sample, block = synthetic_group(register, rng)
    main, other = copy.deepcopy(block), copy.deepcopy(block)
    other.table = cr.T21
    below = int(rng.integers(1, EVENTS))
    victim = rng.choice(other.cells)
    victim.counts = (cr.Counts(victim.n, FAMILIES, (EVENTS, below)),)
    marks = cr.suppress(cr.Results({}, [main, other], sample, {}))
    assert victim.key in marks.hidden[block.group]
    assert not cr.Counts(PEOPLE, FAMILIES, (FIRST, EVENTS)).small()
    # One draw below either threshold suffices.
    victim.counts = (
        cr.Counts(PEOPLE, FAMILIES),
        cr.Counts(PEOPLE, FAMILIES - 1),
    )
    assert victim.key in cr.hide([other], sample)[FIRST]


def test_small_shares_and_few_fifths(register):
    rng = random_stream(15)
    sample, block = synthetic_group(register, rng)
    mask = block.cells[FIRST].mask.copy()
    selected = rng.choice(np.flatnonzero(mask), size=PEOPLE - 1, replace=False)
    mask[:] = False
    mask[selected] = True
    assert sample.share(mask)[FIRST] == cr.FEW
    assert sample.share(~mask)[FIRST] == round(
        PEOPLE * sample.frame.weight[~mask].sum() / sample.frame.weight.sum()
    )
    assert "warning" in cr._public_block(
        replace(block, low_coverage=True), set(), register
    )


def test_unexplained_missing_stops(inputs, monkeypatch):
    args, known, _ = example_careers(inputs[0].params)
    measure = cr.lm.report_average_indexed_earnings_22_62

    def unknown_reason(*a, **kw):
        result = measure(*a, **kw)
        if kw["shared"]:
            result.frame.loc[
                result.frame.person_id == known, "average_indexed_earnings"
            ] = np.nan
        return result

    monkeypatch.setattr(
        cr.lm, "report_average_indexed_earnings_22_62", unknown_reason
    )
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.averages(*args)


@pytest.mark.skipif(
    not os.environ.get("GITHUB_ACTIONS"), reason="runs on GitHub"
)
def test_cut_settings_match_the_specification():
    # Use plain failures so assertion rewriting cannot show the settings.
    # A year of 2004.0 equals 2004, so the values alone don't give the type.
    for cut in (
        cr.rows.specification_block()["cut"],
        cr.SETTINGS["uniform_cut"]["model"],
    ):
        if type(cut["rate"]) is not float:
            pytest.fail("the rate has an unexpected type", pytrace=False)
        if type(cut["start_year"]) is not int:
            pytest.fail("the start year isn't a whole number", pytrace=False)
    try:
        cr.check_policy(cr.SETTINGS["uniform_cut"])
    except common.GroupBreakdownRefusal:
        pytest.fail("the cut differs from its specification", pytrace=False)


# The inputs in each registration's table.
PROJECTION_INPUTS = {
    "People and weights, 2011 wave",
    "Earnings through 2010",
    "Marriage histories",
    "Trustees Report 2008",
    "SSA's 2004 period life table",
    "Life table for the disability rates (NCHS, 2000)",
    "Other data for the disability rates",
    "Past COLAs, through 2007",
    "Claiming ages, through 2008",
    "SSA parameters: wages",
    "SSA parameters: benefit formula, retirement ages, reductions and credits",
}
INPUTS = {
    "cola": PROJECTION_INPUTS,
    "fra68": PROJECTION_INPUTS,
    "uniform_cut": {
        "People seen at 67, their income, wealth and weights",
        "Earnings through the income year",
        "Education, as of the year seen",
        "Race reports, all years",
        "Marriage histories",
        "Poverty lines for the income years",
        "Life table (NCHS, 2000)",
        "SSA's 2004 period life table",
        "Wage index, for the new rows",
        "Supplemental Security Income (SSI) amounts for the income years",
    },
    "minimum_benefit": {
        "The 2023 wave and its 2022 incomes",
    },
}


@pytest.mark.parametrize("test", cr.SETTINGS)
def test_settings_are_complete(test):
    settings = cr.SETTINGS[test]
    cr.check_settings(settings)
    assert settings["inputs"].keys() == INPUTS[test]
    for dates in settings["inputs"].values():
        assert dates.keys() == {"latest", "available", "released"}
    for group in ("inputs", "report", "model"):
        for name in settings[group]:
            blank = copy.deepcopy(settings)
            blank[group][name] = None
            with pytest.raises(
                common.GroupBreakdownRefusal, match="incomplete"
            ):
                cr.check_settings(blank)


@pytest.mark.skipif(
    not os.environ.get("GITHUB_ACTIONS"), reason="runs on GitHub"
)
@pytest.mark.parametrize("test", cr.SETTINGS)
def test_settings_name_the_finished_tests_files(test):
    name = {
        "cola": "urban2010_cola",
        "fra68": "urban2010_fra68",
        "uniform_cut": "boomers2004_uniform_cut",
        "minimum_benefit": "urban2006_minimum_benefit",
    }[test]
    base = cli.ROOT / "runs" / f"replication_{name}_v1.json"
    settings = cr.SETTINGS[test]
    assert settings["parent_sha256"] == common.file_sha256(base)
    assert settings["environment_sha256"] == common.file_sha256(
        base.with_suffix(".env.json")
    )


def test_new_registration_required():
    with pytest.raises(common.GroupBreakdownRefusal, match="registration"):
        cli._binding(
            cut_settings(),
            dict(registration_pointer=POINTER),
            state(),
            DIGEST,
            DIGEST,
        )


def test_changed_projection_policy(monkeypatch, register):
    # The R1 determination date must not be accepted for R0.
    settings = copy.deepcopy(cr.SETTINGS["cola"])
    settings["model"]["start_year"] = cr.REGISTERED_ROWS[
        "R1"
    ].first_reduced_determination_year
    monkeypatch.setattr(
        legacy, "_check_specification", lambda *a: pytest.fail("policy passed")
    )
    with pytest.raises(common.GroupBreakdownRefusal, match="policy differs"):
        cli._projection(settings, state(), register, lambda name: None)


def test_wrong_income_digest(cut_inputs, monkeypatch):
    parent = dict(
        cohort_provenance=dict(input_frames_sha256=DIGEST),
        registration_pointer=POINTER,
        data_provenance=cr.gb.INVENTED,
    )
    monkeypatch.setattr(
        uniform_cut,
        "reexecute_track_u",
        lambda *a, **kw: pytest.fail("replayed"),
    )
    with pytest.raises(common.GroupBreakdownRefusal, match="input digest"):
        cr.checked_cut(cut_inputs, None, parent, cr.gb.INVENTED)


def test_help(capsys):
    assert cli.main(["--help"]) == 0
    out, err = capsys.readouterr()
    assert not err
    assert "usage:" in out and "--test" in out and "--registered-commit" in out


def test_final_check_before_write(monkeypatch, capsys):
    monkeypatch.setitem(cr.SETTINGS, "uniform_cut", cut_settings())
    monkeypatch.setattr(common, "preflight", lambda **kw: state())
    # No main groups. Only the final coverage check can reject this file.
    monkeypatch.setattr(
        cli,
        "_uniform_cut",
        lambda settings, *a: (
            cr.Results(settings, [], None, {}, (START,)),
            {},
        ),
    )
    monkeypatch.setattr(
        common, "write_artifact_pair", lambda **kw: pytest.fail("wrote")
    )
    assert cli.main(command("uniform_cut")) == 1
    assert capsys.readouterr().err.split() == [
        "disclosure",
        "GroupBreakdownRefusal",
    ]


def test_interrupted_write(poverty, monkeypatch, capsys, tmp_path):
    _, results = poverty
    run = state()
    run.output_path = tmp_path / run.output_path
    monkeypatch.setitem(cr.SETTINGS, "uniform_cut", cut_settings())
    monkeypatch.setattr(common, "preflight", lambda **kw: run)
    monkeypatch.setattr(cli, "_uniform_cut", lambda *a: (results, {}))
    original = Path.open

    def interrupt(path, *args, **kwargs):
        if path == run.output_path.with_suffix(".env.json"):
            raise KeyboardInterrupt(DIGEST)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", interrupt)
    # Shell exit for SIGINT.
    assert cli.main(command("uniform_cut")) == 130
    out, err = capsys.readouterr()
    assert err.split() == ["write", "KeyboardInterrupt"]
    assert DIGEST not in out + err
    assert not list(tmp_path.iterdir())


def test_projection_career_cutoff(inputs):
    data, raw = inputs
    rng = random_stream(16)
    cohort = data.cohort
    person = rng.choice(list(cohort.careers))
    careers = dict(cohort.careers)
    careers[person] = {
        **careers[person],
        WAVE: rng.random(),
    }
    extended = replace(data, cohort=replace(cohort, careers=careers))
    replay = SimpleNamespace(
        exercise="cola",
        benefit_rows={"R0": cohort.persons},
        result={"rows": {"R0": {"tabulation": {}}}},
    )
    pop = cr.people(
        replay, extended, config=projection.TrackAConfig(), raw_inputs=raw
    )
    assert pop.careers.year.max() == START


def read_opening(data, raws):
    """What the program makes of the starting cohort, before any projection."""
    replay = SimpleNamespace(
        exercise="cola",
        benefit_rows={"R0": data.cohort.persons},
        result={"rows": {"R0": {"tabulation": {}}}},
    )
    return cr.people(
        replay, data, config=projection.TrackAConfig(), raw_inputs=raws
    )


def survey(inputs, answers):
    """Read the cohort as if these people had given only these answers.

    ``answers`` has each person's pay by year. The project's own builder
    makes every career, and nobody else's answers change.
    """
    data, raws = inputs
    raw, births = raws[WAVE], data.cohort.persons_by_id.birth_year
    told = pd.DataFrame(
        [
            (person, year, pay, year - births[person])
            for person, record in answers.items()
            for year, pay in record.items()
        ],
        columns=["person_id", "period", "earnings", "age"],
    )
    others = raw.observed_earnings
    others = others[~others.person_id.isin(answers)]
    raw = replace(
        raw,
        observed_earnings=pd.concat([others, told], ignore_index=True),
        provenance={},
    )
    careers = opening._careers(psid2010.build_psid2010_cohort(raw))
    cohort = replace(data.cohort, careers=careers)
    return read_opening(replace(data, cohort=cohort), {WAVE: raw})


def choose(inputs, ending, rng):
    """Somebody whose marriage has this ending, and their spouse.

    Both are born from 1948 to 1958, so they're aged 22 to 62 in every year
    from 1980 to 2010. A couple marries when the younger one is 24.
    """
    history = inputs[1][WAVE].marriage_history.set_index("person_id")
    history = history[
        history.birth_year.between(1948, 1958) & history.how_ended.eq(ending)
    ]
    spouses = history.spouse_person_id
    if ending == "intact":
        history = history[spouses.isin(history.index)]
        assert history.start_year.max() < 1985
    person = rng.choice(history.index)
    spouse = spouses[person]
    return int(person), None if pd.isna(spouse) else int(spouse)


def adjusted_pay(inputs, person, pay):
    """Pay at the wage level of the year in which the person turns 60."""
    data, _ = inputs
    year = data.cohort.persons_by_id.birth_year[person] + INDEX_AGE
    nawi = data.params.nawi
    return np.array([v * nawi[year] / nawi[min(y, year)] for y, v in pay])


def record_of(pop, person):
    """The pay that the program holds for this person, by year."""
    rows = pop.careers[pop.careers.person_id == person]
    return rows.set_index("year").earnings.to_dict()


def check_averages(pop, expected):
    """Compare own and shared averages, and the numbers of the cases."""
    for person, option, own, shared, numbers in expected:
        values = cr._averaged(pop, option, None).set_index("person_id")
        row = values.loc[person]
        assert [row.own, row.shared] == pytest.approx(
            [own, shared], rel=1e-12, nan_ok=True
        )
        cases = enumerate(cr.CASES, start=1)
        assert {n for n, case in cases if row[case]} == numbers


def test_person_never_asked_has_no_average(inputs, register):
    rng = random_stream(41)
    person, spouse = choose(inputs, "intact", rng)
    pay = {1990: rng.random()}
    pop = survey(inputs, {person: pay, spouse: {}})
    own = adjusted_pay(inputs, person, pay.items()).item()
    none = np.nan
    check_averages(
        pop,
        [
            # Case 1 is a person without a record.
            (spouse, cr.MAIN, none, none, {1}),
            (spouse, cr.ALL, none, none, {1}),
            (spouse, cr.OWN_ONLY, none, none, {1}),
            # Case 5 is a spouse without one. OWN_ONLY then takes own pay.
            (person, cr.MAIN, own, none, {5}),
            (person, cr.ALL, own / WINDOW, none, {5}),
            (person, cr.OWN_ONLY, own, own, {5}),
        ],
    )
    assert spouse not in set(pop.careers.person_id)
    ranks = cr.Assignments(register, pop).build(cr.SHARED, cr.MAIN).frame
    fifth = register.groups[cr.SHARED].inputs[FIRST]
    assert ranks.set_index("person_id")[fifth].isna()[spouse]


def test_years_without_an_answer_are_no_zeros(inputs):
    rng = random_stream(42)
    person, _ = choose(inputs, "never_married", rng)
    # Zero pay is an answer. The other 28 years or more have none.
    pay = {1985: rng.random(), 1990: 0.0, 1995: rng.random()}
    pop = survey(inputs, {person: pay})
    total = adjusted_pay(inputs, person, pay.items()).sum()
    check_averages(
        pop,
        [
            (person, cr.MAIN, total / 3, total / 3, set()),
            (person, cr.ALL, total / WINDOW, total / WINDOW, set()),
            (person, cr.OWN_ONLY, total / 3, total / 3, set()),
        ],
    )
    assert record_of(pop, person) == pay


def test_married_year_with_only_the_spouse_unknown(inputs):
    rng = random_stream(43)
    person, spouse = choose(inputs, "intact", rng)
    years = 1985, 1990, 1995
    pay = rng.random((HALVES, len(years)))
    theirs = pay[1][:-1]
    pop = survey(
        inputs,
        {
            person: dict(zip(years, pay[0], strict=True)),
            spouse: dict(zip(years[:-1], theirs, strict=True)),
        },
    )
    own = adjusted_pay(inputs, person, zip(years, pay[0], strict=True))
    # The spouse gave no answer for the last year, so half of own pay stays.
    half = np.array([*theirs, 0]) + pay[0]
    half = adjusted_pay(inputs, person, zip(years, half, strict=True)) / 2
    other = adjusted_pay(inputs, spouse, zip(years, theirs, strict=False))
    both = pay.sum(axis=0)[:-1] / HALVES
    both = adjusted_pay(inputs, spouse, zip(years, both, strict=False))
    none = np.nan
    check_averages(
        pop,
        [
            # Case 6 is a married year missing from the spouse's record.
            (person, cr.MAIN, own.mean(), none, {6}),
            (person, cr.ALL, own.sum() / WINDOW, none, {6}),
            (person, cr.OWN_ONLY, own.mean(), half.mean(), {6}),
            # The spouse's own record lacks that year, so it can't matter.
            (spouse, cr.MAIN, other.mean(), both.mean(), set()),
            (spouse, cr.ALL, other.sum() / WINDOW, both.sum() / WINDOW, set()),
            (spouse, cr.OWN_ONLY, other.mean(), both.mean(), set()),
        ],
    )


def test_skipped_survey_years_take_their_neighbors_pay(inputs):
    rng = random_stream(44)
    person, _ = choose(inputs, "never_married", rng)
    a, b, c, d, e = rng.random(5)
    pay = {1994: a, 1996: b, 1998: c, 2002: d, 2010: e}
    pop = survey(inputs, {person: pay})
    # 1995 isn't a skipped year. Neither year beside 2005 or 2007 is known.
    record = pay | {
        1997: (b + c) / 2,
        1999: c,
        2001: d,
        2003: d,
        2009: e,
    }
    mean = adjusted_pay(inputs, person, record.items()).mean()
    check_averages(pop, [(person, cr.MAIN, mean, mean, set())])
    assert record_of(pop, person) == record


@pytest.mark.parametrize("change", ("cent", "gap", "year", "person", "empty"))
def test_other_pay_than_the_cohorts_is_refused(inputs, change):
    data, raws = inputs
    rng = random_stream(45)
    careers = {p: dict(c) for p, c in data.cohort.careers.items()}
    changed = replace(data, cohort=replace(data.cohort, careers=careers))
    assert len(read_opening(changed, raws).pool) == len(careers)
    # In these invented careers, only a year without an answer is zero.
    places = [
        (person, year)
        for person, career in careers.items()
        for year, pay in career.items()
        if (pay == 0) == (change == "gap")
    ]
    person, year = rng.choice(places)
    if change in ("cent", "gap"):
        careers[person][year] += 0.01
    elif change == "year":
        del careers[person][year]
    else:
        careers[max(careers) + 1] = {START: 0.0} if change == "person" else {}
    with pytest.raises(common.GroupBreakdownRefusal, match="careers differ"):
        read_opening(changed, raws)


def test_reading_people_changes_no_input(inputs):
    data, raws = inputs
    pop = read_opening(data, raws)
    assert opening.track_a_cohort_sha256(data.cohort) == data.cohort.seal
    made = raws[WAVE].provenance["input_frames_sha256"]
    assert psid2010.input_frames_sha256(raws[WAVE]) == made
    # The builder adds its own columns to the people that it's given.
    assert list(pop.pool) == [
        "person_id",
        "birth_year",
        "weight",
        "birth_cohort",
    ]


@pytest.mark.parametrize("test", (*cr.PROJECTIONS, "uniform_cut"))
def test_file_says_which_years_are_on_record(test, register):
    results = cr.Results(cr.SETTINGS[test], [], None, {}, (START,))
    document = cr.public_document(results, cr.Marks({}, {}), register)
    for sentence in (
        "A record starts no earlier than 1968 and age 22.",
        "A year is on it if our survey data give the person's pay for that "
        "year, even if that's zero.",
        "From 1997 on, the survey skips every other year.",
        "A skipped year gets the average of the pay in the year before and "
        "the year after it, or the pay of the one that we have.",
        "No other year is on record, so the main option leaves it out and "
        "doesn't take it for zero pay.",
        "A spouse's record works the same way.",
    ):
        # Test 2 reads the survey's answers, with no skipped year filled in.
        assert (sentence in document["earnings"]) == (test in cr.PROJECTIONS)


@pytest.mark.parametrize("test", (*cr.PROJECTIONS, "uniform_cut"))
def test_only_a_filled_in_year_can_raise_the_average(test, register):
    _, block = synthetic_group(register, random_stream(46))
    table, group = cr.FIG3, cr.SHARED
    if test == "uniform_cut":
        table, group = cr.T19, cr.COUPLE
    block = replace(block, table=table, group=group, option=cr.ALL)
    results = cr.Results(cr.SETTINGS[test], [block], None, {}, (START,))
    marks = cr.Marks({group: set()}, {})
    text = cr.public_document(results, marks, register)["earnings"]
    below = "So a person with gaps can come out below their true average, "
    above = f"{below}or above it if a filled-in year is too high. The people "
    never = f"{below}but never above it. The people "
    # Test 2 reads the survey's answers, with no skipped year filled in.
    assert (above in text) == (test in cr.PROJECTIONS)
    assert (never in text) == (test not in cr.PROJECTIONS)


@pytest.mark.parametrize("test", (*cr.PROJECTIONS, "uniform_cut"))
@pytest.mark.parametrize(
    "sentence",
    (
        "Pay for 1993 and later years, and for wives also 1992, leaves out "
        "what people earn from their own unincorporated business or farm.",
        "We take marital status from the dates of a person's marriages. A "
        "marriage without a reported end goes on, also after the person's "
        "last report. Between marriages, the person is widowed or divorced. "
        "If a marriage lacks a date, or nobody knows how it ended, the status "
        "can be unknown in years that no dated marriage covers.",
        "Case shares overlap, but a missing wage index counts only people "
        "whom no other case leaves out in that option.",
    ),
    ids=("business", "marriages", "index"),
)
def test_file_says_what_the_survey_leaves_open(test, sentence, register):
    results = cr.Results(cr.SETTINGS[test], [], None, {}, (START,))
    document = cr.public_document(results, cr.Marks({}, {}), register)
    assert sentence in document["earnings"]


def test_last_known_marital_status_lasts(inputs):
    data, raws = inputs
    rng = random_stream(47)
    person, spouse = choose(inputs, "intact", rng)
    single, _ = choose(inputs, "never_married", rng)
    # Nobody reports on marriages after 1986, but they report pay for 1995.
    history = raws[WAVE].marriage_history.assign(most_recent_report_year=1986)
    raw = replace(raws[WAVE], marriage_history=history)
    years = 1985, 1995
    first, second, third = rng.random((3, len(years)))
    people = {person: first, spouse: second, single: third}
    pop = survey(
        (data, {WAVE: raw}),
        {p: dict(zip(years, v, strict=True)) for p, v in people.items()},
    )
    expected = []
    for who, own, shared in (
        (person, first, (first + second) / HALVES),
        (single, third, third),
    ):
        means = [
            adjusted_pay(inputs, who, zip(years, v, strict=True)).mean()
            for v in (own, shared)
        ]
        expected.append((who, cr.MAIN, *means, set()))
    check_averages(pop, expected)


def test_future_spouse_record(inputs):
    # The 1936 cohort's income year is at age 67. A spouse seen only
    # later has no record as of that income year, so own pay counts in full.
    args, person, spouse = example_careers(inputs[0].params)
    careers, persons, params, marriages = args
    pool = persons[persons.person_id == person].copy()
    pool["income_year"] = pool.birth_year + 67
    careers = careers[careers.person_id == person].copy()
    year = pool.income_year.item()
    future = careers.assign(person_id=spouse, year=year + 1)
    pop = cr.Population(
        pool, pool, pd.concat([careers, future]), marriages, params, {}
    )
    values = cr._averaged(pop, cr.OWN_ONLY, None)
    base = params.nawi[pool.birth_year.item() + INDEX_AGE]
    pay = careers.earnings.item() * base / params.nawi[careers.year.item()]
    assert values.shared.item() == pytest.approx(pay)
    assert values["spouse unknown or without a career"].item()
    assert not values["spouse year missing"].item()


def test_unindexed_gap_before_first_record(inputs):
    # Born in 1925, married in 1946, with covered years at 60 and 62.
    # No wage index is needed in early gaps or for the spouse's extra year.
    rng = random_stream(17)
    args, person, spouse = example_careers(inputs[0].params)
    _, persons, params, (episodes, _) = args
    birth = 1925
    people = persons[persons.person_id == person].assign(birth_year=birth)
    history = episodes[episodes.person_id == person].assign(start_year=1946)
    years = [birth + INDEX_AGE, birth + LAST_AGE]
    own, partner = rng.random((HALVES, len(years)))
    careers = pd.DataFrame(
        dict(
            person_id=[person] * len(years) + [spouse] * (len(years) + 1),
            year=years + years + [birth + FIRST_AGE],
            earnings=[*own, *partner, rng.random()],
        )
    )
    args = careers, people, params, (history, {person})
    assert birth + FIRST_AGE not in params.nawi
    for option, divisor in ((cr.MAIN, len(years)), (cr.ALL, WINDOW)):
        values = cr.averages(*args, option)
        assert not values[list(cr.CASES)].any().any()
        # At and after age 60 pay is already in the index year's units.
        assert values.own.item() == pytest.approx(
            own.sum() / divisor, rel=1e-12
        )
        assert values.shared.item() == pytest.approx(
            (own + partner).sum() / HALVES / divisor, rel=1e-12
        )


def test_weighted_fifths_and_pools(register):
    rng = random_stream(18)
    frame = pd.DataFrame(
        dict(
            person_id=rng.permutation(PEOPLE),
            observation_id=rng.permutation(PEOPLE),
            weight=rng.integers(1, PEOPLE, PEOPLE),
            own=rng.random(PEOPLE),
            shared=rng.random(PEOPLE),
            # Distinct ten-year cohorts in the opening sample.
            birth_cohort=rng.choice([1936, 1945], PEOPLE),
        )
    )

    # Unique amounts: every fifth of the weight strictly below the
    # person advances their rank by one, including exact fifths.
    def expected(column, within):
        values = frame[column]
        fifths = len(register.groups[cr.SHARED].rows)
        answer = []
        for i, amount in values.items():
            weights = frame.weight
            if within:
                weights = weights[frame.birth_cohort == frame.birth_cohort[i]]
            below = weights[values.loc[weights.index] < amount].sum()
            answer.append(1 + fifths * below // weights.sum())
        return answer

    for group, option, column, within in (
        (cr.OWN, cr.MAIN, "own", False),
        (cr.COUPLE, cr.MAIN, "shared", False),
        (cr.SHARED, cr.MAIN, "shared", True),
        (cr.SHARED, cr.POOLED, "shared", False),
    ):
        config = projection.TrackAConfig() if group == cr.SHARED else None
        pop = cr.Population(frame, frame, None, (), None, {}, config=config)
        builder = cr.Assignments(register, pop)
        builder.pools[cr.MAIN] = frame
        built = builder.build(group, option)
        key = register.groups[group].inputs[FIRST]
        assert built.frame[key].tolist() == expected(column, within)


def test_some_college(poverty, register):
    pop, _ = poverty
    rng = random_stream(19)
    # Both options agree below 13 and from 16. The register moves 13–15.
    frame = pop.frame.assign(
        education_years=rng.integers(13, 16, len(pop.frame))
    )
    builder = cr.Assignments(register, replace(pop, frame=frame))
    for option, key in ((cr.MAIN, "high_school"), (cr.COLLEGE, "college")):
        assignment = builder.assign(cr.T19, option)
        np.testing.assert_array_equal(
            assignment.mask(cr.EDUCATION, key), frame.sex.notna()
        )


def test_half_of_labor_years(register):
    rng = random_stream(20)
    # The last whole number below half of ages 22–62, and the first above.
    birth = 1936
    sizes = (WINDOW // HALVES, WINDOW // HALVES + 1)
    people = pd.DataFrame(
        dict(
            person_id=rng.permutation(len(sizes)),
            observation_id=rng.permutation(len(sizes)),
            birth_year=birth,
            last_year=birth + 67,
        )
    )
    history = pd.DataFrame(
        [
            (p, birth + FIRST_AGE + i, rng.random())
            for p, size in zip(people.person_id, sizes, strict=True)
            for i in range(size)
        ],
        columns=["person_id", "year", "earnings"],
    )
    pop = cr.Population(people, people, history, (), None, {})
    builder = cr.Assignments(register, pop)
    low, high = register.groups[cr.LABOR].inputs
    observed = builder.build(cr.LABOR, cr.MAIN).frame
    bounds = builder.build(cr.LABOR, cr.BOUNDS).frame
    for field in (low, high):
        assert pd.isna(observed[field].iloc[FIRST])
        assert observed[field].iloc[-1] == WINDOW
    assert bounds[low].tolist() == list(sizes)
    assert bounds[high].tolist() == [WINDOW] * len(sizes)


def test_shared_coverage_and_own_only(register):
    rng = random_stream(21)
    sample, block = synthetic_group(register, rng)
    frame = sample.frame.assign(
        observation_id=sample.frame.person_id, sex="male"
    )
    sample = replace(sample, frame=frame)
    pop = cr.Population(frame, frame, None, (), None, {})
    builder = cr.Assignments(register, pop)
    missing = np.logical_or.reduce([c.mask for c in block.cells[:-HALVES]])
    # Only cases 3, 5 and 6 are retained, even though their flags remain set.
    kept = {3, 5, 6}
    for number, case in enumerate(cr.CASES, start=1):
        frame[case] = ~missing if number in kept else missing
    builder.pools[cr.OWN_ONLY] = frame
    assignment = SimpleNamespace(unclassified_mask=lambda group: missing)
    shares, low = cr._coverage(
        cr.COUPLE, assignment, builder, cr.OWN_ONLY, sample
    )
    fraction = frame.weight[missing].sum() / frame.weight.sum()
    assert 1 / HALVES < fraction < (EVENTS - 1) / EVENTS
    assert low
    assert shares["all left out"] == round(PERCENT * fraction)
    for number, case in enumerate(cr.CASES, start=1):
        assert shares[case] == (
            FIRST if number in kept else round(PERCENT * fraction)
        )
    item = cr._public_block(
        replace(block, left_out=shares, low_coverage=low, option=cr.OWN_ONLY),
        set(),
        register,
    )
    assert "Under half" in item["warning"]
    assert item["left_out_percent"] == shares


def figures(register, sample, masks, estimates):
    blocks = []
    for table, group in ((cr.FIG2, cr.AGE), (cr.FIG3, cr.SHARED)):
        cells = [
            cr.Cell(row.key, sample.counts(mask), estimates, mask)
            for row, mask in zip(
                register.groups[group].rows, masks, strict=True
            )
        ]
        blocks.append(cr.Block(table, group, cr.MAIN, cells, {}))
    return cr.Results(cr.SETTINGS["fra68"], blocks, sample, {})


def test_projection_public_cells(register):
    rng = random_stream(22)
    # One reform-only recipient per group in the first draw. In the
    # second, only reform loses recipients. The minimum rounds up.
    size = rng.integers(PEOPLE + ROUND_TO // HALVES + 1, PEOPLE + ROUND_TO)
    full = size + ROUND_TO * HALVES
    groups = len(register.groups[cr.AGE].rows)
    ids = rng.permutation(full * groups)
    weights = rng.random(len(ids))
    draws = tuple(range(HALVES))
    config = cr.profile.ColaAgeProfileConfig(
        draw_indices=draws, allow_membership_difference=True
    )
    rows = []
    for draw in draws:
        for pid in ids:
            current = draw != FIRST or pid % full != FIRST
            base = rng.random() if current else FIRST
            receives = draw == FIRST or pid % full < size
            reform = rng.random() if receives else FIRST
            rows.append(
                dict(
                    draw=draw,
                    person_id=pid,
                    family_unit_id=pid,
                    birth_year=END - LAST_AGE,
                    weight=weights[pid],
                    beneficiary_base=current,
                    beneficiary_reform=receives,
                    benefit_base=base,
                    benefit_reform=reform,
                    benefit_components={
                        config.components[FIRST]: dict(
                            base=base, reform=reform
                        )
                    },
                )
            )
    frame = pd.DataFrame(rows)
    sample = cr.Sample.from_population(
        SimpleNamespace(frame=frame, config=config, projection=True)
    )
    masks = [(frame.person_id // full == i).to_numpy() for i in range(groups)]
    # Check every contributing count, including the individual-change mask.
    assert all(domain.sum() == len(ids) for domain in sample.recipients)
    assert [c.people for c in sample.counts(masks[FIRST])] == [
        full - 1,
        full,
        full - 1,
        full,
        size,
        size,
    ]
    expected, estimates = {}, []
    for statistic in ("ratio_of_scenario_means", "mean_of_individual_ratios"):
        mean, sd, gap = rng.random(3)  # value, draw SD and half-sample gap
        estimates.append(
            cr._estimate(
                SimpleNamespace(
                    statistic=statistic,
                    value=mean,
                    uncertainty=dict(sample_sd=sd, floor=dict(mean=gap)),
                )
            )
        )
        expected[statistic] = dict(
            percent=round(mean, 1),
            draw_sd=round(sd, 2),
            half_sample_gap=round(gap, 2),
        )
    results = figures(register, sample, masks, tuple(estimates))
    results.blocks.append(replace(results.blocks[-1], option=cr.ALL))
    doc = checked_document(results, register)
    assert (
        "smallest count in any draw and under either policy" in doc["people"]
    )
    assert "Every year after 2010 counts as zero." in doc["earnings"]
    assert "times the years on record, divided by 41." in doc["earnings"]
    for table, labels in (
        (cr.FIG2, ["from the blind test"]),
        (cr.FIG3, list(common.POST_HOC_LABELS)),
    ):
        block = doc["tables"][table]["groups"][FIRST]
        assert block["labels"] == labels
        row = block["rows"][FIRST]
        assert row["people"] == PEOPLE + ROUND_TO
        assert row["results"] == expected
    assert (
        doc["tables"][cr.FIG3]["groups"][-1]["missing_spouse"]
        == "NOT_COMPUTED"
    )


def test_minimum_public_cells_and_complement(minimum_parent, register):
    rng = random_stream(23)
    document = copy.deepcopy(minimum_parent.document)
    expected = {}
    cells = document["rows"]["MS0"]["tabulation"]["cells"]
    n = int(rng.integers(PEOPLE, PEOPLE + ROUND_TO))
    for item in cells:
        size = n * HALVES if item["row"] == "all" else n
        share, error, gap = rng.random(3)  # percent, standard error and gap
        item.update(
            defined=True,
            unweighted_n=size,
            unweighted_receiving=size // HALVES,
            share_percent=share,
            design_se=dict(se=error),
            floor=dict(mean=gap),
        )
        if item["row"] == "all":
            expected[f"option_{item['option']}"] = dict(
                percent=round(share, 1),
                design_se=round(error, 2),
                half_sample_gap=round(gap, 2),
            )

    def report():
        blocks = cr.minimum_blocks(document, register)
        results = cr.Results(cr.SETTINGS["minimum_benefit"], blocks, None, {})
        return checked_document(results, register)["tables"][cr.T6]["groups"]

    total, sexes = report()
    assert total["rows"][FIRST]["results"] == expected
    assert all("people" in r for r in sexes["rows"])
    victim = next(c for c in cells if c["row"] != "all")
    victim["unweighted_receiving"] = n - int(rng.integers(1, EVENTS))
    _, hidden = report()
    assert all("reason" in r for r in hidden["rows"])


def change_members(cell, mask, sample):
    cell.mask = mask
    cell.counts = sample.counts(mask)


def test_rank_checks_small_neighbors_and_copied_rows(register):
    rng = random_stream(24)
    sample, block = synthetic_group(register, rng)
    masks = [c.mask for c in block.cells]
    estimates = tuple(
        cr.Estimate(s, *rng.random(3)) for s in cr.PROJECTION_STATS
    )
    # Both partitions have the same small first row. Though hidden here,
    # the copied age row reveals the new fifth exactly.
    first, second, *rest = masks
    small = first & (sample.frame.person_id.to_numpy() < EVENTS)
    assert small.sum() == EVENTS
    masks = [small, second | (first & ~small), *rest]
    results = figures(register, sample, masks, estimates)
    with pytest.raises(common.GroupBreakdownRefusal, match="reconstructible"):
        checked_document(results, register)

    # Empty first fifth. The secondary row alone can be reconstructed
    # from the copied age partition but meets all the limits.
    results = figures(register, sample, [first, second, *rest], estimates)
    cells = results.blocks[-1].cells
    change_members(cells[FIRST], np.zeros_like(first), sample)
    change_members(cells[-1], first | cells[-1].mask, sample)
    doc = checked_document(results, register)
    rows = doc["tables"][cr.FIG3]["groups"][FIRST]["rows"]
    assert sum("reason" in r for r in rows) == HALVES


def test_dropped_option_releases_only_notice(register):
    rng = random_stream(25)
    sample, block = synthetic_group(register, rng)
    estimates = tuple(
        cr.Estimate(s, *rng.random(3)) for s in cr.PROJECTION_STATS
    )
    results = figures(
        register, sample, [c.mask for c in block.cells], estimates
    )
    changed = copy.deepcopy(results.blocks[-1])
    changed.option = cr.ALL
    row = changed.cells[FIRST]
    # Only leavers. Leave just under 100 people and remove fewer than 100.
    retained = rng.choice(
        np.flatnonzero(row.mask), size=PEOPLE - 1, replace=False
    )
    mask = np.zeros_like(row.mask)
    mask[retained] = True
    change_members(row, mask, sample)
    changed.left_out = {"all left out": cr.FEW}
    results.blocks.append(changed)
    doc = checked_document(results, register)
    entry = doc["tables"][cr.FIG3]
    assert [b["option"] for b in entry["groups"]] == [cr.MAIN]
    assert all("results" in r for r in entry["groups"][FIRST]["rows"])
    assert entry["not_printed"] == {
        cr.SHARED: {
            cr.ALL: (
                "Not printed: beside the other results, this option could show "
                "something about a small group."
            )
        }
    }
    assert (
        "An alternative that isn't printed hides no row."
        in doc["small_groups"]
    )
    entry["not_printed"][cr.SHARED][cr.ALL] = dict(
        left_out_percent=changed.left_out
    )
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.check_public(doc, results, register)


def test_compare_each_kept_option_per_group(register):
    rng = random_stream(26)
    sample, main = synthetic_group(register, rng)
    early, late = copy.deepcopy(main), copy.deepcopy(main)
    early.option, late.option = cr.ALL, cr.OWN_ONLY
    # Both lose at least 100 relative to main, but differ by one person.
    row = max(main.cells, key=lambda c: c.n)
    idx = rng.permutation(np.flatnonzero(row.mask))
    for option, count in ((early, PEOPLE), (late, PEOPLE + 1)):
        mask = row.mask.copy()
        mask[idx[:count]] = False
        cell = next(c for c in option.cells if c.key == row.key)
        change_members(cell, mask, sample)
    # Reverse input order. The plan settles ALL_AGES first in both tables.
    blocks = [late, main, early]
    blocks += [replace(b, table=cr.T21) for b in blocks]
    # A separate group may drop ALL_AGES without affecting shared fifths.
    own = replace(main, group=cr.OWN)
    changed = copy.deepcopy(own)
    changed.option = cr.ALL
    cell = changed.cells[FIRST]
    mask = cell.mask.copy()
    mask[rng.choice(np.flatnonzero(mask))] = False
    change_members(cell, mask, sample)
    results = cr.Results({}, [*blocks, own, changed], sample, {})
    marks = cr.suppress(results)
    assert set(marks.dropped) == {(cr.COUPLE, cr.OWN_ONLY), (cr.OWN, cr.ALL)}
    assert row.key in marks.hidden[cr.COUPLE]


def test_few_nonpoor_in_either_direction(register):
    rng = random_stream(27)
    sample, main = synthetic_group(register, rng)
    row = main.cells[FIRST]
    for column in ("poor_baseline", "poor_reform"):
        # Start with everyone poor. Exactly 1–9 of the 100 movers are
        # nonpoor, so the change fails even though both size limits pass.
        movers = rng.choice(
            np.flatnonzero(row.mask), size=PEOPLE, replace=False
        )
        few = rng.choice(movers, size=rng.integers(1, EVENTS), replace=False)
        sample.frame[column] = True
        sample.frame.loc[few, column] = False
        change_members(row, row.mask, sample)
        assert row.key in cr.hide([main], sample)[FIRST]
        changed = copy.deepcopy(main)
        mask = row.mask.copy()
        mask[movers] = False
        change_members(changed.cells[FIRST], mask, sample)
        for before, after in ((main, changed), (changed, main)):
            _, dropped = cr.hide(
                [before, replace(after, option=cr.ALL)], sample
            )
            assert cr.ALL in dropped
        sample.frame[column] = True
    for value in (FIRST, EVENTS, PEOPLE - EVENTS, PEOPLE):
        assert not cr.Counts(PEOPLE, FAMILIES, (value,)).small()
    for value in (EVENTS - 1, PEOPLE - EVENTS + 1):
        assert cr.Counts(PEOPLE, FAMILIES, (value,)).small()


def test_half_hidden_uses_smallest_draw(register):
    rng = random_stream(28)
    sample, block = synthetic_group(register, rng)
    # Four rows, one too small. The second row has the smallest minimum
    # and largest maximum. Exactly half the rows must remain visible.
    block.cells = block.cells[: len(register.groups[cr.LABOR].rows)]
    a, b, c, d = block.cells
    low, middle, high = sorted(
        rng.choice(np.arange(PEOPLE, PEOPLE + ROUND_TO), size=3, replace=False)
    )
    for cell, sizes in (
        (a, (PEOPLE - 1, PEOPLE - 1)),
        (b, (high, low)),
        (c, (middle, middle)),
        (d, (high, high)),
    ):
        cell.counts = tuple(cr.Counts(n, FAMILIES) for n in sizes)
    assert cr.hide([block], sample)[FIRST] == {a.key, b.key}


def test_next_hidden_across_options(register):
    rng = random_stream(29)
    sample, main = synthetic_group(register, rng)
    # Use disjoint rows of increasing sizes. The smallest is just below
    # the limit. Swap the second and last rows in a safe alternative.
    sizes = [
        PEOPLE - 1,
        *sorted(
            rng.choice(
                np.arange(PEOPLE, PEOPLE + EVENTS),
                size=len(main.cells) - 1,
                replace=False,
            )
        ),
    ]
    ids = sample.frame.person_id.to_numpy()
    assert sum(sizes) <= len(ids)
    start = FIRST
    for cell, size in zip(main.cells, sizes, strict=True):
        change_members(cell, (start <= ids) & (ids < start + size), sample)
        start += size
    changed = copy.deepcopy(main)
    changed.option = cr.ALL
    first, second, *rest = main.cells
    change_members(changed.cells[1], rest[-1].mask, sample)
    change_members(changed.cells[-1], second.mask, sample)
    # The second and last tie on minimum, so the earlier row wins.
    # Their maxima both exceed the third row's count.
    hidden, dropped = cr.hide([main, changed], sample)
    assert not dropped
    assert hidden == {first.key, second.key}


AMOUNTS = ("own", "shared")


def print_all(results, register):
    """The file's tables with every row shown, however small."""
    marks = cr.Marks({b.group: set() for b in results.blocks}, {})
    return cr.public_document(results, marks, register)["tables"]


def fifths(pool, amount, within=False):
    """Every fifth of the weight strictly below a person adds one."""
    rank = pd.Series(np.nan, pool.index)
    known = pool[pool[amount].notna()]
    cohorts = known.birth_cohort if within else np.zeros(len(known))
    for _, part in known.groupby(cohorts):
        below = [part.weight[part[amount] < v].sum() for v in part[amount]]
        rank[part.index] = 1 + 5 * np.array(below) // part.weight.sum()
    return rank.set_axis(pool.person_id)


def average_pay(pop):
    """Each option's averages, without the program's choice between them."""
    found = {cr.MAIN: [], cr.OWN_ONLY: []}
    years = [None] if pop.projection else pop.pool.income_year.unique()
    for year in years:
        part, records = pop.pool, pop.careers
        if year is not None:
            part = part[part.income_year == year]
            records = records[records.year <= year]
        people = part[["person_id", "birth_year"]]
        for option, parts in found.items():
            # The averages of each person have their own tests above.
            pay = cr.averages(
                records, people, pop.params, pop.marriages, option
            )
            parts.append(part.merge(pay, on="person_id"))
    pools = {k: pd.concat(v, ignore_index=True) for k, v in found.items()}
    main = pools[cr.MAIN]
    # OWN_ONLY has an average for some people whom the main option leaves out.
    assert (main.shared.isna() & pools[cr.OWN_ONLY].shared.notna()).any()
    # A year without a record counts as zero.
    pools[cr.ALL] = main.assign(
        **{k: main[k] * main.n_ages_covered / WINDOW for k in AMOUNTS}
    )
    # The pooled option changes the ranking alone.
    pools[cr.POOLED] = main
    return pools


def poverty_rows(pop, pools):
    """Who belongs in each row, from the people's own fields."""
    frame = pop.frame
    sexes = {s: frame.sex.isin([s]) for s in ("female", "male")}
    marital = {
        m: frame.marital_status.isin([m])
        for m in ("married", "widowed", "divorced", "never_married")
    }
    race = {
        key: frame.race_ethnicity_report4.isin([label])
        for key, label in (
            ("white_non_hispanic", "White, non-hispanic"),
            ("black_non_hispanic", "Black, non-hispanic"),
            ("hispanic", "Hispanic"),
            ("other", "Other"),
        )
    }
    years = frame.education_years.to_numpy(float, na_value=np.nan)

    def school(college):
        return dict(
            dropout=years < 12,
            high_school=(years >= 12) & (years < college),
            college=years >= college,
        )

    pay = pop.careers[pop.careers.person_id.isin(frame.person_id)]
    births = pay.person_id.map(frame.set_index("person_id").birth_year)
    pay = pay[(pay.year - births).between(FIRST_AGE, LAST_AGE)]

    def count(records):
        found = frame.person_id.map(records.person_id.value_counts())
        return found.fillna(FIRST).to_numpy(int)

    seen = count(pay[pay.earnings.notna()])
    worked = count(pay[pay.earnings > 0])
    # Fewer than half the years give no row, except in the bounds.
    enough = HALVES * seen >= WINDOW
    scaled = np.where(enough, WINDOW * worked // np.maximum(seen, 1), -1)

    def labor(low, high):
        return {
            key: (low >= a) & (high <= b)
            for key, a, b in (
                ("years_under_20", 0, 19),
                ("years_20_29", 20, 29),
                ("years_30_34", 30, 34),
                ("years_35_plus", 35, WINDOW),
            )
        }

    def fifth(option, amount):
        rank = frame.person_id.map(fifths(pools[option], amount))
        return {f"fifth_{i}": rank.eq(i) for i in range(1, 6)}

    main = {
        "boomers_race": race,
        cr.EDUCATION: school(16),
        cr.LABOR: labor(scaled, scaled),
        cr.OWN: fifth(cr.MAIN, "own"),
        cr.COUPLE: fifth(cr.MAIN, "shared"),
    }
    together = main | {
        "boomers_gender": sexes,
        "boomers_marital": marital,
        "boomers_gender_marital": {
            f"{s}_{m}": sexes[s] & marital[m] for s in sexes for m in marital
        },
    }
    rows = {(group, cr.MAIN): row for group, row in together.items()}
    for group, row in together.items():
        rows[group, cr.APART] = {k: m & ~pop.separated for k, m in row.items()}
    rows[cr.EDUCATION, cr.COLLEGE] = school(13)
    rows[cr.LABOR, cr.BOUNDS] = labor(worked, worked + WINDOW - seen)
    rows[cr.OWN, cr.ALL] = fifth(cr.ALL, "own")
    rows[cr.COUPLE, cr.ALL] = fifth(cr.ALL, "shared")
    rows[cr.COUPLE, cr.OWN_ONLY] = fifth(cr.OWN_ONLY, "shared")
    # Unknown sex counts in Total only.
    known = frame.sex.notna().to_numpy()
    everyone = {cr.TOTAL: np.ones(len(frame), dtype=bool)}
    return {(cr.TOTAL, cr.MAIN): everyone} | {
        name: {k: np.asarray(m, dtype=bool) & known for k, m in row.items()}
        for name, row in rows.items()
    }


def figure_rows(pop, pools):
    """Who belongs in each age group and fifth, from the people's own ages."""
    frame = pop.frame
    ages = dict(
        age_50_61=(50, 61),
        age_62_64=(62, 64),
        age_65_69=(65, 69),
        age_70_79=(70, 79),
        age_80_plus=(80, np.inf),
    )
    rows = {
        (cr.AGE, cr.MAIN): {
            key: frame.age.between(*limits).to_numpy()
            for key, limits in ages.items()
        }
    }
    for option, pool in pools.items():
        rank = fifths(pool, "shared", within=option != cr.POOLED)
        place = frame.person_id.map(rank)
        rows[cr.SHARED, option] = {
            f"fifth_{i}": place.eq(i).to_numpy() for i in range(1, 6)
        }
    return rows


def with_amounts(pop):
    """The projected people with what each policy pays them."""
    frame = pop.frame.copy()
    for side in ("base", "reform"):
        paid = [
            sum(parts[c][side] for c in pop.config.components if c in parts)
            for parts in frame.benefit_components
        ]
        frame[side] = np.where(frame[f"beneficiary_{side}"], paid, FIRST)
    return frame


def recipients(pop, frame):
    """Who is paid in each draw: now, under the reform and under both.

    These people can be the same in all three. In
    test_projection_public_cells, the three numbers differ.
    """
    base, reform = frame.base > 0, frame.reform > 0
    return [
        (frame.draw.eq(draw) & paid).to_numpy()
        for draw in pop.config.draw_indices
        for paid in (base, reform, base & reform)
    ]


def check_people(results, tables, frame, rows, domains):
    """Compare each row's numbers with a count of its own members."""
    poor = [f for f in ("poor_baseline", "poor_reform") if f in frame]
    frame = frame[["person_id", "family_unit_id", *poor]]

    def count(mask):
        part = frame[mask]
        return (
            part.person_id.nunique(),
            part.family_unit_id.nunique(),
            tuple(part.person_id[part[flag]].nunique() for flag in poor),
        )

    counts = {
        (*name, key): [count(mask & domain) for domain in domains]
        for name, row in rows.items()
        for key, mask in row.items()
    }
    expected = {
        (b.table, b.group, b.option, key): counts[b.group, b.option, key]
        for b in results.blocks
        for key in rows[b.group, b.option]
    }
    # These numbers decide which rows are hidden.
    assert expected == {
        (b.table, b.group, b.option, cell.key): [
            (n.people, n.families, n.events) for n in cell.counts
        ]
        for b in results.blocks
        for cell in b.cells
    }
    assert {
        place: round(min(n for n, *_ in numbers) / ROUND_TO) * ROUND_TO
        for place, numbers in expected.items()
    } == {
        (table, b["group"], b["option"], row["key"]): row["people"]
        for table, entry in tables.items()
        for b in entry["groups"]
        for row in b["rows"]
    }


def fuller_careers(pop, rng):
    """Pay in some of the years for the people, in all for their spouses."""
    people = pop.frame.person_id.to_numpy(int)
    births = pop.frame.birth_year
    years = np.arange(births.min() + FIRST_AGE, births.max() + LAST_AGE + 1)
    spouses = pop.marriages[0].spouse_person_id.dropna().to_numpy(int)
    ids = np.union1d(people, spouses)
    # Each person has their own chance of a record and of any pay in it.
    record, paid = rng.uniform(0.3, 1, (HALVES, len(ids), 1))
    record[~np.isin(ids, people)] = 1
    draws = rng.random((HALVES, len(ids), len(years)))
    person, year = np.nonzero(draws[0] < record)
    pay = np.where(draws[1] < paid, rng.random(draws[1].shape), 0)
    return pd.DataFrame(
        dict(
            person_id=ids[person],
            year=years[year],
            earnings=pay[person, year],
        )
    )


def fuller_people(pop):
    """Half of the married are separated, so that every option has rows."""
    rng = random_stream(30)
    apart = rng.choice([True, False], len(pop.frame))
    apart &= pop.frame.marital_status.isin(["married"]).to_numpy(bool)
    return replace(pop, separated=apart, careers=fuller_careers(pop, rng))


def repeat_people(pop, pools, rows, domains, patch, rng):
    """Repeat people so that each row of a group has its own number of them.

    Each copy is another person with the same fields and averages, and two
    copies share a family. Only the first has a weight, so that the fifths
    stay the same.
    """
    people = pd.Index(pop.pool.person_id)
    who = people.get_indexer(pop.frame.person_id)
    names = [name for name, row in rows.items() for _ in row]
    members = np.array(
        [
            [m & d for d in domains]
            for row in rows.values()
            for m in row.values()
        ]
    )
    # A row that is empty in some draw prints zero, however many copies.
    filled = members.any(axis=2).all(axis=1)
    members = members.astype(float)
    most = HALVES * PEOPLE
    for _ in range(PEOPLE * PEOPLE):
        times = rng.integers(1, most, len(people), endpoint=True)
        counts = np.round((members @ times[who]).min(axis=1) / ROUND_TO)
        shown = [
            place
            for place, some in zip(
                zip(names, counts, strict=True), filled, strict=True
            )
            if some
        ]
        if counts[filled].all() and len(set(shown)) == len(shown):
            break
    else:
        pytest.fail("no repetition gives every row its own number")
    start = np.cumsum(times) - times

    def repeated(table, place):
        often = times[place]
        source = np.repeat(np.arange(len(table)), often)
        copy = np.arange(len(source)) - (np.cumsum(often) - often)[source]
        out = table.iloc[source].reset_index(drop=True)
        out["person_id"] = start[place][source] + copy
        out["weight"] = np.where(copy == 0, out.weight, 0)
        if "observation_id" in out:
            out["observation_id"] = [str(i) for i in out.person_id]
        if "family_unit_id" in out:
            family = pd.factorize(table.family_unit_id)[0][source]
            out["family_unit_id"] = family * most + copy // HALVES
        return source, out

    source, frame = repeated(pop.frame, who)
    original, pool = repeated(pop.pool, np.arange(len(people)))
    ids = pd.DataFrame(
        dict(original=people[original], person_id=pool.person_id)
    )
    careers = pop.careers.rename(columns=dict(person_id="original"))
    careers = careers.merge(ids, on="original").drop(columns="original")

    def averaged(_, option, main):
        fields = [*AMOUNTS, "n_ages_covered", *cr.CASES]
        pay = pools[option].set_index("person_id")[fields]
        pay = pay.loc[people[original]].reset_index(drop=True)
        return pd.concat([pool, pay], axis=1)

    # The two tests of the rows' own shares and means compare the averages.
    patch.setattr(cr, "_averaged", averaged)
    many = replace(
        pop,
        frame=frame,
        pool=pool,
        careers=careers,
        separated=None if pop.separated is None else pop.separated[source],
    )
    again = {n: {k: m[source] for k, m in r.items()} for n, r in rows.items()}
    return many, again, [domain[source] for domain in domains]


def test_new_poverty_rows_print_their_own_shares(poverty, register):
    pop = fuller_people(poverty[0])
    frame = pop.frame
    results = cr.tabulate(pop, cut_settings(), register)
    tables = print_all(results, register)
    members = poverty_rows(pop, average_pay(pop))
    check_people(results, tables, frame, members, [np.ones(len(frame), bool)])

    def share(flag, mask):
        part = frame[mask]
        if not part.weight.sum():
            return None
        return round(PERCENT * np.average(part[flag], weights=part.weight), 1)

    for table, flag, statistic in (
        (cr.T19, "poor_baseline", "poverty_rate_current_law"),
        (cr.T21, "poor_reform", "poverty_rate_proposal"),
    ):
        printed = {
            (b["group"], b["option"]): {
                r["key"]: r["results"][statistic]["percent"] for r in b["rows"]
            }
            for b in tables[table]["groups"]
        }
        assert printed == {
            name: {key: share(flag, mask) for key, mask in row.items()}
            for name, row in members.items()
        }
        copied = {
            (b["group"], b["option"])
            for b in tables[table]["groups"]
            if b["labels"] == ["from the blind test"]
        }
        marital = ("boomers_marital", "boomers_gender_marital")
        assert copied == {
            (group, cr.MAIN)
            for group in (cr.TOTAL, "boomers_gender", *marital)
        }
        # Every group has rows that print different numbers.
        assert all(
            len({*r.values()} - {None}) > 1
            for (group, _), r in printed.items()
            if group != cr.TOTAL
        )
        # Other averages change some number in each group that they rank.
        for group, option in printed:
            if option in (cr.ALL, cr.OWN_ONLY):
                assert printed[group, option] != printed[group, cr.MAIN]


def test_new_figure_rows_print_their_own_means(projected, register):
    *_, replay, pop = projected
    results = cr.tabulate(pop, cr.SETTINGS[replay.exercise], register)
    tables = print_all(results, register)
    frame = with_amounts(pop)
    rows = figure_rows(pop, average_pay(pop))
    check_people(results, tables, frame, rows, recipients(pop, frame))

    def changes(part):
        """The change in the mean benefit, and the mean of own changes."""
        base, reform = part[part.base > 0], part[part.reform > 0]
        both = base[base.reform > 0]
        before = np.average(base.base, weights=base.weight)
        after = np.average(reform.reform, weights=reform.weight)
        own = np.average(both.reform / both.base, weights=both.weight)
        return after / before - 1, own - 1

    expected = {}
    for option in (cr.MAIN, cr.POOLED, cr.ALL, cr.OWN_ONLY):
        for key, mask in rows[cr.SHARED, option].items():
            draws = [changes(p) for _, p in frame[mask].groupby("draw")]
            assert len(draws) == len(pop.config.draw_indices)
            means = np.mean(draws, axis=0)
            expected[option, key] = [round(PERCENT * m, 1) for m in means]
    statistics = ("ratio_of_scenario_means", "mean_of_individual_ratios")
    assert expected == {
        (b["option"], r["key"]): [
            r["results"][s]["percent"] for s in statistics
        ]
        for b in tables[cr.FIG3]["groups"]
        for r in b["rows"]
    }
    # Each option changes some number.
    for option in (cr.POOLED, cr.ALL, cr.OWN_ONLY):
        assert any(
            expected[option, key] != numbers
            for (other, key), numbers in expected.items()
            if other == cr.MAIN
        )


def test_each_option_has_its_own_averages(inputs, register):
    args, known, spouse = example_careers(inputs[0].params)
    careers, persons, params, marriages = args
    year = careers.year.min()
    # The person in the control couple has two years of pay, like the spouse.
    second = dict(year=year + 1, earnings=random_stream(38).random())
    careers = pd.concat(
        [careers, pd.DataFrame(dict(person_id=[known], **second))],
        ignore_index=True,
    )
    index = params.nawi[persons.birth_year.min() + INDEX_AGE]
    pay = careers.pivot(index="person_id", columns="year", values="earnings")
    pay = pd.DataFrame(
        {y: pay[y] * index / params.nawi[y] for y in (year, year + 1)}
    )
    own = pay[pay.index.isin(persons.person_id)].dropna(how="all")
    couple = (pay.loc[known] + pay.loc[spouse]) / HALVES
    # Cases 3, 5 and 6: status unknown, spouse unknown, spouse's year missing.
    unknown, unavailable, gap = persons.person_id.iloc[[2, 4, 5]]
    main = {known: couple.mean()}
    kept = {
        unknown: pay[year][unknown],
        unavailable: pay[year][unavailable],
        gap: pay[year][gap] / HALVES,
    }
    expected = {
        cr.MAIN: (own.mean(axis=1), main),
        cr.POOLED: (own.mean(axis=1), main),
        cr.ALL: (own.sum(axis=1) / WINDOW, {known: couple.sum() / WINDOW}),
        cr.OWN_ONLY: (own.mean(axis=1), main | kept),
    }
    # Poverty takes each income year alone, and a projection everyone at once.
    pool = persons.assign(income_year=careers.year.max())
    for config in (None, projection.TrackAConfig()):
        pop = cr.Population(
            pool, pool, careers, marriages, params, {}, config=config
        )
        builder = cr.Assignments(register, pop)
        for option, averages in expected.items():
            chosen = builder.pool(option).set_index("person_id")
            for amount, answer in zip(AMOUNTS, averages, strict=True):
                assert chosen[amount].dropna().to_dict() == pytest.approx(
                    dict(answer), rel=1e-12
                )


def print_invented_results(pop, rows, domains, settings, register, patch, rng):
    """Give every row its own three numbers and compare them as printed."""
    # The whole parts all differ, so the rounded numbers do too.
    count = PEOPLE * EVENTS
    numbers = iter(rng.permutation(count) + rng.random(count) / HALVES)
    asked, made = [], {}
    assign = cr.Assignments.assign

    def remember(builder, table, option):
        asked[:] = table, option
        return assign(builder, table, option)

    def tabulate(*args, **kwargs):
        table, option = asked

        def statistic(group, key, name):
            row = table, option, group, key, name
            if row not in made:
                made[row] = [next(numbers) for _ in range(3)]
            value, spread, gap = made[row]
            spreads = (
                dict(sample_sd=spread)
                if pop.projection
                else dict(design_se=dict(se=spread))
            )
            return SimpleNamespace(
                statistic=name,
                value=value,
                uncertainty=dict(floor=dict(mean=gap), **spreads),
            )

        return SimpleNamespace(
            cell=lambda *row: SimpleNamespace(
                statistic=lambda name: statistic(*row, name)
            )
        )

    patch.setattr(cr.Assignments, "assign", remember)
    patch.setattr(cr.gb, "tabulate_projection_breakdown", tabulate)
    patch.setattr(cr.gb, "tabulate_poverty_breakdown", tabulate)
    # Invented numbers can't equal the blind test's in the copied rows.
    patch.setattr(cr, "_check_age", lambda *args: None)
    patch.setattr(cr, "_check_poverty", lambda *args: None)
    results = cr.tabulate(pop, settings, register)
    tables = print_all(results, register)
    check_people(results, tables, pop.frame, rows, domains)
    for entry in tables.values():
        for block in entry["groups"]:
            if block["group"] != cr.TOTAL:
                assert [(r["key"], r["label"]) for r in block["rows"]] == [
                    (r.key, r.label)
                    for r in register.groups[block["group"]].rows
                ]
    spread = "draw_sd" if pop.projection else "design_se"
    printed = {
        (table, block["option"], block["group"], row["key"], name): (
            numbers["percent"],
            numbers[spread],
            numbers["half_sample_gap"],
        )
        for table, entry in tables.items()
        for block in entry["groups"]
        for row in block["rows"]
        for name, numbers in row["results"].items()
    }
    assert printed == {
        row: (round(value, 1), round(spread, 2), round(gap, 2))
        for row, (value, spread, gap) in made.items()
    }
    return Counter((table, name) for table, *_, name in printed)


def test_poverty_rows_print_invented_results(poverty, register, monkeypatch):
    pop, rng = fuller_people(poverty[0]), random_stream(39)
    pools = average_pay(pop)
    many = repeat_people(
        pop,
        pools,
        poverty_rows(pop, pools),
        [np.ones(len(pop.frame), dtype=bool)],
        monkeypatch,
        rng,
    )
    shown = print_invented_results(
        *many, cut_settings(), register, monkeypatch, rng
    )
    # 15 copied rows, 21 new ones and 57 under the other options.
    assert shown == {
        (cr.T19, "poverty_rate_current_law"): 15 + 21 + 57,
        (cr.T21, "poverty_rate_proposal"): 15 + 21 + 57,
    }


def test_figure_rows_print_invented_results(projected, register, monkeypatch):
    *_, replay, pop = projected
    settings, rng = cr.SETTINGS[replay.exercise], random_stream(40)
    pools = average_pay(pop)
    many = repeat_people(
        pop,
        pools,
        figure_rows(pop, pools),
        recipients(pop, with_amounts(pop)),
        monkeypatch,
        rng,
    )
    shown = print_invented_results(*many, settings, register, monkeypatch, rng)
    # Five copied rows by age. Five fifths, in the main and three options.
    assert shown == {
        (table, statistic): count
        for table, count in ((cr.FIG2, 5), (cr.FIG3, 5 + 3 * 5))
        for statistic in (
            "ratio_of_scenario_means",
            "mean_of_individual_ratios",
        )
    }


def test_swaps_count_each_side_alone(register):
    rng = random_stream(31)
    sample, main = synthetic_group(register, rng)
    first, second, *_ = (c.mask for c in main.cells)
    # Two rows swap people. 60 join and 60 leave: each side is too few,
    # though 120 move. 100 on each side are enough.
    for count, dropped in ((60, {cr.ALL}), (PEOPLE, set())):
        out, into = np.zeros_like(first), np.zeros_like(first)
        for moved, row in ((out, first), (into, second)):
            moved[rng.choice(np.flatnonzero(row), count, replace=False)] = True
        changed = copy.deepcopy(main)
        changed.option = cr.ALL
        change_members(changed.cells[0], (first & ~out) | into, sample)
        change_members(changed.cells[1], (second & ~into) | out, sample)
        assert cr.hide([main, changed], sample)[1].keys() == dropped


def test_one_failing_draw_drops_an_option(register):
    rng = random_stream(32)
    sample, main = synthetic_group(register, rng)
    everyone = sample.domains[FIRST]
    row = main.cells[FIRST].mask
    movers = rng.choice(np.flatnonzero(row), PEOPLE, replace=False)
    changed = copy.deepcopy(main)
    changed.option = cr.ALL
    left = row.copy()
    left[movers] = False
    change_members(changed.cells[FIRST], left, sample)
    # In one of the draws, one of the 100 people who leave is missing.
    fewer = everyone.copy()
    fewer[movers[FIRST]] = False
    for draws, dropped in (
        ((everyone, everyone), set()),
        ((everyone, fewer), {cr.ALL}),
        ((fewer, everyone), {cr.ALL}),
    ):
        both = replace(sample, domains=draws)
        assert cr.hide([main, changed], both)[1].keys() == dropped


def one_leaves(block, sample, rng):
    """An ALL_AGES copy of a block without one person of its first row."""
    changed = copy.deepcopy(block)
    changed.option = cr.ALL
    mask = changed.cells[FIRST].mask.copy()
    mask[rng.choice(np.flatnonzero(mask))] = False
    change_members(changed.cells[FIRST], mask, sample)
    return changed


def test_option_dropped_in_one_group_stays_in_another(register):
    rng = random_stream(33)
    sample, couple = synthetic_group(register, rng)
    own = replace(couple, group=cr.OWN)
    blocks = [couple, replace(couple, option=cr.ALL)]
    blocks += [own, one_leaves(own, sample, rng)]
    blocks += [replace(b, table=cr.T21) for b in blocks]
    results = cr.Results(cut_settings(), blocks, sample, {}, (START,))
    document = cr.public_document(results, cr.suppress(results), register)
    for table in (cr.T19, cr.T21):
        entry = document["tables"][table]
        assert [(b["group"], b["option"]) for b in entry["groups"]] == [
            (cr.COUPLE, cr.MAIN),
            (cr.COUPLE, cr.ALL),
            (cr.OWN, cr.MAIN),
        ]
        withheld = {g: set(names) for g, names in entry["not_printed"].items()}
        assert withheld == {cr.OWN: {cr.ALL}}


def test_dropped_move_equal_to_a_copied_row_stops(register):
    rng = random_stream(34)
    sample, block = synthetic_group(register, rng)
    estimates = tuple(
        cr.Estimate(s, *rng.random(3)) for s in cr.PROJECTION_STATS
    )
    masks = [c.mask for c in block.cells]
    first, second, *_ = masks
    movers = rng.choice(np.flatnonzero(first), 61, replace=False)
    youngest, others = np.zeros_like(first), np.zeros_like(first)
    youngest[movers[:-1]] = True
    others[movers[1:]] = True
    for moved, stops in ((youngest, True), (others, False)):
        results = figures(register, sample, masks, estimates)
        # The finished test's first age row is 60 of the first fifth.
        ages = results.blocks[FIRST].cells
        change_members(ages[0], youngest, sample)
        change_members(ages[1], second | (first & ~youngest), sample)
        # In the other option, 60 people move up one fifth: the same 60,
        # or 59 of them and somebody else.
        changed = copy.deepcopy(results.blocks[-1])
        changed.option = cr.ALL
        change_members(changed.cells[0], first & ~moved, sample)
        change_members(changed.cells[1], second | moved, sample)
        results.blocks.append(changed)
        assert cr.suppress(results).dropped.keys() == {(cr.SHARED, cr.ALL)}
        if stops:
            with pytest.raises(
                common.GroupBreakdownRefusal, match="reconstructible"
            ):
                checked_document(results, register)
        else:
            checked_document(results, register)


def test_other_payment_dates_are_refused(inputs, monkeypatch):
    data, raw = inputs
    people = data.cohort.persons
    rows = ("R0", "R4")
    replay = SimpleNamespace(
        exercise="cola",
        benefit_rows=dict.fromkeys(rows, people),
        result={"rows": dict.fromkeys(rows, {"tabulation": {}})},
    )

    def read(**changes):
        config = replace(projection.TrackAConfig(), **changes)
        return cr.people(replay, data, config=config, raw_inputs=raw)

    assert len(read().frame) == len(people)
    with pytest.raises(common.GroupBreakdownRefusal, match="dates"):
        read(reference_year=END + 1)
    # R4 is the amount for December, not the payments of the year.
    monkeypatch.setitem(cr.SETTINGS["cola"], "row", "R4")
    with pytest.raises(common.GroupBreakdownRefusal, match="dates"):
        read()


def test_own_pay_is_explained_only_if_printed(register):
    rng = random_stream(35)
    sample, block = synthetic_group(register, rng)
    estimates = tuple(
        cr.Estimate(s, *rng.random(3)) for s in cr.PROJECTION_STATS
    )
    main = figures(register, sample, [c.mask for c in block.cells], estimates)
    fifth = main.blocks[-1]
    dropped = replace(one_leaves(fifth, sample, rng), option=cr.OWN_ONLY)
    for option, explained in (
        ([], False),
        ([replace(fifth, option=cr.OWN_ONLY)], True),
        ([dropped], False),
    ):
        results = replace(main, blocks=main.blocks + option)
        document = checked_document(results, register)
        assert ("OWN_ONLY keeps own pay" in document["earnings"]) == explained


def test_cut_note_gives_both_sizes():
    settings = cut_settings()
    settings["model"]["rate"] = 0.2
    note = cr.timing(settings, (START,))
    assert "The report cuts benefits by 13 percent" in note
    assert "We cut them by 20 percent" in note


@pytest.mark.parametrize("test", cr.SETTINGS)
def test_file_shows_both_settings_without_start_years(test, register):
    settings = copy.deepcopy(cr.SETTINGS[test])
    # Give each of our values a size that the report doesn't have.
    for name in settings["model"]:
        settings["model"][name] += 1
    results = cr.Results(settings, [], None, {}, (START,))
    document = cr.public_document(results, cr.Marks({}, {}), register)
    for block in ("report", "model"):
        expected = dict(settings[block])
        # Only the note says what kind of year this is.
        del expected["start_year"]
        assert document[block] == expected


SEX_AND_MARITAL = "boomers_gender_marital"


def separation_tables(register, sizes, apart):
    """People in the eight sex and marital rows, some of them separated."""
    rng = random_stream(36)
    place = np.repeat(np.arange(len(sizes)), sizes)
    ids = np.arange(len(place))
    frame = pd.DataFrame(dict(person_id=ids, family_unit_id=ids, weight=1.0))
    everyone = (np.ones(len(ids), dtype=bool),)
    sample = cr.Sample(frame, everyone, everyone)
    # Married women are the first row and married men the fifth.
    separated = np.zeros(len(ids), dtype=bool)
    for row, count in zip((0, 4), apart, strict=True):
        separated[np.flatnonzero(place == row)[:count]] = True
    rows = {
        group: rng.integers(len(cr._rows(register, group)), size=len(ids))
        for group in cr._groups(register, cr.T19)
    }
    changed = {
        "boomers_gender": place // 4,
        "boomers_marital": place % 4,
        SEX_AND_MARITAL: place,
    }
    rows.update(changed)
    blocks = []
    for table, (statistic, _) in cr.POVERTY_STATS.items():
        estimates = (cr.Estimate(statistic, *rng.random(3)),)
        for option in (cr.MAIN, cr.APART):
            for group in rows if option == cr.MAIN else changed:
                cells = []
                for i, key in enumerate(cr._rows(register, group)):
                    mask = rows[group] == i
                    if option == cr.APART:
                        mask &= ~separated
                    cells.append(
                        cr.Cell(key, sample.counts(mask), estimates, mask)
                    )
                blocks.append(cr.Block(table, group, option, cells, {}))
    return cr.Results(cut_settings(), blocks, sample, {}, (START,))


@pytest.mark.parametrize(
    "women, men, apart, hidden, dropped, stops",
    [
        # 40 men never married. Leaving out the separated doesn't change
        # that row, and the finished test's file already has it.
        (
            (900, 300, 300, 150),
            (900, 200, 200, 40),
            (150, 150),
            {"female_never_married", "male_never_married"},
            False,
            False,
        ),
        # 150 men never married, so no row is small.
        (
            (900, 300, 300, 150),
            (900, 200, 200, 150),
            (150, 150),
            set(),
            False,
            False,
        ),
        # Too few are separated, so the option is dropped.
        (
            (900, 300, 300, 150),
            (900, 200, 200, 40),
            (40, 30),
            {"female_never_married", "male_never_married"},
            True,
            False,
        ),
        # 60 married women aren't separated. All women who aren't, less
        # the three rows in the finished test's file, leave those 60.
        (
            (360, 300, 300, 150),
            (900, 200, 200, 150),
            (300, 150),
            {"female_married", "female_never_married"},
            False,
            True,
        ),
    ],
    ids=("copied_row", "no_small_row", "dropped", "worked_out"),
)
def test_separated_option_and_copied_rows(
    women, men, apart, hidden, dropped, stops, register
):
    results = separation_tables(register, women + men, apart)
    marks = cr.suppress(results)
    assert marks.hidden[SEX_AND_MARITAL] == hidden
    assert ((SEX_AND_MARITAL, cr.APART) in marks.dropped) == dropped
    if stops:
        with pytest.raises(
            common.GroupBreakdownRefusal, match="reconstructible"
        ):
            checked_document(results, register)
    else:
        checked_document(results, register)


def test_small_row_is_checked_in_its_own_draws(register):
    rng = random_stream(37)
    estimates = tuple(
        cr.Estimate(s, *rng.random(3)) for s in cr.PROJECTION_STATS
    )
    # The last fifth is small in the first draw only. In the first case,
    # the fourth is empty in the second draw, so that the printed rows
    # give the last one there, but it has 106 people. In the second case,
    # the last age row in the finished test's file is those 48 people.
    for fourth, stops in ((0, False), (152, True)):
        sizes = ((300, 300, 300, 152, 48), (300, 300, 300, fourth, 106))
        fifth = np.concatenate([np.repeat(np.arange(5), s) for s in sizes])
        draw = np.repeat(np.arange(HALVES), [sum(s) for s in sizes])
        ids = np.concatenate([np.arange(sum(s)) for s in sizes])
        frame = pd.DataFrame(
            dict(person_id=ids, family_unit_id=ids, weight=1.0)
        )
        draws = tuple(draw == d for d in range(HALVES))
        sample = cr.Sample(frame, draws, draws)
        age = rng.integers(5, size=len(ids))
        if stops:
            small = fifth[draws[0]] == 4
            age[draws[0]] = np.where(
                small, 4, rng.integers(4, size=len(small))
            )
        results = figures(
            register, sample, [fifth == i for i in range(5)], estimates
        )
        for i, cell in enumerate(results.blocks[FIRST].cells):
            change_members(cell, age == i, sample)
        marks = cr.suppress(results)
        assert marks.hidden[cr.SHARED] == {"fifth_4", "fifth_5"}
        if stops:
            with pytest.raises(
                common.GroupBreakdownRefusal, match="reconstructible"
            ):
                checked_document(results, register)
        else:
            checked_document(results, register)


def marry(inputs, person, spouse, start, **fields):
    """Make this the only marriage on the person's record.

    It goes on unless ``fields`` give its end.
    """
    data, raws = inputs
    history = raws[WAVE].marriage_history
    mine = history[history.person_id == person].iloc[[FIRST]]
    marriage = dict(
        spouse_person_id=spouse,
        start_year=start,
        how_ended="intact",
        is_marriage=True,
        marriage_order=1,
    )
    mine = mine.assign(**{**marriage, **fields})
    rest = history[history.person_id != person]
    history = pd.concat([rest, mine], ignore_index=True).astype(history.dtypes)
    return data, {WAVE: replace(raws[WAVE], marriage_history=history)}


def outsider(inputs, person, born, start, pay, *, ages=True, **fields):
    """Marry the person to somebody who isn't in the starting cohort.

    ``born`` is the birth year on the spouse's own record of marriages, and
    ``pay`` their answers by year, with their age unless ``ages`` is false.
    """
    data, raws = inputs
    raw = raws[WAVE]
    spouse = int(raw.marriage_history.person_id.max()) + 1
    # The next two numbers are a couple with nobody in the cohort.
    strangers = spouse + 1, spouse + 2
    ids = [spouse, *strangers]
    assert not data.cohort.persons.person_id.isin(ids).any()
    # The same person's record, under the new numbers.
    copied = raw.marriage_history[raw.marriage_history.person_id == person]
    history = pd.concat(
        [raw.marriage_history, *(copied.assign(person_id=i) for i in ids)],
        ignore_index=True,
    )
    told = raw.observed_earnings.iloc[[FIRST] * len(pay)].assign(
        period=list(pay),
        earnings=list(pay.values()),
        # A survey's code for an age that nobody gave.
        age=[y - born if ages else 999 for y in pay],
    )
    earnings = pd.concat(
        [raw.observed_earnings, *(told.assign(person_id=i) for i in ids)],
        ignore_index=True,
    )
    raw = replace(raw, marriage_history=history, observed_earnings=earnings)
    linked = marry((data, {WAVE: raw}), person, spouse, start, **fields)
    known = born if ages else pd.NA
    for one, other in ((spouse, person), strangers, strangers[::-1]):
        linked = marry(linked, one, other, start, birth_year=known, **fields)
    return spouse, linked


def check_outsider(inputs, linked, person, spouse, pay, expected, register):
    """The spouse counts in the averages and in nothing else."""
    pop = survey(linked, {person: pay})
    check_averages(pop, [(person, *row) for row in expected])
    # Nobody else's record, rank or place in the ranking changes.
    alone = survey(inputs, {person: pay})
    assert pop.pool.equals(alone.pool)
    ours = pop.careers[pop.careers.person_id != spouse]
    assert ours.equals(alone.careers)
    assert set(ours.person_id) <= set(pop.pool.person_id)
    ranks = cr.Assignments(register, pop).build(cr.SHARED, cr.MAIN).frame
    assert set(ranks.person_id) == set(pop.pool.person_id)
    return pop


def test_late_spouse_outside_the_cohort_shares_pay(inputs, register):
    rng = random_stream(48)
    person, _ = choose(inputs, "never_married", rng)
    years = 1986, 1990, 1994
    pay, theirs = rng.random((HALVES, len(years)))
    spouse, linked = outsider(
        inputs,
        person,
        1955,
        1985,
        dict(zip(years, theirs, strict=True)),
        # The spouse died before the 2011 wave, and so isn't in the cohort.
        how_ended="widowhood",
        end_year=1992,
    )
    own = adjusted_pay(inputs, person, zip(years, pay, strict=True))
    # Married at the end of 1986 and 1990, and widowed by the end of 1994.
    both = [*(pay + theirs)[:-1] / HALVES, pay[-1]]
    both = adjusted_pay(inputs, person, zip(years, both, strict=True))
    check_outsider(
        inputs,
        linked,
        person,
        spouse,
        dict(zip(years, pay, strict=True)),
        [
            (cr.MAIN, own.mean(), both.mean(), set()),
            (cr.ALL, own.sum() / WINDOW, both.sum() / WINDOW, set()),
            (cr.OWN_ONLY, own.mean(), both.mean(), set()),
        ],
        register,
    )


def test_young_spouse_outside_the_cohort_shares_pay(inputs, register):
    rng = random_stream(49)
    person, _ = choose(inputs, "never_married", rng)
    # Too young for the cohort, and 22 in 2007. They marry in 2008.
    (a, b), (c, d) = rng.random((HALVES, 2))
    spouse, linked = outsider(
        inputs, person, 1985, 2008, {2008: c, START: d, WAVE: rng.random()}
    )
    # 2007 and 2009 are skipped years, and 2011 is after the last one.
    own = [a, a, (a + b) / 2, b]
    theirs = [c, c, (c + d) / 2, d]
    both = [a, *np.add(own, theirs)[1:] / HALVES]
    years = range(2007, START + 1)
    own = adjusted_pay(inputs, person, zip(years, own, strict=True))
    both = adjusted_pay(inputs, person, zip(years, both, strict=True))
    pop = check_outsider(
        inputs,
        linked,
        person,
        spouse,
        {2008: a, START: b},
        [(cr.MAIN, own.mean(), both.mean(), set())],
        register,
    )
    assert record_of(pop, spouse) == dict(zip(years, theirs, strict=True))


@pytest.mark.parametrize(
    "born, ages, year, case",
    [
        # They gave no answer for the second year, so it isn't on record.
        (1955, True, 1986, 6),
        # Neither their marriage record nor an age gives a birth year.
        (1955, False, 1986, 5),
        # Aged 20 in 2010. A record starts at 22.
        (1990, True, START, 5),
    ],
    ids=("no_answer", "no_birth_year", "never_22"),
)
def test_outsider_without_a_record(inputs, register, born, ages, year, case):
    rng = random_stream(50)
    person, _ = choose(inputs, "never_married", rng)
    years = (1986, 1990) if year != START else (START - 2, START)
    pay = dict(zip(years, rng.random(HALVES), strict=True))
    theirs = rng.random()
    spouse, linked = outsider(
        inputs, person, born, years[FIRST], {year: theirs}, ages=ages
    )
    pop = survey(linked, {person: pay})
    record = record_of(pop, person)
    own = adjusted_pay(inputs, person, record.items())
    shared = own.mean()
    if case == 6:
        halves = pay[1986] + theirs, pay[1990]
        halves = adjusted_pay(inputs, person, zip(years, halves, strict=True))
        shared = halves.mean() / HALVES
    check_outsider(
        inputs,
        linked,
        person,
        spouse,
        pay,
        [
            (cr.MAIN, own.mean(), np.nan, {case}),
            (cr.OWN_ONLY, own.mean(), shared, {case}),
        ],
        register,
    )
    assert record_of(pop, spouse) == ({year: theirs} if case == 6 else {})


@pytest.mark.parametrize(
    "sequence, age, known",
    [
        (1, 25, True),
        # Moved out before the interview, so the project doesn't use the age.
        (71, 25, False),
        # The survey's code for an age that nobody gave.
        (1, 999, False),
    ],
    ids=("in_the_wave", "moved_out", "no_age"),
)
def test_age_in_the_wave_gives_a_spouse_a_record(
    inputs, register, sequence, age, known
):
    rng = random_stream(60)
    person, _ = choose(inputs, "never_married", rng)
    pay, theirs = rng.random(HALVES)
    # Too young for the cohort, and 22 in 2007. Neither the spouse's marriage
    # record nor their pay has a birth year or an age.
    spouse, (data, raws) = outsider(
        inputs, person, START - 25, 2006, {2008: theirs}, ages=False
    )
    anchor = raws[WAVE].anchor
    seen = anchor.iloc[[FIRST]].assign(
        person_id=spouse,
        interview=anchor.interview.max() + 1,
        sequence=sequence,
        age=age,
        weight=1.0,
    )
    anchor = pd.concat([anchor, seen], ignore_index=True)
    linked = data, {WAVE: replace(raws[WAVE], anchor=anchor)}
    # 2007 and 2009 are skipped years, so they have the pay of 2008.
    own, both = (
        adjusted_pay(inputs, person, [(y, v) for y in (2007, 2008, 2009)])
        for v in (pay, (pay + theirs) / HALVES)
    )
    if known:
        cases, main, kept = set(), both.mean(), both.mean()
    else:
        cases, main, kept = {5}, np.nan, own.mean()
    pop = check_outsider(
        inputs,
        linked,
        person,
        spouse,
        {2008: pay},
        [
            (cr.MAIN, own.mean(), main, cases),
            (cr.OWN_ONLY, own.mean(), kept, cases),
        ],
        register,
    )
    assert set(record_of(pop, spouse).values()) == (
        {theirs} if known else set()
    )


def test_two_birth_years_give_a_spouse_no_record(inputs, register):
    rng = random_stream(63)
    person, _ = choose(inputs, "never_married", rng)
    pay, theirs = rng.random(HALVES)
    spouse, (data, raws) = outsider(inputs, person, 1955, 1985, {1990: theirs})
    history = raws[WAVE].marriage_history
    rows = history.person_id == spouse
    # An earlier marriage of theirs, reported with another birth year.
    earlier = history[rows].assign(
        birth_year=1956,
        spouse_person_id=pd.NA,
        start_year=1975,
        end_year=1980,
        how_ended="divorce",
    )
    history = pd.concat(
        [history[~rows], earlier, history[rows].assign(marriage_order=2)],
        ignore_index=True,
    ).astype(history.dtypes)
    raw = replace(raws[WAVE], marriage_history=history)
    own = adjusted_pay(inputs, person, [(1990, pay)]).item()
    check_outsider(
        inputs,
        (data, {WAVE: raw}),
        person,
        spouse,
        {1990: pay},
        [(cr.MAIN, own, np.nan, {5}), (cr.OWN_ONLY, own, own, {5})],
        register,
    )


@pytest.mark.parametrize(
    "theirs, shared",
    [
        # (100 + 300) / 2, for the spouse's 1985 isn't needed.
        ({1985: -5, 1990: 300}, 200),
        # (100 + 0) / 2, with or without another year on record.
        ({1985: 300, 1990: -5}, 50),
        ({1990: -5}, 50),
    ],
    ids=("not_needed", "needed", "only_year"),
)
def test_loss_of_an_outsider_is_a_year_without_pay(
    inputs, register, theirs, shared
):
    rng = random_stream(64)
    person, _ = choose(inputs, "never_married", rng)
    spouse, linked = outsider(inputs, person, 1955, 1985, theirs)
    own, both = (
        adjusted_pay(inputs, person, [(1990, v)]).item() for v in (100, shared)
    )
    pop = check_outsider(
        inputs,
        linked,
        person,
        spouse,
        {1990: 100},
        [
            (cr.MAIN, own, both, set()),
            (cr.ALL, own / WINDOW, both / WINDOW, set()),
            (cr.OWN_ONLY, own, both, set()),
        ],
        register,
    )
    # The year stays on record, as one with zero pay.
    record = {year: max(pay, 0) for year, pay in theirs.items()}
    assert record_of(pop, spouse) == record


def test_loss_beside_skipped_years(inputs):
    rng = random_stream(65)
    person, _ = choose(inputs, "never_married", rng)
    # 22 in 2007. The skipped years 2007 and 2009 take their neighbors' pay.
    spouse, linked = outsider(
        inputs, person, 1985, 2006, {2008: -5, START: 300}
    )
    pop = survey(linked, {person: {2008: 100, START: 100}})
    theirs = {2007: 0, 2008: 0, 2009: 150, START: 300}
    assert record_of(pop, spouse) == theirs
    own, both = (
        adjusted_pay(inputs, person, zip(theirs, pay, strict=True)).mean()
        for pay in ([100, 100, 100, 100], [50, 50, 125, 200])
    )
    check_averages(pop, [(person, cr.MAIN, own, both, set())])


def test_loss_in_the_cohort_stops(inputs, monkeypatch):
    rng = random_stream(66)
    person, _ = choose(inputs, "never_married", rng)
    spouse, linked = outsider(inputs, person, 1955, 1985, {1990: -7})
    answers = {person: {1990: -5}}
    # The finished test refuses it before it projects anything.
    with pytest.raises(ValueError, match="invalid career earnings"):
        survey(linked, answers)
    # Even without that check, the averages refuse it.
    monkeypatch.setattr(
        opening,
        "_careers",
        lambda cohort: {
            pid: rows.set_index("year").earnings.to_dict()
            for pid, rows in cohort.careers.groupby("person_id")
        },
    )
    pop = survey(linked, answers)
    assert record_of(pop, person) == answers[person]
    assert record_of(pop, spouse) == {1990: 0}
    with pytest.raises(ValueError, match="finite and non-negative"):
        cr._averaged(pop, cr.MAIN, None)


@pytest.mark.parametrize("amount", (np.nan, np.inf, -np.inf))
def test_missing_or_infinite_pay_of_an_outsider_is_no_zero(inputs, amount):
    rng = random_stream(67)
    person, _ = choose(inputs, "never_married", rng)
    spouse, linked = outsider(
        inputs, person, 1955, 1985, {1985: 300, 1990: amount}
    )
    pop = survey(linked, {person: {1990: 100}})
    if np.isnan(amount):
        assert record_of(pop, spouse) == {1985: 300}
        own = adjusted_pay(inputs, person, [(1990, 100)]).item()
        check_averages(
            pop,
            [
                (person, cr.MAIN, own, np.nan, {6}),
                (person, cr.OWN_ONLY, own, own / HALVES, {6}),
            ],
        )
    else:
        with pytest.raises(ValueError, match="finite and non-negative"):
            cr._averaged(pop, cr.MAIN, None)


def survey_couple(cut, cut_inputs, params, monkeypatch, pay, theirs):
    """Read test 2's people as if only this couple had given answers."""
    history = cut_inputs.marriage_history
    history = history[
        history.how_ended.eq("intact") & history.start_year.le(1985)
    ]
    couples = history[
        history.person_id.isin(cut.members.person_id)
        & history.spouse_person_id.isin(history.person_id)
    ].set_index("person_id")
    person = int(random_stream(68).choice(couples.index))
    spouse = int(couples.spouse_person_id[person])
    told = pd.DataFrame(
        [
            (who, year, float(amount))
            for who, record in ((person, pay), (spouse, theirs))
            for year, amount in record.items()
        ],
        columns=["person_id", "period", "earnings"],
    )
    supply_attributes(monkeypatch, cut.members)
    pop = cr.people(
        cut, replace(cut_inputs, observed_earnings=told), params=params
    )
    return pop, person, spouse


@pytest.mark.parametrize(
    "pay, theirs, shared",
    [
        ({1990: 100}, {1985: -5, 1990: 300}, 200),
        ({1990: 100}, {1985: 300, 1990: -5}, 50),
        ({1990: 100}, {1990: -5}, 50),
        # The person's own loss, beside the spouse's pay and beside a loss.
        ({1990: -5}, {1990: 300}, 150),
        ({1990: -5}, {1990: -7}, 0),
    ],
    ids=("not_needed", "needed", "only_year", "own", "both"),
)
def test_loss_in_the_survey_file_is_a_year_without_pay(
    cut, cut_inputs, inputs, register, monkeypatch, pay, theirs, shared
):
    params = inputs[FIRST].params
    pop, person, spouse = survey_couple(
        cut, cut_inputs, params, monkeypatch, pay, theirs
    )
    for who, told in ((person, pay), (spouse, theirs)):
        record = {year: max(amount, 0) for year, amount in told.items()}
        assert record_of(pop, who) == record
    row = pop.pool.person_id == person
    index = pop.pool.birth_year[row].item() + INDEX_AGE
    factor = params.nawi[index] / params.nawi[1990]
    own, both = max(pay[1990], 0) * factor, shared * factor
    check_averages(
        pop,
        [
            (person, cr.MAIN, own, both, set()),
            (person, cr.ALL, own / WINDOW, both / WINDOW, set()),
            (person, cr.OWN_ONLY, own, both, set()),
        ],
    )
    # One year of 41 is known. After a loss, it's a year without work.
    years = cr.Assignments(register, pop).build(cr.LABOR, cr.BOUNDS).frame
    bounds = years.loc[row, list(register.groups[cr.LABOR].inputs)]
    low, high = bounds.iloc[FIRST]
    worked = int(pay[1990] > 0)
    assert (low, high) == (worked, worked + WINDOW - 1)


@pytest.mark.parametrize("amount", (np.nan, np.inf, -np.inf))
def test_missing_or_infinite_pay_in_the_survey_file_stops(
    cut, cut_inputs, inputs, monkeypatch, amount
):
    pop, *_ = survey_couple(
        cut,
        cut_inputs,
        inputs[FIRST].params,
        monkeypatch,
        {1990: 100},
        {1985: 300, 1990: amount},
    )
    with pytest.raises(ValueError, match="finite and non-negative"):
        cr._averaged(pop, cr.MAIN, None)


@pytest.mark.parametrize("test", cr.SETTINGS)
def test_file_says_once_what_a_loss_counts_as(test, register):
    results = cr.Results(cr.SETTINGS[test], [], None, {}, (START,))
    document = cr.public_document(results, cr.Marks({}, {}), register)
    rule = "A year with a loss counts as a year without pay."
    # Test 4 uses nobody's lifetime pay.
    assert str(document).count(rule) == (test != "minimum_benefit")
    pay = f"from their own unincorporated business or farm. {rule} We take"
    assert (pay in document.get("earnings", "")) == (rule in str(document))


@pytest.mark.parametrize("record", ("single", "other", "nobody", "same", None))
@pytest.mark.parametrize("paid", (True, False), ids=("paid", "unpaid"))
def test_spouse_record_that_disagrees(inputs, record, paid):
    rng = random_stream(51)
    person, _ = choose(inputs, "never_married", rng)
    pay, theirs = rng.random(HALVES)
    year = 1990
    spouse, linked = outsider(
        inputs, person, 1955, 1985, {year: theirs} if paid else {}
    )
    if record == "other":
        linked = marry(linked, spouse, spouse + 1, 1985)
    elif record == "nobody":
        linked = marry(linked, spouse, pd.NA, 1985)
    elif record in ("single", None):
        history = linked[1][WAVE].marriage_history
        rows = history.person_id == spouse
        if record is None:
            history = history[~rows]
        else:
            # The file has one such row for somebody who never married.
            never = history[history.how_ended == "never_married"].iloc[[FIRST]]
            never = never.assign(person_id=spouse, birth_year=1955)
            history = pd.concat([history[~rows], never], ignore_index=True)
            assert not history[history.person_id == spouse].is_marriage.any()
        raw = replace(linked[1][WAVE], marriage_history=history)
        linked = linked[0], {WAVE: raw}
    pop = survey(linked, {person: {year: pay}})
    own, both = (
        adjusted_pay(inputs, person, [(year, v)]).item()
        for v in (pay, (pay + theirs) / HALVES)
    )
    cases = set() if paid else {5}
    main, kept = (both, both) if paid else (np.nan, own)
    # No record at all doesn't disagree.
    if record in ("single", "other", "nobody"):
        cases.add(7)
        main = kept = np.nan
    ages = [v / WINDOW for v in (own, main)]
    check_averages(
        pop,
        [
            (person, cr.MAIN, own, main, cases),
            (person, cr.ALL, *ages, cases),
            (person, cr.OWN_ONLY, own, kept, cases),
        ],
    )


def test_single_spouse_of_the_cohort_disagrees(inputs):
    rng = random_stream(58)
    person, _ = choose(inputs, "never_married", rng)
    spouse = person
    while spouse == person:
        spouse, _ = choose(inputs, "never_married", rng)
    pay = rng.random(HALVES)
    linked = marry(inputs, person, spouse, 1985)
    pop = survey(linked, {person: {1990: pay[0]}, spouse: {1990: pay[1]}})
    own, theirs = (
        adjusted_pay(inputs, who, [(1990, v)]).item()
        for who, v in ((person, pay[0]), (spouse, pay[1]))
    )
    for option, years in ((cr.MAIN, 1), (cr.ALL, WINDOW), (cr.OWN_ONLY, 1)):
        check_averages(
            pop,
            [
                (person, option, own / years, np.nan, {7}),
                # By their own record, the spouse is single.
                (spouse, option, theirs / years, theirs / years, set()),
            ],
        )


def test_missing_index_counts_nobody_whom_another_case_leaves_out(inputs):
    args, *_ = example_careers(inputs[FIRST].params)
    careers, persons, params, marriages = args
    # Now nobody's age-60 year has an index.
    params = replace(
        params,
        nawi={
            year: value
            for year, value in params.nawi.items()
            if year not in set(persons.birth_year + INDEX_AGE)
        },
    )
    # One person for each case in turn, and somebody whom no other case has.
    others = np.eye(len(cr.CASES), dtype=bool)[:-1].tolist()
    others += [[False] * len(cr.CASES)] * HALVES
    for option in (cr.MAIN, cr.ALL, cr.OWN_ONLY):
        out = cr.averages(careers, persons, params, marriages, option)
        # OWN_ONLY keeps the people of cases 3, 5 and 6, until this one.
        kept = {3, 5, 6} if option == cr.OWN_ONLY else set()
        expected = [
            row[:-1] + [case in kept or case >= len(cr.CASES)]
            for case, row in enumerate(others, start=1)
        ]
        assert out[list(cr.CASES)].to_numpy().tolist() == expected
        assert out.shared.isna().all()


def move_along(register, count, families, rest=0):
    """Each row gives 100 people to the next, and ``count`` others join.

    After them come ``rest`` people without a row, before or after.
    """
    rng = random_stream(52)
    rows = len(register.groups[cr.SHARED].rows)
    size = 3 * PEOPLE
    place = np.repeat(np.arange(rows), size)
    order = np.tile(np.arange(size), rows)
    nowhere = np.full(rest, -1)
    before = np.concatenate([place, np.full(count, -1), nowhere])
    after = np.where(order < PEOPLE, (place + 1) % rows, place)
    after = np.concatenate([after, np.zeros(count, dtype=int), nowhere])
    ids = np.arange(len(before))
    family = ids.copy()
    joining = slice(len(place), len(place) + count)
    family[joining] = len(ids) + np.arange(count) % families
    frame = pd.DataFrame(
        dict(person_id=ids, family_unit_id=family, weight=rng.random(len(ids)))
    )
    everyone = (np.ones(len(ids), dtype=bool),)
    estimates = tuple(
        cr.Estimate(s, *rng.random(3)) for s in cr.PROJECTION_STATS
    )

    def masks(places):
        return [places == row for row in range(rows)]

    # Every row has enough people who join and enough who leave.
    for old, new in zip(masks(before), masks(after), strict=True):
        assert min((old & ~new).sum(), (new & ~old).sum()) >= PEOPLE
    sample = cr.Sample(frame, everyone, everyone)
    return sample, masks(before), masks(after), estimates


NOT_PRINTED = (
    "Not printed: beside the other results, this option could show something "
    "about a small group."
)


@pytest.mark.parametrize("side", ("gain", "lose"))
@pytest.mark.parametrize(
    "count, families, dropped",
    [
        (0, 1, False),
        (1, 1, True),
        (PEOPLE - 1, PEOPLE - 1, True),
        (PEOPLE, FAMILIES - 1, True),
        (PEOPLE, FAMILIES, False),
    ],
)
def test_few_who_gain_or_lose_any_row_drop_an_option(
    register, count, families, dropped, side
):
    sample, *rows, estimates = move_along(register, count, families)
    main, option = rows if side == "gain" else rows[::-1]
    results = figures(register, sample, main, estimates)
    block = figures(register, sample, option, estimates).blocks[-1]
    results.blocks.append(replace(block, option=cr.OWN_ONLY))
    entry = checked_document(results, register)["tables"][cr.FIG3]
    kept = [cr.MAIN] if dropped else [cr.MAIN, cr.OWN_ONLY]
    assert [b["option"] for b in entry["groups"]] == kept
    notice = {cr.SHARED: {cr.OWN_ONLY: NOT_PRINTED}} if dropped else {}
    assert entry["not_printed"] == notice


def smallest_unsafe_set(moves):
    """The fewest rows that 1 to 99 people leave or join, or 0.

    ``moves`` has the number of people from each row to each other row. The
    last line and column are for no row.
    """
    rows = len(moves) - 1
    for size in range(1, rows + 1):
        for some in combinations(range(rows), size):
            rest = [i for i in range(rows + 1) if i not in some]
            leave = moves[np.ix_(some, rest)].sum()
            join = moves[np.ix_(rest, some)].sum()
            if 0 < leave < PEOPLE or 0 < join < PEOPLE:
                return size
    return 0


def print_moves(register, moves):
    """Results of a main option and an alternative with these moves."""
    rng = random_stream(61)
    rows = len(moves) - 1
    before, after = np.indices(moves.shape).reshape(HALVES, -1)
    before, after = (np.repeat(p, moves.ravel()) for p in (before, after))
    ids = rng.permutation(len(before))
    frame = pd.DataFrame(
        dict(person_id=ids, family_unit_id=ids, weight=rng.random(len(ids)))
    )
    everyone = (np.ones(len(ids), dtype=bool),)
    sample = cr.Sample(frame, everyone, everyone)
    estimates = tuple(
        cr.Estimate(s, *rng.random(3)) for s in cr.PROJECTION_STATS
    )
    main, option = (
        figures(register, sample, [p == i for i in range(rows)], estimates)
        for p in (before, after)
    )
    block = replace(option.blocks[-1], option=cr.OWN_ONLY)
    main.blocks.append(block)
    return main


@pytest.mark.parametrize("few", (FAMILIES, PEOPLE - 1, PEOPLE))
def test_few_who_move_between_two_pairs_of_fifths_drop_an_option(
    register, few
):
    # Fifths 1 and 2 swap 110 people, and so do 4 and 5. Fifth 3 swaps a few
    # with 2 and as many with 4. So each fifth alone has at least 100 on each
    # side, and nobody loses their fifth. But only a few leave 1 and 2.
    moves = np.diag([3 * PEOPLE] * 5 + [0])
    swaps = [(0, 1, 110), (1, 2, few), (2, 3, few), (3, 4, 110)]
    for one, other, count in swaps:
        moves[one, other] = moves[other, one] = count
    results = print_moves(register, moves)
    entry = checked_document(results, register)["tables"][cr.FIG3]
    kept = [cr.MAIN, cr.OWN_ONLY] if few == PEOPLE else [cr.MAIN]
    assert [b["option"] for b in entry["groups"]] == kept
    notice = {} if few == PEOPLE else {cr.SHARED: {cr.OWN_ONLY: NOT_PRINTED}}
    assert entry["not_printed"] == notice


def test_few_who_move_between_any_sets_of_rows_drop_an_option(register):
    rng = random_stream(62)
    seen = Counter()
    # Two examples for each size of the smallest set that shows a few, and
    # two without any such set.
    while len(seen) < 6 or min(seen.values()) < HALVES:
        moves = rng.choice([0, 50, PEOPLE], (6, 6), p=[0.5, 0.4, 0.1])
        np.fill_diagonal(moves, 0)
        size = smallest_unsafe_set(moves)
        seen[size] += 1
        if seen[size] > HALVES:
            continue
        np.fill_diagonal(moves, 3 * PEOPLE)
        dropped = cr.suppress(print_moves(register, moves)).dropped
        assert list(dropped) == ([(cr.SHARED, cr.OWN_ONLY)] if size else [])


def test_the_later_of_two_alternatives_is_dropped(register):
    # Beside the main option, 100 more people have a fifth in the first
    # alternative, and the same 100 and one more in the second.
    count = PEOPLE + 1
    sample, main, last, estimates = move_along(register, count, FAMILIES)
    ids = sample.frame.person_id.to_numpy()
    order = ids % (3 * PEOPLE)
    joining = ids >= len(ids) - count
    # The first one moves the next 100 people of each fifth.
    moving = (order >= PEOPLE) & (order < 2 * PEOPLE) & ~joining
    first = [
        (here & ~moving) | (before & moving)
        for here, before in zip(main, [main[-1], *main[:-1]], strict=True)
    ]
    first[FIRST] = first[FIRST] | (joining & (ids != ids.max()))
    for old, new in zip(first, last, strict=True):
        assert min((old & ~new).sum(), (new & ~old).sum()) >= PEOPLE
    results = figures(register, sample, main, estimates)
    for option, masks in ((cr.OWN_ONLY, last), (cr.ALL, first)):
        block = figures(register, sample, masks, estimates).blocks[-1]
        results.blocks.append(replace(block, option=option))
    assert cr.suppress(results).dropped.keys() == {(cr.SHARED, cr.OWN_ONLY)}


LEFT = "all left out"
SHARE_WITHHELD = (
    "Not printed: beside the other results, this share could show something "
    "about a small group."
)


@pytest.mark.parametrize("dropped", (False, True))
@pytest.mark.parametrize("test", ("cola", "fra68", "uniform_cut"))
def test_shares_of_two_options_show_a_small_group(register, test, dropped):
    # 200 people are out by case 2, 150 by case 5, and OWN_ONLY keeps 100 of
    # the 150. Its share shows them, and so the other 50 beside case 5.
    second, fifth = 200, FAMILIES
    sample, main, option, _ = move_along(
        register, PEOPLE, FAMILIES, second + fifth
    )
    if dropped:
        # One person loses their fifth, so OWN_ONLY isn't printed.
        option[FIRST] = option[FIRST].copy()
        option[FIRST][np.flatnonzero(option[FIRST])[FIRST]] = False
    table, group = cr.FIG3, cr.SHARED
    if test == "uniform_cut":
        table, group = cr.T19, cr.COUPLE
    ids = sample.frame.person_id.to_numpy()
    out = {
        name: ~np.logical_or.reduce(rows)
        for name, rows in ((cr.MAIN, main), (cr.OWN_ONLY, option))
    }
    in_second = ids >= len(ids) - second
    lines = {
        cr.MAIN: {
            cr.CASES[1]: in_second,
            cr.CASES[4]: out[cr.MAIN] & ~in_second,
            LEFT: out[cr.MAIN],
        },
        cr.OWN_ONLY: {cr.CASES[1]: in_second, LEFT: out[cr.OWN_ONLY]},
    }
    blocks = []
    for name, rows in ((cr.MAIN, main), (cr.OWN_ONLY, option)):
        cells = [
            cr.Cell(key, sample.counts(mask), (), mask)
            for key, mask in zip(cr._rows(register, group), rows, strict=True)
        ]
        shares = {n: sample.share(m)[FIRST] for n, m in lines[name].items()}
        blocks.append(cr.Block(table, group, name, cells, shares))
        blocks[-1].lines = lines[name]
    settings = cr.SETTINGS[test]
    results = cr.Results(settings, blocks, sample, {}, (START,))
    document = cr.public_document(results, cr.suppress(results), register)
    printed = {
        (b["option"], name): share == SHARE_WITHHELD
        for b in document["tables"][table]["groups"]
        for name, share in b["left_out_percent"].items()
    }
    # The two projections have the same people, and the other file may print
    # OWN_ONLY. No other file has the people of the uniform cut.
    withheld = not dropped or test != "uniform_cut"
    expected = {
        (cr.MAIN, cr.CASES[1]): withheld,
        (cr.MAIN, cr.CASES[4]): withheld,
        (cr.MAIN, LEFT): False,
    }
    if not dropped:
        expected |= {
            (cr.OWN_ONLY, cr.CASES[1]): True,
            (cr.OWN_ONLY, LEFT): False,
        }
    assert printed == expected


def print_shares(register, sizes, groups, absent=0):
    """Print the shares of people in blocks of these sizes.

    ``groups`` gives the numbers of the blocks behind each line of a group.
    Five more people are behind every line, but they get no benefit. If
    ``absent`` isn't zero, that many people of the last block aren't there
    in a second draw.
    """
    rng = random_stream(53)
    place = np.repeat(np.arange(len(sizes) + 1), [*sizes, 5])
    unpaid = place == len(sizes)
    ids = np.arange(len(place))
    frame = pd.DataFrame(
        dict(person_id=ids, family_unit_id=ids, weight=rng.random(len(ids)))
    )
    everyone = (~unpaid,)
    if absent:
        everyone += (ids < sum(sizes) - absent,)
    sample = cr.Sample(frame, everyone, everyone)
    blocks = []
    for group, lines in groups.items():
        masks = {n: np.isin(place, of) | unpaid for n, of in lines.items()}
        shares = {n: sample.share(m)[FIRST] for n, m in masks.items()}
        rows = [
            cr.Cell(key, sample.counts(everyone[0]), (), everyone[0])
            for key in cr._rows(register, group)
        ]
        blocks.append(cr.Block(cr.T19, group, cr.MAIN, rows, shares))
        blocks[-1].lines = masks
    results = cr.Results(cut_settings(), blocks, sample, {}, (START,))
    document = cr.public_document(results, cr.suppress(results), register)
    printed = {
        (b["group"], name): share
        for b in document["tables"][cr.T19]["groups"]
        for name, share in b["left_out_percent"].items()
    }
    weights = np.bincount(place, frame.weight)[:-1]
    return printed, weights / weights.sum()


@pytest.mark.parametrize(
    "sizes, groups, withheld",
    [
        # Case 2 has 500 of the 502 people left out.
        (
            [1000, 500, 2],
            {cr.COUPLE: {2: [1], 5: [2], LEFT: [1, 2]}},
            {(cr.COUPLE, 2)},
        ),
        ([1000, 500, 100], {cr.COUPLE: {2: [1], 5: [2], LEFT: [1, 2]}}, set()),
        # Cases 1 and 2 have all but 30 of them.
        (
            [1000, 150, 200, 30],
            {cr.COUPLE: {1: [1], 2: [2], 5: [3], LEFT: [1, 2, 3]}},
            {(cr.COUPLE, 2)},
        ),
        # Both shares together exceed that of all left out by 40 people's.
        (
            [1000, 300, 40, 300],
            {cr.COUPLE: {5: [1, 2], 6: [2, 3], LEFT: [1, 2, 3]}},
            {(cr.COUPLE, 6)},
        ),
        # Three cases share 20 people two by two. Added up, they exceed the
        # share of all left out by those 60.
        (
            [1000, 100, 150, 120, 20, 20, 20],
            {
                cr.COUPLE: {
                    3: [1, 4, 6],
                    5: [2, 4, 5],
                    6: [3, 5, 6],
                    LEFT: [1, 2, 3, 4, 5, 6],
                }
            },
            {(cr.COUPLE, 6)},
        ),
        # Here it's by 100 people.
        (
            [1000, 100, 150, 120, 34, 33, 33],
            {
                cr.COUPLE: {
                    3: [1, 4, 6],
                    5: [2, 4, 5],
                    6: [3, 5, 6],
                    LEFT: [1, 2, 3, 4, 5, 6],
                }
            },
            set(),
        ),
        # 40 people meet all three cases, so the sum counts them twice too
        # often. That's 80 people, and with 60 of them it's 120.
        (
            [1000, 150, 150, 150, 40],
            {
                cr.COUPLE: {
                    3: [1, 4],
                    5: [2, 4],
                    6: [3, 4],
                    LEFT: [1, 2, 3, 4],
                }
            },
            {(cr.COUPLE, 6)},
        ),
        (
            [1000, 150, 150, 150, 60],
            {
                cr.COUPLE: {
                    3: [1, 4],
                    5: [2, 4],
                    6: [3, 4],
                    LEFT: [1, 2, 3, 4],
                }
            },
            set(),
        ),
        # Nobody has a case that OWN_ONLY keeps, so the last one goes.
        (
            [1000, 100, 150, 120, 20, 20, 20],
            {
                cr.COUPLE: {
                    2: [1, 4, 6],
                    4: [2, 4, 5],
                    7: [3, 5, 6],
                    LEFT: [1, 2, 3, 4, 5, 6],
                }
            },
            {(cr.COUPLE, 7)},
        ),
        # Another 100 people are left out without a case, such as separated
        # people. So 150 people with two cases make the sum only 50 too high,
        # and that's no group.
        (
            [1000, 100, 150, 120, 50, 50, 50, 100],
            {
                cr.COUPLE: {
                    3: [1, 4, 6],
                    5: [2, 4, 5],
                    6: [3, 5, 6],
                    LEFT: [1, 2, 3, 4, 5, 6, 7],
                }
            },
            set(),
        ),
        # Case 4 has no number, so the sum tells nothing.
        (
            [1000, 100, 150, 120, 20, 20, 20, 60],
            {
                cr.COUPLE: {
                    3: [1, 4, 6],
                    4: [7],
                    5: [2, 4, 5],
                    6: [3, 5, 6],
                    LEFT: [1, 2, 3, 4, 5, 6, 7],
                }
            },
            set(),
        ),
        # With 99 people there, the 529 left out are 39 more than the other
        # cases add up to. So case 4 would have at least 39.
        (
            [1000, 100, 150, 120, 20, 20, 20, 99],
            {
                cr.COUPLE: {
                    3: [1, 4, 6],
                    4: [7],
                    5: [2, 4, 5],
                    6: [3, 5, 6],
                    LEFT: [1, 2, 3, 4, 5, 6, 7],
                }
            },
            {(cr.COUPLE, LEFT)},
        ),
        # One person meets cases 5 and 6, which have 140 and 130 people. So
        # case 7 would have at least 359 - 270 = 89.
        (
            [1000, 139, 129, 1, 90],
            {cr.COUPLE: {5: [1, 3], 6: [2, 3], 7: [4], LEFT: [1, 2, 3, 4]}},
            {(cr.COUPLE, LEFT)},
        ),
        # Here it's at least 271 - 270 = 1, and "fewer" says that too.
        (
            [1000, 139, 129, 1, 2],
            {cr.COUPLE: {5: [1, 3], 6: [2, 3], 7: [4], LEFT: [1, 2, 3, 4]}},
            set(),
        ),
        # Cases 3 and 7 have 101 people together, so each at least 2.
        (
            [1000, 310, 99, 2],
            {cr.COUPLE: {5: [1], 3: [2], 7: [3], LEFT: [1, 2, 3]}},
            {(cr.COUPLE, LEFT)},
        ),
        (
            [1000, 310, 99, 1],
            {cr.COUPLE: {5: [1], 3: [2], 7: [3], LEFT: [1, 2, 3]}},
            set(),
        ),
        # Case 6 is withheld, so it has at least 100 of the 119. Then only 1
        # to 19 people would be left out for other reasons alone.
        (
            [364, 8, 104, 5, 2],
            {cr.COUPLE: {5: [1], 6: [2, 4], 7: [3, 4], LEFT: [1, 2, 3, 4]}},
            {(cr.COUPLE, 6), (cr.COUPLE, LEFT)},
        ),
        # Here it can be 99, and that's all that "fewer" says.
        (
            [1000, 150, 49],
            {cr.COUPLE: {2: [1], 5: [2], LEFT: [1, 2]}},
            {(cr.COUPLE, 2)},
        ),
        # Everybody left out is few too, and the file says "fewer" twice.
        ([1000, 60], {cr.COUPLE: {5: [1], LEFT: [1]}}, set()),
        # OWN_ONLY may print case 7 as well, so case 5 goes.
        (
            [1000, 100, 150, 120, 20, 20, 20],
            {
                cr.COUPLE: {
                    3: [1, 4, 6],
                    5: [2, 4, 5],
                    7: [3, 5, 6],
                    LEFT: [1, 2, 3, 4, 5, 6],
                }
            },
            {(cr.COUPLE, 5)},
        ),
        # Only 60 people have a row.
        ([60, 900], {cr.EDUCATION: {LEFT: [1]}}, {(cr.EDUCATION, LEFT)}),
        # 50 people have an average of their own pay, but no shared one.
        (
            [1000, 120, 50],
            {cr.OWN: {LEFT: [1]}, cr.COUPLE: {LEFT: [1, 2]}},
            {(cr.COUPLE, LEFT)},
        ),
    ],
    ids=(
        "case",
        "enough",
        "cases",
        "overlap",
        "several",
        "several_enough",
        "three_cases",
        "three_cases_enough",
        "several_own",
        "several_and_others",
        "several_few",
        "several_few_more",
        "few",
        "few_enough",
        "two_few",
        "two_few_enough",
        "not_printed",
        "not_printed_enough",
        "all_few",
        "several_other_option",
        "nearly_all",
        "two_groups",
    ),
)
def test_share_that_shows_a_small_group_is_withheld(
    register, sizes, groups, withheld
):
    named = {
        group: {
            name if name == LEFT else cr.CASES[name - 1]: blocks
            for name, blocks in lines.items()
        }
        for group, lines in groups.items()
    }
    printed, weights = print_shares(register, sizes, named)
    expected = {}
    for group, lines in groups.items():
        for name, blocks in lines.items():
            case = name if name == LEFT else cr.CASES[name - 1]
            share = round(PERCENT * weights[blocks].sum())
            if sum(sizes[i] for i in blocks) < PEOPLE:
                share = "fewer than 100 people"
            if (group, name) in withheld:
                share = SHARE_WITHHELD
            expected[group, case] = share
    assert printed == expected


def test_people_of_several_cases_show_beside_another_option():
    # In both options, 120 people meet cases 4 and 7. In the main one, 60 more
    # meet another two of the four cases, 12 for each pair. So the cases add
    # up to 180 people too many there and to 120 in OWN_ONLY.
    sizes = [1000, 120, 100, 100, 150, 150, 12, 12, 12, 12, 12]
    behind = {
        3: [4, 6, 7, 8],
        4: [1, 2, 7, 9],
        5: [5, 6, 9, 10],
        7: [1, 3, 8, 10],
    }
    place = np.repeat(np.arange(len(sizes)), sizes)
    ids = np.arange(len(place))
    everyone = (np.ones(len(ids), dtype=bool),)
    frame = pd.DataFrame(dict(person_id=ids, family_unit_id=ids, weight=1.0))
    sample = cr.Sample(frame, everyone, everyone)
    blocks = []
    for option, numbers, more in (
        (cr.MAIN, (3, 4, 5, 7), 180),
        (cr.OWN_ONLY, (4, 7), 120),
    ):
        # The other cases are nobody's.
        lines = {
            case: np.isin(place, behind[n] if n in numbers else [])
            for n, case in enumerate(cr.CASES, start=1)
        }
        out = np.logical_or.reduce(list(lines.values()))
        assert sum(mask.sum() for mask in lines.values()) == out.sum() + more
        lines[LEFT] = out
        blocks.append(cr.Block(cr.T19, cr.COUPLE, option, [], {}, lines=lines))
    # OWN_ONLY prints cases 4 and 7 itself.
    withheld = {(cr.COUPLE, cr.MAIN, cr.CASES[4])}
    assert cr._withhold(blocks, sample) == withheld


@pytest.mark.parametrize(
    "group, sizes, zero, others, families, poor, hidden",
    [
        # 45 of the 60 people without a fifth are poor.
        ("OWN", None, False, 60, 60, 45, 1),
        ("COUPLE", None, False, 60, 60, 45, 1),
        # 120 people without a fifth, and 4 of them poor, or all but 4.
        ("OWN", None, False, 120, 120, 4, 1),
        ("OWN", None, False, 120, 120, 116, 1),
        ("OWN", None, False, PEOPLE, FAMILIES - 1, 50, 1),
        ("OWN", None, False, PEOPLE, FAMILIES, 50, 0),
        ("OWN", None, False, 0, 1, 0, 0),
        # The smallest fifth has nobody poor. So with it, the 5 poor people
        # without a fifth would still show.
        ("OWN", None, True, 60, 60, 5, 2),
        # A small fifth never goes alone, and two that are small together
        # don't pass because of the people without a fifth.
        ("OWN", (205, 204, 203, 202, 95), False, 60, 60, 45, 2),
        ("OWN", (205, 204, 203, 50, 45), False, 60, 60, 45, 5),
        # The file doesn't give the weight of these rows.
        ("EDUCATION", (205, 204, 203), False, 60, 60, 45, 0),
    ],
)
def test_few_without_a_fifth_hide_a_fifth(
    register, group, sizes, zero, others, families, poor, hidden
):
    group = getattr(cr, group)
    sizes = sizes or (205, 204, 203, 202, 201)
    place = np.repeat(np.arange(len(sizes) + 1), [*sizes, others])
    without = place == len(sizes)
    ids = np.arange(len(place))
    order = ids - np.searchsorted(place, place)
    # Every row has 20 poor people, or the last one none.
    count = np.array([20] * (len(sizes) - 1) + [0 if zero else 20, poor])
    poverty = order < count[place]
    frame = pd.DataFrame(
        dict(
            person_id=ids,
            family_unit_id=np.where(without, -1 - order % families, ids),
            weight=1.0,
            poor_baseline=poverty,
            poor_reform=poverty,
        )
    )
    everyone = (np.ones(len(ids), dtype=bool),)
    sample = cr.Sample(frame, everyone, everyone)
    blocks = []
    for table, (statistic, _) in cr.POVERTY_STATS.items():
        cells = [
            cr.Cell(
                key,
                sample.counts(place == i),
                (cr.Estimate(statistic, 0.5, 0.5, 0.5),),
                place == i,
            )
            for i, key in enumerate(cr._rows(register, group))
        ]
        blocks.append(cr.Block(table, group, cr.MAIN, cells, {}))
    results = cr.Results(cut_settings(), blocks, sample, {}, (START,))
    document = cr.public_document(results, cr.suppress(results), register)
    # The rows are in order of their size, and the smallest ones go.
    keys = list(cr._rows(register, group))
    for table in document["tables"].values():
        (block,) = table["groups"]
        shown = [row["key"] for row in block["rows"] if "results" in row]
        assert shown == keys[: len(keys) - hidden]


def test_few_without_a_fifth_in_one_option_hide_it_in_all(register):
    # 160 people have no fifth. OWN_ONLY gives 100 of them the first one.
    place = np.repeat(np.arange(7), [205, 204, 203, 202, 201, PEOPLE, 60])
    ids = np.arange(len(place))
    poverty = ids % 4 == 0
    frame = pd.DataFrame(
        dict(
            person_id=ids,
            family_unit_id=ids,
            weight=1.0,
            poor_baseline=poverty,
            poor_reform=poverty,
        )
    )
    everyone = (np.ones(len(ids), dtype=bool),)
    sample = cr.Sample(frame, everyone, everyone)
    keys = list(cr._rows(register, cr.COUPLE))
    blocks = []
    for option, first in ((cr.MAIN, (0,)), (cr.OWN_ONLY, (0, 5))):
        cells = []
        for i, key in enumerate(keys):
            mask = np.isin(place, first) if i == 0 else place == i
            estimate = cr.Estimate(cr.gb.POVERTY_RATE_PROPOSAL, 0.5, 0.5, 0.5)
            cells.append(cr.Cell(key, sample.counts(mask), (estimate,), mask))
        blocks.append(cr.Block(cr.T21, cr.COUPLE, option, cells, {}))
    assert cr.hide(blocks[:1], sample) == (set(), {})
    assert cr.hide(blocks, sample) == ({keys[-1]}, {})


@pytest.mark.parametrize("absent", (0, 1))
def test_small_group_in_one_draw_withholds_a_share(register, absent):
    # 100 people are left out by case 5 alone, or 99 in the second draw.
    lines = {cr.CASES[1]: [1], cr.CASES[4]: [2], LEFT: [1, 2]}
    sizes = [1000, 500, PEOPLE]
    printed, _ = print_shares(register, sizes, {cr.COUPLE: lines}, absent)
    second, fifth, everybody = printed.values()
    assert (second == SHARE_WITHHELD) == bool(absent)
    assert (fifth == "fewer than 100 people") == bool(absent)
    assert isinstance(everybody, int)


@pytest.mark.parametrize(
    "sizes, lines, absent, printed",
    [
        # Case 2 is withheld. 199 people are left out, or 198 in one draw.
        ([1000, 150, 49], {2: [1], 5: [2]}, 0, True),
        ([1000, 150, 49], {2: [1], 5: [2]}, 1, False),
        # Case 7 has at least 2 people, or at least 1 in one draw.
        ([1000, 139, 129, 1, 3], {5: [1, 3], 6: [2, 3], 7: [4]}, 0, False),
        ([1000, 139, 129, 1, 3], {5: [1, 3], 6: [2, 3], 7: [4]}, 1, False),
    ],
)
def test_one_draw_withholds_everybody_left_out(
    register, sizes, lines, absent, printed
):
    named = {cr.CASES[n - 1]: blocks for n, blocks in lines.items()}
    named[LEFT] = list(range(1, len(sizes)))
    shares, _ = print_shares(register, sizes, {cr.COUPLE: named}, absent)
    share = shares[cr.COUPLE, LEFT]
    assert isinstance(share, int) if printed else share == SHARE_WITHHELD


def test_everybody_left_out_goes_in_one_option_alone():
    # OWN_ONLY has cases 1, 4 and 7, with 90, 140 and 130 people. One person
    # meets 4 and 7, so case 1 would have at least 89. In the main option,
    # everybody left out meets case 5, so the share says nothing of case 1.
    place = np.repeat(np.arange(6), [1000, 139, 129, 1, 90, 200])
    behind = {1: [4], 4: [1, 3], 7: [2, 3], 5: [1, 2, 3, 4, 5]}
    ids = np.arange(len(place))
    everyone = (np.ones(len(ids), dtype=bool),)
    frame = pd.DataFrame(dict(person_id=ids, family_unit_id=ids, weight=1.0))
    blocks = []
    for option, numbers in ((cr.MAIN, (1, 4, 5, 7)), (cr.OWN_ONLY, (1, 4, 7))):
        lines = {cr.CASES[n - 1]: np.isin(place, behind[n]) for n in numbers}
        lines[LEFT] = np.logical_or.reduce(list(lines.values()))
        blocks.append(cr.Block(cr.T19, cr.COUPLE, option, [], {}, lines=lines))
    sample = cr.Sample(frame, everyone, everyone)
    withheld = {(cr.COUPLE, cr.OWN_ONLY, LEFT)}
    assert cr._withhold(blocks, sample) == withheld


@pytest.mark.parametrize(
    "option, stops", ((cr.MAIN, False), (cr.OWN_ONLY, True))
)
def test_left_out_without_a_case_that_excludes_stops(register, option, stops):
    sample, block = synthetic_group(register, random_stream(59))
    missing = block.cells[FIRST].mask
    frame = sample.frame.assign(
        observation_id=sample.frame.person_id, sex="male"
    )
    # Case 5 leaves people out of the main option alone.
    for number, case in enumerate(cr.CASES, start=1):
        frame[case] = missing & (number == 5)
    builder = cr.Assignments(
        register, cr.Population(frame, frame, None, (), None, {})
    )
    builder.pools[option] = frame
    about = (
        cr.COUPLE,
        SimpleNamespace(unclassified_mask=lambda group: missing),
        builder,
        option,
        replace(sample, frame=frame),
    )
    if stops:
        with pytest.raises(common.GroupBreakdownRefusal, match="unexplained"):
            cr._coverage(*about)
    else:
        shares, _ = cr._coverage(*about)
        assert shares[cr.CASES[4]] == shares[LEFT] > FIRST


def show_small_group(lines, sizes):
    """Whether sums and differences of these shares give 1 to 99 people."""
    known = np.array([np.ones(len(sizes)), *lines], dtype=int)
    # A block without people tells nothing.
    known = np.unique(known[:, sizes > 0], axis=0)
    sizes = sizes[sizes > 0]
    times = np.array(list(product(range(-2, 3), repeat=len(known))))
    sums = times @ known
    people = sums[np.isin(sums, (0, 1)).all(axis=1)] @ sizes
    return ((people > 0) & (people < PEOPLE)).any()


def say_too_much(shares, sizes):
    """Whether all left out narrows down a case without a number.

    ``sizes`` has the people behind each share. "Fewer" says 1 to 99, and
    the other notice 100 or more.
    """
    cases = shares.keys() - {LEFT}
    whole, most = sizes[LEFT], PEOPLE - 1
    if any(shares[n] == SHARE_WITHHELD for n in cases):
        # That case has 100 people or more. So how many others can there be?
        return not any(whole - n >= most for n in range(PEOPLE, whole + 1))
    few = sum(shares[n] == "fewer than 100 people" for n in cases)
    rest = whole - sum(sizes[n] for n in cases if isinstance(shares[n], int))
    # Which sizes can one of the few have, if the others have up to 99 each?
    fits = [n for n in range(1, PEOPLE) if n + (few - 1) * most >= rest]
    return few > 0 and len(fits) < most


def test_printed_shares_never_show_a_small_group(register):
    rng = random_stream(54)
    counts = Counter()
    narrowed = 0
    for _ in range(PEOPLE):
        # Four cases that can overlap, and some people whom none leaves out.
        cases = rng.integers(2, size=(4, 6))
        cases[:, FIRST] = 0
        sizes = rng.choice([0, 1, 60, 99, 100, 250, 600], 6)
        sizes[FIRST] = rng.choice([50, 500])
        names = [*rng.choice(cr.CASES, 4, replace=False), LEFT]
        lines = dict(zip(names, [*cases, cases.any(axis=0)], strict=True))
        groups = {n: np.flatnonzero(line) for n, line in lines.items()}
        shares, _ = print_shares(register, sizes, {cr.COUPLE: groups})
        shares = {name: share for (_, name), share in shares.items()}
        shown = [lines[n] for n in names if isinstance(shares[n], int)]
        assert not show_small_group(shown, sizes)
        people = {n: lines[n] @ sizes for n in names}
        too_much = say_too_much(shares, people)
        assert not (too_much and isinstance(shares[LEFT], int))
        if too_much and shares[LEFT] == SHARE_WITHHELD:
            # The program looked at the cases beside this share.
            shown.append(lines[LEFT])
            narrowed += 1
        for name, share in shares.items():
            few = share == "fewer than 100 people"
            assert few == (0 < people[name] < PEOPLE)
            if share == SHARE_WITHHELD and not (too_much and name == LEFT):
                # Beside the printed ones, this share would show some group.
                assert show_small_group([*shown, lines[name]], sizes)
            counts[type(share), few] += 1
    # Every kind of line has come up.
    assert len(counts) == 3 and narrowed


def test_two_people_who_alone_gain_a_fifth_stay_hidden(
    projected, register, monkeypatch
):
    config, _, replay, pop = projected
    # 1,000 people who never married, 400 without a marriage history and two
    # whose spouse has no record. The two have a quarter of all the weight,
    # so with them every fifth loses or gains at least 100 people.
    single, absent = 1000, 400
    weight = np.repeat([1.0, 5.0, 500.0], [single, absent, 2])
    place = np.arange(single + absent + 2)
    pay = place + 1.0
    pay[-2:] = 500.5, 900.5
    ids = random_stream(55).permutation(len(place))
    year, birth = 1990, 1950
    pool = pd.DataFrame(
        dict(person_id=ids, birth_year=birth, weight=weight, birth_cohort=1950)
    )
    careers = pd.DataFrame(dict(person_id=ids, year=year, earnings=pay))
    history = (
        pop.marriages[FIRST]
        .iloc[[FIRST, FIRST]]
        .assign(
            person_id=ids[-2:],
            spouse_person_id=len(ids) + np.arange(2),
            marriage_order=1,
            start_year=1980,
            episode_end_year=pd.NA,
            separation_year=pd.NA,
            how_ended="intact",
        )
    )
    with_history = set(ids) - set(ids[single : single + absent])
    paid = random_stream(56).uniform(1, 2, (HALVES, len(ids)))
    component = pop.config.components[FIRST]
    people = pool.drop(columns="birth_cohort").assign(
        family_unit_id=ids,
        age=END - birth,
        beneficiary_base=True,
        beneficiary_reform=True,
        benefit_base=paid[0],
        benefit_reform=paid[1],
        benefit_components=[
            {component: dict(base=a, reform=b)} for a, b in paid.T
        ],
    )
    frame = pd.concat(
        [people.assign(draw=draw) for draw in config.draw_indices],
        ignore_index=True,
    )
    invented = replace(
        pop,
        frame=frame,
        pool=pool,
        careers=careers,
        marriages=(history, with_history),
    )
    monkeypatch.setattr(cr, "_check_age", lambda *args: None)
    settings = cr.SETTINGS[replay.exercise]
    results = cr.tabulate(invented, settings, register)
    moved = {
        side.sum() // len(config.draw_indices)
        for option in results.blocks
        if option.option == cr.OWN_ONLY
        for main in results.blocks
        if main.group == cr.SHARED and main.option == cr.MAIN
        for a, b in zip(main.cells, option.cells, strict=True)
        for side in (a.mask & ~b.mask, b.mask & ~a.mask)
    }
    assert min(moved - {FIRST}) >= PEOPLE
    entry = checked_document(results, register)["tables"][cr.FIG3]
    assert entry["not_printed"] == {cr.SHARED: {cr.OWN_ONLY: NOT_PRINTED}}
    # Case 2 leaves out half of the weight, and the two another quarter.
    expected = dict.fromkeys(cr.CASES, FIRST) | {
        cr.CASES[1]: SHARE_WITHHELD,
        cr.CASES[4]: "fewer than 100 people",
        LEFT: 75,
    }
    assert [b["option"] for b in entry["groups"]] == [
        cr.MAIN,
        cr.POOLED,
        cr.ALL,
    ]
    assert all(b["left_out_percent"] == expected for b in entry["groups"])


def test_undated_marriage_leaves_the_status_unknown(inputs):
    rng = random_stream(57)
    person, _ = choose(inputs, "never_married", rng)
    spouse, _ = choose(inputs, "intact", rng)
    pay = {1984: rng.random(), 1990: rng.random()}
    own = adjusted_pay(inputs, person, pay.items()).mean()
    for start, fields, shared, cases in (
        # Reported as married, but nobody knows since when.
        (pd.NA, dict(last_known_status="married"), np.nan, {3}),
        # Divorced in some year after 1985, and nobody knows in which.
        (1985, dict(how_ended="divorce"), np.nan, {3}),
        # Married from 1985 to 1988, so single in both of the years.
        (1985, dict(how_ended="divorce", end_year=1988), own, set()),
    ):
        linked = marry(inputs, person, spouse, start, **fields)
        pop = survey(linked, {person: pay})
        check_averages(pop, [(person, cr.MAIN, own, shared, cases)])


@pytest.mark.parametrize("test", cr.PROJECTIONS)
def test_file_names_both_sources_of_the_wage_index(test, register):
    results = cr.Results(cr.SETTINGS[test], [], None, {}, (START,))
    document = cr.public_document(results, cr.Marks({}, {}), register)
    first = tr2008_runner._TR2008_AWI_FIRST_YEAR
    assert document["inputs"]["SSA parameters: wages"]["released"] == (
        f"From {first} on, the wage index comes from the Trustees Report "
        "2008. The index for earlier years and the taxable maximum come from "
        "SSA's own series. Our copy of those is in newer software."
    )


def test_file_says_that_the_finished_test_has_no_unknown_sex(
    cut, cut_inputs, register
):
    results = cr.Results(cut_settings(), [], None, {}, (START,))
    document = cr.public_document(results, cr.Marks({}, {}), register)
    assert document["marriage"] == (
        "Separated counted as married. The finished test leaves out people "
        "whose sex isn't on record. If there were any, they would be in "
        "Total only."
    )
    person = cut.members.person_id.iloc[FIRST]
    records = cut_inputs.death_records
    unknown = records.assign(sex=records.sex.mask(records.person_id == person))
    cohort = age67.build_age67_cohort(
        replace(cut_inputs, death_records=unknown, provenance={}),
        age67.Age67Spec(),
    )
    assert set(cut.members.person_id) - set(cohort.observations.person_id) == {
        person
    }
