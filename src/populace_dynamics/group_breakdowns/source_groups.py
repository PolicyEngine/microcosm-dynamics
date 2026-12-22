"""Build fixed group inputs and assign the rows of a compared table."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from math import inf, isfinite
from numbers import Real
from typing import Any

import numpy as np
import pandas as pd
from pandas.api.types import is_hashable, is_scalar

from populace_dynamics.estimates import group_breakdown as gb

_LABOR = "boomers_labor_force"


class SourceGroupError(ValueError):
    """The table, choices or input columns cannot support this assignment."""


@dataclass(frozen=True)
class YearsRule:
    first_age: int
    last_age: int
    min_observed_percent: int | None = None


@dataclass(frozen=True)
class Built:
    group: str
    key: tuple[str, ...]
    frame: pd.DataFrame
    choices: Mapping[str, str]
    rule: YearsRule | None
    register_sha256: str


@dataclass(frozen=True)
class TableGroups:
    scheme: gb.CategoryScheme
    assignment: gb.GroupAssignment
    provenance: Mapping[str, Any]


def _require(ok, message):
    if not ok:
        raise SourceGroupError(message)


def _options(register, name, groups, choices):
    needed = [c for g in groups for c in register.groups[g].choices]
    _require(isinstance(choices, Mapping), f"{name} needs choices")
    options = {}
    for c in needed:
        pick = choices.get(c)
        _require(isinstance(pick, str), f"{name} needs {c}")
        option = register.choices[c].options.get(pick)
        _require(option, f"{name} has unknown option for {c}")
        _require(not option.refused, f"{pick} {option.refused}")
        options[c] = option
    _require(choices.keys() == options.keys(), f"{name} has extra choices")
    return options


def _missing(x):
    return is_scalar(x) and (
        pd.isna(x) or (isinstance(x, str) and not x.strip())
    )


def _columns(frame, names, *, nonnull=False):
    for c in names:
        _require(c in frame and frame.columns.is_unique, f"Check column {c}")
        if nonnull:
            valid = all(is_hashable(x) and not _missing(x) for x in frame[c])
            _require(valid, f"Missing or invalid {c}")


def _keys(frame, key, name):
    _require(len(frame), f"{name} has no rows")
    _require(isinstance(key, (list, tuple)) and key, f"{name} needs keys")
    for c in key:
        _require(isinstance(c, str) and c.strip(), f"{name} invalid key")
    _require(len(set(key)) == len(key), f"{name} needs distinct keys")
    _columns(frame, key, nonnull=True)
    _require(not frame.duplicated(list(key)).any(), f"{name} repeats a key")


def _real(x):
    # NumPy registers a timedelta64 as a whole number.
    if not isinstance(x, Real) or isinstance(x, (bool, np.timedelta64)):
        return False
    try:
        return isfinite(x)
    except OverflowError:
        return False


def _whole(x):
    return _real(x) and x >= 0 and x % 1 == 0


def _numbers(frame, column, *, whole=False, minimum=-inf, maximum=inf):
    _columns(frame, [column])
    values = []
    for x in frame[column]:
        if _missing(x):
            values.append(None)
            continue
        _require(_whole(x) if whole else _real(x), f"Invalid {column}")
        _require(minimum <= x <= maximum, f"Invalid {column}")
        values.append(int(x) if whole else x)
    return values


def _window(rule, choices):
    _require(isinstance(rule, YearsRule), f"{_LABOR} needs a YearsRule")
    a, b, p = rule.first_age, rule.last_age, rule.min_observed_percent
    _require(_whole(a) and _whole(b) and a <= b, f"{_LABOR} invalid ages")
    share = choices["missing_years"] == "OBSERVED_SHARE"
    valid = (_whole(p) and 1 <= p <= 100) if share else p is None
    _require(valid, f"{_LABOR} invalid min_observed_percent")
    return int(a), int(b), int(p) if share else None


def build_labor_force_years(
    register, group, people, history, *, key, choices, rule
) -> Built:
    """Count worked years and uncertainty over an inclusive age window."""
    valid = group == _LABOR and group in register.groups
    _require(valid, f"Invalid labor group {group}")
    _options(register, group, [group], choices)
    first, last, percent = _window(rule, choices)
    width = last - first + 1
    _keys(people, key, group)
    _columns(people, ["person_id"], nonnull=True)
    births = _numbers(people, "birth_year", whole=True)
    ends = _numbers(people, "last_year", whole=True)
    _columns(history, ["person_id", "year"], nonnull=True)
    years = _numbers(history, "year", whole=True)
    repeated = history.duplicated(["person_id", "year"])
    _require(not repeated.any(), "Repeated person_id and year")
    amount = choices["labor_force_year"].removeprefix("LFE_POSITIVE_").lower()
    amounts = _numbers(history, amount, minimum=0)
    for other in {"total_earnings", "covered_earnings"} - {amount}:
        if other in history:
            _numbers(history, other, minimum=0)

    observed = {pid: [] for pid in people.person_id}
    records = zip(history.person_id, years, amounts, strict=True)
    for pid, year, value in records:
        if pid in observed and value is not None:
            observed[pid].append((year, value > 0))

    def bounds(pid, birth, end):
        if birth is None or end is None or end < birth + last:
            return None, None
        flags = [w for y, w in observed[pid] if first <= y - birth <= last]
        count, worked = len(flags), sum(flags)
        if percent is None:
            return worked, worked + width - count
        if count * 100 < width * percent:
            return None, None
        estimate = width * worked // count
        return estimate, estimate

    frame = people[list(key)].copy()
    rows = zip(people.person_id, births, ends, strict=True)
    pairs = (bounds(*row) for row in rows)
    inputs = list(register.groups[group].inputs)
    _require(not set(key).intersection(inputs), f"{group} key includes output")
    frame[inputs] = pd.DataFrame(pairs, index=frame.index, dtype="Int64")
    return Built(
        group, tuple(key), frame, dict(choices), rule, register.sha256
    )


def build_fifths(
    register, group, population, *, key, value, weight, choices
) -> Built:
    """Rank once on the whole registered sample.

    population must be the whole registered sample, not survivors or people
    a policy affects. This code can't check which average it was given.
    """
    spec = register.groups.get(group)
    _require(spec and spec.kind == "fifth", f"Invalid fifth group {group}")
    _options(register, group, [group], choices)
    _keys(population, key, group)
    values = _numbers(population, value)
    weights = _numbers(population, weight, minimum=0)
    _require(None not in weights, f"Missing {weight}")
    cohorts = [None] * len(population)
    if choices.get("fifth_population") == "WITHIN_BIRTH_COHORT":
        _columns(population, ["birth_cohort"], nonnull=True)
        cohorts = population.birth_cohort
    partitions = defaultdict(list)
    for i, cohort in enumerate(cohorts):
        if values[i] is not None:
            partitions[cohort].append(i)
    ranks = pd.array([None] * len(population), dtype="Int64")
    for indices in partitions.values():
        mass = [weights[i] for i in indices]
        _require(any(mass), f"{group} needs positive {weight} for ranked rows")
        ranks[indices], _ = gb.weighted_quintile_ranks(
            [values[i] for i in indices], mass
        )
    frame = population[list(key)].copy()
    column = spec.inputs[0]
    _require(column not in key, f"{group} key includes {column}")
    frame[column] = ranks
    return Built(
        group, tuple(key), frame, dict(choices), None, register.sha256
    )


def _dimension(name, spec, options, source):
    selected = [options[c] for c in spec.choices]
    band = spec.kind == "band" and len(spec.inputs) == 1
    bounds = next((o.bounds for o in selected if o.bounds), None)
    categories = []
    for i, row in enumerate(spec.rows):
        if band:
            low, high = bounds[i] if bounds else (row.lower, row.upper)
            fields = dict(lower=low, upper=high)
        else:
            fields = dict(codes=row.codes or (row.key,))
        categories.append(gb.Category(row.key, row.label, **fields))
    for entry in (*spec.quotes, *spec.gaps):
        if entry.line is not None:
            source += f", {entry.line}"
    return gb.Dimension(
        name,
        spec.heading or "[no printed heading]",
        gb.BAND if band else gb.CATEGORICAL,
        tuple(categories),
        definition=tuple(q.text for q in spec.quotes),
        source=source,
        notes=tuple(r.text for r in (*spec.gaps, *selected)),
    )


def table_scheme(register, table_id, choices, rule=None) -> gb.CategoryScheme:
    """Translate one table and its explicit choices into a fixed scheme."""
    table = register.tables.get(table_id)
    _require(table, f"Unknown table {table_id}")
    options = _options(register, table_id, table.groups, choices)
    parts = [table_id, *(choices[c].lower() for c in options)]
    if _LABOR in table.groups:
        a, b, p = _window(rule, choices)
        parts.append(f"ages_{a}_{b}" + (f"_share_{p}" if p else ""))
    else:
        _require(rule is None, f"{table_id} takes no YearsRule")
    src = register.sources[table.source]
    source = f"{src.extract} sha256 {src.sha256} lines {table.label_line}"
    label = table.total_label or "Total (not printed)"
    total = gb.Category("total", label)
    dims = [gb.Dimension("total", label, gb.TOTAL, (total,), source=source)]
    for name in table.groups:
        dims.append(_dimension(name, register.groups[name], options, source))
    return gb.CategoryScheme(
        "__".join(parts),
        table.caption,
        table.population,
        tuple(dims),
        (src.citation,),
        notes=tuple(r.text for r in (*table.quotes, *table.gaps)),
    )


def _join(frame, people, item, spec, choices, digest):
    """Look up by the build key, retaining the caller's row order."""
    name, key = item.group, list(item.key)
    expected = {c: choices[c] for c in spec.choices}
    _require(item.register_sha256 == digest, f"{name} register mismatch")
    _require(item.choices == expected, f"{name} choice mismatch")
    _require(name == _LABOR or item.rule is None, f"{name} rule mismatch")
    _keys(item.frame, key, name)
    _columns(item.frame, spec.inputs)
    _columns(people, key, nonnull=True)
    # A dict compares keys as Python does. An index can round large ids.
    rows = zip(*(item.frame[c] for c in key), strict=True)
    where = {k: i for i, k in enumerate(rows)}
    rows = zip(*(people[c] for c in key), strict=True)
    positions = [where.get(k, -1) for k in rows]
    _require(min(positions) >= 0, f"{name} missing a person")
    for c in spec.inputs:
        _require(c not in frame, f"{name} already supplies {c}")
        frame[c] = item.frame[c].array.take(positions)


def _labor_codes(frame, spec, rule):
    width = int(rule.last_age) - int(rule.first_age) + 1
    bands = [
        gb.Category(r.key, r.label, lower=r.lower, upper=r.upper)
        for r in spec.rows
    ]
    columns = [_numbers(frame, c, whole=True) for c in spec.inputs]
    for low, high in zip(*columns, strict=True):
        if low is None or high is None:
            yield spec.unclassified[0]
            continue
        _require(low <= high <= width, f"{_LABOR} invalid bounds")
        matches = (
            b.key for b in bands if b.contains(low) and b.contains(high)
        )
        yield next(matches, spec.unclassified[0])


def _cross(a, b, unclassified):
    if pd.isna(a) or pd.isna(b):
        return None
    if a in unclassified:
        return a
    return b if b in unclassified else a + ":" + b


def _prepare(frame, name, spec, rule):
    """Write the cleaned input to a new column, keeping the caller's own."""
    _columns(frame, spec.inputs)
    source = spec.inputs[0]
    column = name
    while column in frame:
        column += "_"
    if name == _LABOR:
        frame[column] = list(_labor_codes(frame, spec, rule))
    elif len(spec.inputs) > 1:
        a, b = spec.inputs
        pairs = zip(frame[a], frame[b], strict=True)
        frame[column] = [_cross(x, y, spec.unclassified) for x, y in pairs]
        source = column
    elif spec.kind == "fifth":
        codes = {row.rank: row.key for row in spec.rows}
        ranks = _numbers(frame, source, whole=True)
        _require(set(ranks) <= codes.keys() | {None}, f"Invalid {source}")
        frame[column] = [codes.get(rank) for rank in ranks]
    elif spec.kind == "band":
        limit = {"age": 120, "education_years": 17}[source]
        frame[column] = _numbers(frame, source, whole=True, maximum=limit)
    if spec.kind == "codes":
        valid = {c for row in spec.rows for c in row.codes}
        valid.update(spec.unclassified)
        clean = frame[source].astype(object).where(frame[source].notna(), None)
        _require(clean.dropna().isin(valid).all(), f"Invalid {source}")
        frame[column] = clean
    return column


def assign_table(
    register, table_id, people, *, key, choices, built=()
) -> TableGroups:
    """Assign the supplied rows in order, reusing precomputed memberships."""
    supplied = {}
    for item in built:
        _require(isinstance(item, Built), f"{table_id} expects Built inputs")
        _require(item.group not in supplied, f"{item.group} repeated Built")
        supplied[item.group] = item
    table = register.tables.get(table_id)
    _require(table, f"Unknown table {table_id}")
    rule = None
    if _LABOR in table.groups:
        _require(_LABOR in supplied, f"{_LABOR} needs a Built")
        rule = supplied[_LABOR].rule
    scheme = table_scheme(register, table_id, choices, rule)
    _keys(people, key, table_id)
    frame = people.reset_index(drop=True)
    columns, inputs, unclassified = {}, {}, {}
    for name in table.groups:
        spec = register.groups[name]
        inputs[name] = spec.inputs
        if spec.kind == "fifth" or name == _LABOR:
            _require(name in supplied, f"{name} needs a Built")
            item = supplied.pop(name)
            _join(frame, people, item, spec, choices, register.sha256)
        columns[name] = _prepare(frame, name, spec, rule)
        if spec.unclassified:
            unclassified[name] = spec.unclassified
    _require(not supplied, f"{table_id} has unneeded Built inputs")
    assignment = gb.assign_groups(
        frame,
        scheme,
        columns,
        key_columns=key,
        weight_column=None,
        unclassified_codes=unclassified,
    )
    provenance = dict(
        register_sha256=register.sha256,
        table_id=table_id,
        choices=dict(choices),
        rule=asdict(rule) if rule else None,
        inputs=inputs,
    )
    return TableGroups(scheme, assignment, provenance)
