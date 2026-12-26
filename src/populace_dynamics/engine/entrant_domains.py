"""Experimental support restrictions for explicitly scheduled entrants.

Recovered from local entrant work at 61bbf1c7e25a7e55033c134bbc2e846022b8850b.
The existing fitted 2014 earnings state and observed disability panel do not
supply histories for newly allocated IDs. The historical claiming adapter also
has no insured-status gate. This module therefore identifies unsupported rows
and offers an explicit claiming wrapper; it does not supply entrant behavior,
entitlement, or an admitted population. Fertility/disability ID inventories
and demographic scope declarations do not demonstrate step execution.

A source-only recovery accepts caller-supplied synthetic frames. No native
donor, control release, fitted model, or scientific gate is invoked here.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from numbers import Integral, Real
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.engine.earnings_domain import EARNINGS_DOMAIN_COLUMN
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_COLUMN,
    ENTRY_KIND_IMMIGRANT,
    ENTRY_KIND_INCUMBENT,
    ENTRY_KIND_REALIZED_OPENER,
)
from populace_dynamics.engine.steps import materialize_maternal_births

__all__ = [
    "EXCLUDED_DOMAINS",
    "EntrantClaimingAdapter",
    "EntrantDomainError",
    "EntrantExclusionReport",
    "entrant_mask",
    "materialize_births_with_provenance",
    "assert_entrants_out_of_earnings_domain",
    "excluded_claiming_ids",
    "excluded_disability_ids",
    "excluded_fertility_ids",
    "exclusion_report",
    "outside_process",
    "suppress_entrant_benefit_outputs",
]

#: The four domains an entrant is excluded from, and why each one is unfitted.
EXCLUDED_DOMAINS: Mapping[str, str] = {
    "fertility_risk": (
        "steps.py:451-506 materializes births only for on-roster mothers and "
        "initializes parity at zero; no entrant parity or birth-history seed "
        "exists, so leaving entrants at risk would assert every entrant "
        "arrived childless"
    ),
    "claiming_eligibility": (
        "steps.py:390-450 draws a claim age for everyone aged 50+ with no "
        "insured-status, quarters-of-coverage, AIME or PIA test; reported "
        "year of entry does not identify FIRST entry, so prior US covered "
        "earnings are unknown/censored rather than zero and insured status "
        "cannot be established from either survey"
    ),
    "disability_panel": (
        "disability.py:56-60 filters a PSID-built DisabilityPanel to "
        "holdout_ids; entrants are not in the panel, and ASEC/CPS disability "
        "items are not realized PSID M4 status"
    ),
    "earnings_domain": (
        "earnings_domain.py:150-208 keys membership on the generator's fitted "
        "2014 state and forward_earnings.py:1421-1436 raises without it; the "
        "section 2.8.3a certificate was never fitted on entrants and does not "
        "transfer to them"
    ),
}


class EntrantDomainError(ValueError):
    """What a frame says about its people is missing or contradicted.

    ``code`` is ``ADMISSION_MISSING``, ``ADMISSION_CONTRADICTED``,
    ``PERSON_ID_INVALID``, ``PERSON_ID_TWICE``, ``HELD_OUT_VALUE`` or
    ``PEOPLE_CHANGED``.
    """

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(code, detail)
        self.code = code
        self.detail = detail

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}"


def _whole_numbers(values: Any, label: str) -> Any:
    """Whole numbers or missing, as ``Int64``; anything else raises.

    Read before a cast could cut a fraction off, or turn a boolean, a text or
    a length of time into a number.
    """
    series = pd.Series(values)
    dtype = series.dtype
    if pd.api.types.is_integer_dtype(dtype):
        if pd.api.types.is_unsigned_integer_dtype(dtype) and (
            (series.dropna() > np.iinfo(np.int64).max).any()
        ):
            raise ValueError(f"{label} must hold whole numbers in int64")
        return pd.array(series.astype("Int64"), dtype="Int64")
    missing = series.isna().to_numpy(dtype=bool)
    out = np.zeros(len(series), dtype=np.int64)
    bad = 0
    for index in np.flatnonzero(~missing):
        value = series.iat[index]
        if (
            isinstance(value, (bool, np.bool_, np.timedelta64))
            or not isinstance(value, Real)
            or not math.isfinite(value)
            or value != int(value)
            or not -(2**63) <= value < 2**63
        ):
            bad += 1
        else:
            out[index] = int(value)
    if bad:
        raise ValueError(f"{label} must hold whole numbers; {bad} value(s) no")
    return pd.arrays.IntegerArray(out, missing)


def _whole_array(values: Any, label: str) -> np.ndarray:
    """Whole numbers without a gap; a fraction is refused, not cut off."""
    numbers = _whole_numbers(values, label)
    if numbers.isna().any():
        raise ValueError(f"{label} has missing values")
    return numbers.to_numpy(dtype=np.int64)


def _real_array(values: Any, label: str) -> np.ndarray:
    """Numbers as floats: no booleans, texts, gaps or lengths of time."""
    series = pd.Series(values)
    if series.isna().any():
        raise ValueError(f"{label} has missing values, but must be finite")
    if series.dtype.kind not in "iuf" and not all(
        isinstance(value, Real)
        and not isinstance(value, (bool, np.bool_, np.timedelta64))
        for value in series.astype(object)
    ):
        raise ValueError(f"{label} must hold numbers")
    out = series.to_numpy(dtype=np.float64)
    if not np.isfinite(out).all():
        raise ValueError(f"{label} must be finite")
    return out


def _check_person_ids(
    values: Any, label: str, *, distinct: bool = True
) -> None:
    """Refuse ids that are no whole numbers, or one that stands twice.

    A float is refused even if it is whole: the ids passed through something
    that could have rounded them. The message counts and names nobody.
    """
    series = pd.Series(values)
    dtype = series.dtype
    if (
        not pd.api.types.is_integer_dtype(dtype)
        or series.hasnans
        or (
            pd.api.types.is_unsigned_integer_dtype(dtype)
            and len(series) > 0
            and int(series.max()) >= 2**63
        )
    ):
        bad = sum(
            not isinstance(value, Integral)
            or isinstance(value, (bool, np.timedelta64))
            or not -(2**63) <= value < 2**63
            for value in series.astype(object)
        )
        if bad:
            raise EntrantDomainError(
                "PERSON_ID_INVALID",
                f"{label}: {bad} person_id value(s) are missing or no "
                "whole number in int64",
            )
    twice = int(series.duplicated().sum()) if distinct else 0
    if twice:
        raise EntrantDomainError(
            "PERSON_ID_TWICE",
            f"{label} has duplicate person_id rows, {twice} too many",
        )


def entrant_mask(
    frame: pd.DataFrame,
    *,
    entry_kinds: Iterable[str] = (ENTRY_KIND_IMMIGRANT,),
) -> np.ndarray:
    """Boolean membership: is each row a scheduled entrant?

    Reads the explicit :data:`~populace_dynamics.engine.entrant_schedule.ENTRY_KIND_COLUMN`
    provenance column.  A frame without that column is a closed-panel frame
    and every row is an incumbent -- that is the honest reading, and it keeps
    this predicate safe to call on a roster that has never seen a schedule.
    A missing value is also treated as incumbent unless the row is explicitly
    synthetic. Synthetic rows require a known entry kind, so losing that
    provenance cannot silently remove their exclusion.
    """
    known = {
        ENTRY_KIND_BIRTH,
        ENTRY_KIND_INCUMBENT,
        ENTRY_KIND_IMMIGRANT,
        ENTRY_KIND_REALIZED_OPENER,
    }
    if isinstance(entry_kinds, (str, bytes)):
        raise ValueError(
            "entry_kinds must be a collection, not a scalar string"
        )
    kinds = set(entry_kinds)
    if not kinds:
        raise ValueError("entrant_mask needs at least one entry kind")
    if not kinds.issubset(known):
        raise ValueError("entry_kinds contains unknown selectors")
    values = frame.get(
        ENTRY_KIND_COLUMN, pd.Series(pd.NA, index=frame.index)
    ).to_numpy()
    synthetic = frame.get(
        "synthetic_entry", pd.Series(False, index=frame.index)
    ).to_numpy()
    for value, synthetic_value in zip(values, synthetic, strict=True):
        if not pd.isna(synthetic_value) and not isinstance(
            synthetic_value, (bool, np.bool_)
        ):
            raise ValueError(
                "synthetic_entry must contain booleans or missing"
            )
        is_synthetic = not pd.isna(synthetic_value) and synthetic_value
        if pd.isna(value):
            if is_synthetic:
                raise ValueError(
                    "synthetic entrants require explicit entry_kind"
                )
        elif not isinstance(value, str) or value not in known:
            raise ValueError(f"unknown entry_kind {value!r}")
    return np.asarray(
        [(not pd.isna(value)) and str(value) in kinds for value in values],
        dtype=bool,
    )


#: The processes whose rates describe opening residents only, each with the
#: marker by which a roster says that somebody stays out of it.
_OUTSIDE_MARKERS: Mapping[str, str] = {
    process: f"out_of_domain_{process}"
    for process in ("disability", "claiming", "earnings")
}


def _let_in(
    frame: pd.DataFrame,
    process: str,
    newcomer: np.ndarray,
    marked: np.ndarray,
) -> np.ndarray:
    """Where ``admitted_<process>`` lets a row in; nowhere without it."""
    column = f"admitted_{process}"
    admitted = _true_flags(frame, column)
    if column not in frame:
        return admitted
    if (admitted & marked).any():
        raise EntrantDomainError(
            "ADMISSION_CONTRADICTED",
            f"{int((admitted & marked).sum())} row(s) have {column} true "
            f"beside {_OUTSIDE_MARKERS[process]} true",
        )
    unsaid = newcomer & frame[column].isna().to_numpy()
    if unsaid.any():
        raise EntrantDomainError(
            "ADMISSION_MISSING",
            f"{int(unsaid.sum())} newcomer(s) have no {column}; it must say "
            "true or false for each of them",
        )
    return admitted


def _true_flags(frame: pd.DataFrame, column: str) -> np.ndarray:
    """Where ``column`` is true; anything but a boolean or missing raises."""
    if column not in frame:
        return np.zeros(len(frame), dtype=bool)
    values = frame[column]
    if values.dtype == bool:
        return values.to_numpy(copy=True)
    missing = values.isna().to_numpy()
    out = np.zeros(len(frame), dtype=bool)
    for index, value in enumerate(values.array):
        if missing[index]:
            continue
        if not isinstance(value, (bool, np.bool_)):
            raise ValueError(
                f"{column} must contain booleans or missing, not {value!r}"
            )
        out[index] = value
    return out


def outside_process(frame: pd.DataFrame, process: str) -> np.ndarray:
    """Say for each row whether the rates of ``process`` leave it out.

    A row is outside if its entry kind is an immigrant's or a birth's, **or**
    its marker ``out_of_domain_<process>`` is true, or it is a synthetic row
    without an entry kind. A false marker admits nobody: the newborn packet
    writes false onto every row that is already there, immigrants included.
    A frame without these columns has nobody outside.

    The column ``admitted_<process>``, if the frame has it, lets a row in
    where it is true, although its entry kind or a lost kind would leave it
    out. It counts for that process only, and on anybody else's row false or
    missing pushes nobody out. :class:`EntrantDomainError` refuses true beside
    a true marker (``ADMISSION_CONTRADICTED``) and a missing value on a
    newcomer's row (``ADMISSION_MISSING``).

    No code fills this column yet. For whoever does: the newborn packet sets
    the marker to true on every child and knows no ``admitted_...``. So the
    rule that lets people in also sets their marker to false, and it fills the
    column for each newcomer, with false until then, before the disability
    step. An immigrant who arrives without ``di_entitled`` needs it sooner:
    the mortality step already asks whether that person is let in.

    ``process`` is ``"disability"``, ``"claiming"`` or ``"earnings"``.
    Fertility and marital steps ask arrivals and newborns by rules of their
    own, so those two names raise like any unknown one.
    """
    if not isinstance(process, str) or process not in _OUTSIDE_MARKERS:
        raise ValueError(
            f"no rule says who is outside the process {process!r}; expected "
            f"one of {sorted(_OUTSIDE_MARKERS)}"
        )
    marked = _true_flags(frame, _OUTSIDE_MARKERS[process])
    synthetic = _true_flags(frame, "synthetic_entry")
    if ENTRY_KIND_COLUMN not in frame:
        let_in = _let_in(frame, process, synthetic, marked)
        return marked | (synthetic & ~let_in)
    kind = frame[ENTRY_KIND_COLUMN]
    lost = synthetic & kind.isna().to_numpy()
    # The mask refuses an unknown kind; rows that lost theirs are settled.
    newcomer = np.zeros(len(frame), dtype=bool)
    newcomer[~lost] = entrant_mask(
        frame.loc[~lost],
        entry_kinds=(ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH),
    )
    newcomer |= lost
    return marked | (newcomer & ~_let_in(frame, process, newcomer, marked))


def materialize_births_with_provenance(
    frame: pd.DataFrame,
    births: pd.DataFrame,
    context: Any,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Label children at the actual historical birth-materialization boundary.

    Existing synthetic rows must already have valid provenance. Only rows
    allocated by this call receive the maternal-birth marker. This helper
    handles supplied birth records; it does not fit/simulate fertility or
    enforce the entrant fertility risk restriction.
    """
    entrant_mask(frame)
    out = materialize_maternal_births(frame, births, context, rng)
    added = ~out["person_id"].isin(frame["person_id"])
    if ENTRY_KIND_COLUMN not in out:
        out[ENTRY_KIND_COLUMN] = pd.Series(
            pd.NA, index=out.index, dtype="object"
        )
    out.loc[added, ENTRY_KIND_COLUMN] = ENTRY_KIND_BIRTH
    return out


def _entrant_ids(frame: pd.DataFrame, **kwargs: Any) -> set[int]:
    _check_person_ids(frame["person_id"], "entrant frame")
    mask = entrant_mask(frame, **kwargs)
    return {int(value) for value in frame.loc[mask, "person_id"]}


def _outside_ids(
    frame: pd.DataFrame, process: str, kwargs: Mapping[str, Any]
) -> set[int]:
    if kwargs:
        return _entrant_ids(frame, **kwargs)
    _check_person_ids(frame["person_id"], "entrant frame")
    mask = outside_process(frame, process)
    return {int(value) for value in frame.loc[mask, "person_id"]}


def excluded_fertility_ids(frame: pd.DataFrame, **kwargs: Any) -> set[int]:
    """Person IDs to remove from the fertility risk set.

    This is an inventory, not a fertility adapter. Historical
    ``apply_fertility`` treats an empty ``holdout_ids`` as all roster IDs and
    its precomputed-birth path does not apply that argument. Passing this
    set's complement therefore does not establish entrant exclusion.
    """
    return _entrant_ids(frame, **kwargs)


def excluded_claiming_ids(frame: pd.DataFrame, **kwargs: Any) -> set[int]:
    """Person IDs whose claiming draw must be suppressed.

    Without ``entry_kinds`` these are the people :func:`outside_process`
    names; with it, the entrants of the named kinds only.
    """
    return _outside_ids(frame, "claiming", kwargs)


def excluded_disability_ids(frame: pd.DataFrame, **kwargs: Any) -> set[int]:
    """Person IDs to keep out of the M4 disability panel's holdout set.

    ``entry_kinds`` works as in :func:`excluded_claiming_ids`.
    """
    return _outside_ids(frame, "disability", kwargs)


def assert_entrants_out_of_earnings_domain(frame: pd.DataFrame) -> int:
    """Fail loudly if a newcomer is marked inside the fitted earnings domain.

    Checked is everybody whom :func:`outside_process` puts outside
    ``"earnings"``, people born in the run included; their number is returned.  There is no "exclude" step to
    perform here -- ``earnings_domain.membership`` already excludes them by
    construction, because a synthetic ID cannot be in the fitted 2014 state
    maps.  This is the assertion that the construction was not circumvented,
    which is the failure mode ``validate_domain`` exists to catch.
    """
    entrant_mask(frame)
    mask = outside_process(frame, "earnings")
    if not mask.any():
        return 0
    if EARNINGS_DOMAIN_COLUMN not in frame.columns:
        return int(mask.sum())
    offending = _true_flags(frame.loc[mask], EARNINGS_DOMAIN_COLUMN)
    if offending.any():
        raise ValueError(
            f"{int(offending.sum())} scheduled entrants or people born in "
            "the run are marked inside the fitted earnings domain; the section 2.8.3a certificate does not transfer "
            "to a population it was never fitted on"
        )
    return int(mask.sum())


def suppress_entrant_benefit_outputs(
    frame: pd.DataFrame, *, columns: Iterable[str] = ("aime", "pia", "benefit")
) -> pd.DataFrame:
    """Blank entrant benefit outputs to missing, never to zero.

    A zero AIME is a *measurement*: it says this person had no covered
    earnings.  For an entrant it would be a fabrication, because reported year
    of entry does not identify first entry, so prior US covered earnings are
    censored rather than absent.  Missing is the only honest value until a
    stock-to-arrival and insured-status bridge exists.
    """
    if isinstance(columns, (str, bytes)):
        raise ValueError("columns must be a collection, not a scalar string")
    out = frame.copy()
    mask = entrant_mask(out)
    if not mask.any():
        return out
    for column in columns:
        if column in out.columns:
            out.loc[mask, column] = pd.NA
    return out


@dataclass(frozen=True)
class EntrantExclusionReport:
    """What was excluded, from where, and how many -- for the run artifact."""

    n_rows: int
    n_entrants: int
    excluded: dict[str, dict[str, Any]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "n_rows": self.n_rows,
            "n_entrants": self.n_entrants,
            "excluded_domains": self.excluded,
            "gated": False,
            "status": "inventory_only",
            "interpretation": (
                "an excluded entrant is OUTSIDE the estimand for that domain, "
                "not a person modelled as having no children, no disability "
                "and no claim; suppressed counts are reported instead of "
                "zeros for exactly that reason"
            ),
            "execution_verified": False,
            "intended_demographic_domains": [
                "mortality (age/sex draw at the entry age)",
                "aging (deterministic advance)",
            ],
            "not_certified": (
                "entrant benefit levels, insured status, prior US covered "
                "earnings, legal status, population stocks and every "
                "post-entry transition remain out of scope"
            ),
        }


def exclusion_report(frame: pd.DataFrame) -> EntrantExclusionReport:
    """Measure the exclusions on one roster frame.

    ``n_entrants`` counts immigrants. ``n_excluded`` counts for claiming,
    disability and earnings everybody whom :func:`outside_process` names,
    people born in the run included, and for fertility the immigrants. A
    count that needs an age or a sex is ``None`` where one is missing.
    """
    immigrants = entrant_mask(frame)
    n_entrants = int(immigrants.sum())
    outside = {
        "fertility_risk": immigrants,
        "claiming_eligibility": outside_process(frame, "claiming"),
        "disability_panel": outside_process(frame, "disability"),
        "earnings_domain": outside_process(frame, "earnings"),
    }
    blank = pd.Series(pd.NA, index=frame.index, dtype="Int64")
    ages = _whole_numbers(frame.get("age", blank), "column 'age'")
    no_age = np.asarray(ages.isna())
    age = ages.to_numpy(dtype=np.int64, na_value=-1)
    missing_plan = frame.get("claim_age", blank).isna().to_numpy()
    sexes = frame.get("sex", blank)
    no_sex = sexes.isna().to_numpy()
    female = sexes.astype(str).to_numpy() == "female"

    may_claim = outside["claiming_eligibility"] & missing_plan
    claim_exposed = (
        None
        if (may_claim & no_age).any()
        else int((may_claim & (age >= 50)).sum())
    )
    fertile_exposed = (
        None
        if (immigrants & (no_age | no_sex)).any()
        else int((immigrants & female & (age >= 15) & (age <= 49)).sum())
    )

    excluded: dict[str, dict[str, Any]] = {}
    for domain, reason in EXCLUDED_DOMAINS.items():
        record: dict[str, Any] = {
            "n_excluded": int(outside[domain].sum()),
            "reason": reason,
        }
        if domain == "claiming_eligibility":
            number = (
                "an unknown number of"
                if claim_exposed is None
                else claim_exposed
            )
            record["n_would_have_drawn_a_claim_age"] = claim_exposed
            record["counterfactual"] = (
                "without this exclusion apply_claiming would draw a claim age "
                f"for {number} entrant rows aged 50+ without a plan; "
                "this inventory does not verify execution or entitlement"
            )
        if domain == "fertility_risk":
            record["n_would_have_been_at_risk"] = fertile_exposed
        if domain == "earnings_domain":
            record["n_checked_out_of_domain"] = (
                assert_entrants_out_of_earnings_domain(frame)
            )
        excluded[domain] = record
    return EntrantExclusionReport(
        n_rows=int(len(frame)), n_entrants=n_entrants, excluded=excluded
    )


def _conversion_years(entrants: pd.DataFrame, year: int) -> pd.Series:
    """Check held-out people's claims; return when each one converted.

    A conversion at full retirement age (``di_conversion_year``, written by
    the disability step) is the one claim that somebody held out can have.
    Any other plan, claim or conversion flag is refused, not overwritten.
    """
    missing = pd.Series(pd.NA, index=entrants.index)
    converted = pd.Series(
        _whole_numbers(
            entrants.get("di_conversion_year", missing),
            "column 'di_conversion_year'",
        ),
        index=entrants.index,
    )
    if (converted > year).any():
        raise ValueError(
            "excluded entrants have a di_conversion_year after the "
            "projection year"
        )
    if entrants.get("claim_age", missing).notna().any():
        raise ValueError(
            "excluded entrants have existing claim_age; an admitted "
            "claim-history path is required"
        )
    claim_year = pd.Series(
        _whole_numbers(
            entrants.get("claim_year", missing), "column 'claim_year'"
        ),
        index=entrants.index,
    )
    if (claim_year.notna() & (claim_year != converted).fillna(True)).any():
        raise ValueError(
            "excluded entrants have existing claim_year; an admitted "
            "claim-history path is required"
        )
    for column in ("claimed", "di_converted"):
        observed = entrants.get(column, missing)
        for value, is_missing, has_converted in zip(
            observed, observed.isna(), converted.notna(), strict=True
        ):
            if is_missing:
                continue
            if not isinstance(value, (bool, np.bool_)) or (
                value and not has_converted
            ):
                raise ValueError(
                    f"excluded entrants have unsupported {column} state"
                )
    return converted


#: What the wrapper itself settles for people held out, by their conversion.
_SETTLED_BY_CONVERSION = ("claim_age", "claimed", "claim_year")


def _same_values(old: pd.Series, new: pd.Series) -> bool:
    """Whether two columns say the same, whatever their types are."""
    if new.equals(old):
        return True
    there = old.notna().to_numpy()
    if (there != new.notna().to_numpy()).any():
        return False
    pairs = zip(old[there].tolist(), new[there].tolist(), strict=True)
    return all(bool(one == other) for one, other in pairs)


def _holds_booleans(*columns: pd.Series) -> bool:
    """Read by its type, or by the first of ``columns`` that has values."""
    if pd.api.types.is_bool_dtype(columns[0].dtype):
        return True
    for column in columns:
        values = column.dropna().tolist()
        if values:
            return all(isinstance(value, (bool, np.bool_)) for value in values)
    return False


def _are_cleared_flags(old: pd.Series, new: pd.Series) -> bool:
    """Whether a step left gaps in a column of true and false.

    NumPy turns such a column into 0.0, 1.0 and NaN, so whole zeros and ones
    beside a gap still count as the flags that stood there.
    """
    return (
        bool(new.isna().any())
        and _holds_booleans(old)
        and all(
            isinstance(value, (bool, np.bool_, Real)) and value in (0, 1)
            for value in new.dropna().tolist()
        )
    )


def _nullable_flags(values: pd.Series) -> pd.Series:
    """True, false or missing as a nullable column, whatever type it had."""
    missing = values.isna()
    return pd.Series(
        [
            pd.NA if gap else bool(value)
            for value, gap in zip(values.tolist(), missing, strict=True)
        ],
        index=values.index,
        dtype="boolean",
    )


def _refuse_brought_in(values: pd.Series, column: str, booleans: bool) -> None:
    """Refuse a held-out person's own value in a column that the step wrote.

    It may be a fact that somebody else recorded, so nobody erases it, and
    beside the step's new values it would pass for one of them.
    """
    kept = sum(
        not (booleans and isinstance(value, (bool, np.bool_)) and not value)
        for value in values.dropna().tolist()
    )
    if kept:
        allowed = "false or missing" if booleans else "missing"
        raise EntrantDomainError(
            "HELD_OUT_VALUE",
            f"the claiming step writes {column!r}, and {kept} excluded "
            f"entrant(s) already have a value there; it must be {allowed}",
        )


def _check_same_people(before: pd.DataFrame, after: pd.DataFrame) -> None:
    _check_person_ids(after["person_id"], "claiming step's result")
    given, returned = set(before["person_id"]), set(after["person_id"])
    if given != returned:
        raise EntrantDomainError(
            "PEOPLE_CHANGED",
            "the claiming step returned other people than it was given: "
            f"{len(given - returned)} lost, {len(returned - given)} added",
        )


def _written_columns(before: pd.DataFrame, after: pd.DataFrame) -> list[str]:
    """Columns that a step added or changed, in whatever order it returns."""
    old = before.set_index("person_id", drop=False)
    new = after.set_index("person_id", drop=False).reindex(old.index)
    return [
        column
        for column in after.columns
        if column not in old or not _same_values(old[column], new[column])
    ]


@dataclass(frozen=True)
class EntrantClaimingAdapter:
    """Run a claiming step without the people whom its rates leave out.

    The direct analogue of :class:`~populace_dynamics.engine.earnings_domain.EarningsDomainAdapter`:
    it keeps a support restriction outside the historical step rather than
    editing the historical step; held-out rows never reach that step.

    By default everybody whom :func:`outside_process` names is held out,
    immigrants and people born in the run alike. ``entry_kinds`` names the
    kinds instead.

    Somebody held out who converts from disability to retirement at full
    retirement age has claimed: ``claimed`` is true and ``claim_year`` is the
    year of the conversion, then and in every later year. Any other plan,
    claim year, claimed state or conversion flag is rejected before the
    incumbent step runs. It requires a separately admitted claim-history
    path; this wrapper does not erase it. Everybody else held out comes back
    with missing / ``False`` / missing.  ``claimed = False`` is not a
    behavioural claim that entrants never retire -- it is the roster's
    structural default for a person outside the claiming estimand, and
    :func:`exclusion_report` publishes how many rows it applied to so the
    suppression is never mistaken for a measured zero.

    Any other column that the step adds, or in which it changes somebody's
    value, comes back false for them if it holds booleans, and missing if it
    does not. If they bring anything else into such a column, that is refused
    and not erased (``HELD_OUT_VALUE``). Where the step leaves a gap in a
    column of true and false, the column comes back as a nullable one, so that
    their false is still false in the next year. A step that loses or adds a
    person is refused, also if nobody is held out (``PEOPLE_CHANGED``).
    """

    step: Any
    entry_kinds: tuple[str, ...] | None = None

    def __call__(
        self,
        frame: pd.DataFrame,
        context: Any,
        rng: np.random.Generator,
    ) -> pd.DataFrame:
        _check_person_ids(frame["person_id"], "claiming frame")
        mask = (
            outside_process(frame, "claiming")
            if self.entry_kinds is None
            else entrant_mask(frame, entry_kinds=self.entry_kinds)
        )
        if not mask.any():
            advanced = self.step(frame.copy(), context, rng)
            _check_same_people(frame, advanced)
            return advanced
        incumbents = frame.loc[~mask].copy()
        entrants = frame.loc[mask].copy()
        converted = _conversion_years(entrants, int(context.year))
        advanced = incumbents
        if not incumbents.empty:
            advanced = self.step(incumbents.copy(), context, rng)
            _check_same_people(incumbents, advanced)
            for column in _written_columns(incumbents, advanced):
                boolean = _holds_booleans(advanced[column])
                if column in entrants:
                    boolean = _holds_booleans(
                        advanced[column], incumbents[column]
                    ) or _are_cleared_flags(
                        incumbents[column], advanced[column]
                    )
                gaps = boolean and bool(advanced[column].isna().any())
                if gaps:
                    advanced[column] = _nullable_flags(advanced[column])
                if column not in entrants:
                    dtype = advanced[column].dtype
                    if pd.api.types.is_integer_dtype(dtype):
                        advanced[column] = advanced[column].astype("Int64")
                        dtype = "Int64"
                    entrants[column] = (
                        pd.Series(False, index=entrants.index, dtype=dtype)
                        if boolean
                        else pd.Series(
                            pd.NA,
                            index=entrants.index,
                            dtype=dtype if dtype == "Int64" else object,
                        )
                    )
                elif column not in _SETTLED_BY_CONVERSION:
                    _refuse_brought_in(entrants[column], column, boolean)
                    if gaps or (boolean and entrants[column].isna().any()):
                        entrants[column] = (
                            _nullable_flags(entrants[column])
                            .fillna(False)
                            .astype(advanced[column].dtype)
                        )
        entrants["claim_age"] = pd.array([pd.NA] * len(entrants), "Int64")
        entrants["claimed"] = converted.notna().to_numpy(dtype=bool)
        entrants["claim_year"] = converted
        out = pd.concat([advanced, entrants], ignore_index=True, sort=False)
        return out.sort_values("person_id", kind="stable").reset_index(
            drop=True
        )
