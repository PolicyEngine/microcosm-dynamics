"""Label-verified worker status from the PSID family file.

PSID use follows the project's data-access record.

:func:`read_worker_status` reads, for one registered interview wave,
whether the reference person and the spouse work for someone else, are
self-employed, or both, on the current or most recent main job, as the
family file records it, with each code's documented meaning
(:mod:`populace_dynamics.data.psid_worker_status_registry`).  It maps
nothing onto another survey's concept: Microcosm's self-employment flag
differs from this item, and any mapping belongs to the caller.

The item describes the job held at the interview, or the most recent
main job for a person not working then; it is not a statement about the
year the hours and earnings refer to.

Worker status table for documented codes (RP means reference person).
"Present" includes the RP and any spouse or partner in the family.

==============  =============  ============  =============================
Who             Status code    Worked since  Result
==============  =============  ============  =============================
Absent spouse   0              any           no_spouse
Absent spouse   1, 2, 3, 8, 9  any           raises (see below)
Present         1, 2, 3        any           employee, both, self_employed
Present         8, 9           any           missing
Present         0              5             not_working
Present         0              8, 9          missing
Present         0              0, 1          no_job_in_hours_year
==============  =============  ============  =============================

A nonzero status for an absent spouse raises "worker status for an
absent spouse". A blank or undocumented code in either item raises
even when the other item determines the result. No other pair raises.

For 2023, worker status ``not_working`` (whether-worked code 5) means
"has not worked for money since January 1, 2021". The item label and
question give different start dates, as the worker registry records.
``no_job_in_hours_year`` means "did not work for money in 2022".
Neither measures hours. The caller chooses how to map these statuses.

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
4. Use the table above for the closed set of statuses. Preserve the raw
   status code, including when the result is ``missing`` or ``no_spouse``.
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
from populace_dynamics.data.psid_worker_status_registry import REGISTRY

__all__ = [
    "CODE_MEANINGS",
    "COLUMNS",
    "INAPPLICABLE_CODE",
    "ROLES",
    "STATUSES",
    "WORKED_SINCE_STATUSES",
    "PsidReadError",
    "read_worker_status",
    "registered_waves",
    "resolve_status",
    "worker_status_variables",
]

ROLES: tuple[str, ...] = ("reference_person", "spouse")
#: The closed set of per-role worker statuses.
STATUSES: tuple[str, ...] = (
    "employee",
    "self_employed",
    "both",
    "not_working",
    "no_job_in_hours_year",
    "no_spouse",
    "missing",
)
#: Only codes that decide alone. Code 0 is deliberately absent because
#: it needs the presence and whether-worked checks in resolve_status.
CODE_MEANINGS: dict[int, str] = {
    1: "employee",
    2: "both",
    3: "self_employed",
    8: "missing",
    9: "missing",
}
#: The inapplicable code; it resolves through the cited items.
INAPPLICABLE_CODE = 0
#: How the whether-worked-since item resolves the inapplicable code.
WORKED_SINCE_STATUSES: dict[int, str] = {
    0: "no_job_in_hours_year",
    1: "no_job_in_hours_year",
    5: "not_working",
    8: "missing",
    9: "missing",
}
#: The result's columns, in order.
COLUMNS: tuple[str, ...] = (
    "interview",
    "reference_person_worker_status",
    "reference_person_worker_status_code",
    "spouse_worker_status",
    "spouse_worker_status_code",
)


def resolve_status(
    code: int, worked_since: int, *, spouse_present: bool = True
) -> str:
    """Resolve one documented pair. Use the default for the reference person.

    Raise ValueError for either unknown code or a nonzero status when
    the spouse is absent.
    """
    if (
        any(
            isinstance(value, bool) or not isinstance(value, (int, np.integer))
            for value in (code, worked_since)
        )
        or (code != INAPPLICABLE_CODE and code not in CODE_MEANINGS)
        or worked_since not in WORKED_SINCE_STATUSES
    ):
        raise ValueError("undocumented code")
    if not spouse_present:
        if code != INAPPLICABLE_CODE:
            raise ValueError("worker status for an absent spouse")
        return "no_spouse"
    if code == INAPPLICABLE_CODE:
        return WORKED_SINCE_STATUSES[worked_since]
    return CODE_MEANINGS[code]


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
        **{
            f"{role}_worker_status": entry["worker_status"][role]
            for role in ROLES
        },
        **{
            f"{role}_worked_since": entry["worked_since"][role]
            for role in ROLES
        },
    }


def worker_status_variables(
    wave: int,
) -> dict[str, tuple[str, str, int, int]]:
    """Each registered item as ``(variable, label, start, end)``."""

    return {
        key: (item["variable"], item["label"], item["start"], item["end"])
        for key, item in _items(_entry(wave)).items()
    }


def _check_codes(entry: Mapping[str, Any]) -> None:
    status_codes = {*CODE_MEANINGS, INAPPLICABLE_CODE}
    for role in ROLES:
        item = entry["worker_status"][role]
        if set(item["codes"]) != status_codes:
            raise ValueError(
                f"registry: codes of {item['variable']} differ from "
                "CODE_MEANINGS"
            )
        worked = entry["worked_since"][role]
        if set(WORKED_SINCE_STATUSES) != set(worked["codes"]):
            raise ValueError(
                f"registry: codes of {worked['variable']} differ from "
                "WORKED_SINCE_STATUSES"
            )


def _documented(codes: pd.Series, item: Mapping, wave: int) -> None:
    undocumented = ~codes.isin(list(item["codes"]))
    if undocumented.any():
        raise PsidReadError(
            wave,
            item["variable"],
            "undocumented code",
            rows=int(undocumented.sum()),
        )


def _status(
    codes: pd.Series,
    worked: pd.Series,
    item: Mapping,
    worked_item: Mapping,
    wave: int,
    present: pd.Series | None,
) -> pd.Series:
    _documented(codes, item, wave)
    _documented(worked, worked_item, wave)
    absent = (
        pd.Series(False, index=codes.index) if present is None else ~present
    )
    inapplicable = codes.eq(INAPPLICABLE_CODE)
    stray = absent & ~inapplicable
    if stray.any():
        raise PsidReadError(
            wave,
            item["variable"],
            "worker status for an absent spouse",
            rows=int(stray.sum()),
        )
    status = np.where(
        absent,
        "no_spouse",
        np.where(
            inapplicable,
            worked.map(WORKED_SINCE_STATUSES).fillna("").to_numpy(),
            codes.map(CODE_MEANINGS).fillna("").to_numpy(),
        ),
    )
    return pd.Series(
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
    _check_codes(entry)
    items = _items(entry)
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
            status_codes = codes(f"{role}_worker_status")
            out[f"{role}_worker_status"] = _status(
                status_codes,
                codes(f"{role}_worked_since"),
                items[f"{role}_worker_status"],
                items[f"{role}_worked_since"],
                wave,
                present if role == "spouse" else None,
            )
            out[f"{role}_worker_status_code"] = status_codes.astype("int64")
        return pd.DataFrame(out, columns=list(COLUMNS))
    except Exception as exc:
        error = _read_error(wave, exc)
    raise error


@_clean_raise
def read_worker_status(
    wave: int,
    *,
    data_dir: str | Path | None = None,
    records_sha256: str | None = None,
) -> pd.DataFrame:
    """Read one wave's worker status, one row per family interview.

    The files are ``<PSID folder>/family/<wave>/FAM<wave>ER.sps`` and
    ``FAM<wave>ER.txt``, the folder resolved as
    :mod:`populace_dynamics.data.psid` resolves it.  The setup is
    verified against the registry before the records are opened, and
    only the registered columns are read.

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
        for each role its ``*_worker_status`` (categorical over
        :data:`STATUSES`) and the raw ``*_worker_status_code``
        (``int64``).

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
