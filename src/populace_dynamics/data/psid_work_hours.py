"""Label-verified annual hours of work from the PSID family file.

PSID use follows the project's data-access record.

:func:`read_annual_hours` reads, for one registered interview wave, the
reference person's and the spouse's generated total hours of work in the
year before the interview (2022 for the 2023 wave), as the family file
records them, with each code's documented meaning
(:mod:`populace_dynamics.data.psid_work_hours_registry`).  It maps
nothing onto another survey's concept: Microcosm's weeks worked times
usual weekly hours differs from these totals, and any mapping belongs to
the caller.

Statuses (:data:`STATUSES`), per role:

* ``reported``: positive hours up to the limit set by the field width,
  excluding any special codes at the top of the range.
* ``not_working``: the documented inapplicable code for no hours, "did
  not work for money" in that year; the hours read as 0, an observed
  zero;
* ``no_spouse``: the spouse-presence item (G49) says no spouse or
  partner is in the family unit; the hours are null;
* ``missing``: a documented missing code; the hours are null.  The 2023
  totals document none ("All missing data were assigned"), so no 2023
  row carries it.

The 2023 codebook documents no top code for either total, so the set
has no ``top_coded`` status. Hours measure work in the hours year.

For 2023, worker status ``not_working`` (whether-worked code 5) means
"has not worked for money since January 1, 2021". The item label and
question give different start dates, as the worker registry records.

Each row represents a family interview. The family file cannot identify
people who moved out. See the reader function for person attachment.

Invariants tested with invented records in ``tests/psid_readers``

1. Read each file once. The pinned setup digest, unique declarations,
   unambiguous folded labels, columns and full width come from the same
   bytes. Check ``records_sha256``, if supplied, before interpreting records.
2. Require at least one record and the full byte width on each. LF ends
   a record and absorbs one preceding CR. The last terminator is optional.
   A final LF adds no record. Beyond framing and width, inspect only
   registered fields. Require one to eighteen ASCII digits with optional
   ASCII spaces on either side. Blanks and undocumented codes raise.
3. Preserve file order with one row per record. Require positive, unique
   interview numbers within the registered domain. Repeated reads of
   the same inputs give equal frames.
4. Use the closed set of hours statuses above. Missing hours and an
   absent spouse give null hours. For an absent spouse require the
   inapplicable hours code. Only a present person's zero means zero hours.
5. Once record bytes or codes are in memory, errors expose no record
   bytes or values except row counts in messages, args, repr, attributes,
   notes or cause and context chains at any depth. Traceback frames retain
   locals. Never print or store them. See `psid_setup_verifier` for fault
   diagnostics. Its _clean_raise decorator detaches both exception
   chains whatever the caller is handling.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.data.psid_setup_verifier import (
    PsidReadError,
    _clean_raise,
    _read_error,
    coded_presence,
    family_file_paths,
    interview_numbers,
    read_verified_columns,
)
from populace_dynamics.data.psid_work_hours_registry import REGISTRY

__all__ = [
    "COLUMNS",
    "ROLES",
    "STATUSES",
    "PsidReadError",
    "hours_variables",
    "read_annual_hours",
    "registered_waves",
]

ROLES: tuple[str, ...] = ("reference_person", "spouse")
#: The closed set of per-role hours statuses.
STATUSES: tuple[str, ...] = ("reported", "not_working", "no_spouse", "missing")
#: The result's columns, in order.
COLUMNS: tuple[str, ...] = (
    "interview",
    "reference_person_hours",
    "reference_person_hours_status",
    "spouse_hours",
    "spouse_hours_status",
)


def registered_waves() -> tuple[int, ...]:
    """The interview waves the registry holds."""

    return tuple(sorted(REGISTRY))


def _entry(wave: int) -> Mapping[str, Any]:
    if isinstance(wave, bool) or not isinstance(wave, int):
        raise TypeError("wave must be an integer")
    if wave not in REGISTRY:
        raise PsidReadError(wave, None, "unregistered wave")
    return REGISTRY[wave]


def _items(entry: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {
        "interview": entry["interview"],
        "spouse_present": entry["spouse_present"],
        **{f"{role}_hours": entry["hours"][role] for role in ROLES},
    }


def hours_variables(wave: int) -> dict[str, tuple[str, str, int, int]]:
    """Each registered item as ``(variable, label, start, end)``."""

    return {
        key: (item["variable"], item["label"], item["start"], item["end"])
        for key, item in _items(_entry(wave)).items()
    }


def _check_hours_item(item: Mapping[str, Any]) -> None:
    lower, upper = item["reported_range"]
    special = [*item["not_working_codes"], *item["missing_codes"]]
    if len(set(special)) != len(special) or any(
        lower <= code <= upper for code in special
    ):
        raise ValueError(f"registry: overlapping codes for {item['variable']}")


def _hours(
    codes: pd.Series,
    item: Mapping,
    wave: int,
    present: pd.Series | None,
) -> tuple[pd.Series, pd.Series]:
    variable = item["variable"]
    lower, upper = item["reported_range"]
    reported = codes.between(lower, upper)
    not_working = codes.isin(item["not_working_codes"])
    missing = codes.isin(item["missing_codes"])
    undocumented = ~(reported | not_working | missing)
    if undocumented.any():
        raise PsidReadError(
            wave,
            variable,
            "undocumented code",
            rows=int(undocumented.sum()),
        )
    absent = (
        pd.Series(False, index=codes.index) if present is None else ~present
    )
    # The codebook gives an absent spouse the inapplicable code only.
    stray = absent & ~not_working
    if stray.any():
        raise PsidReadError(
            wave,
            variable,
            "hours for an absent spouse",
            rows=int(stray.sum()),
        )
    status = np.select(
        [absent, reported, not_working, missing],
        ["no_spouse", "reported", "not_working", "missing"],
        default="",
    )
    hours = codes.where(reported, 0).astype("Int64")
    hours = hours.mask(missing | absent)
    return hours, pd.Series(
        pd.Categorical(status, categories=STATUSES), index=codes.index
    )


def _read(
    entry: Mapping[str, Any],
    wave: int,
    setup_path: Path,
    records_path: Path,
    *,
    records_sha256: str | None = None,
) -> pd.DataFrame:
    items = _items(entry)
    for role in ROLES:
        _check_hours_item(entry["hours"][role])
    raw = read_verified_columns(
        setup_path,
        records_path,
        wave=wave,
        records_sha256=records_sha256,
        sha256=entry["setup"]["sha256"],
        variables={
            item["variable"]: (item["label"], item["start"], item["end"])
            for item in items.values()
        },
    )

    try:

        def codes(key: str) -> pd.Series:
            return raw[items[key]["variable"]]

        interview = interview_numbers(
            codes("interview"), items["interview"], wave
        )
        present = coded_presence(
            codes("spouse_present"), items["spouse_present"], wave
        )
        out: dict[str, pd.Series] = {"interview": interview}
        for role in ROLES:
            hours, status = _hours(
                codes(f"{role}_hours"),
                items[f"{role}_hours"],
                wave,
                present if role == "spouse" else None,
            )
            out[f"{role}_hours"] = hours
            out[f"{role}_hours_status"] = status
        return pd.DataFrame(out, columns=list(COLUMNS))
    except Exception as exc:
        error = _read_error(wave, exc)
    raise error


@_clean_raise
def read_annual_hours(
    wave: int,
    *,
    data_dir: str | Path | None = None,
    records_sha256: str | None = None,
) -> pd.DataFrame:
    """Read one wave's annual hours of work, one row per family interview.

    The files are ``<PSID folder>/family/<wave>/FAM<wave>ER.sps`` and
    ``FAM<wave>ER.txt``, the folder resolved as
    :mod:`populace_dynamics.data.psid` resolves it.  The setup is
    verified against the registry before the records are opened, and
    only the registered columns are read.  For interviews and hours,
    the upper bound is the largest integer that fits the field width
    after excluding any special codes at the top of the range.

    To attach a role's columns to a person, select current members of
    responding families in the interview wave and exclude moved-out
    members. The family file alone cannot identify who moved out. Use
    relationship 10 for the reference person and 20 or 22 for the spouse
    or partner. Require one person per interview and role. For each role,
    join its columns one-to-one on ``interview``, keeping ``person_id``
    and the wave.

    Supply ``records_sha256`` to check the records digest before parsing.

    Returns:
        :data:`COLUMNS`, in file order: ``interview`` (``int64``), and
        for each role its ``*_hours`` (nullable ``Int64``) and its
        ``*_hours_status`` (categorical over :data:`STATUSES`).

    Raises:
        FileNotFoundError: If either file is absent.
        SetupMismatch: If the setup file differs from the registry.
        PsidReadError: For an unregistered wave and for every fault in
            the records (see the module docstring).
    """

    entry = _entry(wave)
    setup_path, records_path = family_file_paths(wave, data_dir)
    return _read(
        entry, wave, setup_path, records_path, records_sha256=records_sha256
    )
