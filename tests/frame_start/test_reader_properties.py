"""Property tests of the frame reader's ten invariants, on invented frames.

Each test states one invariant from the package docstring and checks it with
Hypothesis over frames ``invented.draw_invented_frame`` draws: one to six
people per household, clones, three source years, top-coded ages, and, at a
drawn rate, flawed spouse links. The checks compute what they expect from
the drawn tables, with mappings written out here from the T1 brief rather
than taken from the package.
"""

from __future__ import annotations

import math
import re
from types import MappingProxyType

import h5py
import numpy as np
import pandas as pd
import pytest
from hypothesis import HealthCheck, Phase, assume, given, settings
from hypothesis import strategies as st

from populace_dynamics.frame_start import (
    FrameReadError,
    MissingFrameColumn,
    RealFrameRefused,
    entry_point_token,
    frame_structure,
    invented,
    kish_effective_n,
    observed_prior_year_wage,
    pin,
    read_frame,
    reader,
)

from ._helpers import (
    BRIEF_HOUSEHOLD_FIELDS,
    BRIEF_PERSON_FIELDS,
    OPTIONAL_FIELDS,
    scratch_dir,
    sha256_of,
    with_dtype,
    with_field,
)

LIGHT = settings(
    max_examples=30,
    deadline=None,
    database=None,
    phases=(
        Phase.explicit,
        Phase.reuse,
        Phase.generate,
        Phase.target,
        Phase.shrink,
    ),
    suppress_health_check=(HealthCheck.too_slow,),
)

# Section 3.2 of the T1 brief: each field the file holds, and the column it
# becomes. Fields that feed only the spouse links have no column.
FILE_TO_COLUMN = {
    "person_id": "person_id",
    "person_household_id": "household_id",
    "person_marital_unit_id": "marital_unit_id",
    "source_person_id": "source_person_id",
    "source_year": "source_year",
    "person_support_channel": "support_channel",
    "person_support_clone_index": "support_clone_index",
    "age": "age",
    "is_female": "is_female",
    "A_SEX": "cps_sex_code",
    "A_MARITL": "cps_marital_code",
    "is_separated": "is_separated",
    "is_surviving_spouse": "is_surviving_spouse",
    "employment_income_before_lsr": "employment_income",
    "self_employment_income_before_lsr": "self_employment_income",
    "self_employment_income_last_year": "self_employment_income_last_year",
    "previous_year_income_available": "previous_year_income_available",
    "WSAL_VAL": "cps_wage_report",
    "SEMP_VAL": "cps_self_employment_report",
    "weeks_worked": "weeks_worked",
    "hours_worked_last_week": "hours_worked_last_week",
    "WKSWORK": "cps_weeks_worked",
    "HRSWK": "cps_usual_weekly_hours",
    "is_self_employed": "is_self_employed",
    "PEIO1COW": "cps_class_of_worker",
    "detailed_occupation_recode": "detailed_occupation_recode",
    "social_security_retirement": "social_security_retirement",
    "social_security_disability": "social_security_disability",
    "social_security_survivors": "social_security_survivors",
    "social_security_dependents": "social_security_dependents",
    "SS_VAL": "cps_social_security_report",
    "RESNSS1": "cps_ss_reason_1",
    "RESNSS2": "cps_ss_reason_2",
    "is_disabled": "is_disabled",
    "PEDISDRS": "PEDISDRS",
    "PEDISEAR": "PEDISEAR",
    "PEDISEYE": "PEDISEYE",
    "PEDISOUT": "PEDISOUT",
    "PEDISPHY": "PEDISPHY",
    "PEDISREM": "PEDISREM",
    "PEINUSYR": "cps_year_of_entry_code",
    "PENATVTY": "cps_nativity_code",
    "PRCITSHP": "cps_citizenship_code",
    "cps_employment_income_last_year": "cps_employment_income_last_year",
    "cps_educational_attainment": "cps_educational_attainment",
    "A_HGA": "A_HGA",
}
MARITAL_GROUP = {
    1: "married",
    2: "married",
    3: "married",
    4: "widowed",
    5: "divorced_or_separated",
    6: "divorced_or_separated",
    7: "never_married",
}

frame_options = st.fixed_dictionaries(
    {
        "n_households": st.integers(0, 25),
        "seed": st.integers(0, 2**32 - 1),
        "optional_columns": st.lists(
            st.sampled_from(OPTIONAL_FIELDS), unique=True
        ).map(tuple),
        "link_noise": st.sampled_from((0.0, 0.3, 1.0)),
    }
)


def _read(options, *, edit=None, **read_kwargs):
    """Draw tables, optionally edit them, write them and read them back."""
    tables = invented.draw_invented_frame(**options)
    if edit is not None:
        tables = edit(tables)
    with scratch_dir() as folder:
        path = folder / "frame.h5"
        invented.write_frame_tables(path, tables)
        frame = read_frame(path, **read_kwargs)
    return tables, frame


def _expected(values: np.ndarray):
    if values.dtype.kind == "S":
        return [value.decode("ascii") for value in values.tolist()]
    if values.dtype.kind == "u" and values.dtype.itemsize == 1:
        return values.astype(bool).tolist()
    return values.tolist()


def _plain(value):
    if isinstance(value, (dict, MappingProxyType)):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    return value


# --------------------------------------------------------------------------
# 1. Round trip
# --------------------------------------------------------------------------


@LIGHT
@given(frame_options)
def test_round_trip(options):
    tables, frame = _read(options)
    person, persons = tables["person"], frame.persons
    assert len(persons) == len(person)
    assert persons["person_id"].is_unique
    for field, column in FILE_TO_COLUMN.items():
        if field not in person.dtype.names:
            assert column not in persons.columns
            continue
        assert persons[column].tolist() == _expected(person[field]), field
    assert (
        persons["annual_hours"].tolist()
        == (person["WKSWORK"] * person["HRSWK"]).tolist()
    )
    assert persons["marital_group"].tolist() == [
        MARITAL_GROUP[code] for code in person["A_MARITL"].tolist()
    ]
    household, households = tables["household"], frame.households
    assert households["household_id"].tolist() == (
        household["household_id"].tolist()
    )
    assert households["household_weight"].tolist() == (
        household["household_weight"].tolist()
    )


# --------------------------------------------------------------------------
# 2. Weights
# --------------------------------------------------------------------------


@LIGHT
@given(frame_options)
def test_person_weights_are_household_weights(options):
    tables, frame = _read(options)
    drawn = dict(
        zip(
            tables["household"]["household_id"].tolist(),
            tables["household"]["household_weight"].tolist(),
            strict=True,
        )
    )
    persons = frame.persons
    assert persons["person_weight"].tolist() == [
        drawn[h] for h in persons["household_id"].tolist()
    ]
    sizes = persons["household_id"].value_counts()
    expected = sum(w * int(sizes.get(h, 0)) for h, w in drawn.items())
    assert math.isclose(
        persons["person_weight"].sum(), expected, rel_tol=1e-12, abs_tol=1e-9
    )


# --------------------------------------------------------------------------
# 3. Spouse links
# --------------------------------------------------------------------------


def _oracle(person: np.ndarray):
    """Spouse and partner links by brute force, person by person."""
    n = len(person)
    household = person["person_household_id"].tolist()
    line = person["A_LINENO"].tolist()
    spouse = person["A_SPOUSE"].tolist()
    unit = person["person_marital_unit_id"].tolist()
    ids = person["person_id"].tolist()
    match = {}
    for i in range(n):
        if spouse[i] > 0:
            found = [
                j
                for j in range(n)
                if j != i
                and household[j] == household[i]
                and line[j] == spouse[i]
            ]
            match[i] = found[0] if len(found) == 1 else None
    kept = {
        i: j for i, j in match.items() if j is not None and match.get(j) == i
    }
    members = {}
    for i in range(n):
        members.setdefault(unit[i], []).append(i)
    partner = {}
    for group in members.values():
        if len(group) == 2:
            partner[group[0]], partner[group[1]] = group[1], group[0]
    counts = {
        "line_number_spouse": len(match),
        "kept": len(kept),
        "dropped_no_unique_match": sum(j is None for j in match.values()),
        "dropped_not_reciprocal": sum(
            j is not None and i not in kept for i, j in match.items()
        ),
        "kept_split_marital_units": sum(
            unit[i] != unit[j] for i, j in kept.items()
        ),
        "marital_partner_without_line_link": sum(
            i not in kept for i in partner
        ),
    }
    spouse_ids = [ids[kept[i]] if i in kept else None for i in range(n)]
    partner_ids = [ids[partner[i]] if i in partner else None for i in range(n)]
    return spouse_ids, partner_ids, counts


def _ids(series: pd.Series):
    return [None if pd.isna(v) else int(v) for v in series.tolist()]


@LIGHT
@given(frame_options)
def test_spouse_links_are_symmetric(options):
    _, frame = _read(options)
    persons = frame.persons.set_index("person_id")
    for person_id, spouse_id in persons["spouse_person_id"].items():
        if pd.isna(spouse_id):
            continue
        assert spouse_id != person_id
        assert persons.loc[spouse_id, "spouse_person_id"] == person_id
        assert (
            persons.loc[spouse_id, "household_id"]
            == persons.loc[person_id, "household_id"]
        )


@LIGHT
@given(frame_options)
def test_spouse_links_and_counts_match_a_brute_force_oracle(options):
    tables, frame = _read(options)
    spouse_ids, partner_ids, counts = _oracle(tables["person"])
    assert _ids(frame.persons["spouse_person_id"]) == spouse_ids
    assert _ids(frame.persons["marital_unit_partner_id"]) == partner_ids
    assert dict(frame.provenance["spouse_links"]) == counts


# --------------------------------------------------------------------------
# 4. Named fields only
# --------------------------------------------------------------------------

EXTRA_FIELD = "zz_not_in_the_brief"
EXTRA_VALUE = -7_250_000_000_000.5


def _add_extra_fields(tables):
    tables = dict(tables)
    for entity in ("person", "household"):
        table = tables[entity]
        tables[entity] = with_field(
            table, EXTRA_FIELD, "<f8", np.full(len(table), EXTRA_VALUE)
        )
    return tables


@LIGHT
@given(frame_options)
def test_only_named_fields_are_read(options):
    reads = []
    original = h5py.Dataset.__getitem__

    def spy(self, args, new_dtype=None):
        names = None if new_dtype is None else tuple(new_dtype.names)
        reads.append((self.name, names))
        return original(self, args, new_dtype=new_dtype)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(h5py.Dataset, "__getitem__", spy)
        _, frame = _read(options, edit=_add_extra_fields)

    allowed = {
        "/person/table": BRIEF_PERSON_FIELDS,
        "/household/table": BRIEF_HOUSEHOLD_FIELDS,
    }
    assert sorted(name for name, _ in reads) == sorted(allowed)
    for name, names in reads:
        assert names is not None, "a whole row was read"
        assert set(names) <= allowed[name]
    fields_read = frame.provenance["fields_read"]
    assert set(fields_read["person"]) <= BRIEF_PERSON_FIELDS
    assert set(fields_read["household"]) <= BRIEF_HOUSEHOLD_FIELDS
    assert EXTRA_FIELD not in repr(_plain(frame.provenance))
    for table in (frame.persons, frame.households):
        assert EXTRA_FIELD not in table.columns
        for column in table.columns:
            values = table[column]
            if pd.api.types.is_numeric_dtype(values):
                numbers = values.to_numpy(dtype=float, na_value=np.nan)
                assert not (numbers == EXTRA_VALUE).any()


# --------------------------------------------------------------------------
# 5. The refusal
# --------------------------------------------------------------------------

names = st.text(alphabet=st.characters(codec="utf-8"), min_size=1, max_size=20)


@LIGHT
@given(
    frame_options,
    names,
    names,
    st.one_of(st.none(), st.text(max_size=80), st.binary(max_size=40)),
)
def test_the_pinned_frame_is_refused_without_a_registered_token(
    options, name, other, wrong
):
    assume(name != other)
    tables = invented.draw_invented_frame(**options)
    with scratch_dir() as folder, pytest.MonkeyPatch.context() as patch:
        path = folder / "frame.h5"
        invented.write_frame_tables(path, tables)
        pinned = dict(pin.FRAME_PIN)
        pinned["sha256"] = sha256_of(path)
        patch.setattr(pin, "FRAME_PIN", MappingProxyType(pinned))

        patch.setattr(reader, "REGISTERED_ENTRY_POINTS", frozenset({name}))
        token = entry_point_token(name)
        assume(wrong != token)
        with pytest.raises(RealFrameRefused):
            read_frame(path, token=wrong)
        with pytest.raises(RealFrameRefused):
            read_frame(path, token=reader._token_for(other))
        frame = read_frame(path, token=token)
        assert frame.provenance["matches_pin"] is True
        assert len(frame.persons) == len(tables["person"])

        patch.setattr(reader, "REGISTERED_ENTRY_POINTS", frozenset())
        for refused in (None, wrong, token):
            with pytest.raises(RealFrameRefused):
                read_frame(path, token=refused)
        structure = frame_structure(path)
        assert structure.tables["person"].rows == len(tables["person"])


# --------------------------------------------------------------------------
# 6. The prior-year wage gate
# --------------------------------------------------------------------------


@LIGHT
@given(frame_options)
def test_the_prior_year_wage_is_finite_exactly_where_it_is_observed(options):
    tables, frame = _read(options)
    person = tables["person"]
    if "cps_employment_income_last_year" not in person.dtype.names:
        with pytest.raises(MissingFrameColumn):
            observed_prior_year_wage(frame)
        return
    observed = (person["person_support_channel"] == b"asec") & (
        person["previous_year_income_available"] == 1
    )
    wage = observed_prior_year_wage(frame).to_numpy()
    assert np.isfinite(wage).tolist() == observed.tolist()
    drawn = person["cps_employment_income_last_year"]
    assert wage[observed].tolist() == drawn[observed].tolist()


# --------------------------------------------------------------------------
# 7. Determinism
# --------------------------------------------------------------------------


@LIGHT
@given(frame_options, st.booleans())
def test_two_reads_of_one_file_are_equal(options, clear_cache):
    tables = invented.draw_invented_frame(**options)
    with scratch_dir() as folder:
        path = folder / "frame.h5"
        invented.write_frame_tables(path, tables)
        first = read_frame(path)
        if clear_cache:
            reader._HASH_CACHE.clear()
        second = read_frame(path)
    pd.testing.assert_frame_equal(first.persons, second.persons)
    pd.testing.assert_frame_equal(first.households, second.households)
    assert first.provenance == second.provenance
    assert _plain(first.provenance) == _plain(second.provenance)


# --------------------------------------------------------------------------
# 8. Errors carry no cell value
# --------------------------------------------------------------------------

# Sentinels use only the digits 2 to 9. A planted value sits in one row, so
# a message that counts rows prints "1", which no sentinel holds.
sentinels = st.text(alphabet="23456789", min_size=3, max_size=12).map(int)
plantings = st.sampled_from(
    (
        ("unknown code", "A_MARITL"),
        ("unknown code", "age"),
        ("unknown text", "person_support_channel"),
        ("wrong dtype", "A_MARITL"),
        ("wrong dtype", "person_id"),
        ("wrong dtype", "is_disabled"),
        ("wrong dtype", "person_support_channel"),
    )
)


def _plant(kind, field, sentinel, row):
    def edit(tables):
        tables = dict(tables)
        person = tables["person"].copy()
        if kind == "unknown code":
            person[field][row] = sentinel
        elif kind == "unknown text":
            person[field][row] = str(sentinel).encode("ascii")
        else:
            values = np.zeros(len(person), dtype="<f8")
            values[row] = sentinel + 0.25
            person = with_dtype(person, field, "<f8", values)
        tables["person"] = person
        return tables

    return edit


@LIGHT
@given(
    frame_options.filter(lambda o: o["n_households"] > 0),
    plantings,
    sentinels,
    st.integers(0, 10**6),
)
def test_errors_carry_no_cell_value(options, planting, sentinel, position):
    kind, field = planting
    rows = len(invented.draw_invented_frame(**options)["person"])
    edit = _plant(kind, field, sentinel, position % rows)
    with pytest.raises(FrameReadError) as caught:
        _read(options, edit=edit)
    error = caught.value
    text = str(error) + repr(error.args)
    assert field in text
    planted = set(str(sentinel)) | set(str(sentinel + 0.25))
    digits = set(re.sub(r"\D", "", "".join(planted)))
    assert not digits & set(text)
    assert error.__cause__ is None and error.__context__ is None


# --------------------------------------------------------------------------
# 9. Age codes
# --------------------------------------------------------------------------


@LIGHT
@given(frame_options)
def test_age_top_codes(options):
    _, frame = _read(options)
    age = frame.persons["age"]
    code = frame.persons["age_top_code"]
    assert ((code == "80_84") == (age == 80)).all()
    assert ((code == "85_plus") == (age == 85)).all()
    assert ((code == "none") == (age <= 79)).all()


# --------------------------------------------------------------------------
# 10. Kish's effective sample size, against the replicated sample
# --------------------------------------------------------------------------


@settings(LIGHT, max_examples=50)
@given(st.lists(st.integers(1, 30), min_size=1, max_size=60))
def test_kish_effective_n_matches_the_replicated_sample(weights):
    # Each person appears weight times. The replicated sample's rows from one
    # person are one cluster, so its effective size is the squared row count
    # over the sum of each cluster's squared row count.
    rows = np.repeat(np.arange(len(weights)), weights)
    _, cluster_rows = np.unique(rows, return_counts=True)
    replicated = len(rows) ** 2 / float(np.sum(cluster_rows**2))
    assert math.isclose(kish_effective_n(weights), replicated, rel_tol=1e-12)
