"""The PSID fields that make up a person's yearly labor income.

PSID use follows the project's data-access record. This module opens no
survey record. The table in ``data/external/psid_yearly_labor_income_v1``
lists each wave's fields: variable, setup label, inclusive one-indexed
columns, codebook page, codes and use. It also lists each person's formula:
the total, its parts and the rule for them. Text in the table is ours, not
PSID's, except for the setup labels.

Invariants
----------

* The table's bytes match one pinned SHA-256. Any other bytes raise.
* The waves are exactly the direct interview waves of
  :mod:`populace_dynamics.data.psid_covered_earnings_registry`. Any other
  wave raises.
* Within a wave, each field name and each variable appears once.
* A wave's setup passes only if its bytes, and every listed label and
  column pair, match the table.
* What this module returns can't be changed in place.

Points
------

A point is something about a field or formula that bears on its use. An
"open" point is one that no codebook entry settles. A "read" point is one
that an entry states.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from populace_dynamics.data import psid_setup_verifier
from populace_dynamics.data.psid_covered_earnings_registry import (
    DIRECT_INVENTORY_WAVES,
    earnings_reference_year,
)

__all__ = [
    "TABLE_PATH",
    "TABLE_SHA256",
    "Codes",
    "Field",
    "Formula",
    "LaborIncomeError",
    "Point",
    "SharesEntry",
    "WaveFields",
    "points",
    "registered_waves",
    "verify_wave_setup",
    "wave_fields",
]

TABLE_PATH = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "external"
    / "psid_yearly_labor_income_v1"
    / "fields.json"
)
TABLE_SHA256 = (
    "515b786c0f42011b7fa29c5a13455c85e6244e85a266fb708319edb20f4429ea"
)


class LaborIncomeError(ValueError):
    """A wave, role, field, code or record that the table doesn't allow.

    Messages name waves, fields and rules. They never repeat a token or a
    record's identifier.
    """


@dataclass(frozen=True, slots=True)
class Codes:
    """How a field's tokens read.

    ``top`` and ``bottom`` stand for that amount or beyond. ``sample``
    marks a family in an added sample. ``unprinted`` lists the largest
    codes that fit the columns but that the entry doesn't print.
    ``listed`` holds the plain codes of a field that isn't in dollars. Some
    questions and counts that no result uses have no codes here at all.
    """

    listed: tuple[int, ...] = ()
    units: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({})
    )
    negative: bool = False
    top: int | None = None
    bottom: int | None = None
    sample: int | None = None
    dollar_or_less: int | None = None
    missing: tuple[int, ...] = ()
    wild: tuple[int, ...] = ()
    unprinted: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class SharesEntry:
    """What the entries say of a joint amount and the persons' shares of it.

    ``stated`` says whether an entry states that the shares make up the
    joint amount. ``variable`` and ``page`` name that entry. If none states
    it, they name the joint amount's own.
    """

    stated: bool
    variable: str
    page: int


@dataclass(frozen=True, slots=True)
class Field:
    """One PSID variable.

    ``owner`` is a person, the couple or the family. It's "reference person
    or couple" if the entry doesn't settle which. ``shares`` names the
    fields that hold each person's share of a joint amount, and
    ``shares_entry`` says whether they make it up.
    """

    field: str
    variable: str
    label: str
    start: int
    end: int
    page: int
    owner: str
    use: str
    unit: str
    codes: Codes
    evidence: str
    kind: str | None = None
    accuracy: str | None = None
    points: tuple[str, ...] = ()
    shares: tuple[str, ...] = ()
    shares_entry: SharesEntry | None = None

    @property
    def width(self) -> int:
        return self.end - self.start + 1

    @property
    def in_dollars(self) -> bool:
        return self.unit.startswith("dollars")


@dataclass(frozen=True, slots=True)
class Formula:
    """One person's total, the parts it adds up, and the rule for them.

    ``open_parts`` names the parts that the total might leave out, because
    its entry doesn't clearly count them. The 1982 entry prints no list. Its
    parts aren't open, because other entries of that wave count them all.
    """

    role: str
    rule: str
    total: str
    parts: tuple[str, ...]
    bracketed_parts: tuple[str, ...]
    open_parts: tuple[str, ...]
    evidence: str
    points: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Point:
    """A point's status, "open" or "read", and its text."""

    status: str
    text: str


@dataclass(frozen=True, slots=True)
class WaveFields:
    """One interview wave's sources, fields and formulas."""

    wave: int
    income_year: int
    setup: str
    setup_sha256: str
    codebook: str
    codebook_sha256: str
    fields: Mapping[str, Field]
    formulas: Mapping[str, Formula]


def _codes(entry: Mapping) -> Codes:
    values = {
        key: tuple(value) if isinstance(value, list) else value
        for key, value in entry.items()
    }
    if "units" in values:
        values["units"] = MappingProxyType(dict(values["units"]))
    return Codes(**values)


def _field(entry: Mapping) -> Field:
    values = {**entry, "codes": _codes(entry["codes"])}
    lists = {key: tuple(entry.get(key, ())) for key in ("points", "shares")}
    if "shares_entry" in values:
        values["shares_entry"] = SharesEntry(**values["shares_entry"])
    return Field(**{**values, **lists})


def _formula(entry: Mapping) -> Formula:
    return Formula(
        **{
            key: tuple(value) if isinstance(value, list) else value
            for key, value in entry.items()
        }
    )


def _wave(wave: int, entry: Mapping) -> WaveFields:
    fields = {row["field"]: _field(row) for row in entry["fields"]}
    variables = {field.variable for field in fields.values()}
    if not len(entry["fields"]) == len(fields) == len(variables):
        raise LaborIncomeError(f"PSID {wave}: a field appears twice")
    if entry["income_year"] != earnings_reference_year(wave):
        raise LaborIncomeError(f"PSID {wave}: wrong income year")
    return WaveFields(
        wave=wave,
        income_year=entry["income_year"],
        setup=entry["setup"]["relative_path"],
        setup_sha256=entry["setup"]["sha256"],
        codebook=entry["codebook"]["relative_path"],
        codebook_sha256=entry["codebook"]["sha256"],
        fields=MappingProxyType(fields),
        formulas=MappingProxyType(
            {row["role"]: _formula(row) for row in entry["formulas"]}
        ),
    )


def _parse(data: bytes) -> dict:
    """Refuse any bytes but the pinned ones, then build the table."""

    if hashlib.sha256(data).hexdigest() != TABLE_SHA256:
        raise LaborIncomeError("the field table's bytes have changed")
    table = json.loads(data)
    waves = {
        int(wave): _wave(int(wave), entry)
        for wave, entry in table["waves"].items()
    }
    if tuple(waves) != DIRECT_INVENTORY_WAVES:
        raise LaborIncomeError(
            "the field table's waves aren't the direct ones"
        )
    return {
        "waves": MappingProxyType(waves),
        "points": MappingProxyType(
            {name: Point(**point) for name, point in table["points"].items()}
        ),
    }


@lru_cache(maxsize=1)
def _table() -> dict:
    return _parse(TABLE_PATH.read_bytes())


def registered_waves() -> tuple[int, ...]:
    """Return the interview waves whose income year PSID asks directly."""

    return tuple(_table()["waves"])


def points() -> Mapping[str, Point]:
    """Return the text of every point that a field or formula names."""

    return _table()["points"]


def wave_fields(wave: int) -> WaveFields:
    """Return one wave's fields and formulas, read only.

    Raises:
        LaborIncomeError: If the wave isn't a direct interview wave.
    """

    if type(wave) is not int or wave not in _table()["waves"]:
        raise LaborIncomeError("not a registered interview wave")
    return _table()["waves"][wave]


def verify_wave_setup(
    wave: int, setup_path: str | Path
) -> psid_setup_verifier.VerifiedLayout:
    """Check a wave's setup file and return its verified columns.

    Raises:
        LaborIncomeError: If the wave isn't registered.
        psid_setup_verifier.SetupMismatch: If the file's bytes, or any
            listed label or columns, differ from the table.
    """

    source = wave_fields(wave)
    return psid_setup_verifier.verify_setup(
        setup_path,
        sha256=source.setup_sha256,
        variables={
            field.variable: psid_setup_verifier.SetupVariable(
                field.label, field.start, field.end
            )
            for field in source.fields.values()
        },
    )
