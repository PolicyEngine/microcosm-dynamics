"""Build fixed group inputs and assign the rows of a compared table."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from math import isnan
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.estimates import group_breakdown as gb

_LABOR = "boomers_labor_force"
_INTS = {id(np.dtype(c).type) for c in np.typecodes["AllInteger"]}
_FLOATS = {id(t) for t in (float, np.float16, np.float32, np.float64)}
if np.dtype(np.longdouble).itemsize <= 8:
    _FLOATS.add(id(np.longdouble))
_NULLABLE = (pd.Float32Dtype, pd.Float64Dtype) + tuple(
    getattr(pd, f"{kind}{bits}Dtype")
    for kind in ("Int", "UInt")
    for bits in (8, 16, 32, 64)
)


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


def _scalar(x):
    type_id = id(type(x))
    if type_id in _INTS:
        return int(x)
    if type_id in _FLOATS:
        return None if isnan(x) else float(x)
    return None if x is pd.NA else x


def _number(x, error):
    kind = type(x)
    if x is None or ((kind is str or kind is np.str_) and not x.strip()):
        return np.nan
    _require((kind is int or kind is float) and -(2**51) <= x <= 2**51, error)
    return x


def _column(frame, name, kind):
    data = frame.get(name) if frame.columns.nlevels == 1 else None
    _require(isinstance(data, pd.Series), f"Check column {name}")
    dtype, error = data.dtype, f"Invalid {name}"
    native = isinstance(dtype, np.dtype)
    numeric = native and dtype.kind in "iuf" and dtype.itemsize <= 8
    if numeric or type(dtype) in _NULLABLE:
        if kind == "number":
            return data.to_numpy(dtype=float, na_value=np.nan)
        if kind == "id" and dtype.kind in "iu" and not data.hasnans:
            return data.to_numpy(dtype=dtype.kind + "8").tolist()
    elif type(dtype) is pd.CategoricalDtype:
        levels = list(data.cat.categories)
        data = (levels[i] if i >= 0 else None for i in data.cat.codes)
    else:
        text = type(dtype) is pd.StringDtype
        _require(text or (native and dtype.kind == "O"), error)
    values = map(_scalar, data)
    if kind == "number":
        return np.fromiter((_number(x, error) for x in values), float)
    return _identifiers(list(values), name) if kind == "id" else values


def _identifiers(values, column):
    if values and type(values[0]) is str:
        valid = all(type(x) is str and x.strip() for x in values)
    else:
        valid = all(type(x) is int and -(2**63) <= x < 2**64 for x in values)
    _require(valid, f"Missing or invalid {column}")
    return values


def _keys(frame, key, name):
    _require(len(frame), f"{name} has no rows")
    _require(isinstance(key, (list, tuple)) and key, f"{name} needs keys")
    for c in key:
        _require(isinstance(c, str) and c.strip(), f"{name} invalid key")
    _require(len(set(key)) == len(key), f"{name} needs distinct keys")
    columns = {c: _column(frame, c, "id") for c in key}
    rows = zip(*columns.values(), strict=True)
    positions = {k: i for i, k in enumerate(rows)}
    _require(len(positions) == len(frame), f"{name} repeats a key")
    return columns, positions


def _numbers(frame, column, *, whole=False, minimum=-(2**51), maximum=2**51):
    values = _column(frame, column, "number")
    error = f"Invalid {column}"
    present = values[~np.isnan(values)]
    if whole:
        minimum = max(minimum, 0)
        _require((present == np.floor(present)).all(), error)
    _require(((minimum <= present) & (present <= maximum)).all(), error)
    return values


def _codes(frame, column, spec):
    valid = {None, *spec.unclassified}
    valid.update(code for row in spec.rows for code in row.codes)
    clean = []
    for x in _column(frame, column, "code"):
        if x is not None:
            _require(issubclass(type(x), str), f"Invalid {column}")
            x = str.__str__(x)
        clean.append(x)
    _require(valid.issuperset(clean), f"Invalid {column}")
    return clean


def _window(rule, choices):
    def whole(x, low, high):
        x = _scalar(x)
        return type(x) in (int, float) and low <= x <= high and x == int(x)

    _require(isinstance(rule, YearsRule), f"{_LABOR} needs a YearsRule")
    a, b, p = rule.first_age, rule.last_age, rule.min_observed_percent
    ages = whole(a, 0, 120) and whole(b, int(a), 120)
    _require(ages, f"{_LABOR} invalid ages")
    share = choices["missing_years"] == "OBSERVED_SHARE"
    valid = whole(p, 1, 100) if share else p is None
    _require(valid, f"{_LABOR} invalid min_observed_percent")
    return int(a), int(b), int(p) if share else None


def _call(name, function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except gb.GroupBreakdownError:
        pass
    raise SourceGroupError(f"Invalid inputs for {name}")


def build_labor_force_years(
    register, group, people, history, *, key, choices, rule
) -> Built:
    """Count worked years and uncertainty over an inclusive age window."""
    valid = group == _LABOR and group in register.groups
    _require(valid, f"Invalid labor group {group}")
    _options(register, group, [group], choices)
    first, last, percent = _window(rule, choices)
    width = last - first + 1
    ids, _ = _keys(people, key, group)
    pids = ids.get("person_id") or _column(people, "person_id", "id")
    births = _numbers(people, "birth_year", whole=True)
    ends = _numbers(people, "last_year", whole=True)
    workers = _column(history, "person_id", "id")
    if workers:
        _require(type(pids[0]) is type(workers[0]), "Incompatible person_id")
    years = _numbers(history, "year", whole=True)
    _require(not np.isnan(years).any(), "Missing or invalid year")
    amount = choices["labor_force_year"].removeprefix("LFE_POSITIVE_").lower()
    amounts = _numbers(history, amount, minimum=0)
    for other in {"total_earnings", "covered_earnings"} - {amount}:
        if other in history:
            _numbers(history, other, minimum=0)

    observed = defaultdict(dict)
    flags = np.where(np.isnan(amounts), -1, amounts > 0).tolist()
    for pid, year, flag in zip(workers, years.tolist(), flags, strict=True):
        observed[pid][year] = flag
    distinct = sum(map(len, observed.values()))
    _require(distinct == len(years), "Repeated person_id and year")

    def bounds(pid, birth, end):
        if isnan(birth) or isnan(end) or end < birth + last:
            return None, None
        start, stop = birth + first, birth + last
        records = observed[pid].items()
        known = [v for y, v in records if start <= y <= stop and v >= 0]
        count, worked = len(known), sum(known)
        if percent is None:
            return worked, worked + width - count
        if count * 100 < width * percent:
            return None, None
        estimate = width * worked // count
        return estimate, estimate

    out = people[list(key)].copy()
    pairs = map(bounds, pids, births.tolist(), ends.tolist())
    inputs = list(register.groups[group].inputs)
    _require(not set(key).intersection(inputs), f"{group} key includes output")
    out[inputs] = pd.DataFrame(pairs, index=out.index, dtype="Int64")
    return Built(group, tuple(key), out, dict(choices), rule, register.sha256)


def build_fifths(
    register, group, population, *, key, value, weight, choices
) -> Built:
    """Rank once on the whole registered sample.

    population must be the whole registered sample, not survivors or people
    a policy affects. This code can't check which average it was given.
    A cut halfway between adjacent float64 values rounds to one of them,
    so both values can share a fifth.
    When two weighted values are a few floats apart, their midpoint can
    round up onto a zero-weight value between them, which then falls in
    the lower fifth. No weighted result changes.
    """
    spec = register.groups.get(group)
    _require(spec and spec.kind == "fifth", f"Invalid fifth group {group}")
    _options(register, group, [group], choices)
    _keys(population, key, group)
    values = _numbers(population, value)
    weights = _numbers(population, weight, minimum=0)
    _require(not np.isnan(weights).any(), f"Missing {weight}")
    cohorts = [None] * len(population)
    if choices.get("fifth_population") == "WITHIN_BIRTH_COHORT":
        cohorts = _column(population, "birth_cohort", "id")
    partitions = defaultdict(list)
    for i in np.flatnonzero(~np.isnan(values)):
        partitions[cohorts[i]].append(i)
    ranks = pd.array([None] * len(population), dtype="Int64")
    for indices in partitions.values():
        mass = weights[indices]
        _require(any(mass), f"{group} needs positive {weight} for ranked rows")
        ranks[indices], _ = _call(
            group, gb.weighted_quintile_ranks, values[indices], mass
        )
    out = population[list(key)].copy()
    column = spec.inputs[0]
    _require(column not in key, f"{group} key includes {column}")
    out[column] = ranks
    return Built(group, tuple(key), out, dict(choices), None, register.sha256)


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
    entries = (*spec.quotes, *spec.gaps)
    source += "".join(f", {e.line}" for e in entries if e.line is not None)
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


def _join(people, ids, item, spec, choices, digest):
    """Look up by the build key, retaining the caller's row order."""
    name, key = item.group, item.key
    expected = {c: choices[c] for c in spec.choices}
    _require(item.register_sha256 == digest, f"{name} register mismatch")
    _require(item.choices == expected, f"{name} choice mismatch")
    _require(name == _LABOR or item.rule is None, f"{name} rule mismatch")
    for c in spec.inputs:
        _require(c not in people, f"{name} already supplies {c}")
    keys, where = _keys(item.frame, key, name)
    for c in key:
        if c not in ids:
            ids[c] = _column(people, c, "id")
        _require(type(ids[c][0]) is type(keys[c][0]), f"Incompatible {c}")
    rows = zip(*(ids[c] for c in key), strict=True)
    positions = [where.get(k, -1) for k in rows]
    _require(min(positions) >= 0, f"{name} missing a person")
    if name == _LABOR:
        codes = list(_labor_codes(item.frame, spec, item.rule))
    else:
        source = spec.inputs[0]
        names = {row.rank: row.key for row in spec.rows}
        ranks = _numbers(
            item.frame, source, whole=True, minimum=1, maximum=len(names)
        )
        codes = [names.get(rank) for rank in ranks]
    return [codes[i] for i in positions]


def _labor_codes(frame, spec, rule):
    width = int(rule.last_age) - int(rule.first_age) + 1
    columns = [_numbers(frame, c, whole=True) for c in spec.inputs]
    for low, high in zip(*columns, strict=True):
        if isnan(low) or isnan(high):
            yield spec.unclassified[0]
            continue
        _require(low <= high <= width, f"{_LABOR} invalid bounds")
        matches = (
            r.key
            for r in spec.rows
            if (r.lower is None or low >= r.lower)
            and (r.upper is None or high <= r.upper)
        )
        yield next(matches, spec.unclassified[0])


def _cross(a, b, unclassified):
    if a is None or b is None:
        return None
    if a in unclassified:
        return a
    return b if b in unclassified else a + ":" + b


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
    ids, _ = _keys(people, key, table_id)
    frame = people[list(key)].copy()
    columns, inputs, unclassified, codes = {}, {}, {}, {}
    for name in table.groups:
        spec = register.groups[name]
        inputs[name] = spec.inputs
        source = spec.inputs[0]
        column = name
        while column in people:
            column += "_"
        columns[name] = column
        if spec.kind == "fifth" or name == _LABOR:
            _require(name in supplied, f"{name} needs a Built")
            item = supplied.pop(name)
            values = _join(people, ids, item, spec, choices, register.sha256)
        elif spec.kind == "band":
            limit = {"age": 120, "education_years": 17}[source]
            values = _numbers(people, source, whole=True, maximum=limit)
        elif len(spec.inputs) == 1:
            values = codes[source] = _codes(people, source, spec)
        else:
            pairs = zip(*(codes[c] for c in spec.inputs), strict=True)
            values = [_cross(a, b, spec.unclassified) for a, b in pairs]
        frame[column] = values
        if spec.unclassified:
            unclassified[name] = spec.unclassified
    _require(not supplied, f"{table_id} has unneeded Built inputs")
    assignment = _call(
        table_id,
        gb.assign_groups,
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
        rule=asdict(YearsRule(*_window(rule, choices))) if rule else None,
        inputs=inputs,
    )
    return TableGroups(scheme, assignment, provenance)
