"""Registered, report-only breakdowns of four completed policy tests.

Keep the opening ranking pool separate from the observation rows. Membership
masks, exact comparisons and counts stay in memory. ``BREAKDOWNS`` fixes the
tables of the public file, and ``choose`` picks each one's rows from counts of
people alone. The file has rounded numbers only.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
from contextlib import contextmanager
from dataclasses import dataclass, replace
from itertools import chain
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
GENDER = "boomers_gender"
MARITAL = "boomers_marital"
RACE = "boomers_race"
RECEIVING = "minimum_benefit_sex"
TOTAL = "total"
COPIED = {
    AGE,
    TOTAL,
    GENDER,
    MARITAL,
    "boomers_gender_marital",
    RECEIVING,
}
PROJECTIONS = ("cola", "fra68")
PROJECTION_YEAR = 2030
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
BLIND = "from the blind test"
POST_HOC = "post hoc"
CLOSED = "Any table not named here is closed too."
PROJECTION_STATS = (gb.RATIO_OF_SCENARIO_MEANS, gb.MEAN_OF_INDIVIDUAL_RATIOS)
POVERTY_STATS = {
    T19: (gb.POVERTY_RATE_CURRENT_LAW, "baseline_rate"),
    T21: (gb.POVERTY_RATE_PROPOSAL, "reform_rate"),
}
# People without a group are one more part of a breakdown, after its rows.
WITHOUT = -1


@dataclass(frozen=True)
class Row:
    """A row that a file can print, with the first step's rows in it."""

    label: str
    parts: tuple[int, ...]
    source: str


@dataclass(frozen=True)
class Breakdown:
    """One line of the fixed table of breakdowns.

    Each step gives its labels, and how many rows of the first step each one
    holds. They're neighbors, in the order of the register.
    """

    name: str
    group: str
    steps: tuple[dict[str, int], ...]
    # The name of the people without a group, and the row that they join.
    without: str | None = None
    joins: int | None = None

    def rows(self, apart=False):
        """The rows of every step.

        The people without a group are the last row if they're ``apart``.
        Otherwise the label of the row that they join names them.
        """
        for step in self.steps:
            rows, start = [], 0
            for label, count in step.items():
                parts = tuple(range(start, start + count))
                start += count
                copied = self.group in COPIED and count == 1
                if not apart and self.joins in parts:
                    label = f"{label}, or {self.without}"
                    parts, copied = (*parts, WITHOUT), False
                # The blind test's file also has a row for everybody.
                copied |= self.group == RECEIVING
                rows.append(Row(label, parts, BLIND if copied else POST_HOC))
            if apart:
                label = self.without[0].upper() + self.without[1:]
                rows.append(Row(label, (WITHOUT,), POST_HOC))
            yield rows

    def possible(self):
        """Every list of rows that a file can print for this breakdown."""
        for apart in (False, True)[: 2 if self.without else 1]:
            yield from self.rows(apart)


_FIFTHS = (
    {
        "Lowest fifth": 1,
        "Second fifth": 1,
        "Middle fifth": 1,
        "Fourth fifth": 1,
        "Highest fifth": 1,
    },
    {"Lowest two fifths": 2, "Middle fifth": 1, "Highest two fifths": 2},
    {"Lowest two fifths": 2, "Highest three fifths": 3},
)
_BOOMERS = (
    Breakdown("Sex", GENDER, ({"Women": 1, "Men": 1},)),
    Breakdown(
        "Marital status",
        MARITAL,
        (
            {"Married": 1, "Widowed": 1, "Divorced": 1, "Never married": 1},
            {"Married": 1, "Widowed": 1, "Divorced or never married": 2},
            {"Married": 1, "Not married": 3},
        ),
        "not known",
        3,
    ),
    Breakdown(
        "Race and ethnicity",
        RACE,
        (
            {"White": 1, "Black": 1, "Hispanic": 1, "Other": 1},
            {"White": 1, "Black": 1, "Hispanic or other": 2},
            {"White": 1, "Black, Hispanic or other": 3},
        ),
        "no answer",
        3,
    ),
    Breakdown(
        "Years of schooling",
        EDUCATION,
        (
            {"0–11": 1, "12–15": 1, "16+": 1},
            {"0–11": 1, "12+": 2},
            {"0–15": 2, "16+": 1},
        ),
        "no answer",
        1,
    ),
    Breakdown(
        "Years in the labor force",
        LABOR,
        (
            {"Under 20": 1, "20–29": 1, "30–34": 1, "35+": 1},
            {"Under 30": 2, "30–34": 1, "35+": 1},
            {"Under 30": 2, "30+": 2},
        ),
        "record too short",
        1,
    ),
    Breakdown("Own earnings", OWN, _FIFTHS, "no fifth", 2),
)
# Everything that a file prints, table by table, in this order.
BREAKDOWNS = {
    FIG2: (
        Breakdown(
            "Age in 2030",
            AGE,
            (
                {"50–61": 1, "62–64": 1, "65–69": 1, "70–79": 1, "80+": 1},
                {"50–64": 2, "65–69": 1, "70–79": 1, "80+": 1},
                {"50–64": 2, "65+": 3},
            ),
        ),
    ),
    FIG3: (Breakdown("Shared earnings", SHARED, _FIFTHS, "no fifth", 2),),
    T19: _BOOMERS,
    T21: _BOOMERS,
    T6: (Breakdown("Sex", RECEIVING, ({"Men": 1, "Women": 1}, {"All": 2})),),
}
# Each table's results, in this order.
COLUMNS = {
    FIG2: PROJECTION_STATS,
    FIG3: PROJECTION_STATS,
    T19: (gb.POVERTY_RATE_CURRENT_LAW,),
    T21: (gb.POVERTY_RATE_PROPOSAL,),
    T6: ("option_3", "option_2", "option_5", "option_4"),
}
NOT_PRINTED = (
    "Not printed: too few people or cases in a row, even after merging."
)
NOT_AVAILABLE = "not available"
UNDER_HALF = "Under half of the people have a fifth. We draw no conclusion."
LEFT_OUT = (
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
)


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


def averages(careers, persons, params, marriages):
    """One own and shared average per person, with overlapping case flags."""
    episodes, history_ids = marriages
    conventions = lm.ReportEarningsConventions(
        divisor=lm.AverageDivisor.COVERED_AGES,
        missing_spouse=lm.MissingSpousePolicy.NOT_COMPUTED,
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
    # The last case counts only people whom no other one leaves out.
    others = out[list(CASES[:-1])].any(axis=1)
    out[CASES[-1]] = missing_index(shared) & ~others
    excluded = out[list(CASES)].any(axis=1)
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


def _averaged(pop):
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
        values = averages(
            careers,
            part[["person_id", "birth_year"]].drop_duplicates(),
            pop.params,
            pop.marriages,
        )
        frames.append(uniform_cut._join(part, values, "person_id"))
    return pd.concat(frames, ignore_index=True)


def _choices(register, groups):
    return {c: CHOICES[c] for g in groups for c in register.groups[g].choices}


class Assignments:
    """Sort people into the report's rows, with one ranking for all tables."""

    def __init__(self, register, pop):
        self.register = register
        self.pop = pop
        self.averaged = None
        self.built = {}

    def pool(self):
        if self.averaged is None:
            self.averaged = _averaged(self.pop)
        return self.averaged

    def build(self, group):
        pop = self.pop
        if group not in self.built:
            choices = _choices(self.register, [group])
            if group == LABOR:
                item = sg.build_labor_force_years(
                    self.register,
                    group,
                    pop.pool,
                    pop.careers.rename(columns={"earnings": "total_earnings"}),
                    key=pop.key,
                    choices=choices,
                    rule=sg.YearsRule(22, 62, 50),
                )
            else:
                pool = self.pool()
                value = "own" if group == OWN else "shared"
                known = pool.weight.ge(0).all()
                if known and not pool.weight[pool[value].notna()].any():
                    # Everybody who has an average has a weight of zero.
                    # Wherever the cuts are, the lowest row then has no
                    # percent, and the breakdown isn't printed.
                    pool = pool.assign(weight=1.0)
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
            self.built[group] = item
        return self.built[group]

    def assign(self, table):
        groups = self.register.tables[table].groups
        return sg.assign_table(
            self.register,
            table,
            self.pop.frame,
            key=("draw", "person_id") if self.pop.projection else self.pop.key,
            choices=_choices(self.register, groups),
            built=[
                self.build(g)
                for g in groups
                if g == LABOR or self.register.groups[g].kind == "fifth"
            ],
        ).assignment


@dataclass(frozen=True)
class Counts:
    people: int
    families: int | None
    # In each column, the people who are poor or who receive the minimum.
    events: tuple = ()
    # Those who are poor only after the cut, and those only before it.
    moves: tuple = ()

    def small(self):
        few = (
            *self.events,
            *(self.people - value for value in self.events),
            *self.moves,
        )
        return (
            self.people < 100
            or (self.families is not None and self.families < 50)
            or any(0 < value < 10 for value in few)
        )

    def before_the_cut(self):
        """The same people as if Table 19 were the only one."""
        return replace(self, events=self.events[:1], moves=())


def _enough(counts):
    """Whether a row has enough people, families and cases in every draw."""
    return not any(c.small() for c in counts)


def choose(breakdown, counts):
    """The tables and the rows to print, or nothing, from counts alone.

    ``counts`` holds each possible row's counts by its parts, one for each
    draw and policy, or for each option.
    """
    tables = [t for t, items in BREAKDOWNS.items() if breakdown in items]
    first = 0
    if breakdown.without is None and any(c.people for c in counts[WITHOUT,]):
        # Only the finished test's own counts can include unknown sex.
        _require(breakdown.group == RECEIVING, "somebody has no age or sex")
        first = 1
    tries = [(tables, counts)]
    if T19 in tables:
        alone = {
            parts: [c.before_the_cut() for c in draws]
            for parts, draws in counts.items()
        }
        tries.append(([T19], alone))
    for shown, numbers in tries:
        apart = breakdown.without is not None and _enough(numbers[WITHOUT,])
        for step in list(breakdown.rows(apart))[first:]:
            if all(_enough(numbers[row.parts]) for row in step):
                return shown, step
    return None


@dataclass
class Sample:
    """Masks for each draw and each population contributing to a statistic.

    ``counted`` has everybody whom the test's main row counts, by draw.
    """

    frame: pd.DataFrame
    domains: tuple
    counted: tuple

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
        poor = [
            self.frame[name].to_numpy(bool)
            for name in ("poor_baseline", "poor_reform")
            if name in self.frame
        ]
        moves = []
        if poor:
            before, after = poor
            moves = [after & ~before, before & ~after]
        result = []
        for domain in self.domains:
            selected = domain & mask
            result.append(
                Counts(
                    int(selected.sum()),
                    self.frame.family_unit_id[selected].nunique(),
                    tuple(int((selected & flag).sum()) for flag in poor),
                    tuple(int((selected & flag).sum()) for flag in moves),
                )
            )
        return tuple(result)

    def under_half(self, lacking):
        """Whether under half of the people, by weight, have a fifth.

        Compare the people who have one with those who lack one, in each draw
        and then on average. A draw without any weight has no shares.
        """
        weights = self.frame.weight.to_numpy()
        leads = []
        for counted in self.counted:
            # These sums don't depend on the order of the people.
            without = math.fsum(weights[counted & lacking])
            having = math.fsum(weights[counted & ~lacking])
            if without + having > 0:
                leads.append((without - having) / (without + having))
        # Weights like 0.1 aren't exact, so a smaller lead is a tie.
        return math.fsum(leads) > 1e-12 * len(leads)


@dataclass(frozen=True)
class Estimate:
    statistic: str
    value: float | None
    spread: float | None
    gap: float | None


@dataclass
class Cell:
    """One printed row with its unrounded numbers and its people."""

    row: Row
    counts: tuple[Counts, ...]
    estimates: tuple[Estimate, ...]
    mask: np.ndarray | None = None


@dataclass
class Block:
    """One breakdown of one table. Without cells, it isn't printed."""

    table: str
    breakdown: Breakdown
    cells: list[Cell]
    under_half: bool = False


@dataclass
class Results:
    settings: dict
    blocks: list[Block]
    sample: Sample | None
    years: tuple = ()
    # Test 4 has no sample, only the finished test's own count of people.
    source: dict | None = None


def _blocks(settings, found, under_half=()):
    """Every breakdown of every table, with its cells if they're printed.

    ``found`` holds a breakdown's cells by table and group. A percent that
    can't be worked out closes the breakdown in every table.
    """
    closed = {
        group
        for (_, group), cells in found.items()
        if any(e.value is None for cell in cells for e in cell.estimates)
    }
    return [
        Block(
            table,
            breakdown,
            (
                []
                if breakdown.group in closed
                else found.get((table, breakdown.group), [])
            ),
            breakdown.group in under_half,
        )
        for table in settings["tables"]
        for breakdown in BREAKDOWNS[table]
    ]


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


def _minimum_cells(tabulation):
    """Table 6's cells by column and row, if all of their counts agree."""
    counted = tabulation["n_column"]
    people = {r: counted[r]["unweighted"] for r in ("men", "women", "all")}
    missing = people["all"] - people["men"] - people["women"]
    _require(
        min(missing, *people.values()) >= 0, "inconsistent minimum population"
    )
    cells = {}
    for column in COLUMNS[T6]:
        # The fewest and the most people who can receive the minimum.
        least, most = {}, {}
        for row, n in people.items():
            item = cells[column, row] = _single(
                tabulation["cells"],
                option=int(column.removeprefix("option_")),
                row=row,
            )
            least[row], most[row] = 0, n
            # A cell without a percent has no counts of its own.
            if item["defined"]:
                receiving = item["unweighted_receiving"]
                _require(
                    item["unweighted_n"] == n
                    and 0 <= receiving <= n
                    and counted[row]["weighted"] > 0,
                    "contradictory counts in a cell",
                )
                least[row] = most[row] = receiving
        _require(
            least["men"] + least["women"] <= most["all"]
            and least["all"] <= most["men"] + most["women"] + missing,
            "contradictory counts of who receives the minimum",
        )
    return cells


def minimum_results(document, settings):
    """Copy Table 6, and the finished test's own count of its people."""
    tabulation = document["rows"][settings["row"]]["tabulation"]
    cells = _minimum_cells(tabulation)
    source = {
        label: tabulation["n_column"][row]["unweighted"]
        for label, row in (("Men", "men"), ("Women", "women"), ("All", "all"))
    }
    missing = source["All"] - source["Men"] - source["Women"]

    def copy(row):
        counts, estimates = [], []
        for column in COLUMNS[T6]:
            item = cells[column, row]
            people = tabulation["n_column"][row]["unweighted"]
            receiving, numbers = 0, (None, None, None)
            if item["defined"]:
                people = item["unweighted_n"]
                receiving = item["unweighted_receiving"]
                numbers = (
                    item["share_percent"],
                    (item["design_se"] or {}).get("se"),
                    item["floor"]["mean"],
                )
            counts.append(Counts(people, None, (receiving,)))
            estimates.append(Estimate(column, *numbers))
        return tuple(counts), tuple(estimates)

    copied = {(0,): copy("men"), (1,): copy("women"), (0, 1): copy("all")}
    counts = {parts: numbers for parts, (numbers, _) in copied.items()}
    counts[WITHOUT,] = (Counts(missing, None),)
    (breakdown,) = BREAKDOWNS[T6]
    chosen = choose(breakdown, counts)
    found = {}
    if chosen:
        _, rows = chosen
        found[T6, breakdown.group] = [Cell(r, *copied[r.parts]) for r in rows]
    return Results(settings, _blocks(settings, found), None, source=source)


def _groups(register, table):
    spec = register.tables[table]
    return ((TOTAL,) if spec.total_label else ()) + spec.groups


def _rows(register, group):
    if group == TOTAL:
        return {TOTAL: None}
    return {r.key: r for r in register.groups[group].rows}


def _check_reasons(builder, frame, missing):
    """Refuse to go on if nothing explains why somebody has no fifth."""
    key = builder.pop.key[0]
    values = builder.pool().set_index(key).loc[frame[key]]
    explained = values[list(CASES)].to_numpy(bool).any(axis=1)
    _require(not (missing & ~explained).any(), "unexplained shared exclusion")


def _breakdown(pop, assignment, registration_pointer):
    """The numbers for every row of an assignment."""
    args = dict(
        data_provenance=pop.tabulation["data_provenance"],
        registration_pointer=registration_pointer,
        labels=tuple(pop.tabulation["labels"]) + common.POST_HOC_LABELS,
        post_hoc_labels=common.POST_HOC_LABELS,
    )
    if pop.projection:
        return gb.tabulate_projection_breakdown(
            pop.frame, assignment, config=pop.config, **args
        )
    return gb.tabulate_poverty_breakdown(
        pop.frame,
        assignment,
        design=pop.design,
        id_column="observation_id",
        floor_seeds=pop.tabulation["config"]["floor_seeds"],
        **args,
    )


def _members(row, parts):
    return np.logical_or.reduce([parts[i] for i in row.parts])


def _assign_rows(pop, sample, register, rows, parts):
    """Turn the chosen rows into an ordinary scheme of categories.

    Only people whom the test's main row counts get a category.
    """
    counted = np.logical_or.reduce(sample.counted)
    key = ("draw", "person_id") if pop.projection else pop.key
    frame = pop.frame[list(key)].copy()
    everybody = gb.Category(TOTAL, "Everybody")
    dimensions = [gb.Dimension(TOTAL, "Everybody", gb.TOTAL, (everybody,))]
    for breakdown, chosen in rows:
        group = breakdown.group
        codes = np.full(len(frame), None, dtype=object)
        categories = []
        for i, row in enumerate(chosen):
            name = f"row_{i}"
            codes[_members(row, parts[group]) & counted] = name
            categories.append(gb.Category(name, row.label, codes=(name,)))
        frame[group] = codes
        dimensions.append(
            gb.Dimension(
                group, breakdown.name, gb.CATEGORICAL, tuple(categories)
            )
        )
    scheme = gb.CategoryScheme(
        "printed_rows",
        "The rows of the public file",
        "Everybody whom the finished test's main row counts",
        tuple(dimensions),
        tuple(source.citation for source in register.sources.values()),
    )
    groups = [breakdown.group for breakdown, _ in rows]
    return gb.assign_groups(
        frame,
        scheme,
        {group: group for group in groups},
        key_columns=key,
        weight_column=None,
    )


def tabulate(pop, settings, register, *, registration_pointer=None):
    builder = Assignments(register, pop)
    sample = Sample.from_population(pop)
    years = ()
    if not pop.projection:
        years = tuple(sorted(map(int, pop.frame.income_year.unique())))
    # First work out the blind test's own rows again, and compare them.
    parts = {}
    for table in settings["tables"]:
        assignment = builder.assign(table)
        result = _breakdown(pop, assignment, registration_pointer)
        for group in _groups(register, table):
            masks = []
            for key, row in _rows(register, group).items():
                mask = assignment.mask(group, key)
                masks.append(mask)
                if group in COPIED:
                    cell = result.cell(group, key)
                    if pop.projection:
                        _check_age(pop.tabulation, row, cell)
                    else:
                        _check_poverty(pop, key, cell, mask)
            missing = assignment.unclassified_mask(group)
            if group in (SHARED, COUPLE):
                _check_reasons(builder, pop.frame, missing)
            parts[group] = [*masks, missing]

    breakdowns = {
        b.group: b for table in settings["tables"] for b in BREAKDOWNS[table]
    }
    chosen, under_half = {}, set()
    for group, breakdown in breakdowns.items():
        counts = {(WITHOUT,): sample.counts(parts[group][WITHOUT])}
        for row in chain.from_iterable(breakdown.possible()):
            counts[row.parts] = sample.counts(_members(row, parts[group]))
        found = choose(breakdown, counts)
        if found:
            chosen[group] = found
        if register.groups[group].kind == "fifth" and sample.under_half(
            parts[group][WITHOUT]
        ):
            under_half.add(group)

    found = {}
    if chosen:
        assignment = _assign_rows(
            pop,
            sample,
            register,
            [(breakdowns[g], step) for g, (_, step) in chosen.items()],
            parts,
        )
        result = _breakdown(pop, assignment, registration_pointer)
        for group, (tables, step) in chosen.items():
            for table in tables:
                cells = found[table, group] = []
                for i, row in enumerate(step):
                    mask = assignment.mask(group, f"row_{i}")
                    cell = result.cell(group, f"row_{i}")
                    cells.append(
                        Cell(
                            row,
                            sample.counts(mask),
                            tuple(
                                _estimate(cell.statistic(s))
                                for s in COLUMNS[table]
                            ),
                            mask,
                        )
                    )
    blocks = _blocks(settings, found, under_half)
    return Results(settings, blocks, sample, years)


def _round(value, places):
    # Adding zero takes the minus sign off a zero.
    return round(float(value), places) + 0.0


def _round_people(count):
    """To the nearest 50, and a tie goes up."""
    return (count + 25) // 50 * 50


def _least(counts):
    return min(c.people for c in counts)


def _spread_name(table):
    return "draw_sd" if table in (FIG2, FIG3) else "design_se"


def _public_block(block):
    def beside(value):
        return NOT_AVAILABLE if value is None else _round(value, 2)

    item = dict(group=block.breakdown.name)
    rows = [
        dict(
            label=cell.row.label,
            people=_round_people(_least(cell.counts)),
            source=cell.row.source,
            results={
                e.statistic: {
                    "percent": _round(e.value, 1),
                    _spread_name(block.table): beside(e.spread),
                    "half_sample_gap": beside(e.gap),
                }
                for e in cell.estimates
            },
        )
        for cell in block.cells
    ]
    item |= dict(rows=rows) if rows else dict(not_printed=NOT_PRINTED)
    # This holds whether or not the rows are printed.
    if block.under_half:
        item["note"] = UNDER_HALF
    return item


_LIMITS = {
    "cola": "Losses by earnings fifth apply to this cohort. This post hoc exercise does not estimate national effects.",
    "fra68": "Losses by earnings fifth apply to this cohort. Differences cannot identify which model is wrong.",
    "uniform_cut": "Compare poverty at 67 and changes in these data. New rows use model definitions.",
    "minimum_benefit": "Restates the blind test's shares. The three-year gap and the meaning of receiving a minimum limit comparisons. Family counts unavailable.",
}


_NOT_COMPUTED = {
    "cola": {
        "DM_BU_22_62_SHARED": "No earnings after 2010 in the opening careers."
    },
    "uniform_cut": {
        "LFE_POSITIVE_COVERED_EARNINGS": "No covered earnings history."
    },
    "minimum_benefit": {},
}
_NOT_COMPUTED["fra68"] = _NOT_COMPUTED["cola"]


def _small_groups(test):
    """What the file says about enough people and cases, and about merging."""
    if test == "minimum_benefit":
        text = (
            "Every row has at least 100 people, unweighted. The finished "
            "test's file doesn't count families. Under each option, the "
            "people who receive the minimum number none or at least 10, and "
            "so do the others. If men or women are too few, or if the "
            "finished test counts people without a known sex, one row holds "
            "everybody."
        )
    else:
        text = (
            "Every row has at least 100 people from at least 50 families, "
            "unweighted."
        )
        if test == "uniform_cut":
            text += (
                " In each table, the people who are poor number none or at "
                "least 10, and so do the others. So do those who are poor "
                "only after the cut, and those who are poor only before it, "
                "if both tables print the breakdown."
            )
        text += (
            " If a row has too few, we merge neighboring rows in steps that "
            "we fixed before any run."
        )
        if test == "uniform_cut":
            text += (
                " If no step is enough for both tables, we try the steps "
                "again for Table 19 alone."
            )
        text += (
            " People without a group have a row of their own if they're "
            "enough. If not, they join a fixed row, and its label says so, "
            "even if there's nobody."
        )
    return (
        f"{text} If no step is enough, or if a percent can't be worked out, "
        "we don't print the breakdown."
    )


def _earnings(test):
    text = (
        "Lowest fifth first. The average covers the ages from 22 to 62 that "
        "the person's own record has, so it can leave out some of these 41 "
        "years."
    )
    farm = (
        " Pay for 1993 and later years, and for wives also 1992, leaves "
        "out what people earn from their own unincorporated business or "
        "farm. A year with a loss counts as a year without pay."
    )
    if test not in PROJECTIONS:
        return text + farm
    return (
        f"{text} Somebody can lack a fifth for these reasons: "
        f"{'; '.join(CASES)}.{farm} This concerns spouses outside the "
        "starting cohort. A loss on the record of somebody in the cohort "
        "stops the program. If somebody in the cohort had a loss at 21, "
        "right before a year that the survey skipped, the skipped year's "
        "pay is the average with the loss. "
        "For shared earnings, we take marital status from the dates of a "
        "person's marriages. A marriage without a reported end goes on, also "
        "after the person's last report. Between marriages, the person is "
        "widowed or divorced. If a marriage lacks a date, or nobody knows "
        "how it ended, the status can be unknown in years that no dated "
        "marriage covers. "
        "A record starts no earlier than 1968 and age 22. A year is "
        "on it if our survey data give the person's pay for that year, "
        "even if that's zero. From 1997 on, the survey skips every "
        "other year. A skipped year gets the average of the pay in the "
        "year before and the year after it, or the pay of the one that "
        "we have. No other year is on record, so the average "
        "leaves it out and doesn't take it for zero pay. A spouse's "
        "record works the same way."
    )


def _document(settings, register, registration, years, groups):
    """The whole file. Only the last three arguments vary between runs."""
    test = settings["test"]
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
        small_groups=_small_groups(test),
        interpretation=_LIMITS[test],
        uncertainty=(
            "Draw SD measures simulation variation only."
            if test in PROJECTIONS
            else "Survey-design standard error."
        )
        + " Half-sample gaps are unscaled mean absolute differences.",
        tables={
            table: dict(
                caption=register.tables[table].caption,
                timing=timing(settings, years),
                groups=groups[table],
            )
            for table in settings["tables"]
        },
        left_out_of_this_file=[
            dict(part=part, reason=reason) for part, reason in LEFT_OUT
        ],
        not_computed=dict(_NOT_COMPUTED[test]),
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
        return document
    document["choices"] = _choices(
        register, [b.group for t in settings["tables"] for b in BREAKDOWNS[t]]
    )
    document["earnings"] = _earnings(test)
    if test == "uniform_cut":
        document["labor_force"] = (
            "Ages 22–62, at least 50 percent observed under OBSERVED_SHARE."
        )
        document["marriage"] = (
            "Separated counted as married. We copy marital status from the "
            "finished test. It comes from the person's marriage history. If "
            "that's missing or unclear, a household relationship on record "
            "can show that somebody is married. The finished test leaves out "
            "people whose sex isn't on record. If there were any, the "
            "program would stop."
        )
    return document


def public_document(results, register, *, registration=None):
    """Construct the only released fields, without exporting private counts."""
    groups = {table: [] for table in results.settings["tables"]}
    for block in results.blocks:
        groups[block.table].append(_public_block(block))
    return _document(
        results.settings, register, registration, results.years, groups
    )


def recount(document, results):
    """Count the people behind each printed row afresh, before writing."""
    for table, entry in document["tables"].items():
        blocks = [b for b in results.blocks if b.table == table]
        _require(
            [b.breakdown for b in blocks] == list(BREAKDOWNS[table]),
            "missing breakdown",
        )
        for block, item in zip(blocks, entry["groups"], strict=True):
            printed = item.get("rows", [])
            _require(
                [c.row.label for c in block.cells]
                == [row["label"] for row in printed],
                "row coverage",
            )
            if not printed:
                continue
            if results.sample is None:
                counts = _recount_source(block.cells, results.source)
            else:
                alone = table == T19 and not _single(
                    document["tables"][T21]["groups"], group=item["group"]
                ).get("rows")
                counts = _recount_people(block.cells, results.sample, alone)
            for row, draws in zip(printed, counts, strict=True):
                _require(_enough(draws), "small row")
                _require(
                    row["people"] == _round_people(_least(draws)),
                    "wrong count of people",
                )


def _recount_people(cells, sample, table_19_alone):
    """Compare each draw's people by number, and count them in every row."""
    frame = sample.frame
    draw = (
        frame["draw"].to_numpy() if "draw" in frame else np.zeros(len(frame))
    )
    counted = np.logical_or.reduce(sample.counted)
    for number in np.unique(draw):
        here = draw == number
        everybody = set(frame.person_id[here & counted])
        people = pd.concat([frame.person_id[here & c.mask] for c in cells])
        _require(people.is_unique, "somebody is in two rows")
        _require(set(people) == everybody, "a table covers other people")
    result = []
    for cell in cells:
        draws = []
        for domain in sample.domains:
            part = frame[domain & cell.mask]
            events, moves = (), ()
            if "poor_baseline" in part:
                before = set(part.person_id[part.poor_baseline])
                after = set(part.person_id[part.poor_reform])
                events = len(before), len(after)
                moves = len(after - before), len(before - after)
            counts = Counts(
                part.person_id.nunique(),
                part.family_unit_id.nunique(),
                events,
                moves,
            )
            draws.append(counts.before_the_cut() if table_19_alone else counts)
        result.append(draws)
    return result


def _recount_source(cells, source):
    """Compare copied rows with the finished test's count of its people."""
    labels = [cell.row.label for cell in cells]
    for cell in cells:
        _require(
            all(c.people == source[cell.row.label] for c in cell.counts),
            "a copied row has another count",
        )
    _require(
        sum(source[label] for label in labels) == source["All"],
        "the copied rows don't hold everybody",
    )
    return [cell.counts for cell in cells]


def file_text(document):
    """The text that ``common.write_artifact_pair`` writes for a document."""
    return json.dumps(document, indent=2, allow_nan=False) + "\n"


def _check_row(row, table):
    _require(
        list(row) == ["label", "people", "source", "results"],
        "unexpected row field",
    )
    people = row["people"]
    _require(
        type(people) is int and people >= 100 and people % 50 == 0,
        "unrounded or small count",
    )
    _require(list(row["results"]) == list(COLUMNS[table]), "column coverage")
    for result in row["results"].values():
        _require(
            list(result)
            == ["percent", _spread_name(table), "half_sample_gap"],
            "unexpected statistic",
        )
        for name, value in result.items():
            places = 1 if name == "percent" else 2
            if places == 2 and value == NOT_AVAILABLE:
                continue
            _require(
                type(value) is float
                and repr(value) == repr(_round(value, places)),
                "unrounded result",
            )


def _check_groups(table, items):
    """Check one table's breakdowns against the fixed table of them."""
    _require(
        [item["group"] for item in items]
        == [b.name for b in BREAKDOWNS[table]],
        "breakdown coverage",
    )
    for breakdown, item in zip(BREAKDOWNS[table], items, strict=True):
        body = "rows" if "rows" in item else "not_printed"
        extra = list(item)[2:]
        _require(
            list(item)[:2] == ["group", body] and extra in ([], ["note"]),
            "unexpected breakdown field",
        )
        if extra:
            _require(
                breakdown.steps == _FIFTHS and item["note"] == UNDER_HALF,
                "unexpected note",
            )
        if body == "not_printed":
            _require(item[body] == NOT_PRINTED, "unexpected sentence")
            continue
        for row in item["rows"]:
            _check_row(row, table)
        shown = [(row["label"], row["source"]) for row in item["rows"]]
        _require(
            any(
                shown == [(row.label, row.source) for row in step]
                for step in breakdown.possible()
            ),
            "rows of no step",
        )


def _check_finished(text, register):
    def refuse(name):
        raise ValueError(name)

    # NaN and infinity aren't numbers in JSON, but Python would read them.
    document = json.loads(text, parse_constant=refuse)
    settings = SETTINGS[document["test"]]
    registration = document["registration"]
    _require(
        list(registration) == ["pointer", "commit"]
        and common.REGISTRATION_POINTER.fullmatch(registration["pointer"])
        and re.fullmatch("[0-9a-f]{40}", registration["commit"]),
        "registration",
    )
    groups = {
        table: document["tables"][table]["groups"]
        for table in settings["tables"]
    }
    for table, items in groups.items():
        _check_groups(table, items)
    years = ()
    if T19 in groups:
        note = document["tables"][T19]["timing"]
        years = re.search(r"from (\d{4}) to (\d{4})\.$", note).groups()
        years = tuple(map(int, years))
        # People born from 1936 to 1945, each in the year they turned 67.
        _require(2003 <= years[0] <= years[1] <= 2012, "income years")
        for before, after in zip(groups[T19], groups[T21], strict=True):
            same = _without_results(before) == _without_results(after)
            _require("rows" not in after or same, "Table 21 has other rows")
            # Both tables have the same people, so both or neither says it.
            _require(before.get("note") == after.get("note"), "another note")
    # Everything else is the same in each run of a test. So write the file
    # anew around these rows. No other field, sentence or number can stay.
    anew = _document(settings, register, registration, years, groups)
    _require(text == file_text(anew), "unexpected field, sentence or number")


def _without_results(item):
    rows = [
        {k: v for k, v in row.items() if k != "results"}
        for row in item.get("rows", [])
    ]
    return item | dict(rows=rows)


def check_public(text, register):
    """Check a finished file from its text alone. Anybody can run this."""
    try:
        _check_finished(text, register)
    except common.GroupBreakdownRefusal:
        raise
    except (
        ArithmeticError,
        AttributeError,
        LookupError,
        TypeError,
        ValueError,
    ):
        raise common.GroupBreakdownRefusal("not a finished file") from None
