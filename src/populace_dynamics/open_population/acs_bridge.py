"""Reconstruct household links and map interview ages for OP3 and OP5.

Implement docs/design/open_population.md:163,165 (§3.1), 362,364 (§5.4)
and 446 (§7). Use one year's canonical persons (acs_reader.py:312–337).
We require only household, person_number, relationship and marital_status.
Each key column holds nonblank text or integers that fit one signed or
unsigned 64-bit column. Keep person numbers attached when changing order.
Pass restrict_links the intact output of either link function. We check
its schema and position bounds and rely on the caller for graph integrity.

Pass positional lists, tuples, ranges, plain 1-D NumPy arrays (memory
maps included) or pandas vectors. Refuse any other array class, because
it can change a cell as it is read. Refuse a pandas vector that pandas
cannot list, such as categories from a range past int64. Unit labels are
integers or text, possibly mixed, with missing scalars for drops.
Interview ages are nonnegative signed 64-bit integers. Use Python or
NumPy integers for integer inputs and binary64 or narrower floats or
integers for shares. Booleans never count as numbers.

Callers supply the rule, its provenance and the whole year's reader order
before any selection. We accept no callbacks and assume ordinary stable
inputs. We cannot check the declared provenance or recover units already
lost to rounding. We do not defend against hostile objects or tampering.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from enum import Enum

import numpy as np
import pandas as pd

from populace_dynamics.open_population.conventions import ConventionSource
from populace_dynamics.open_population.errors import OpenPopulationError

RELATIONSHIPS = (
    "reference_person",
    "spouse",
    "unmarried_partner",
    "child",
    "parent",
    "other_member",
    "institutional_resident",
    "noninstitutional_resident",
)
# Match engine/marital.py:49 without importing the marital adapter.
MARITAL_STATUSES = ("never_married", "married", "divorced", "widowed")
STRATA = ("household", "institutional", "noninstitutional")
ATTAINED_AGE_STREAM_TAG = 0x4F5041


class LinkStatus(str, Enum):
    """Distinguish observed ties, absent ties and unresolved relationships."""

    LINKED = "linked"
    NO_RELATION = "no_relation"
    NOT_IN_HOUSEHOLD = "not_in_household"
    UNKNOWN = "unknown"


class InvalidHousehold(OpenPopulationError):
    """Reject ambiguous person keys or an invalid household structure."""

    code = "INVALID_HOUSEHOLD"


class InvalidLinks(OpenPopulationError):
    """Reject an invalid link frame."""

    code = "INVALID_LINKS"


class InvalidUnit(OpenPopulationError):
    """Reject unsafe or misaligned unit labels."""

    code = "INVALID_UNIT"


class InvalidAttainedAgeRule(OpenPopulationError):
    """Reject an invalid date, allocation or source."""

    code = "INVALID_ATTAINED_AGE_RULE"


class InvalidAttainedAges(OpenPopulationError):
    """Reject invalid ages, stream inputs or an unrepresentable result."""

    code = "INVALID_ATTAINED_AGES"


_PERSON_COLUMNS = (
    "household",
    "person_number",
    "relationship",
    "marital_status",
)
_ROWS = ("spouse_row", "partner_row", "parent_row", "second_parent_row")
_STATUSES = ("spouse_link", "partner_link", "parent_link")
_LINK_COLUMNS = ("stratum", *_ROWS, *_STATUSES)
_LINK_VALUES = tuple(status.value for status in LinkStatus)
_INT_MAX = np.iinfo(np.int64).max
# Reading a character array by position drops its trailing spaces, so its
# own cells and a converted copy differ. Other subclasses could do worse.
_ARRAYS = (np.ndarray, np.memmap)
_PANDAS = (pd.Series, pd.Index, pd.api.extensions.ExtensionArray)


def _columns(frame, required, refusal):
    if (
        not isinstance(frame, pd.DataFrame)
        or not all(isinstance(name, str) for name in frame.columns)
        or not frame.columns.is_unique
        or not set(required).issubset(frame.columns)
    ):
        raise refusal(
            "supply unique named columns including all required fields"
        )


def _vector(values, refusal):
    """Read every cell unchanged, or refuse the container by name."""
    if isinstance(values, _PANDAS):
        if values.ndim != 1:
            raise refusal("expected a vector")
        if isinstance(values.dtype, np.dtype) and not isinstance(
            values, pd.RangeIndex
        ):
            values = values.to_numpy()
    if type(values) in _ARRAYS and values.ndim == 1:
        values = np.asarray(values)
        if values.dtype.kind in "iu":
            # Pandas grouping needs native byte order. Preserve signedness.
            dtype = np.uint64 if values.dtype.kind == "u" else np.int64
            return values.astype(dtype, copy=False)
        if values.dtype.kind in "OUf":
            return values.astype(object, copy=False)
    elif not isinstance(values, (list, tuple, range, *_PANDAS)):
        raise refusal("expected a list, a plain 1-D array or a pandas vector")
    # List the cells one by one. Converting the vector would turn integer
    # categories beside a gap into floats, and some timestamps into integers.
    try:
        return np.fromiter(values, dtype=object, count=len(values))
    except (OverflowError, TypeError, ValueError) as error:
        raise refusal("cannot list this vector's cells") from error


def _integer(value):
    return isinstance(value, (int, np.integer)) and not isinstance(
        value, (bool, np.bool_, np.timedelta64)
    )


def _integers(values, refusal):
    """Choose one exact integer dtype before grouping, sorting or arithmetic."""
    if values.dtype.kind in "iu":
        return values
    if not values.size:
        return np.empty(0, dtype=np.int64)
    if pd.api.types.infer_dtype(values, skipna=False) != "integer":
        raise refusal("expected integer cells")
    # NumPy scalar comparisons between signed and unsigned can use floats.
    numbers = np.frompyfunc(int, 1, 1)(values)
    low, high = numbers.min(), numbers.max()
    if -(2**63) <= low and high <= _INT_MAX:
        return numbers.astype(np.int64)
    if low >= 0 and high < 2**64:
        return numbers.astype(np.uint64)
    raise refusal("integers must fit one 64-bit column")


def _text(values):
    return pd.api.types.infer_dtype(values, skipna=False) == "string"


def _key(column):
    values = _vector(column, InvalidHousehold)
    if _text(values):
        if column.str.strip().eq("").any():
            raise InvalidHousehold("blank person key")
        return values
    return _integers(values, InvalidHousehold)


def _vocabulary(column, allowed, refusal):
    values = _vector(column, refusal).astype(object, copy=False)
    if values.size and (not _text(values) or not column.isin(allowed).all()):
        raise refusal(f"invalid {column.name}")
    return values


def _nullable(rows):
    """Expose positions as nullable integers and keep the sentinel private."""
    return pd.arrays.IntegerArray(rows, rows < 0)


def _couple(home, references, members, status, married=None):
    """Link each unique candidate and reference who satisfy the pair rule."""
    positions = np.flatnonzero(members)
    counts = np.bincount(home[positions], minlength=len(references))
    unique = positions[counts[home[positions]] == 1]
    heads = references[home[unique]]
    if married is not None:
        # A contradictory record overrides even an unmarried person's status.
        status[positions] = LinkStatus.UNKNOWN.value
        status[references[counts > 0]] = LinkStatus.UNKNOWN.value
        agree = married[heads] & married[unique]
        heads, unique = heads[agree], unique[agree]
    else:
        alone = references[(counts == 0) & (references >= 0)]
        status[alone] = LinkStatus.NO_RELATION.value

    rows = np.full(len(home), -1, dtype=np.int64)
    rows[heads], rows[unique] = unique, heads
    status[rows >= 0] = LinkStatus.LINKED.value
    return _nullable(rows)


def _parents(home, references, role, number):
    """Order observed parents by person number and leave ambiguity unresolved."""
    first = np.full(len(home), -1, dtype=np.int64)
    second = first.copy()
    children = role == "child"
    first[children] = references[home[children]]

    parents = np.flatnonzero(role == "parent")
    counts = np.bincount(home[parents], minlength=len(references))
    eligible = parents[counts[home[parents]] <= 2]
    ordered = eligible[np.lexsort((number[eligible], home[eligible]))]
    heads = references[home[ordered]]
    starts = np.diff(heads, prepend=-1) != 0
    first[heads[starts]] = ordered[starts]
    second[heads[~starts]] = ordered[~starts]

    status = np.full(len(home), LinkStatus.UNKNOWN.value, dtype=object)
    alone = references[(counts == 0) & (references >= 0)]
    status[alone] = LinkStatus.NOT_IN_HOUSEHOLD.value
    status[first >= 0] = LinkStatus.LINKED.value
    return _nullable(first), _nullable(second), status


def household_links(persons: pd.DataFrame) -> pd.DataFrame:
    """Return only the links the relationship item determines, by position."""
    _columns(persons, _PERSON_COLUMNS, InvalidHousehold)
    household = _key(persons["household"])
    number = _key(persons["person_number"])
    home, keys = pd.factorize(household)
    if (
        pd.DataFrame({"home": home, "number": number}, copy=False)
        .duplicated()
        .any()
    ):
        raise InvalidHousehold("duplicate household and person number")
    role = _vocabulary(
        persons["relationship"], RELATIONSHIPS, InvalidHousehold
    )
    marital = _vocabulary(
        persons["marital_status"], MARITAL_STATUSES, InvalidHousehold
    )
    institutional = role == "institutional_resident"
    noninstitutional = role == "noninstitutional_resident"
    resident = institutional | noninstitutional
    heads = np.flatnonzero(role == "reference_person")
    counts = np.bincount(home[heads], minlength=len(keys))
    if (counts[home] != (~resident)).any():
        raise InvalidHousehold(
            "require one reference per household and separate group quarters"
        )
    references = np.full(len(keys), -1, dtype=np.int64)
    references[home[heads]] = heads
    stratum = np.full(len(home), "household", dtype=object)
    stratum[institutional] = "institutional"
    stratum[noninstitutional] = "noninstitutional"

    married = marital == "married"
    spouse = np.full(len(home), LinkStatus.UNKNOWN.value, dtype=object)
    spouse[~married] = LinkStatus.NO_RELATION.value
    spouse[heads[married[heads]]] = LinkStatus.NOT_IN_HOUSEHOLD.value
    spouse_rows = _couple(home, references, role == "spouse", spouse, married)
    partner = np.full(len(home), LinkStatus.UNKNOWN.value, dtype=object)
    partner_rows = _couple(
        home, references, role == "unmarried_partner", partner
    )
    first, second, parent = _parents(home, references, role, number)

    return pd.DataFrame(
        {
            "stratum": stratum,
            "spouse_row": spouse_rows,
            "partner_row": partner_rows,
            "parent_row": first,
            "second_parent_row": second,
            "spouse_link": spouse,
            "partner_link": partner,
            "parent_link": parent,
        }
    )


def _label(value):
    """Normalize object cells before any comparison across rows."""
    if _integer(value):
        return int(value)
    if isinstance(value, str):
        return value
    if pd.api.types.is_scalar(value) and pd.isna(value):
        return None
    raise InvalidUnit("use integer or text labels and missing values")


def restrict_links(links: pd.DataFrame, unit) -> pd.DataFrame:
    """Keep rows with labels and renumber links within each retained unit."""
    _columns(links, _LINK_COLUMNS, InvalidLinks)
    labels = _vector(unit, InvalidUnit)
    if len(labels) != len(links):
        raise InvalidUnit("supply one unit label per row")
    if labels.dtype.kind == "O" and not _text(labels):
        labels = np.frompyfunc(_label, 1, 1)(labels)
    kept = np.flatnonzero(pd.notna(labels))
    new = np.full(len(links), -1, dtype=np.int64)
    new[kept] = np.arange(len(kept))

    def remap(name):
        column = links[name]
        if column.dtype != pd.Int64Dtype():
            raise InvalidLinks("link positions require nullable Int64")
        target = column.to_numpy(dtype=np.int64, na_value=-1)
        if (
            (target >= len(links)) | ((target < 0) & column.notna().to_numpy())
        ).any():
            raise InvalidLinks("link position outside the frame")
        old = target[kept]
        same = (old >= 0) & (labels[kept] == labels[old])
        return np.where(same, new[old], -1)

    spouse, partner, first, second = map(remap, _ROWS)
    promote = first < 0
    first[promote] = second[promote]
    second[promote] = -1
    result = {
        "stratum": _vocabulary(links["stratum"], STRATA, InvalidLinks)[kept]
    }
    for name, rows in zip(
        _ROWS, (spouse, partner, first, second), strict=True
    ):
        result[name] = _nullable(rows)
    for name, rows in zip(_STATUSES, (spouse, partner, first), strict=True):
        status = _vocabulary(links[name], _LINK_VALUES, InvalidLinks)[kept]
        lost = (status == LinkStatus.LINKED.value) & (rows < 0)
        status[lost] = LinkStatus.NOT_IN_HOUSEHOLD.value
        result[name] = status
    return pd.DataFrame(result)


def _share(value):
    if not (_integer(value) or isinstance(value, (float, np.floating))) or (
        isinstance(value, np.floating) and value.itemsize > 8
    ):
        raise InvalidAttainedAgeRule("supply numeric shares up to binary64")
    if not 0 <= value <= 1:
        raise InvalidAttainedAgeRule("shares must lie in [0, 1]")
    return float(value)


@dataclass(frozen=True, slots=True)
class AttainedAgeRule:
    """Record a common-year date and two nonoverlapping binary64 shares."""

    month: int
    day: int
    younger_share: float
    older_share: float
    source: ConventionSource

    def __post_init__(self) -> None:
        if type(self.source) is not ConventionSource:
            raise InvalidAttainedAgeRule("supply a ConventionSource")
        if not _integer(self.month) or not _integer(self.day):
            raise InvalidAttainedAgeRule("use integer month and day")
        month, day = int(self.month), int(self.day)
        if not 1 <= month <= 12 or not 1 <= day <= calendar.mdays[month]:
            raise InvalidAttainedAgeRule("the date must exist in every year")
        younger = _share(self.younger_share)
        older = _share(self.older_share)
        # Subtracting the larger share from one is exact when it is at
        # least half. Adding the two could hide an excess by rounding.
        if min(younger, older) > 1 - max(younger, older):
            raise InvalidAttainedAgeRule("the shares sum to more than one")
        object.__setattr__(self, "month", month)
        object.__setattr__(self, "day", day)
        object.__setattr__(self, "younger_share", younger)
        object.__setattr__(self, "older_share", older)


def attained_ages(
    ages, rule: AttainedAgeRule, *, year: int, seed: int
) -> np.ndarray:
    """Shift one file in reader order to the reference date.

    The roster uses frame year less birth year (design §2.3 and
    engine/entrant_schedule.py:299–306). An interview age of zero can
    become -1 for someone not yet born. Consumers decide how to handle
    these rows and report their weight. The supplied shares encode the
    date's effect. A draw below the younger share takes a year off, and
    one that reaches one less the older share adds a year, both compared
    exactly. Use nonnegative integers for the year and seed.
    """
    if type(rule) is not AttainedAgeRule:
        raise InvalidAttainedAgeRule("supply an AttainedAgeRule")
    if not _integer(year) or not _integer(seed) or year < 0 or seed < 0:
        raise InvalidAttainedAges("supply nonnegative integer year and seed")
    values = _integers(_vector(ages, InvalidAttainedAges), InvalidAttainedAges)
    if (values < 0).any() or (values > _INT_MAX).any():
        raise InvalidAttainedAges("ages must fit nonnegative signed int64")
    rng = np.random.default_rng(
        [int(seed), ATTAINED_AGE_STREAM_TAG, int(year)]
    )
    draw = rng.random(len(values))
    # One less the share can round down, and no float lies in between.
    cutoff = 1 - rule.older_share
    if 1 - cutoff > rule.older_share:
        cutoff = np.nextafter(cutoff, 1)
    older = draw >= cutoff
    if ((values == _INT_MAX) & older).any():
        raise InvalidAttainedAges("attained age exceeds signed int64")
    return (
        values.astype(np.int64, copy=False)
        - (draw < rule.younger_share)
        + older
    )
