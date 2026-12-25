"""Read the versioned register of compared table labels and their sources."""

import json
import re
from collections.abc import Mapping
from dataclasses import MISSING, dataclass, fields, is_dataclass
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType
from typing import get_args, get_origin

REGISTER_FILE = (
    Path(__file__).resolve().parents[3]
    / "data/external/compared_table_groups_v1.json"
)
_VERSION = "populace_dynamics.compared_table_groups.v1"
Bounds = tuple[int | None, int | None]


class RegisterError(ValueError):
    """A register entry or its supporting extract is inconsistent."""


@dataclass(frozen=True)
class Source:
    citation: str
    extract: str
    sha256: str


@dataclass(frozen=True)
class Column:
    test: str
    label: str
    scenario: str
    option: int | None = None


@dataclass(frozen=True)
class Quote:
    text: str
    line: int


@dataclass(frozen=True)
class Gap:
    text: str
    line: int | None
    origin: str


@dataclass(frozen=True)
class Table:
    source: str
    label_line: int
    caption: str
    period: str
    columns: tuple[Column, ...]
    statistic: str
    unit: str
    population: str
    denominator: str
    total_label: str | None
    groups: tuple[str, ...]
    quotes: tuple[Quote, ...]
    gaps: tuple[Gap, ...]


@dataclass(frozen=True)
class Row:
    key: str
    label: str
    codes: tuple[str, ...] | None = None
    lower: int | None = None
    upper: int | None = None
    rank: int | None = None


@dataclass(frozen=True)
class Group:
    source: str
    heading: str
    kind: str
    inputs: tuple[str, ...]
    rows: tuple[Row, ...]
    unclassified: tuple[str, ...]
    choices: tuple[str, ...]
    quotes: tuple[Quote, ...]
    gaps: tuple[Gap, ...]


@dataclass(frozen=True)
class Option:
    text: str
    bounds: tuple[Bounds, ...] | None = None
    refused: str | None = None


@dataclass(frozen=True)
class Choice:
    question: str
    options: Mapping[str, Option]


@dataclass(frozen=True)
class NotCovered:
    """A table, or part of one, that the register leaves out, and why.

    The list doesn't name every table in the three sources.
    """

    table: str
    status: str
    reason: str
    needs: str


@dataclass(frozen=True)
class Register:
    schema_version: str
    sources: Mapping[str, Source]
    tables: Mapping[str, Table]
    groups: Mapping[str, Group]
    choices: Mapping[str, Choice]
    not_covered: tuple[NotCovered, ...]
    sha256: str


def _check(condition, entry, message):
    if not condition:
        raise RegisterError(f"{entry}: {message}")


def _once(items, entry, name):
    """Refuse an item listed twice."""
    again = {item for item in items if items.count(item) > 1}
    _check(not again, entry, f"repeated {name} {again}")


class _Object(dict):
    """Keep duplicate field names until we know their enclosing path."""

    def __init__(self, pairs):
        super().__init__()
        self.repeated = []
        for key, value in pairs:
            if key in self:
                self.repeated.append(key)
            self[key] = value


def _decode(value, cls, path):
    """Use the dataclass annotations as the JSON schema."""
    if isinstance(value, _Object):
        _check(not value.repeated, path, f"repeated {value.repeated}")
    if type(None) in get_args(cls):
        if value is None:
            return None
        cls = get_args(cls)[0]
    if get_origin(cls) is tuple:
        _check(isinstance(value, list), path, "expected list")
        item, tail = get_args(cls)
        if tail is not Ellipsis:
            _check(len(value) == 2, path, "expected a pair of bounds")
        return tuple(
            _decode(v, item, f"{path}[{i}]") for i, v in enumerate(value)
        )
    if get_origin(cls) is Mapping:
        _check(isinstance(value, dict), path, "expected mapping")
        item = get_args(cls)[1]
        return MappingProxyType(
            {k: _decode(v, item, f"{path}.{k}") for k, v in value.items()}
        )
    if is_dataclass(cls):
        _check(isinstance(value, dict), path, "expected object")
        extra = value.keys() - {f.name for f in fields(cls)}
        _check(not extra, path, f"unknown fields {extra}")
        args = {}
        for f in fields(cls):
            name = f.name
            if name not in value:
                _check(f.default is not MISSING, path, f"missing {name}")
                continue
            if f.default is None and name not in ("lower", "upper"):
                _check(value[name] is not None, path, f"null {name}")
            args[name] = _decode(value[name], f.type, f"{path}.{name}")
        return cls(**args)
    _check(type(value) is cls, path, f"expected {cls.__name__}")
    blank = cls is str and not value.strip()
    _check(not blank or path.endswith(".heading"), path, "blank text")
    return value


def _key(key, entry):
    _check(re.fullmatch("[a-z][a-z0-9_]*", key), entry, f"bad key {key}")


def _bands(bounds, count, entry):
    _check(len(bounds) == count, entry, "wrong number of bounds")
    previous = None
    for i, (low, high) in enumerate(bounds):
        if low is not None and high is not None:
            _check(low <= high, entry, f"reversed band {i}")
        if i:
            _check(
                previous is not None and low == previous + 1,
                entry,
                f"overlap, gap or wrong order at band {i}",
            )
        previous = high


def _group(key, group, raw_rows, choices):
    rows = group.rows
    rules = {"band": {"lower", "upper"}, "codes": {"codes"}, "fifth": {"rank"}}
    _check(group.kind in rules, key, "unknown kind")
    _check(group.inputs, key, "empty inputs")
    _check(rows, key, "empty rows")
    rule = rules[group.kind]
    for cid in group.choices:
        _check(cid in choices, key, f"unknown choice {cid}")
        options = choices[cid].options
        if any(o.bounds is not None for o in options.values()):
            _check(group.kind == "band", key, "unexpected choice bounds")
            rule = set()
            for name, option in options.items():
                if option.refused is None:
                    _bands(
                        option.bounds or (), len(rows), f"{key}.{cid}.{name}"
                    )
    for row, raw in zip(rows, raw_rows, strict=True):
        entry = f"{key}.{row.key}"
        _key(row.key, entry)
        _check(raw.keys() - {"key", "label"} == rule, entry, "wrong row rule")
        _check(row.codes != (), entry, "empty codes")
    codes = [code for r in rows for code in r.codes or ()]
    _once([*group.unclassified, *codes], key, "code")
    _once([r.key for r in rows], key, "row key")
    _once([r.label for r in rows], key, "label")
    _once(group.choices, key, "choice")
    if group.kind == "fifth":
        _check([r.rank for r in rows] == [1, 2, 3, 4, 5], key, "bad fifths")
    if group.kind == "band" and rule:
        _bands([(r.lower, r.upper) for r in rows], len(rows), key)


def _validate(reg, raw):
    _check(reg.schema_version == _VERSION, "schema_version", "unknown")
    for row in reg.not_covered:
        allowed = ("baseline_supplement", "unsupported", "withheld")
        _check(row.status in allowed, row.table, "unknown status")
    _once([row.table for row in reg.not_covered], "not_covered", "table")
    for key, choice in reg.choices.items():
        _key(key, "choices")
        options = choice.options
        _check(len(options) >= 2, key, "too few options")
        usable = [o for o in options.values() if o.refused is None]
        _check(usable, key, "no usable option")
        for name, opt in options.items():
            valid = opt.refused is None or opt.bounds is None
            _check(valid, f"{key}.{name}", "bounds on a refused option")
    for key, item in (*reg.tables.items(), *reg.groups.items()):
        _key(key, key)
        _check(item.source in reg.sources, key, f"bad source {item.source}")
        _check(item.quotes or item.gaps, key, "no quote or gap")
        for quote in item.quotes:
            _check(quote.line > 0, key, "bad quote line")
        for gap in item.gaps:
            _check(gap.origin in ("source", "model"), key, "bad gap origin")
            valid = gap.origin == "model" if gap.line is None else gap.line > 0
            _check(valid, key, "bad gap line")
    for key, table in reg.tables.items():
        valid = table.columns and table.groups and table.label_line > 0
        _check(valid, key, "invalid table")
        numbered = key == "minimum_benefit_table_6_2025"
        for col in table.columns:
            _check(col.scenario in ("baseline", "reform"), key, "bad scenario")
            _check((col.option is not None) == numbered, key, "bad option")
        _once([c.option for c in table.columns if numbered], key, "option")
        _once(table.columns, key, "column")
        _once(table.groups, key, "group")
        for gid in table.groups:
            _check(gid in reg.groups, key, f"unknown group {gid}")
            matches = reg.groups[gid].source == table.source
            _check(matches, key, f"wrong source for {gid}")
    for key, group in reg.groups.items():
        _group(key, group, raw["groups"][key]["rows"], reg.choices)
    tables = reg.tables.values()
    unused = reg.sources.keys() - {t.source for t in tables}
    unused |= reg.groups.keys() - {g for t in tables for g in t.groups}
    unused |= reg.choices.keys() - {
        c for g in reg.groups.values() for c in g.choices
    }
    _check(not unused, "register", f"unused entries {unused}")


def load_register(path=REGISTER_FILE) -> Register:
    content = Path(path).read_bytes()
    try:
        raw = json.loads(content, object_pairs_hook=_Object)
    except ValueError as exc:
        raise RegisterError(f"register: {exc}") from exc
    _check(isinstance(raw, dict), "register", "expected object")
    _check("sha256" not in raw, "register", "unexpected sha256")
    raw["sha256"] = sha256(content).hexdigest()
    register = _decode(raw, Register, "register")
    _validate(register, raw)
    return register


def _spaces(text):
    return re.sub(" +", " ", text)


def _labels(table, groups, line):
    data = json.loads(line)
    if _spaces(data["caption"]) != _spaces(table.caption):
        return False
    columns = data["columns"]
    blocks = data["groups"]
    expected = [(g.heading, [r.label for r in g.rows]) for g in groups]
    if isinstance(columns[0], dict):
        columns = columns[0]["labels"]
        expected.insert(0, (table.total_label, []))
    elif table.total_label is not None:
        # The year heads the block. The first label is its total.
        blocks = [
            b for b in blocks if _spaces(b["group"]) == _spaces(table.period)
        ]
        if len(expected) != 1 or expected[0][0]:
            return False
        expected = [(table.period, [table.total_label, *expected[0][1]])]
    remaining = map(_spaces, columns)
    if not all(_spaces(col.label) in remaining for col in table.columns):
        return False
    actual = [(b["group"], b["labels"]) for b in blocks]

    def normalized(pairs):
        return [
            (_spaces(h), list(map(_spaces, labels))) for h, labels in pairs
        ]

    return normalized(actual) == normalized(expected)


def check_against_extract(
    register: Register, source: str, content: bytes
) -> None:
    """Check one source by id against the original, unmodified bytes."""
    _check(source in register.sources, source, "unknown source")
    digest = register.sources[source].sha256
    _check(sha256(content).hexdigest() == digest, source, "hash mismatch")
    key = source
    try:
        body = _spaces(content.decode())
        lines = body.splitlines()
        for key, item in (*register.tables.items(), *register.groups.items()):
            if item.source != source:
                continue
            for q in item.quotes:
                found = _spaces(q.text) in lines[q.line - 1]
                _check(found, key, f"missing quote on line {q.line}")
            if isinstance(item, Table):
                for name in ("statistic", "unit", "population"):
                    value = _spaces(getattr(item, name))
                    _check(value and value in body, key, f"missing {name}")
                groups = [register.groups[k] for k in item.groups]
                line = item.label_line
                valid = _labels(item, groups, lines[line - 1])
                _check(valid, key, f"labels differ on line {line}")
    except (
        KeyError,
        IndexError,
        TypeError,
        UnicodeError,
        json.JSONDecodeError,
    ) as exc:
        raise RegisterError(f"{key}: invalid extract") from exc
