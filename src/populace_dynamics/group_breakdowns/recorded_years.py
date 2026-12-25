"""Lifetime earnings by group, over years that are on record.

The tables of the finished runs average over years that nobody recorded,
as if they were years without pay, and read a missing marriage record as
never married. This module works out the same three averages from the
careers of ``career_coverage`` and leaves people open where a record is
missing:

* ``own``: average indexed earnings at 22 to 62, over the ages covered;
* ``shared``: the same, with half the couple's earnings in married years;
* ``aime``: average indexed monthly earnings at 62.

Only years of a ``Career`` go in: recorded years, and years that its named
rule fills. Whoever has no ``Career`` has no average, and neither has the
shared average of whoever is married to them. Without a marriage record
the shared average is open: a wife's record may name a husband for whom
there is none. Each open average has its reason, and
:func:`fifths_on_record` ranks the others and counts the open ones.

People whose years are all on record without pay stay out of the fifths
too, and have a line of their own, ``never_paid``. With a single open year
somebody isn't among them.

A married year that isn't in the spouse's career follows a word that the
caller names, :class:`SpouseOutsideCareer`. It is about years before the
first year of that career and from the claim on. A year that is unknown
after the first one and before a claim leaves the average open under both.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import Enum

import numpy as np
import pandas as pd

from populace_dynamics.career_coverage import (
    UNKNOWN_YEARS_AS_ZERO,
    Career,
    CoverageRule,
    NoCareer,
    NoCareerReason,
    UnknownYears,
)
from populace_dynamics.estimates import lifetime_measures as lm
from populace_dynamics.group_breakdowns.respondents import (
    SOURCE_PERSON,
    count_codes,
    respondent_codes,
)
from populace_dynamics.ss.params import SSAParameters

__all__ = [
    "MEASURES",
    "Fifths",
    "RecordedYearsError",
    "SpouseOutsideCareer",
    "averages_on_record",
    "fifths_on_record",
]

#: The averages of :func:`averages_on_record`; ``*_reason`` is beside each.
MEASURES = ("own", "shared", "aime")
_SHARES = ("share_known", "share_filled", "share_projected")
#: Reasons for people whom ``career_coverage`` calls ``known_no_pay``. Its
#: rule asks for enough known years, and these two ask for all of them.
_NEVER_PAID = "never_paid"
_NO_PAY_AND_OPEN_YEARS = "no_pay_and_open_years"
_YEAR_MISSING = "spouse_earnings_year_unavailable"
_ALONE = "years_own_pay_alone"
_FIRST_AGE = 22
_LAST_AIME_AGE = 61
#: 42 U.S.C. 415(b)(2)(B)(ii): years after 1950 count.
_FIRST_YEAR = 1951


class RecordedYearsError(ValueError):
    """A refusal with a ``code``; its message never holds an id."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


class SpouseOutsideCareer(str, Enum):
    """What a married year outside the spouse's career counts as."""

    #: Nothing: the shared average stays open.
    OPEN = "open"
    #: The person's own pay, not halved, as in a year without that spouse.
    OWN_PAY_ALONE = "own_pay_alone"


@dataclass(frozen=True)
class Fifths:
    """Fifths of one average, and who has none.

    ``fifth`` follows the rows of the persons table, with
    ``lifetime_measures.NOT_COMPUTED`` for people left open.
    ``unclassified`` gives people and weight by reason, age and sex, and
    ``rows`` if the table holds copies of respondents. ``never_paid`` gives
    the same by age and sex for people without pay in any year, who aren't
    in ``unclassified``. ``own_pay_alone`` counts the ranked people, and
    their years, whose average the word of that name touches.
    """

    measure: str
    fifth: pd.Series
    unclassified: pd.DataFrame
    never_paid: pd.DataFrame
    own_pay_alone: dict[str, int]


def _check(
    careers: Mapping[int, Career | NoCareer], rule: CoverageRule
) -> None:
    if not isinstance(rule, CoverageRule):
        raise RecordedYearsError(
            "COVERAGE_RULE_MISSING", "name the rule: there is no default"
        )
    for person_id, career in careers.items():
        if (
            not isinstance(career, Career | NoCareer)
            or career.person.person_id != person_id
        ):
            raise RecordedYearsError(
                "ORIGIN_MISSING",
                "each person needs a Career or NoCareer of their own, which "
                "say where pay comes from",
            )
        if isinstance(career, Career) and (
            sum(getattr(career, share) for share in _SHARES) < rule.least_share
            or (
                UNKNOWN_YEARS_AS_ZERO in career.labels
                and rule.unknown_years is not UnknownYears.ZERO
            )
        ):
            raise RecordedYearsError(
                "COVERAGE_RULE_MISSING",
                "a career was completed under another rule than the one named",
            )


def _why_none(career: Career | NoCareer | None) -> str | None:
    """Why somebody has no career; whoever isn't there has no record."""
    if isinstance(career, Career):
        return None
    reason = NoCareerReason.NO_RECORD if career is None else career.reason
    if reason is NoCareerReason.KNOWN_NO_PAY:
        whole = sum(getattr(career, share) for share in _SHARES) == 1
        return _NEVER_PAID if whole else _NO_PAY_AND_OPEN_YEARS
    return reason.value


def _outside(spouse: Career, year: int, claim_year: int | None) -> bool:
    """Whether a year without pay on record lies outside the career."""
    return year not in spouse.years and (
        year < min(spouse.years)
        or (claim_year is not None and year >= claim_year)
    )


def _spouse_reason(
    person_id: int,
    careers: Mapping[int, Career | NoCareer],
    episodes: pd.DataFrame,
) -> str:
    """Which spouse's career is missing, for the shared average."""
    named = episodes.loc[
        episodes["person_id"] == person_id, "spouse_person_id"
    ].dropna()
    reasons = {_why_none(careers.get(int(spouse))) for spouse in named}
    reasons.discard(None)
    if len(reasons) == 1:
        return f"spouse_{reasons.pop()}"
    return "spouse_career_unavailable"


def averages_on_record(
    careers: Mapping[int, Career | NoCareer],
    persons: pd.DataFrame,
    params: SSAParameters,
    marriages: tuple[pd.DataFrame, Collection[int]],
    rule: CoverageRule,
    *,
    analysis_year: int,
    spouse_outside_career: SpouseOutsideCareer | str,
    claim_years: Mapping[int, int],
) -> pd.DataFrame:
    """One row for each person of ``persons``: averages, or why not.

    ``careers`` comes from ``complete_career`` under ``rule`` and holds the
    spouses too. ``marriages`` is the marriage history and the ids of the
    people who have one; somebody who has one without a marriage in it
    never married. ``aime`` counts years to ``analysis_year``, and is
    provisional for people under 62 then. ``claim_years`` gives the claim
    year by person, as in ``careers_with_origin``; whoever isn't in it
    hasn't claimed. It is read for ``own_pay_alone`` only.

    The columns: :data:`MEASURES`, each with its reason,
    ``years_own_pay_alone``, ``n_ages_covered``, the shares of the rule's
    years that are known, filled and projected, and the career's labels.
    """
    _check(careers, rule)
    try:
        word = SpouseOutsideCareer(spouse_outside_career)
    except ValueError:
        raise RecordedYearsError(
            "SPOUSE_RULE_MISSING",
            "spouse_outside_career is one of "
            + ", ".join(each.value for each in SpouseOutsideCareer),
        ) from None
    episodes, history_ids = marriages
    frame = pd.DataFrame(
        [
            (person_id, year, amount)
            for person_id, career in careers.items()
            if isinstance(career, Career)
            for year, amount in career.years.items()
        ],
        columns=["person_id", "year", "earnings"],
    ).astype({"person_id": "int64", "year": "int64", "earnings": "float64"})
    people = persons[["person_id", "birth_year"]].reset_index(drop=True)
    conventions = lm.ReportEarningsConventions(
        divisor=lm.AverageDivisor.COVERED_AGES,
        missing_spouse=lm.MissingSpousePolicy.NOT_COMPUTED,
    )

    def average(
        shared: bool,
        frame: pd.DataFrame = frame,
        people: pd.DataFrame = people,
        episodes: pd.DataFrame = episodes,
    ) -> pd.DataFrame:
        return lm.report_average_indexed_earnings_22_62(
            frame,
            people,
            params,
            shared=shared,
            marriage_episodes=episodes if shared else None,
            marriage_history_person_ids=history_ids if shared else None,
            conventions=conventions,
        ).frame

    def alone(place: int, person_id: int) -> tuple[float, int] | None:
        """The shared average with own pay alone in years outside.

        Half of the own pay and as much again is the own pay, so the
        spouse gets the same amount in such a year, for this average only.
        """
        own = careers[person_id].years
        hers = episodes[episodes["person_id"] == person_id]
        spouses = {int(i) for i in hers["spouse_person_id"].dropna()}
        rows = [
            (spouse, year, amount)
            for spouse in spouses
            if isinstance(careers.get(spouse), Career)
            for year, amount in own.items()
            if _outside(careers[spouse], year, claim_years.get(spouse))
        ]
        if not rows:
            return None
        rows += [
            (near, year, amount)
            for near in spouses | {person_id}
            if isinstance(careers.get(near), Career)
            for year, amount in careers[near].years.items()
        ]
        result = average(
            True,
            pd.DataFrame(rows, columns=frame.columns),
            people.iloc[[place]],
            hers,
        ).iloc[0]
        if not pd.isna(result["reason"]):
            return None
        absent = "married_years_spouse_year_absent"
        return (
            float(result["average_indexed_earnings"]),
            int(found["shared"][0].at[place, absent]),
        )

    found = {
        "own": (average(False), "average_indexed_earnings"),
        "shared": (average(True), "average_indexed_earnings"),
        "aime": (
            lm.initial_aime_at_62(
                frame,
                people,
                params,
                analysis_year=analysis_year,
                convention=lm.AIME_CONVENTIONS["mint8_initial_aime"],
            ).frame,
            "aime",
        ),
    }
    rows = []
    for place, (person_id, birth) in enumerate(
        people.itertuples(index=False, name=None)
    ):
        person_id, birth = int(person_id), int(birth)
        career = careers.get(person_id)
        row = {"person_id": person_id}
        for name, (measure, column) in found.items():
            reason = _why_none(career)
            if reason is None and not pd.isna(measure.at[place, "reason"]):
                reason = str(measure.at[place, "reason"])
            value = measure.at[place, column]
            if name == "shared":
                row[_ALONE] = 0
                if (
                    reason == _YEAR_MISSING
                    and word is SpouseOutsideCareer.OWN_PAY_ALONE
                ):
                    again = alone(place, person_id)
                    if again is not None:
                        (value, row[_ALONE]), reason = again, None
            if reason == "spouse_career_unavailable":
                reason = _spouse_reason(person_id, careers, episodes)
            if name == "aime" and reason is None:
                # An absent year would count as zero pay.
                last = min(birth + _LAST_AIME_AGE, analysis_year)
                first = max(birth + _FIRST_AGE, _FIRST_YEAR)
                if set(range(first, last + 1)) - set(career.years):
                    reason = "years_before_62_unknown"
            row[name] = float(value) if reason is None else math.nan
            row[f"{name}_reason"] = reason
        row["n_ages_covered"] = int(
            found["own"][0].at[place, "n_ages_covered"]
        )
        for share in _SHARES:
            row[share] = float(getattr(career, share, 0))
        row["labels"] = ";".join(getattr(career, "labels", ()))
        rows.append(row)
    columns = [
        "person_id",
        *(part for name in MEASURES for part in (name, f"{name}_reason")),
        _ALONE,
        "n_ages_covered",
        *_SHARES,
        "labels",
    ]
    out = pd.DataFrame(rows, columns=columns)
    for name in MEASURES:
        # Pandas would turn the None of a column of text into NaN.
        out[f"{name}_reason"] = pd.Series(
            [row[f"{name}_reason"] for row in rows], dtype=object
        )
    return out


def fifths_on_record(
    averages: pd.DataFrame,
    persons: pd.DataFrame,
    measure: str,
    *,
    year: int,
    scope: lm.QuintileScope,
) -> Fifths:
    """Weighted fifths of the people who have the average.

    ``averages`` is what :func:`averages_on_record` gives for ``persons``,
    row by row. ``scope`` says whether the fifths are cut over everybody or
    within birth decades. ``year`` is that of the ages in ``unclassified``.
    """
    if measure not in MEASURES:
        raise RecordedYearsError(
            "MEASURE_UNKNOWN", f"the averages are {', '.join(MEASURES)}"
        )
    if list(averages["person_id"]) != list(persons["person_id"]):
        raise RecordedYearsError(
            "PERSONS_DIFFER",
            "the averages belong to another table of people, or another order",
        )
    persons = persons.reset_index(drop=True)
    values = averages[measure].reset_index(drop=True)
    fifth = lm.weighted_quintiles(
        values,
        persons["weight"],
        by=lm.quintile_cells(persons["birth_year"], scope),
    )
    codes = respondent_codes(persons)
    left = pd.DataFrame(
        {
            "reason": averages[f"{measure}_reason"].to_numpy(),
            "age": year - persons["birth_year"],
            "sex": persons["sex"],
        }
    )[values.isna()]
    rows = []
    for (reason, age, sex), group in left.groupby(
        ["reason", "age", "sex"], dropna=False, sort=True
    ):
        mask = np.zeros(len(persons), dtype=bool)
        mask[group.index] = True
        rows.append(
            {
                "reason": reason,
                "age": int(age),
                "sex": sex,
                "people": count_codes(codes, mask),
                "weight": math.fsum(persons["weight"][mask]),
                "rows": len(group),
            }
        )
    open_ones = pd.DataFrame(
        rows, columns=["reason", "age", "sex", "people", "weight", "rows"]
    )
    if SOURCE_PERSON not in persons.columns:
        open_ones = open_ones.drop(columns="rows")
    never = open_ones["reason"] == _NEVER_PAID
    years = averages[_ALONE].to_numpy()
    touched = (years > 0) & values.notna().to_numpy() & (measure == "shared")
    fifth.index = persons.index
    return Fifths(
        measure,
        fifth,
        unclassified=open_ones[~never].reset_index(drop=True),
        never_paid=open_ones[never]
        .drop(columns="reason")
        .reset_index(drop=True),
        own_pay_alone={
            "people": count_codes(codes, touched),
            "years": int(years[touched].sum()),
        },
    )
