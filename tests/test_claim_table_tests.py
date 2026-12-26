"""What Social Security's table 6.B5.1 says about the pile of claims."""

from dataclasses import replace
from fractions import Fraction

import pytest

from populace_dynamics import claim_table_tests as t
from populace_dynamics.claim_months import ClaimMonthError
from populace_dynamics.claiming import (
    claim_age_distribution,
    load_claim_age_reference,
)

SEXES = ("male", "female")


@pytest.fixture(scope="module")
def found():
    return t.table_tests(t.load_2026_table())


def rounded(found, name, digits, scale=1):
    values = [getattr(found.by_sex[sex], name) for sex in SEXES]
    assert all(type(value) is Fraction for value in values)
    return [round(float(value * scale), digits) for value in values]


def test_pile_kept(found):
    # Awards cancel: 14.1/17.2 over 13.8/15.9 for women is 0.94451. The
    # build's brief printed 0.944, a rounding slip.
    women = found.by_sex["female"].pile_kept_2021
    assert women == Fraction(141, 172) / Fraction(138, 159)
    assert rounded(found, "pile_kept_2021", 3) == [0.936, 0.945]
    assert rounded(found, "pile_kept_2003", 3) == [0.784, 0.741]
    assert rounded(found, "pile_kept_2003_by_months", 3) == [0.852, 0.831]


def test_place(found):
    assert rounded(found, "place_at_zero", 2) == [-0.14, -0.16]
    assert all(found.by_sex[sex].place_holds for sex in SEXES)


def test_false_age(found):
    assert rounded(found, "false_age_rise", 2) == [0.42, 0.83]
    assert all(found.by_sex[sex].false_age_holds for sex in SEXES)


def test_the_piles_differ_across_the_two_rises(found):
    # This one fails in the table, and the module has to say so.
    assert rounded(found, "gap_across_rises", 2) == [0.15, 0.2]
    assert not any(found.by_sex[sex].across_rises_holds for sex in SEXES)


def test_later_years_are_not_2022_again():
    # claim_age_distribution gives 2022 for them; .row() doesn't.
    table = t.load_2026_table()
    snapped = claim_age_distribution("male", 2023, reference=table)
    assert snapped.entitlement_year == 2022
    assert t.count(table, "male", 2023, "age63") == Fraction(11434500, 10**5)
    assert t.count(table, "male", 2022, "age63") == Fraction(11065600, 10**5)


def test_what_one_caller_changes_reaches_no_other():
    # 6.3 percent of 1,815 thousand men claimed at 63 in 2023.
    right = Fraction(114345, 1000)
    first = t.load_2026_table()
    first.row("male", 2023)["raw"]["age63"] = 0.0
    first.row("male", 2023)["number_thousands"] = 1
    assert t.count(first, "male", 2023, "age63") == 0
    assert t.count(t.load_2026_table(), "male", 2023, "age63") == right


def test_changes_to_the_shared_copies_reach_no_result(found, monkeypatch):
    # load_claim_age_reference gives everybody the same rows of a file.
    shared = load_claim_age_reference(t.TABLE_2026_PATH)
    raw = shared.row("male", 2023)["raw"]
    monkeypatch.setitem(raw, "age63", 0.0)
    count = t.count(t.load_2026_table(), "male", 2023, "age63")
    assert count == Fraction(114345, 1000)
    old = load_claim_age_reference().row("male", 2010)["raw"]
    monkeypatch.setitem(old, "age62", 0.0)
    assert t.table_tests(t.load_2026_table()) == found


def test_revisions(found):
    for sex in SEXES:
        revisions = found.by_sex[sex].revisions
        assert list(revisions) == list(range(1998, 2023))
    men, women = (found.by_sex[sex].revisions for sex in SEXES)
    # Men, 2022: claims at 67 to 69 rise from 7.0 to 8.4 percent of awards,
    # which rise from 1,580 to 1,729 thousand: from 110.6 to 145.236.
    assert men[2022].share_points == Fraction(14, 10)
    assert men[2022].thousands == Fraction(34636, 1000)
    # Women, 2020: only the number of awards changed, by one thousand.
    assert women[2020].share_points == 0
    assert women[2020].thousands == Fraction(257, 1000)


def changed(table, sex, year, **raw):
    data = {s: dict(rows) for s, rows in table._data.items()}
    row = data[sex][str(year)]
    data[sex][str(year)] = row | {"raw": row["raw"] | raw}
    return replace(table, _data=data)


def test_failing_tables_are_reported():
    table = t.load_2026_table()
    line = {year: 5.0 for year in range(2021, 2026)}
    for year, value in line.items():
        table = changed(table, "male", year, age66_before_fra=value)
    table = changed(table, "male", 2023, age63=9.0)
    result = t.table_tests(table).by_sex
    assert result["male"].place_at_zero == 5
    assert not result["male"].place_holds
    assert not result["male"].false_age_holds
    assert result["female"].place_holds


def _with_rows(rows):
    """The table with some of the men's numbers replaced, by year."""
    table = t.load_2026_table()
    for year, raw in rows.items():
        table = changed(table, "male", year, **raw)
    return t.table_tests(table).by_sex["male"]


@pytest.mark.parametrize(
    ("height", "holds"), [(0.4, True), (0.5, False), (0.6, False)]
)
def test_limit_of_the_place_test(height, holds):
    years = range(2021, 2026)
    men = _with_rows({y: {"age66_before_fra": height} for y in years})
    assert men.place_at_zero == Fraction(str(height))
    assert men.place_holds is holds


@pytest.mark.parametrize(("later", "holds"), [(6.8, True), (6.9, False)])
def test_limit_of_the_false_age_test(later, holds):
    # 22.060 percent waited from 2021. In 2023, 6.8 and 6.9 percent of
    # 1,815 thousand at 63, over these plus 394.212, are 23.843 and 24.109.
    men = _with_rows({2023: {"age63": later}})
    assert men.false_age_rise == pytest.approx(
        1.783 if holds else 2.050, abs=0.01
    )
    assert men.false_age_holds is holds


@pytest.mark.parametrize(("pile", "holds"), [(12.3, True), (12.2, False)])
def test_limit_across_the_rises(pile, holds):
    # 0.8383 and 0.8315 of the pile kept in 2003, against 0.9358 in 2021.
    men = _with_rows({2003: {"age65_at_fra": pile}})
    assert men.across_rises_holds is holds


def test_a_gap_of_exactly_a_tenth_passes():
    # Conversions stay at 10 percent. The pile falls from 10 to 8 in 2003
    # and from 10 to 9 in 2021, so 0.8 and 0.9 of it are kept.
    same = {"disability_conversion": 10.0}
    men = _with_rows(
        {
            2002: same | {"age65_at_fra": 10.0},
            2003: same | {"age65_at_fra": 8.0},
            2020: same | {"age66_at_fra": 10.0},
            2021: same | {"age66_at_fra": 9.0},
        }
    )
    assert men.pile_kept_2003 == Fraction(8, 10)
    assert men.pile_kept_2021 == Fraction(9, 10)
    assert men.gap_across_rises == Fraction(1, 10)
    assert men.across_rises_holds


def test_a_rise_of_exactly_two_points_at_the_false_age_fails():
    # As many wait from 2021 as claim at 62, and 13 for every 12 from 2022.
    table = t.load_2026_table()
    awards = {
        year: table.row("male", year)["number_thousands"]
        for year in (2021, 2022, 2023)
    }
    men = _with_rows(
        {
            2021: {"age62": awards[2022] / 1000},
            2022: {
                "age63": awards[2021] / 1000,
                "age62": awards[2023] * 12 / 1000,
            },
            2023: {"age63": awards[2022] * 13 / 1000},
        }
    )
    assert men.false_age_rise == 2
    assert not men.false_age_holds


def test_a_gap_counts_in_both_directions():
    # With 16 percent more of the pile is kept in 2003 than in 2021.
    men = _with_rows({2003: {"age65_at_fra": 16.0}})
    assert men.pile_kept_2003 > men.pile_kept_2021
    assert float(men.gap_across_rises) == pytest.approx(0.154766, abs=1e-6)
    assert not men.across_rises_holds


def test_a_fall_counts_as_a_revision():
    men = _with_rows({2010: {"age62": 2.6}}).revisions[2010]
    assert men.share_points == 40
    assert men.thousands == Fraction(1384 * 40, 100)


def test_missing_years():
    with pytest.raises(ClaimMonthError) as caught:
        t.table_tests(load_claim_age_reference())
    assert caught.value.code == "YEAR_MISSING"


def without(table, sex, year):
    data = {s: dict(rows) for s, rows in table._data.items()}
    del data[sex][str(year)]
    return replace(table, _data=data)


@pytest.mark.parametrize(
    ("sex", "year"), [("female", 2025), ("male", 2023), ("female", 2010)]
)
def test_each_sex_needs_its_own_years(sex, year):
    table = without(t.load_2026_table(), sex, year)
    for call in (
        lambda: t.table_tests(table),
        lambda: t.count(table, sex, year, "age63"),
    ):
        with pytest.raises(ClaimMonthError, match=f"{sex}.*{year}") as caught:
            call()
        assert caught.value.code == "YEAR_MISSING"


def test_a_year_missing_for_men_is_still_there_for_women():
    table = without(t.load_2026_table(), "male", 2023)
    assert t.count(table, "female", 2023, "age63") == Fraction(14751, 125)


def test_revisions_go_by_the_years_of_each_sex():
    old = without(load_claim_age_reference(), "male", 2010)
    found = t._revisions(old, t.load_2026_table(), "female")
    assert list(found) == list(range(1998, 2023))
    found = t._revisions(old, t.load_2026_table(), "male")
    assert 2010 not in found and len(found) == 24


def test_missing_numbers():
    table = changed(t.load_2026_table(), "male", 2021, age66_at_fra=None)
    with pytest.raises(ClaimMonthError) as caught:
        t.table_tests(table)
    assert caught.value.code == "BAD_SHARE"


def test_another_file_is_refused(tmp_path, monkeypatch):
    copy = tmp_path / "table.json"
    copy.write_bytes(t.TABLE_2026_PATH.read_bytes() + b"\n")
    monkeypatch.setattr(t, "TABLE_2026_PATH", copy)
    with pytest.raises(ValueError, match="SHA-256"):
        t.load_2026_table()
