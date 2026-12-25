"""Registered, report-only breakdowns of four completed policy tests.

Keep the opening ranking pool separate from the observation rows. Membership
masks, exact comparisons and disclosure counts stay in memory until the final
release check. Only the public projection of a cell can be serialized.
"""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass, replace
from itertools import chain, combinations
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.cohorts import age67, psid2010
from populace_dynamics.cohorts import group_attributes as ga
from populace_dynamics.cola_track_a.config import REGISTERED_ROWS
from populace_dynamics.estimates import cola_age_profile as profile
from populace_dynamics.estimates import group_breakdown as gb
from populace_dynamics.estimates import lifetime_measures as lm
from populace_dynamics.estimates import uniform_cut_tabulation as ut
from populace_dynamics.estimates.career import (
    CareerProvenance,
    derive_birth_years,
)
from populace_dynamics.fra68_track import reform
from populace_dynamics.fra68_track.runner import _tabulation_config
from populace_dynamics.group_breakdowns import common, uniform_cut
from populace_dynamics.group_breakdowns import source_groups as sg
from populace_dynamics.min_benefit_track_m import policy
from populace_dynamics.uniform_cut_track_u import rows

FIG2 = "details_matter_figure_2"
FIG3 = "details_matter_figure_3"
T19 = "boomers_table_19"
T21 = "boomers_table_21"
T6 = "minimum_benefit_table_6_2025"
AGE = "details_matter_age"
SHARED = "details_matter_shared_earnings"
LABOR = "boomers_labor_force"
EDUCATION = "boomers_education"
OWN = "boomers_own_earnings"
COUPLE = "boomers_shared_earnings"
TOTAL = "total"
COPIED = {
    AGE,
    TOTAL,
    "boomers_gender",
    "boomers_marital",
    "boomers_gender_marital",
    "minimum_benefit_sex",
}
PROJECTIONS = ("cola", "fra68")
PROJECTION_YEAR = 2030
DROPPED = (
    "Not printed: beside the other results, this option could show "
    "something about a small group."
)
WITHHELD = DROPPED.replace("this option", "this share")
MAIN = "main"
ALL = "ALL_AGES"
OWN_ONLY = "OWN_ONLY"
APART = "separated_in_total_only"
POOLED = "POOLED_REGISTERED_SAMPLE"
COLLEGE = "SC_IN_COLLEGE"
BOUNDS = "BOUNDS"
ALTERNATIVES = {
    POOLED: (SHARED,),
    COLLEGE: (EDUCATION,),
    BOUNDS: (LABOR,),
    ALL: (SHARED, OWN, COUPLE),
    APART: (),
    OWN_ONLY: (SHARED, COUPLE),
}
CHOICES = {
    "shared_earnings_measure": "DM_OPENING_SHARED",
    "fifth_population": "WITHIN_BIRTH_COHORT",
    "education": "SC_IN_HS",
    "labor_force_year": "LFE_POSITIVE_TOTAL_EARNINGS",
    "missing_years": "OBSERVED_SHARE",
}
CASES = (
    "no own record at ages 22–62",
    "no marriage history",
    "unknown marital status",
    "multiple marriages in force",
    "spouse unknown or without a career",
    "spouse year missing",
    "spouse record disagrees",
    "wage index missing",
)
OWN_ONLY_EXCLUSIONS = (CASES[0], CASES[1], CASES[3], CASES[6], CASES[7])
FEW = "fewer than 100 people"
BLIND = "from the blind test"
CLOSED = "Any table not named here is closed too."
PROJECTION_STATS = (gb.RATIO_OF_SCENARIO_MEANS, gb.MEAN_OF_INDIVIDUAL_RATIOS)
POVERTY_STATS = {
    T19: (gb.POVERTY_RATE_CURRENT_LAW, "baseline_rate"),
    T21: (gb.POVERTY_RATE_PROPOSAL, "reform_rate"),
}


def _settings(test, tables, row, published, report, model, digests, inputs):
    return dict(
        test=test,
        tables=tables,
        row=row,
        published=published,
        report=report,
        model=model,
        parent_sha256=digests[0],
        environment_sha256=digests[1],
        inputs={
            name: dict(latest=latest, available=available, released=released)
            for name, (latest, available, released) in inputs.items()
        },
    )


# From the registrations' tables: latest data, whether it was out before the
# report, and the first date on which somebody could have had it.
_PROJECTION_INPUTS = {
    "People and weights, 2011 wave": (
        2011,
        "No",
        "We didn't find the release date. Interviews from 2011 can't have been out before 2011.",
    ),
    "Earnings through 2010": (
        2010,
        "Not the last years",
        "We didn't find the release dates. Pay for all of 2010 can't have been known before the end of 2010.",
    ),
    "Marriage histories": (
        2023,
        "Not this file. Some of the reports in it are older.",
        "We didn't find the release date. A file with reports from 2023 can't have been out before 2023.",
    ),
    "Trustees Report 2008": (
        2008,
        "Yes",
        "We didn't find the release date. The next year's report is dated 12 May 2009.",
    ),
    "SSA's 2004 period life table": (
        2004,
        "We can't show it",
        "We didn't find the release date. A table of deaths in 2004 can't have been complete before the end of 2004.",
    ),
    "Life table for the disability rates (NCHS, 2000)": (
        2000,
        "Yes",
        "19 December 2002",
    ),
    "Other data for the disability rates": (
        2008,
        "We can't show it",
        "We didn't find the release date. Statistics for 2008 can't have been out before 2008.",
    ),
    "Past COLAs, through 2007": (
        2007,
        "Yes",
        "25 October 2007. Later COLAs come from the Trustees Report 2008.",
    ),
    "Claiming ages, through 2008": (
        2008,
        "Not this edition",
        "We didn't find the release date. Our copy is from the 2014 edition of SSA's statistical supplement, which can't have been out before 2014.",
    ),
    "SSA parameters: wages": (
        2008,
        "Yes",
        "From 1975 on, the wage index comes from the Trustees Report 2008. The index for earlier years and the taxable maximum come from SSA's own series. Our copy of those is in newer software.",
    ),
    "SSA parameters: benefit formula, retirement ages, reductions and credits": (
        "Laws of 1977 and 1983",
        "Yes",
        "1983 at the latest. Our copy is in newer software.",
    ),
}
SETTINGS = {
    "cola": _settings(
        "cola",
        (FIG2, FIG3),
        "R0",
        "May 2010",
        dict(start_year=2010, rate=0.01),
        # TrackAConfig.annual_reduction and R0's first determination year.
        dict(start_year=2009, rate=0.01),
        (
            "270acf292682b8111133f9047f366c93173e713bc422cb7e108bd064ac33d53e",
            "a79b54ec5d3aadaacee41e8877e5a985821fbd3bba82b97fe8fa962d8aa8e6f9",
        ),
        _PROJECTION_INPUTS,
    ),
    "fra68": _settings(
        "fra68",
        (FIG2, FIG3),
        "F0",
        "May 2010",
        dict(start_year=2010, target_year=2022, age=68),
        # FRA68Config row F0 uses SCHEDULES["P3"], by year turning 62.
        dict(start_year=2010, target_year=2022, age=68),
        (
            "9c768fff17bfd828d16bdca738f92d8487f082ec99cd94ee0c73959bb050746e",
            "8c04da45818cc88ece6693b12fd630b624c3c8d6843829ed92dec258af81fab6",
        ),
        _PROJECTION_INPUTS,
    ),
    "uniform_cut": _settings(
        "uniform_cut",
        (T19, T21),
        "headline",
        "May 2004",
        dict(start_year=2004, rate=0.13),
        dict(start_year=2004, rate=0.13),
        (
            "48fb6cb108b09e19ed10c32586bd1b0d9521ec7746f693ba0241963ac24a4de3",
            "4041a19ada1cb4c05628cf31bf10cbfdb364bdd2d5d62455a3121143913e0ed9",
        ),
        {
            "People seen at 67, their income, wealth and weights": (
                "Interviews to 2013, incomes to about 2012",
                "No",
                "We didn't find the release dates. The first of these interviews are from 2005, so none can have been out before 2005.",
            ),
            "Earnings through the income year": (
                "About 2012",
                "Not the years from 2004 on",
                "We didn't find the release dates. Pay for all of 2004 can't have been known before the end of 2004.",
            ),
            "Education, as of the year seen": (
                2013,
                "Not the later reports",
                "We didn't find the release dates. Interviews from 2005 can't have been out before 2005.",
            ),
            "Race reports, all years": (
                2023,
                "Not the later reports",
                "We didn't find the release dates. Interviews from 2023 can't have been out before 2023.",
            ),
            "Marriage histories": (
                2023,
                "Not this file. Some of the reports in it are older.",
                "We didn't find the release date. A file with reports from 2023 can't have been out before 2023.",
            ),
            "Poverty lines for the income years": (
                "About 2012",
                "No",
                "September 2013 for the lines of 2012. The lines of 2004 can't have been final before the end of 2004.",
            ),
            "Life table (NCHS, 2000)": (
                2000,
                "Yes",
                "19 December 2002",
            ),
            "SSA's 2004 period life table": (
                2004,
                "No",
                "We didn't find the release date. A table of deaths in 2004 can't have been complete before the end of 2004.",
            ),
            "Wage index, for the new rows": (
                2005,
                "Not the years from 2004 on",
                "We didn't find the release date. The index for 2005 can't have been known before the end of 2005.",
            ),
            "Supplemental Security Income (SSI) amounts for the income years": (
                "About 2012",
                "Not those of later years",
                "We didn't find the release dates.",
            ),
        },
    ),
    "minimum_benefit": _settings(
        "minimum_benefit",
        (T6,),
        "MS0",
        "August 2006",
        dict(start_year=2025),
        dict(start_year=2022),
        (
            "b2c2806254618bc8c4cf6c20e652ec2a06ce8a7c05de01a82c151a5d7921cafc",
            "e40f10bb025734a7dfa91476a851d06efeffa9fe7ab24adaff3dc22f0c9f7107",
        ),
        {
            "The 2023 wave and its 2022 incomes": (
                2023,
                "No",
                "We didn't find the release date. Interviews from 2023 can't have been out before 2023.",
            ),
        },
    ),
}


def _require(condition, message):
    if not condition:
        raise common.GroupBreakdownRefusal(message)


def check_settings(settings):
    """Reject an incomplete registration before any data access."""

    def filled(value):
        if isinstance(value, dict):
            return bool(value) and all(map(filled, value.values()))
        if isinstance(value, (tuple, list)):
            return bool(value) and all(map(filled, value))
        return value is not None and value != ""

    _require(filled(settings), "incomplete settings")
    for name in ("parent_sha256", "environment_sha256"):
        digest = settings[name]
        _require(
            len(digest) == 64 and all(c in "0123456789abcdef" for c in digest),
            "invalid digest",
        )


def check_policy(settings, config=None):
    test, row = settings["test"], settings["row"]
    if test == "uniform_cut":
        cut = rows.specification_block()["cut"]
        actual = {k: cut[k] for k in ("rate", "start_year")}
    elif test == "cola":
        actual = dict(
            start_year=REGISTERED_ROWS[row].first_reduced_determination_year,
            rate=config.annual_reduction,
        )
    elif test == "fra68":
        schedule = reform.SCHEDULES[config.row(row).schedule_id]
        months = schedule.months_by_year_turning_62
        actual = dict(
            start_year=min(
                y for y, m in months.items() if m > reform.BASE_FRA_MONTHS
            ),
            target_year=min(
                y for y, m in months.items() if m == max(months.values())
            ),
            age=max(months.values()) / 12,
        )
    else:
        actual = dict(start_year=policy.SNAPSHOT_INCOME_YEAR)
    _require(actual == settings["model"], "policy differs from specification")


def _difference(ours, theirs, *, starts=False, income=False):
    offset = ours - theirs
    if not offset:
        if income:
            return "the same year as"
        return "in the same year" if starts else "the same year"
    count = abs(offset)
    number = {1: "one", 2: "two", 3: "three"}.get(count, str(count))
    unit = "year" if count == 1 else "years"
    if income:
        direction = "after" if offset > 0 else "before"
    else:
        direction = "later" if offset > 0 else "earlier"
    return f"{number} {unit} {direction}"


def timing(settings, years=()):
    report, model = settings["report"], settings["model"]
    start, ours = report["start_year"], model["start_year"]
    test = settings["test"]
    if test == "minimum_benefit":
        gap = _difference(ours, start, income=True)
        return f"{ours} incomes, {gap} the table's {start}"
    if test == "uniform_cut":
        return (
            f"The report cuts benefits by {100 * report['rate']:g} percent, "
            f"beginning in {start}. We cut them by {100 * model['rate']:g} "
            "percent in one year for each person: the year that their reported "
            f"income is for. Those years run from {min(years)} to {max(years)}."
        )
    if test == "fra68":
        target = model["target_year"]
        note = (
            'The report raises the full retirement age "beginning in '
            f"{start} until it reaches {report['age']:g} for those turning "
            f'62 in {report["target_year"]} and later". Ours reaches '
            f"{model['age']:g} for people turning 62 in {target}: "
            f"{_difference(target, report['target_year'])}. "
            f"Ours first rises for people turning 62 in {ours}. "
            f"The report doesn't say whether its {start} is also a year of "
            "turning 62. If it is, ours starts "
            f"{_difference(ours, start, starts=True)}."
        )
    else:
        paid = ours + 1
        note = (
            f'The report says: "Reduce COLAs by {100 * report["rate"]:g} '
            f'percentage point each year, starting in {start}". '
            f"It doesn't say whether {start} is the year an increase is "
            "determined or the year it's first paid. Our first lower increase "
            f"is determined in {ours}, takes effect in December {ours} and "
            f"is first paid in January {paid}. If the report means the year "
            f"of payment, ours starts {_difference(paid, start, starts=True)}. "
            "If it means the year of determination, ours starts "
            f"{_difference(ours, start, starts=True)}. "
            "The blind test's row R1 takes that second reading. "
            "This file doesn't split R1 by group."
        )
        if model["rate"] != report["rate"]:
            note += (
                f" Our reduction is {100 * model['rate']:g} percentage points."
            )
    return (
        f"{note} Our {PROJECTION_YEAR} is the year in which benefits are paid. "
        f'The report says only "{PROJECTION_YEAR}".'
    )


@contextmanager
def guide_guard(root):
    """Guard Python opens, including aliases of the guide, for this run."""
    guide = (Path(root) / gb.MINT8_GUIDE_FILE).resolve()
    active = True
    attempted = False

    def audit(event, args):
        nonlocal attempted
        if active and event == "open" and not isinstance(args[0], int):
            if Path(os.fsdecode(args[0])).resolve() == guide:
                attempted = True
                raise PermissionError("guide access")

    sys.addaudithook(audit)

    def check():
        _require(not attempted, "guide access attempted")

    try:
        yield check
        check()
    finally:
        active = False


def checked_cut(inputs, parameters, committed, provenance, pointer=None):
    """Match the input, row and evidence gates of the Track U replay."""
    digest = committed["cohort_provenance"]["input_frames_sha256"]
    _require(age67.input_frames_sha256(inputs) == digest, "input digest")
    _require(provenance == committed["data_provenance"], "input provenance")
    if provenance == gb.REGISTERED_REAL:
        _require(digest == uniform_cut.INPUT_FRAMES_SHA256, "unpinned inputs")
        _require(
            pointer
            and common.REGISTRATION_POINTER.fullmatch(pointer)
            and pointer != committed["registration_pointer"],
            "registration",
        )
        common.assert_exact_cells(
            uniform_cut.load_committed_artifact(), committed
        )
        common.assert_exact_cells(
            committed["psid_files_sha256"],
            inputs.provenance["psid_files_sha256"],
        )
    replay = uniform_cut.reexecute_track_u(
        inputs,
        parameters,
        data_provenance=provenance,
        original_pointer=committed["registration_pointer"],
    )
    _require(
        set(replay.rows)
        == set(uniform_cut.REGISTERED_ROWS)
        == set(committed["rows"]),
        "row manifest",
    )
    for name, row in replay.rows.items():
        uniform_cut.check_observations(row.members)
        common.assert_exact_cells(committed["rows"][name], row.result)
    common.assert_exact_cells(
        {k: committed[k] for k in replay.evidence}, replay.evidence
    )
    headline = replay.rows[committed["headline"]["row"]]
    _require(headline.members.member_age.eq(67).all(), "headline age")
    return headline


def averages(careers, persons, params, marriages, option=MAIN, *, main=None):
    """One own and shared average per person, with overlapping case flags."""
    _require(option in (MAIN, ALL, OWN_ONLY), "unknown average")
    if option == ALL:
        if main is None:
            main = averages(careers, persons, params, marriages)
        out = main[
            ["person_id", "own", "shared", "n_ages_covered", *CASES]
        ].copy()
        for column in ("own", "shared"):
            out[column] = out[column] * out.n_ages_covered / 41
        return out

    episodes, history_ids = marriages
    conventions = lm.ReportEarningsConventions(
        divisor=lm.AverageDivisor.COVERED_AGES,
        missing_spouse=(
            lm.MissingSpousePolicy.NOT_COMPUTED
            if option == MAIN
            else lm.MissingSpousePolicy.OWN_ONLY
        ),
        every_spouse_history=True,
    )

    def measure(frame, history=None):
        return lm.report_average_indexed_earnings_22_62(
            frame,
            persons,
            params,
            shared=history is not None,
            marriage_episodes=history,
            marriage_history_person_ids=history_ids,
            conventions=conventions,
        ).frame.set_index("person_id")

    own = measure(careers)
    shared = measure(careers, episodes)
    out = pd.DataFrame(
        {
            "own": own.average_indexed_earnings,
            "shared": shared.average_indexed_earnings,
            "n_ages_covered": own.n_ages_covered,
        }
    )
    no_career = "no_career_rows_at_ages_22_62"

    def missing_index(frame):
        return frame.reason.fillna("").str.startswith("nawi_unavailable")

    out[CASES[0]] = shared.reason.eq(no_career)
    out[CASES[1]] = shared.marriage_history_absent.astype(bool)
    for case, field in zip(
        CASES[2:7],
        (
            "years_marital_unknown",
            "years_multiple_marriages_in_force",
            "married_years_spouse_unavailable",
            "married_years_spouse_year_absent",
            "married_years_spouse_record_disagrees",
        ),
        strict=True,
    ):
        out[case] = shared[field].gt(0)
    reasons = OWN_ONLY_EXCLUSIONS if option == OWN_ONLY else CASES
    # The last case counts only people whom no other one leaves out.
    others = out[list(reasons[:-1])].any(axis=1)
    out[CASES[-1]] = missing_index(shared) & ~others
    excluded = out[list(reasons)].any(axis=1)
    out.loc[excluded, "shared"] = np.nan
    _require(out.shared.isna().equals(excluded), "unexplained shared average")
    _require(
        out.own.isna().equals(own.reason.eq(no_career) | missing_index(own)),
        "unexplained own average",
    )
    return out.reset_index()


@dataclass
class Population:
    frame: pd.DataFrame
    pool: pd.DataFrame
    careers: pd.DataFrame
    marriages: tuple
    params: Any
    tabulation: dict
    config: Any = None
    design: pd.DataFrame | None = None
    separated: np.ndarray | None = None

    @property
    def projection(self):
        return self.config is not None

    @property
    def key(self):
        return ("person_id",) if self.projection else ("observation_id",)


def _cut_attributes(members):
    common.assert_sha256(ga.SCHEMES_PATH, ga.SCHEMES_SHA256)
    schemes = ga.load_schemes(ga.SCHEMES_PATH)
    side_inputs = ga.load_group_attribute_inputs()

    def loader(person_ids, *, anchor_waves):
        return ga.build_group_attributes(
            side_inputs, person_ids, anchor_waves=anchor_waves, schemes=schemes
        )

    return uniform_cut._attribute_frame(members, loader)[0]


def _separated(frame, episodes):
    """Only use a separation identified as of that observation's income year."""
    by_person = dict(tuple(episodes.groupby("person_id")))
    apart = np.zeros(len(frame), dtype=bool)
    for i, person in enumerate(frame.itertuples()):
        if person.marital_status_4 != "married":
            continue
        if person.person_id not in by_person:
            return None
        state = psid2010.marital_state_at(
            by_person[person.person_id],
            person.income_year,
            separated_is_married=True,
        )
        if state["status"] != "married" or state["multiple_in_force"]:
            return None
        apart[i] = state["separated"]
    return apart


def _without_losses(pay):
    """Count a year with a loss as a year without pay."""
    # Missing and infinite amounts stay as they are.
    loss = pay.earnings.between(-np.inf, 0, inclusive="neither")
    return pay.assign(earnings=pay.earnings.mask(loss, 0.0))


def people(replay, inputs, *, config=None, raw_inputs=None, params=None):
    """Prepare one checked headline and its complete, pre-selection pool."""
    if config is None:
        members = replay.members
        frame = ut.tabulation_rows(members, replay.adjusted)
        attributes = _cut_attributes(members)
        frame = uniform_cut._join(
            frame,
            attributes[
                [
                    "observation_id",
                    "income_year",
                    "race_ethnicity_report4",
                    "education_years",
                ]
            ],
            "observation_id",
        )
        frame["last_year"] = frame.income_year
        frame["marital_status"] = frame.marital_status_4
        frame["sex"] = frame.sex.mask(frame.sex.eq("unknown"))
        history = inputs.marriage_history
        episodes = psid2010._episodes_with_separation(history)
        return Population(
            frame,
            frame,
            _without_losses(inputs.observed_earnings)[
                ["person_id", "period", "earnings"]
            ].rename(columns={"period": "year"}),
            (episodes, set(history.person_id)),
            params,
            replay.result["tabulation"],
            design=replay.design,
            separated=_separated(frame, episodes),
        )

    name = SETTINGS[replay.exercise]["row"]
    if replay.exercise == "cola":
        row = REGISTERED_ROWS[name]
        tab_config = profile.ColaAgeProfileConfig(
            reference_year=config.reference_year,
            components=row.components,
            benefit_period=row.tabulation_benefit_period,
            headline_statistic=row.headline_statistic,
            draw_indices=config.draw_indices,
            floor_seeds=config.floor_seeds,
        )
    else:
        row = config.row(name)
        tab_config = _tabulation_config(row, config)
    cohort = next(
        c
        for c in (inputs.cohort, *inputs.additional_cohorts)
        if c.anchor_wave == row.anchor_wave
    )
    _require(
        row.anchor_wave == 2011
        and cohort.start_year == 2010
        and config.reference_year == PROJECTION_YEAR
        and tab_config.benefit_period == "calendar_year_payments",
        "projection dates",
    )
    pool = cohort.persons[["person_id", "birth_year", "weight"]].copy()
    pool["birth_cohort"] = lm.ten_year_birth_cohort(pool.birth_year)
    raw = raw_inputs[row.anchor_wave]
    history = raw.marriage_history
    # The cohort's careers hold zero for a year without an answer. The builder
    # that made them also says which years those are.
    careers = psid2010._careers(
        pool.copy(), raw.observed_earnings, cohort.start_year
    )
    _require(
        cohort.careers.keys() == set(pool.person_id)
        and careers.set_index(["person_id", "year"]).earnings.to_dict()
        == {
            (pid, y): v
            for pid, career in cohort.careers.items()
            for y, v in career.items()
            if y <= cohort.start_year
        },
        "careers differ from the cohort's",
    )
    # Spouses outside the cohort, such as late ones, count in the averages
    # alone. Only somebody who was 22 by the last year can have a record.
    linked = history.spouse_person_id[history.person_id.isin(pool.person_id)]
    linked = set(linked.dropna()) - set(pool.person_id)
    # Like the builder, use the age in the wave if nothing else gives a year.
    seen = raw.anchor[
        psid2010._presence_mask(raw.anchor, psid2010.Presence.IN_FAMILY)
        & raw.anchor.person_id.isin(linked)
    ]
    births = derive_birth_years(
        history[history.person_id.isin(linked)],
        raw.observed_earnings[raw.observed_earnings.person_id.isin(linked)],
        seed_coordinates=seen[["person_id", "age"]].assign(
            year=cohort.start_year, anchor_wave=row.anchor_wave
        ),
        required_person_ids=(),
    )
    spouses = pd.DataFrame(
        [
            (record.person_id, record.birth_year)
            for record in births
            if record.birth_year is not None
            and record.birth_year + 22 <= cohort.start_year
        ],
        columns=["person_id", "birth_year"],
    )
    # The finished tests refuse a loss in the cohort, and so do the averages.
    theirs = psid2010._careers(
        spouses, _without_losses(raw.observed_earnings), cohort.start_year
    )
    careers = pd.concat([careers, theirs])
    careers = careers[careers.provenance != CareerProvenance.UNKNOWN.value]
    frame = replay.benefit_rows[name].reset_index(drop=True).copy()
    frame["age"] = config.reference_year - frame.birth_year
    opening = pool.set_index("person_id").loc[frame.person_id]
    for field in ("birth_year", "weight"):
        _require(
            np.array_equal(frame[field], opening[field]),
            "opening cohort mismatch",
        )
    return Population(
        frame,
        pool,
        careers,
        (psid2010._episodes_with_separation(history), set(history.person_id)),
        inputs.params,
        replay.result["rows"][name]["tabulation"],
        config=tab_config,
    )


def _averaged(pop, option, main):
    parts = (
        [(None, pop.pool)]
        if pop.projection
        else pop.pool.groupby("income_year")
    )
    frames = []
    for year, part in parts:
        careers = pop.careers
        if year is not None:
            careers = careers[careers.year <= year]
        reference = None
        if main is not None:
            reference = (
                main if year is None else main[main.income_year == year]
            )
        values = averages(
            careers,
            part[["person_id", "birth_year"]].drop_duplicates(),
            pop.params,
            pop.marriages,
            option,
            main=reference,
        )
        frames.append(uniform_cut._join(part, values, "person_id"))
    return pd.concat(frames, ignore_index=True)


def _choices(register, groups, option):
    choices = dict(CHOICES)
    if option == POOLED:
        choices["fifth_population"] = POOLED
    if option == COLLEGE:
        choices["education"] = COLLEGE
    if option == BOUNDS:
        choices["missing_years"] = BOUNDS
    return {c: choices[c] for g in groups for c in register.groups[g].choices}


def _total_only(frame, built):
    """Exclude these observations from every non-total dimension."""
    excluded = frame.sex.isna()
    if not excluded.any():
        return frame, built
    frame = frame.copy()
    frame.loc[
        excluded,
        ["marital_status", "education_years", "race_ethnicity_report4"],
    ] = pd.NA
    result = []
    for item in built:
        data = item.frame.copy()
        columns = data.columns.difference(item.key)
        data.loc[
            data.observation_id.isin(frame.loc[excluded, "observation_id"]),
            columns,
        ] = pd.NA
        result.append(replace(item, frame=data))
    return frame, result


class Assignments:
    """Reuse unchanged rankings and labor histories across tables and choices."""

    def __init__(self, register, pop):
        self.register = register
        self.pop = pop
        self.pools = {}
        self.built = {}

    def pool(self, option):
        method = option if option in (ALL, OWN_ONLY) else MAIN
        if method not in self.pools:
            main = self.pool(MAIN) if method == ALL else None
            self.pools[method] = _averaged(self.pop, method, main)
        return self.pools[method]

    def build(self, group, option):
        pop = self.pop
        if group not in ALTERNATIVES.get(option, ()):
            option = MAIN
        key = group, option
        if key not in self.built:
            choices = _choices(self.register, [group], option)
            if group == LABOR:
                rule = (
                    sg.YearsRule(22, 62)
                    if option == BOUNDS
                    else sg.YearsRule(22, 62, 50)
                )
                item = sg.build_labor_force_years(
                    self.register,
                    group,
                    pop.pool,
                    pop.careers.rename(columns={"earnings": "total_earnings"}),
                    key=pop.key,
                    choices=choices,
                    rule=rule,
                )
            else:
                pool = self.pool(option)
                value = "own" if group == OWN else "shared"
                item = sg.build_fifths(
                    self.register,
                    group,
                    pool,
                    key=pop.key,
                    value=value,
                    weight="weight",
                    choices=choices,
                )
                column = self.register.groups[group].inputs[0]
                _require(
                    np.array_equal(
                        item.frame[column].isna(), pool[value].isna()
                    ),
                    "unexplained missing fifth",
                )
            self.built[key] = item
        return self.built[key]

    def assign(self, table, option):
        groups = self.register.tables[table].groups
        built = [
            self.build(g, option)
            for g in groups
            if g == LABOR or self.register.groups[g].kind == "fifth"
        ]
        frame = self.pop.frame
        if option == APART:
            frame = frame.copy()
            frame.loc[self.pop.separated, "sex"] = pd.NA
        if not self.pop.projection:
            frame, built = _total_only(frame, built)
        return sg.assign_table(
            self.register,
            table,
            frame,
            key=("draw", "person_id") if self.pop.projection else self.pop.key,
            choices=_choices(self.register, groups, option),
            built=built,
        ).assignment


@dataclass(frozen=True)
class Counts:
    people: int
    families: int | None
    events: tuple = ()

    def small(self):
        return (
            self.people < 100
            or (self.families is not None and self.families < 50)
            or any(
                0 < value < 10 or 0 < self.people - value < 10
                for value in self.events
            )
        )


@dataclass
class Sample:
    """Masks for each draw and each population contributing to a statistic."""

    frame: pd.DataFrame
    domains: tuple
    recipients: tuple

    @classmethod
    def from_population(cls, pop):
        frame = pop.frame
        _require(not frame.family_unit_id.isna().any(), "family missing")
        if not pop.projection:
            _require(frame.person_id.is_unique, "repeated headline person")
            everyone = (np.ones(len(frame), bool),)
            return cls(frame, everyone, everyone)
        normalized = profile._normalize(frame, pop.config)
        masks = profile._membership_masks(
            normalized, pop.config.membership_basis
        )
        draws = [normalized.draw == d for d in pop.config.draw_indices]
        return cls(
            frame,
            tuple(draw & m for draw in draws for m in masks),
            tuple(draw & (masks[0] | masks[1]) for draw in draws),
        )

    def counts(self, mask):
        result = []
        for domain in self.domains:
            selected = domain & mask
            events = tuple(
                int((selected & self.frame[name].to_numpy()).sum())
                for name in ("poor_baseline", "poor_reform")
                if name in self.frame
            )
            result.append(
                Counts(
                    int(selected.sum()),
                    self.frame.family_unit_id[selected].nunique(),
                    events,
                )
            )
        return tuple(result)

    def share(self, mask):
        values = []
        suppress_share = False
        weights = self.frame.weight.to_numpy()
        for domain in self.recipients:
            selected = domain & mask
            n = selected.sum()
            if 0 < n < 100:
                suppress_share = True
            _require(weights[domain].sum() > 0, "empty population")
            values.append(weights[selected].sum() / weights[domain].sum())
        mean = float(np.mean(values))
        return (FEW if suppress_share else round(100 * mean)), mean


@dataclass(frozen=True)
class Estimate:
    statistic: str
    value: float | None
    spread: float | None
    gap: float | None


@dataclass
class Cell:
    key: str
    counts: tuple[Counts, ...]
    estimates: tuple[Estimate, ...]
    mask: np.ndarray | None = None

    @property
    def n(self):
        return min(count.people for count in self.counts)


@dataclass
class Block:
    table: str
    group: str
    option: str
    cells: list[Cell]
    left_out: dict
    low_coverage: bool = False
    # Who is behind each share in left_out.
    lines: dict | None = None

    @property
    def copied(self):
        return self.option == MAIN and self.group in COPIED


def _single(items, **criteria):
    found = [
        item
        for item in items
        if all(item[k] == v for k, v in criteria.items())
    ]
    _require(len(found) == 1, "missing or repeated cell")
    return found[0]


def _check_age(tabulation, row, cell):
    original = _single(tabulation["groups"], lower=row.lower, upper=row.upper)
    for statistic in PROJECTION_STATS:
        result = cell.statistic(statistic)
        info = result.uncertainty
        summary = {
            name: info[name]
            for name in (
                "per_draw",
                "sample_sd",
                "n_draws",
                "n_defined_draws",
                "undefined_draws",
                "floor",
            )
        }
        summary.update(defined=result.defined, mean=result.value)
        common.assert_exact_cells(original[statistic], summary)
    for scenario in ("base", "reform"):
        for count, key in (("n", "unweighted"), ("weight", "weighted")):
            common.assert_exact_cells(
                [c[f"{count}_{scenario}"] for c in original["cells"]],
                cell.counts[f"{key}_n_{scenario}_per_draw"],
            )
    common.assert_exact_cells(
        [c["n_alternative"] for c in original["cells"]],
        cell.statistic(gb.MEAN_OF_INDIVIDUAL_RATIOS).uncertainty[
            "unweighted_n_per_draw"
        ],
    )


def _check_poverty(pop, key, cell, mask):
    name = key.replace("female", "women").replace("male", "men")
    original = _single(
        pop.tabulation["cells"], cell="all" if key == TOTAL else name
    )
    counts = dict(
        n_observations=cell.counts["unweighted_n"],
        n_persons=pop.frame.person_id[mask].nunique(),
        n_family_units=pop.frame.family_unit_id[mask].nunique(),
        weight_total=cell.counts["weighted_n"],
    )
    common.assert_exact_cells({k: original[k] for k in counts}, counts)
    for stat, field in (
        *POVERTY_STATS.values(),
        (gb.POVERTY_RATE_CHANGE, "delta"),
    ):
        result = cell.statistic(stat)
        common.assert_exact_cells(original["defined"], result.defined)
        common.assert_exact_cells(
            original["floor"][field], result.uncertainty["floor"]
        )
        if result.defined:
            common.assert_exact_cells(original[field], result.value)
            common.assert_exact_cells(
                original["design_se"][field], result.uncertainty["design_se"]
            )


def _estimate(stat):
    info = stat.uncertainty
    if "sample_sd" in info:
        spread = info["sample_sd"]
    else:
        spread = (info["design_se"] or {}).get("se")
    return Estimate(stat.statistic, stat.value, spread, info["floor"]["mean"])


def minimum_blocks(document, register):
    tabulation = document["rows"]["MS0"]["tabulation"]
    source = tabulation["cells"]
    table = register.tables[T6]
    blocks = []
    for group, keys in (
        (TOTAL, [TOTAL]),
        (
            table.groups[0],
            [r.key for r in register.groups[table.groups[0]].rows],
        ),
    ):
        cells = []
        for key in keys:
            counts, estimates = [], []
            for column in table.columns:
                option = column.option
                item = _single(
                    source, option=option, row="all" if key == TOTAL else key
                )
                if item["defined"]:
                    counts.append(
                        Counts(
                            item["unweighted_n"],
                            None,
                            (item["unweighted_receiving"],),
                        )
                    )
                    estimates.append(
                        Estimate(
                            f"option_{option}",
                            item["share_percent"],
                            item["design_se"]["se"],
                            item["floor"]["mean"],
                        )
                    )
                else:
                    counts.append(Counts(0, None, (0,)))
                    estimates.append(
                        Estimate(f"option_{option}", None, None, None)
                    )
            cells.append(Cell(key, tuple(counts), tuple(estimates)))
        shares = {}
        if group != TOTAL:
            counts = tabulation["n_column"]
            missing = counts["all"]["unweighted"] - sum(
                counts[key]["unweighted"] for key in keys
            )
            total = counts["all"]["weighted"]
            _require(
                missing >= 0 and total > 0, "inconsistent minimum population"
            )
            left = total - sum(counts[key]["weighted"] for key in keys)
            shares["all left out"] = (
                FEW if 0 < missing < 100 else round(100 * left / total)
            )
        blocks.append(Block(T6, group, MAIN, cells, shares))
    return blocks


def _left_out(group, assignment, builder, option, sample):
    """The people whom each case leaves out, and everybody left out."""
    masks = {}
    if group in (SHARED, COUPLE):
        key = builder.pop.key[0]
        values = builder.pool(option).set_index(key).loc[sample.frame[key]]
        for case in CASES:
            excludes = option != OWN_ONLY or case in OWN_ONLY_EXCLUSIONS
            masks[case] = values[case].to_numpy(bool) & excludes
    return masks | {"all left out": assignment.unclassified_mask(group)}


def _coverage(group, assignment, builder, option, sample):
    if group == TOTAL:
        return {}, False
    masks = _left_out(group, assignment, builder, option, sample)
    missing = masks["all left out"]
    shares = {name: sample.share(mask)[0] for name, mask in masks.items()}
    if group in (SHARED, COUPLE):
        pop = builder.pop
        explained = np.logical_or.reduce([masks[case] for case in CASES])
        if not pop.projection:
            explained |= sample.frame.sex.isna().to_numpy()
            if option == APART:
                explained |= pop.separated
        _require(
            not (missing & ~explained).any(), "unexplained shared exclusion"
        )
    _, fraction = sample.share(missing)
    low = builder.register.groups[group].kind == "fifth" and fraction > 0.5
    return shares, low


def _groups(register, table):
    spec = register.tables[table]
    return ((TOTAL,) if spec.total_label else ()) + spec.groups


def _rows(register, group):
    if group == TOTAL:
        return {TOTAL: None}
    return {r.key: r for r in register.groups[group].rows}


@dataclass
class Results:
    settings: dict
    blocks: list[Block]
    sample: Sample | None
    omitted: dict
    years: tuple = ()


def tabulate(pop, settings, register, *, registration_pointer=None):
    builder = Assignments(register, pop)
    sample = Sample.from_population(pop)
    args = dict(
        data_provenance=pop.tabulation["data_provenance"],
        registration_pointer=registration_pointer,
        labels=tuple(pop.tabulation["labels"]) + common.POST_HOC_LABELS,
        post_hoc_labels=common.POST_HOC_LABELS,
    )
    if pop.projection:
        omitted = {
            "DM_BU_22_62_SHARED": "No earnings after 2010 in the opening careers."
        }
        years = ()
    else:
        omitted = {
            "LFE_POSITIVE_COVERED_EARNINGS": "No covered earnings history."
        }
        years = tuple(sorted(map(int, pop.frame.income_year.unique())))
    blocks = []
    for option in (MAIN, *ALTERNATIVES):
        if option == APART and not pop.projection:
            if pop.separated is None:
                omitted[APART] = (
                    "Cannot distinguish separation for all married observations."
                )
                continue
            if not pop.separated.any():
                omitted[APART] = "No change in membership."
                continue
        for table in settings["tables"]:
            groups = _groups(register, table)
            if option != MAIN:
                groups = [
                    g
                    for g in groups
                    if g in ALTERNATIVES[option]
                    or (option == APART and g.startswith("boomers_"))
                ]
            if not groups:
                continue
            assignment = builder.assign(table, option)
            if pop.projection:
                result = gb.tabulate_projection_breakdown(
                    pop.frame, assignment, config=pop.config, **args
                )
                statistics = PROJECTION_STATS
            else:
                result = gb.tabulate_poverty_breakdown(
                    pop.frame,
                    assignment,
                    design=pop.design,
                    id_column="observation_id",
                    floor_seeds=pop.tabulation["config"]["floor_seeds"],
                    **args,
                )
                statistics = (POVERTY_STATS[table][0],)
            for group in groups:
                cells = []
                for key, row in _rows(register, group).items():
                    mask = assignment.mask(group, key)
                    cell = result.cell(group, key)
                    if option == MAIN and group in COPIED:
                        if pop.projection:
                            _check_age(pop.tabulation, row, cell)
                        else:
                            _check_poverty(pop, key, cell, mask)
                    estimates = tuple(
                        _estimate(cell.statistic(s)) for s in statistics
                    )
                    cells.append(
                        Cell(key, sample.counts(mask), estimates, mask)
                    )
                about = group, assignment, builder, option, sample
                shares, low = _coverage(*about)
                lines = _left_out(*about)
                blocks.append(
                    Block(table, group, option, cells, shares, low, lines)
                )
    return Results(settings, blocks, sample, omitted, years)


def _small(cell):
    return any(c.small() for c in cell.counts) or any(
        e.value is None for e in cell.estimates
    )


def _combined(cells, sample):
    if sample is not None:
        return sample.counts(
            np.logical_or.reduce([cell.mask for cell in cells])
        )
    # Table 6 gives counts only, and its sex rows are disjoint.
    return tuple(
        Counts(
            sum(c.people for c in counts),
            None,
            tuple(map(sum, zip(*(c.events for c in counts), strict=True))),
        )
        for counts in zip(*(cell.counts for cell in cells), strict=True)
    )


def _without_row(block):
    """Everybody whom the group leaves out, as one more cell."""
    masks = [cell.mask for cell in block.cells]
    return Cell("", (), (), ~np.logical_or.reduce(masks))


def _hidden_rows(blocks, sample):
    """Suppress the same row keys in every retained table and option."""
    keys = [cell.key for cell in blocks[0].cells]
    for block in blocks:
        _require([c.key for c in block.cells] == keys, "inconsistent groups")
    hidden = {c.key for b in blocks for c in b.cells if _small(c)}
    # Each fifth has a fifth of the weight. So beside the total, all five show
    # the people without one. If those fail a limit, a fifth goes too.
    fifths = blocks[0].group in (OWN, COUPLE)
    few = fifths and any(
        _unsafe_difference(sample, _without_row(b).mask) for b in blocks
    )
    needed = 2 if hidden else int(few)

    def safe(block):
        rows = [c for c in block.cells if c.key in hidden]
        groups = [rows]
        if few:
            groups.append([*rows, _without_row(block)])
        return not any(
            c.small() for group in groups for c in _combined(group, sample)
        )

    order = sorted(
        keys,
        key=lambda key: min(
            c.n for b in blocks for c in b.cells if c.key == key
        ),
    )
    for key in order:
        if not needed or (len(hidden) >= needed and all(map(safe, blocks))):
            break
        hidden.add(key)
        if len(hidden) * 2 > len(keys):
            break
    return set(keys) if len(hidden) * 2 > len(keys) else hidden


def _changes(before, after, *, together=False):
    """Yield leavers and joiners separately in every corresponding row.

    With ``together``, do it for every set of two rows or more instead.
    """
    _require(before.keys() == after.keys(), "missing alternative table")
    for table, block in after.items():
        rows = list(zip(before[table].cells, block.cells, strict=True))
        _require(
            all(old.key == new.key for old, new in rows),
            "mismatched alternatives",
        )
        sizes = range(2, len(rows) + 1) if together else (1,)
        for some in chain.from_iterable(combinations(rows, n) for n in sizes):
            old, new = (
                np.logical_or.reduce([cell.mask for cell in side])
                for side in zip(*some, strict=True)
            )
            for mask in (old & ~new, new & ~old):
                if mask.any():
                    yield mask


def _unsafe_difference(sample, mask):
    return any(c.people and c.small() for c in sample.counts(mask))


def hide(blocks, sample=None):
    """Settle alternatives for one group before marking any of its rows."""
    options = {}
    for block in blocks:
        tables = options.setdefault(block.option, {})
        _require(block.table not in tables, "duplicate group")
        tables[block.table] = block
    _require(options.keys() <= {MAIN, *ALTERNATIVES}, "unknown option")
    kept = [options[MAIN]]
    dropped = {}
    for name in ALTERNATIVES:
        if name not in options:
            continue
        candidate = options[name]
        unsafe = [
            mask
            for previous in kept
            for mask in _changes(previous, candidate)
            if _unsafe_difference(sample, mask)
        ]
        # Printed rows add up. So a few who move between sets of rows, or
        # gain or lose a row altogether, would show too.
        if unsafe or any(
            _unsafe_difference(sample, mask)
            for previous in kept
            for mask in _changes(previous, candidate, together=True)
        ):
            dropped[name] = unsafe
        else:
            kept.append(candidate)
    retained = [block for tables in kept for block in tables.values()]
    return _hidden_rows(retained, sample), dropped


def _withhold(blocks, sample):
    """Name the shares left out that show a small group beside the others.

    Whoever is behind one share can lie within another's people, or within
    everybody. Then the difference is a share too, and so on from there.
    And the cases add up to more than everybody left out, by the people who
    meet several.
    """
    everybody = np.logical_or.reduce(sample.recipients)
    lines = {
        (block.group, block.option, name): mask & everybody
        for block in blocks
        for name, mask in (block.lines or {}).items()
    }
    # People behind the same shares are of one kind.
    masks = np.stack([everybody, *lines.values()])
    kinds = np.unique(masks, axis=1, return_inverse=True)[1].reshape(-1)

    def count(mask):
        return np.bincount(kinds[mask], minlength=kinds.max() + 1)

    people = np.stack([count(draw) for draw in sample.recipients])
    # How often each share counts a person of each kind.
    times = {line: (count(mask) > 0) * 1 for line, mask in lines.items()}
    everyone = (count(everybody) > 0) * 1

    def small(share):
        n = people @ share
        return ((n > 0) & (n < 100)).any()

    known, withheld = {everyone.tobytes(): everyone}, set()

    def learn(share):
        """Add a share and all that it shows, unless some of it is small."""
        nonlocal known
        new, found = [share], dict(known)
        while new:
            share = new.pop()
            if share.tobytes() in found:
                continue
            gaps = share - np.stack(list(found.values()))
            within = (gaps >= 0).all(axis=1) | (gaps <= 0).all(axis=1)
            new.extend(abs(gaps[within]))
            found[share.tobytes()] = share
        if any(small(found[key]) for key in found.keys() - known.keys()):
            return False
        known = found
        return True

    # The shares of everybody left out come before the cases.
    for line in sorted(lines, key=lambda line: line[-1] in CASES):
        if not small(times[line]) and not learn(times[line]):
            withheld.add(line)
    for block in blocks:
        ours = [
            line
            for line, share in times.items()
            if line[:2] == (block.group, block.option) and share.any()
        ]
        # Unless every line prints a number, the sum tells nothing.
        if any(line in withheld or small(times[line]) for line in ours):
            continue
        cases = [line for line in ours if line[-1] in CASES]
        more = sum(times[n] if n in cases else -times[n] for n in ours)
        if cases and (more >= 0).all() and not learn(more):
            # OWN_ONLY can still print the cases that it leaves out too.
            kept = [n for n in cases if n[-1] not in OWN_ONLY_EXCLUSIONS]
            withheld.add((kept or cases)[-1])
    # A case without a number has 1 to 99 people, or at least 100 if it's
    # withheld. The share of everybody left out may not say more than that.
    for last in [n for n in lines if n[-1] not in CASES]:
        if small(times[last]):
            continue
        cases = [n for n in lines if n[:2] == last[:2] and n != last]
        few = [n for n in cases if small(times[n])]
        if not withheld.isdisjoint(cases):
            # Up to 99 others can be left out only if there are 199 in all.
            shows = people @ times[last] < 199
        elif few:
            # Each of the few can be one person, if the others have 99 each.
            printed = sum(times[n] for n in cases if n not in few)
            shows = people @ (times[last] - printed) > 99 * len(few) - 98
        else:
            continue
        if shows.any():
            withheld.add(last)
    return frozenset(withheld)


@dataclass
class Marks:
    hidden: dict
    # Each dropped (group, option) retains its unsafe differences for rank tests.
    dropped: dict
    withheld: frozenset = frozenset()


def suppress(results):
    grouped = {}
    for block in results.blocks:
        grouped.setdefault(block.group, []).append(block)
    hidden, dropped = {}, {}
    for group, blocks in grouped.items():
        hidden[group], unsafe = hide(blocks, results.sample)
        for name, masks in unsafe.items():
            dropped[group, name] = masks
    if results.sample is None:
        return Marks(hidden, dropped)
    # The two projections share their people. So an option that this file
    # drops still counts there, because the other file may print it.
    counted = [
        b
        for b in results.blocks
        if b.table == FIG3 or (b.group, b.option) not in dropped
    ]
    return Marks(hidden, dropped, _withhold(counted, results.sample))


def _round(value, places):
    return None if value is None else round(float(value), places)


def _public_block(block, hidden, register, withheld=()):
    group = block.group
    rows_out = []
    labels = _rows(register, group)
    for cell in block.cells:
        label = (
            register.tables[block.table].total_label
            if group == TOTAL
            else labels[cell.key].label
        )
        row = dict(key=cell.key, label=label)
        if cell.key in hidden:
            row["reason"] = "suppressed"
        else:
            row["people"] = round(cell.n / 50) * 50
            spread = "draw_sd" if block.table in (FIG2, FIG3) else "design_se"
            row["results"] = {
                e.statistic: {
                    "percent": _round(e.value, 1),
                    spread: _round(e.spread, 2),
                    "half_sample_gap": _round(e.gap, 2),
                }
                for e in cell.estimates
            }
        rows_out.append(row)
    item = dict(
        group=group,
        option=block.option,
        rows=rows_out,
        labels=[BLIND] if block.copied else list(common.POST_HOC_LABELS),
        left_out_percent={
            name: (
                WITHHELD if (group, block.option, name) in withheld else share
            )
            for name, share in block.left_out.items()
        },
    )
    if group in (SHARED, OWN, COUPLE):
        divisor = ALL if block.option == ALL else "COVERED_AGES"
        item["departure"] = (
            f"{divisor} departs from the report's complete 41-year definition."
        )
        if group != OWN:
            item["missing_spouse"] = (
                OWN_ONLY if block.option == OWN_ONLY else "NOT_COMPUTED"
            )
        if block.low_coverage:
            item["warning"] = (
                "Under half get a fifth by weight. Draw no conclusion."
            )
    return item


_LIMITS = {
    "cola": "Losses by earnings fifth apply to this cohort. This post hoc exercise does not estimate national effects.",
    "fra68": "Losses by earnings fifth apply to this cohort. Differences cannot identify which model is wrong.",
    "uniform_cut": "Compare poverty at 67 and changes in these data. New rows use model definitions. Small headline counts are withheld.",
    "minimum_benefit": "Restates the blind test's shares. The three-year gap and the meaning of receiving a minimum limit comparisons. Family counts unavailable.",
}


def public_document(results, marks, register, *, registration=None):
    """Construct the only released fields, without exporting tabulator records."""
    settings = results.settings
    test = settings["test"]
    tables = {}
    for table in settings["tables"]:
        blocks = [
            _public_block(b, marks.hidden[b.group], register, marks.withheld)
            for b in results.blocks
            if b.table == table and (b.group, b.option) not in marks.dropped
        ]
        entry = dict(
            caption=register.tables[table].caption,
            timing=timing(settings, results.years),
            groups=blocks,
            not_printed={},
        )
        for group, name in marks.dropped:
            if group in register.tables[table].groups:
                entry["not_printed"].setdefault(group, {})[name] = DROPPED
        if not any("results" in row for b in blocks for row in b["rows"]):
            entry["reason"] = "too few people"
        tables[table] = entry
    document = dict(
        test=test,
        row=settings["row"],
        register_sha256=register.sha256,
        labels=list(common.POST_HOC_LABELS),
        registration=dict(registration) if registration else None,
        parent_sha256=settings["parent_sha256"],
        environment_sha256=settings["environment_sha256"],
        published=settings["published"],
        inputs={k: dict(v) for k, v in settings["inputs"].items()},
        # The note under each table gives the start years with their kind.
        **{
            name: {
                k: v for k, v in settings[name].items() if k != "start_year"
            }
            for name in ("report", "model")
        },
        people=(
            "People is the smallest count in any draw and under either policy, "
            "to the nearest 50. This includes the count receiving benefits "
            "under both policies for the mean of individual changes."
            if test in PROJECTIONS
            else "People is the count, to the nearest 50."
        ),
        small_groups=(
            "We first decide which alternatives can be printed, and only then "
            "hide small rows. An alternative that isn't printed hides no row."
        ),
        interpretation=_LIMITS[test],
        uncertainty=(
            "Draw SD measures simulation variation only."
            if test in PROJECTIONS
            else "Survey-design standard error."
        )
        + " Half-sample gaps are unscaled mean absolute differences.",
        tables=tables,
        not_computed=dict(results.omitted),
        closed=[
            dict(
                table=row.table,
                status=row.status,
                reason=row.reason,
                needs=row.needs,
            )
            for row in register.not_covered
        ],
        other_tables=CLOSED,
    )
    if test == "minimum_benefit":
        document["receiving"] = next(
            q.text
            for q in register.tables[T6].quotes
            if "is not equivalent" in q.text
        )
    else:
        document["choices"] = {
            k: CHOICES[k]
            for t in settings["tables"]
            for g in register.tables[t].groups
            for k in register.groups[g].choices
        }
        document["earnings"] = (
            "Lowest fifth first. Covered ages use own records at ages 22–62. "
            "A missing marriage history always excludes shared earnings. "
            "Case shares overlap, but a missing wage index counts only people "
            "whom no other case leaves out in that option. "
            "Pay for 1993 and later years, and for wives also 1992, leaves "
            "out what people earn from their own unincorporated business or "
            "farm. A year with a loss counts as a year without pay. "
            "We take marital status from the dates of a person's "
            "marriages. A marriage without a reported end goes on, also after "
            "the person's last report. Between marriages, the person is "
            "widowed or divorced. If a marriage lacks a date, or nobody knows "
            "how it ended, the status can be unknown in years that no dated "
            "marriage covers."
        )
        if test in PROJECTIONS:
            document["earnings"] += (
                " A record starts no earlier than 1968 and age 22. A year is "
                "on it if our survey data give the person's pay for that year, "
                "even if that's zero. From 1997 on, the survey skips every "
                "other year. A skipped year gets the average of the pay in the "
                "year before and the year after it, or the pay of the one that "
                "we have. No other year is on record, so the main option "
                "leaves it out and doesn't take it for zero pay. A spouse's "
                "record works the same way."
            )
        printed = {b["option"] for t in tables.values() for b in t["groups"]}
        if ALL in printed:
            gaps = (
                "or above it if a filled-in year is too high"
                if test in PROJECTIONS
                else "but never above it"
            )
            document["earnings"] += (
                " All ages: the average is over all 41 years from age 22 to 62. "
                "A year that the person has no earnings record for counts as "
                "zero. The spouse's pay in that year counts as zero too, even "
                "if the spouse's own record has some. So a person with gaps "
                f"can come out below their true average, {gaps}. "
                "The people are the same as in the main option."
            )
            if test in PROJECTIONS:
                last = settings["inputs"]["Earnings through 2010"]["latest"]
                document[
                    "earnings"
                ] += f" Every year after {last} counts as zero."
            document["earnings"] += (
                " We work it out as the main option's average, times the "
                "years on record, divided by 41."
            )
        if OWN_ONLY in printed:
            document["earnings"] += (
                " OWN_ONLY keeps own pay for unknown status or unavailable "
                "spouse, half for a missing year in an existing spouse record."
            )
        if test == "uniform_cut":
            document["labor_force"] = (
                "Ages 22–62, at least 50 percent observed under OBSERVED_SHARE."
            )
            document["marriage"] = (
                "Separated counted as married. The finished test leaves out "
                "people whose sex isn't on record. If there were any, they "
                "would be in Total only."
            )
    return document


def _check_span(known, targets):
    """Test the effect of appending each private membership vector on rank."""
    if not known or not targets:
        return
    basis = np.unique(np.stack(known), axis=0).astype(float)
    rank = np.linalg.matrix_rank(basis)
    for vector in np.unique(np.stack(targets), axis=0):
        if vector.any():
            _require(
                np.linalg.matrix_rank(np.vstack((basis, vector))) > rank,
                "reconstructible membership",
            )


def check_public(document, results, register, *, registration=None):
    """Check every published field, coverage, count and linear disclosure."""
    marks = suppress(results)
    # A fresh allowlisted projection also rejects extra fields nested in a cell.
    common.assert_exact_cells(
        public_document(results, marks, register, registration=registration),
        document,
    )
    known, small_rows, targets = [], [], []
    _require(
        set(document["tables"]) == set(results.settings["tables"]),
        "table coverage",
    )
    for table, item in document["tables"].items():
        _require(
            item.keys()
            <= {"groups", "caption", "timing", "reason", "not_printed"},
            "unexpected table field",
        )
        withheld = item["not_printed"]
        expected_drops = {
            (group, name)
            for group, name in marks.dropped
            if group in register.tables[table].groups
        }
        _require(
            set(withheld) == {g for g, _ in expected_drops}
            and all(
                names
                == {name: DROPPED for g, name in expected_drops if g == group}
                for group, names in withheld.items()
            ),
            "unexpected alternative disclosure",
        )
        groups = [b for b in item["groups"] if b["option"] == MAIN]
        _require(
            [b["group"] for b in groups] == list(_groups(register, table)),
            "missing group",
        )
        for block in item["groups"]:
            _require(
                block.keys()
                <= {
                    "group",
                    "option",
                    "rows",
                    "labels",
                    "left_out_percent",
                    "departure",
                    "missing_spouse",
                    "warning",
                },
                "unexpected group field",
            )
            _require(
                block["left_out_percent"].keys() <= {*CASES, "all left out"},
                "unexpected case",
            )
            group = block["group"]
            _require(
                (group, block["option"]) not in marks.dropped, "dropped option"
            )
            expected = _rows(register, group)
            _require(
                [row["key"] for row in block["rows"]] == list(expected),
                "row coverage",
            )
            for row in block["rows"]:
                _require(
                    row.keys()
                    <= {"key", "label", "reason", "people", "results"},
                    "unexpected row field",
                )
                _require(
                    ("results" in row) != ("reason" in row), "incomplete row"
                )
                if "results" in row:
                    _require(row["people"] % 50 == 0, "unrounded count")
                    if table == T6:
                        columns = {
                            f"option_{c.option}"
                            for c in register.tables[table].columns
                        }
                    elif table in POVERTY_STATS:
                        columns = {POVERTY_STATS[table][0]}
                    else:
                        columns = set(PROJECTION_STATS)
                    _require(
                        row["results"].keys() == columns, "column coverage"
                    )
                    spread = (
                        "draw_sd" if table in (FIG2, FIG3) else "design_se"
                    )
                    for result in row["results"].values():
                        _require(
                            result.keys()
                            == {"percent", spread, "half_sample_gap"},
                            "unexpected statistic",
                        )
                        for key, value in result.items():
                            _require(
                                value
                                == _round(value, 1 if key == "percent" else 2),
                                "unrounded result",
                            )
    copied = {
        (b.group, c.key): c.mask
        for b in results.blocks
        if b.copied
        for c in b.cells
    }
    for block in results.blocks:
        if (block.group, block.option) in marks.dropped:
            continue
        for cell in block.cells:
            shown = cell.key not in marks.hidden[block.group]
            counts = (
                cell.counts
                if results.sample is None
                else results.sample.counts(cell.mask)
            )
            small = any(c.small() for c in counts)
            if shown:
                _require(not small, "small cell")
            if results.sample is not None:
                if shown or block.copied:
                    known.append(cell.mask)
                elif small and not np.array_equal(
                    cell.mask, copied.get((block.group, cell.key))
                ):
                    small_rows.append(cell.mask)
    for differences in marks.dropped.values():
        targets.extend(differences)
    if results.sample is not None:
        for domain in np.unique(np.stack(results.sample.domains), axis=0):
            # A row needs protection only in the draws in which it's small.
            draw = replace(results.sample, domains=(domain,))
            rows_here = [m for m in small_rows if _unsafe_difference(draw, m)]
            _check_span(
                [m[domain] for m in known],
                [m[domain] for m in targets + rows_here],
            )
