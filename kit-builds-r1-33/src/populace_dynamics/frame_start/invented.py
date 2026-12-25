"""Invented frames in the layout of Microcosm's US frame.

Nothing here comes from a real record or a published figure. Every value is
drawn from a seeded ``numpy.random.Generator``, and the codes the reader does
not interpret (class of worker, Social Security reasons, disability,
nativity, citizenship, year of entry, occupation and ``A_HGA``) are invented
small integers with no claimed meaning.

Layout, as the start lane recorded it for the pinned release: one group per
entity (``person``, ``household``, ``tax_unit``, ``family``, ``spm_unit``,
``marital_unit``) and a ``_time_period`` group, each holding a ``table``
dataset of records whose first field is ``index``. Every field the reader
requires is written at the pinned release's dtype. The root attribute
``label`` reads ``INVENTED DATA - NOT THE US``.

Three functions:

- :func:`draw_invented_frame` draws the tables and returns them as numpy
  record arrays, one per group.
- :func:`write_frame_tables` writes record arrays in that layout. Tests use
  it to write tables they have edited.
- :func:`write_invented_frame` does both.

Three options, all off by default:

- ``optional_columns`` adds any of the reader's optional person columns
  (``cps_employment_income_last_year``, ``cps_educational_attainment``,
  ``A_HGA``).
- ``link_noise`` is the chance that a drawn household with a couple or
  at least two adults gets one spouse-link flaw. The flaw can be a
  one-sided or dangling ``A_SPOUSE``, a pointer to one's own line, a
  repeated ``A_LINENO``, a couple split across marital units, or two
  unmarried adults sharing one. Clones copy their source's flaw.
- ``benefit_reasons`` gives the two Social Security reasons the meaning that
  the starting stock reads: 1 retired, 2 disabled, 3 widowed, 4 spouse,
  5 surviving child, 6 dependent child, 7 for a child, 8 other. It adds
  spouses paid beside reason 4, parents paid for a child, disabled people
  paid beside 3, 4 or 6, and beneficiaries whose pay is above the limit of
  the earnings test. Clones copy their source's reasons and benefits.

Prior wages and education use separate streams. The education label and
code describe a single draw. Adding any optional column leaves every
other column unchanged. The ``link_noise`` option changes the links,
the marital units and, through the unit count, the ids and the row order.
The ``benefit_reasons`` option has a stream of its own too, and changes the
benefits, their reasons and the pay of people who work, and nothing else.

A clone (``puf_tax_detail``, clone index 1 and up) copies its ASEC source's
people, line numbers, ``source_person_id``, source year and
``previous_year_income_available`` flag, and redraws its earnings amounts
and its prior-year wage, as imputed values.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping

import numpy as np

from . import columns
from .pin import START_YEAR

INVENTED_LABEL = "INVENTED DATA - NOT THE US"
ENTITY_GROUPS: tuple[str, ...] = (
    "person",
    "household",
    "tax_unit",
    "family",
    "spm_unit",
    "marital_unit",
)
TIME_PERIOD_GROUP = "_time_period"
SOURCE_YEARS: tuple[int, ...] = (2022, 2023, 2024)

# Additional fields the reader does not request from HDF5. The writer
# fills them so the other entity groups link up.
_PERSON_LINK_FIELDS = (
    ("person_tax_unit_id", "<i8"),
    ("person_family_id", "<i8"),
    ("person_spm_unit_id", "<i8"),
)

_CLONE_SHARE = 0.25
_COUPLE_SHARE = 0.7


def _optional(optional_columns: Iterable[str]) -> tuple[str, ...]:
    chosen = set(optional_columns)
    unknown = sorted(chosen - set(columns.OPTIONAL_PERSON_FIELD_NAMES))
    if unknown:
        raise ValueError(f"unknown optional columns: {unknown}")
    return tuple(
        name for name in columns.OPTIONAL_PERSON_FIELD_NAMES if name in chosen
    )


def person_dtype(optional_columns: Iterable[str] = ()) -> np.dtype:
    """The person table's record dtype, with any optional columns."""
    optional = _optional(optional_columns)
    fields = [("index", "<i8")]
    fields += [(s.field, s.dtype) for s in columns.REQUIRED_PERSON_FIELDS]
    fields += list(_PERSON_LINK_FIELDS)
    fields += [
        (s.field, s.dtype)
        for s in columns.OPTIONAL_PERSON_FIELDS
        if s.field in optional
    ]
    return np.dtype(fields)


def household_dtype() -> np.dtype:
    """The household table's record dtype."""
    return np.dtype(
        [("index", "<i8")]
        + [(s.field, s.dtype) for s in columns.REQUIRED_HOUSEHOLD_FIELDS]
    )


def _id_table(name: str, ids: np.ndarray) -> np.ndarray:
    table = np.zeros(len(ids), dtype=[("index", "<i8"), (name, "<i8")])
    table["index"] = np.arange(len(ids))
    table[name] = np.sort(ids)
    return table


def _top_coded(true_age: int) -> float:
    if true_age <= columns.MAX_SINGLE_YEAR_AGE:
        return float(true_age)
    if true_age < columns.TOP_CODE_85_PLUS:
        return float(columns.TOP_CODE_80_84)
    return float(columns.TOP_CODE_85_PLUS)


def _draw_person(rng, *, adult: bool, couple_member: bool) -> dict:
    true_age = int(rng.integers(18, 96)) if adult else int(rng.integers(0, 18))
    female = bool(rng.random() < 0.5)
    if couple_member:
        marital = 1 if rng.random() < 0.9 else 2
    elif adult:
        marital = int(rng.choice([3, 4, 5, 6, 7]))
    else:
        marital = 7

    worker = adult and true_age < 75 and rng.random() < 0.7
    wage = float(round(rng.uniform(500, 120_000))) if worker else 0.0
    self_employed = worker and rng.random() < 0.12
    se_income = (
        float(round(rng.uniform(-4_000, 60_000))) if self_employed else 0.0
    )
    se_last_year = (
        float(round(rng.uniform(-4_000, 60_000))) if self_employed else 0.0
    )
    weeks = int(rng.integers(1, 53)) if worker else 0
    hours_last_week = int(rng.integers(0, 61)) if worker else 0
    usual_hours = int(rng.integers(1, 61)) if worker else 0

    retirement = (
        float(round(rng.uniform(4_000, 40_000)))
        if adult and true_age >= 62 and rng.random() < 0.75
        else 0.0
    )
    disability = (
        float(round(rng.uniform(3_000, 30_000)))
        if adult and 25 <= true_age < 62 and rng.random() < 0.06
        else 0.0
    )
    survivors = (
        float(round(rng.uniform(3_000, 30_000)))
        if marital == 4 and rng.random() < 0.5
        else 0.0
    )
    dependents = (
        float(round(rng.uniform(1_000, 12_000)))
        if not adult and rng.random() < 0.04
        else 0.0
    )
    ss_report = int(retirement + disability + survivors + dependents)
    disabled = disability > 0 or (adult and rng.random() < 0.05)
    foreign_born = rng.random() < 0.15

    person = {
        "age": _top_coded(true_age),
        "is_female": female,
        "A_SEX": 2 if female else 1,
        "A_MARITL": marital,
        "A_SPOUSE": 0,
        "A_LINENO": 0,
        "is_separated": marital == 6,
        "is_surviving_spouse": marital == 4 and rng.random() < 0.8,
        "employment_income_before_lsr": wage,
        "self_employment_income_before_lsr": se_income,
        "self_employment_income_last_year": se_last_year,
        "previous_year_income_available": bool(rng.random() < 0.6),
        "WSAL_VAL": int(wage),
        "SEMP_VAL": int(se_income),
        "weeks_worked": float(weeks),
        "hours_worked_last_week": float(hours_last_week),
        "WKSWORK": weeks,
        "HRSWK": usual_hours,
        "is_self_employed": self_employed,
        "PEIO1COW": int(rng.integers(1, 9)) if worker else 0,
        "detailed_occupation_recode": (
            int(rng.integers(1, 24)) if worker else 0
        ),
        "social_security_retirement": retirement,
        "social_security_disability": disability,
        "social_security_survivors": survivors,
        "social_security_dependents": dependents,
        "SS_VAL": ss_report,
        "RESNSS1": int(rng.integers(1, 9)) if ss_report > 0 else 0,
        "RESNSS2": (
            int(rng.integers(1, 9))
            if ss_report > 0 and rng.random() < 0.2
            else 0
        ),
        "is_disabled": disabled,
        "PEINUSYR": int(rng.integers(1, 30)) if foreign_born else 0,
        "PENATVTY": int(rng.integers(2, 400)) if foreign_born else 1,
        "PRCITSHP": int(rng.integers(2, 6)) if foreign_born else 1,
    }
    for field in (
        "PEDISDRS",
        "PEDISEAR",
        "PEDISEYE",
        "PEDISOUT",
        "PEDISPHY",
        "PEDISREM",
    ):
        if true_age < 15:
            person[field] = 0
        else:
            person[field] = 1 if disabled and rng.random() < 0.4 else 2
    return person


def _draw_household(rng) -> dict:
    size = int(rng.integers(1, 7))
    n_adults = int(rng.integers(1, min(size, 3) + 1))
    couple = n_adults >= 2 and rng.random() < _COUPLE_SHARE
    members = [
        _draw_person(rng, adult=k < n_adults, couple_member=couple and k < 2)
        for k in range(size)
    ]
    for line, member in enumerate(members, start=1):
        member["A_LINENO"] = line
    if couple:
        members[0]["A_SPOUSE"] = members[1]["A_LINENO"]
        members[1]["A_SPOUSE"] = members[0]["A_LINENO"]
    return {
        "members": members,
        "couple": couple,
        "n_adults": n_adults,
        "split": False,
        "shared_unit": False,
        "source_year": int(rng.choice(SOURCE_YEARS)),
        "channel": "asec",
        "clone_index": 0,
    }


def _add_link_flaw(rng, household: dict) -> None:
    members = household["members"]
    kinds = []
    if household["couple"]:
        kinds += ["one_sided", "dangling", "split", "self"]
        if len(members) >= 3:
            kinds.append("repeated_line")
    elif household["n_adults"] >= 2:
        kinds.append("shared_unit")
    if not kinds:
        return
    kind = kinds[int(rng.integers(len(kinds)))]
    if kind == "one_sided":
        members[1]["A_SPOUSE"] = 0
    elif kind == "dangling":
        members[0]["A_SPOUSE"] = len(members) + 1 + int(rng.integers(0, 3))
    elif kind == "self":
        members[0]["A_SPOUSE"] = members[0]["A_LINENO"]
    elif kind == "repeated_line":
        members[2]["A_LINENO"] = members[1]["A_LINENO"]
    elif kind == "split":
        household["split"] = True
    else:
        household["shared_unit"] = True


def _add_benefit_reasons(rng, household: dict) -> None:
    """Coherent reasons, and the benefits and pay that the stock looks for."""
    members = household["members"]
    children = household["n_adults"] < len(members)
    for k, member in enumerate(members):
        adult, spouse = (
            k < household["n_adults"],
            household["couple"] and k < 2,
        )
        never, widowed = member["A_MARITL"] == 7, member["A_MARITL"] == 4
        first = second = 0
        if member["social_security_retirement"] > 0:
            first = 1
        elif member["social_security_disability"] > 0:
            first = 2
            if spouse:
                second = 4 if rng.random() < 0.5 else 0
            elif widowed and member["age"] >= 50:
                second = 3
            elif never:
                second = 6 if rng.random() < 0.5 else 0
        elif member["social_security_survivors"] > 0:
            first = 3
        elif member["social_security_dependents"] > 0:
            first = 6
        paid = 0
        if spouse and member["age"] >= 62 and rng.random() < 0.4:
            paid = 4
        elif adult and not first and children and rng.random() < 0.15:
            paid = 7
        if paid:
            member["social_security_dependents"] = float(
                round(rng.uniform(1_000, 12_000))
            )
            first, second = (first, paid) if first else (paid, 0)
        member["RESNSS1"], member["RESNSS2"] = first, second
        member["SS_VAL"] = int(
            member["social_security_retirement"]
            + member["social_security_disability"]
            + member["social_security_survivors"]
            + member["social_security_dependents"]
        )
        works = member["employment_income_before_lsr"] > 0
        if first and works and member["age"] >= 62 and rng.random() < 0.3:
            # Above every year's higher limit, for clones too, whose pay
            # is redrawn at 0.8 times and more.
            wage = float(round(rng.uniform(80_000, 120_000)))
            member["employment_income_before_lsr"] = wage
            member["WSAL_VAL"] = int(wage)


def _clone(rng, source: dict, clone_index: int) -> dict:
    clone = dict(source)
    clone["members"] = [dict(member) for member in source["members"]]
    clone["channel"] = "puf_tax_detail"
    clone["clone_index"] = clone_index
    for member in clone["members"]:
        for field in (
            "employment_income_before_lsr",
            "self_employment_income_before_lsr",
        ):
            if member[field] != 0:
                member[field] = float(
                    round(member[field] * rng.uniform(0.8, 1.2))
                )
    return clone


def _marital_units(household: dict) -> list[list[int]]:
    size = len(household["members"])
    paired = (household["couple"] and not household["split"]) or household[
        "shared_unit"
    ]
    if paired:
        return [[0, 1]] + [[k] for k in range(2, size)]
    return [[k] for k in range(size)]


def _prior_year_wage(rng, person: dict) -> float:
    wage = person["employment_income_before_lsr"]
    if person["person_support_channel"] == "puf_tax_detail":
        # An imputed value; the flag is copied from the ASEC source.
        return (
            float(round(rng.uniform(0, 100_000)))
            if rng.random() < 0.6
            else 0.0
        )
    if person["previous_year_income_available"]:
        if wage > 0:
            return float(round(wage * rng.uniform(0.7, 1.3)))
        return (
            float(round(rng.uniform(500, 60_000)))
            if rng.random() < 0.2
            else 0.0
        )
    # Not observed: the current year's wage or 0.
    return wage if rng.random() < 0.5 else 0.0


def _education(rng, person: dict) -> tuple[str, int]:
    if person["age"] < 15:
        return "not_in_universe", 0
    category = int(rng.integers(0, len(columns.EDUCATION_VALUES) - 1))
    return columns.EDUCATION_VALUES[category], category + 1


def draw_invented_frame(
    *,
    n_households: int,
    seed: int,
    optional_columns: Iterable[str] = (),
    link_noise: float = 0.0,
    benefit_reasons: bool = False,
) -> dict[str, np.ndarray]:
    """Draw an invented frame's tables, keyed by group name.

    Households have one to six people: couples, single adults and children,
    with clones of earlier households on the ``puf_tax_detail`` channel, the
    three source years, top-coded ages, and people with and without earnings
    and benefits. Rows are shuffled, so the order follows no household.
    """
    if int(n_households) != n_households or n_households < 0:
        raise ValueError("n_households must be a whole number, zero or more")
    if not 0.0 <= link_noise <= 1.0:
        raise ValueError("link_noise must lie between zero and one")
    optional = _optional(optional_columns)
    # A longer list of streams leaves the earlier ones as they were.
    seeds = np.random.SeedSequence(seed).spawn(5)
    main_seed, noise_seed, wage_seed, education_seed, reason_seed = seeds
    rng = np.random.default_rng(main_seed)
    noise_rng = np.random.default_rng(noise_seed)
    wage_rng = np.random.default_rng(wage_seed)
    education_rng = np.random.default_rng(education_seed)
    reason_rng = np.random.default_rng(reason_seed)

    households: list[dict] = []
    fresh: list[int] = []
    clone_counts: dict[int, int] = {}
    serial = 0
    for _ in range(int(n_households)):
        if fresh and rng.random() < _CLONE_SHARE:
            source = fresh[int(rng.integers(len(fresh)))]
            clone_counts[source] = clone_counts.get(source, 0) + 1
            households.append(
                _clone(rng, households[source], clone_counts[source])
            )
            continue
        household = _draw_household(rng)
        if noise_rng.random() < link_noise:
            _add_link_flaw(noise_rng, household)
        if benefit_reasons:
            _add_benefit_reasons(reason_rng, household)
        for member in household["members"]:
            serial += 1
            member["source_person_id"] = (
                f"INV{household['source_year']:04d}{serial:015d}"
            )
        fresh.append(len(households))
        households.append(household)

    persons: list[dict] = []
    n_units = 0
    for h, household in enumerate(households):
        for unit in _marital_units(household):
            for k in unit:
                member = dict(household["members"][k])
                member["household_position"] = h
                member["unit_position"] = n_units
                member["person_support_channel"] = household["channel"]
                member["person_support_clone_index"] = household["clone_index"]
                member["source_year"] = household["source_year"]
                persons.append(member)
            n_units += 1

    for person in persons:
        if columns.PRIOR_YEAR_WAGE in optional:
            person[columns.PRIOR_YEAR_WAGE] = _prior_year_wage(
                wage_rng, person
            )
        if (
            columns.EDUCATIONAL_ATTAINMENT in optional
            or columns.EDUCATION_CODE in optional
        ):
            value, code = _education(education_rng, person)
            person[columns.EDUCATIONAL_ATTAINMENT] = value
            person[columns.EDUCATION_CODE] = code

    n_persons = len(persons)
    person_ids = rng.permutation(n_persons) + 100_001
    household_ids = rng.permutation(len(households)) + 1_001
    unit_ids = rng.permutation(n_units) + 500_001
    family_ids = rng.permutation(len(households)) + 300_001
    spm_ids = rng.permutation(len(households)) + 400_001
    weights = np.round(rng.uniform(50, 3_000, size=len(households)), 2)
    person_order = rng.permutation(n_persons)
    household_order = rng.permutation(len(households))

    table = np.zeros(n_persons, dtype=person_dtype(optional))
    ordered = [persons[i] for i in person_order]
    table["index"] = np.arange(n_persons)
    table["person_id"] = person_ids[person_order]
    hh_position = np.array(
        [p["household_position"] for p in ordered], dtype=np.int64
    )
    unit_position = np.array(
        [p["unit_position"] for p in ordered], dtype=np.int64
    )
    table["person_household_id"] = household_ids[hh_position]
    table["person_marital_unit_id"] = unit_ids[unit_position]
    table["person_tax_unit_id"] = unit_ids[unit_position] + 200_000
    table["person_family_id"] = family_ids[hh_position]
    table["person_spm_unit_id"] = spm_ids[hh_position]
    skip = {
        "person_id",
        "person_household_id",
        "person_marital_unit_id",
    }
    for spec in (
        columns.REQUIRED_PERSON_FIELDS + columns.OPTIONAL_PERSON_FIELDS
    ):
        if spec.field in skip or spec.field not in table.dtype.names:
            continue
        values = [p[spec.field] for p in ordered]
        if spec.dtype.startswith("|S"):
            values = [str(v).encode("ascii") for v in values]
        table[spec.field] = np.array(values, dtype=spec.dtype)

    household_table = np.zeros(len(households), dtype=household_dtype())
    household_table["index"] = np.arange(len(households))
    household_table["household_id"] = household_ids[household_order]
    household_table["household_weight"] = weights[household_order]

    time_period = np.zeros(1, dtype=[("index", "<i8"), ("values", "<i8")])
    time_period["values"] = START_YEAR

    return {
        "person": table,
        "household": household_table,
        "tax_unit": _id_table("tax_unit_id", unit_ids + 200_000),
        "family": _id_table("family_id", family_ids),
        "spm_unit": _id_table("spm_unit_id", spm_ids),
        "marital_unit": _id_table("marital_unit_id", unit_ids),
        TIME_PERIOD_GROUP: time_period,
    }


def write_frame_tables(
    path: str | os.PathLike,
    tables: Mapping[str, np.ndarray],
    *,
    label: str = INVENTED_LABEL,
) -> None:
    """Write record arrays as ``<group>/table`` datasets, in the frame layout.

    The root attribute ``label`` is set to ``label``. Each table must be a
    one-dimensional numpy record array.
    """
    for name, table in tables.items():
        table = np.asarray(table)
        if table.dtype.names is None or table.ndim != 1:
            raise ValueError(f"table {name!r} is not a record array")
    import h5py

    with h5py.File(os.fspath(path), "w") as handle:
        handle.attrs["label"] = label
        for name, table in tables.items():
            handle.create_group(name).create_dataset(
                "table", data=np.asarray(table)
            )


def write_invented_frame(
    path: str | os.PathLike,
    *,
    n_households: int,
    seed: int,
    optional_columns: Iterable[str] = (),
    link_noise: float = 0.0,
    benefit_reasons: bool = False,
) -> None:
    """Draw an invented frame and write it to ``path``.

    See :func:`draw_invented_frame` for the options.
    """
    write_frame_tables(
        path,
        draw_invented_frame(
            n_households=n_households,
            seed=seed,
            optional_columns=optional_columns,
            link_noise=link_noise,
            benefit_reasons=benefit_reasons,
        ),
    )
