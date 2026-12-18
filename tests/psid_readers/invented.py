"""Invented PSID-style setup and record files for the reader tests.

PSID use follows the project's data-access record.

Every variable name, label and value here is invented.  Names and
labels carry no digit and the test wave's only digit is 1, so a test can
check that an error message carries no digit of a planted value.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

WAVE = 1111

#: (name, start, end, label): an invented family-file layout.  ``XFILL``
#: is never registered; ``XWKA`` and ``XWKB`` sit at the end of a record.
LAYOUT: tuple[tuple[str, int, int, str], ...] = (
    ("XID", 1, 5, "INVENTED FAMILY INTERVIEW NUMBER"),
    ("XFILL", 6, 8, "INVENTED UNREGISTERED ITEM"),
    ("XSPP", 9, 9, "INVENTED WTR SPOUSE IN FAMILY"),
    ("XHRA", 10, 13, "INVENTED TOTAL HOURS OF FIRST ROLE"),
    ("XHRB", 14, 17, "INVENTED TOTAL HOURS OF SECOND ROLE"),
    ("XWSA", 18, 18, "INVENTED SELF OR OTHERS FIRST ROLE"),
    ("XWSB", 19, 19, "INVENTED SELF OR OTHERS SECOND ROLE"),
    ("XWKA", 20, 20, "INVENTED WTR WORKED FIRST ROLE"),
    ("XWKB", 21, 21, "INVENTED WTR WORKED SECOND ROLE"),
)
WIDTH = max(end for _, _, end, _ in LAYOUT)

HOURS_RANGE = (1, 5000)
HOURS_MISSING = (9998, 9999)
#: Codes of the invented hours items that the invented registry leaves
#: undocumented, each written with digits 2 to 9 only.
UNDOCUMENTED_HOURS = tuple(
    code
    for code in range(HOURS_RANGE[1] + 1, HOURS_MISSING[0])
    if set(str(code)) <= set("23456789")
)


def setup_text(
    layout: Sequence[tuple[str, int, int, str]] = LAYOUT,
) -> str:
    """An SPSS setup file in the layout the ``psid`` module parses."""

    columns = "\n".join(
        f"      {name:<10s} {start:>5d} - {end:<5d}"
        for name, start, end, _ in layout
    )
    labels = "\n".join(
        f'   {name:<10s} "{label}"' for name, _, _, label in layout
    )
    return (
        "FILE HANDLE PSID / NAME = '[PATH]\\FAMINVENTED.txt' LRECL = "
        f"{WIDTH} .\n"
        "DATA LIST FILE = PSID FIXED /\n"
        f"{columns}\n"
        "   .\n\n"
        "VARIABLE LABELS\n"
        f"{labels}\n"
        "   .\n\n"
        "EXECUTE .\n"
    )


def record(values: Mapping[str, Any], *, width: int = WIDTH) -> str:
    """One fixed-width record; each value right-justified in its columns.

    A value given as a string is written as is, padded on the left.  A
    variable without a value is left blank.
    """

    chars = [" "] * width
    for name, start, end, _ in LAYOUT:
        if name not in values:
            continue
        token = str(values[name]).rjust(end - start + 1)
        if len(token) != end - start + 1:
            raise ValueError(f"{name}: value wider than its columns")
        chars[start - 1 : end] = token
    return "".join(chars)


def write_family(
    folder: Path,
    records: Sequence[str],
    *,
    wave: int = WAVE,
    setup: str | None = None,
    newline: str = "\n",
    trailing: bool = True,
) -> tuple[Path, Path, str]:
    """Write ``family/<wave>/FAM<wave>ER.sps`` and ``.txt`` under ``folder``.

    Returns the setup path, the records path and the setup's SHA-256.
    """

    base = Path(folder) / "family" / str(wave)
    base.mkdir(parents=True, exist_ok=True)
    setup_path = base / f"FAM{wave}ER.sps"
    records_path = base / f"FAM{wave}ER.txt"
    setup_bytes = (setup_text() if setup is None else setup).encode("ascii")
    setup_path.write_bytes(setup_bytes)
    body = newline.join(records)
    if trailing and records:
        body += newline
    records_path.write_bytes(body.encode("ascii"))
    return setup_path, records_path, hashlib.sha256(setup_bytes).hexdigest()


def _item(name: str, **extra: Any) -> dict[str, Any]:
    for variable, start, end, label in LAYOUT:
        if variable == name:
            return {
                "variable": variable,
                "label": label,
                "start": start,
                "end": end,
                **extra,
            }
    raise KeyError(name)


def _shared(sha256: str, wave: int) -> dict[str, Any]:
    return {
        "setup": {"file": f"FAM{wave}ER.sps", "sha256": sha256},
        "interview": _item("XID", valid_range=(1, 99999)),
        "spouse_present": _item(
            "XSPP",
            codes={1: "Spouse in family", 5: "All others"},
            present_codes=(1,),
            absent_codes=(5,),
        ),
    }


def hours_entry(sha256: str, *, wave: int = WAVE) -> dict[str, Any]:
    """An invented hours registry entry over :data:`LAYOUT`."""

    def hours(name: str) -> dict[str, Any]:
        return _item(
            name,
            reported_range=HOURS_RANGE,
            not_working_codes=(0,),
            missing_codes=HOURS_MISSING,
        )

    return {
        **_shared(sha256, wave),
        "hours": {
            "reference_person": hours("XHRA"),
            "spouse": hours("XHRB"),
        },
    }


def worker_status_entry(sha256: str, *, wave: int = WAVE) -> dict[str, Any]:
    """An invented worker-status registry entry over :data:`LAYOUT`."""

    status_codes = {
        1: "Others only",
        2: "Others and self",
        3: "Self only",
        8: "Does not know",
        9: "No answer",
        0: "Inapplicable",
    }
    worked_codes = {
        1: "Yes",
        5: "No",
        8: "Does not know",
        9: "No answer",
        0: "Inapplicable",
    }
    return {
        **_shared(sha256, wave),
        "worker_status": {
            "reference_person": _item("XWSA", codes=status_codes),
            "spouse": _item("XWSB", codes=status_codes),
        },
        "worked_since": {
            "reference_person": _item("XWKA", codes=worked_codes),
            "spouse": _item("XWKB", codes=worked_codes),
        },
    }


def full_record(
    interview: int,
    *,
    spouse: int = 1,
    hours: tuple[Any, Any] = (40, 30),
    status: tuple[Any, Any] = (1, 1),
    worked: tuple[Any, Any] = (0, 0),
    filler: Any = 777,
) -> str:
    """A complete invented record; any field may be overridden."""

    return record(
        {
            "XID": interview,
            "XFILL": filler,
            "XSPP": spouse,
            "XHRA": hours[0],
            "XHRB": hours[1],
            "XWSA": status[0],
            "XWSB": status[1],
            "XWKA": worked[0],
            "XWKB": worked[1],
        }
    )


def assert_clean(error: BaseException, *plants) -> None:
    """Check the complete exception graph, including hidden contexts."""
    pending = [error]
    seen = set()
    while pending:
        exc = pending.pop()
        if id(exc) in seen:
            continue
        seen.add(id(exc))
        pending.extend(
            e for e in (exc.__cause__, exc.__context__) if e is not None
        )
        for value in (
            exc,
            *exc.args,
            *vars(exc).values(),
            *getattr(exc, "__notes__", ()),
        ):
            for plant in plants:
                raw = (
                    plant if isinstance(plant, bytes) else str(plant).encode()
                )
                for rendered in (str(value), repr(value)):
                    assert raw not in rendered.encode()
                    assert repr(raw)[2:-1] not in rendered
                if isinstance(value, bytes):
                    assert raw not in value


@contextmanager
def rejects(expected, *plants, **kwargs):
    """Assert the error type and check planted text and bytes on every path."""
    with pytest.raises(expected, **kwargs) as caught:
        yield caught
    assert_clean(caught.value, "35678", "QZR", *plants)
