"""Tests of the yearly series. All values are invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from populace_dynamics.history_attachment.series import (
    check_wage_base,
    load_series,
)


def page(values, **changes):
    fields = {
        "name": "Invented series",
        "unit": "dollars",
        "source": "made up for a test",
        "retrieved": "2000-01-01",
        "values": values,
    }
    return json.dumps(fields | changes)


def load(tmp_path, text, first=1990, last=1992):
    data = text if isinstance(text, bytes) else text.encode()
    path = tmp_path / "series.json"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    return load_series(path, digest, first, last)


GOOD = {"1990": 100, "1991": 110.5, "1992": 121}


def test_a_good_page(tmp_path):
    series = load(tmp_path, page(GOOD))
    assert [series[y] for y in (1990, 1991, 1992)] == [100, 110.5, 121]
    data = (tmp_path / "series.json").read_bytes()
    assert series.sha256 == hashlib.sha256(data).hexdigest()


def test_order_of_years_in_the_page_is_free(tmp_path):
    turned = dict(reversed(GOOD.items()))
    assert load(tmp_path, page(turned))[1990] == 100


@pytest.mark.parametrize("year", [1989, 1993, "1990", None])
def test_a_year_outside_is_an_error(tmp_path, year):
    series = load(tmp_path, page(GOOD))
    with pytest.raises(KeyError, match="no value"):
        series[year]


def test_other_bytes_are_refused_before_parsing(tmp_path):
    path = tmp_path / "series.json"
    path.write_bytes(b"{ not json")
    with pytest.raises(ValueError, match="SHA-256"):
        load_series(path, hashlib.sha256(b"").hexdigest(), 1990, 1992)


def test_the_file_is_read_once(tmp_path, monkeypatch):
    read, reads = Path.read_bytes, []

    def counted(path):
        reads.append(path)
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", counted)
    assert load(tmp_path, page(GOOD))[1991] == 110.5
    assert len(reads) == 1


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"1990": 1, "1991": 1},
        GOOD | {"1993": 1},
        GOOD | {"1989": 1},
        {"1990": 1, "1991": 1, " 1992": 1},
        {"1990": 1, "1991": 1, "1992.0": 1},
        GOOD | {"1991": 0},
        GOOD | {"1991": -5},
        GOOD | {"1991": "110"},
        GOOD | {"1991": None},
        GOOD | {"1991": True},
        GOOD | {"1991": [110]},
        GOOD | {"1991": float("nan")},
        GOOD | {"1991": float("inf")},
        GOOD | {"1991": 10**400},
        [100, 110, 121],
    ],
)
def test_bad_values_are_refused(tmp_path, values):
    with pytest.raises(ValueError):
        load(tmp_path, page(values))


@pytest.mark.parametrize(
    "text",
    [
        "[]",
        "{ not json",
        b"\xff\xfe\xfd",
        page(GOOD, note="extra"),
        json.dumps({"name": "n", "unit": "u", "values": GOOD}),
        # A repeated year, a repeated field, and a number past a double.
        page(GOOD).replace('"1990": 100', '"1990": 100, "1990": 100'),
        page(GOOD).replace('"unit"', '"name": "again", "unit"'),
        page(GOOD).replace("110.5", "1e999"),
        page(GOOD, unit=float("nan")),
    ],
)
def test_bad_pages_are_refused(tmp_path, text):
    with pytest.raises(ValueError):
        load(tmp_path, text)


def test_years_in_the_wrong_order_are_refused(tmp_path):
    with pytest.raises(ValueError, match="first year"):
        load(tmp_path, page({}), 1992, 1990)


def wage_base(tmp_path, first=1940, last=2010):
    values = {str(y): 1000 + y for y in range(first, last + 1)}
    return load(tmp_path, page(values), first, last)


def test_equal_wage_bases_pass(tmp_path):
    asked = []

    def other(year):
        asked.append(year)
        return 1000 + year

    check_wage_base(wage_base(tmp_path), other)
    assert sorted(asked) == list(range(1951, 2007))


@pytest.mark.parametrize("wrong", [1951, 1980, 2006])
def test_one_different_year_is_refused(tmp_path, wrong):
    series = wage_base(tmp_path)
    with pytest.raises(ValueError, match=str(wrong)):
        check_wage_base(series, lambda y: 1000 + y + (y == wrong) * 1e-9)


@pytest.mark.parametrize("outside", [1950, 2007])
def test_years_outside_1951_to_2006_are_not_compared(tmp_path, outside):
    series = wage_base(tmp_path)
    check_wage_base(series, lambda y: 1000 + y + (y == outside))


def test_a_wage_base_that_lacks_a_year_is_refused(tmp_path):
    with pytest.raises(KeyError, match="no value"):
        check_wage_base(wage_base(tmp_path, 1952), lambda y: 1000 + y)
