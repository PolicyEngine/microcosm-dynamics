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

Statuses (:data:`STATUSES`), per role:

* ``employee``, ``both``, ``self_employed``: codes 1, 2 and 3
  (:data:`CODE_MEANINGS`);
* ``missing``: codes 8 (DK) and 9 (NA; refused);
* the inapplicable code 0 (:data:`INAPPLICABLE_CODE`) resolves through
  the items the codebook names for it: ``no_spouse`` when the
  spouse-presence item says no spouse or partner is in the family unit;
  otherwise, by the whether-worked-since item
  (:data:`WORKED_SINCE_STATUSES`), ``not_working`` for "has not worked
  for money since January 1" of the prior year (code 5) and ``missing``
  for DK, NA or refused whether worked (8, 9).

Worker status' ``not_working`` (no work for money since January 1 of
the prior year) is a different concept from hours' ``not_working`` in
:mod:`populace_dynamics.data.psid_work_hours` (no work for money in the
hours year).

Invariants (tested with invented records in ``tests/psid_readers``):

1. One row per record: every physical record gives exactly one row, in
   input order.  A duplicate or non-positive interview number raises.
2. Closed statuses: every row's status belongs to :data:`STATUSES`, for
   every code the registry documents.
3. Missing never becomes a status: a DK, NA or refused code, or an
   inapplicable code whose whether-worked item is DK, NA or refused,
   gives ``missing``; a missing spouse gives ``no_spouse``.
4. Undocumented codes, undocumented combinations and blanks raise
   :class:`PsidReadError`, whose message names the wave, the variable
   and the kind of fault, counts rows, and carries no record value.
5. Only registered columns reach the result.
6. The setup file is verified first (:func:`verify_setup`); any changed
   byte, label or column refuses the read.
7. Determinism: two reads give equal frames.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.data.psid_setup_verifier import (
    PsidReadError,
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
    "worker_status_variables",
]

ROLES: tuple[str, ...] = ("reference_person", "spouse")
#: The closed set of per-role worker statuses.
STATUSES: tuple[str, ...] = (
    "employee",
    "self_employed",
    "both",
    "not_working",
    "no_spouse",
    "missing",
)
#: The status of each worker-status code that decides it alone.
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
#: Its other codes (0 working now, 1 yes) contradict code 0 and raise.
WORKED_SINCE_STATUSES: dict[int, str] = {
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
        if not set(WORKED_SINCE_STATUSES) <= set(worked["codes"]):
            raise ValueError(
                f"registry: codes of {worked['variable']} lack a "
                "resolution code"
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
    resolve = inapplicable & ~absent
    unresolved = resolve & ~worked.isin(list(WORKED_SINCE_STATUSES))
    if unresolved.any():
        raise PsidReadError(
            wave,
            item["variable"],
            "inapplicable code without its condition",
            rows=int(unresolved.sum()),
        )
    status = np.where(
        absent,
        "no_spouse",
        np.where(
            resolve,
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
    *, records_sha256: str | None = None,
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

        interview = interview_numbers(codes("interview"), items["interview"], wave)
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


def read_worker_status(
    wave: int, *, data_dir: str | Path | None = None, records_sha256: str | None = None
) -> pd.DataFrame:
    """Read one wave's worker status, one row per family interview.

    The files are ``<PSID folder>/family/<wave>/FAM<wave>ER.sps`` and
    ``FAM<wave>ER.txt``, the folder resolved as
    :mod:`populace_dynamics.data.psid` resolves it.  The setup is
    verified against the registry before the records are opened, and
    only the registered columns are read.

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
    return _read(entry, wave, setup_path, records_path, records_sha256=records_sha256)
