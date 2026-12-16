"""Test household reconstruction and attained ages on invented data only."""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
from inspect import Parameter, signature
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.open_population import acs_bridge as bridge
from populace_dynamics.open_population.acs_bridge import (
    ATTAINED_AGE_STREAM_TAG,
    MARITAL_STATUSES,
    RELATIONSHIPS,
    STRATA,
    AttainedAgeRule,
    InvalidAttainedAgeRule,
    InvalidAttainedAges,
    InvalidHousehold,
    InvalidLinks,
    InvalidUnit,
    LinkStatus,
    attained_ages,
    household_links,
    restrict_links,
)
from populace_dynamics.open_population.acs_reader import (
    AcsYear,
    ReplicateDesign,
)
from populace_dynamics.open_population.conventions import (
    LIVE_FERTILITY_STREAM_TAG,
    NEWBORN_SEX_STREAM_TAG,
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import OpenPopulationError

_SOURCE = ConventionSource("toy calendar", ConventionStatus.INVENTED)
_RULE = AttainedAgeRule(7, 19, 0.25, 0.125, _SOURCE)
_ZERO_SHARES = AttainedAgeRule(
    7, 1, 0, 0, ConventionSource("invented", ConventionStatus.INVENTED)
)
_BIG = 2**53
_MAX = 2**63 - 1
_TINY = np.nextafter(0.0, 1.0)
_ROWS = ("spouse_row", "partner_row", "parent_row", "second_parent_row")
_STATUS = ("spouse_link", "partner_link", "parent_link")
_HEAD = "reference_person"
_PARTNER = "unmarried_partner"
_RESIDENTS = ("institutional_resident", "noninstitutional_resident")


def _persons(rows):
    frame = pd.DataFrame(
        rows,
        columns=[
            "household",
            "person_number",
            "relationship",
            "marital_status",
        ],
    )
    return frame.assign(
        person_weight=1.0,
        age=np.arange(len(frame), dtype=np.int64),
        sex=np.resize(["blue", "green"], len(frame)),
        nativity="field",
        citizenship="silver",
        entry_year=pd.NA,
    )


def _family():
    return _persons(
        [
            (8, 9, "parent", "widowed"),
            (8, 1, _HEAD, "married"),
            (8, 2, "spouse", "married"),
            (8, 3, "child", "never_married"),
            (8, 4, "parent", "divorced"),
            (8, 6, _PARTNER, "divorced"),
            (8, 7, "other_member", "married"),
        ]
    )


def _couple_links():
    people = pd.DataFrame(
        {
            "household": ["ab", "ab"],
            "person_number": ["x", "y"],
            "relationship": [_HEAD, "spouse"],
            "marital_status": ["married"] * 2,
        }
    )
    links = household_links(people)
    assert links.spouse_row.tolist() == [1, 0]
    return links


def _expected(records):
    result = pd.DataFrame(records, columns=["stratum", *_ROWS, *_STATUS])
    for name in _ROWS:
        result[name] = pd.array(result[name], dtype="Int64")
    return result


def test_reader_handoff_and_public_vocabulary():
    """Pin the two consumers' common input and the order of all outputs."""
    assert RELATIONSHIPS == (
        _HEAD,
        "spouse",
        _PARTNER,
        "child",
        "parent",
        "other_member",
        *_RESIDENTS,
    )
    assert MARITAL_STATUSES == (
        "never_married",
        "married",
        "divorced",
        "widowed",
    )
    assert STRATA == ("household", "institutional", "noninstitutional")
    assert {s.name: s.value for s in LinkStatus} == {
        "LINKED": "linked",
        "NO_RELATION": "no_relation",
        "NOT_IN_HOUSEHOLD": "not_in_household",
        "UNKNOWN": "unknown",
    }
    year = AcsYear(
        2012, _family(), np.ones((7, 1)), ReplicateDesign(1, 0.5, _SOURCE)
    )
    frame = year.persons
    assert frame.person_number.tolist() == [1, 2, 3, 4, 6, 7, 9]
    links = household_links(frame)
    home, linked, unknown, none = (
        "household",
        "linked",
        "unknown",
        "no_relation",
    )
    expected = _expected(
        [
            (home, 1, 4, 3, 6, linked, linked, linked),
            (home, 0, None, None, None, linked, unknown, unknown),
            (home, None, None, 0, None, none, unknown, linked),
            (home, None, None, None, None, none, unknown, unknown),
            (home, None, 0, None, None, none, linked, unknown),
            (home, None, None, None, None, unknown, unknown, unknown),
            (home, None, None, None, None, none, unknown, unknown),
        ]
    )
    assert_frame_equal(links, expected)
    assert isinstance(links.index, pd.RangeIndex)
    assert all(type(value) is str for name in _STATUS for value in links[name])
    np.testing.assert_array_equal(
        attained_ages(
            frame.age,
            replace(_RULE, younger_share=0, older_share=0),
            year=year.year,
            seed=0,
        ),
        frame.age,
    )


def test_imports_stay_with_the_shared_contract():
    tree = ast.parse(Path(bridge.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            names = [node.module]
        else:
            continue
        for name in names:
            assert name.split(".")[0] not in {
                "engine",
                "cola_track_a",
                "baselines",
            }
            if name.startswith("populace_dynamics"):
                assert name in {
                    "populace_dynamics.open_population.conventions",
                    "populace_dynamics.open_population.errors",
                }


def test_absences_contradictions_and_shared_quarters():
    people = _persons(
        [
            ("a", 1, _HEAD, "married"),
            ("b", 1, _HEAD, "never_married"),
            ("b", 2, "spouse", "married"),
            ("c", 1, _HEAD, "married"),
            ("c", 2, "spouse", "widowed"),
            ("d", 1, _HEAD, "divorced"),
            ("d", 2, "spouse", "divorced"),
            ("d", 3, "spouse", "married"),
            ("d", 4, _PARTNER, "never_married"),
            ("d", 5, _PARTNER, "married"),
            ("d", 6, "parent", "married"),
            ("d", 7, "parent", "married"),
            ("d", 8, "parent", "married"),
            ("d", 9, "child", "divorced"),
            ("e", 1, _RESIDENTS[0], "married"),
            ("e", 2, _RESIDENTS[1], "divorced"),
            ("e", 3, _RESIDENTS[1], "married"),
        ]
    )
    links = household_links(people)
    outside, none, unknown = "not_in_household", "no_relation", "unknown"
    assert links.spouse_link.tolist() == [
        outside,
        *([unknown] * 7),
        none,
        *([unknown] * 4),
        none,
        unknown,
        none,
        unknown,
    ]
    assert (
        links.partner_link.tolist()
        == [none, none, unknown, none] + [unknown] * 13
    )
    assert links.parent_link.tolist() == [
        outside,
        outside,
        unknown,
        outside,
        *([unknown] * 9),
        "linked",
        unknown,
        unknown,
        unknown,
    ]
    assert links.stratum.tolist() == ["household"] * 14 + [
        "institutional",
        "noninstitutional",
        "noninstitutional",
    ]
    assert links[list(_ROWS)].count().sum() == 1
    assert links.parent_row[13] == 5


def test_person_numbers_sort_exactly_with_text_and_unsigned_keys():
    people = _persons(
        [
            ("west", "p9", "parent", "married"),
            ("west", "p10", "parent", "married"),
            ("west", "x", _HEAD, "never_married"),
            ("east", "x", _HEAD, "divorced"),
            ("east", "p9", "child", "married"),
        ]
    )
    people.index = [1, 1, 9, 7, 7]
    text = household_links(people)
    assert text.parent_row[2] == 1 and text.second_parent_row[2] == 0
    assert text.parent_row[4] == 3
    people["household"] = np.array([_BIG] * 3 + [_BIG + 1] * 2, dtype=np.int64)
    people["person_number"] = np.array(
        [2**64 - 1, 2**64 - 2, 0, 0, 2**64 - 1], dtype=np.uint64
    )
    assert_frame_equal(household_links(people), text)
    people["person_number"] = pd.array(
        [np.uint64(_BIG + 1), np.int64(_BIG), 0, 0, 1], dtype=object
    )
    assert_frame_equal(household_links(people), text)


@settings(max_examples=8, deadline=None, derandomize=True)
@example(positive=1, negative=-1)
@given(positive=st.integers(1, _MAX), negative=st.integers(-_MAX - 1, -1))
def test_negative_parent_number_sorts_before_positive(positive, negative):
    people = pd.DataFrame(
        {
            "household": [1] * 3,
            "relationship": [_HEAD, "parent", "parent"],
            "marital_status": ["married"] * 3,
            "person_number": [0, positive, negative],
        }
    )
    head = household_links(people).iloc[0]
    assert (head.parent_row, head.second_parent_row) == (2, 1)


@pytest.mark.parametrize("kind", ["i8", "u8"])
def test_foreign_byte_order_keeps_integer_keys_exact(kind):
    people = _family()
    expected = household_links(people)
    dtype = np.dtype(kind).newbyteorder("S")
    for name in ("household", "person_number"):
        people[name] = (people[name] + _BIG).astype(dtype)
    assert_frame_equal(household_links(people), expected)


def _reference(people):
    """Walk households with lists and apply the relationship table literally."""
    groups = {}
    for i, home in enumerate(people.household):
        groups.setdefault(home, []).append(i)
    roles = people.relationship.tolist()
    marital = people.marital_status.tolist()
    numbers = people.person_number.tolist()
    records = [None] * len(people)
    for group in groups.values():
        head = next((i for i in group if roles[i] == _HEAD), None)
        spouses = [i for i in group if roles[i] == "spouse"]
        partners = [i for i in group if roles[i] == _PARTNER]
        parents = sorted(
            (i for i in group if roles[i] == "parent"), key=numbers.__getitem__
        )
        for i in group:
            stratum = {
                _RESIDENTS[0]: "institutional",
                _RESIDENTS[1]: "noninstitutional",
            }.get(roles[i], "household")
            spouse = partner = first = second = None
            s = p = r = "unknown"
            if spouses and (i == head or i in spouses):
                if (
                    len(spouses) == 1
                    and marital[head] == marital[spouses[0]] == "married"
                ):
                    spouse = spouses[0] if i == head else head
                    s = "linked"
            elif marital[i] != "married":
                s = "no_relation"
            elif i == head:
                s = "not_in_household"

            if len(partners) == 1 and (i == head or i in partners):
                partner = partners[0] if i == head else head
                p = "linked"
            elif i == head and not partners:
                p = "no_relation"

            if roles[i] == "child":
                first, r = head, "linked"
            elif i == head:
                if not parents:
                    r = "not_in_household"
                elif len(parents) <= 2:
                    first, r = parents[0], "linked"
                    if len(parents) == 2:
                        second = parents[1]
            records[i] = (stratum, spouse, partner, first, second, s, p, r)
    return _expected(records)


@st.composite
def _files(draw):
    ordinary = st.lists(st.sampled_from(RELATIONSHIPS[1:6]), max_size=7)
    conflicting = st.sampled_from(
        [
            ["spouse", "spouse"],
            [_PARTNER] * 2,
            ["parent"] * 3,
            ["parent", "parent", "spouse", _PARTNER, "child"],
        ]
    )
    quarters = st.lists(st.sampled_from(_RESIDENTS), min_size=1, max_size=4)
    groups = draw(
        st.lists(
            st.one_of(
                st.one_of(ordinary, conflicting).map(
                    lambda rest: [_HEAD, *rest]
                ),
                quarters,
            ),
            min_size=1,
            max_size=4,
        )
    )
    rows = []
    for key, roles in enumerate(groups):
        for number, role in enumerate(roles):
            rows.append(
                (key, number, role, draw(st.sampled_from(MARITAL_STATUSES)))
            )
    return _persons(draw(st.permutations(rows)))


@settings(max_examples=65, deadline=None, derandomize=True)
@given(people=_files())
def test_matches_reference_and_links_stay_home(people):
    before = people.copy(deep=True)
    links = household_links(people)
    assert_frame_equal(people, before)
    assert_frame_equal(links, _reference(people))
    for name in _ROWS:
        for i, j in links[name].dropna().items():
            assert i != j
            assert links.stratum[i] == links.stratum[j] == "household"
            assert people.household.iloc[i] == people.household.iloc[j]
            if name in ("spouse_row", "partner_row"):
                assert links.at[j, name] == i


@settings(max_examples=25, deadline=None, derandomize=True)
@given(people=_files(), data=st.data())
def test_permutation_renumbers_only_positions_and_ignores_age_and_sex(
    people, data
):
    links = household_links(people)
    order = list(data.draw(st.permutations(range(len(people)))))
    shuffled = people.iloc[order]
    expected = links.iloc[order].reset_index(drop=True)
    inverse = {old: new for new, old in enumerate(order)}
    for name in _ROWS:
        expected[name] = pd.array(
            [inverse.get(i) for i in expected[name]], dtype="Int64"
        )
    assert_frame_equal(household_links(shuffled), expected)
    for column in ("age", "sex"):
        changed = people.assign(**{column: shuffled[column].to_numpy()})
        assert_frame_equal(household_links(changed), links)
    assert_frame_equal(
        household_links(people.drop(columns=["age", "sex"])), links
    )


@settings(max_examples=20, deadline=None, derandomize=True)
@given(left=_files(), right=_files())
def test_disjoint_households_compose(left, right):
    right["household"] += left.household.max() + 1
    shifted = household_links(right)
    for name in _ROWS:
        shifted[name] = shifted[name] + len(left)
    expected = pd.concat([household_links(left), shifted], ignore_index=True)
    assert_frame_equal(household_links(pd.concat([left, right])), expected)


def test_cut_spouse_promote_second_parent_and_renumber_partner():
    links = household_links(_family())
    labels = pd.Series(
        [4, 4, 7, 4, pd.NA, 4, pd.NA], index=range(10, 17), dtype="Int64"
    )
    result = restrict_links(links, labels)
    home, linked, unknown, none, outside = (
        "household",
        "linked",
        "unknown",
        "no_relation",
        "not_in_household",
    )
    assert_frame_equal(
        result,
        _expected(
            [
                (home, None, None, None, None, none, unknown, unknown),
                (home, None, 4, 0, None, outside, linked, linked),
                (home, None, None, None, None, outside, unknown, unknown),
                (home, None, None, 1, None, none, unknown, linked),
                (home, None, 1, None, None, none, linked, unknown),
            ]
        ),
    )
    assert isinstance(result.index, pd.RangeIndex)
    first_only = restrict_links(links, [None, 1, None, None, 1, 2, 2])
    assert first_only.parent_row[0] == 1
    assert first_only.parent_link[0] == "linked"
    assert first_only.second_parent_row.isna().all()
    assert first_only.partner_link.tolist() == [
        outside,
        unknown,
        outside,
        unknown,
    ]


@pytest.mark.parametrize(
    "container",
    [
        list,
        tuple,
        lambda x: np.array(x, dtype=object),
        lambda x: pd.Series(x, dtype=object),
    ],
)
def test_mixed_labels_preserve_exact_units(container):
    links = household_links(_family())
    unit = container(
        [
            np.int64(_BIG),
            np.uint64(_BIG),
            _BIG + 1,
            str(_BIG),
            np.nan,
            _BIG,
            None,
        ]
    )
    result = restrict_links(links, unit)
    assert result.spouse_row.isna().all()
    assert result.partner_row[1] == 4
    assert result.parent_row[1] == 0
    assert result.parent_link[3] == "not_in_household"
    assert result.second_parent_row.isna().all()
    assert_frame_equal(
        result, restrict_links(links, ["a", "a", "b", "c", pd.NaT, "a", pd.NA])
    )


@settings(max_examples=8, deadline=None, derandomize=True)
@example(label=-1)
@given(label=st.integers(-_MAX - 1, -1))
def test_integer_unit_labels_do_not_wrap_at_64_bits(label):
    result = restrict_links(_couple_links(), [label, label + 2**64])
    assert result.spouse_row.isna().tolist() == [True, True]


def test_signed_unsigned_boundary_and_nullable_units():
    links = household_links(_family())
    signed, unsigned = np.int64(_MAX), np.uint64(_MAX + 1)
    unit = [signed, signed, unsigned, unsigned, signed, unsigned, None]
    expected = restrict_links(links, ["a", "a", "b", "b", "a", "b", None])
    assert_frame_equal(restrict_links(links, unit), expected)
    assert_frame_equal(
        restrict_links(links, pd.array(unit, dtype="UInt64")), expected
    )


@pytest.mark.parametrize(
    "labels",
    [
        [7, 7, 8, 7, 7, None, None],
        [_BIG + 1, _BIG + 1, _BIG, _BIG + 1, None, _BIG + 1, _BIG],
        [_MAX + 2, _MAX + 2, _MAX + 1, None, _MAX + 2, _MAX + 2, None],
        ["a", "a", "b", "a", "a", None, "b"],
    ],
)
@pytest.mark.parametrize(
    "container",
    [
        pd.Categorical,
        pd.CategoricalIndex,
        lambda x: pd.Series(x, index=range(7, 0, -1), dtype="category"),
    ],
)
def test_categories_beside_a_gap_keep_exact_labels(container, labels):
    links = household_links(_family())
    assert_frame_equal(
        restrict_links(links, container(labels)), _restricted(links, labels)
    )


@pytest.mark.parametrize("start", [_MAX - 3, _MAX + 1, -_MAX - 4, 3])
def test_integer_ranges_past_int64_match_python_ranges(start):
    links = household_links(_family())
    span = pd.RangeIndex(start, start + 7)
    assert_frame_equal(
        restrict_links(links, span),
        _restricted(links, list(range(start, start + 7))),
    )
    if start == 3:
        still = replace(_RULE, younger_share=0, older_share=0)
        ages = attained_ages(span, still, year=1, seed=1)
        assert ages.tolist() == list(range(3, 10))
    else:
        with pytest.raises(InvalidAttainedAges):
            attained_ages(span, _RULE, year=1, seed=1)


@pytest.mark.parametrize("dtype", ["i8", "u1", ">i4"])
def test_memory_maps_match_plain_arrays(tmp_path, dtype):
    plain = np.array([1, 1, 2, 1, 1, 2, 1], dtype=dtype)
    mapped = np.memmap(
        tmp_path / "values.bin", dtype=dtype, mode="w+", shape=plain.shape
    )
    mapped[:] = plain
    links = household_links(_family())
    assert_frame_equal(
        restrict_links(links, mapped), _restricted(links, plain.tolist())
    )
    ages = attained_ages(mapped, _RULE, year=5, seed=6)
    assert type(ages) is np.ndarray
    np.testing.assert_array_equal(
        ages, attained_ages(plain, _RULE, year=5, seed=6)
    )
    assert mapped.tolist() == plain.tolist()
    _refuse_vector(links, mapped[:, None])


def _refuse_vector(links, vector):
    with pytest.raises(InvalidUnit):
        restrict_links(links, vector)
    with pytest.raises(InvalidAttainedAges):
        attained_ages(vector, _RULE, year=5, seed=6)


class _Stripped(np.ndarray):
    """Drop trailing spaces on reading, as NumPy's character arrays do."""

    def __getitem__(self, index):
        value = super().__getitem__(index)
        return value.rstrip() if isinstance(value, str) else value


def test_other_array_classes_are_refused():
    links = household_links(_family())
    text = np.array(["a ", "a", "b", "a", "a", "b", "b"])
    letters = text.view(_Stripped)
    assert letters[0] == "a" != text[0]
    ones = np.ones(7, dtype=np.int64)
    for vector in (letters, ones.view(np.recarray), np.ma.array(ones)):
        _refuse_vector(links, vector)
    for labels in (text, list(letters)):
        assert_frame_equal(
            restrict_links(links, labels), _restricted(links, list(labels))
        )


@pytest.mark.parametrize(
    "box", [pd.Categorical, pd.CategoricalIndex, pd.Series]
)
def test_categories_pandas_cannot_list_have_named_refusals(box):
    """Pandas overflows on these categories, even the ones no row uses."""
    far = box(
        pd.Categorical.from_codes(
            [0] * 7, categories=pd.RangeIndex(_MAX, _MAX + 2)
        )
    )
    with pytest.raises(OverflowError):
        list(far)
    persons = _family()
    links = household_links(persons)
    _refuse_vector(links, far)
    for name in ("household", "person_number", "relationship"):
        with pytest.raises(InvalidHousehold):
            household_links(persons.assign(**{name: far}))
    for name in ("stratum", "spouse_link"):
        with pytest.raises(InvalidLinks):
            restrict_links(links.assign(**{name: far}), [1] * 7)
    near = box(pd.Categorical([4] * 7, categories=pd.RangeIndex(3, 5)))
    assert_frame_equal(restrict_links(links, near), links)


def test_unsigned_parents_sort_across_the_sign_bit():
    persons = _persons(
        [
            (8, 0, _HEAD, "married"),
            (8, _MAX + 1, "parent", "married"),
            (8, _MAX, "parent", "married"),
        ]
    ).astype({"person_number": "uint64"})
    first = household_links(persons).iloc[0]
    assert (first.parent_row, first.second_parent_row) == (2, 1)


@pytest.mark.parametrize(
    "units", [np.array([_MAX + 1, _MAX + 2], dtype="uint64"), ["a", "a "]]
)
def test_neighboring_unit_labels_stay_apart(units):
    links = household_links(_family().iloc[[1, 2]])
    assert links.spouse_row.tolist() == [1, 0]
    assert restrict_links(links, units).spouse_row.isna().all()


@settings(max_examples=8, deadline=None, derandomize=True)
@example(label="x")
@given(label=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1))
def test_unit_labels_are_case_sensitive(label):
    result = restrict_links(_couple_links(), [label, label.upper()])
    assert result.spouse_row.isna().tolist() == [True, True]


@settings(max_examples=3, deadline=None, derandomize=True)
@example(dtype=None)
@given(dtype=st.sampled_from([np.float16, np.float32, np.float64]))
def test_all_nan_float_labels_drop_everyone(dtype):
    labels = np.full(2, np.nan, dtype=dtype)
    assert restrict_links(_couple_links(), labels).empty


@pytest.mark.parametrize("dtype", ["datetime64[ns]", "timedelta64[ns]"])
def test_missing_temporal_labels_drop_but_values_are_not_integers(dtype):
    links = household_links(_family())
    unit = np.full(len(links), "NaT", dtype=dtype)
    assert restrict_links(links, unit).empty
    unit[0] = 1
    for vector in (unit, pd.Series(unit)):
        with pytest.raises(InvalidUnit):
            restrict_links(links, vector)
        with pytest.raises(InvalidAttainedAges):
            attained_ages(vector[:1], _RULE, year=9, seed=1)


def test_empty_inputs_and_dropping_everyone():
    empty = household_links(_family().iloc[:0])
    assert list(empty.columns) == ["stratum", *_ROWS, *_STATUS]
    assert all(empty[name].dtype == "Int64" for name in _ROWS)
    for dtype in ("int64", "float64", "str", "category"):
        plain = _family().iloc[:0].astype(dtype)
        assert_frame_equal(household_links(plain), empty)
    assert_frame_equal(restrict_links(empty, []), empty)
    for dtype in ("int64", "float64"):
        numeric = empty.astype(dict.fromkeys(["stratum", *_STATUS], dtype))
        assert_frame_equal(restrict_links(numeric, []), empty)
    assert_frame_equal(
        restrict_links(household_links(_family()), [None] * 7), empty
    )
    ages = attained_ages([], _RULE, year=0, seed=0)
    assert ages.shape == (0,) and ages.dtype == np.int64


@settings(max_examples=4, deadline=None, derandomize=True)
@example(width=1)
@given(width=st.integers(1, 4))
def test_attained_ages_refuses_empty_2d_pandas_array(width):
    empty = pd.array([], dtype="string").reshape(0, width)
    with pytest.raises(InvalidAttainedAges):
        attained_ages(empty, _ZERO_SHARES, year=1, seed=1)


@settings(max_examples=4, deadline=None, derandomize=True)
@example(width=1)
@given(width=st.integers(1, 4))
def test_restrict_links_refuses_empty_2d_pandas_array(width):
    links = _couple_links().iloc[:0]
    empty = pd.array([], dtype="string").reshape(0, width)
    with pytest.raises(InvalidUnit):
        restrict_links(links, empty)


def _restricted(links, labels):
    """Translate surviving edges directly, compacting parents in order."""
    kept = [i for i, x in enumerate(labels) if x is not None]
    records = []
    for i in kept:
        row = links.iloc[i]
        targets, statuses = [], []
        for relation, fields in (
            ("spouse_link", ["spouse_row"]),
            ("partner_link", ["partner_row"]),
            ("parent_link", ["parent_row", "second_parent_row"]),
        ):
            original = [row[name] for name in fields if pd.notna(row[name])]
            remaining = [
                kept.index(j) for j in original if labels[i] == labels[j]
            ]
            targets.extend(remaining + [None] * (len(fields) - len(remaining)))
            statuses.append(
                "not_in_household"
                if original and not remaining
                else row[relation]
            )
        records.append((row.stratum, *targets, *statuses))
    return _expected(records)


@settings(max_examples=32, deadline=None, derandomize=True)
@given(people=_files(), data=st.data())
def test_restriction_preserves_exactly_the_within_unit_links(people, data):
    links = household_links(people)
    n = len(links)
    assert_frame_equal(
        restrict_links(links, np.zeros(n, dtype=np.int64)), links
    )
    separate = restrict_links(links, range(n))
    assert separate[list(_ROWS)].isna().all().all()
    assert_frame_equal(separate, _restricted(links, list(range(n))))
    labels = data.draw(
        st.lists(
            st.sampled_from([None, 0, "0", _BIG, _BIG + 1]),
            min_size=n,
            max_size=n,
        )
    )
    assert_frame_equal(
        restrict_links(links, labels), _restricted(links, labels)
    )
    drop = data.draw(st.integers(0, n - 1))
    keep_others = ["one"] * n
    keep_others[drop] = None
    assert_frame_equal(
        restrict_links(links, keep_others), _restricted(links, keep_others)
    )


@settings(max_examples=30, deadline=None, derandomize=True)
@given(people=_files(), data=st.data())
def test_sequential_restriction_equals_combined_partition(people, data):
    links = household_links(people)
    choices = st.lists(
        st.sampled_from([None, 0, 1]), min_size=len(links), max_size=len(links)
    )
    first, second = data.draw(st.tuples(choices, choices))
    combined, remaining = [], []
    for a, b in zip(first, second, strict=True):
        if a is not None:
            remaining.append(b)
        combined.append(None if a is None or b is None else 2 * a + b)
    twice = restrict_links(restrict_links(links, first), remaining)
    assert_frame_equal(twice, restrict_links(links, combined))


@settings(max_examples=15, deadline=None, derandomize=True)
@given(people=_files(), seed=st.integers(0, 1000))
def test_inputs_and_outputs_are_independent(people, seed):
    original = people.copy(deep=True)
    links = household_links(people)
    before = links.copy(deep=True)
    unit = np.full(len(links), seed, dtype=np.int64)
    limited = restrict_links(links, unit)
    ages = people.age.to_numpy(copy=True)
    shifts = attained_ages(ages, _RULE, year=7, seed=seed)
    unchanged = attained_ages(
        ages, replace(_RULE, younger_share=0, older_share=0), year=7, seed=seed
    )
    assert_frame_equal(people, original)
    assert_frame_equal(links, before)
    assert (unit == seed).all()
    np.testing.assert_array_equal(ages, original.age)
    assert not np.shares_memory(ages, shifts)
    np.testing.assert_array_equal(unchanged, ages)
    assert not np.shares_memory(ages, unchanged)
    for name in links:
        if name in _ROWS:
            for storage in ("_data", "_mask"):
                assert not np.shares_memory(
                    getattr(links[name].array, storage),
                    getattr(limited[name].array, storage),
                )
        else:
            assert not np.shares_memory(
                links[name].to_numpy(), limited[name].to_numpy()
            )
    limited.iloc[0, 0] = "other"
    limited.loc[0, "spouse_row"] = 0
    limited.loc[0, "spouse_link"] = "other"
    assert_frame_equal(links, before)
    people.loc[0, "relationship"] = "other"
    unit[0] = -1
    assert_frame_equal(links, before)


@pytest.mark.parametrize(
    "name", ["household", "person_number", "relationship", "marital_status"]
)
def test_required_person_columns_and_unique_names(name):
    people = _family()
    for bad in (
        None,
        people.drop(columns=[name]),
        pd.concat([people, people[[name]]], axis=1),
        people.rename(columns={"nativity": 17}),
    ):
        with pytest.raises(InvalidHousehold, match="INVALID_HOUSEHOLD"):
            household_links(bad)


@pytest.mark.parametrize("column", ["relationship", "marital_status"])
@pytest.mark.parametrize(
    "value",
    [
        "absent",
        "",
        False,
        1,
        None,
        pd.NA,
        np.nan,
        np.array(["married"]),
        ["child"],
    ],
)
def test_validate_each_vocabulary_cell(column, value):
    people = _family().astype({column: object})
    people.at[0, column] = value
    with pytest.raises(InvalidHousehold):
        household_links(people)


@pytest.mark.parametrize("column", ["household", "person_number"])
@pytest.mark.parametrize(
    "value",
    [
        True,
        np.bool_(False),
        0.5,
        2.0,
        None,
        pd.NA,
        np.nan,
        np.array([2]),
        np.array(8),
        [],
        "three",
        np.timedelta64(1, "D"),
        2**64,
        -(2**63) - 1,
    ],
)
def test_keys_need_consistent_exact_scalars(column, value):
    people = _family().astype({column: object})
    people.at[0, column] = value
    with pytest.raises(InvalidHousehold):
        household_links(people)


@pytest.mark.parametrize("column", ["household", "person_number"])
def test_blank_text_keys_and_duplicate_pairs(column):
    people = _family().astype({column: str})
    people.at[0, column] = "  "
    with pytest.raises(InvalidHousehold):
        household_links(people)
    duplicate = pd.concat([_family(), _family().iloc[[3]]])
    with pytest.raises(InvalidHousehold, match="duplicate"):
        household_links(duplicate)


def test_a_key_column_needs_one_integer_range():
    people = _family()
    people["person_number"] = pd.Series(
        [-1, 0, 1, 2, 3, 4, np.uint64(2**63)], dtype=object
    )
    with pytest.raises(InvalidHousehold, match="64-bit"):
        household_links(people)


@pytest.mark.parametrize(
    "roles",
    [
        ["child"],
        [_HEAD, _HEAD],
        [_HEAD, _RESIDENTS[0]],
        ["child", _RESIDENTS[1]],
    ],
)
def test_require_one_reference_and_separate_quarters(roles):
    with pytest.raises(InvalidHousehold):
        household_links(
            _persons([(1, i, role, "married") for i, role in enumerate(roles)])
        )


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "invalid",
        True,
        np.ones((7, 1)),
        np.ma.array(np.arange(7)),
        [0] * 6,
        [0] * 8,
        [1] * 6 + [True],
        [np.bool_(False)] * 7,
        [1.0] * 7,
        [np.inf] * 7,
        [1] * 6 + [np.timedelta64(1, "ns")],
        [1] * 6 + [[1]],
        [1] * 6 + [np.array([1])],
        [np.array(1)] * 7,
        [{}] * 7,
        [b"one"] * 7,
    ],
)
def test_refuse_incomparable_or_misaligned_labels(bad):
    with pytest.raises(InvalidUnit, match="INVALID_UNIT"):
        restrict_links(household_links(_family()), bad)


def test_require_unambiguous_link_columns_and_valid_positions():
    links = household_links(_family())
    for invalid in (
        None,
        links.drop(columns=["parent_link"]),
        pd.concat([links, links[["stratum"]]], axis=1),
        links.assign(stratum="illegal"),
        links.assign(partner_link=pd.NA),
        links.assign(spouse_row=1.5),
        links.assign(parent_row=np.zeros(7, dtype="int64")),
        links.assign(parent_row=pd.array([None] * 7, dtype="Int32")),
        links.assign(second_parent_row=pd.array([-1] * 7, dtype="Int64")),
        links.assign(parent_row=pd.array([7] * 7, dtype="Int64")),
    ):
        with pytest.raises(InvalidLinks, match="INVALID_LINKS"):
            restrict_links(invalid, [None] * 7)


def test_required_rule_source_and_no_defaults():
    for function in (AttainedAgeRule, attained_ages):
        assert all(
            p.default is Parameter.empty
            for p in signature(function).parameters.values()
        )
    for source in (None, "record", {"status": "invented"}):
        with pytest.raises(
            InvalidAttainedAgeRule, match="INVALID_ATTAINED_AGE_RULE"
        ):
            replace(_RULE, source=source)
    for rule in (None, {}, _SOURCE):
        with pytest.raises(InvalidAttainedAgeRule):
            attained_ages([1], rule, year=1, seed=0)
    for refusal in (
        InvalidHousehold,
        InvalidUnit,
        InvalidLinks,
        InvalidAttainedAgeRule,
        InvalidAttainedAges,
    ):
        assert issubclass(refusal, OpenPopulationError)
        assert refusal.code != OpenPopulationError.code


@pytest.mark.parametrize("status", list(ConventionStatus))
def test_rule_preserves_each_source_status_and_is_frozen(status):
    source = ConventionSource("toy", status)
    rule = AttainedAgeRule(
        np.int32(2), np.uint64(28), np.float32(0.25), np.int32(0), source
    )
    assert (
        rule.month,
        rule.day,
        rule.younger_share,
        rule.older_share,
        rule.source,
    ) == (2, 28, 0.25, 0, source)
    assert type(rule.month) is type(rule.day) is int
    assert type(rule.younger_share) is type(rule.older_share) is float
    assert attained_ages((5,), rule, year=1, seed=1)[0] in (4, 5)
    with pytest.raises(FrozenInstanceError):
        rule.month = 3


@pytest.mark.parametrize(
    "month,day",
    [
        (2, 29),
        (4, 31),
        (2, 30),
        (6, 0),
        (0, 1),
        (13, 1),
        (1, 32),
        (-1, 2),
        (True, 1),
        (1, np.bool_(True)),
        (1, 1.0),
        ("2", 3),
        (1, pd.NA),
        (1, None),
        (np.timedelta64(1, "D"), 1),
        (1, np.array(1)),
        (2**90, 1),
    ],
)
def test_require_a_date_in_every_year(month, day):
    with pytest.raises(InvalidAttainedAgeRule):
        replace(_RULE, month=month, day=day)


@pytest.mark.parametrize("name", ["younger_share", "older_share"])
@pytest.mark.parametrize(
    "bad",
    [
        -_TINY,
        np.nextafter(1.0, 2.0),
        np.finfo(float).max,
        np.nan,
        np.inf,
        -np.inf,
        True,
        np.bool_(False),
        "0",
        None,
        pd.NA,
        np.timedelta64(1, "D"),
        np.array(0),
        [0],
        1j,
        2**2048,
    ],
)
def test_shares_need_finite_numbers_in_range(name, bad):
    base = replace(_RULE, younger_share=0, older_share=0)
    with pytest.raises(InvalidAttainedAgeRule):
        replace(base, **{name: bad})


@pytest.mark.skipif(
    np.dtype(np.longdouble).itemsize == 8,
    reason="this platform's long double is binary64",
)
@pytest.mark.parametrize("name", ["younger_share", "older_share"])
def test_shares_refuse_floats_wider_than_binary64(name):
    with pytest.raises(InvalidAttainedAgeRule):
        replace(_RULE, **{name: np.longdouble(0.25)})


@pytest.mark.parametrize(
    "younger,older",
    [(0.75, 0.5), (_TINY, 1), (1, _TINY), (0.5, np.nextafter(0.5, 1.0))],
)
def test_shares_may_not_overlap_even_if_addition_rounds_to_one(younger, older):
    with pytest.raises(InvalidAttainedAgeRule):
        replace(_RULE, younger_share=younger, older_share=older)


@pytest.mark.parametrize(
    "ages",
    [
        None,
        0,
        "3",
        np.array(2),
        np.zeros((1, 1)),
        np.ma.array([1]),
        [True],
        [np.bool_(False), 1],
        [-1],
        [np.nan],
        [np.inf],
        ["2"],
        [1.0],
        [None],
        [pd.NA],
        [np.timedelta64(1, "D")],
        [np.array(1)],
        [np.array([1])],
        [1, []],
        np.array([2**63], dtype=np.uint64),
        [2**64],
        pd.Series([1, pd.NA], dtype="Int64"),
    ],
)
def test_interview_ages_need_nonnegative_signed_integer_values(ages):
    with pytest.raises(InvalidAttainedAges, match="INVALID_ATTAINED_AGES"):
        attained_ages(ages, _RULE, year=51, seed=1)


@pytest.mark.parametrize("field", ["year", "seed"])
@pytest.mark.parametrize(
    "bad",
    [
        True,
        np.bool_(True),
        -1,
        0.0,
        None,
        "1",
        np.nan,
        pd.NA,
        np.timedelta64(1, "ns"),
        np.array(0),
    ],
)
def test_require_nonnegative_integer_stream_inputs(field, bad):
    opts = {"year": 1, "seed": 2, field: bad}
    with pytest.raises(InvalidAttainedAges):
        attained_ages([1], _RULE, **opts)


def test_largest_interview_age_overflows_only_on_an_upward_move():
    ages = pd.Series([_MAX], dtype="UInt64")
    with pytest.raises(InvalidAttainedAges, match="exceeds"):
        attained_ages(
            ages,
            replace(_RULE, younger_share=0, older_share=1),
            year=3,
            seed=1,
        )
    for shift in (0, -1):
        rule = replace(_RULE, younger_share=-shift, older_share=0)
        assert (
            int(attained_ages(ages, rule, year=3, seed=1)[0]) == _MAX + shift
        )


@pytest.mark.parametrize(
    "younger,older,change", [(0, 0, 0), (0, 1, 1), (1, 0, -1)]
)
def test_corner_shares_and_unborn_age(younger, older, change):
    rule = AttainedAgeRule(12, 31, younger, older, _SOURCE)
    ages = [0, 1, np.int64(_BIG), np.uint64(_BIG + 1)]
    actual = attained_ages(ages, rule, year=1, seed=7)
    assert actual.dtype == np.int64
    assert actual.tolist() == [int(age) + change for age in ages]


def test_threshold_ties_and_largest_possible_draw(monkeypatch):
    high = np.nextafter(1.0, 0.0)
    draws = np.array(
        [
            0.0,
            _TINY,
            np.nextafter(0.25, 0.0),
            0.25,
            np.nextafter(0.875, 0.0),
            0.875,
            high,
        ]
    )
    calls = []

    class Fixed:
        def random(self, n):
            assert n == len(draws)
            calls.append(n)
            return draws.copy()

    monkeypatch.setattr(np.random, "default_rng", lambda entropy: Fixed())

    def shifts(younger, older):
        rule = replace(_RULE, younger_share=younger, older_share=older)
        return attained_ages([0] * len(draws), rule, year=2, seed=3).tolist()

    assert shifts(0.25, 0.125) == [-1, -1, -1, 0, 0, 1, 1]
    assert shifts(0.25, 0.75) == [-1, -1, -1, 1, 1, 1, 1]
    assert shifts(_TINY, _TINY) == [-1, 0, 0, 0, 0, 0, 0]
    assert shifts(0, 1) == [1] * len(draws)
    assert shifts(1, 0) == [-1] * len(draws)
    assert shifts(0, 0) == [0] * len(draws)
    assert calls == [len(draws)] * 6
    ages = [_MAX, 0, 0, 0, _MAX, 0, 0]
    assert attained_ages(ages, _RULE, year=2, seed=3).tolist() == [
        _MAX - 1,
        -1,
        -1,
        0,
        _MAX,
        1,
        1,
    ]


@settings(max_examples=60, deadline=None, derandomize=True)
@example(seed=0, step=-1)
@given(seed=st.integers(0, 2**32 - 1), step=st.integers(-1, 1))
def test_upper_share_is_compared_exactly_at_its_threshold(seed, step):
    """One less the share can round onto a draw that falls just short."""
    draw = np.random.default_rng(
        [seed, ATTAINED_AGE_STREAM_TAG, 2011]
    ).random()
    older = 1 - draw
    if step:
        older = np.nextafter(older, max(step, 0))
    rule = replace(_RULE, younger_share=0, older_share=older)
    reaches = Fraction(draw) + Fraction(older) >= 1
    assert attained_ages([40], rule, year=2011, seed=seed)[0] == 40 + reaches


@settings(max_examples=8, deadline=None, derandomize=True)
@example(ages=[3, 5])
@given(
    ages=st.lists(st.integers(0, _MAX), min_size=2, max_size=8, unique=True)
)
def test_zero_shares_preserve_series_row_order(ages):
    series = pd.Series(ages, index=list(reversed(range(len(ages)))))
    result = attained_ages(series, _ZERO_SHARES, year=1, seed=1)
    assert result.tolist() == ages


@settings(max_examples=45, deadline=None, derandomize=True)
@given(
    ages=st.lists(st.integers(0, _MAX - 1), min_size=1, max_size=60),
    younger=st.integers(0, 8),
    older=st.integers(0, 8),
    seed=st.integers(0, 2**64 - 1),
    year=st.integers(0, 2**64 - 1),
)
def test_exact_tagged_draws_bounds_determinism_and_prefix(
    ages, younger, older, seed, year
):
    assert ATTAINED_AGE_STREAM_TAG not in {
        LIVE_FERTILITY_STREAM_TAG,
        NEWBORN_SEX_STREAM_TAG,
    }
    rule = replace(_RULE, younger_share=younger / 16, older_share=older / 16)
    draws = np.random.default_rng(
        [seed, ATTAINED_AGE_STREAM_TAG, year]
    ).random(len(ages))
    expected = [
        (
            age - 1
            if draw < younger / 16
            else age + 1 if draw >= 1 - older / 16 else age
        )
        for age, draw in zip(ages, draws, strict=True)
    ]
    result = attained_ages(
        ages, rule, year=np.uint64(year), seed=np.uint64(seed)
    )
    assert result.tolist() == expected
    assert result.dtype == np.int64
    assert (np.abs(result - np.array(ages, dtype=np.int64)) <= 1).all()
    again = attained_ages(ages, rule, year=year, seed=seed)
    assert result.tobytes() == again.tobytes()
    n = len(ages) // 2
    prefix = attained_ages(ages[:n], rule, year=year, seed=seed)
    np.testing.assert_array_equal(prefix, result[:n])


@settings(max_examples=8, deadline=None, derandomize=True)
@given(seed=st.integers(0, 2**32 - 1), year=st.integers(1, 9999))
def test_changing_seed_or_year_changes_draws(seed, year):
    ages = np.zeros(256, dtype=np.int16)
    base = attained_ages(ages, _RULE, year=year, seed=seed)
    assert not np.array_equal(
        base, attained_ages(ages, _RULE, year=year + 1, seed=seed)
    )
    assert not np.array_equal(
        base, attained_ages(ages, _RULE, year=year, seed=seed + 1)
    )


@settings(max_examples=8, deadline=None, derandomize=True)
@given(younger=st.integers(1, 7), older=st.integers(1, 7))
def test_realized_shares_on_large_invented_files(younger, older):
    rule = replace(_RULE, younger_share=younger / 16, older_share=older / 16)
    ages = np.zeros(100_000, dtype=np.int64)
    result = attained_ages(ages, rule, year=1801, seed=147)
    assert abs((result == -1).mean() - rule.younger_share) < 0.006
    assert abs((result == 1).mean() - rule.older_share) < 0.006
