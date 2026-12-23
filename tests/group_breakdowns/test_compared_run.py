"""Invented cohorts and disclosure tests for the registered report."""

# ruff: noqa: E402

import copy
import hashlib
import json
import os
import sys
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
)
from populace_dynamics.cohorts import (
    group_attributes as ga,
)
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
    settings = copy.deepcopy(cr.SETTINGS[replay.exercise])
    if replay.exercise == "cola":
        settings["model"] = dict(
            start_year=cr.REGISTERED_ROWS[
                "R0"
            ].first_reduced_determination_year,
            rate=config.annual_reduction,
        )
    else:
        settings["model"] = dict(settings["report"])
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
    monkeypatch.setattr(cli.cr, "check_policy", lambda *a: None)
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


def test_poverty_both_tables(poverty, register):
    pop, results = poverty
    doc = checked_document(results, register)
    for table in (cr.T19, cr.T21):
        blocks = [
            b
            for b in results.blocks
            if b.table == table and b.option == cr.MAIN
        ]
        # The registration identifies 15 copied and 21 new rows.
        assert sum(len(b.cells) for b in blocks if b.copied) == 15
        assert sum(len(b.cells) for b in blocks if not b.copied) == 21
        assert table in doc["tables"]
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
        model=dict(settings["report"]),
    )
    for dates in settings["inputs"].values():
        for key, value in dates.items():
            if value is None:
                dates[key] = settings["published"]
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


def test_start_year_order(monkeypatch):
    # The two opening waves bracket the 2010 report start.
    for year, word in (
        (2009, "earlier"),
        (START, "same year"),
        (WAVE, "later"),
    ):
        settings = copy.deepcopy(cr.SETTINGS["cola"])
        settings["model"] = dict(settings["report"], start_year=year)
        assert word in cr.timing(settings)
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
    assert all(
        c.missing_spouse == cr.lm.MissingSpousePolicy.OWN_ONLY for c in calls
    )
    assert main.shared.isna().equals(all_ages.shared.isna())
    # One covered year, divided by the 41 ages in the report.
    assert all_ages.loc[
        all_ages.person_id == known, "shared"
    ].item() == pytest.approx(
        main.loc[main.person_id == known, "shared"].item() / 41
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
    assert extended.shared[target].isna().all()
    assert extended[cr.CASES[-1]][target].all()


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
        assert cr.hide([block], sample) == {victim.key, second.key}
        # More than half hidden closes the group.
        for cell in cells[: len(cells) // HALVES + 1]:
            cell.counts = victim.counts
        assert cr.hide([block], sample) == {c.key for c in cells}


def test_alternative_differences(register):
    rng = random_stream(11)
    sample, block = synthetic_group(register, rng)
    original = block.cells[FIRST]
    for count in (FIRST, int(rng.integers(1, PEOPLE)), PEOPLE):
        changed = copy.deepcopy(block)
        changed.option = cr.ALL
        row = changed.cells[FIRST]
        idx = rng.choice(
            np.flatnonzero(~original.mask), size=count, replace=False
        )
        row.mask[idx] = True
        row.counts = sample.counts(row.mask)
        marks = cr.suppress(cr.Results({}, [block, changed], sample, {}))
        assert (cr.ALL in marks.dropped) == (FIRST < count < PEOPLE)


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
    assert victim.key in cr.hide([other], sample)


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
