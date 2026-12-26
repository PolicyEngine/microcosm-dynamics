"""A run that writes each year to disk, stops, and goes on.

:class:`YearRunner` runs the yearly loop one year at a time and writes every
year into a folder. After a stop :meth:`YearRunner.resume` goes on from the
last whole year. **A run that stopped gives the same tables as one that
didn't**, because the folder also holds what isn't in the yearly table: the
next free number, each person's place in the random streams, the deaths and
departures so far, and what single steps have written down::

    card.json  reserved.npz  schedule/2028.npz ...
    2025/   frame.npz  ids.npz  flows.npz  more tables  year.json
    2026/   ...

* ``frame`` is the yearly table.
* ``ids`` has whoever got a place in this year, in the order of the places.
  All years together have every number that the run ever used.
* ``flows`` has the year's births, arrivals, deaths and departures, in the
  order in which they were declared. Then comes a line for each newcomer
  whose spouse had died or left before; only there ``outcome`` is filled.
* ``cohort``, in a year with arrivals, has them with the weights that the
  year used.
* ``keeps`` and the tables ``keep-...`` have what the steps remember.
* ``year.json`` has the next free number, the digest of each table, and the
  digest of the year before.

A year is written as ``2026.part`` and gets its name when all of it is there.

A refusal is a :class:`~populace_dynamics.joined.run_calendar.JoinedRunError`
that names years and tables, never a person. What the steps, the ledger and
:func:`~populace_dynamics.open_population.harness.assemble` refuse comes
through as it is.

**The places.** At the start everybody in the first table and in every
scheduled year gets 0, 1, 2 and so on, by rising number. After each year its
newborns follow. So nobody can draw for them in the year of their birth.

**What the store can't see.** A step that remembers something has to say so
in ``keeps``. Whatever else the run is made from belongs in the card's
``inputs``. At a resume the caller makes the steps and rates anew.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import zipfile
import zlib
from collections.abc import (
    Callable,
    Iterable,
    Iterator,
    Mapping,
    MutableMapping,
)
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import date
from functools import partial
from itertools import pairwise
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, NoReturn, Protocol

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import (
    PopulationAccountingError,
    PopulationEventKind,
)
from populace_dynamics.engine.entrant_schedule import EntrantSchedule
from populace_dynamics.engine.loop import (
    SCHEDULED_ENTRIES_KEY,
    FrameStep,
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
    ProjectionEngine,
    SyntheticPersonIdAllocator,
)
from populace_dynamics.engine.rng import MODULE_ORDER, ProjectionRNGRegistry
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    exact_number,
    plain_int,
)
from populace_dynamics.open_population.errors import AccountingIdentityError
from populace_dynamics.open_population.events import EventLedger, FlowEvent
from populace_dynamics.open_population.exits import EmigrationHazard
from populace_dynamics.open_population.gates import GATE_METADATA_KEYS
from populace_dynamics.open_population.harness import (
    RNG_STREAM_MODES,
    Assembled,
    assemble,
)
from populace_dynamics.open_population.relational import ArrivalWithoutSpouse
from populace_dynamics.open_population.schedule import SCHEDULE_PROVENANCE_KEY
from populace_dynamics.open_population.streams import DirectRNGStreams

__all__ = [
    "CloseYear",
    "LogOf",
    "Repeated",
    "RunCard",
    "YearRunner",
    "past_years",
    "read_table",
    "read_year",
    "same_run",
    "table_digest",
    "write_table",
    "years_done",
]

ScheduleBuilder = Callable[
    [SyntheticPersonIdAllocator], EntrantSchedule | Mapping[int, pd.DataFrame]
]

_SLOTS = tuple(slot.value for slot in MODULE_ORDER)
#: The tables that the store itself writes in a year.
_OWN = ("frame", "ids", "flows", "cohort", "keeps")
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_YEAR = re.compile(r"[1-9][0-9]{0,3}")
_LAST_YEAR = 9998


def _refuse(code: str, detail: str) -> NoReturn:
    raise JoinedRunError(code, detail)


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _hash(value: object) -> str:
    return hashlib.sha256(_json(value).encode()).hexdigest()


# Cells and tables


def _cell(cell: object) -> list | None:
    """The cell's type and what it says, or None for any other type."""
    kind = type(cell)
    if cell is None:
        return ["none"]
    if cell is pd.NA:
        return ["NA"]
    if kind is float:
        return ["nan"] if cell != cell else ["float", cell.hex()]
    if kind is int:
        return ["int", hex(cell)]
    if kind is date:
        return ["date", cell.isoformat()]
    if kind is str or kind is bool:
        return [kind.__name__, cell]
    return None


_CELLS: dict[str, Callable[..., object]] = {
    "none": lambda: None,
    "NA": lambda: pd.NA,
    "nan": lambda: np.nan,
    "float": float.fromhex,
    "int": lambda text: int(text, 16),
    "date": date.fromisoformat,
    "str": str,
    "bool": bool,
}


def _is_number(dtype: object) -> bool:
    return (
        isinstance(dtype, np.dtype)
        and dtype.kind in "biuf"
        and dtype.itemsize <= 8
    )


_NULLABLE = (
    pd.arrays.IntegerArray,
    pd.arrays.FloatingArray,
    pd.arrays.BooleanArray,
)


def _own_cells(column: pd.Series | pd.Index) -> Any:
    """The cells as NumPy's array, or as pandas' own if it has no other."""
    cells = column.array
    if type(cells) is pd.arrays.NumpyExtensionArray:
        return cells.to_numpy()
    return cells


def _packed_cells(cells: Any, what: str) -> tuple[dict, list[np.ndarray]]:
    """A column as a line for the header, and one or two arrays."""
    dtype = cells.dtype
    if _is_number(dtype):
        return {"type": dtype.str}, [cells]
    if isinstance(cells, _NULLABLE):
        missing = np.asarray(cells.isna(), dtype=bool)
        plain = cells.to_numpy(dtype=dtype.numpy_dtype, na_value=0)
        return {"type": str(dtype)}, [plain, missing]
    line: dict[str, object] = {"type": "object"}
    if isinstance(dtype, pd.StringDtype):
        missing_as = "NA" if dtype.na_value is pd.NA else "nan"
        line = {"type": "string", "storage": dtype.storage, "na": missing_as}
    elif dtype != np.dtype(object):
        _refuse("CANNOT_STORE", f"{what} has the type {dtype}")
    codes = np.empty(len(cells), dtype=np.int64)
    places: dict[tuple, int] = {}
    for row, cell in enumerate(cells):
        found = _cell(cell)
        if found is None:
            _refuse(
                "CANNOT_STORE",
                f"{what} has a cell of the type {type(cell).__name__}",
            )
        codes[row] = places.setdefault(tuple(found), len(places))
    return line | {"cells": [list(found) for found in places]}, [codes]


def _cells(line: Mapping[str, Any], arrays: Iterator[np.ndarray]) -> Any:
    """The column again, from its line and its arrays."""
    kind, first = line["type"], next(arrays)
    if kind not in ("object", "string"):
        dtype = pd.api.types.pandas_dtype(kind)
        if isinstance(dtype, np.dtype):
            return first
        return dtype.construct_array_type()(first, next(arrays))
    different = np.empty(len(line["cells"]), dtype=object)
    for place, (name, *said) in enumerate(line["cells"]):
        different[place] = _CELLS[name](*said)
    cells = different[first]
    if kind == "object":
        return cells
    missing_as = pd.NA if line["na"] == "NA" else np.nan
    dtype = pd.StringDtype(line["storage"], na_value=missing_as)
    return pd.array(cells, dtype=dtype)


def _packed_index(index: pd.Index, what: str) -> tuple[dict, list]:
    name = _cell(index.name)
    if name is None or isinstance(index, pd.MultiIndex):
        _refuse("CANNOT_STORE", f"{what} have more than one level or name")
    if isinstance(index, pd.RangeIndex):
        steps = [index.start, index.stop, index.step]
        return {"type": "range", "steps": steps, "name": name}, []
    line, arrays = _packed_cells(_own_cells(index), what)
    return line | {"name": name}, arrays


def _index(line: Mapping[str, Any], arrays: Iterator[np.ndarray]) -> pd.Index:
    kind, *said = line["name"]
    name = _CELLS[kind](*said)
    if line["type"] == "range":
        return pd.RangeIndex(*line["steps"], name=name)
    cells = _cells(line, arrays)
    return pd.Index(cells, dtype=cells.dtype, name=name)


def _packed(table: pd.DataFrame) -> tuple[bytes, list[np.ndarray]]:
    """The table as a header and arrays of numbers."""
    if type(table) is not pd.DataFrame:
        _refuse(
            "CANNOT_STORE",
            f"a plain table is needed, not {type(table).__name__}",
        )
    if table.attrs:
        _refuse("CANNOT_STORE", "the table has attrs, which no file keeps")
    parts = [
        _packed_index(table.index, "the row labels"),
        _packed_index(table.columns, "the column names"),
    ]
    for place, name in enumerate(table.columns):
        what = f"column {name}" if isinstance(name, str) else "a column"
        parts.append(_packed_cells(_own_cells(table.iloc[:, place]), what))
    header = {"rows": len(table), "parts": [line for line, _ in parts]}
    return _json(header).encode(), [one for _, own in parts for one in own]


def _table(header: bytes, arrays: list[np.ndarray]) -> pd.DataFrame:
    said, left = json.loads(header), iter(arrays)
    index, names, *lines = said["parts"]
    index, names = _index(index, left), _index(names, left)
    columns = {}
    for place, line in enumerate(lines):
        cells = _cells(line, left)
        # Without the type pandas would take objects for text.
        columns[place] = pd.Series(cells, dtype=cells.dtype)
    table = pd.DataFrame(columns, index=pd.RangeIndex(said["rows"]))
    table.index, table.columns = index, names
    return table


def _digest(header: bytes, arrays: Iterable[np.ndarray]) -> str:
    """A hash of the content. All that are not a number count as one."""
    found = hashlib.sha256(header)
    for array in arrays:
        if array.dtype.kind == "f":
            array = np.where(
                np.isnan(array), array.dtype.type(np.nan), array
            ).astype(array.dtype)
        found.update(np.ascontiguousarray(array).tobytes())
    return found.hexdigest()


def table_digest(table: pd.DataFrame) -> str:
    """A hash of the table: every cell and type, the names and the rows.

    It's the one that :func:`write_table` gives, whatever the file's bytes.
    """
    return _digest(*_packed(table))


def _same_cells(one: Any, two: Any) -> bool:
    """Whether two columns agree in type and in each cell and its type."""
    if one.dtype != two.dtype or len(one) != len(two):
        return False
    if _is_number(one.dtype):
        return one.tobytes() == two.tobytes()
    if isinstance(one, _NULLABLE):
        plain, known = one.dtype.numpy_dtype, ~one.isna()
        return np.array_equal(known, ~two.isna()) and _same_cells(
            one[known].to_numpy(plain), two[known].to_numpy(plain)
        )
    return all(
        type(a) is type(b) and repr(a) == repr(b)
        for a, b in zip(one, two, strict=True)
    )


def _came_back(table: pd.DataFrame, back: pd.DataFrame) -> bool:
    """Compare a table with what its file gives, without the file's form."""
    for one, two in ((table.index, back.index), (table.columns, back.columns)):
        if (
            type(one) is not type(two)
            or repr(one.name) != repr(two.name)
            or not _same_cells(_own_cells(one), _own_cells(two))
        ):
            return False
    return all(
        _same_cells(
            _own_cells(table.iloc[:, place]), _own_cells(back.iloc[:, place])
        )
        for place in range(len(table.columns))
    )


def write_table(table: pd.DataFrame, path: str | Path) -> str:
    """Write a table, read it back, compare it and give its digest.

    Columns can hold numbers, nullable numbers, text, or a mixture of text,
    Python's numbers, yes and no, dates, ``None``, ``nan`` and ``pd.NA``.
    Anything else is refused, and so is a table that doesn't come back with
    every cell and type as it was.
    """
    header, arrays = _packed(table)
    named = {str(place): array for place, array in enumerate(arrays)}
    with open(path, "wb") as file:
        words = np.frombuffer(header, dtype=np.uint8)
        np.savez_compressed(file, allow_pickle=False, header=words, **named)
        file.flush()
        os.fsync(file.fileno())
    if not _came_back(table, read_table(path)):
        _refuse(
            "CANNOT_STORE", f"{Path(path).name} didn't come back as it was"
        )
    return _digest(header, arrays)


def _load(path: str | Path) -> tuple[bytes, list[np.ndarray]]:
    with np.load(path, allow_pickle=False) as file:
        arrays = [file[str(place)] for place in range(len(file.files) - 1)]
        return file["header"].tobytes(), arrays


#: What a broken or missing file can raise.
_BROKEN = (
    *(OSError, EOFError, ValueError, LookupError, TypeError, AttributeError),
    *(ArithmeticError, RuntimeError, StopIteration),
    *(zipfile.BadZipFile, zlib.error),
)


def read_table(path: str | Path) -> pd.DataFrame:
    """The table that :func:`write_table` wrote."""
    try:
        return _table(*_load(path))
    except _BROKEN as error:
        raise JoinedRunError(
            "NOT_STORED", f"{Path(path).name} is no table of this store"
        ) from error


def _checked(path: Path, digest: object, where: str) -> pd.DataFrame:
    """The table, if its content still has this digest."""
    try:
        header, arrays = _load(path)
        if _digest(header, arrays) == digest:
            return _table(header, arrays)
    except _BROKEN:
        pass
    _refuse("YEAR_CHANGED", f"{where} isn't what the run wrote")


# What steps remember


def _tree(value: object, table_of: Callable[[pd.DataFrame], list]) -> list:
    """Numbers, texts, and lists and mappings of these, as JSON keeps them.

    ``table_of`` says what stands for a table.
    """
    if isinstance(value, pd.DataFrame):
        return table_of(value)
    found = _cell(value)
    if found is not None:
        return found
    if isinstance(value, np.generic) and _is_number(value.dtype):
        return ["number", value.dtype.str, value.tobytes().hex()]
    kind = type(value)
    if kind is list or kind is tuple:
        return [kind.__name__, [_tree(one, table_of) for one in value]]
    if kind is dict:
        pairs = [
            [_tree(key, table_of), _tree(one, table_of)]
            for key, one in value.items()
        ]
        return ["dict", pairs]
    _refuse("CANNOT_STORE", f"a kept value of the type {kind.__name__}")


def _value(tree: list, tables: Iterable[pd.DataFrame] = ()) -> Any:
    """The value again; ``tables`` are the ones that ``tree`` counts."""
    kind, *said = tree
    if kind == "table":
        return tables[said[0]].copy()
    if kind == "number":
        dtype, content = said
        return np.frombuffer(bytes.fromhex(content), dtype=dtype)[0]
    if kind in ("list", "tuple"):
        values = [_value(one, tables) for one in said[0]]
        return values if kind == "list" else tuple(values)
    if kind == "dict":
        return {_value(k, tables): _value(v, tables) for k, v in said[0]}
    return _CELLS[kind](*said)


def _by_digest(table: pd.DataFrame) -> list:
    return ["digest", table_digest(table)]


def _no_table(table: pd.DataFrame) -> NoReturn:
    _refuse("CANNOT_STORE", "the schedule's record holds a table")


def _taking(tables: list[pd.DataFrame]) -> Callable[[pd.DataFrame], list]:
    """Put a copy of each table into the list; its place stands for it."""

    def take(table: pd.DataFrame) -> list:
        tables.append(table.copy())
        return ["table", len(tables) - 1]

    return take


@dataclass(frozen=True)
class LogOf:
    """A mapping by year in which a step writes down what it did.

    Each year keeps ``log[year]``, if there is one: a table, or numbers,
    texts, dates, and lists, tuples and mappings of all these. At a resume
    all years go back into the caller's empty mapping. An entry is settled
    once its year is written. So an entry of another year is refused, and so
    is a year that a step changes or takes out later.
    """

    log: MutableMapping[int, Any]

    def __post_init__(self) -> None:
        if not isinstance(self.log, MutableMapping):
            _refuse("STATE_NOT_NAMED", "LogOf needs a mapping by year")


class Repeated:
    """An object that calls build up; use this one in its place.

    It writes down each call to ``methods`` with its arguments and its
    answer, and hands on everything else. A resume makes the same calls on
    the caller's new object and compares every answer. Within a year the
    calls of one object are repeated before those of the next.

    * A call that raises isn't written down, so it must leave the object as
      it was.
    * Only ``methods`` may change the object.
    * A call between two steps belongs to the next year. After a stop make it
      again.
    * If a method gives back a new object instead, wrap a small holder that
      changes in place and answers with a digest.
    * For :class:`~populace_dynamics.joined.lives_book.EventBook` name
      ``start``, ``add``, ``add_rows`` and ``close_year``. Never hand a new
      book the months that the first one drew: they'd count as given.
    """

    __slots__ = ("_calls", "_closed", "_methods", "_tables", "_target")

    def __init__(self, target: object, methods: tuple[str, ...]) -> None:
        if not isinstance(methods, (tuple, list)) or not methods:
            _refuse("STATE_NOT_NAMED", "Repeated needs the names of methods")
        for name in methods:
            if (
                not isinstance(name, str)
                or name.startswith("__")
                or not callable(getattr(target, name, None))
            ):
                _refuse(
                    "STATE_NOT_NAMED",
                    f"{type(target).__name__} has no method {name}",
                )
        self._target, self._methods = target, tuple(methods)
        self._calls: list[list] = []
        self._tables: list[pd.DataFrame] = []
        #: Why the object takes no calls now, if it takes none.
        self._closed: tuple[str, str] | None = None

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") or name in Repeated.__slots__:
            raise AttributeError(name)
        found = getattr(self._target, name)
        return partial(_call, self, name) if name in self._methods else found


def _call(kept: Repeated, name: str, /, *args: Any, **named: Any) -> Any:
    """Call the method, and write the call down if it answers."""
    if kept._closed is not None:
        _refuse(*kept._closed)
    # The arguments first: the method may change them.
    tables: list[pd.DataFrame] = []
    given = _tree([args, named], _taking(tables))
    answer = getattr(kept._target, name)(*args, **named)
    try:
        said = _tree(answer, _by_digest)
    except JoinedRunError as error:
        # The object has changed already, so the run can't go on.
        detail = f"the answer of {name}: {error.detail}"
        kept._closed = (error.code, detail)
        raise JoinedRunError(error.code, detail) from error
    kept._calls.append([name, len(tables), given, said])
    kept._tables += tables
    return answer


def _repeat(kept: Repeated, calls: list, tables: list, where: str) -> None:
    """Make the calls again, and compare every answer."""
    for name, count, given, said in calls:
        own, tables = tables[:count], tables[count:]
        args, named = _value(given, own)
        try:
            answer = getattr(kept._target, name)(*args, **named)
            same = _tree(answer, _by_digest) == said
        except Exception as error:
            raise JoinedRunError(
                "REPEAT_DISAGREES", f"{where}: {name} raises at the resume"
            ) from error
        if not same:
            _refuse("REPEAT_DISAGREES", f"{where}: {name} answers differently")


Keeps = Mapping[str, tuple[LogOf | Repeated, ...]]


def _checked_keeps(keeps: Keeps) -> dict[str, tuple[LogOf | Repeated, ...]]:
    if not isinstance(keeps, Mapping):
        _refuse("STATE_NOT_NAMED", "keeps must be a mapping")
    # The slots can be named by ProjectionModule, whose values are texts.
    named = {getattr(name, "value", name): own for name, own in keeps.items()}
    missing = [slot for slot in _SLOTS if slot not in named]
    if missing:
        _refuse(
            "STATE_NOT_NAMED",
            f"keeps doesn't say what these steps remember, () for nothing: "
            f"{', '.join(missing)}",
        )
    for name, own in named.items():
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            _refuse("STATE_NOT_NAMED", "a name in keeps isn't a plain word")
        if type(own) is not tuple or not all(
            isinstance(one, (LogOf, Repeated)) for one in own
        ):
            _refuse(
                "STATE_NOT_NAMED", f"{name} needs a tuple of LogOf or Repeated"
            )
    return dict(sorted(named.items()))


def _kinds(keeps: Keeps) -> dict[str, list]:
    return {
        name: [
            (
                ["LogOf"]
                if isinstance(one, LogOf)
                else ["Repeated", *one._methods]
            )
            for one in own
        ]
        for name, own in keeps.items()
    }


# The folder


@dataclass(frozen=True)
class RunCard:
    """Which run this is. A resume needs the same card.

    ``rng_streams`` is "direct" or "registry", as in ``run_gate``.
    ``inputs`` maps a name to a text, such as a hash, for whatever the run is
    made from: the start table, the schedule, the laws, the tables of rates
    and the commit of the code. The store adds the versions of Python, NumPy
    and pandas. The last year never changes, because all arrivals get their
    numbers and places before the first draw.
    """

    run_id: str
    start_year: int
    end_year: int
    draw_index: int
    rng_streams: Literal["direct", "registry"]
    inputs: Mapping[str, str]

    def __post_init__(self) -> None:
        for name in ("start_year", "end_year", "draw_index"):
            object.__setattr__(
                self, name, plain_int(getattr(self, name), name)
            )
        if not 1 <= self.start_year < self.end_year <= _LAST_YEAR:
            _refuse("BAD_CARD", "the last year must come after the first")
        if self.draw_index < 0:
            _refuse("BAD_CARD", "draw_index must be 0 or more")
        if self.rng_streams not in RNG_STREAM_MODES:
            _refuse("BAD_CARD", 'rng_streams must be "direct" or "registry"')
        if not isinstance(self.inputs, Mapping):
            _refuse("BAD_CARD", "inputs must map names to texts")
        inputs = dict(self.inputs)
        if not all(
            isinstance(text, str) and text.strip()
            for text in (self.run_id, *inputs, *inputs.values())
        ):
            _refuse(
                "BAD_CARD", "run_id and inputs need texts that aren't blank"
            )
        object.__setattr__(self, "inputs", MappingProxyType(inputs))

    def _said(self) -> dict[str, Any]:
        """The card's entries, each under its name."""
        return {
            **{
                name: getattr(self, name)
                for name in ("run_id", "start_year", "end_year")
            },
            "draw_index": self.draw_index,
            "rng_streams": self.rng_streams,
            **{f"inputs {name}": text for name, text in self.inputs.items()},
            "Python": platform.python_version(),
            "NumPy": np.__version__,
            "pandas": pd.__version__,
        }


def _write_json(path: Path, said: Mapping[str, Any]) -> None:
    with open(path, "w", encoding="utf-8") as file:
        file.write(_json(said) + "\n")
        file.flush()
        os.fsync(file.fileno())


def years_done(folder: str | Path) -> tuple[int, ...]:
    """The whole years in the folder. A missing one in between is refused."""
    folder = Path(folder)
    found = folder.iterdir() if folder.is_dir() else ()
    years = sorted(
        int(one.name)
        for one in found
        if _YEAR.fullmatch(one.name) and (one / "year.json").is_file()
    )
    for before, year in pairwise(years):
        if year != before + 1:
            _refuse("YEAR_SKIPPED", f"{year} is there, and {before + 1} isn't")
    return tuple(years)


def _year_card(folder: Path, year: int) -> dict[str, Any]:
    """What ``year.json`` says, if it still has its own digest."""
    path = folder / str(year) / "year.json"
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
        digest = said.pop("digest")
        if said["year"] == year and _hash(said) == digest:
            return said | {"digest": digest}
    except _BROKEN:
        pass
    _refuse("YEAR_CHANGED", f"{year}: year.json isn't what the run wrote")


def _saved_run(folder: Path) -> tuple[dict, dict[int, dict]]:
    """The card on disk and each year's, checked to follow each other."""
    years = years_done(folder)
    if not years or not (folder / "card.json").is_file():
        _refuse("NOTHING_TO_RESUME", "the folder has no run with a whole year")
    try:
        text = (folder / "card.json").read_text(encoding="utf-8")
        card = json.loads(text)
        start = card["run"]["start_year"]
    except _BROKEN:
        _refuse("YEAR_CHANGED", "card.json isn't what the run wrote")
    if years[0] != start:
        _refuse("YEAR_SKIPPED", f"{years[0]} is there, and {start} isn't")
    cards = {year: _year_card(folder, year) for year in years}
    before, where = _hash(card), "card.json"
    for year, said in cards.items():
        if said["before"] != before:
            _refuse("YEAR_CHANGED", f"{year} doesn't follow {where}")
        before, where = said["digest"], str(year)
    return card, cards


def _stored(folder: Path, said: Mapping[str, Any], name: str) -> pd.DataFrame:
    """One table of the year of this ``year.json``."""
    path = folder / str(said["year"]) / f"{name}.npz"
    return _checked(path, said["tables"][name], f"{said['year']}: {name}")


def read_year(
    folder: str | Path, year: int, name: str = "frame"
) -> pd.DataFrame:
    """A table of a written year, if it's still what the run wrote."""
    folder, year = Path(folder), plain_int(year, "year")
    if not (folder / str(year) / "year.json").is_file():
        _refuse("NOT_STORED", f"{year} isn't among the whole years")
    said = _year_card(folder, year)
    if name not in said["tables"]:
        _refuse("NOT_STORED", f"{year} has no such table")
    return _stored(folder, said, name)


def past_years(
    folder: str | Path, name: str
) -> Iterator[tuple[pd.DataFrame, PeriodContext]]:
    """Each year's table and context, oldest first.

    It's for a later question to the same people. The context has the period,
    the places and the streams that the year's steps had, and no metadata. So
    nobody can draw for a newborn in the year of the birth. A year without
    the table is refused; only ``cohort`` is passed over in years without
    arrivals.
    """
    folder = Path(folder)
    card, cards = _saved_run(folder)
    lacking = [
        str(year) for year, said in cards.items() if name not in said["tables"]
    ]
    if lacking and name != "cohort":
        _refuse("NOT_STORED", f"no such table in {', '.join(lacking)}")
    return _past_years(folder, card["run"], cards, name)


def _past_years(
    folder: Path, run: Mapping[str, Any], cards: Mapping[int, dict], name: str
) -> Iterator[tuple[pd.DataFrame, PeriodContext]]:
    periods = run["end_year"] - run["start_year"]
    direct = run["rng_streams"] == "direct"
    streams = (DirectRNGStreams if direct else ProjectionRNGRegistry)(
        run["draw_index"], periods
    )
    places: dict[int, int] = {}
    for year, said in cards.items():
        new = _stored(folder, said, "ids")["person_id"].tolist()
        if year == run["start_year"]:
            _give_places(places, new)
        context = PeriodContext(
            period_index=year - run["start_year"],
            year=year,
            draw_index=run["draw_index"],
            metadata=MappingProxyType({}),
            rng_registry=streams,
            person_ordinals=MappingProxyType(dict(places)),
        )
        if name in said["tables"]:
            yield _stored(folder, said, name), context
        if year != run["start_year"]:
            _give_places(places, new)


def _give_places(places: dict[int, int], people: Iterable[int]) -> None:
    for person in people:
        places[person] = len(places)


def _run_tables(folder: Path, card: Mapping[str, Any]) -> dict:
    """The run's own tables: the reserved numbers and the first schedule."""
    return {
        name: _checked(folder / f"{name}.npz", digest, name)
        for name, digest in card["tables"].items()
    }


def same_run(one: str | Path, other: str | Path) -> None:
    """Stop at the first year and table in which two runs differ.

    All tables are read, so a file that somebody changed is found too. The
    cards aren't compared: a run with another ``run_id`` or another commit
    passes if it gives the same tables.
    """
    folders = Path(one), Path(other)
    (card, years), (other_card, other_years) = map(_saved_run, folders)

    def differ(what: str) -> NoReturn:
        _refuse("RUNS_DIFFER", what)

    for year in sorted(years.keys() | other_years.keys()):
        if year not in years or year not in other_years:
            differ(f"{year} is in one of them only")
        said = years[year], other_years[year]
        for name in sorted(said[0]["tables"].keys() | said[1]["tables"]):
            if any(name not in own["tables"] for own in said):
                differ(f"{year}: only one of them has {name}")
            for folder, own in zip(folders, said, strict=True):
                _stored(folder, own, name)
            if said[0]["tables"][name] != said[1]["tables"][name]:
                differ(f"{year}: {name}")
        if said[0]["next_number"] != said[1]["next_number"]:
            differ(f"{year}: the next free number")
    for folder, own in zip(folders, (card, other_card), strict=True):
        _run_tables(folder, own)
    if card["tables"] != other_card["tables"]:
        differ("the reserved numbers or the schedule")


# Schedules


def _frames(run: Assembled) -> dict[int, pd.DataFrame]:
    return run.shared[SCHEDULED_ENTRIES_KEY]


def _schedule_again(
    frames: Mapping[int, pd.DataFrame], record: dict[str, Any] | None
) -> dict[str, Any]:
    """The argument that gives ``assemble`` this finished schedule again."""
    if record is None:
        return {"scheduled_entries": frames}

    def build(allocator: SyntheticPersonIdAllocator) -> EntrantSchedule:
        # They have the numbers that the first builder got from it.
        allocator.allocate(sum(len(frame) for frame in frames.values()))
        return EntrantSchedule(dict(frames), {}, record)

    return {"schedule_builder": build}


def _in_force(run: Assembled) -> dict[str, str]:
    """The digests of a schedule's cohorts and of its record."""
    record = _tree(run.shared[SCHEDULE_PROVENANCE_KEY], _no_table)
    cohorts = {
        str(year): table_digest(frame) for year, frame in _frames(run).items()
    }
    return cohorts | {"record": _hash(record)}


def _people(frames: Mapping[int, pd.DataFrame]) -> dict[int, list[int]]:
    return {
        year: frame["person_id"].tolist() for year, frame in frames.items()
    }


# Flows


_LINE = {
    **{"person_id": "int64", "year": "int64", "kind": "object"},
    **{"weight": "float64", "entry_kind": "object", "outcome": "object"},
}


def _flow_table(
    flows: Iterable[FlowEvent], lines: Iterable[ArrivalWithoutSpouse]
) -> pd.DataFrame:
    rows = [
        (e.person_id, e.year, e.kind.value, e.weight, e.entry_kind, None)
        for e in flows
    ]
    rows += [
        (line.person_id, line.year, None, line.weight, None, line.outcome)
        for line in lines
    ]
    columns = zip(*rows, strict=True) if rows else [()] * len(_LINE)
    return pd.DataFrame(
        {
            name: pd.Series(list(cells), dtype=dtype)
            for (name, dtype), cells in zip(
                _LINE.items(), columns, strict=True
            )
        }
    )


def _flow_events(table: pd.DataFrame) -> list[FlowEvent]:
    names = ["person_id", "year", "kind", "weight", "entry_kind"]
    rows = table.loc[table["outcome"].isna(), names]
    return [
        FlowEvent(person, year, PopulationEventKind(kind), weight, entry)
        for person, year, kind, weight, entry in rows.itertuples(
            index=False, name=None
        )
    ]


# The run


class CloseYear(Protocol):
    """The caller's last step of a year."""

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        marital: MaritalStepResult,
        flows: tuple[FlowEvent, ...],
    ) -> dict[str, pd.DataFrame]:
        """Close the year in the run's book, and give the tables to keep.

        It's called after the last slot and before the year is written.
        ``flows`` are the year's births, arrivals, deaths and departures. The
        answer maps names to tables, such as "roster", the checked table of
        :mod:`populace_dynamics.joined.yearly_table`, and "events". For the
        first year the caller hands such tables in as ``first_tables``.

        Every caller has to do this:

        * Births and arrivals of ``flows`` can be in the book already,
          because the births slot asks it for a month. Add only what's
          missing: deaths, departures, the rows of ``marital.panel``, awards
          and recoveries.
        * ``frame`` isn't a roster yet. The claiming step drops the plan's
          words, and gives a year only once the month is reached. So put back
          the word ("drawn" where there's a month, last year's "file" and
          "never"), the plan's year, and ``claimed`` as ``check_year`` wants
          it.
        * Hand the book the cells of whoever came and left within the year,
          as ``newcomers``.
        """
        ...


@dataclass
class _Year:
    """A year's folder while it's being written."""

    folder: Path
    tables: dict[str, str] = field(default_factory=dict)

    def write(self, name: str, table: pd.DataFrame) -> str:
        """Write the table, and give back its name."""
        path = self.folder / f"{name}.npz"
        try:
            self.tables[name] = write_table(table, path)
        except JoinedRunError as error:
            detail = f"{name}: {error.detail}"
            raise JoinedRunError(error.code, detail) from error
        return name

    def once(self, name: str, table: pd.DataFrame) -> str:
        """The same, but a table that's there already isn't written twice."""
        digest = table_digest(table)
        for there, own in self.tables.items():
            if own == digest:
                return there
        return self.write(name, table)


class YearRunner:
    """Runs the yearly loop, one year at a time, and writes every year.

    ``card`` says which run it is, ``modules`` are the loop's eight steps and
    ``start`` is the table of the first year. ``keeps`` has an entry for each
    of the eight slots, and more if the caller wants, such as "book". Each is
    a tuple of :class:`LogOf` and :class:`Repeated`, and ``()`` says that the
    step remembers nothing. ``close_year`` is a :class:`CloseYear`. The last
    arguments are those of ``run_gate``.

    The first year is written at once. In memory stay the present year, the
    flows so far and what the keepers hold.
    """

    def __init__(
        self,
        card: RunCard,
        modules: PeriodModules,
        start: pd.DataFrame,
        *,
        folder: str | Path,
        keeps: Keeps,
        close_year: CloseYear,
        first_tables: Mapping[str, pd.DataFrame],
        scheduled_entries: Mapping[int, pd.DataFrame] | None = None,
        schedule_builder: ScheduleBuilder | None = None,
        emigration_hazard: EmigrationHazard | None = None,
        reserved_real_ids: Iterable[int] | None = None,
        marital_step_handles_arrivals: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        self._set_up(
            card,
            folder=folder,
            keeps=keeps,
            close_year=close_year,
            hazard=emigration_hazard,
            handles_arrivals=marital_step_handles_arrivals,
            metadata=metadata,
        )
        if (self._folder / "card.json").exists() or years_done(self._folder):
            _refuse("FOLDER_IN_USE", "the folder has a run; take another one")
        self._reserved = reserved_real_ids
        self._run = self._assemble(
            start,
            modules,
            scheduled_entries=scheduled_entries,
            schedule_builder=schedule_builder,
        )
        allocator = self._run.shared["synthetic_id_allocator"]
        self._reserved = tuple(sorted(allocator.reserved_real_ids))
        self._modules = replace(modules, initialize=None)
        self._frame = self._run.frame
        self._year = card.start_year

        said = self._write_run_tables()
        self._before = _hash(said)
        everybody = set(self._frame["person_id"].tolist())
        for people in _people(_frames(self._run)).values():
            everybody.update(people)
        part = self._write_year(
            self._year, self._frame, first_tables, sorted(everybody)
        )
        # The card comes last but one: without it the folder is still free.
        _write_json(self._folder / "card.part", said)
        os.replace(self._folder / "card.part", self._folder / "card.json")
        self._name(part)
        _give_places(self._places, sorted(everybody))
        self._broken = False

    def _set_up(
        self,
        card: RunCard,
        *,
        folder: str | Path,
        keeps: Keeps,
        close_year: CloseYear,
        hazard: EmigrationHazard | None,
        handles_arrivals: bool,
        metadata: Mapping[str, Any] | None,
    ) -> None:
        """What a new run and one that goes on have in common."""
        if not isinstance(card, RunCard):
            _refuse("BAD_CARD", "a run needs a RunCard")
        if not callable(close_year):
            raise TypeError("close_year must be callable")
        metadata = dict(metadata or {})
        if set(metadata) - GATE_METADATA_KEYS:
            _refuse(
                "METADATA_REFUSED",
                f"as in run_gate only {', '.join(sorted(GATE_METADATA_KEYS))} "
                "can be metadata",
            )
        for name, own in metadata.items():
            if own is not None and not hasattr(own, "keys"):
                _refuse("METADATA_REFUSED", f"{name} needs amounts by year")
        # The caller may change its own amounts between two years.
        self._metadata = {
            name: MappingProxyType({year: own[year] for year in own.keys()})
            for name, own in metadata.items()
            if own is not None
        }
        self._card, self._folder = card, Path(folder)
        self._keeps, self._close_year = _checked_keeps(keeps), close_year
        self._hazard, self._handles_arrivals = hazard, handles_arrivals
        self._registry = ProjectionRNGRegistry(
            card.draw_index, card.end_year - card.start_year
        )
        self._places: dict[int, int] = {}
        #: The digest of each settled entry of a log, by keeper and year.
        self._logged: dict[tuple[str, int], dict[int, str]] = {}
        #: The digests of a schedule that took the place of the first one.
        self._rescheduled: dict[str, str] | None = None
        #: The same, of the run that stopped, until somebody reschedules.
        self._owed: dict[str, str] | None = None
        self._broken = True

    def _said(self) -> dict[str, Any]:
        """The entries that a resume compares, each under its name."""
        metadata = {
            name: sorted(
                (plain_int(year, "year"), str(exact_number(own[year], name)))
                for year in own
            )
            for name, own in self._metadata.items()
        }
        return self._card._said() | {
            "emigration_hazard": self._hazard is not None,
            "marital_step_handles_arrivals": self._handles_arrivals,
            "metadata": _hash(metadata),
        }

    def _assemble(
        self,
        start: pd.DataFrame,
        modules: PeriodModules,
        *,
        ledger: EventLedger | None = None,
        **how: Any,
    ) -> Assembled:
        return assemble(
            start,
            modules,
            **{
                "end_year": self._card.end_year,
                "draw_index": self._card.draw_index,
                "start_year": self._card.start_year,
                "metadata": self._metadata,
                "emigration_hazard": self._hazard,
                "reserved_real_ids": self._reserved,
                "marital_step_handles_arrivals": self._handles_arrivals,
                "kind": "gate",
                "scenario": None,
                "rng_streams": self._card.rng_streams,
            }
            | how,
            ledger=ledger,
        )

    # Writing

    def _write_run_tables(self) -> dict[str, Any]:
        """Write the reserved numbers and the schedule; give the card."""
        self._folder.mkdir(parents=True, exist_ok=True)
        schedule = self._folder / "schedule"
        if schedule.is_dir():
            # A start that broke off left them, and no card names them.
            for file in schedule.glob("*.npz"):
                if _YEAR.fullmatch(file.stem) or file.stem == "record":
                    file.unlink()
        own = _Year(self._folder)
        reserved = pd.Series(self._reserved, dtype="int64", name="person_id")
        own.write("reserved", reserved.to_frame())
        frames = _frames(self._run)
        record = self._run.shared[SCHEDULE_PROVENANCE_KEY]
        if frames or record is not None:
            schedule.mkdir(exist_ok=True)
        for year, frame in frames.items():
            own.write(f"schedule/{year}", frame)
        if record is not None:
            text = _json(_tree(record, _no_table))
            own.write("schedule/record", pd.DataFrame({"record": [text]}))
        return {
            "run": self._said(),
            "keeps": _kinds(self._keeps),
            "tables": own.tables,
        }

    def _write_year(
        self,
        year: int,
        frame: pd.DataFrame,
        more: Mapping[str, pd.DataFrame],
        born: list[int],
    ) -> Path:
        """Write all of a year into its ``.part`` folder."""
        if not isinstance(more, Mapping):
            _refuse("CANNOT_STORE", f"{year}: the tables need names")
        for name in more:
            if (
                not isinstance(name, str)
                or not _NAME.fullmatch(name)
                or name in _OWN
            ):
                _refuse(
                    "CANNOT_STORE",
                    f"{year}: a table's name must be a plain word other than "
                    f"{', '.join(_OWN)}",
                )
        part = self._folder / f"{year}.part"
        if part.exists():
            shutil.rmtree(part)
        part.mkdir()
        own = _Year(part)
        try:
            own.write("frame", frame)
            ids = pd.Series(born, dtype="int64", name="person_id")
            own.write("ids", ids.to_frame())
            flows = self._run.ledger.events_for_year(year)
            own.write("flows", _flow_table(flows, self._run.without_spouse))
            cohort = _frames(self._run).get(year)
            if cohort is not None:
                own.write("cohort", cohort)
            for name, table in sorted(more.items()):
                own.write(name, table)
            own.write("keeps", self._kept(year, own))
        except JoinedRunError as error:
            detail = f"{year}: {error.detail}"
            raise JoinedRunError(error.code, detail) from error
        allocator = self._run.shared["synthetic_id_allocator"]
        said = {
            "year": year,
            "next_number": plain_int(allocator.next_id, "next number"),
            "tables": own.tables,
            "schedule": self._rescheduled,
            "before": self._before,
        }
        said["digest"] = _hash(said)
        _write_json(part / "year.json", said)
        self._before = said["digest"]
        return part

    def _name(self, part: Path) -> None:
        """Give the finished year its name."""
        whole = part.with_suffix("")
        if whole.exists():
            if (whole / "year.json").exists():
                _refuse("FOLDER_IN_USE", f"another run wrote {whole.name}")
            shutil.rmtree(whole)
        os.replace(part, whole)

    def _kept(self, year: int, own: _Year) -> pd.DataFrame:
        """A line for each keeper; the tables in it go into own files."""
        lines = []
        for entry, keepers in self._keeps.items():
            for number, keeper in enumerate(keepers):
                tables: list[pd.DataFrame] = []
                if isinstance(keeper, LogOf):
                    place = (entry, number)
                    said = self._log_entry(place, keeper.log, year, tables)
                else:
                    if keeper._closed is not None:
                        _refuse(*keeper._closed)
                    said, tables = keeper._calls, keeper._tables
                    keeper._calls, keeper._tables = [], []
                names = [
                    own.once(f"keep-{entry}-{number}-{place}", table)
                    for place, table in enumerate(tables)
                ]
                lines.append((entry, number, _json(said), _json(names)))
        columns = ["entry", "number", "said", "tables"]
        return pd.DataFrame(lines, columns=columns)

    def _log_entry(
        self,
        place: tuple[str, int],
        log: Mapping[int, Any],
        year: int,
        tables: list[pd.DataFrame],
    ) -> list | None:
        """This year's entry of a log; all earlier ones must be as written."""
        settled = self._logged.setdefault(place, {})
        others = [key for key in log if key != year and key not in settled]
        if others:
            _refuse("CANNOT_STORE", f"a log of {place[0]} has another year")
        for past, digest in settled.items():
            if (
                past not in log
                or _hash(_tree(log[past], _by_digest)) != digest
            ):
                _refuse(
                    "CANNOT_STORE",
                    f"a log of {place[0]} no longer has {past} as written",
                )
        if year not in log:
            return None
        settled[year] = _hash(_tree(log[year], _by_digest))
        return _tree(log[year], _taking(tables))

    # The years

    @property
    def year(self) -> int:
        """The last year done."""
        return self._year

    def _ready(self) -> int:
        """The next year, if there is one and the last one went well."""
        if self._broken:
            _refuse(
                "RUN_BROKEN_OFF",
                f"{self._year + 1} broke off; resume from the folder",
            )
        if self._year >= self._card.end_year:
            _refuse("RUN_FINISHED", f"{self._year} is the last year")
        return self._year + 1

    def _project(
        self, run: Assembled, year: int, registry: ProjectionRNGRegistry
    ) -> tuple[pd.DataFrame, PeriodContext, MaritalStepResult]:
        """One call of the loop, for one year, with the whole run's context.

        The loop takes the year for the first one. So each slot gets the
        run's own period, places and generator in place of the loop's.
        """
        context = PeriodContext(
            period_index=year - self._card.start_year,
            year=year,
            draw_index=self._card.draw_index,
            metadata=MappingProxyType(run.shared),
            rng_registry=registry,
            # A copy, because the year's newborns get their places later.
            person_ordinals=MappingProxyType(dict(self._places)),
        )

        def placed(slot: str, step: Callable) -> Callable:
            def call(frame: pd.DataFrame, _: PeriodContext, *rest: Any) -> Any:
                own = registry.generator(context.period_index, slot)
                return step(frame, context, *rest[:-1], own)

            return call

        slots = {
            name: placed(name, getattr(run.modules, name)) for name in _SLOTS
        }
        cohort = _frames(run).get(year)
        try:
            result = ProjectionEngine(PeriodModules(**slots)).project(
                self._frame,
                start_year=year - 1,
                end_year=year,
                draw_index=self._card.draw_index,
                metadata={
                    SCHEDULED_ENTRIES_KEY: (
                        {} if cohort is None else {year: cohort}
                    ),
                    "synthetic_id_allocator": run.shared[
                        "synthetic_id_allocator"
                    ],
                },
            )
        except PopulationAccountingError as error:
            raise AccountingIdentityError(str(error)) from error
        marital = result.traces[-1].authoritative_marital_state
        return result.slices[-1], run.streams.bind(context), marital

    def step(self) -> pd.DataFrame:
        """Work out the next year, write it, and give its table back."""
        year = self._ready()
        self._check_owed(year)
        self._broken = True
        self._run.transitions.clear()
        self._run.without_spouse.clear()
        frame, context, marital = self._project(
            self._run, year, self._registry
        )
        flows = self._run.ledger.events_for_year(year)
        born = sorted(
            flow.person_id
            for flow in flows
            if flow.kind is PopulationEventKind.BIRTH
        )
        if any(person in self._places for person in born):
            _refuse(
                "NUMBER_USED_TWICE",
                f"{year}: a newborn's number belongs to somebody already",
            )
        more = self._close_year(frame.copy(), context, marital, flows)
        self._name(self._write_year(year, frame, more, born))
        _give_places(self._places, born)
        self._frame, self._year, self._broken = frame, year, False
        return frame.copy()

    # Going on

    @classmethod
    def resume(
        cls,
        card: RunCard,
        modules: PeriodModules,
        *,
        folder: str | Path,
        keeps: Keeps,
        close_year: CloseYear,
        schedule_builder: ScheduleBuilder | None = None,
        emigration_hazard: EmigrationHazard | None = None,
        marital_step_handles_arrivals: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> YearRunner:
        """Go on after the last whole year in the folder.

        The caller makes modules, keepers and rates anew. The first table,
        the schedule and the reserved numbers come from the folder. A
        ``schedule_builder`` takes the place of the schedule, as
        :meth:`reschedule` does. Every table of the folder is read and
        compared with its digest.
        """
        self = cls.__new__(cls)
        self._set_up(
            card,
            folder=folder,
            keeps=keeps,
            close_year=close_year,
            hazard=emigration_hazard,
            handles_arrivals=marital_step_handles_arrivals,
            metadata=metadata,
        )
        saved, years = _saved_run(self._folder)
        self._compare(saved)
        tables = _run_tables(self._folder, saved)
        events, places = [], []
        for year, said in years.items():
            found = {
                name: _stored(self._folder, said, name)
                for name in said["tables"]
            }
            events += _flow_events(found["flows"])
            places += found["ids"]["person_id"].tolist()
            if year == card.start_year:
                first = found["frame"]
        self._frame, self._year = found["frame"], year
        self._before, self._rescheduled = said["digest"], said["schedule"]
        self._owed = self._rescheduled
        self._reserved = tuple(tables.pop("reserved")["person_id"].tolist())
        self._modules = replace(modules, initialize=None)
        record = tables.pop("schedule/record", None)
        if record is not None:
            record = _value(json.loads(record["record"].iloc[0]))
        frames = {
            int(name.removeprefix("schedule/")): frame
            for name, frame in tables.items()
        }
        self._run = self._assemble(
            first,
            self._modules,
            ledger=EventLedger(events),
            **_schedule_again(dict(sorted(frames.items())), record),
        )
        self._run.stock = self._frame[list(self._run.stock)].copy()
        allocator = self._run.shared["synthetic_id_allocator"]
        allocator.next_id = said["next_number"]
        _give_places(self._places, places)
        for past in years.values():
            self._restore(past)
        if schedule_builder is not None:
            self._reschedule(schedule_builder, first)
        self._broken = False
        return self

    def _compare(self, saved: Mapping[str, Any]) -> None:
        """Refuse another run, and other keepers."""
        ours, theirs = self._said(), saved["run"]
        other = sorted(
            name
            for name in ours.keys() | theirs.keys()
            if name not in ours
            or name not in theirs
            or ours[name] != theirs[name]
        )
        if other:
            _refuse("OTHER_RUN", f"not the same as before: {', '.join(other)}")
        kinds = _kinds(self._keeps)
        other = sorted(
            name
            for name in kinds.keys() | saved["keeps"].keys()
            if kinds.get(name) != saved["keeps"].get(name)
        )
        if other:
            _refuse("OTHER_KEEPERS", f"other keepers of {', '.join(other)}")
        for name, keepers in self._keeps.items():
            for one in keepers:
                if one.log if isinstance(one, LogOf) else one._calls:
                    _refuse("OTHER_KEEPERS", f"a keeper of {name} isn't empty")

    def _restore(self, said: Mapping[str, Any]) -> None:
        """Give the keepers what they had in one year."""
        year = said["year"]
        lines = _stored(self._folder, said, "keeps")
        for entry, number, text, names in lines.itertuples(
            index=False, name=None
        ):
            keeper, kept = self._keeps[entry][number], json.loads(text)
            tables = [
                _stored(self._folder, said, name) for name in json.loads(names)
            ]
            if isinstance(keeper, Repeated):
                _repeat(keeper, kept, tables, f"{year}: {entry}")
            elif kept is not None:
                keeper.log[year] = value = _value(kept, tables)
                settled = self._logged.setdefault((entry, number), {})
                settled[year] = _hash(_tree(value, _by_digest))

    # Arrivals that depend on the run

    def reschedule(self, builder: ScheduleBuilder) -> EntrantSchedule:
        """Take another schedule of the same people, such as other weights.

        The next free number, the places, the last table and the keepers
        stay. ``schedule/`` keeps the first schedule. So after a stop the run
        needs the new one again before a year with other arrivals than the
        first schedule has: hand :meth:`resume` a ``schedule_builder``, or
        call this method. The store takes any schedule of the same people
        then, so it has to be the right one.

        The new schedule belongs to the next year. If the run stops before
        that year is written, the folder knows nothing of it. So make this
        call again after such a stop.
        """
        self._ready()
        first = read_year(self._folder, self._card.start_year)
        return self._reschedule(builder, first)

    def _reschedule(
        self, builder: ScheduleBuilder, first: pd.DataFrame
    ) -> EntrantSchedule:
        built = []

        def build(allocator: SyntheticPersonIdAllocator) -> object:
            built.append(builder(allocator))
            return built[0]

        old = self._run
        new = self._assemble(
            first, self._modules, ledger=old.ledger, schedule_builder=build
        )
        if _people(_frames(new)) != _people(_frames(old)):
            _refuse("OTHER_PEOPLE", "the new schedule has other arrivals")
        new.stock = old.stock
        new.shared["synthetic_id_allocator"].next_id = old.shared[
            "synthetic_id_allocator"
        ].next_id
        self._rescheduled = _in_force(new)
        self._run, self._owed = new, None
        return EntrantSchedule(
            {year: frame.copy() for year, frame in _frames(new).items()},
            getattr(built[0], "alignment", {}),
            deepcopy(new.shared[SCHEDULE_PROVENANCE_KEY]) or {},
        )

    def _check_owed(self, year: int) -> None:
        """Refuse the first schedule where the run had another one."""
        if self._owed is None or year not in _frames(self._run):
            return
        ours = _in_force(self._run)
        if any(
            ours.get(name) != self._owed.get(name)
            for name in (str(year), "record")
        ):
            _refuse(
                "NOT_RESCHEDULED",
                f"the run had another schedule for {year}; reschedule first",
            )

    def try_deaths(self, deaths: FrameStep, hazard: EmigrationHazard) -> None:
        """Start the next year with these deaths, up to the departures.

        ``hazard`` gets the next year's survivors, arrivals included, and
        ends the trial with an exception, which comes out of here. The steps
        after the departures don't run.

        Nothing is written. The next free number, the flows and the entries
        of each log are as before, and a :class:`Repeated` object takes no
        calls during the trial. What ``deaths`` remembers elsewhere is the
        caller's. A past entry that it changes in place stays changed, and
        the next year refuses it.
        """
        year = self._ready()
        self._check_owed(year)
        old = self._run
        first = read_year(self._folder, self._card.start_year)
        trial = self._assemble(
            first,
            replace(self._modules, mortality=deaths),
            ledger=EventLedger(list(old.ledger.events)),
            emigration_hazard=hazard,
            **_schedule_again(
                _frames(old), old.shared[SCHEDULE_PROVENANCE_KEY]
            ),
        )
        trial.shared["synthetic_id_allocator"].next_id = old.shared[
            "synthetic_id_allocator"
        ].next_id

        def stop(*_: Any) -> NoReturn:
            _refuse("TRIAL_NOT_ENDED", f"{year}: the hazard raised nothing")

        trial.modules = PeriodModules(
            trial.modules.mortality, *[stop] * (len(_SLOTS) - 1)
        )
        logs, objects = [], []
        for keeper in (one for own in self._keeps.values() for one in own):
            if isinstance(keeper, LogOf):
                logs.append((keeper.log, dict(keeper.log)))
            else:
                objects.append((keeper, keeper._closed))
                keeper._closed = (
                    "TRIAL_LEAVES_TRACES",
                    f"{year}: a trial can't change a kept object",
                )
        try:
            self._project(trial, year, replace(self._registry))
        finally:
            for log, before in logs:
                log.clear()
                log.update(before)
            for keeper, closed in reversed(objects):
                keeper._closed = closed
