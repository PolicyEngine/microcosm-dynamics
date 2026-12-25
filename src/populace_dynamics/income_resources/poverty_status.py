"""Who is poor, from a family's income and the Census Bureau's thresholds.

A family is poor when its income is strictly below the threshold for its
size. Two rules pick the threshold:

``matrix``
    The official one: the row by family size and, for one or two people,
    by the householder's age; the column by the number of relatives under
    18 besides the householder and the householder's spouse.
``weighted_average_65_plus``
    Our repeat of the method of "How Will Boomers Fare at Retirement?"
    (Butrica and Uccello, 2004): the weighted average by family size
    alone, with the row for 65 and over for one or two people.

People whose status can't be told stay in the output as ``unresolved``,
and in the rates' counts and weights. Statuses and rates name the income
definition, the rule and the source of the thresholds, so that an extended
threshold can't pass for a published one.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

import pandas as pd

from populace_dynamics.income_resources.income_concepts import (
    FAMILY_DEFINITIONS,
    HOUSEHOLD_DEFINITIONS,
    UnknownIncomeDefinition,
    _given,
    _numbers,
    _person_years,
    _require_columns,
    check_people,
)
from populace_dynamics.min_benefit_track_m.thresholds import (
    TRACK_M_THRESHOLDS_PATH,
    TRACK_M_THRESHOLDS_SHA256,
    ThresholdYearMissingError,
)

__all__ = [
    "PovertyIncomeNotDefined",
    "RULES",
    "ThresholdTable",
    "ThresholdYearMissingError",
    "extend_thresholds",
    "load_thresholds",
    "poverty_rates",
    "poverty_status",
]

RULES = ("matrix", "weighted_average_65_plus")
STATUSES = ("poor", "not_poor", "unresolved")

#: What a status or a rate says about how it was made.
_MADE_BY = ("definition", "rule", "threshold_source")

_LARGER = ("three", "four", "five", "six", "seven", "eight", "nine_plus")


class PovertyIncomeNotDefined(ValueError):
    """No source says how a household definition's income counts for poverty.

    MINT8's guide says only that "how asset income is counted" differs.
    """


@dataclass(frozen=True)
class ThresholdTable:
    """Yearly poverty thresholds in dollars of their year.

    ``matrix[year][row][children]`` and ``weighted_average[year][row]``.
    """

    matrix: Mapping[int, Mapping[str, Mapping[int, float]]]
    weighted_average: Mapping[int, Mapping[str, float]]
    source: str


def load_thresholds() -> ThresholdTable:
    """Read the Census Bureau's thresholds, checking the file's hash."""
    data = TRACK_M_THRESHOLDS_PATH.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != TRACK_M_THRESHOLDS_SHA256:
        raise ValueError(
            f"{TRACK_M_THRESHOLDS_PATH}: SHA-256 {digest} isn't "
            f"{TRACK_M_THRESHOLDS_SHA256}"
        )
    content = json.loads(data)
    return ThresholdTable(
        matrix=MappingProxyType(
            {
                int(year): MappingProxyType(
                    {
                        row: MappingProxyType(
                            {int(count): cell for count, cell in cells.items()}
                        )
                        for row, cells in rows.items()
                    }
                )
                for year, rows in content["matrix"].items()
            }
        ),
        weighted_average=MappingProxyType(
            {
                int(year): MappingProxyType(dict(rows))
                for year, rows in content["weighted_average"].items()
            }
        ),
        source=(
            "U.S. Census Bureau poverty thresholds, "
            f"{TRACK_M_THRESHOLDS_PATH.name}, SHA-256 {digest}"
        ),
    )


def _require_year(table: ThresholdTable, year: int) -> None:
    if year not in table.matrix or year not in table.weighted_average:
        raise ThresholdYearMissingError(
            f"the table has no poverty thresholds for {year}"
        )


def extend_thresholds(
    table: ThresholdTable,
    *,
    base_year: int,
    years: Iterable[int],
    price_index: Mapping[int, float],
    index_name: str,
) -> ThresholdTable:
    """Move one year's thresholds to other years by a price index.

    Census moves its thresholds by the annual average CPI-U. The result
    holds only ``years`` and isn't rounded. It is an extension, not a
    published table, and its ``source`` says so.
    """
    _require_year(table, base_year)
    if not index_name.strip():
        raise ValueError("index_name names no price index")

    def level(year: int) -> float:
        given = _given(price_index.get(year))
        value = math.nan if given is None else float(given)
        if not (value > 0 and math.isfinite(value)):
            raise ValueError(
                f"the price index {index_name} has no level above zero "
                f"for {year}"
            )
        return value

    base = level(base_year)
    ratios = {year: level(year) / base for year in years}
    return ThresholdTable(
        matrix=MappingProxyType(
            {
                year: MappingProxyType(
                    {
                        row: MappingProxyType(
                            {
                                count: cell * ratio
                                for count, cell in cells.items()
                            }
                        )
                        for row, cells in table.matrix[base_year].items()
                    }
                )
                for year, ratio in ratios.items()
            }
        ),
        weighted_average=MappingProxyType(
            {
                year: MappingProxyType(
                    {
                        row: cell * ratio
                        for row, cell in table.weighted_average[
                            base_year
                        ].items()
                    }
                )
                for year, ratio in ratios.items()
            }
        ),
        source=f"{table.source}; {base_year} moved by {index_name}",
    )


def _row(size: int, aged: bool) -> str:
    if size <= 2:
        return ("one", "two")[size - 1] + ("_65_plus" if aged else "_under_65")
    return _LARGER[min(size, 9) - 3]


def _judge_size(
    members: list[int],
    who: dict[str, list[Any]],
    table: ThresholdTable,
    rule: str,
) -> tuple[Any, float, set[str]]:
    """A family's children, threshold and what keeps the threshold unknown."""
    ages = [who["age"][row] for row in members]
    size, year = len(members), who["year"][members[0]]
    marked = [row for row in members if who["is_householder"][row]]
    head = members[0] if size == 1 else None
    if size > 1 and len(marked) == 1:
        head = marked[0]

    causes = set()
    if any(map(math.isnan, ages)) and (size == 1 or rule == "matrix"):
        causes.add("unknown:age")
    if size == 1 and ages[0] < 15:
        causes.add("alone_under_15")
    if head is None and rule == "matrix":
        causes.add("not_one_householder")

    children: Any = pd.NA
    if head is not None:
        grown = (head, who["spouse"][head])
        rest = [who["age"][row] for row in members if row not in grown]
        if not any(map(math.isnan, rest)):
            children = sum(age < 18 for age in rest)

    if causes:
        return children, math.nan, causes
    if rule == "matrix":
        cells = table.matrix[year][_row(size, who["age"][head] >= 65)]
        return children, float(cells[min(children, 8)]), causes
    line = table.weighted_average[year][_row(size, True)]
    return children, float(line), causes


def _match_incomes(
    people: dict[str, list[Any]], incomes: pd.DataFrame
) -> list[tuple[float, set[str]]]:
    """Each person's income, and what keeps it unknown, in people's order."""
    _require_columns(
        incomes,
        ("person_id", "year", "definition", "income", "status", "reason"),
    )
    definitions = incomes["definition"].unique().tolist()
    if len(definitions) > 1:
        raise ValueError(f"incomes hold several definitions: {definitions}")
    for definition in definitions:
        if definition in HOUSEHOLD_DEFINITIONS:
            raise PovertyIncomeNotDefined(
                f"{definition} is a household's income: its source doesn't "
                "say how it counts for poverty"
            )
        if definition not in FAMILY_DEFINITIONS:
            raise UnknownIncomeDefinition(f"{definition!r} isn't known")

    places = _person_years(incomes)
    keys = list(zip(people["year"], people["person_id"], strict=True))
    if set(keys) != set(places):
        raise ValueError("incomes and people hold other people or years")
    amounts = _numbers(incomes, "income")
    statuses = incomes["status"].tolist()
    reasons = incomes["reason"].tolist()
    matched = []
    for key in keys:
        place = places[key]
        causes = set()
        if statuses[place] != "resolved" or math.isnan(amounts[place]):
            causes = set(str(reasons[place]).split(";")) - {""}
            causes = causes or {"unknown:income"}
        matched.append((amounts[place], causes))
    return matched


def poverty_status(
    people: pd.DataFrame,
    incomes: pd.DataFrame,
    thresholds: ThresholdTable,
    *,
    rule: str,
) -> pd.DataFrame:
    """Say who is poor: whose family's income is below its threshold.

    ``incomes`` is what ``add_up_income`` returned for the same people
    under a family definition. The result keeps the order of ``people``.
    ``family_size`` and ``children`` are blank where they can't be told. The
    last columns name the income definition, the rule and the thresholds'
    source.
    """
    if rule not in RULES:
        raise ValueError(f"rule is {rule!r}, not one of {', '.join(RULES)}")
    who = check_people(people)
    for year in who["year"].unique().tolist():
        _require_year(thresholds, year)
    lists = {name: who[name].tolist() for name in who.columns}
    matched = _match_incomes(lists, incomes)
    definition = incomes["definition"].iloc[0] if len(incomes) else None

    families: dict[tuple[int, Any], list[int]] = {}
    for row, known in enumerate(lists["family_known"]):
        if known:
            key = lists["year"][row], lists["family"][row]
            families.setdefault(key, []).append(row)
    judged: list[tuple[Any, Any, float, set[str]]] = [
        (pd.NA, pd.NA, math.nan, {"unknown:family_id"})
    ] * len(who)
    for members in families.values():
        found = _judge_size(members, lists, thresholds, rule)
        for row in members:
            judged[row] = (len(members), *found)

    statuses, reasons = [], []
    for (income, unknown), (_, _, line, causes) in zip(
        matched, judged, strict=True
    ):
        causes = causes | unknown
        if causes:
            statuses.append("unresolved")
        else:
            statuses.append("poor" if income < line else "not_poor")
        reasons.append(";".join(sorted(causes)))

    return pd.DataFrame(
        {
            "person_id": people["person_id"].reset_index(drop=True),
            "year": who["year"],
            "weight": who["weight"],
            "income": pd.Series([one[0] for one in matched], dtype=float),
            "family_size": pd.Series(
                [one[0] for one in judged], dtype="Int64"
            ),
            "children": pd.Series([one[1] for one in judged], dtype="Int64"),
            "threshold": pd.Series([one[2] for one in judged], dtype=float),
            "status": pd.Series(statuses, dtype=object),
            "reason": pd.Series(reasons, dtype=object),
            "definition": pd.Series(definition, index=who.index, dtype=object),
            "rule": pd.Series(rule, index=who.index, dtype=object),
            "threshold_source": pd.Series(
                thresholds.source, index=who.index, dtype=object
            ),
        }
    )


def poverty_rates(status: pd.DataFrame) -> pd.DataFrame:
    """Yearly poverty rates, with everybody left unresolved in view.

    ``rate`` is the weight of the poor over the weight of everybody whose
    status is known, and NaN where nobody's is. A year has one income
    definition, one rule and one source of thresholds, which its row names.
    A year with two of any raises ``ValueError``.
    """
    _require_columns(
        status, ("person_id", "year", "weight", "status", *_MADE_BY)
    )
    years = [year for year, _ in _person_years(status)]
    weights = _numbers(status, "weight")
    if not all(weight >= 0 for weight in weights):
        raise ValueError("weight must be zero or more in every row")
    groups: dict[int, dict[str, list[float]]] = {}
    for year, weight, word in zip(
        years, weights, status["status"].tolist(), strict=True
    ):
        if word not in STATUSES:
            raise ValueError(f"status {word!r} isn't one of {STATUSES}")
        group = groups.setdefault(year, {name: [] for name in STATUSES})
        group[word].append(weight)
    made_by: dict[int, dict[str, Any]] = {year: {} for year in groups}
    for name in _MADE_BY:
        for year, word in zip(years, status[name].tolist(), strict=True):
            if _given(word) is None:
                raise ValueError(f"{name} is missing in some row")
            first = made_by[year].setdefault(name, word)
            if word != first:
                raise ValueError(
                    f"{year} holds more than one {name}: {first!r} and "
                    f"{word!r}"
                )

    rows = []
    for year in sorted(groups):
        poor, not_poor, unresolved = (groups[year][one] for one in STATUSES)
        resolved = math.fsum(poor + not_poor)
        rows.append(
            {
                "year": year,
                "people": len(poor) + len(not_poor) + len(unresolved),
                "people_unresolved": len(unresolved),
                "weight": math.fsum(poor + not_poor + unresolved),
                "weight_unresolved": math.fsum(unresolved),
                "weight_poor": math.fsum(poor),
                "rate": math.fsum(poor) / resolved if resolved else math.nan,
                **made_by[year],
            }
        )
    return pd.DataFrame(
        rows,
        columns=[
            "year",
            "people",
            "people_unresolved",
            "weight",
            "weight_unresolved",
            "weight_poor",
            "rate",
            *_MADE_BY,
        ],
    )
