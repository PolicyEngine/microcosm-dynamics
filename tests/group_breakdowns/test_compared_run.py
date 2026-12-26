"""Invented cohorts, and the rule for the public file, in tests."""

# ruff: noqa: E402

import copy
import hashlib
import json
import os
import sys
from collections import Counter
from dataclasses import replace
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
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.uniform_cut_track_u import runner

SEED = 319027073
INPUT_SEED = SEED % 1000
# The least people and families, and the two halves of the registered split.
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


def finished(results, register):
    """Read the finished file, after the checks that the script makes."""
    document = cr.public_document(
        results, register, registration=dict(pointer=POINTER, commit=COMMIT)
    )
    cr.recount(document, results)
    text = cr.file_text(document)
    cr.check_public(text, register)
    return json.loads(text)


def without_rows(test, register):
    """A file's texts, before anybody is sorted into rows."""
    results = cr.Results(cr.SETTINGS[test], [], None, (START,))
    return cr.public_document(results, register)


def test_projection_copies_and_new_fifths(projected, register):
    config, parent, replay, pop = projected
    settings = cr.SETTINGS[replay.exercise]
    cr.check_policy(settings, config)
    assert pop.frame.age.eq(END - pop.frame.birth_year).all()
    results = cr.tabulate(pop, settings, register)
    document = finished(results, register)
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
    assert [b.table for b in results.blocks] == [cr.FIG2, cr.FIG3]


def test_ranks_precede_recipient_selection(projected, register):
    *_, pop = projected
    rng = random_stream(1)
    people = pop.frame.person_id.unique()
    kept = rng.choice(people, size=len(people) // HALVES, replace=False)
    reduced = replace(pop, frame=pop.frame[pop.frame.person_id.isin(kept)])
    full = cr.Assignments(register, pop)
    subset = cr.Assignments(register, reduced)
    ranks = full.build(cr.SHARED).frame
    assert set(ranks.person_id) == set(pop.pool.person_id)
    assert ranks.equals(subset.build(cr.SHARED).frame)
    a = full.assign(cr.FIG3)
    b = subset.assign(cr.FIG3)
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
        results = cr.tabulate(pop, cr.SETTINGS["uniform_cut"], register)
    return pop, results


def test_poverty_both_tables(poverty, register, cut):
    pop, results = poverty
    doc = finished(results, register)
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
        groups = cr._groups(register, table)
        sizes = {g: len(cr._rows(register, g)) for g in groups}
        # The program compares 15 rows with the finished test. The report
        # has 21 others.
        assert sum(n for g, n in sizes.items() if g in cr.COPIED) == 15
        assert sum(n for g, n in sizes.items() if g not in cr.COPIED) == 21
        entry = doc["tables"][table]
        rate = cut_settings()["model"]["rate"] * PERCENT
        assert entry["timing"] == (
            "The report cuts benefits by 13 percent, beginning in 2004. "
            f"We cut them by {rate:g} percent in one year for each person: "
            "the year that their reported income is for. Those years run "
            f"from {years.min()} to {years.max()}."
        )
        # The file doesn't print the total, but the program works it out.
        assignment = cr.Assignments(register, pop).assign(table)
        cell = cr._breakdown(pop, assignment, None).cell(cr.TOTAL, cr.TOTAL)
        total = cr._estimate(cell.statistic(statistic))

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
        assert assignment.mask(cr.TOTAL, cr.TOTAL).sum() == len(frame)
        assert [total.value, total.spread, total.gap] == pytest.approx(
            [PERCENT * mean, PERCENT * se, PERCENT * np.mean(gaps)], rel=1e-9
        )
    assert set(results.years) == set(pop.frame.income_year)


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


def test_unknown_sex_stops(cut, cut_inputs, inputs, register, monkeypatch):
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
    assignment = cr.Assignments(register, pop).assign(cr.T19)
    assert assignment.mask(cr.TOTAL, cr.TOTAL)[pos].all()
    assert assignment.unclassified_mask(cr.GENDER)[pos].all()
    # Even if every copied row is the finished test's own.
    monkeypatch.setattr(cr, "_check_poverty", lambda *args: None)
    with pytest.raises(common.GroupBreakdownRefusal, match="no age or sex"):
        cr.tabulate(pop, cr.SETTINGS["uniform_cut"], register)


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
    settings = cr.SETTINGS["minimum_benefit"]
    tabulation = document["rows"]["MS0"]["tabulation"]
    cells = tabulation["cells"]
    rng = random_stream(5)
    for cell in cells:
        people = PEOPLE * (HALVES if cell["row"] == "all" else 1)
        cell.update(
            defined=True,
            unweighted_n=people,
            unweighted_receiving=people // HALVES,
            share_percent=rng.random() * PEOPLE,
            design_se=dict(se=rng.random()),
        )
        tabulation["n_column"][cell["row"]]["unweighted"] = people
    expected = {(c["option"], c["row"]): c["share_percent"] for c in cells}
    rng.shuffle(cells)
    results = cr.minimum_results(document, settings)
    (block,) = results.blocks
    assert {
        (int(e.statistic.removeprefix("option_")), cell.row.label.lower()): (
            e.value
        )
        for cell in block.cells
        for e in cell.estimates
    } == {k: v for k, v in expected.items() if k[1] != "all"}
    report = finished(results, register)
    assert "is not equivalent" in report["receiving"]
    income_year = cr.policy.SNAPSHOT_INCOME_YEAR
    assert report["tables"][cr.T6]["timing"] == (
        f"{income_year} incomes, three years before the table's "
        f"{register.tables[cr.T6].period}"
    )
    removed = cells.pop()
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.minimum_results(document, settings)
    cells.extend([removed, removed])
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.minimum_results(document, settings)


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
    written, checked = [], []
    monkeypatch.setattr(
        common,
        "write_artifact_pair",
        lambda **kw: written.append(kw["artifact"]),
    )

    # Remember what the last two checks read before the file is written.
    def remember(check):
        def run(first, second):
            assert not written
            checked.append(first)
            check(first, second)

        return run

    for name in ("recount", "check_public"):
        monkeypatch.setattr(cr, name, remember(getattr(cr, name)))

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
    # The public check has read exactly the text that the writer makes.
    (artifact,) = written
    assert checked == [artifact, json.dumps(artifact, indent=2) + "\n"]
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
    monkeypatch.setitem(cr.SETTINGS, "minimum_benefit", settings)
    results, _ = cli._minimum(settings, state(), register, lambda name: None)
    assert results.sample is None
    finished(results, register)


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
    out = cr.averages(*args)
    assert out[list(cr.CASES)].to_numpy().tolist() == (
        np.eye(len(cr.CASES), dtype=bool).tolist() + [[False] * len(cr.CASES)]
    )
    assert out.shared.isna().iloc[:-1].all()
    assert out[out.person_id == known].shared.notna().all()
    # Only cases 1 and 8 exclude an own average.
    assert set(np.flatnonzero(out.own.isna()) + 1) == {1, 8}


def test_every_row(poverty, register):
    _, results = poverty
    doc = finished(results, register)
    assert len(doc["closed"]) == len(register.not_covered)
    assert doc["other_tables"] == cr.CLOSED
    for table, data in doc["tables"].items():
        assert [
            b["group"]
            for b in data["groups"]
            if b.get("rows") or b.get("not_printed")
        ] == [b.name for b in cr.BREAKDOWNS[table]]
    doc["tables"][cr.T19]["groups"].pop()
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.check_public(cr.file_text(doc), register)


def test_no_private_counts(minimum_parent, register, capsys, monkeypatch):
    rng = random_stream(13)
    # Half of an even number of people receive the minimum in each row.
    planted = int(rng.integers(PEOPLE, PEOPLE * PEOPLE)) * FAMILIES + 2
    doc = copy.deepcopy(minimum_parent.document)
    tabulation = doc["rows"]["MS0"]["tabulation"]
    for cell in tabulation["cells"]:
        people = planted * (HALVES if cell["row"] == "all" else 1)
        cell.update(
            defined=True,
            unweighted_n=people,
            unweighted_receiving=people // HALVES,
            weighted_n=float(planted),
            share_percent=rng.random(),
        )
        tabulation["n_column"][cell["row"]]["unweighted"] = people
    results = cr.minimum_results(doc, cr.SETTINGS["minimum_benefit"])
    public = finished(results, register)
    encoded = json.dumps(public)
    assert str(planted) not in encoded and "weighted_n" not in encoded
    public["tables"][cr.T6]["groups"][FIRST]["rows"][FIRST][
        "numerator"
    ] = planted
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.check_public(cr.file_text(public), register)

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
        results = cr.tabulate(pop, cr.SETTINGS["uniform_cut"], register)
        finished(results, register)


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
    # No breakdowns. Only the recount and the final check can reject this.
    monkeypatch.setattr(
        cli,
        "_uniform_cut",
        lambda settings, *a: (
            cr.Results(settings, [], None, (START,)),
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
    results = replace(poverty[1], settings=cut_settings())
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
    values = cr._averaged(pop).set_index("person_id")
    for person, own, shared, numbers in expected:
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
            (spouse, none, none, {1}),
            # Case 5 is a spouse without one.
            (person, own, none, {5}),
        ],
    )
    assert spouse not in set(pop.careers.person_id)
    ranks = cr.Assignments(register, pop).build(cr.SHARED).frame
    fifth = register.groups[cr.SHARED].inputs[FIRST]
    assert ranks.set_index("person_id")[fifth].isna()[spouse]


def test_years_without_an_answer_are_no_zeros(inputs):
    rng = random_stream(42)
    person, _ = choose(inputs, "never_married", rng)
    # Zero pay is an answer. The other 28 years or more have none.
    pay = {1985: rng.random(), 1990: 0.0, 1995: rng.random()}
    pop = survey(inputs, {person: pay})
    total = adjusted_pay(inputs, person, pay.items()).sum()
    check_averages(pop, [(person, total / 3, total / 3, set())])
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
    other = adjusted_pay(inputs, spouse, zip(years, theirs, strict=False))
    both = pay.sum(axis=0)[:-1] / HALVES
    both = adjusted_pay(inputs, spouse, zip(years, both, strict=False))
    none = np.nan
    check_averages(
        pop,
        [
            # Case 6 is a married year missing from the spouse's record.
            (person, own.mean(), none, {6}),
            # The spouse's own record lacks that year, so it can't matter.
            (spouse, other.mean(), both.mean(), set()),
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
    check_averages(pop, [(person, mean, mean, set())])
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
    document = without_rows(test, register)
    for sentence in (
        "A record starts no earlier than 1968 and age 22.",
        "A year is on it if our survey data give the person's pay for that "
        "year, even if that's zero.",
        "From 1997 on, the survey skips every other year.",
        "A skipped year gets the average of the pay in the year before and "
        "the year after it, or the pay of the one that we have.",
        "No other year is on record, so the average leaves it out and "
        "doesn't take it for zero pay.",
        "A spouse's record works the same way.",
    ):
        # Test 2 reads the survey's answers, with no skipped year filled in.
        assert (sentence in document["earnings"]) == (test in cr.PROJECTIONS)


@pytest.mark.parametrize("test", (*cr.PROJECTIONS, "uniform_cut"))
@pytest.mark.parametrize(
    "sentence, tests",
    (
        (
            "Pay for 1993 and later years, and for wives also 1992, leaves out "
            "what people earn from their own unincorporated business or farm.",
            (*cr.PROJECTIONS, "uniform_cut"),
        ),
        # Test 2 prints no shared earnings.
        (
            "For shared earnings, we take marital status from the dates of a "
            "person's marriages. A "
            "marriage without a reported end goes on, also after the person's "
            "last report. Between marriages, the person is widowed or divorced. "
            "If a marriage lacks a date, or nobody knows how it ended, the status "
            "can be unknown in years that no dated marriage covers.",
            cr.PROJECTIONS,
        ),
        # The reasons for having no fifth, in words alone.
        (
            "Somebody can lack a fifth for these reasons: no own record at ages "
            "22–62; no marriage history; unknown marital status; multiple "
            "marriages in force; spouse unknown or without a career; spouse year "
            "missing; spouse record disagrees; wage index missing.",
            cr.PROJECTIONS,
        ),
    ),
    ids=("business", "marriages", "reasons"),
)
def test_file_says_what_the_survey_leaves_open(
    test, sentence, tests, register
):
    document = without_rows(test, register)
    assert (sentence in document["earnings"]) == (test in tests)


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
        expected.append((who, *means, set()))
    check_averages(pop, expected)


def test_future_spouse_record(inputs):
    # The 1936 cohort's income year is at age 67. A spouse seen only
    # later has no record as of that income year, so there's no average.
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
    values = cr._averaged(pop)
    base = params.nawi[pool.birth_year.item() + INDEX_AGE]
    pay = careers.earnings.item() * base / params.nawi[careers.year.item()]
    assert values.own.item() == pytest.approx(pay)
    assert values.shared.isna().item()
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
    values = cr.averages(*args)
    assert not values[list(cr.CASES)].any().any()
    # At and after age 60 pay is already in the index year's units.
    assert values.own.item() == pytest.approx(own.mean(), rel=1e-12)
    assert values.shared.item() == pytest.approx(
        (own + partner).mean() / HALVES, rel=1e-12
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

    for group, column, within in (
        (cr.OWN, "own", False),
        (cr.COUPLE, "shared", False),
        (cr.SHARED, "shared", True),
    ):
        config = projection.TrackAConfig() if group == cr.SHARED else None
        pop = cr.Population(frame, frame, None, (), None, {}, config=config)
        builder = cr.Assignments(register, pop)
        builder.averaged = frame
        built = builder.build(group)
        key = register.groups[group].inputs[FIRST]
        assert built.frame[key].tolist() == expected(column, within)


def test_some_college(poverty, register):
    pop, _ = poverty
    rng = random_stream(19)
    # Some college without a degree counts with high school.
    frame = pop.frame.assign(
        education_years=rng.integers(13, 16, len(pop.frame))
    )
    builder = cr.Assignments(register, replace(pop, frame=frame))
    assert builder.assign(cr.T19).mask(cr.EDUCATION, "high_school").all()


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
    observed = builder.build(cr.LABOR).frame
    for field in (low, high):
        assert pd.isna(observed[field].iloc[FIRST])
        assert observed[field].iloc[-1] == WINDOW


def figures(sample, masks, estimates):
    """The first step's rows of both figures, with these masks."""
    blocks = []
    for table in (cr.FIG2, cr.FIG3):
        (breakdown,) = cr.BREAKDOWNS[table]
        first = next(breakdown.rows())
        cells = [
            cr.Cell(row, sample.counts(mask), estimates, mask)
            for row, mask in zip(first, masks, strict=True)
        ]
        blocks.append(cr.Block(table, breakdown, cells))
    return cr.Results(cr.SETTINGS["fra68"], blocks, sample)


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
    assert all(domain.sum() == len(ids) for domain in sample.counted)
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
    results = figures(sample, masks, tuple(estimates))
    doc = finished(results, register)
    assert (
        "smallest count in any draw and under either policy" in doc["people"]
    )
    for table, source in (
        (cr.FIG2, "from the blind test"),
        (cr.FIG3, "post hoc"),
    ):
        row = doc["tables"][table]["groups"][FIRST]["rows"][FIRST]
        assert row["source"] == source
        assert row["people"] == PEOPLE + ROUND_TO
        assert row["results"] == expected


def test_minimum_public_cells_and_everybody(minimum_parent, register):
    rng = random_stream(23)
    document = copy.deepcopy(minimum_parent.document)
    expected = {}
    tabulation = document["rows"]["MS0"]["tabulation"]
    cells = tabulation["cells"]
    n = int(rng.integers(PEOPLE, PEOPLE + ROUND_TO)) // HALVES * HALVES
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
        tabulation["n_column"][item["row"]]["unweighted"] = size
        expected.setdefault(item["row"], {})[f"option_{item['option']}"] = (
            dict(
                percent=round(share, 1),
                design_se=round(error, 2),
                half_sample_gap=round(gap, 2),
            )
        )

    def report():
        results = cr.minimum_results(document, cr.SETTINGS["minimum_benefit"])
        (sexes,) = finished(results, register)["tables"][cr.T6]["groups"]
        return {row["label"]: row["results"] for row in sexes["rows"]}

    assert report() == dict(Men=expected["men"], Women=expected["women"])
    victim = next(c for c in cells if c["row"] != "all")
    few = n - int(rng.integers(1, EVENTS))
    everybody = cr._single(cells, option=victim["option"], row="all")
    everybody["unweighted_receiving"] += few - victim["unweighted_receiving"]
    victim["unweighted_receiving"] = few
    assert report() == dict(All=expected["all"])


AMOUNTS = ("own", "shared")


def every_row(patch):
    """Take the first step's rows, however small. Nobody gets a row apart."""

    def choose(breakdown, counts):
        tables = [t for t, b in cr.BREAKDOWNS.items() if breakdown in b]
        return tables, next(breakdown.rows())

    patch.setattr(cr, "choose", choose)


def printed_rows(rows, table):
    """The first step's rows as the file has them, by their labels."""
    found = {}
    for breakdown in cr.BREAKDOWNS[table]:
        masks = list(rows[breakdown.group].values())
        nowhere = ~np.logical_or.reduce(masks)
        for i, row in enumerate(next(breakdown.rows())):
            joined = nowhere if i == breakdown.joins else False
            found[breakdown.name, row.label] = masks[i] | joined
    return found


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
    """Everybody's averages, without the program's own way of joining them."""
    parts = []
    years = [None] if pop.projection else pop.pool.income_year.unique()
    for year in years:
        part, records = pop.pool, pop.careers
        if year is not None:
            part = part[part.income_year == year]
            records = records[records.year <= year]
        people = part[["person_id", "birth_year"]]
        # The averages of each person have their own tests above.
        pay = cr.averages(records, people, pop.params, pop.marriages)
        parts.append(part.merge(pay, on="person_id"))
    return pd.concat(parts, ignore_index=True)


def poverty_rows(pop, pool):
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

    school = dict(
        dropout=years < 12,
        high_school=(years >= 12) & (years < 16),
        college=years >= 16,
    )
    pay = pop.careers[pop.careers.person_id.isin(frame.person_id)]
    births = pay.person_id.map(frame.set_index("person_id").birth_year)
    pay = pay[(pay.year - births).between(FIRST_AGE, LAST_AGE)]

    def count(records):
        found = frame.person_id.map(records.person_id.value_counts())
        return found.fillna(FIRST).to_numpy(int)

    seen = count(pay[pay.earnings.notna()])
    worked = count(pay[pay.earnings > 0])
    # Fewer than half the years give no row.
    enough = HALVES * seen >= WINDOW
    scaled = np.where(enough, WINDOW * worked // np.maximum(seen, 1), -1)

    labor = {
        key: (scaled >= a) & (scaled <= b)
        for key, a, b in (
            ("years_under_20", 0, 19),
            ("years_20_29", 20, 29),
            ("years_30_34", 30, 34),
            ("years_35_plus", 35, WINDOW),
        )
    }

    def fifth(amount):
        rank = frame.person_id.map(fifths(pool, amount))
        return {f"fifth_{i}": rank.eq(i) for i in range(1, 6)}

    rows = {
        cr.TOTAL: {cr.TOTAL: np.ones(len(frame), dtype=bool)},
        "boomers_gender": sexes,
        "boomers_marital": marital,
        "boomers_gender_marital": {
            f"{s}_{m}": sexes[s] & marital[m] for s in sexes for m in marital
        },
        "boomers_race": race,
        cr.EDUCATION: school,
        cr.LABOR: labor,
        cr.OWN: fifth("own"),
        cr.COUPLE: fifth("shared"),
    }
    return {
        group: {k: np.asarray(m, dtype=bool) for k, m in row.items()}
        for group, row in rows.items()
    }


def figure_rows(pop, pool):
    """Who belongs in each age group and fifth, from the people's own ages."""
    frame = pop.frame
    ages = dict(
        age_50_61=(50, 61),
        age_62_64=(62, 64),
        age_65_69=(65, 69),
        age_70_79=(70, 79),
        age_80_plus=(80, np.inf),
    )
    place = frame.person_id.map(fifths(pool, "shared", within=True))
    return {
        cr.AGE: {
            key: frame.age.between(*limits).to_numpy()
            for key, limits in ages.items()
        },
        cr.SHARED: {f"fifth_{i}": place.eq(i).to_numpy() for i in range(1, 6)},
    }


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


def check_people(pop, results, register, rows, domains):
    """Compare each row's numbers with a count of its own members."""
    frame = pop.frame
    poor = [f for f in ("poor_baseline", "poor_reform") if f in frame]
    fields = frame[["person_id", "family_unit_id", *poor]]
    builder = cr.Assignments(register, pop)
    for table in results.settings["tables"]:
        assignment = builder.assign(table)
        # Every row of the report, those that the file leaves out included.
        for group in cr._groups(register, table):
            for key in cr._rows(register, group):
                assert np.array_equal(
                    assignment.mask(group, key), rows[group][key]
                )

    def count(mask):
        part = fields[mask]
        before, after = (
            (set(part.person_id[part[flag]]) for flag in poor)
            if poor
            else (set(), set())
        )
        return (
            part.person_id.nunique(),
            part.family_unit_id.nunique(),
            (len(before), len(after)) if poor else (),
            (len(after - before), len(before - after)) if poor else (),
        )

    counted = np.logical_or.reduce(domains)
    for block in results.blocks:
        expected = printed_rows(rows, block.table)
        for cell in block.cells:
            mask = expected[block.breakdown.name, cell.row.label]
            # These numbers decide which rows are printed.
            assert [
                (n.people, n.families, n.events, n.moves) for n in cell.counts
            ] == [count(mask & domain) for domain in domains]
            assert np.array_equal(cell.mask, mask & counted)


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
    return replace(pop, careers=fuller_careers(pop, random_stream(30)))


def repeat_people(pop, averaged_pay, rows, domains, patch, rng):
    """Repeat people so that each row of a group has its own number of them.

    Each copy is another person with the same fields and averages, and two
    copies share a family. Only the first has a weight, so that the fifths
    stay the same.
    """
    people = pd.Index(pop.pool.person_id)
    who = people.get_indexer(pop.frame.person_id)
    table = cr.FIG3 if pop.projection else cr.T19
    shown_rows = printed_rows(rows, table)
    names = [name for name, _ in shown_rows]
    members = np.array([[m & d for d in domains] for m in shown_rows.values()])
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

    def averaged(_):
        fields = [*AMOUNTS, *cr.CASES]
        pay = averaged_pay.set_index("person_id")[fields]
        pay = pay.loc[people[original]].reset_index(drop=True)
        return pd.concat([pool, pay], axis=1)

    # The two tests of the rows' own shares and means compare the averages.
    patch.setattr(cr, "_averaged", averaged)
    many = replace(
        pop,
        frame=frame,
        pool=pool,
        careers=careers,
    )
    again = {n: {k: m[source] for k, m in r.items()} for n, r in rows.items()}
    return many, again, [domain[source] for domain in domains]


def test_poverty_rows_print_their_own_shares(poverty, register, monkeypatch):
    pop = fuller_people(poverty[0])
    frame = pop.frame
    every_row(monkeypatch)
    results = cr.tabulate(pop, cr.SETTINGS["uniform_cut"], register)
    rows = poverty_rows(pop, average_pay(pop))
    everyone = [np.ones(len(frame), bool)]
    check_people(pop, results, register, rows, everyone)

    def share(flag, mask):
        part = frame[mask]
        if not part.weight.sum():
            return None
        return PERCENT * np.average(part[flag], weights=part.weight)

    shown = Counter()
    for block in results.blocks:
        flag = {cr.T19: "poor_baseline", cr.T21: "poor_reform"}[block.table]
        expected = [
            share(flag, mask)
            for (name, _), mask in printed_rows(rows, block.table).items()
            if name == block.breakdown.name
        ]
        # A percent that can't be worked out closes the breakdown.
        if None in expected:
            assert not block.cells
            continue
        values = [cell.estimates[FIRST].value for cell in block.cells]
        assert values == pytest.approx(expected, rel=1e-9)
        # The rows have different numbers.
        assert len({round(v, 1) for v in values}) > 1
        shown[block.table] += 1
    assert shown[cr.T19] == shown[cr.T21] >= 3


def test_figure_rows_print_their_own_means(projected, register, monkeypatch):
    *_, replay, pop = projected
    every_row(monkeypatch)
    results = cr.tabulate(pop, cr.SETTINGS[replay.exercise], register)
    frame = with_amounts(pop)
    rows = figure_rows(pop, average_pay(pop))
    check_people(pop, results, register, rows, recipients(pop, frame))

    def changes(part):
        """The change in the mean benefit, and the mean of own changes."""
        base, reform = part[part.base > 0], part[part.reform > 0]
        both = base[base.reform > 0]
        before = np.average(base.base, weights=base.weight)
        after = np.average(reform.reform, weights=reform.weight)
        own = np.average(both.reform / both.base, weights=both.weight)
        return after / before - 1, own - 1

    shared = results.blocks[-1]
    assert shared.breakdown.group == cr.SHARED
    expected = {}
    for (name, label), mask in printed_rows(rows, cr.FIG3).items():
        assert name == "Shared earnings"
        draws = [changes(p) for _, p in frame[mask].groupby("draw")]
        assert len(draws) == len(pop.config.draw_indices)
        expected[label] = [PERCENT * m for m in np.mean(draws, axis=0)]
    assert {cell.row.label for cell in shared.cells} == expected.keys()
    for cell in shared.cells:
        assert [e.statistic for e in cell.estimates] == [
            "ratio_of_scenario_means",
            "mean_of_individual_ratios",
        ]
        assert [e.value for e in cell.estimates] == pytest.approx(
            expected[cell.row.label], rel=1e-9
        )


def test_everybody_has_their_own_averages(inputs, register):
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
    expected = own.mean(axis=1), {known: couple.mean()}
    # Poverty takes each income year alone, and a projection everyone at once.
    pool = persons.assign(income_year=careers.year.max())
    for config in (None, projection.TrackAConfig()):
        pop = cr.Population(
            pool, pool, careers, marriages, params, {}, config=config
        )
        builder = cr.Assignments(register, pop)
        chosen = builder.pool().set_index("person_id")
        for amount, answer in zip(AMOUNTS, expected, strict=True):
            assert chosen[amount].dropna().to_dict() == pytest.approx(
                dict(answer), rel=1e-12
            )


def print_invented_results(pop, rows, domains, settings, register, patch, rng):
    """Give every row its own three numbers and compare them as printed."""
    # The whole parts all differ, so the rounded numbers do too.
    count = PEOPLE * EVENTS
    numbers = iter(rng.permutation(count) + rng.random(count) / HALVES)
    made = {}
    assign_rows = cr._assign_rows

    def remember(*args):
        # Only then does the program work out what it prints.
        made.clear()
        return assign_rows(*args)

    def tabulate(*args, **kwargs):
        def statistic(group, key, name):
            row = group, key, name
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

    every_row(patch)
    patch.setattr(cr, "_assign_rows", remember)
    patch.setattr(cr.gb, "tabulate_projection_breakdown", tabulate)
    patch.setattr(cr.gb, "tabulate_poverty_breakdown", tabulate)
    # Invented numbers can't equal the blind test's in the copied rows.
    patch.setattr(cr, "_check_age", lambda *args: None)
    patch.setattr(cr, "_check_poverty", lambda *args: None)
    results = cr.tabulate(pop, settings, register)
    tables = cr.public_document(results, register)["tables"]
    check_people(pop, results, register, rows, domains)
    spread = "draw_sd" if pop.projection else "design_se"
    printed = {}
    for table, data in tables.items():
        people = {
            place: half_up(min((mask & d).sum() for d in domains))
            for place, mask in printed_rows(rows, table).items()
        }
        assert people == {
            (item["group"], row["label"]): row["people"]
            for item in data["groups"]
            for row in item["rows"]
        }
        for breakdown, item in zip(
            cr.BREAKDOWNS[table], data["groups"], strict=True
        ):
            for i, row in enumerate(item["rows"]):
                for name, shown in row["results"].items():
                    printed[breakdown.group, f"row_{i}", name] = (
                        shown["percent"],
                        shown[spread],
                        shown["half_sample_gap"],
                    )
    assert printed == {
        row: (round(value, 1), round(spread, 2), round(gap, 2))
        for row, (value, spread, gap) in made.items()
    }
    return Counter(name for *_, name in printed)


def test_poverty_rows_print_invented_results(poverty, register, monkeypatch):
    pop, rng = fuller_people(poverty[0]), random_stream(39)
    pool = average_pay(pop)
    many = repeat_people(
        pop,
        pool,
        poverty_rows(pop, pool),
        [np.ones(len(pop.frame), dtype=bool)],
        monkeypatch,
        rng,
    )
    settings = cr.SETTINGS["uniform_cut"]
    shown = print_invented_results(*many, settings, register, monkeypatch, rng)
    # Six breakdowns in the first step: 2, 4, 4, 3, 4 and 5 rows.
    assert shown == dict(poverty_rate_current_law=22, poverty_rate_proposal=22)


def test_figure_rows_print_invented_results(projected, register, monkeypatch):
    *_, replay, pop = projected
    settings, rng = cr.SETTINGS[replay.exercise], random_stream(40)
    pool = average_pay(pop)
    many = repeat_people(
        pop,
        pool,
        figure_rows(pop, pool),
        recipients(pop, with_amounts(pop)),
        monkeypatch,
        rng,
    )
    shown = print_invented_results(*many, settings, register, monkeypatch, rng)
    # Five ages and five fifths.
    assert shown == dict(
        ratio_of_scenario_means=10, mean_of_individual_ratios=10
    )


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
    results = cr.Results(settings, [], None, (START,))
    document = cr.public_document(results, register)
    for block in ("report", "model"):
        expected = dict(settings[block])
        # Only the note says what kind of year this is.
        del expected["start_year"]
        assert document[block] == expected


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
    ranks = cr.Assignments(register, pop).build(cr.SHARED).frame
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
            (own.mean(), both.mean(), set()),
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
        [(own.mean(), both.mean(), set())],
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
    check_outsider(
        inputs,
        linked,
        person,
        spouse,
        pay,
        [(own.mean(), np.nan, {case})],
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
    cases, shared = (set(), both.mean()) if known else ({5}, np.nan)
    pop = check_outsider(
        inputs,
        linked,
        person,
        spouse,
        {2008: pay},
        [(own.mean(), shared, cases)],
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
        [(own, np.nan, {5})],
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
        [(own, both, set())],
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
    check_averages(pop, [(person, own, both, set())])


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
        cr._averaged(pop)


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
        check_averages(pop, [(person, own, np.nan, {6})])
    else:
        with pytest.raises(ValueError, match="finite and non-negative"):
            cr._averaged(pop)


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
    check_averages(pop, [(person, own, both, set())])
    # One year of 41 is known, and that's too short a record for a row.
    years = cr.Assignments(register, pop).build(cr.LABOR).frame
    assert (
        years.loc[row, list(register.groups[cr.LABOR].inputs)]
        .isna()
        .all(axis=None)
    )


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
        cr._averaged(pop)


@pytest.mark.parametrize("test", cr.SETTINGS)
def test_file_says_once_what_a_loss_counts_as(test, register):
    document = without_rows(test, register)
    rule = "A year with a loss counts as a year without pay."
    # Test 4 uses nobody's lifetime pay.
    assert str(document).count(rule) == (test != "minimum_benefit")
    pay = f"from their own unincorporated business or farm. {rule}"
    assert (pay in document.get("earnings", "")) == (rule in str(document))
    # In tests 1 and 3, a loss in the starting cohort is another matter.
    exceptions = (
        f"{rule} This concerns spouses outside the starting cohort. A loss "
        "on the record of somebody in the cohort stops the program. If "
        "somebody in the cohort had a loss at 21, right before a year that "
        "the survey skipped, the skipped year's pay is the average with the "
        "loss."
    )
    assert (exceptions in str(document)) == (test in cr.PROJECTIONS)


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
    # No record at all doesn't disagree.
    if record in ("single", "other", "nobody"):
        cases.add(7)
    check_averages(pop, [(person, own, np.nan if cases else both, cases)])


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
    check_averages(
        pop,
        [
            (person, own, np.nan, {7}),
            # By their own record, the spouse is single.
            (spouse, theirs, theirs, set()),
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
    out = cr.averages(careers, persons, params, marriages)
    expected = [
        row[:-1] + [case >= len(cr.CASES)]
        for case, row in enumerate(others, start=1)
    ]
    assert out[list(cr.CASES)].to_numpy().tolist() == expected
    assert out.shared.isna().all()


@pytest.mark.parametrize("case", range(1, 9))
def test_no_fifth_without_a_reason_stops(register, case):
    ids = np.arange(PEOPLE)
    missing = ids < EVENTS
    frame = pd.DataFrame(dict(person_id=ids, observation_id=ids))
    for number, name in enumerate(cr.CASES, start=1):
        frame[name] = missing & (number == case)
    builder = cr.Assignments(
        register, cr.Population(frame, frame, None, (), None, {})
    )
    builder.averaged = frame
    cr._check_reasons(builder, frame, missing)
    # One more person, and none of the eight reasons fits.
    with pytest.raises(common.GroupBreakdownRefusal, match="unexplained"):
        cr._check_reasons(builder, frame, ids <= EVENTS)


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
        check_averages(pop, [(person, own, shared, cases)])


@pytest.mark.parametrize("test", cr.PROJECTIONS)
def test_file_names_both_sources_of_the_wage_index(test, register):
    document = without_rows(test, register)
    first = tr2008_runner._TR2008_AWI_FIRST_YEAR
    assert document["inputs"]["SSA parameters: wages"]["released"] == (
        f"From {first} on, the wage index comes from the Trustees Report "
        "2008. The index for earlier years and the taxable maximum come from "
        "SSA's own series. Our copy of those is in newer software."
    )


def test_file_says_that_the_finished_test_has_no_unknown_sex(
    cut, cut_inputs, register
):
    document = without_rows("uniform_cut", register)
    assert document["marriage"] == (
        "Separated counted as married. We copy marital status from the "
        "finished test. It comes from the person's marriage history. If "
        "that's missing or unclear, a household relationship on record can "
        "show that somebody is married. The finished test leaves out people "
        "whose sex isn't on record. If there were any, the program would "
        "stop."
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


# The output rule: which numbers a file prints. These people are made up, and
# the answers are worked out by hand.

RULE = """
1, 3 | A. Age in 2030 (Figure 2) | 50–61 · 62–64 · 65–69 · 70–79 · 80+ | 50–64 · 65–69 · 70–79 · 80+ | 50–64 · 65+ | can't happen
1, 3 | B. Shared earnings (Figure 3) | lowest · second · middle · fourth · highest | lowest two · middle · highest two | lowest two · highest three | "no fifth"; middle
2 | C. Sex | women · men | none | none | can't happen
2 | D. Marital status | married · widowed · divorced · never married | married · widowed · divorced or never married | married · not married | "not known"; never married
2 | E. Race and ethnicity | White · Black · Hispanic · other | White · Black · Hispanic or other | White · Black, Hispanic or other | "no answer"; other
2 | F. Years of schooling | 0–11 · 12–15 · 16+ | 0–11 · 12+ | 0–15 · 16+ | "no answer"; 12–15
2 | G. Years in the labor force | under 20 · 20–29 · 30–34 · 35+ | under 30 · 30–34 · 35+ | under 30 · 30+ | "record too short"; 20–29
2 | H. Own earnings | lowest · second · middle · fourth · highest | lowest two · middle · highest two | lowest two · highest three | "no fifth"; middle
4 | I. Sex (Table 6) | men · women | all | none | point 6
"""
NOT_PRINTED = (
    "Not printed: too few people or cases in a row, even after merging."
)
UNDER_HALF = "Under half of the people have a fifth. We draw no conclusion."
FILES = {
    "cola": (cr.FIG2, cr.FIG3),
    "fra68": (cr.FIG2, cr.FIG3),
    "uniform_cut": (cr.T19, cr.T21),
    "minimum_benefit": (cr.T6,),
}
# The columns of each table, in the rule's order.
COLUMNS = {
    cr.FIG2: ["ratio_of_scenario_means", "mean_of_individual_ratios"],
    cr.FIG3: ["ratio_of_scenario_means", "mean_of_individual_ratios"],
    cr.T19: ["poverty_rate_current_law"],
    cr.T21: ["poverty_rate_proposal"],
    cr.T6: ["option_3", "option_2", "option_5", "option_4"],
}
BLIND, POST_HOC = "from the blind test", "post hoc"


def capital(text):
    return text[0].upper() + text[1:]


def rule_table():
    """Each table's breakdowns: the name, the steps, and the joining row."""
    found = {table: [] for tables in FILES.values() for table in tables}
    for line in RULE.strip().splitlines():
        tests, title, *steps, without = line.split(" | ")
        letter, name = title.split(". ")
        name = name.split(" (")[0]

        def label(words, fifths=letter in "BH"):
            if fifths:
                many = words.endswith(("two", "three"))
                words += " fifths" if many else " fifth"
            return capital(words)

        steps = [
            [label(words) for words in step.split(" · ")]
            for step in steps
            if step != "none"
        ]
        own = joins = None
        if without.startswith('"'):
            own, joins = without.split("; ")
            own, joins = own.strip('"'), label(joins)
        tables = {
            "1, 3": [cr.FIG2 if letter == "A" else cr.FIG3],
            "2": [cr.T19, cr.T21],
            "4": [cr.T6],
        }[tests]
        for table in tables:
            found[table].append((name, steps, own, joins))
    return found


# Wages never grow here, so averages are easy.
FLAT = SSAParameters(
    nawi=dict.fromkeys(range(1951, 2100), 1.0),
    wage_base=dict.fromkeys(range(1951, 2100), 1.0),
    # The averages use none of these.
    pia_factors=(0.9, 0.32, 0.15),
    fra_months_by_birth_year=[],
    early_monthly_rates=(0.0, 0.0),
    early_first_bracket_months=36,
    pe_us_revision="invented",
)


def nobody_married(marriages, ids):
    return marriages.iloc[:0], set(ids)


# In 2005, everybody of 50 to 85 in 2030 was 25 to 60 years old.
PAY_YEAR = 2005
AGES = 55, 63, 67, 75, 85
# The fewest random halves that give a gap between them.
SPLITS = 0, 1


def projected_people(people, base, reform):
    """People of a projection, with the fifth and the age that we want.

    ``people`` has a row for each person: ``fifth`` (nothing for none),
    ``age``, ``family`` and ``weight``. ``base`` and ``reform`` have their
    benefits, one row for each draw. Others who are dead by 2030 fill up the
    fifths, for each has a fifth of the weight.
    """
    n = len(people)
    base, reform = np.atleast_2d(base), np.atleast_2d(reform)
    ids = np.arange(n) + 1000
    known = people.fifth.dropna().astype(int)
    size = known.value_counts().max()
    dead = np.repeat(
        np.arange(1, 6), [size - (known == k).sum() for k in range(1, 6)]
    )
    ranked = np.concatenate([known.to_numpy(), dead])
    owners = np.concatenate(
        [ids[people.fifth.notna()], 90000 + np.arange(len(dead))]
    )
    order = pd.Series(ranked).groupby(ranked).cumcount()
    careers = pd.DataFrame(
        dict(person_id=owners, year=PAY_YEAR, earnings=ranked * 1e4 + order)
    )
    pool = pd.DataFrame(
        dict(
            person_id=np.concatenate([ids, owners[len(known) :]]),
            birth_year=np.concatenate(
                [END - people.age, np.full(len(dead), 1950)]
            ).astype(int),
            weight=np.concatenate([people.weight, np.ones(len(dead))]),
            # Rank everybody together.
            birth_cohort=1940,
        )
    )
    draws = range(len(base))
    config = cr.profile.ColaAgeProfileConfig(
        draw_indices=draws,
        allow_membership_difference=True,
        floor_seeds=SPLITS,
    )
    component = config.components[FIRST]
    frame = pd.concat(
        [
            pd.DataFrame(
                dict(
                    draw=draw,
                    person_id=ids,
                    family_unit_id=people.family.to_numpy(),
                    birth_year=(END - people.age).to_numpy(),
                    age=people.age.to_numpy(),
                    weight=people.weight.to_numpy(float),
                    beneficiary_base=base[draw] > 0,
                    beneficiary_reform=reform[draw] > 0,
                    benefit_base=base[draw],
                    benefit_reform=reform[draw],
                    benefit_components=[
                        {component: dict(base=a, reform=b)}
                        for a, b in zip(base[draw], reform[draw], strict=True)
                    ],
                )
            )
            for draw in draws
        ],
        ignore_index=True,
    )
    return cr.Population(
        frame,
        pool,
        careers,
        nobody_married(EPISODES, pool.person_id),
        FLAT,
        cr.profile.tabulate_cola_age_profile(
            frame, data_provenance=cr.gb.INVENTED, config=config
        ),
        config=config,
    )


# An empty list of marriages.
EPISODES = pd.DataFrame(
    columns=[
        "person_id",
        "marriage_order",
        "start_year",
        "spouse_person_id",
        "episode_end_year",
        "separation_year",
        "how_ended",
    ]
)


def in_fifths(sizes, *, without=0, families=None):
    """So many people in each fifth and without one, with five equal ages."""
    count = [*sizes, without]
    fifth = np.repeat([1, 2, 3, 4, 5, np.nan], count)
    place = np.concatenate([np.arange(n) for n in count])
    family = np.arange(len(fifth))
    if families:
        last = len(fifth) - without
        family[last:] = last + np.arange(without) % families
    return pd.DataFrame(
        dict(
            fifth=fifth,
            age=np.array(AGES)[place % 5],
            family=family,
            weight=1.0,
        )
    )


def projection_file(test, register, people, base=None, reform=None):
    if base is None:
        base = np.full(len(people), 1000.0)
    if reform is None:
        reform = np.asarray(base) * 0.99
    pop = projected_people(people, base, reform)
    results = cr.tabulate(pop, cr.SETTINGS[test], register)
    return results, finished(results, register)


BIRTH = 1940


def cut_people(n, **fields):
    """People of test 2. ``fields`` replaces what everybody has here.

    By default, half are women, and marital status, race and schooling have
    equal groups. ``worked`` counts the years with pay, on a record of 21
    years. Nothing for it, as by default, is a record of one year, and so too
    short. ``pay`` is the average over the record. Nothing for it is no
    record at all.
    """
    i = np.arange(n)
    people = pd.DataFrame(
        dict(
            sex=np.where(i % 2, "male", "female"),
            marital=np.array(MARITAL)[i // 2 % 4],
            race=np.array(RACES)[i // 2 % 4],
            school=np.array([10.0, 13.0, 16.0])[i // 2 % 3],
            worked=np.nan,
            pay=i // 2 + 100.0,
            before=i % 5 == 0,
            after=i % 5 < 2,
            family=i,
            weight=1.0,
        )
    ).assign(**fields)
    frame = pd.DataFrame(
        dict(
            observation_id=[f"{j}:x" for j in i],
            person_id=i,
            family_unit_id=people.family,
            weight=people.weight.astype(float),
            sex=people.sex,
            marital_status=people.marital,
            marital_status_4=people.marital,
            race_ethnicity_report4=people.race,
            education_years=people.school,
            birth_year=BIRTH,
            income_year=BIRTH + 67,
            last_year=BIRTH + 67,
            stratum=i % 3,
            cluster=i % 6,
            poor_baseline=people.before.astype(bool),
            poor_reform=people.after.astype(bool),
        )
    )
    first = BIRTH + FIRST_AGE
    seen = np.where(people.worked.isna(), 1, 21)
    records = [
        (person, first + age, pay * years / worked if age < worked else 0.0)
        for person, pay, worked, years in zip(
            i, people.pay, people.worked.fillna(1), seen, strict=True
        )
        if not np.isnan(pay)
        for age in range(years)
    ]
    design = frame[["stratum", "cluster"]].drop_duplicates()
    return cr.Population(
        frame,
        frame,
        pd.DataFrame(records, columns=["person_id", "year", "earnings"]),
        nobody_married(EPISODES, i),
        FLAT,
        ut.tabulate_uniform_cut(
            frame,
            data_provenance=cr.gb.INVENTED,
            config=ut.TabulationConfig(floor_seeds=SPLITS),
            design=design,
        ),
        design=design,
    )


RACES = "White, non-hispanic", "Black, non-hispanic", "Hispanic", "Other"
MARITAL = "married", "widowed", "divorced", "never_married"


def cut_file(register, n, **fields):
    pop = cut_people(n, **fields)
    results = cr.tabulate(pop, cr.SETTINGS["uniform_cut"], register)
    return results, finished(results, register)


def table_6(men, women, unknown=0, receiving=(0.2, 0.3), numbers=None):
    """The finished test's Table 6, with these people and percents."""
    people = dict(men=men, women=women, all=men + women + unknown)
    cells = []
    for option in (2, 3, 4, 5):
        total = 0
        for place, (row, n) in enumerate(people.items()):
            share, error, gap = (numbers or {}).get(
                (option, row), (10.0 * option + place + 0.04, 1.114, 2.226)
            )
            if row != "all":
                get = receiving[place]
                get = get[option] if isinstance(get, dict) else get
                get = get if isinstance(get, int) else round(get * n)
                total += get
            cells.append(
                dict(
                    option=option,
                    row=row,
                    defined=True,
                    unweighted_n=n,
                    # Nobody of unknown sex receives it.
                    unweighted_receiving=total if row == "all" else get,
                    weighted_n=float(n),
                    share_percent=share,
                    design_se=None if error is None else dict(se=error),
                    floor=dict(mean=gap),
                )
            )
    counts = {
        k: dict(unweighted=n, weighted=float(n)) for k, n in people.items()
    }
    return {
        "rows": {
            "MS0": {"tabulation": dict(cells=cells, n_column=counts)},
        }
    }


def minimum_file(register, *args, **fields):
    results = cr.minimum_results(
        table_6(*args, **fields), cr.SETTINGS["minimum_benefit"]
    )
    return results, finished(results, register)


def entry(document, table, name):
    return cr._single(document["tables"][table]["groups"], group=name)


def lines(document, table, name):
    """Label, people and percents of each row, or the sentence instead."""
    item = entry(document, table, name)
    if "not_printed" in item:
        assert item == dict(group=name, not_printed=NOT_PRINTED)
        return NOT_PRINTED
    return [
        (
            row["label"],
            row["people"],
            *(v["percent"] for v in row["results"].values()),
        )
        for row in item["rows"]
    ]


def labels(document, table, name):
    found = lines(document, table, name)
    return found if found == NOT_PRINTED else [row[0] for row in found]


FIVE = [
    f"{w} fifth" for w in ("Lowest", "Second", "Middle", "Fourth", "Highest")
]
MIDDLE_JOINED = [*FIVE[:2], "Middle fifth, or no fifth", *FIVE[3:]]
THREE = [
    "Lowest two fifths",
    "Middle fifth, or no fifth",
    "Highest two fifths",
]
TWO = ["Lowest two fifths", "Highest three fifths, or no fifth"]


def test_first_step_that_is_enough_for_fifths(register):
    people = in_fifths((120, 90, 130, 110, 140))
    results, document = projection_file("cola", register, people)
    assert [
        row[:2] for row in lines(document, cr.FIG3, "Shared earnings")
    ] == [
        ("Lowest two fifths", 200),
        ("Middle fifth, or no fifth", 150),
        ("Highest two fifths", 250),
    ]
    # In a second draw, only 99 people of the middle fifth are paid.
    base = np.full((HALVES, len(people)), 1000.0)
    base[1, np.flatnonzero(people.fifth == 3)[99:]] = 0
    results, document = projection_file("cola", register, people, base)
    assert [
        row[:2] for row in lines(document, cr.FIG3, "Shared earnings")
    ] == [
        ("Lowest two fifths", 200),
        # 99 + 110 + 140 people.
        ("Highest three fifths, or no fifth", 350),
    ]


def test_people_without_a_fifth_get_a_row_or_join(register):
    for families, expected in (
        (50, [*((label, 300) for label in FIVE), ("No fifth", 100)]),
        (
            49,
            [
                (label, 400 if "Middle" in label else 300)
                for label in MIDDLE_JOINED
            ],
        ),
    ):
        people = in_fifths([300] * 5, without=100, families=families)
        _, document = projection_file("fra68", register, people)
        shown = lines(document, cr.FIG3, "Shared earnings")
        assert [row[:2] for row in shown] == expected


def by_race(before, after, sizes=(300, 110, 40, 33)):
    """483 people by race, of whom so many are poor before and after.

    A fifth size, if there's one, is for people without an answer.
    """
    order = np.concatenate([np.arange(n) for n in sizes])
    races = np.array([*RACES, None], dtype=object)[: len(sizes)]
    return dict(
        n=sum(sizes),
        race=np.repeat(races, sizes),
        before=order < np.repeat(before, sizes),
        after=order < np.repeat(after, sizes),
    )


def test_both_poverty_tables_or_table_19_alone(register):
    race = "Race and ethnicity"
    _, document = cut_file(register, **by_race((30, 12, 5, 2), (45, 19, 8, 3)))
    merged = "Black, Hispanic or other, or no answer"
    assert lines(document, cr.T19, race) == [
        ("White", 300, 10.0),
        (merged, 200, 10.4),
    ]
    assert lines(document, cr.T21, race) == [
        ("White", 300, 15.0),
        (merged, 200, 16.4),
    ]
    # Now the cut makes 3 + 3 + 1 people of the second row poor.
    _, document = cut_file(register, **by_race((30, 12, 5, 2), (45, 15, 8, 3)))
    assert lines(document, cr.T19, race) == [
        ("White", 300, 10.0),
        (merged, 200, 10.4),
    ]
    assert lines(document, cr.T21, race) == NOT_PRINTED


def half_up(count):
    """The nearest 50, and a tie goes up."""
    return int(np.floor(count / 50 + 0.5)) * 50


def cola_people():
    """Two draws. Ages of 50 to 61 are few, and so are those without a fifth."""
    people = in_fifths((220, 230, 240, 250, 260), without=60)
    young = np.flatnonzero(people.age == 55)
    people.loc[young[80:], "age"] = 63
    base = np.full((HALVES, len(people)), 1000.0)
    # In the second draw, every eleventh person isn't paid.
    base[1, ::11] = 0
    # The loss is 1 percent in the lowest fifth and 5 in the highest.
    lost = people.fifth.fillna(6).to_numpy() / PERCENT
    return people, base, base * (1 - lost)


def fra68_people():
    """300 people without a fifth, who have three quarters of the weight."""
    people = in_fifths((200, 210, 220, 230, 240), without=300)
    people.loc[people.fifth.isna(), "weight"] = 11.0
    base = np.full(len(people), 1000.0)
    reform = base * 0.9
    # 30 people get a benefit only with the change, 40 others only without.
    base[:30], reform[30:70] = 0, 0
    return people, base, reform


def cut_fields(n=840):
    """Somebody lacks each kind of answer, and 5 people move by schooling."""
    i = np.arange(n)
    before, after = i % 5 == 0, i % 5 < 2
    new = np.cumsum(after & ~before) * (after & ~before)
    school = np.array([10.0, 13.0, 16.0])[i // 2 % 3]
    school[new > 0] = 13.0
    school[(0 < new) & (new <= 5)] = 10.0
    school[(5 < new) & (new <= 10)] = 16.0
    school[i % 40 == 6] = np.nan
    race = np.array(RACES)[i // 2 % 4].astype(object)
    race[-200:] = None
    marital = np.array(MARITAL)[i // 2 % 4].astype(object)
    marital[i % 40 == 9] = "unclassified"
    worked = np.array([5.0, 12.0, 16.0, 21.0])[i // 2 % 4]
    worked[i % 40 == 12] = np.nan
    pay = i // 2 + 100.0
    pay[i % 60 == 13] = np.nan
    worked[i % 60 == 13] = np.nan
    return dict(
        n=n,
        before=before,
        after=after,
        school=school,
        race=race,
        marital=marital,
        worked=worked,
        pay=pay,
    )


FOUR = {}


def four_files(register):
    """One finished file for each test. A failure comes back in every call."""
    if not FOUR:
        made = {}
        for test, people in (("cola", cola_people), ("fra68", fra68_people)):
            made[test] = projection_file(test, register, *people())
        made["uniform_cut"] = cut_file(register, **cut_fields())
        made["minimum_benefit"] = minimum_file(register, 750, 950)
        FOUR.update(made)
    return FOUR


def features():
    """What each breakdown of each table sorts by, for every person."""
    cola, fra68 = cola_people()[FIRST], fra68_people()[FIRST]
    fields = cut_fields()
    n = fields.pop("n")
    cut = pd.DataFrame(fields)
    # Every fifth of the people below somebody's average adds one.
    below = (cut.pay.rank(method="min") - 1) / cut.pay.notna().sum()
    tables = {}
    for test, people in (("cola", cola), ("fra68", fra68)):
        tables[test, cr.FIG2] = {"Age in 2030": people.age}
        tables[test, cr.FIG3] = {"Shared earnings": people.fifth}
    boomers = {
        "Sex": pd.Series(np.arange(n) % 2),
        "Marital status": cut.marital,
        "Race and ethnicity": cut.race,
        "Years of schooling": cut.school,
        "Years in the labor force": cut.worked,
        "Own earnings": 1 + np.floor(5 * below),
    }
    tables["uniform_cut", cr.T19] = tables["uniform_cut", cr.T21] = boomers
    return tables


def who(test):
    """The numbers of everybody whom the test's main row counts, by draw."""
    if test == "uniform_cut":
        return [np.arange(cut_fields()["n"])]
    people, base, reform = (cola_people if test == "cola" else fra68_people)()
    paid = (np.atleast_2d(base) > 0) | (np.atleast_2d(reform) > 0)
    return [np.flatnonzero(draw) + 1000 for draw in paid]


def places(results, block):
    """Each printed person's number and row, one series for each draw."""
    frame = results.sample.frame
    draws = frame.draw if "draw" in frame else pd.Series(FIRST, frame.index)
    found = []
    for number in draws.unique():
        rows = [
            pd.Series(c.row.label, frame.person_id[c.mask & (draws == number)])
            for c in block.cells
        ]
        found.append(pd.concat(rows))
    return found


def printed_blocks(files):
    """Every table of the four files that has rows, with its block."""
    for test, (results, _) in files.items():
        for block in results.blocks:
            if block.cells:
                yield test, results, block


def test_rule_01_tables(register):
    rule = rule_table()
    assert list(cr.BREAKDOWNS) == list(rule)
    for table, breakdowns in rule.items():
        ours = cr.BREAKDOWNS[table]
        assert [b.name for b in ours] == [name for name, *_ in breakdowns]
        for breakdown, (_, steps, own, joins) in zip(
            ours, breakdowns, strict=True
        ):
            for apart in (False, True)[: 2 if own else 1]:
                expected = []
                for step in steps:
                    if apart:
                        expected.append([*step, capital(own)])
                        continue
                    # The people without a group join the last label that can
                    # hold their row: its own, or a merged one.
                    first = steps[FIRST]
                    left, rows = first.index(joins) if own else None, []
                    for label, width in zip(
                        step, widths(first, step), strict=True
                    ):
                        inside = left is not None and 0 <= left < width
                        rows.append(f"{label}, or {own}" if inside else label)
                        left = None if left is None else left - width
                    expected.append(rows)
                assert [
                    [row.label for row in rows]
                    for rows in breakdown.rows(apart)
                ] == expected
    for test, (_, document) in four_files(register).items():
        assert list(document["tables"]) == list(FILES[test])
        for table in FILES[test]:
            shown = document["tables"][table]["groups"]
            assert [b["group"] for b in shown] == [r[0] for r in rule[table]]


def test_rule_01_ages_in_the_third_step(register):
    # Too few are 62 to 64, 70 to 79, or 80 and older.
    people = in_fifths((102,) * 5)
    people["age"] = np.repeat(AGES, (150, 90, 150, 60, 60))
    _, document = projection_file("cola", register, people)
    shown = lines(document, cr.FIG2, "Age in 2030")
    # The first row holds 150 + 90 people, and the second 150 + 60 + 60.
    assert [row[:2] for row in shown] == [("50–64", 250), ("65+", 250)]


def test_rule_01_race_in_the_second_step(register):
    # Too few are Hispanic, too few are in the row for others, and too few
    # gave no answer. Together they have a row.
    sizes = 200, 200, 50, 60, 90
    some = by_race((40, 60, 10, 10, 20), (60, 80, 20, 20, 30), sizes)
    _, document = cut_file(register, **some)
    assert lines(document, cr.T19, "Race and ethnicity") == [
        ("White", 200, 20.0),
        ("Black", 200, 30.0),
        # 50 + 60 + 90 people.
        ("Hispanic or other, or no answer", 200, 20.0),
    ]


def test_rule_01_marital_status_in_the_second_step(register):
    # Too few are divorced. They join those who never married.
    sizes = 200, 200, 50, 110
    some = by_race((40, 60, 10, 22), (60, 80, 20, 44), sizes)
    del some["race"]
    marital = np.repeat(MARITAL, sizes)
    _, document = cut_file(register, marital=marital, **some)
    assert lines(document, cr.T19, "Marital status") == [
        ("Married", 200, 20.0),
        ("Widowed", 200, 30.0),
        # 50 + 110 people, of whom 32 are poor.
        ("Divorced or never married, or not known", 150, 20.0),
    ]


def widths(first, step):
    """How many of the first step's rows each label of a step holds."""
    sizes = {
        (5, 5): [1] * 5,
        (5, 4): [2, 1, 1, 1],
        (5, 3): [2, 1, 2],
        (5, 2): [2, 3],
        (4, 4): [1] * 4,
        (3, 3): [1] * 3,
        (2, 2): [1] * 2,
        (2, 1): [2],
    }
    if (len(first), len(step)) in sizes:
        return sizes[len(first), len(step)]
    return {
        ("Married", "Widowed", "Divorced or never married"): [1, 1, 2],
        ("Married", "Not married"): [1, 3],
        ("White", "Black", "Hispanic or other"): [1, 1, 2],
        ("White", "Black, Hispanic or other"): [1, 3],
        ("0–11", "12+"): [1, 2],
        ("0–15", "16+"): [2, 1],
        ("Under 30", "30–34", "35+"): [2, 1, 1],
        ("Under 30", "30+"): [2, 2],
    }[tuple(step)]


# For each row of the first step, values at its two edges. Last come people
# without a group. Years of pay are on a record of 21 years, so 10 and 11 of
# them make 19.5 and 21.5 of the 41 years, 15 and 16 make 29.3 and 31.2, and
# 17 and 18 make 33.2 and 35.1.
EDGES = {
    "Age in 2030": [(50, 61), (62, 64), (65, 69), (70, 79), (80, 85)],
    "Marital status": [(name,) for name in (*MARITAL, "unclassified")],
    "Race and ethnicity": [(name,) for name in (*RACES, None)],
    "Years of schooling": [(0, 11), (12, 15), (16, 17), (np.nan,)],
    "Years in the labor force": [
        (5, 10),
        (11, 15),
        (16, 17),
        (18, 21),
        (np.nan,),
    ],
}
# How many people are in each of these groups, and which of them each printed
# row holds, by their places in that list.
MEMBERS = [
    (
        "Age in 2030",
        (150, 150, 150, 150, 150),
        {"50–61": [0], "62–64": [1], "65–69": [2], "70–79": [3], "80+": [4]},
    ),
    (
        "Age in 2030",
        (60, 60, 150, 150, 150),
        {"50–64": [0, 1], "65–69": [2], "70–79": [3], "80+": [4]},
    ),
    (
        "Age in 2030",
        (150, 60, 150, 60, 150),
        {"50–64": [0, 1], "65+": [2, 3, 4]},
    ),
    (
        "Shared earnings",
        (110, 110, 110, 110, 110, 10),
        {
            "Lowest fifth": [0],
            "Second fifth": [1],
            "Middle fifth, or no fifth": [2, 5],
            "Fourth fifth": [3],
            "Highest fifth": [4],
        },
    ),
    (
        "Shared earnings",
        (60, 70, 110, 90, 70, 120),
        {
            "Lowest two fifths": [0, 1],
            "Middle fifth": [2],
            "Highest two fifths": [3, 4],
            "No fifth": [5],
        },
    ),
    (
        "Shared earnings",
        (120, 110, 60, 110, 120, 10),
        {
            "Lowest two fifths": [0, 1],
            "Highest three fifths, or no fifth": [2, 3, 4, 5],
        },
    ),
    ("Sex", (150, 150), {"Women": [0], "Men": [1]}),
    (
        "Marital status",
        (150, 150, 150, 150, 10),
        {
            "Married": [0],
            "Widowed": [1],
            "Divorced": [2],
            "Never married, or not known": [3, 4],
        },
    ),
    (
        "Marital status",
        (150, 150, 60, 150, 10),
        {
            "Married": [0],
            "Widowed": [1],
            "Divorced or never married, or not known": [2, 3, 4],
        },
    ),
    (
        "Marital status",
        (150, 60, 150, 150, 120),
        {"Married": [0], "Not married": [1, 2, 3], "Not known": [4]},
    ),
    (
        "Race and ethnicity",
        (150, 150, 150, 150, 10),
        {
            "White": [0],
            "Black": [1],
            "Hispanic": [2],
            "Other, or no answer": [3, 4],
        },
    ),
    (
        "Race and ethnicity",
        (150, 150, 60, 150, 10),
        {
            "White": [0],
            "Black": [1],
            "Hispanic or other, or no answer": [2, 3, 4],
        },
    ),
    (
        "Race and ethnicity",
        (150, 60, 150, 150, 10),
        {"White": [0], "Black, Hispanic or other, or no answer": [1, 2, 3, 4]},
    ),
    (
        "Years of schooling",
        (150, 150, 150, 10),
        {"0–11": [0], "12–15, or no answer": [1, 3], "16+": [2]},
    ),
    (
        "Years of schooling",
        (150, 150, 60, 10),
        {"0–11": [0], "12+, or no answer": [1, 2, 3]},
    ),
    (
        "Years of schooling",
        (60, 150, 150, 10),
        {"0–15, or no answer": [0, 1, 3], "16+": [2]},
    ),
    (
        "Years in the labor force",
        (150, 150, 150, 150, 10),
        {
            "Under 20": [0],
            "20–29, or record too short": [1, 4],
            "30–34": [2],
            "35+": [3],
        },
    ),
    (
        "Years in the labor force",
        (60, 150, 150, 150, 10),
        {
            "Under 30, or record too short": [0, 1, 4],
            "30–34": [2],
            "35+": [3],
        },
    ),
    (
        "Years in the labor force",
        (120, 120, 60, 120, 10),
        {"Under 30, or record too short": [0, 1, 4], "30+": [2, 3]},
    ),
    # Test 2 cuts by weight, so equal weights make equal fifths.
    (
        "Own earnings",
        (110, 110, 110, 110, 110, 10),
        {
            "Lowest fifth": [0],
            "Second fifth": [1],
            "Middle fifth, or no fifth": [2, 5],
            "Fourth fifth": [3],
            "Highest fifth": [4],
        },
    ),
    (
        "Own earnings",
        (80, 80, 80, 80, 80, 30),
        {
            "Lowest two fifths": [0, 1],
            "Middle fifth, or no fifth": [2, 5],
            "Highest two fifths": [3, 4],
        },
    ),
    (
        "Own earnings",
        (60, 60, 60, 60, 60, 120),
        {
            "Lowest two fifths": [0, 1],
            "Highest three fifths": [2, 3, 4],
            "No fifth": [5],
        },
    ),
]


@pytest.mark.parametrize("name, sizes, expected", MEMBERS)
def test_rule_01_members_of_every_row(register, name, sizes, expected):
    part = np.repeat(np.arange(len(sizes)), sizes)
    n, nobody = len(part), np.zeros(len(part), bool)
    values = [
        EDGES[name][i][j % len(EDGES[name][i])] if name in EDGES else i
        for i, j in zip(part, np.arange(n), strict=True)
    ]
    if name in ("Age in 2030", "Shared earnings"):
        if name in EDGES:
            people = in_fifths((n, 0, 0, 0, 0)).assign(age=values)
        else:
            people = in_fifths(sizes[:5], without=sizes[5])
        results, _ = projection_file("cola", register, people)
    else:
        # Nobody is poor, so only the number of people decides.
        fields = dict(before=nobody, after=nobody)
        if name == "Own earnings":
            fields["pay"] = np.where(part < 5, np.arange(n) + 100.0, np.nan)
        elif name == "Sex":
            fields["sex"] = np.array(["female", "male"])[part]
        else:
            field = {
                "Marital status": "marital",
                "Race and ethnicity": "race",
                "Years of schooling": "school",
                "Years in the labor force": "worked",
            }[name]
            fields[field] = pd.Series(
                values, dtype=object if field in ("marital", "race") else float
            )
        results, _ = cut_file(register, n, **fields)
    where = {i: label for label, parts in expected.items() for i in parts}
    blocks = [b for b in results.blocks if b.breakdown.name == name]
    assert blocks
    for block in blocks:
        assert [c.row.label for c in block.cells] == list(expected)
        (shown,) = places(results, block)
        assert shown.sort_index().tolist() == [where[i] for i in part]


def test_rule_02_columns(register):
    files = four_files(register)
    for test, (_, document) in files.items():
        spread = "draw_sd" if test in cr.PROJECTIONS else "design_se"
        for table in FILES[test]:
            rows = [
                row
                for item in document["tables"][table]["groups"]
                for row in item.get("rows", [])
            ]
            assert rows
            for row in rows:
                assert list(row) == ["label", "people", "source", "results"]
                assert list(row["results"]) == COLUMNS[table]
                for numbers in row["results"].values():
                    assert list(numbers) == [
                        "percent",
                        spread,
                        "half_sample_gap",
                    ]
    # The lowest fifth of the smaller COLA loses 1 percent, or 10 of 1,000.
    lowest = lines(files["cola"][1], cr.FIG3, "Shared earnings")[FIRST]
    assert lowest == ("Lowest fifth", 200, -1.0, -1.0)
    # Of 300 women, 60 are poor before the cut and 90 after it. Of 300 men,
    # 30 and 150.
    place = np.arange(600) // 2
    man = np.arange(600) % 2 == 1
    _, document = cut_file(
        register,
        600,
        before=place < np.where(man, 30, 60),
        after=place < np.where(man, 150, 90),
    )
    assert lines(document, cr.T19, "Sex") == [
        ("Women", 300, 20.0),
        ("Men", 300, 10.0),
    ]
    assert lines(document, cr.T21, "Sex") == [
        ("Women", 300, 30.0),
        ("Men", 300, 50.0),
    ]
    # Table 6 has options 3, 2, 5 and 4, with percents of their own.
    assert lines(files["minimum_benefit"][1], cr.T6, "Sex") == [
        ("Men", 750, 30.0, 20.0, 50.0, 40.0),
        ("Women", 950, 31.0, 21.0, 51.0, 41.0),
    ]


def test_rule_03_everybody_once(register):
    files = four_files(register)
    for test, results, block in printed_blocks(files):
        if test == "minimum_benefit":
            assert [c.counts[FIRST].people for c in block.cells] == [750, 950]
            continue
        for shown, everybody in zip(
            places(results, block), who(test), strict=True
        ):
            assert sorted(shown.index) == sorted(everybody)
    for _, document in files.values():
        for table in document["tables"].values():
            for item in table["groups"]:
                names = [row["label"] for row in item.get("rows", [])]
                assert not {"Total", "All", "Everybody"} & {*names}
                assert len(set(names)) == len(names) != 1
    # The file says no more about people than each row's number.
    text = json.dumps(files["uniform_cut"][1])
    assert "weight_total" not in text and '"weight' not in text
    assert text.count('"people"') == 1 + sum(
        len(b.cells) for b in files["uniform_cut"][0].blocks
    )

    # Somebody in two rows, or in none, stops the program.
    results, document = files["fra68"]
    for place, change in ((0, True), (1, False)):
        wrong = copy.deepcopy(results)
        cells = wrong.blocks[-1].cells
        person = np.flatnonzero(cells[1].mask)[FIRST]
        cells[place].mask[person] = change
        with pytest.raises(common.GroupBreakdownRefusal, match="two|other"):
            cr.recount(document, wrong)


def fifths_of(register, *args, test="cola", **fields):
    """The labels by shared earnings, for so many people in each fifth."""
    paid = {k: fields.pop(k) for k in ("base", "reform") if k in fields}
    people = in_fifths(*args, **fields)
    _, document = projection_file(test, register, people, **paid)
    return labels(document, cr.FIG3, "Shared earnings")


def test_rule_04_enough_people(register):
    def fifths(*args, **fields):
        return fifths_of(register, *args, **fields)

    # 100 people are enough, and 99 aren't.
    assert fifths((100, 100, 100, 100, 100)) == MIDDLE_JOINED
    assert fifths((100, 100, 100, 100, 99)) == THREE
    # The smallest draw decides, though the average of 99 and 151 is 125.
    sizes = (150, 150, 150, 150, 151)
    base = np.full((HALVES, sum(sizes)), 1000.0)
    base[1, -52:] = 0
    assert fifths(sizes, base=base) == THREE
    # 120 people are paid without the change and 120 with it, but only 99
    # of them in both cases.
    base = np.full(sum((141, 150, 150, 150, 150)), 1000.0)
    reform = base * 0.9
    base[:21], reform[21:42] = 0, 0
    paid = dict(base=base, reform=reform, test="fra68")
    assert fifths((141, 150, 150, 150, 150), **paid) == THREE
    # The highest fifth is empty.
    assert fifths((150, 150, 150, 150, 0)) == THREE

    # 50 families are enough, and 49 aren't.
    def families(number):
        family = np.arange(600)
        women = family % 2 == 0
        family[women] = 1000 + 2 * (np.arange(300) % number)
        _, document = cut_file(register, 600, family=family)
        return labels(document, cr.T19, "Sex")

    assert families(50) == ["Women", "Men"]
    assert families(49) == NOT_PRINTED
    # Test 4 counts no families, so there only people count.
    for men, expected in ((100, ["Men", "Women"]), (99, ["All"])):
        _, document = minimum_file(register, men, 500, receiving=(20, 100))
        assert labels(document, cr.T6, "Sex") == expected


def by_sex(register, *women):
    """Which tables print women and men, if so many women are poor."""
    before, after, left = (*women, 0)[:3]
    place = np.arange(600) // 2
    woman = np.arange(600) % 2 == 0
    _, document = cut_file(
        register,
        600,
        # Among men, 100 are poor in both tables. ``left`` women are poor
        # only before the cut.
        before=np.where(woman, place < before, place < 100),
        after=np.where(woman, (left <= place) & (place < after), place < 100),
    )
    return tuple(
        lines(document, table, "Sex") != NOT_PRINTED
        for table in (cr.T19, cr.T21)
    )


@pytest.mark.parametrize(
    "women, tables",
    [
        # None or at least 10 are poor, and so many aren't.
        ((0, 0), (True, True)),
        ((9, 9), (False, False)),
        ((10, 10), (True, True)),
        ((290, 290), (True, True)),
        ((291, 291), (False, False)),
        ((300, 300), (True, True)),
        # Only after the cut, the 9 or 291 close Table 21 alone.
        ((0, 9), (True, False)),
        ((280, 291), (True, False)),
        # The cut makes so many poor.
        ((30, 39), (True, False)),
        ((30, 40), (True, True)),
        # It takes so many out of poverty, and 20 others in.
        ((40, 60, 7), (True, False)),
        ((40, 60, 10), (True, True)),
    ],
)
def test_rule_05_enough_cases(register, women, tables):
    assert by_sex(register, *women) == tables


@pytest.mark.parametrize(
    "receiving, expected",
    [
        (0, ["Men", "Women"]),
        (9, ["All"]),
        (10, ["Men", "Women"]),
        (190, ["Men", "Women"]),
        (191, ["All"]),
        (200, ["Men", "Women"]),
        # Under one option alone.
        ({2: 50, 3: 50, 4: 9, 5: 50}, ["All"]),
    ],
)
def test_rule_05_enough_cases_in_table_6(register, receiving, expected):
    _, document = minimum_file(register, 200, 500, receiving=(receiving, 100))
    assert labels(document, cr.T6, "Sex") == expected


def test_rule_06_without_a_group(register):
    # 100 people without a group are enough for a row, and 99 join another.
    # The other 540 are enough for every row of the first step.
    i = np.arange(640)
    fields = dict(
        n=640,
        marital=np.array(MARITAL)[i // 2 % 4],
        race=np.array(RACES)[i // 2 % 4].astype(object),
        school=np.array([10.0, 13.0, 16.0])[i // 2 % 3],
        worked=np.array([5.0, 12.0, 16.0, 21.0])[i // 2 % 4],
        pay=i // 2 + 100.0,
    )
    names = dict(
        marital=("Marital status", "unclassified", "not known"),
        race=("Race and ethnicity", None, "no answer"),
        school=("Years of schooling", np.nan, "no answer"),
        worked=("Years in the labor force", np.nan, "record too short"),
        pay=("Own earnings", np.nan, "no fifth"),
    )
    rule = {name: rest for name, *rest in rule_table()[cr.T19]}
    for count in (100, 99, 0):
        changed = {}
        for field, (_, code, _) in names.items():
            changed[field] = fields[field].astype(object)
            changed[field][:count] = code
            if field in ("school", "worked", "pay"):
                changed[field] = changed[field].astype(float)
        # Without any pay on record, the record is too short as well.
        _, document = cut_file(register, **(fields | changed))
        for name, _, without in names.values():
            (first, *_), own, joins = rule[name]
            assert own == without
            assert labels(document, cr.T19, name) == (
                [*first, capital(own)]
                if count == 100
                else [
                    f"{label}, or {own}" if label == joins else label
                    for label in first
                ]
            )
            assert labels(document, cr.T21, name) == labels(
                document, cr.T19, name
            )
    # Without an age or a sex, the program stops.
    people = in_fifths([150] * 5)
    people.loc[FIRST, "age"] = 49
    with pytest.raises(common.GroupBreakdownRefusal, match="no age or sex"):
        projection_file("cola", register, people)
    # One person of unknown sex in the finished test's Table 6.
    for unknown, expected in ((0, ["Men", "Women"]), (1, ["All"])):
        _, document = minimum_file(register, 750, 950, unknown)
        assert labels(document, cr.T6, "Sex") == expected
    assert lines(document, cr.T6, "Sex") == [
        ("All", 1700, 32.0, 22.0, 52.0, 42.0)
    ]


def test_rule_07_merging(register):
    def fifths(*args, **fields):
        return fifths_of(register, *args, **fields)

    # Every step is enough here, and the first one is taken.
    assert fifths((200, 200, 200, 200, 200)) == MIDDLE_JOINED
    # Only the second fifth is small. Its neighbors merge too.
    assert fifths((200, 50, 200, 200, 200)) == THREE
    # The middle is small, so the second step isn't enough either.
    assert fifths((200, 200, 50, 200, 200)) == TWO
    # The highest fifth is small, and yet so are the highest two.
    assert fifths((200, 200, 200, 40, 40)) == TWO
    # People without a fifth keep their row in every step.
    assert fifths((200, 50, 200, 200, 200), without=100) == [
        "Lowest two fifths",
        "Middle fifth",
        "Highest two fifths",
        "No fifth",
    ]
    # A merged row's numbers come from its people. The lowest fifth has 120
    # who lose 1 percent of 1,000. The second has 90 who lose 3 percent of
    # 4,000. So benefits fall by 12,000 of 480,000, or 2.5 percent, and the
    # average change is (120 x 1 + 90 x 3) / 210, or 1.86 percent.
    people = in_fifths((120, 90, 130, 110, 140))
    second = (people.fifth == 2).to_numpy()
    base = np.where(second, 4000.0, 1000.0)
    reform = base * np.where(second, 0.97, 0.99)
    results, document = projection_file("cola", register, people, base, reform)
    lowest = lines(document, cr.FIG3, "Shared earnings")[FIRST]
    assert lowest == ("Lowest two fifths", 200, -2.5, -1.9)
    cell = results.blocks[-1].cells[FIRST]
    assert [e.value for e in cell.estimates] == pytest.approx(
        [-2.5, -390 / 210]
    )


def test_rule_07_no_second_way_to_merge(register):
    # The 100 people without a fifth have a row of their own. The lowest two
    # fifths have 150 people, but the highest three only 90. So no step is
    # enough, though the 100 would fill up the highest three.
    sizes = 75, 75, 30, 30, 30
    assert fifths_of(register, sizes, without=100) == NOT_PRINTED
    # With 10 people more in the highest fifth, the last step is enough.
    assert fifths_of(register, (*sizes[:4], 40), without=100) == [
        "Lowest two fifths",
        "Highest three fifths",
        "No fifth",
    ]


RACE_LABELS = "White", "Black", "Hispanic", "Other"


def test_rule_08_no_step(register):
    race = "Race and ethnicity"
    # The second row of the last step has 99 people.
    sizes = 384, 40, 30, 29
    few = by_race((40, 14, 14, 14), (60, 24, 24, 24), sizes)
    _, document = cut_file(register, **few)
    for table in (cr.T19, cr.T21):
        assert entry(document, table, race) == dict(
            group=race, not_printed=NOT_PRINTED
        )
    # The cut makes 1 Black person poor, 5 Hispanic and 3 others: too few in
    # every step, for they're 9 together. Table 19 alone starts again with
    # the first step, and that's enough: each race has 100 people.
    sizes = 200, 100, 100, 100
    _, document = cut_file(
        register, **by_race((40, 40, 40, 40), (60, 41, 45, 43), sizes)
    )
    assert lines(document, cr.T19, race) == [
        ("White", 200, 20.0),
        ("Black", 100, 40.0),
        ("Hispanic", 100, 40.0),
        ("Other, or no answer", 100, 40.0),
    ]
    assert entry(document, cr.T21, race) == dict(
        group=race, not_printed=NOT_PRINTED
    )
    # Table 19 alone also decides again on the people without an answer.
    # With 5 whom the cut makes poor, they'd have joined another row.
    _, document = cut_file(
        register,
        **by_race((40,) * 5, (60, 41, 40, 43, 45), (200, 100, 100, 100, 100)),
    )
    assert labels(document, cr.T19, race) == [*RACE_LABELS, "No answer"]
    assert lines(document, cr.T21, race) == NOT_PRINTED
    # 9 poor people before the cut close both tables, in every step.
    few = by_race((9, 40, 40, 40), (60, 60, 60, 60), sizes)
    _, document = cut_file(register, **few)
    assert lines(document, cr.T19, race) == NOT_PRINTED
    assert lines(document, cr.T21, race) == NOT_PRINTED
    # A projection has no second try.
    assert fifths_of(register, (40, 40, 200, 200, 200)) == NOT_PRINTED
    # Nor has Table 6.
    _, document = minimum_file(register, 40, 50)
    assert lines(document, cr.T6, "Sex") == NOT_PRINTED


def test_rule_09_rounding(register):
    # People go to the nearest 50, and a tie goes up.
    sizes = 100, 124, 125, 174, 175
    people = in_fifths(sizes)
    base = np.full(len(people), 1000.0)
    # The lowest fifth loses 0.04 percent. That's zero, without a minus sign.
    lost = np.array([0.0004, 0.0032, 0.0144, 0.0247, 0.05])
    reform = base * (1 - lost[people.fifth.astype(int) - 1])
    results, document = projection_file("cola", register, people, base, reform)
    rows = entry(document, cr.FIG3, "Shared earnings")["rows"]
    assert [row["people"] for row in rows] == [100, 100, 150, 150, 200]
    means = [row["results"]["ratio_of_scenario_means"] for row in rows]
    assert repr(means[FIRST]["percent"]) == "0.0"
    assert [m["percent"] for m in means[1:]] == [-0.3, -1.4, -2.5, -5.0]
    # Each number is rounded once. With one more decimal first, these would
    # be 2.4, 0.23 and 3.02.
    once = {(3, "men"): (2.3459, 0.22459, 3.0146)}
    for value, places_, twice in zip(
        once[3, "men"], (1, 2, 2), (2.4, 0.23, 3.02), strict=True
    ):
        assert round(round(value, places_ + 1), places_) == twice
    _, document = minimum_file(register, 725, 1025, numbers=once)
    men, women = entry(document, cr.T6, "Sex")["rows"]
    assert (men["people"], women["people"]) == (750, 1050)
    assert men["results"]["option_3"] == dict(
        percent=2.3, design_se=0.22, half_sample_gap=3.01
    )


def test_rule_10_not_printed(register):
    # Nobody among the men has a weight, so no percent can be worked out.
    man = np.arange(600) % 2 == 1
    weight = np.where(man, 0.0, 1.0)
    results, document = cut_file(register, 600, weight=weight)
    for table in (cr.T19, cr.T21):
        groups = document["tables"][table]["groups"]
        assert [g["group"] for g in groups] == [
            name for name, *_ in rule_table()[table]
        ]
        assert groups[FIRST] == dict(group="Sex", not_printed=NOT_PRINTED)
        assert "rows" in groups[1]
    # One draw has no standard deviation. The percents stay.
    people = in_fifths([150] * 5)
    _, document = projection_file("cola", register, people)
    for table, name in (
        (cr.FIG2, "Age in 2030"),
        (cr.FIG3, "Shared earnings"),
    ):
        for row in entry(document, table, name)["rows"]:
            for numbers in row["results"].values():
                assert numbers["percent"] == -1.0
                assert numbers["draw_sd"] == "not available"
                assert numbers["half_sample_gap"] == 0.0
    # Table 6: a missing error, and then a missing percent.
    numbers = {(5, "women"): (12.3, None, None)}
    _, document = minimum_file(register, 750, 950, numbers=numbers)
    women = entry(document, cr.T6, "Sex")["rows"][1]["results"]
    assert women["option_5"] == dict(
        percent=12.3,
        design_se="not available",
        half_sample_gap="not available",
    )
    numbers = {(5, "women"): (None, 1.0, 1.0)}
    _, document = minimum_file(register, 750, 950, numbers=numbers)
    assert entry(document, cr.T6, "Sex") == dict(
        group="Sex", not_printed=NOT_PRINTED
    )


@pytest.mark.parametrize("sex", ["men", "women"])
@pytest.mark.parametrize(
    "people, reason, expected",
    [
        # Enough people for a row, but nobody has a weight.
        (200, "zero total weight", NOT_PRINTED),
        # Too few for a row. They merge, and everybody has a percent.
        (99, "zero total weight", ["All"]),
        (0, "empty cell", ["All"]),
    ],
)
def test_rule_10_no_percent_in_table_6(
    register, sex, people, reason, expected
):
    sizes = dict(men=300, women=300) | {sex: people}
    source = table_6(**sizes)
    tabulation = source["rows"]["MS0"]["tabulation"]
    tabulation["n_column"][sex]["weighted"] = 0.0
    # Without a percent, the finished file has no counts in the cell either.
    for cell in tabulation["cells"]:
        if cell["row"] == sex:
            option = cell["option"]
            cell.clear()
            cell.update(
                option=option,
                row=sex,
                defined=False,
                undefined_reason=reason,
                floor=dict(mean=None),
            )
    results = cr.minimum_results(source, cr.SETTINGS["minimum_benefit"])
    document = finished(results, register)
    assert labels(document, cr.T6, "Sex") == expected


def no_rows(name, *, note=False):
    """A breakdown that isn't printed, with or without its warning."""
    item = dict(group=name, not_printed=NOT_PRINTED)
    return item | dict(note=UNDER_HALF) if note else item


def test_rule_10_nobody_in_a_draw(register):
    # In the second draw, nobody gets a benefit. The 100 of 850 people who
    # lack a fifth are fewer than half in the first draw. Then they're more.
    for without, note in ((100, False), (751, True)):
        people = in_fifths([150] * 5, without=without)
        base = np.full((HALVES, len(people)), 1000.0)
        base[1] = 0
        _, document = projection_file("fra68", register, people, base)
        for table, name, says in (
            (cr.FIG2, "Age in 2030", False),
            (cr.FIG3, "Shared earnings", note),
        ):
            assert entry(document, table, name) == no_rows(name, note=says)


def test_rule_10_nobody_in_a_draw_has_a_weight(register):
    # Half of the people have no weight. In the second draw, only they get a
    # benefit. Every row has enough people, but no percent in that draw.
    people = in_fifths([300] * 5, without=300)
    place = people.groupby(people.fifth.fillna(0)).cumcount()
    people["weight"] = np.where(place < 150, 1.0, 0.0)
    base = np.full((HALVES, len(people)), 1000.0)
    base[1, place < 150] = 0
    results, document = projection_file("cola", register, people, base)
    assert all(m.sum() == 900 for m in results.sample.counted[1:])
    for table, name in (
        (cr.FIG2, "Age in 2030"),
        (cr.FIG3, "Shared earnings"),
    ):
        assert entry(document, table, name) == no_rows(name)


@pytest.mark.parametrize("who_has_a_weight", ["nobody", "no fifth"])
def test_rule_10_nobody_to_rank_has_a_weight(register, who_has_a_weight):
    # 500 people have a record of pay, but none of them has a weight.
    n = 700
    i = np.arange(n)
    lacks = i >= 500
    _, document = cut_file(
        register,
        n,
        pay=np.where(lacks, np.nan, i + 100.0),
        weight=(lacks & (who_has_a_weight == "no fifth")).astype(float),
    )
    for table in (cr.T19, cr.T21):
        for name, *_ in rule_table()[table]:
            shown = entry(document, table, name)
            if who_has_a_weight == "nobody":
                # Nor does anybody else. Then there's no share either.
                assert shown == no_rows(name)
            elif name == "Own earnings":
                assert shown == no_rows(name, note=True)
        if who_has_a_weight != "nobody":
            assert "rows" in entry(document, table, "Sex")


@pytest.mark.parametrize("test", ["cola", "uniform_cut"])
def test_missing_weight_stops(register, test):
    # A weight of zero is known. This one isn't.
    if test == "cola":
        people, base, reform = cola_people()
        pop = projected_people(people, base, reform)
    else:
        pop = cut_people(**cut_fields())
    pop.frame.loc[FIRST, "weight"] = np.nan
    with pytest.raises(ValueError, match="weight"):
        cr.tabulate(pop, cr.SETTINGS[test], register)


@pytest.mark.parametrize("has_an_average", [True, False])
def test_missing_weight_stops_if_all_others_are_zero(register, has_an_average):
    # Everybody who gets a benefit has a weight of zero. One person who died
    # before 2030 is ranked with them or has no pay on record. Nobody knows
    # that person's weight.
    people = in_fifths((120, 120, 120, 120, 119)).assign(weight=0.0)
    base = np.full(len(people), 1000.0)
    pop = projected_people(people, base, base * 0.99)
    dead = pop.pool.index[-1]
    person = pop.pool.person_id[dead]
    assert person not in set(pop.frame.person_id)
    if not has_an_average:
        careers = pop.careers[pop.careers.person_id != person]
        pop = replace(pop, careers=careers)
    pop.pool.loc[dead, "weight"] = np.nan
    with pytest.raises(ValueError, match="Missing weight"):
        cr.tabulate(pop, cr.SETTINGS["cola"], register)
    # A weight of zero is known, so the program goes on.
    pop.pool.loc[dead, "weight"] = 0.0
    results = cr.tabulate(pop, cr.SETTINGS["cola"], register)
    assert entry(
        finished(results, register), cr.FIG3, "Shared earnings"
    ) == no_rows("Shared earnings")


def test_rule_10_nobody_in_table_6_has_a_weight(register):
    source = table_6(300, 300)
    tabulation = source["rows"]["MS0"]["tabulation"]
    for row in ("men", "women", "all"):
        tabulation["n_column"][row]["weighted"] = 0.0
    for cell in tabulation["cells"]:
        kept = dict(option=cell["option"], row=cell["row"])
        cell.clear()
        cell.update(
            kept,
            defined=False,
            undefined_reason="zero total weight",
            floor=dict(mean=None),
        )
    results = cr.minimum_results(source, cr.SETTINGS["minimum_benefit"])
    document = finished(results, register)
    assert entry(document, cr.T6, "Sex") == no_rows("Sex")


def test_table_6_with_counts_that_agree(register):
    # 7 people have no known sex. Any number of them can get the minimum.
    for more in (0, 7):
        source = table_6(200, 300, 7, receiving=(20, 40))
        for cell in source["rows"]["MS0"]["tabulation"]["cells"]:
            if cell["row"] == "all":
                cell["unweighted_receiving"] += more
        results = cr.minimum_results(source, cr.SETTINGS["minimum_benefit"])
        assert labels(finished(results, register), cr.T6, "Sex") == ["All"]


@pytest.mark.parametrize("option", [2, 3, 4, 5])
@pytest.mark.parametrize(
    "row, field, wrong",
    [
        # With 99 men, the program once took them for a row that's too small.
        ("men", "unweighted_n", 99),
        ("men", "unweighted_n", 101),
        ("women", "unweighted_n", 101),
        ("all", "unweighted_n", 199),
        # People who receive the minimum: more than there are, or below zero.
        ("men", "unweighted_receiving", 101),
        ("women", "unweighted_receiving", -10),
        # 20 men and 30 women do, so 50 of all people have to.
        ("men", "unweighted_receiving", 21),
        ("women", "unweighted_receiving", 29),
        ("all", "unweighted_receiving", 49),
        ("all", "unweighted_receiving", 51),
    ],
)
def test_table_6_with_counts_that_contradict(
    register, option, row, field, wrong
):
    source = table_6(100, 100, receiving=(20, 30))
    settings = cr.SETTINGS["minimum_benefit"]
    before = finished(cr.minimum_results(source, settings), register)
    assert labels(before, cr.T6, "Sex") == ["Men", "Women"]
    cells = source["rows"]["MS0"]["tabulation"]["cells"]
    cr._single(cells, option=option, row=row)[field] = wrong
    with pytest.raises(common.GroupBreakdownRefusal, match="contradictory"):
        cr.minimum_results(source, settings)


@pytest.mark.parametrize("men, women", [(101, 30), (20, 101), (-10, 30)])
def test_table_6_with_impossible_counts_that_add_up(register, men, women):
    # Each sex has 100 people. The count for everybody is the sum, so it
    # doesn't show the mistake.
    source = table_6(100, 100, receiving=(men, women))
    cells = source["rows"]["MS0"]["tabulation"]["cells"]
    everybody = cr._single(cells, option=3, row="all")
    assert everybody["unweighted_receiving"] == men + women
    with pytest.raises(common.GroupBreakdownRefusal, match="in a cell"):
        cr.minimum_results(source, cr.SETTINGS["minimum_benefit"])


def test_table_6_with_other_counts_beside_it(register):
    settings = cr.SETTINGS["minimum_benefit"]
    for row, field, wrong, why in (
        # The table's own count of its people.
        ("men", "unweighted", 101, "inconsistent"),
        ("women", "unweighted", -1, "inconsistent"),
        ("all", "unweighted", 201, "contradictory"),
        # A percent needs somebody with a weight.
        ("men", "weighted", 0.0, "contradictory"),
    ):
        source = table_6(100, 100, receiving=(20, 30))
        source["rows"]["MS0"]["tabulation"]["n_column"][row][field] = wrong
        with pytest.raises(common.GroupBreakdownRefusal, match=why):
            cr.minimum_results(source, settings)


# What the rule leaves out, with its reasons. The file has no numbers or
# letters for the rule's points and breakdowns, so it says what they mean.
LEFT_OUT = [
    (
        'Total in Tables 19 and 21, "All" beside men and women',
        "A total can give away a merged row or the people without a group. "
        "The blind tests' files have both.",
    ),
    (
        "Sex by marital status",
        "Its rows are parts of the rows by sex and by marital status, so a "
        "reader could subtract.",
    ),
    (
        "Shared earnings in test 2",
        "Own and shared fifths can differ by a few people. Own earnings need "
        "no spouse's record, so no more people lack a fifth.",
    ),
    (
        "The six alternatives",
        "Two versions of a table can differ by a few people.",
    ),
    (
        "Shares left out, by case and in all",
        "They overlap, so a reader could subtract them. Instead, people "
        "without a group have a row of their own or join a fixed one.",
    ),
    (
        "Hidden rows",
        "Instead, we merge neighboring rows or don't print the breakdown.",
    ),
]


def test_rule_11_fixed_words(register):
    files = four_files(register)
    expected = [dict(part=part, reason=why) for part, why in LEFT_OUT]
    for _, document in files.values():
        assert document["left_out_of_this_file"] == expected

    def sources(test, table, name):
        rows = entry(files[test][1], table, name)["rows"]
        return [(row["label"], row["source"]) for row in rows]

    # The blind test's files have ages, sex, marital status and Table 6.
    assert sources("cola", cr.FIG2, "Age in 2030") == [
        ("50–64", POST_HOC),
        ("65–69", BLIND),
        ("70–79", BLIND),
        ("80+", BLIND),
    ]
    assert sources("uniform_cut", cr.T19, "Sex") == [
        ("Women", BLIND),
        ("Men", BLIND),
    ]
    assert sources("uniform_cut", cr.T19, "Marital status") == [
        ("Married", BLIND),
        ("Widowed", BLIND),
        ("Divorced", BLIND),
        ("Never married, or not known", POST_HOC),
    ]
    assert sources("minimum_benefit", cr.T6, "Sex") == [
        ("Men", BLIND),
        ("Women", BLIND),
    ]
    for test, table, name in (
        ("cola", cr.FIG3, "Shared earnings"),
        ("fra68", cr.FIG3, "Shared earnings"),
        ("uniform_cut", cr.T19, "Race and ethnicity"),
        ("uniform_cut", cr.T19, "Years of schooling"),
        ("uniform_cut", cr.T19, "Years in the labor force"),
        ("uniform_cut", cr.T19, "Own earnings"),
    ):
        assert {source for _, source in sources(test, table, name)} == {
            POST_HOC
        }
    # Everybody is in the blind test's file too.
    _, document = minimum_file(register, 750, 950, 1)
    (row,) = entry(document, cr.T6, "Sex")["rows"]
    assert (row["label"], row["source"]) == ("All", BLIND)

    # 750 people have a fifth. The 100 others have so much of the weight.
    people = in_fifths([150] * 5, without=100)
    for has, says in ((51, False), (50, False), (49, True)):
        people.loc[people.fifth.isna(), "weight"] = 7.5 * (100 - has) / has
        _, document = projection_file("cola", register, people)
        assert entry(document, cr.FIG3, "Shared earnings").get("note") == (
            UNDER_HALF if says else None
        )
        assert "note" not in entry(document, cr.FIG2, "Age in 2030")


def test_rule_11_half_over_all_draws(register):
    # In the first draw, 500 of 1,250 people have a fifth, or 40 percent. In
    # the second, it's 750 of 900, or 83 percent. The average is 62 percent.
    people = in_fifths([150] * 5, without=750)
    place = people.groupby(people.fifth.fillna(0)).cumcount()
    base = np.full((HALVES, len(people)), 1000.0)
    base[0, people.fifth.notna() & (place >= 100)] = 0
    base[1, people.fifth.isna() & (place >= 150)] = 0
    _, document = projection_file("cola", register, people, base)
    shown = entry(document, cr.FIG3, "Shared earnings")
    assert len(shown["rows"]) == 6
    assert "note" not in shown


@pytest.mark.parametrize(
    "have, says", [(200, True), (241, True), (242, False)]
)
def test_rule_11_half_without_rows_in_test_2(register, have, says):
    # So many of 483 people have a fifth. Even the lowest two fifths then
    # hold under 100 people, and the breakdown isn't printed.
    pay = np.where(np.arange(483) < have, np.arange(483) + 100.0, np.nan)
    _, document = cut_file(register, 483, pay=pay)
    for table in (cr.T19, cr.T21):
        shown = entry(document, table, "Own earnings")
        assert shown == no_rows("Own earnings", note=says)


@pytest.mark.parametrize("without, says", [(150, False), (151, True)])
def test_rule_11_half_without_rows_in_figure_3(register, without, says):
    people = in_fifths([30] * 5, without=without)
    for test in cr.PROJECTIONS:
        _, document = projection_file(test, register, people)
        shown = entry(document, cr.FIG3, "Shared earnings")
        assert shown == no_rows("Shared earnings", note=says)
        assert "note" not in entry(document, cr.FIG2, "Age in 2030")


def test_rule_11_half_in_table_19_alone(register):
    # 300 of 700 people have a fifth. The cut makes 7 of the others poor, so
    # Table 21 doesn't have the breakdown. It has the warning all the same.
    i = np.arange(700)
    pay = np.where(i < 300, i + 100.0, np.nan)
    before = i % 10 == 0
    after = before | np.isin(i, 301 + 10 * np.arange(7))
    _, document = cut_file(register, 700, pay=pay, before=before, after=after)
    shown = entry(document, cr.T19, "Own earnings")
    assert [(row["label"], row["people"]) for row in shown["rows"]] == [
        ("Lowest two fifths", 100),
        ("Highest three fifths", 200),
        ("No fifth", 400),
    ]
    assert shown["note"] == UNDER_HALF
    assert entry(document, cr.T21, "Own earnings") == no_rows(
        "Own earnings", note=True
    )
    # Both tables have the same people. So the check wants the warning in
    # both or in neither, and after the sentence.
    cr.check_public(cr.file_text(document), register)
    for table in (cr.T19, cr.T21):
        wrong = copy.deepcopy(document)
        del entry(wrong, table, "Own earnings")["note"]
        with pytest.raises(common.GroupBreakdownRefusal, match="note"):
            cr.check_public(cr.file_text(wrong), register)
    wrong = copy.deepcopy(document)
    item = entry(wrong, cr.T21, "Own earnings")
    item["not_printed"] = item.pop("not_printed")
    with pytest.raises(common.GroupBreakdownRefusal, match="field"):
        cr.check_public(cr.file_text(wrong), register)
    wrong = copy.deepcopy(document)
    entry(wrong, cr.T21, "Own earnings")["not_printed"] += " It's the last."
    with pytest.raises(common.GroupBreakdownRefusal, match="sentence"):
        cr.check_public(cr.file_text(wrong), register)


@pytest.mark.parametrize(
    "having, lacking, says",
    [
        # Both sides weigh the same: 250 times 0.3, and 216 times 0.3 and 17
        # times 0.6.
        ({0.3: 250}, {0.3: 216, 0.6: 17}, False),
        ({0.3: 250}, {0.1: 250, 0.2: 250}, False),
        # As decimals, both are 495. A computer's sums differ a little.
        ({3.3: 150}, {1.1: 450}, False),
        ({1.1: 450}, {3.3: 150}, False),
        # One person more on either side.
        ({0.3: 250}, {0.3: 217, 0.6: 17}, True),
        ({0.3: 251}, {0.3: 216, 0.6: 17}, False),
    ],
)
def test_rule_11_exactly_half_in_any_order(register, having, lacking, says):
    sides = [
        np.repeat(list(side), list(side.values()))
        for side in (having, lacking)
    ]
    weight = np.concatenate(sides)
    n, first = len(weight), len(sides[FIRST])
    pay = np.where(np.arange(n) < first, np.arange(n) + 100.0, np.nan)
    rng = random_stream(48)
    orders = [np.arange(n), np.arange(n)[::-1]]
    orders += [rng.permutation(n) for _ in range(2)]
    for order in orders:
        _, document = cut_file(
            register, n, pay=pay[order], weight=weight[order]
        )
        for table in (cr.T19, cr.T21):
            shown = entry(document, table, "Own earnings")
            assert shown.get("note") == (UNDER_HALF if says else None)


def test_rule_11_half_on_average(register):
    # 100 of 250 people have a fifth in the first draw, and 150 of 250 in the
    # second. On average, that's half. One person less makes it under half.
    people = in_fifths([50] * 5, without=250)
    has = np.flatnonzero(people.fifth.notna())
    lacks = np.flatnonzero(people.fifth.isna())
    base = np.full((HALVES, len(people)), 1000.0)
    base[0, [*has[100:], *lacks[150:]]] = 0
    base[1, [*has[150:], *lacks[100:]]] = 0
    for says in (False, True):
        _, document = projection_file("cola", register, people, base)
        shown = entry(document, cr.FIG3, "Shared earnings")
        assert shown.get("note") == (UNDER_HALF if says else None)
        base[1, has[FIRST]] = 0
    # Each draw counts the same, however many people it has. Here 50 of 150
    # have a fifth, or 33 percent, and then 250 of 420, or 60 percent. The
    # average is 46 percent, although it's 300 of all 570.
    base[:] = 1000.0
    base[0, [*has[50:], *lacks[100:]]] = 0
    base[1, lacks[170:]] = 0
    _, document = projection_file("cola", register, people, base)
    assert entry(document, cr.FIG3, "Shared earnings")["note"] == UNDER_HALF


def test_same_people_in_every_table(register):
    files = four_files(register)
    seen = Counter()
    for test, results, block in printed_blocks(files):
        seen[test, block.table] += 1
        if test == "minimum_benefit":
            # The source has counts alone, and one table.
            tabulation = table_6(750, 950)["rows"]["MS0"]["tabulation"]
            everybody = tabulation["n_column"]["all"]["unweighted"]
            for option in range(4):
                people = [c.counts[option].people for c in block.cells]
                assert sum(people) == everybody
            continue
        for shown, everybody in zip(
            places(results, block), who(test), strict=True
        ):
            assert shown.index.is_unique
            assert set(shown.index) == set(everybody)
    # All breakdowns but one are printed: Table 21 has no schooling.
    assert seen == {
        ("cola", cr.FIG2): 1,
        ("cola", cr.FIG3): 1,
        ("fra68", cr.FIG2): 1,
        ("fra68", cr.FIG3): 1,
        ("uniform_cut", cr.T19): 6,
        ("uniform_cut", cr.T21): 5,
        ("minimum_benefit", cr.T6): 1,
    }


def test_one_feature_per_table(register):
    files = four_files(register)
    known = features()
    rule = rule_table()
    # No table is by two features, whether or not it's printed.
    for results, _ in files.values():
        assert [(b.table, b.breakdown.name) for b in results.blocks] == [
            (table, name)
            for table in results.settings["tables"]
            for name, *_ in rule[table]
        ]
    for test, results, block in printed_blocks(files):
        if test == "minimum_benefit":
            assert [c.row.label for c in block.cells] == ["Men", "Women"]
            continue
        # People who are alike in this one feature share a row, in all draws.
        feature = known[test, block.table][block.breakdown.name]
        rows = {}
        for shown in places(results, block):
            number = shown.index.to_numpy() - (
                0 if test == "uniform_cut" else 1000
            )
            for value, label in zip(
                feature.astype(object).fillna("none").iloc[number],
                shown,
                strict=True,
            ):
                rows.setdefault(value, set()).add(label)
        assert all(len(found) == 1 for found in rows.values())
        assert len(set.union(*rows.values())) == len(block.cells)


def test_same_rounding_everywhere(register):
    for test, (results, document) in four_files(register).items():
        spread = "draw_sd" if test in cr.PROJECTIONS else "design_se"
        # Keep every number as it stands in the text.
        kept = json.loads(cr.file_text(document), parse_float=str)
        for block in results.blocks:
            item = entry(kept, block.table, block.breakdown.name)
            for cell, row in zip(
                block.cells, item.get("rows", []), strict=True
            ):
                least = min(c.people for c in cell.counts)
                assert row["people"] == half_up(least)
                for e in cell.estimates:
                    shown = row["results"][e.statistic]
                    for name, value, places_ in (
                        ("percent", e.value, 1),
                        (spread, e.spread, 2),
                        ("half_sample_gap", e.gap, 2),
                    ):
                        if value is None:
                            assert shown[name] == "not available"
                            continue
                        assert len(shown[name].split(".")[1]) <= places_
                        assert float(shown[name]) == round(value, places_)


def test_recount_same_set_of_people(register):
    results, document = four_files(register)["cola"]
    cr.recount(document, results)
    frame = results.sample.frame
    # In the second draw, some people aren't paid. Put one of them into the
    # row of somebody who is, for one table alone.
    second = (frame.draw == 1).to_numpy()
    counted = np.logical_or.reduce(results.sample.counted)
    for block in range(len(results.blocks)):
        wrong = copy.deepcopy(results)
        mask = wrong.blocks[block].cells[1].mask
        inside = np.flatnonzero(mask & second)[FIRST]
        outside = np.flatnonzero(second & ~counted)[FIRST]
        people = mask.sum()
        mask[inside], mask[outside] = False, True
        assert mask.sum() == people
        with pytest.raises(common.GroupBreakdownRefusal, match="other people"):
            cr.recount(document, wrong)
    # The same in test 2, whose table can hold a person of another row.
    results, document = four_files(register)["uniform_cut"]
    wrong = copy.deepcopy(results)
    sample = wrong.sample
    extra = sample.frame.iloc[[FIRST]].assign(person_id=-1)
    sample.frame = pd.concat([sample.frame, extra], ignore_index=True)
    sample.counted = sample.domains = (np.append(sample.counted[0], False),)
    for block in wrong.blocks:
        for cell in block.cells:
            cell.mask = np.append(cell.mask, False)
    cr.recount(document, wrong)
    mask = wrong.blocks[-1].cells[FIRST].mask
    mask[np.flatnonzero(mask)[FIRST]], mask[-1] = False, True
    with pytest.raises(common.GroupBreakdownRefusal, match="other people"):
        cr.recount(document, wrong)
    # Test 4 has counts alone. Another count in the source stops it.
    results, document = four_files(register)["minimum_benefit"]
    for label in ("Men", "All"):
        wrong = copy.deepcopy(results)
        wrong.source[label] += 1
        with pytest.raises(common.GroupBreakdownRefusal, match="cop"):
            cr.recount(document, wrong)


def test_recount_stops_small_rows_and_other_numbers(register):
    results, document = four_files(register)["fra68"]
    for table in FILES["fra68"]:
        wrong = copy.deepcopy(document)
        wrong["tables"][table]["groups"][FIRST]["rows"][1]["people"] += 50
        with pytest.raises(common.GroupBreakdownRefusal, match="wrong count"):
            cr.recount(wrong, results)
    # All but 49 families of the second row become one.
    wrong = copy.deepcopy(results)
    mask = np.flatnonzero(wrong.blocks[-1].cells[1].mask)
    wrong.sample.frame.loc[mask[48:], "family_unit_id"] = -1
    with pytest.raises(common.GroupBreakdownRefusal, match="small row"):
        cr.recount(document, wrong)
    # 9 women are poor before the cut.
    results, document = four_files(register)["uniform_cut"]
    wrong = copy.deepcopy(results)
    women = np.flatnonzero(wrong.blocks[FIRST].cells[FIRST].mask)
    wrong.sample.frame.loc[women, "poor_baseline"] = False
    wrong.sample.frame.loc[women[:9], "poor_baseline"] = True
    with pytest.raises(common.GroupBreakdownRefusal, match="small row"):
        cr.recount(document, wrong)


def change(path, value=None, *, delete=False, rename=None):
    """Plant one mistake in a finished file, at this place."""

    def apply(document):
        *before, last = path
        for step in before:
            document = document[step]
        if delete:
            del document[last]
        elif rename:
            # Keep the order of the fields.
            items = list(document.items())
            document.clear()
            document.update((rename if k == last else k, v) for k, v in items)
        elif callable(value):
            document[last] = value(document[last])
        else:
            document[last] = value

    return apply


def ordered(*keys):
    """Put these fields in this order."""
    return lambda fields: {k: fields[k] for k in keys}


T19_, T21_ = (
    lambda *rest, table=table: ("tables", table, "groups", *rest)
    for table in (cr.T19, cr.T21)
)
FIG3_ = ("tables", cr.FIG3, "groups", 0, "rows")
SIX = ("tables", cr.T6, "groups", 0, "rows")
MISTAKES = {
    # Breakdowns, columns and their order.
    "breakdown_missing": ("uniform_cut", change(T19_(5), delete=True)),
    "breakdowns_swapped": (
        "uniform_cut",
        change(T19_(), lambda items: [items[1], items[0], *items[2:]]),
    ),
    "breakdown_renamed": ("cola", change(FIG3_[:-1] + ("group",), "Pay")),
    "breakdown_added": (
        "uniform_cut",
        change(T19_(), lambda items: [*items, items[-1]]),
    ),
    "options_in_order": (
        "minimum_benefit",
        change(
            (*SIX, 0, "results"),
            ordered("option_2", "option_3", "option_4", "option_5"),
        ),
    ),
    "column_missing": (
        "cola",
        change((*FIG3_, 0, "results", "ratio_of_scenario_means"), delete=True),
    ),
    "column_of_the_other_table": (
        "uniform_cut",
        change(
            T19_(0, "rows", 0, "results", "poverty_rate_current_law"),
            rename="poverty_rate_proposal",
        ),
    ),
    "tables_swapped": (
        "uniform_cut",
        change(("tables",), ordered(cr.T21, cr.T19)),
    ),
    # The labels of one step, and the people without a group.
    "label_of_another_step": (
        "cola",
        change((*FIG3_, 0, "label"), "Lowest two fifths"),
    ),
    "row_missing": ("cola", change((*FIG3_, 4), delete=True)),
    "row_twice": ("cola", change(FIG3_, lambda rows: [rows[0], *rows])),
    "rows_swapped": (
        "cola",
        change(FIG3_, lambda rows: [rows[1], rows[0], *rows[2:]]),
    ),
    "label_is_silent": ("cola", change((*FIG3_, 2, "label"), "Middle fifth")),
    "without_a_fifth_first": (
        "fra68",
        change(FIG3_, lambda rows: [rows[-1], *rows[:-1]]),
    ),
    "without_a_fifth_missing": ("fra68", change((*FIG3_, 5), delete=True)),
    "wrong_source": (
        "cola",
        change((*FIG3_, 0, "source"), "from the blind test"),
    ),
    # Tables 19 and 21 have the same rows, or Table 21 has none.
    "other_people_in_table_21": (
        "uniform_cut",
        change(T21_(0, "rows", 0, "people"), lambda n: n + 50),
    ),
    "other_step_in_table_21": (
        "uniform_cut",
        change(
            T21_(1, "rows"),
            lambda rows: [
                *rows[:2],
                dict(rows[2], label="Divorced or never married, or not known")
                | dict(source="post hoc"),
            ],
        ),
    ),
    "table_21_alone": (
        "uniform_cut",
        change(T19_(0), dict(group="Sex", not_printed=NOT_PRINTED)),
    ),
    # Enough people, to the nearest 50, and the decimals.
    "fifty_people": ("cola", change((*FIG3_, 0, "people"), 50)),
    "exact_people": ("cola", change((*FIG3_, 0, "people"), 210)),
    "people_with_a_decimal": ("cola", change((*FIG3_, 0, "people"), 200.0)),
    "percent_with_two_decimals": (
        "cola",
        change(
            (*FIG3_, 0, "results", "ratio_of_scenario_means", "percent"), -1.01
        ),
    ),
    "error_with_three_decimals": (
        "minimum_benefit",
        change((*SIX, 0, "results", "option_3", "design_se"), 1.111),
    ),
    "gap_with_three_decimals": (
        "minimum_benefit",
        change((*SIX, 1, "results", "option_4", "half_sample_gap"), 2.222),
    ),
    "minus_zero": (
        "cola",
        change(
            (*FIG3_, 0, "results", "ratio_of_scenario_means", "percent"), -0.0
        ),
    ),
    "empty_percent": (
        "cola",
        change(
            (*FIG3_, 0, "results", "ratio_of_scenario_means", "percent"), None
        ),
    ),
    "percent_not_available": (
        "cola",
        change(
            (*FIG3_, 0, "results", "ratio_of_scenario_means", "percent"),
            "not available",
        ),
    ),
    # Rows or the sentence, and nothing else.
    "neither_rows_nor_sentence": (
        "uniform_cut",
        change(T21_(3, "not_printed"), delete=True),
    ),
    "both_rows_and_sentence": (
        "cola",
        change(FIG3_[:-1] + ("not_printed",), NOT_PRINTED),
    ),
    "sentence_names_the_row": (
        "uniform_cut",
        change(T21_(3, "not_printed"), lambda text: f"{text} It's 16+."),
    ),
    "no_rows": ("cola", change(FIG3_, [])),
    "field_in_a_row": ("cola", change((*FIG3_, 0, "families"), 60)),
    "field_in_a_result": (
        "cola",
        change((*FIG3_, 0, "results", "ratio_of_scenario_means", "n"), 212),
    ),
    "field_in_a_table": ("cola", change(("tables", cr.FIG3, "total"), 1200)),
    "field_in_the_file": ("cola", change(("people_in_all",), 1200)),
    "field_missing": ("cola", change(("uncertainty",), delete=True)),
    "number_in_a_sentence": (
        "cola",
        change(("small_groups",), lambda text: f"{text} 60 lack a fifth."),
    ),
    "note_changed": (
        "fra68",
        change(FIG3_[:-1] + ("note",), "26 percent have a fifth."),
    ),
    "note_on_sex": (
        "uniform_cut",
        change(T19_(0, "note"), UNDER_HALF),
    ),
    "note_on_ages": (
        "cola",
        change(("tables", cr.FIG2, "groups", 0, "note"), UNDER_HALF),
    ),
    "note_on_schooling_without_rows": (
        "uniform_cut",
        change(T21_(3, "note"), UNDER_HALF),
    ),
    "note_in_table_19_alone": (
        "uniform_cut",
        change(T19_(5, "note"), UNDER_HALF),
    ),
    "note_in_table_21_alone": (
        "uniform_cut",
        change(T21_(5, "note"), UNDER_HALF),
    ),
    "left_out_part_missing": (
        "cola",
        change(("left_out_of_this_file", 0), delete=True),
    ),
    "other_years": (
        "uniform_cut",
        change(
            ("tables", cr.T19, "timing"),
            lambda text: text.replace("from 2007", "from 1207"),
        ),
    ),
    "no_registration": ("cola", change(("registration",), None)),
    "registration_field": (
        "cola",
        change(("registration", "people"), 1200),
    ),
    "other_test": ("cola", change(("test",), "fra68")),
    "unknown_test": ("cola", change(("test",), "another")),
}


@pytest.mark.parametrize("name", MISTAKES)
def test_public_check(register, name):
    test, plant = MISTAKES[name]
    _, document = four_files(register)[test]
    text = cr.file_text(document)
    cr.check_public(text, register)
    wrong = json.loads(text)
    plant(wrong)
    assert cr.file_text(wrong) != text
    with pytest.raises(common.GroupBreakdownRefusal):
        cr.check_public(cr.file_text(wrong), register)


def test_public_check_reads_the_text_itself(register):
    _, document = four_files(register)["cola"]
    text = cr.file_text(document)
    row = '            {\n              "label": "Lowest fifth",\n'
    assert text.count(row) == 1
    for wrong in (
        "",
        "[]",
        text[:-2],
        text + "1200 people\n",
        # A reader of the parsed file wouldn't see the first of two fields.
        text.replace(row, row + '              "people": 212,\n'),
        json.dumps(document),
        text.replace("-1.0,", "-1.00,", 1),
        text.replace("-1.0,", "NaN,", 1),
        text.replace("-1.0,", "-1e999,", 1),
    ):
        assert wrong != text
        with pytest.raises(common.GroupBreakdownRefusal):
            cr.check_public(wrong, register)
