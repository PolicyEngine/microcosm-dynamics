"""Tests of the second way to the earnings numbers.  All numbers invented."""

from __future__ import annotations

import dataclasses
from fractions import Fraction
from functools import lru_cache

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.di_entitlement import (
    DI_STATE_COLUMNS,
    apply_di_aware_mortality,
)
from populace_dynamics.engine.di_entitlement_rates import (
    load_di_entitlement_rates,
)
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.mortality_ses import earnings_check as check
from populace_dynamics.mortality_ses import earnings_check_cases as cases

HEADER = ",".join(check.COPY_COLUMNS)
FEW_YEARS = (2010, 2014, 2022, 2100)


def _print(
    *bands: str,
    last_year: int = 2022,
    birth: int = 1931,
    per: str = "",
    kind: str = "",
) -> str:
    """A print for both sexes from ``year last lower upper: s/p s/p``.

    A slash parts size and ratio, a dash is a blank.  With ``per`` and
    ``kind``, the second number is a rate or a chance in place of a ratio.
    """
    rows = []
    for band in bands:
        place, cells = band.split(":")
        year, last, lower, upper, *sexes = place.split()
        for sex in sexes or check.SEXES:
            for group, cell in enumerate(cells.split(), start=1):
                share, ratio = cell.replace("-", "").split("/")
                numbers = f",{ratio}" if kind else f"{ratio},"
                rows.append(
                    f"{year},{last},{sex},{lower},{upper.strip('+')},"
                    f"{group},{share},{numbers},1"
                )
    top = [f"T,{last_year}", f"B,{birth}", f"U,{per}", f"K,{kind}"]
    return "\n".join([*top, HEADER, *rows])


@lru_cache
def _target(text: str) -> dict[str, check.RunTarget]:
    return check.build_target(check.read_copy(text))


def _ratios(text: str, year: int, age: int, sex="female", run="main"):
    target = _target(text)[run]
    return target.ratio[year - 2010, check.SEXES.index(sex), age]


# -- The printed copy -------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("T,2022\n", ""),
        ("B,1931", "B,"),
        ("T,2022", "T,\uff12\uff10\uff12\uff12"),
        ("U,\n", ""),
        ("K,\n", ""),
        ("year,year_last", "year,last"),
        (",65,", ",64,"),
        ("0.5,1.2,,", "0.5,1.2,0.01,"),
        ("0.5,1.2,", '0.5,"1,200",'),
        ("0.5,1.2,", "0.5,1.2*,"),
        ("0.5,1.2,", "0.5,n/a,"),
        ("0.5,1.2,", "0.5,-1.2,"),
        ("2022,2022,male", "2022,2023,male"),
        ("2022,2022,male", "2022,2022,men"),
        (",2,.5,", ",3,.5,"),
        ("62,64,2,", "62,64,1,"),
        # The lines at the top have one order.
        ("T,2022\nB,1931", "B,1931\nT,2022"),
        ("U,\nK,", "K,\nU,"),
        # A cell holds what is printed, and no space.
        ("female,62", "female, 62"),
        ("0.5,1.2,,", "0.5,1.2, ,"),
    ],
)
def test_a_copy_that_contradicts_itself_is_refused(before, after):
    text = _print("2022 2022 62 64: .5/1.2 .5/.8", "2022 2022 65 +: .5/1 .5/1")
    text = text.replace(",.5,1.2,", ",0.5,1.2,")
    assert before in text
    check.read_copy(text)
    with pytest.raises(ValueError):
        check.read_copy(text.replace(before, after))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("U,1000", "U,"),
        ("K,rate", "K,"),
        ("U,1000\nK,rate", "U,\nK,"),
        ("U,1000", "U,10"),
        ("U,1000", "U,01000"),
        ("U,1000", "U,1000.0"),
        ("U,1000", "U,1000,5"),
        ("K,rate", "K,rates"),
    ],
)
def test_rates_need_the_lines_u_and_k(before, after):
    text = _print("2022 2022 62 +: .5/30 .5/20", per="1000", kind="rate")
    assert before in text
    check.read_copy(text)
    with pytest.raises(ValueError):
        check.read_copy(text.replace(before, after))


@pytest.mark.parametrize("sign", ["", "-", "*"])
def test_the_lines_u_and_k_are_empty_if_no_rate_is_printed(sign):
    text = _print("2010 2010 62 +: .5/1.40 .3/1.00 .2/.60")
    text = text.replace(",1.40,,", f",1.40,{sign},")
    check.read_copy(text)
    filled = text.replace("U,\nK,\n", "U,1000\nK,rate\n")
    with pytest.raises(ValueError, match="no rate"):
        check.read_copy(filled)
    # One printed rate is enough, even a zero.
    check.read_copy(filled.replace(",1.00,,", ",1.00,0.0,"))


@pytest.mark.parametrize("column", ["share", "ratio", "rate"])
def test_a_printed_number_is_digits_with_at_most_one_point(column):
    def read(number):
        cells = {"share": ".5", "ratio": "1.2", "rate": "30"}
        cells[column] = number
        text = _print("2022 2022 62 +: .5/1.2 .5/.8")
        text = text.replace("U,\nK,\n", "U,1000\nK,rate\n")
        text = text.replace(",.5,.8,,", ",.5,.8,20,")
        changed = text.replace(",.5,1.2,,", f",{','.join(cells.values())},")
        assert changed != text
        return check.read_copy(changed)

    for number in ("1", "1.30", ".95", "0", "0.00", "7."):
        assert getattr(read(number).lines[0], column) == number
    for number in (
        *("1e1", "1_0", "+1.3", "-1.3", "1.2.3", ".", "1 0", "0x1", "1/2"),
        *("1.3*", "inf", "nan", "\u0661", "\uff11", "\u00b2"),
        *(" 1.3", "1.3 ", " ", "- -"),
    ):
        with pytest.raises(ValueError, match="not a printed number"):
            read(number)


def test_no_printed_band_goes_past_120():
    for first in ((), ("2010 2010 62 69: .5/1.2 .5/.8",)):
        lower = 70 if first else 62
        for last in (lower, 120):
            band = f"2010 2010 {lower} {last}: .5/1.2 .5/.8"
            check.read_copy(_print(*first, band))
        for last in (lower - 1, 121, 125):
            band = f"2010 2010 {lower} {last}: .5/1.2 .5/.8"
            with pytest.raises(ValueError, match="no band"):
                check.read_copy(_print(*first, band))


def test_a_gap_between_bands_is_no_contradiction():
    text = _print("2022 2022 62 64: .5/1.2 .5/.8", "2022 2022 70 +: .5/1 .5/1")
    assert len(check.read_copy(text).lines) == 8


@pytest.mark.parametrize(
    "sign",
    [
        *("-", "\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2015"),
        *("\u2212", "--", "*", "**", "-*", "*\u2014"),
    ],
)
def test_a_dash_a_star_and_a_missing_row_are_blanks(sign):
    rows = (
        "2015 2015 62 69: .2/1.3 .4/1.1 .4/.9",
        "2015 2015 70 +: .3/ .3/1.2 .4/.7",
        "2022 2022 62 +: .2/1.4 .4/1.2 .4/.6",
    )
    empty = _print(*rows).replace(",70,,1,.3,,,1", ",70,,1,,,,1")
    signs = empty.replace(",70,,1,,,,1", f",70,,1,{sign},{sign},{sign},1")
    gone = empty.replace("2015,2015,female,70,,1,,,,1\n", "").replace(
        "2015,2015,male,70,,1,,,,1\n", ""
    )
    assert empty != signs and len(gone.splitlines()) == (
        len(empty.splitlines()) - 2
    )
    right = _target(empty)["main"]
    for text in (signs, gone):
        assert check.compare_copies(empty, text).passed
        assert check.compare_copies(text, empty).passed
        other = _target(text)["main"]
        np.testing.assert_array_equal(other.ratio, right.ratio)
        np.testing.assert_array_equal(other.size, right.size)


def test_numbers_stay_text():
    text = cases.right_text()
    copy = check.read_copy(text)
    assert check.write_copy(copy) == text
    assert copy == cases.right_copy()


def test_two_copies_agree_in_any_order_of_lines():
    text = cases.right_text()
    assert check.compare_copies(text, check.shuffled_copy(text)).passed


@pytest.mark.parametrize(
    ("before", "after", "column"),
    [
        (",1.60,", ",1.6,", "ratio"),
        ("T,2022", "T,2023", "last_year"),
        ("U,100000", "U,1000", "per_people"),
        ("K,rate", "K,chance", "rate_is"),
        (",0.161,", ",0.160,", "share"),
    ],
)
def test_two_copies_that_differ_name_the_cell(before, after, column):
    text = cases.right_text()
    assert before in text
    other = text.replace(before, after, 1)
    verdict = check.compare_copies(text, other)
    assert not verdict.passed
    assert verdict.cell["column"] == column


@pytest.mark.parametrize("column", ["share", "ratio", "rate"])
def test_a_lost_line_with_only_one_number_is_found(column):
    copy = cases.right_copy()
    *others, last = copy.lines
    assert getattr(last, column)
    blank = {"share": "", "ratio": "", "rate": ""}
    one = dataclasses.replace(
        last, **(blank | {column: getattr(last, column)})
    )
    text, without = (
        check.write_copy(dataclasses.replace(copy, lines=tuple(lines)))
        for lines in ([*others, one], others)
    )
    for first, second in ((text, without), (without, text)):
        verdict = check.compare_copies(first, second)
        assert (verdict.passed, verdict.failures) == (False, 1)


def test_a_group_without_any_number_isnt_lost_with_its_lines():
    text = _print("2022 2022 62 +: .5/1.2 .5/.8 -/-")
    fewer = _print("2022 2022 62 +: .5/1.2 .5/.8")
    verdict = check.compare_copies(text, fewer)
    assert (verdict.passed, verdict.failures) == (False, 1)
    assert verdict.cell["column"] == "groups"


def test_a_lost_line_is_found():
    text = cases.right_text()
    lines = text.splitlines()
    verdict = check.compare_copies(text, "\n".join(lines[:-1]))
    assert (verdict.passed, verdict.failures) == (False, 1)
    assert verdict.cell["column"] == "the whole line"


# -- The target -------------------------------------------------------------


@pytest.mark.parametrize(
    ("sizes", "run", "year", "number"),
    [
        ((0.2, 0.2, 0.2, 0.2, 0.2), "main", 2010, 0.2624),
        ((0.2, 0.2, 0.2, 0.2, 0.2), "main", 2100, 0.2624),
        ((0.2, 0.2, 0.2, 0.2, 0.2), "growing", 2100, 0.3767),
        ((0.3, 0.2, 0.2, 0.2, 0.1), "main", 2010, 0.2041),
        ((3, 2, 2, 2, 1), "main", 2010, 0.2041),
    ],
)
def test_the_examples_in_the_design(sizes, run, year, number):
    cells = " ".join(
        f"{size}/{ratio}"
        for size, ratio in zip(
            sizes, (1.30, 1.15, 1.0, 0.85, 0.7), strict=True
        )
    )
    text = _print(f"2010 2010 62 +: {cells}")
    assert np.log(_ratios(text, year, 80, run=run))[0] == pytest.approx(
        number, abs=5e-5
    )


@pytest.mark.parametrize(
    ("kind", "per", "numbers", "wanted"),
    [
        ("rate", "1000", "130 115 100 85 70", 0.2502),
        ("chance", "1000", "130 115 100 85 70", 0.2624),
        ("rate", "100", "13.0 11.5 10.0 8.5 7.0", 0.2502),
        ("chance", "1", ".130 .115 .100 .085 .070", 0.2624),
        ("rate", "100000", "13000 11500 10000 8500 7000", 0.2502),
    ],
)
def test_the_designs_examples_without_ratios(kind, per, numbers, wanted):
    cells = " ".join(f".2/{number}" for number in numbers.split())
    text = _print(f"2010 2010 62 +: {cells}", per=per, kind=kind)
    assert np.log(_ratios(text, 2010, 80))[0] == pytest.approx(
        wanted, abs=5e-5
    )


@pytest.mark.parametrize(
    ("kind", "per", "highest", "first_above"),
    [
        # A rate of 2 a year is a chance of 1.
        ("rate", "1", "2", "2.01"),
        ("rate", "1000", "2000", "2001"),
        ("chance", "1", "1", "1.01"),
        ("chance", "100", "100", "100.1"),
    ],
)
@pytest.mark.parametrize("ratio", ["", "1.5"])
def test_a_chance_above_one_stops_the_run(
    kind, per, highest, first_above, ratio
):
    def text(number):
        return _print(
            f"2022 2022 62 +: .5/{number} .5/.5", per=per, kind=kind
        ).replace(",.5,,", f",.5,{ratio},")

    assert check.check_chances(check.read_copy(text(highest))).passed
    check.build_target(check.read_copy(text(highest)))
    copy = check.read_copy(text(first_above))
    verdict = check.check_chances(copy)
    assert not verdict.passed
    assert (verdict.cell["group"], verdict.failures) == (1, 2)
    with pytest.raises(ValueError, match="chance above 1"):
        check.build_target(copy)
    check.build_target(copy, stop=False)


def test_a_chance_above_one_releases_no_table():
    text = cases.right_text()
    wrong = text.replace("U,100000", "U,1")

    def never(copy):
        raise AssertionError("no table may be made")

    for first, second in ((wrong, wrong), (wrong, text), (text, wrong)):
        verdicts = check.check_release(
            first, second, never, cases.right_model, (2022,)
        )
        assert verdicts[0].passed == (first == second)
        assert not verdicts[-1].passed
        assert verdicts[-1].rule == "no printed chance is above 1"


def test_shrinking_is_growing_the_other_way():
    text = _print("2022 2022 62 +: .5/1.6 .5/.8")
    half_way = {run: _ratios(text, 2061, 70, run=run) for run in check.GROWTH}
    for run, power in (("main", 1), ("growing", 1.25), ("shrinking", 0.75)):
        assert half_way[run][0] / half_way[run][1] == pytest.approx(2**power)
    for run in check.GROWTH:
        assert _ratios(text, 2022, 70, run=run)[0] == pytest.approx(4 / 3)


def test_rates_stand_in_as_chances_if_no_ratio_is_printed():
    text = _print("2022 2022 62 +: .5/50 .5/20", per="100", kind="rate")
    # 0.5 a year is a chance of 0.4, and 0.2 one of 2/11.
    first, second = _ratios(text, 2022, 70)
    assert first / second == pytest.approx(0.4 * 11 / 2)
    first, second = _ratios(text.replace("K,rate", "K,chance"), 2022, 70)
    assert first / second == pytest.approx(0.5 / 0.2)


def test_a_printed_ratio_of_zero_keeps_the_rates_out():
    text = _print("2022 2022 62 +: .5/30 .5/20", per="1000", kind="rate")
    assert _ratios(text, 2022, 70)[0] > 1
    for sex in check.SEXES:
        # A number stands under ``ratio``, so the rates don't come in.
        zero = text.replace(f"{sex},62,,1,.5,,", f"{sex},62,,1,.5,0.0,")
        assert zero != text
        with pytest.raises(ValueError, match="no year"):
            check.build_target(check.read_copy(zero))


def test_a_rate_doesnt_fill_a_blank_ratio():
    text = _print(
        "2022 2022 62 69: .5/1.2 .5/.8", "2022 2022 70 +: .5/- .5/.8"
    ).replace(",70,,1,.5,,,", ",70,,1,.5,,0.9,")
    text = text.replace("U,\nK,\n", "U,1\nK,rate\n")
    assert _ratios(text, 2022, 75)[0] == pytest.approx(1.2)


@pytest.mark.parametrize("blank", ["-", "0", "0.00"])
def test_a_blank_takes_the_next_younger_band_times_a_quotient(blank):
    text = _print(
        "2022 2022 62 69: .2/1.3 .4/1.1 .4/.9",
        f"2022 2022 70 74: .2/{blank} .3/2.2 .5/1.8",
        "2022 2022 75 +: .2/9 .4/1 .4/1",
    )
    filled = np.array([2.6, 2.2, 1.8])
    assert _ratios(text, 2022, 70) == pytest.approx(
        filled / (filled @ [0.2, 0.3, 0.5])
    )


def test_the_quotient_uses_this_bands_sizes():
    text = _print(
        "2022 2022 62 69: .2/1.3 .7/1 .1/.5",
        "2022 2022 70 +: .2/- .3/2 .5/.5",
    )
    # Both print groups 2 and 3: 0.6 + 0.25 here, 0.3 + 0.25 there.
    filled = np.array([1.3 * 0.85 / 0.55, 2, 0.5])
    assert _ratios(text, 2022, 90) == pytest.approx(
        filled / (filled @ [0.2, 0.3, 0.5])
    )


def test_the_quotient_is_one_if_all_that_both_print_has_size_zero():
    text = _print(
        "2010 2010 62 64: .5/1.40 .3/1.00 .2/-",
        "2010 2010 65 +: 0/1.20 .5/- .5/.80",
    )
    # At 65, only group 1 is printed in both bands, and nobody is in it.
    for age, wanted in (
        (62, (0.1653, -0.1711, -0.2401)),
        (70, (0.2877, 0.1054, -0.1178)),
    ):
        for sex in check.SEXES:
            assert np.log(_ratios(text, 2010, age, sex)) == pytest.approx(
                wanted, abs=5e-5
            )


@pytest.mark.parametrize(
    ("per", "bands", "place"),
    [
        # As chances, the print above stops the run.
        (
            "100",
            ("62 64: .5/1.40 .3/1.00 .2/-", "65 +: 0/1.20 .5/- .5/.80"),
            "the band from 65: group 2",
        ),
        # Each band prints one group, and not the same one.
        (
            "1",
            ("62 64: .5/.015 .5/-", "65 +: .5/- .5/.060"),
            "the band from 62: group 2",
        ),
    ],
)
@pytest.mark.parametrize("kind", ["rate", "chance"])
def test_rates_that_share_no_group_stop_the_run(kind, per, bands, place):
    bands = [f"2010 2010 {band}" for band in bands]
    copy = check.read_copy(_print(*bands, per=per, kind=kind))
    with pytest.raises(ValueError, match=f"female, 2010, {place}"):
        check.build_target(copy)
    # The same numbers as ratios go on.
    check.build_target(check.read_copy(_print(*bands)))
    # So do rates if only one more group stands in both bands.
    more = [band.replace("/-", "/.050") for band in bands[:1]]
    check.build_target(
        check.read_copy(_print(*more, *bands[1:], per=per, kind=kind))
    )


def test_a_band_whose_sizes_add_up_to_nothing_stops_the_run():
    rows = "2010 2010 62 64: .5/1.4 .5/1", "2010 2010 65 +: 0/1.2 0.00/.8"
    copy = check.read_copy(_print(*rows))
    for reader in (check.build_target, check.youngest_band_sizes):
        with pytest.raises(ValueError, match="add up to nothing"):
            reader(copy)
    # A printed 0 is a size, so the band before it doesn't lend its own.
    half = _print(rows[0], rows[1].replace("0.00/", ".3/"))
    assert _ratios(half, 2010, 70) == pytest.approx([1.5, 1])


def test_a_blank_skips_a_blank_and_falls_back_to_the_older_band():
    text = _print(
        "2022 2022 62 64: .5/- .5/1",
        "2022 2022 65 69: .5/- .5/1",
        "2022 2022 70 74: .5/1.5 .5/-",
        "2022 2022 75 +: .5/3 .5/2",
    )
    # 62-64 and 70-74 share no group, so the quotient is 1.
    first, second = _ratios(text, 2022, 62)
    assert first / second == pytest.approx(1.5)
    # Group 2 at 70-74 comes from 65-69, not from 75 on.
    first, second = _ratios(text, 2022, 72)
    assert first / second == pytest.approx(1.5)


def test_a_band_without_a_value_counts_as_not_printed():
    text = _print(
        "2010 2010 62 64: .1/- .9/0",
        "2010 2010 65 69: .5/1.1 .5/.9",
        "2010 2010 70 74: .2/- .8/-",
        "2010 2010 75 79: -/1.2 .6/.8",
        "2010 2010 80 +: .3/- .7/-",
        "2015 2015 62 74: .3/1.3 .7/.7",
        "2015 2015 75 +: .6/1.4 .4/.6",
        birth=1925,
    )
    target = _target(text)["main"]

    def at(year, age):
        first, second = _ratios(text, year, age)
        size = target.size[year - 2010, 0, age, 0]
        return round(first / second, 9), round(size, 9)

    # The first band with a value reaches down to 62.
    assert at(2010, 62) == at(2010, 69) == (round(1.1 / 0.9, 9), 0.5)
    # Ages in the gap and above take number and sizes from 2015.
    assert at(2010, 70) == at(2010, 74) == (round(1.3 / 0.7, 9), 0.3)
    assert at(2010, 80) == at(2010, 120) == (round(1.4 / 0.6, 9), 0.6)
    # The missing size comes from 65 to 69, not from the band that's gone.
    assert at(2010, 75) == (1.5, round(0.5 / 1.1, 9))


def test_in_the_last_year_each_band_reaches_up_to_the_next():
    text = _print(
        "2010 2010 62 +: .5/1.1 .5/.9",
        "2015 2015 62 69: .5/1.2 .5/.8",
        "2015 2015 70 74: .1/- .9/-",
        "2015 2015 75 79: .5/1.3 .5/.7",
        "2015 2015 85 89: .5/1.4 .5/.6",
        "2015 2015 90 +: .1/- .9/-",
    )

    def at(age):
        return round(float(_ratios(text, 2030, age)[0]), 9)

    assert [at(age) for age in (62, 69, 70, 74)] == [1.2] * 4
    assert [at(age) for age in (75, 79, 80, 84)] == [1.3] * 4
    assert [at(age) for age in (85, 89, 90, 120)] == [1.4] * 4


def test_the_last_printed_year_is_that_of_the_sex_and_the_run():
    text = _print(
        "2010 2010 62 69: .5/1.1 .5/.9",
        "2010 2010 75 79: .5/1.2 .5/.8",
        "2022 2022 62 + female: .5/1.4 .5/.6",
        "2022 2022 62 + male: .5/1.4 .5/-",
    )
    gap = {
        (sex, run): round(float(_ratios(text, 2010, 72, sex, run)[0]), 9)
        for sex in check.SEXES
        for run in ("main", "before_pandemic")
    }
    assert gap == {
        ("female", "main"): 1.4,
        ("female", "before_pandemic"): 1.1,
        ("male", "main"): 1.1,
        ("male", "before_pandemic"): 1.1,
    }


def test_bands_below_62_only_fill_blanks():
    text = _print(
        "2010 2010 50 59: .9/1.9 .1/.1",
        "2010 2010 65 74: .5/1.1 .5/.9",
        "2010 2010 75 +: .5/1.2 .5/.8",
        "2015 2015 50 59: .9/1.8 .1/.2",
        "2015 2015 65 +: .5/- .5/.7",
    )
    # 65 to 74 is the first band with ages from 62 on, so it reaches down.
    assert _ratios(text, 2010, 62)[0] == pytest.approx(1.1)
    first, second = _ratios(text, 2015, 62)
    assert first / second == pytest.approx(1.8 / 0.2)
    sizes_at = check.youngest_band_sizes(check.read_copy(text))
    assert sizes_at("male", 2010) == pytest.approx([0.5, 0.5])


def test_an_open_band_may_end_before_62():
    rows = "2005 2005 50 59: .9/1.9 .1/.1", "2005 2005 60 +: .8/1.2 .2/.2"
    later = "2015 2015 62 +: .5/1.1 .5/.9"
    # The oldest people whom the study counts in 2005 are 54.
    text = _print(*rows, later, birth=1950)
    assert _ratios(text, 2010, 62)[0] == pytest.approx(1.1)
    sizes_at = check.youngest_band_sizes(check.read_copy(text))
    assert sizes_at("male", 2005) == pytest.approx([0.8, 0.2])
    # In the last printed year, the last band reaches up to 120 all the same.
    text = _print(*rows, birth=1950)
    assert _ratios(text, 2010, 62)[0] == pytest.approx(1.2)
    assert _ratios(text, 2100, 120)[0] == pytest.approx(1.2)


def test_a_year_without_a_group_isnt_printed_for_that_sex():
    text = _print(
        "2010 2010 62 +: .5/1.2 .5/.8",
        "2015 2015 62 + female: .5/1.4 .5/.6",
        "2015 2015 62 + male: .9/1.4 .1/-",
        "2016 2016 62 +: -/1.5 -/.5",
    )
    target = check.build_target(check.read_copy(text))["main"]
    assert target.printed == {
        "female": (2010, 2015, 2016),
        "male": (2010, 2016),
    }
    assert _ratios(text, 2015, 70)[0] == pytest.approx(1.4)
    assert _ratios(text, 2015, 70, "male")[0] == pytest.approx(1.2)
    # Nor do that year's sizes count.
    assert target.size[6, 1, 70] == pytest.approx([0.5, 0.5])


def test_a_missing_size_comes_from_the_nearest_place():
    text = _print(
        "2012 2012 62 +: .3/1 .7/1",
        "2015 2015 62 69: -/1 .8/1",
        "2015 2015 70 79: .4/1 .6/1",
        "2015 2015 80 +: -/1 .6/1",
        "2018 2018 62 +: -/1 -/1",
        "2021 2021 62 +: .1/1 .9/1",
    )
    size = check.build_target(check.read_copy(text))["main"].size[:, 0]
    # From the next older band, and then divided by the sum.
    assert size[2015 - 2010, 62] == pytest.approx([1 / 3, 2 / 3])
    # From the next younger band; the oldest people counted are 83.
    assert size[2015 - 2010, 83] == pytest.approx([0.4, 0.6])
    # 2015 and 2021 are equally near to 2018; the earlier comes first.
    assert size[2018 - 2010, 62] == pytest.approx([1 / 3, 2 / 3])


def test_a_size_from_another_year_starts_with_the_band_at_the_same_age():
    text = _print(
        "2010 2010 62 69: .1/1 .9/1",
        "2010 2010 70 74: .2/1 .8/1",
        "2010 2010 75 79: -/1 .8/1",
        "2010 2010 80 +: .4/1 .6/1",
        "2022 2022 62 69: -/1 -/1",
        "2022 2022 70 74: -/1 -/1",
        "2022 2022 75 77: -/1 -/1",
        "2022 2022 78 +: -/1 -/1",
        birth=1920,
    )
    size = _target(text)["main"].size[2022 - 2010, 0, :, 0]
    # The band at 75 has no size of its own there, so the next younger one
    # counts, as it does for a band at 78, where none begins.
    assert [round(size[age], 9) for age in (62, 70, 75, 78)] == [
        *(0.1, 0.2, 0.2, 0.2),
    ]


def test_without_any_size_all_are_equal():
    text = _print("2022 2022 62 +: -/1.2 -/1.0 -/.8")
    assert _ratios(text, 2022, 70) == pytest.approx([1.2, 1.0, 0.8])
    # One group without a size in any year is enough.
    text = _print(
        "2010 2010 62 +: .9/1.2 -/1.0 .1/.8",
        "2022 2022 62 +: .7/1.2 -/1.0 .3/.8",
    )
    for year in (2010, 2022):
        assert _ratios(text, year, 70) == pytest.approx([1.2, 1.0, 0.8])


def test_ages_beyond_the_last_band_borrow_from_the_next_years():
    text = _print(
        "2010 2010 60 69: .5/1.1 .5/.9",
        "2010 2010 70 +: .5/1.2 .5/.8",
        "2012 2012 65 69: .5/1.25 .5/.75",
        "2012 2012 82 +: .5/1.35 .5/.65",
        "2015 2015 65 74: .5/1.3 .5/.7",
        "2015 2015 75 84: .5/1.4 .5/.6",
        "2020 2020 65 84: .5/1.5 .5/.5",
        "2020 2020 85 +: .5/1.6 .5/.4",
    )

    def at(year, age):
        return round(float(_ratios(text, year, age)[0]), 9)

    # The first band is cut at 62, or reaches down to it.
    assert [at(2010, age) for age in (61, 62, 69)] == [1, 1.1, 1.1]
    assert [at(2015, age) for age in (61, 62, 74)] == [1, 1.3, 1.3]
    # In 2010 the oldest people counted are 2010 - 1 - 1931 = 78.
    assert [at(2010, age) for age in (70, 78, 79, 81)] == [1.2, 1.2, 1.4, 1.4]
    # In 2012 they're 80, but an open band has at least its first age.
    assert [at(2010, age) for age in (82, 83)] == [1.35, 1.4]
    assert [at(2012, age) for age in (69, 70, 82, 83)] == [
        1.25,
        1.3,
        1.35,
        1.4,
    ]
    assert [at(2010, age) for age in (85, 120)] == [1.6, 1.6]
    assert [at(2015, age) for age in (84, 85)] == [1.4, 1.6]
    # The last printed year holds up to 2100, its last band up to 120.
    assert [at(2100, age) for age in (84, 85, 120)] == [1.5, 1.6, 1.6]


def test_a_printed_year_holds_until_the_next():
    text = _print(
        "2013 2015 62 +: .5/1.1 .5/.9",
        "2018 2018 62 +: .5/1.2 .5/.8",
    )
    first = [_ratios(text, year, 70)[0] for year in range(2010, 2020)]
    assert first == pytest.approx([1.1] * 8 + [1.2] * 2)
    early = _print(
        "2005 2005 62 +: .5/1.3 .5/.7", "2012 2012 62 +: .5/1.2 .5/.8"
    )
    first = [_ratios(early, year, 70)[0] for year in range(2010, 2014)]
    assert first == pytest.approx([1.3] * 2 + [1.2] * 2)


def test_before_the_pandemic_only_prints_that_end_before_2020_count():
    text = _print(
        "2015 2015 62 +: .5/1.1 .5/.9", "2018 2020 62 +: .5/1.2 .5/.8"
    )
    run = "before_pandemic"
    assert _ratios(text, 2050, 70, run=run)[0] == pytest.approx(1.1)
    late = _print("2018 2020 62 +: .5/1.2 .5/.8")
    assert set(check.build_target(check.read_copy(late))) == {
        "main",
        "growing",
        "shrinking",
    }


class _Stop(Exception):
    """The rules stop the run."""


class _FromTheWords:
    """One sex's sizes and values, straight from the rules, in fractions.

    ``printed`` holds the first age of each band by year, and there the
    last age, the sizes and the values; ``None`` is a blank.
    """

    def __init__(self, printed, birth, rates):
        self.rates = rates
        printed = {
            year: {low: band for low, band in bands.items() if any(band[2])}
            for year, bands in printed.items()
        }
        self.printed = {
            year: bands
            for year, bands in printed.items()
            if bands
            and all(
                map(any, zip(*(b[2] for b in bands.values()), strict=True))
            )
        }
        self.years = sorted(self.printed)
        self.birth = birth

    def last_age(self, year, low):
        last_age, _, _, year_last = self.printed[year][low]
        if last_age is None:
            return max(low, year_last - 1 - self.birth)
        return last_age

    def place(self, year, age):
        """The printed year and the band that an age from 62 on takes."""
        at = max((y for y in self.years if y <= year), default=self.years[0])
        while True:
            final = at == self.years[-1]
            # A band that ends before 62 only lends, except at the very end.
            bands = [b for b in self.printed[at] if self.last_age(at, b) >= 62]
            if final and not bands:
                bands = [max(self.printed[at])]
            low = max((b for b in bands if b <= age), default=None)
            if low is None and bands:
                low = min(bands)
            if final or (low is not None and age <= self.last_age(at, low)):
                return at, low
            at = self.years[self.years.index(at) + 1]

    def nearest(self, year, low, has):
        """The band here, or else the next younger, or else the next older."""
        bands = sorted(self.printed[year])
        order = [b for b in bands[::-1] if b <= low]
        order += [b for b in bands if b > low]
        return next((b for b in order if has(self.printed[year][b])), None)

    def sizes(self, at, low):
        out = []
        for g in range(len(self.printed[at][low][1])):
            for year in sorted(self.years, key=lambda y: (abs(y - at), y)):
                band = self.nearest(
                    year, low, lambda b, g=g: b[1][g] is not None
                )
                if band is not None:
                    out.append(self.printed[year][band][1][g])
                    break
            else:
                return None
        if sum(out) == 0:
            raise _Stop
        return [size / sum(out) for size in out]

    def values(self, at, low, sizes):
        here = self.printed[at][low][2]
        out = []
        for g, value in enumerate(here):
            if not value:
                band = self.nearest(at, low, lambda b, g=g: b[2][g])
                there = self.printed[at][band][2]
                both = [
                    i
                    for i, v in enumerate(here)
                    if v and there[i] and sizes[i] > 0
                ]
                value = there[g]
                if self.rates and not both:
                    raise _Stop
                if both:
                    value *= sum(sizes[i] * here[i] for i in both)
                    value /= sum(sizes[i] * there[i] for i in both)
            out.append(value)
        return out

    def band(self, at, low):
        """A band's sizes and values, filled."""
        count = len(self.printed[at][low][1])
        sizes = self.sizes(at, low) or [Fraction(1, count)] * count
        return sizes, self.values(at, low, sizes)

    def stops(self):
        try:
            for at, bands in self.printed.items():
                for low in bands:
                    self.band(at, low)
        except _Stop:
            return True
        return False

    def ratios(self, year, age, power=1.0):
        sizes, values = self.band(*self.place(year, age))
        values = [float(value) ** power for value in values]
        average = sum(float(s) * v for s, v in zip(sizes, values, strict=True))
        return [value / average for value in values]


def _awkward_print(seed):
    """A random print with every kind of blank, and what it says."""
    draw = np.random.default_rng(seed)
    groups = int(draw.integers(2, 6))
    kind = str(draw.choice(["", "rate", "chance"]))
    per = int(draw.choice([1, 100, 1000, 100_000])) if kind else ""
    first = int(draw.choice([55, 60, 62, 65]))
    birth = int(draw.choice([1925, 1931]))
    rows, printed = [], {sex: {} for sex in check.SEXES}
    for year in sorted(draw.choice(range(2004, 2022), 5, replace=False)):
        year_last = int(min(year + draw.choice([0, 0, 2]), 2022))
        for sex in check.SEXES:
            count = int(draw.integers(2, 7))
            lowers = [first + 5 * i for i in range(count)]
            closed = draw.random() < 0.2
            for low in lowers:
                last_age = low + 4 if low < lowers[-1] or closed else None
                numbers = []
                # Between rates, most prints with many blanks would stop.
                for blank in (0.15, 0.1 if kind else 0.2):
                    number = np.round(draw.uniform(0.05, 0.5, groups), 3)
                    if not numbers:
                        number[draw.random(groups) < 0.05] = 0
                    text = [f"{n:.3f}" for n in number]
                    gone = draw.random(groups) < blank
                    if draw.random() < 0.15:
                        gone[:] = True
                    numbers.append(
                        [
                            "" if g else t
                            for g, t in zip(gone, text, strict=True)
                        ]
                    )
                sizes, values = numbers
                if draw.random() < 0.1:
                    values[0] = "0.000"
                exact = [
                    [Fraction(text) if text else None for text in cells]
                    for cells in numbers
                ]
                if kind:
                    exact[1] = [v and v / 2 for v in exact[1]]
                    values = [
                        f"{float(Fraction(v) / 2 * per):.6f}" if v else v
                        for v in values
                    ]
                if kind == "rate":
                    exact[1] = [v and v / (1 + v / 2) for v in exact[1]]
                printed[sex].setdefault(int(year), {})[low] = (
                    *(last_age, *exact),
                    year_last,
                )
                for g in range(groups):
                    if not sizes[g] and not values[g] and draw.random() < 0.5:
                        continue
                    sign = str(draw.choice(["", "-", "*"]))
                    cells = [sizes[g] or sign, values[g] or sign]
                    cells.insert(1 if kind else 2, "")
                    upper = "" if last_age is None else last_age
                    rows.append(
                        f"{year},{year_last},{sex},{low},{upper},{g + 1},"
                        f"{','.join(cells)},1"
                    )
    order = draw.permutation(len(rows))
    top = [f"T,2022\nB,{birth}\nU,{per}\nK,{kind}", HEADER]
    text = "\n".join([*top, *(rows[i] for i in order)])
    return text, printed, birth


@pytest.mark.parametrize("seed", range(40))
def test_the_target_agrees_with_a_slow_one_from_the_words(seed):
    text, printed, birth = _awkward_print(seed)
    copy = check.read_copy(text)
    rates = copy.rate_is != ""
    slow = {
        sex: _FromTheWords(printed[sex], birth, rates) for sex in check.SEXES
    }
    if not all(one.years for one in slow.values()):
        with pytest.raises(ValueError, match="no year"):
            check.build_target(copy)
        return
    early = {
        sex: _FromTheWords(
            {
                year: bands
                for year, bands in printed[sex].items()
                if max(band[3] for band in bands.values()) < 2020
            },
            birth,
            rates,
        )
        for sex in check.SEXES
    }
    all_early = all(one.years for one in early.values())
    read = [*slow.values(), *(early.values() if all_early else ())]
    if any(one.stops() for one in read):
        with pytest.raises(ValueError, match="is blank|add up to nothing"):
            check.build_target(copy)
        return
    runs = check.build_target(copy)
    assert ("before_pandemic" in runs) == all_early
    for run, target in runs.items():
        words = early if run == "before_pandemic" else slow
        for s, sex in enumerate(check.SEXES):
            for year in (2010, 2013, 2016, 2019, 2022, 2061, 2100):
                power = 1 + check.GROWTH.get(run, 0) * max(0, year - 2022) / 78
                for age in (*range(62, 98), 105, 120):
                    assert target.ratio[year - 2010, s, age] == pytest.approx(
                        words[sex].ratios(year, age, power), rel=1e-9
                    ), (run, sex, year, age)


def test_the_groups_average_exactly_one_in_every_cell():
    for run in check.build_target(cases.right_copy()).values():
        average = (run.ratio * run.size).sum(axis=-1)
        np.testing.assert_allclose(average, 1, rtol=1e-12)
        np.testing.assert_allclose(run.size.sum(axis=-1), 1, rtol=1e-12)
        assert (run.ratio[:, :, : check.FIRST_AGE] == 1).all()


# -- The engine -------------------------------------------------------------


def test_the_trustees_chance_at_120_is_that_at_119():
    chances = check.trustees_chances()
    assert (chances[..., 120] == chances[..., 119]).all()


def test_years_of_life_by_hand():
    chance = np.zeros(check.MAX_AGE + 1)
    assert check.years_of_life(chance) == 55
    chance[65:] = 1
    assert check.years_of_life(chance) == 0.5
    chance[65] = 0.5
    assert check.years_of_life(chance) == 0.75 + 0.25


#: Ratios so wide that some groups' chances reach 1 at old ages.
WIDE = "2010 2010 62 +: .2/1.8 .2/1.4 .2/1.0 .2/0.6 .2/0.2"


def test_a_right_table_with_chances_of_one_passes_on_all_runs():
    target = _target(_print(WIDE))
    tables = cases.right_tables(_print(WIDE))
    old = check.trustees_chances()[..., 65:120, None]
    assert (old * target["main"].ratio[:, :, 65:120] > 1).any()
    for run in check.RUNS:
        verdicts = check.check_engine(
            cases.right_model(tables[run]), target[run], (2010, 2055, 2100)
        )
        assert [v for v in verdicts if not v.passed] == []
        # At all other ages, only rounding is left.
        assert verdicts[1].rule == "years of life at 65"
        assert verdicts[1].size < 1e-9


def test_a_table_wrong_at_65_to_69_fails_beside_chances_of_one():
    text = _print(WIDE)
    wrong = text.replace("62,,", "62,64,")
    for lower, upper, changed in ((65, 69, True), (70, "", False)):
        for line in text.splitlines()[5:]:
            line = line.replace("62,,", f"{lower},{upper},")
            wrong += "\n" + (line.replace("1.8", "0.8") if changed else line)
    verdicts = check.check_engine(
        cases.right_model(cases.right_tables(wrong)["main"]),
        _target(text)["main"],
        (2010, 2100),
    )
    failed = {v.rule for v in verdicts if not v.passed}
    assert "each group's chance over the Trustees'" in failed
    assert "years of life at 65" in failed


def test_two_studies_side_by_side_count_a_chance_above_one_as_one():
    target = _target(_print(WIDE))["main"]
    chance = check.trustees_chances()[0, 0, :, None] * target.ratio[0, 0]
    wanted = [
        check.years_of_life(np.where(one > 1, 1, one)) for one in chance.T
    ]
    table = check.compare_sources(target, target)
    here = table[(table["year"] == 2010) & (table["sex"] == "female")]
    for study in ("first", "second"):
        assert here[study].to_numpy() == pytest.approx(wanted, abs=1e-12)


def test_the_check_passes_the_right_table_and_sees_every_fault():
    verdicts = cases.prove_check(years=FEW_YEARS)
    assert len(verdicts) == 4 * 4 + 2 + 27 + 1 + 4
    assert [v for v in verdicts if not v.passed] == []


def test_a_program_that_reads_any_rate_is_found():
    def never_stops(text):
        return cases.right_tables(text, stop=False)

    def stops_only_without_ratios(text):
        copy = check.read_copy(text)
        return cases.right_tables(text, stop=copy.uses_rates)

    for program, went_on in (
        (never_stops, 2),
        (stops_only_without_ratios, 1),
        (cases.right_tables, 0),
    ):
        verdict = cases.prove_stop("a program", program)
        assert (verdict.passed, verdict.failures) == (went_on == 0, went_on)


def _fill_from_filled(here, shares):
    """A fault: a blank takes a value that was itself just filled in."""
    values = here.values.copy()
    for band, group in zip(*np.nonzero(np.isnan(here.values)), strict=True):
        known = np.isfinite(values)
        order = here.band_order(here.lowers[band])
        there = next(i for i in order if known[i, group])
        both = known[band] & known[there]
        size = shares[band, both]
        values[band, group] = values[there, group] * (
            (size @ values[band, both]) / (size @ values[there, both])
        )
    return values


def _divide_only_rates(copy, line):
    """A fault: printed chances aren't divided by ``U``."""
    value = float(line.rate or "nan")
    if copy.rate_is == check.CHANCE:
        return value
    return check.chance_from_rate(value / copy.per_people)


_right_prints = check._prints


def _by_first_year(copy, sex, ends_before=None):
    """A fault: a print counts as early if it begins before 2020."""
    if ends_before is not None:
        lines = (line for line in copy.lines if line.year < ends_before)
        copy = dataclasses.replace(copy, lines=tuple(lines))
    return _right_prints(copy, sex)


def _later_first(years, year):
    """A fault: of two equally near years, the later comes first."""
    return sorted(
        range(len(years)), key=lambda i: (abs(years[i] - year), -years[i])
    )


@pytest.mark.parametrize(
    ("where", "name", "fault", "seen_in"),
    [
        (
            *(check, "_nearest", _later_first),
            {"ratios", "rates", "chances", "chances per 1,000"},
        ),
        (
            *(check, "_filled_values", _fill_from_filled),
            {"ratios", "rates", "chances", "chances per 1,000"},
        ),
        (
            *(check.PrintedCopy, "chance", _divide_only_rates),
            {"chances per 1,000"},
        ),
        (
            *(check, "_prints", _by_first_year),
            {"ratios", "rates", "chances", "chances per 1,000"},
        ),
    ],
)
def test_the_right_prints_show_more_faults(
    monkeypatch, where, name, fault, seen_in
):
    copies = cases.right_copies()
    right = {what: check.build_target(copy) for what, copy in copies.items()}
    monkeypatch.setattr(where, name, fault)

    def differs(what):
        try:
            wrong = check.build_target(copies[what])
        except ValueError:
            # A program that refuses a right print has a fault, too.
            return True
        return wrong.keys() != right[what].keys() or any(
            np.abs(wrong[run].ratio / target.ratio - 1).max()
            > check.CHANCE_LIMIT
            for run, target in right[what].items()
        )

    assert {what for what in copies if differs(what)} == seen_in


def test_the_right_print_is_as_awkward_as_it_should_be():
    copy = cases.right_copy()
    printed = {}
    for line in copy.lines:
        band = printed.setdefault((line.year, line.sex, line.age_lower), [])
        band.append(float(line.ratio or 0) > 0)
    # Two bands in a row lack the same group, and the next younger has it.
    (year, sex, lower, group), after = cases.TWO_BLANKS
    assert after == (year, sex, lower + 5, group)
    has = [printed[year, sex, lower + n][group - 1] for n in (-5, 0, 5)]
    assert has == [True, False, False]
    # One print begins before the pandemic and ends in it.
    assert any(
        line.year < 2020 <= line.year_last < 2022 for line in copy.lines
    )
    assert {
        name: (one.per_people, one.rate_is, one.uses_rates)
        for name, one in cases.right_copies().items()
    } == {
        "ratios": (100_000, "rate", False),
        "rates": (100_000, "rate", True),
        "chances": (1, "chance", True),
        "chances per 1,000": (1000, "chance", True),
    }
    # Chances per 1,000 are the same ones, with as many digits.
    one, other = (
        check.build_target(cases.right_copy_of_chances(people))["main"]
        for people in (1, 1000)
    )
    np.testing.assert_allclose(one.ratio, other.ratio, rtol=1e-12)
    # The year without sizes lies halfway between two that have them.
    sizes = {line.year: False for line in copy.lines}
    for line in copy.lines:
        sizes[line.year] |= line.share != ""
    without = cases.YEAR_WITHOUT_SIZES
    assert [year for year, some in sizes.items() if not some] == [without]
    near = sorted(sizes, key=lambda year: abs(year - without))[1:3]
    assert sorted(year - without for year in near) == [-4, 4]
    empty = {band for band, groups in printed.items() if not any(groups)}
    assert empty == {cases.GAP, cases.TOP, cases.LAST_YEAR_GAP}
    for year, sex, lower in (cases.GAP, cases.LAST_YEAR_GAP):
        ages = {age for y, s, age in printed if (y, s) == (year, sex)}
        assert min(ages) < lower < max(ages)
    assert (cases.GAP[0], cases.LAST_YEAR_GAP[0]) == (2014, copy.last_year)
    year, sex, lower = cases.TOP
    assert lower == max(age for y, s, age in printed if (y, s) == (year, sex))
    # The next younger size stands in a band that doesn't count.
    year, sex, lower, group = cases.SIZE_AFTER_THE_GAP
    assert (year, sex, lower - 5) == cases.GAP
    sizes = {line.key: line.share for line in copy.lines}
    assert sizes[cases.SIZE_AFTER_THE_GAP] == ""
    assert sizes[year, sex, lower - 5, group] not in (
        "",
        sizes[year, sex, lower - 10, group],
    )


@pytest.mark.parametrize("people", [1, 1000])
def test_the_printed_chances_are_as_exact_as_the_rates(people):
    rates, chances = cases.right_copy(), cases.right_copy_of_chances(people)
    # Rates per 100,000 with one decimal go down to one in a million.
    step = 1e-6
    printed = 0
    for one, other in zip(rates.lines, chances.lines, strict=True):
        assert one.key == other.key
        assert (one.rate == "") == (other.rate == "")
        if one.rate:
            printed += 1
            off = abs(chances.chance(other) - rates.chance(one))
            assert off <= step / 2 * (1 + 1e-9)
    assert printed > 200


def test_the_right_table_passes_in_every_year():
    target = check.build_target(cases.right_copy())
    tables = cases.right_tables(cases.right_text())
    assert set(tables) == set(target) == set(check.RUNS)
    for run in ("main", "before_pandemic"):
        verdicts = check.check_engine(
            cases.right_model(tables[run]), target[run]
        )
        assert len(verdicts) == 7
        assert [v for v in verdicts if not v.passed] == []


def test_a_failed_verdict_names_the_cell():
    target = check.build_target(cases.right_copy())["main"]
    wrong = next(
        table
        for table in cases.wrong_tables()
        if table.name == "a ratio 0.001 off"
    )
    verdict = check.check_engine(
        cases.right_model(wrong.table), target, (2010, 2022)
    )[0]
    assert (verdict.passed, verdict.failures) == (False, 25)
    assert verdict.cell["group"] == "2"
    assert (verdict.cell["year"], verdict.cell["sex"]) == (2022, "male")
    assert 65 <= verdict.cell["age"] <= 69


def test_an_engine_that_refuses_its_table_fails():
    table = cases.right_tables(cases.right_text())["main"]
    target = check.build_target(cases.right_copy())["main"]
    late = cases.right_model(table[table["year"] > 2010])
    (verdict,) = check.check_engine(late, target, (2010,))
    assert not verdict.passed
    assert "precedes" in verdict.note


def test_a_release_needs_equal_copies_and_every_run():
    text = cases.right_text()
    verdicts = check.check_release(
        text, text, cases.right_tables, cases.right_model, (2022,)
    )
    assert check.all_pass(verdicts)

    other = text.replace(",1.60,", ",1.61,", 1)
    verdicts = check.check_release(
        text, other, cases.right_tables, cases.right_model, (2022,)
    )
    assert not verdicts[0].passed

    def without_a_run(copy):
        tables = cases.right_tables(copy)
        del tables["shrinking"]
        return tables

    verdicts = check.check_release(
        text, text, without_a_run, cases.right_model, (2022,)
    )
    assert [v.rule for v in verdicts if not v.passed] == [
        "the same runs are there"
    ]


def test_a_table_that_depends_on_the_order_of_lines_is_found():
    def first_line_counts(text):
        tables = cases.right_tables(text)
        first = check.read_copy(text).lines[0]
        table = tables["main"]
        table["log_relative_risk"] *= 1 + 1e-6 * first.group
        return tables

    text = cases.right_text()
    failed = [
        v.run
        for v in check.check_shuffled_copy(text, first_line_counts)
        if not v.passed
    ]
    assert failed == ["main"]


# -- The second sorting -----------------------------------------------------


def _people(rows, **columns):
    """One line per person: number, birth year, earnings; all insured."""
    people = pd.DataFrame(rows, columns=["person_id", "birth_year", "aime"])
    facts = {
        "sex": "female",
        "insured_at_62": True,
        "first_disability_year": check.NEVER,
    }
    return people.assign(**(facts | columns))


def _here(people, years, weight=1.0):
    return pd.concat(
        [
            pd.DataFrame(
                {
                    "person_id": people["person_id"],
                    "year": year,
                    "weight": weight,
                }
            )
            for year in years
        ],
        ignore_index=True,
    )


def _halves(sex, year):
    return np.array([0.5, 0.5])


def _sorted(people, presence, sizes_at=_halves, **settings):
    return check.sort_people(people, presence, sizes_at, **settings).set_index(
        "person_id"
    )


def test_a_place_is_the_weight_below_plus_half_of_ones_own():
    people = _people([(3, 1940, 500), (1, 1940, 700), (2, 1940, 500)])
    presence = _here(people, [2010], weight=[1.0, 2.0, 5.0])
    out = _sorted(people, presence)
    # Equal earnings go by person number: 2, then 3, then 1.
    assert out["place"].to_dict() == {2: 2.5 / 8, 3: 5.5 / 8, 1: 7 / 8}
    assert out["group"].to_dict() == {2: "1", 3: "2", 1: "2"}


def test_a_place_on_a_cut_belongs_to_the_higher_group():
    people = _people([(i, 1940, 100 * i) for i in range(1, 4)])
    out = _sorted(people, _here(people, [2010]))
    assert out["place"][2] == 0.5
    assert out["group"].tolist() == ["1", "2", "2"]
    nearly = _sorted(
        people,
        _here(people, [2010]),
        lambda sex, year: np.array([0.5 + 5e-10, 0.5 - 5e-10]),
    )
    assert nearly["group"][2] == "2"


def test_everybody_is_ranked_once_at_62():
    people = _people([(1, 1950, 100), (2, 1950, 200), (3, 1951, 900)])
    presence = _here(people, range(2010, 2016))
    # In 2014, person 2 dies; nobody changes group.
    presence = presence[
        ~((presence["person_id"] == 2) & (presence["year"] > 2013))
    ]
    out = _sorted(people, presence)
    assert out["year_ranked"].tolist() == [2013, 2013, 2014]
    by_year = check.groups_by_year(out.reset_index(), presence)
    of_one = by_year[by_year["person_id"] == 1].sort_values("year")
    assert of_one["group"].tolist() == ["none"] * 3 + ["1"] * 3


def test_a_joiner_gets_the_place_in_the_old_list():
    people = _people([(i, 1940, 100 * i) for i in range(1, 5)])
    presence = pd.concat(
        [
            _here(people.iloc[[0, 1, 3]], range(2010, 2013), [1.0, 1.0, 2.0]),
            _here(people.iloc[[2]], [2012], 50.0),
        ]
    )
    out = _sorted(people, presence)
    assert out["place"][3] == 2 / 4
    assert (out["group"][3], out["joined_later"][3]) == ("2", True)
    assert out["place"][4] == 3 / 4
    # Somebody above the whole list has the place 1, in the highest group.
    people.loc[2, "aime"] = 900
    out = _sorted(people, presence)
    assert (out["place"][3], out["group"][3]) == (1, "2")


def test_short_lists_take_whole_birth_years_the_nearest_first(monkeypatch):
    monkeypatch.setattr(check, "FEWEST_RANKED_TOGETHER", 4)
    people = _people(
        [
            (1, 1940, 100),
            (2, 1939, 50),
            (3, 1939, 60),
            (4, 1941, 10),
            (5, 1938, 10),
            (6, 1939, 70),
        ]
    )
    # Without dividing by wages, to see who is on the list.
    out = _sorted(people, _here(people, [2010]), wage_at=lambda year: 1.0)
    # 1939 comes before 1941 and is enough: three below, half of one's own.
    assert out["ranked_together"][1] == 4
    assert out["place"][1] == 3.5 / 4
    # 1941 takes 1940 (two people) and then all of 1939.
    assert out["ranked_together"][4] == 5


def test_of_two_equally_near_birth_years_only_the_earlier_may_join():
    births = [1950] * 40 + [1949] * 20 + [1951] * 20
    people = _people([(i, birth, 100 + i) for i, birth in enumerate(births)])
    out = _sorted(people, _here(people, [2014]))
    assert set(out["ranked_together"].iloc[:40]) == {60}


def test_a_list_without_any_weight_stops_the_run():
    people = _people([(i, 1940 + i % 2, 100 + i) for i in range(6)])
    presence = _here(people, [2010], weight=0.0)
    with pytest.raises(ValueError, match="no weight"):
        check.sort_people(people, presence, _halves)
    # The people who join a short list may have some.
    presence.loc[presence["person_id"] % 2 == 1, "weight"] = 1.0
    assert set(_sorted(people, presence)["ranked_together"]) == {6}


def test_only_people_alive_and_62_join_a_short_list():
    people = _people([(1, 1948, 100), (2, 1947, 10), (3, 1949, 10)])
    presence = _here(people, [2010, 2011])
    presence = presence[
        ~((presence["person_id"] == 2) & (presence["year"] == 2011))
    ]
    out = _sorted(people, presence)
    assert out["ranked_together"][2] == 1
    assert out["ranked_together"][1] == 1
    assert pd.isna(out["year_ranked"][3])


def test_earnings_are_divided_by_the_wage_at_60():
    people = _people([(1, 1940, 100), (2, 1930, 90)])
    out = _sorted(people, _here(people, [2010]))
    ratio = check.average_wage(2000) / check.average_wage(1990)
    assert ratio > 100 / 90
    assert out["place"].tolist() == [0.25, 0.75]


def test_people_who_never_turn_62_in_the_run_need_no_wage():
    people = _people([(1, 2037, 100), (2, 2060, 100)])
    out = _sorted(people, _here(people, [2099, 2100]))
    assert out["group"].tolist() == ["2", "none"]
    assert out["reason"].tolist() == ["", "under 62"]


def test_who_is_in_none_and_why():
    rows = [(i, 1940, 100 * i) for i in range(1, 12)]
    people = _people(rows).astype(
        {"insured_at_62": object, "birth_year": float}
    )
    people["uncovered_pension"] = pd.Series([False] * 11, dtype=object)
    people["totalization"] = False
    for person, column, value in (
        (1, "insured_at_62", False),
        (2, "insured_at_62", None),
        (3, "first_disability_year", 2002),
        (4, "first_disability_year", 2003),
        (5, "first_disability_year", np.nan),
        (6, "aime", np.nan),
        (7, "birth_year", 1916),
        (8, "birth_year", 1917),
        (9, "uncovered_pension", True),
        (10, "totalization", True),
        (11, "uncovered_pension", None),
    ):
        people[column] = people[column].astype(object)
        people.loc[person - 1, column] = value
    out = _sorted(people, _here(people, [2010]))
    assert out["reason"].to_dict() == {
        1: "not insured at 62",
        2: "unknown",
        3: "disability benefit by then",
        4: "",
        5: "unknown",
        6: "unknown",
        7: "born before 1917",
        8: "",
        9: "pension from uncovered work",
        10: "totalization agreement",
        # Only a mark counts, and here nobody made one.
        11: "",
    }
    assert ((out["group"] == "none") == (out["reason"] != "")).all()
    counts = check.people_in_none(
        out.reset_index(), _here(people, [2010]), 2010, psid=False
    )
    assert counts.set_index("reason")["people"]["unknown"] == 3
    assert counts["people"].sum() == 11


def test_somebody_with_several_reasons_has_the_first_one():
    # In the order in which the rule names them.
    reasons = {
        "not insured at 62": {"insured_at_62": False},
        "disability benefit by then": {"first_disability_year": 1960},
        "born before 1917": {"birth_year": 1916},
        "unknown": {"aime": np.nan},
        "totalization agreement": {"totalization": True},
        "pension from uncovered work": {"uncovered_pension": True},
    }
    people = _people(
        [(i, 1940, 100) for i in range(len(reasons))],
        totalization=False,
        uncovered_pension=False,
    )
    for first in range(len(reasons)):
        # Each person has one reason and all that come after it.
        for facts in list(reasons.values())[first:]:
            for column, value in facts.items():
                people[column] = people[column].astype(object)
                people.loc[first, column] = value
    out = _sorted(people, _here(people, [2010]))
    assert out["reason"].tolist() == list(reasons)
    counts = check.people_in_none(
        out.reset_index(), _here(people, [2010]), 2010, psid=False
    )
    assert counts["people"].tolist() == [1] * len(reasons)


def test_an_unknown_year_of_birth_stops_the_run():
    people = _people([(1, 1940, 100), (2, np.nan, 100)])
    presence = _here(people, [2010])
    given = presence.assign(group="none")
    with pytest.raises(ValueError, match="year of birth"):
        check.sort_people(people, presence, _halves)
    with pytest.raises(ValueError, match="year of birth"):
        check.check_sorting(given, people, presence, _halves)


def test_a_pension_from_uncovered_work_counts_after_the_repeal_too():
    people = _people([(i, 1950 + i, 100) for i in range(1, 21)]).assign(
        uncovered_pension=True
    )
    out = _sorted(people, _here(people, range(2010, 2041)))
    assert out["year_ranked"].max() > 2025
    assert set(out["reason"]) == {"pension from uncovered work"}


def test_sizes_are_the_youngest_bands_of_the_nearest_year():
    sizes_at = check.youngest_band_sizes(
        check.read_copy(
            _print(
                "2000 2000 62 69: .1/1 .9/1",
                "2000 2000 70 +: .6/1 .4/1",
                "2010 2012 62 +: .3/1 .7/1",
            )
        )
    )
    first = [sizes_at("male", year)[0] for year in (1979, 2005, 2006, 2090)]
    assert first == pytest.approx([0.1, 0.1, 0.3, 0.3])


def test_sizes_that_cut_places_come_from_bands_and_years_that_count():
    sizes_at = check.youngest_band_sizes(
        check.read_copy(
            _print(
                "2010 2010 62 64: .1/- .9/-",
                "2010 2010 65 +: .4/1 .8/1",
                "2013 2013 62 + female: .3/1 .7/1",
                "2013 2013 62 + male: .3/1 .7/-",
            )
        )
    )
    first = [sizes_at(sex, 2013)[0] for sex in check.SEXES]
    assert first == pytest.approx([0.3, 1 / 3])


def _group_from_the_words(person, people, spells, sizes_at):
    """One person's group, straight from the rules, in exact fractions."""

    def may_rank(one):
        known = not (
            pd.isna(one.aime)
            or pd.isna(one.first_disability_year)
            or one.insured_at_62 is None
        )
        return (
            known
            and bool(one.insured_at_62)
            and not one.uncovered_pension
            and one.birth_year >= 1917
            and one.first_disability_year > one.birth_year + 62
        )

    def first_year(one):
        years = [y for y in spells[one.person_id] if y > one.birth_year + 62]
        return min(years, default=None)

    def key(one):
        wage = Fraction(check.average_wage(one.birth_year + 60))
        return Fraction(one.aime) / wage, one.person_id

    if first_year(person) is None or not may_rank(person):
        return "none"
    same_sex = [p for p in people if p.sex == person.sex and may_rank(p)]
    ranked_in = min(
        first_year(p)
        for p in same_sex
        if p.birth_year == person.birth_year and first_year(p) is not None
    )
    alive = [
        p
        for p in same_sex
        if ranked_in in spells[p.person_id] and ranked_in > p.birth_year + 62
    ]
    listed = [p for p in alive if p.birth_year == person.birth_year]
    others = sorted(
        {p.birth_year for p in alive} - {person.birth_year},
        key=lambda year: (abs(year - person.birth_year), year),
    )
    while len(listed) < 50 and others:
        year = others.pop(0)
        listed += [p for p in alive if p.birth_year == year]
    weight = {
        p.person_id: Fraction(spells[p.person_id][ranked_in]) for p in listed
    }
    place = (
        sum(weight[p.person_id] for p in listed if key(p) < key(person))
        + weight.get(person.person_id, Fraction(0)) / 2
    )
    place /= sum(weight.values())
    cuts = np.cumsum(sizes_at(person.sex, person.birth_year + 62))[:-1]
    return str(1 + sum(float(place) >= cut - 1e-9 for cut in cuts))


@pytest.mark.parametrize("seed", [1, 2])
def test_the_sorting_agrees_with_a_slow_one_from_the_words(seed):
    people, presence = cases.invented_people(seed, (2010, 2024), each=5)
    sizes_at = check.youngest_band_sizes(cases.right_copy())
    out = _sorted(people, presence, sizes_at)
    assert out["joined_later"].sum() > 5
    spells: dict[int, dict[int, float]] = {i: {} for i in people["person_id"]}
    for line in presence.itertuples():
        spells[line.person_id][line.year] = line.weight
    everybody = list(people.itertuples())
    slow = {
        one.person_id: _group_from_the_words(one, everybody, spells, sizes_at)
        for one in everybody
    }
    assert out["group"].to_dict() == slow


@pytest.mark.parametrize("counted", ["not in the total", "in the total"])
def test_the_invented_people_show_half_of_a_joiners_own_weight(
    monkeypatch, counted
):
    people, presence = cases.invented_people()
    sizes_at = check.youngest_band_sizes(cases.right_copy())
    weight = presence.groupby("person_id")["weight"].first()
    below = check._Ranked.place_of_joiner

    def and_half_of_their_own(ranked, earnings, person):
        own, total = weight[person], ranked.weight.sum()
        lower = below(ranked, earnings, person) * total
        if counted == "in the total":
            total += own
        return (lower + own / 2) / total

    with monkeypatch.context() as fault:
        fault.setattr(check._Ranked, "place_of_joiner", and_half_of_their_own)
        wrong = check.sort_people(people, presence, sizes_at)
    given = check.groups_by_year(wrong, presence)
    verdicts = check.check_sorting(given, people, presence, sizes_at)
    assert not verdicts[0].passed
    # If only one or two people showed it, that would be luck.
    right = check.sort_people(people, presence, sizes_at)
    assert (wrong["group"] != right["group"]).sum() > 2


def test_the_order_of_people_changes_nothing():
    people, presence = cases.invented_people(3, (2010, 2020))
    sizes_at = check.youngest_band_sizes(cases.right_copy())
    mixed = _sorted(
        people.sample(frac=1, random_state=1),
        presence.sample(frac=1, random_state=2),
        sizes_at,
    )
    straight = _sorted(people, presence, sizes_at)
    pd.testing.assert_series_equal(
        straight["group"], mixed["group"][straight.index]
    )


def test_a_change_of_group_and_a_missing_person_are_seen():
    people, presence = cases.invented_people(4, (2010, 2015))
    sizes_at = check.youngest_band_sizes(cases.right_copy())
    sorting = check.sort_people(people, presence, sizes_at)
    given = check.groups_by_year(sorting, presence)
    verdicts = check.check_sorting(given, people, presence, sizes_at)
    assert len(verdicts) == 3 and check.all_pass(verdicts)

    last = given.index[(given["group"] == "2") & (given["year"] == 2015)][0]
    changed = given.copy()
    changed.loc[last, "group"] = "3"
    verdicts = check.check_sorting(changed, people, presence, sizes_at)
    assert [v.passed for v in verdicts[:2]] == [False, False]
    assert verdicts[1].cell["person_id"] == given["person_id"][last]

    verdicts = check.check_sorting(
        given.drop(index=last), people, presence, sizes_at
    )
    assert (verdicts[0].passed, verdicts[0].failures) == (False, 1)


def test_two_people_in_the_wrong_order_are_seen():
    people = _people([(1, 1940, 100), (2, 1940, 200)])
    presence = _here(people, [2010])
    given = presence.assign(group=["2", "1"])
    verdicts = check.check_sorting(given, people, presence, _halves)
    assert not verdicts[2].passed
    assert verdicts[2].cell["birth_year"] == 1940


def test_shares_stand_beside_the_studys_sizes():
    people = _people([(i, 1940, i) for i in range(1, 101)])
    out = check.sort_people(
        people,
        _here(people, [2010]),
        lambda sex, year: np.array([0.3, 0.7]),
    )
    shares = check.group_shares(out, psid=False)
    assert shares["share"].tolist() == pytest.approx([0.3, 0.7])
    assert shares["study_size"].tolist() == pytest.approx([0.3, 0.7])


def test_psid_people_are_counted_only_in_an_authorized_run():
    people = _people([(i, 1940, i) for i in range(1, 101)])
    presence = _here(people, [2010])
    out = check.sort_people(
        people, presence, lambda sex, year: np.array([0.05, 0.35, 0.6])
    )
    with pytest.raises(PermissionError):
        check.group_shares(out, psid=True)
    with pytest.raises(PermissionError):
        check.people_in_none(out, presence, 2010, psid=True)
    shares = check.group_shares(out, psid=True, authorized=True)
    # Group 1 has 5 people; with the next smallest shown, one could count.
    assert shares["people"].isna().tolist() == [True, True, False]
    assert shares["share"].isna().tolist() == [True, True, False]
    few = check.group_shares(
        out[out["person_id"] < 100], psid=True, authorized=True
    )
    assert few["people"].isna().all()


# -- Numbers beside the pass ------------------------------------------------


def test_the_invented_rates_agree_with_the_ratios():
    table = check.check_rates(cases.right_copy())
    assert len(table) > 200 and table["agrees"].all()


@pytest.mark.parametrize(
    ("rates", "ratios", "agrees"),
    [
        (("0.030", "0.020"), ("1.50", "1.00"), True),
        # Rates of 0.5 and 0.25 are chances of 0.4 and 2/9.
        (("0.500", "0.250"), ("1.80", "1.00"), True),
        (("0.500", "0.250"), ("1.90", "1.00"), False),
        (("0.0300", "0.0200"), ("1.05", "1.00"), False),
    ],
)
def test_rates_and_ratios_within_rounding(rates, ratios, agrees):
    table = check.check_rates(_with_rates(rates, ratios, "1", "rate"))
    assert table["agrees"].tolist() == [agrees, agrees]


def _with_rates(rates, ratios, per, kind):
    text = _print("2022 2022 62 +: .5/A .5/C")
    text = text.replace("U,\nK,\n", f"U,{per}\nK,{kind}\n")
    for name, ratio, rate in zip("AC", ratios, rates, strict=True):
        text = text.replace(f",{name},,", f",{ratio},{rate},")
    return check.read_copy(text)


@pytest.mark.parametrize(
    ("rates", "ratios", "per", "kind", "fits"),
    [
        # Chances of 0.4 and 2/9 are rates of 0.5 and 0.25.
        (("0.4000", "0.2222"), ("1.80", "1.00"), "1", "chance", (0, 1)),
        (("0.4000", "0.2222"), ("2.00", "1.00"), "1", "chance", (1, 0)),
        (("50.00", "25.00"), ("1.80", "1.00"), "100", "rate", (0, 1)),
        (("50.00", "25.00"), ("2.00", "1.00"), "100", "rate", (1, 0)),
        # Small ones: both readings fit, whatever they stand for.
        (("3000", "2000"), ("1.50", "1.00"), "100000", "rate", (1, 1)),
        (("3000", "2000"), ("1.50", "1.00"), "100000", "chance", (1, 1)),
        # Two digits turned around fit neither.
        (("3000", "2000"), ("1.05", "1.00"), "100000", "chance", (0, 0)),
        # Whole numbers per 100: the rounding is half of one in 100, too.
        (("3", "2"), ("1.90", "1.00"), "100", "rate", (1, 1)),
        (("3", "2"), ("2.40", "1.00"), "100", "rate", (0, 0)),
    ],
)
def test_rates_are_read_in_either_direction(rates, ratios, per, kind, fits):
    table = check.check_rates(_with_rates(rates, ratios, per, kind))
    assert table["as_rates"].tolist() == [bool(fits[0])] * 2
    assert table["as_chances"].tolist() == [bool(fits[1])] * 2
    assert table["agrees"].tolist() == [any(fits)] * 2


def test_two_studies_that_differ_are_marked_where_both_print():
    one = _print(
        "2010 2010 62 +: .5/1.2 .5/.8", "2015 2015 62 +: .5/1.2 .5/.8"
    )
    other = _print("2015 2015 62 +: .5/1.4 .5/.6")
    first, second = (
        check.build_target(check.read_copy(text))["main"]
        for text in (one, other)
    )
    table = check.compare_sources(first, second)
    marked = table[table["mark"] == check.INCONSISTENT]
    assert set(marked["year"]) == {2015} and len(marked) == 4
    same = check.compare_sources(first, first)
    assert (same["mark"] == "").all()


def _no_factors(years=(2015,)):
    ones = np.ones((len(years), len(check.SEXES), check.MAX_AGE + 1))
    return check.Factors(tuple(years), ones, ones)


def test_a_source_that_stands_in_has_only_the_odds_beside_it():
    first = _print("2015 2015 62 +: .5/1.2 .5/.8")
    second = _print("2015 2015 62 +: .5/65 .5/35", per="1000", kind="chance")
    odds = pd.DataFrame({"group": ["lowest"], "odds": ["1.7"]})

    beside = check.beside_the_pass(first, _no_factors(), second, odds)
    assert set(beside.sources["mark"]) == {"", check.INCONSISTENT}
    assert beside.mark == check.INCONSISTENT
    assert beside.odds.equals(odds)
    # The first source prints no rates.
    assert beside.rates is None and beside.level is None
    assert beside.notes == ("no rates printed",)

    beside = check.beside_the_pass(second, _no_factors(), None, odds, True)
    assert beside.sources is None and beside.mark == ""
    assert beside.odds.equals(odds)
    assert len(beside.level) == 2 and len(beside.rates) == 0
    assert beside.notes == ("source 2 stands in for source 1",)
    with pytest.raises(ValueError):
        check.beside_the_pass(second, _no_factors(), second, odds, True)


def test_studies_with_other_cuts_stand_side_by_side_without_a_mark():
    halves = _target(_print("2010 2010 62 +: .5/1.2 .5/.8"))["main"]
    thirds = _target(_print("2010 2010 62 +: .3/1.9 .3/1 .4/.4"))["main"]
    table = check.compare_sources(halves, thirds)
    assert set(table["group"]) == {
        *("1 of 2", "2 of 2"),
        *("1 of 3", "2 of 3", "3 of 3"),
    }
    assert (table["first"].isna() != table["second"].isna()).all()
    assert (table["mark"] == "").all() and not table["both_print"].any()


def test_a_run_that_is_left_out_is_said():
    text = _print("2018 2021 62 +: .5/1.2 .5/.8")
    verdicts = check.check_release(
        text, text, cases.right_tables, cases.right_model, (2010,)
    )
    assert check.all_pass(verdicts)
    left_out = [v.run for v in verdicts if v.rule == "a run is left out"]
    assert left_out == ["before_pandemic"]


def _logs(cells):
    """Both logs of a run from year, sex, age, two factors and the mark."""
    table = pd.DataFrame(
        cells,
        columns=["year", "sex", "age", "factor", "non_di_factor"]
        + ["infeasible"],
    ).assign(band_lower=lambda t: t["age"], band_upper=lambda t: t["age"])
    logs = {year: one for year, one in table.groupby("year")}
    return logs, logs


def test_an_age_without_people_takes_the_next_younger_factor():
    factors = check.read_factors(
        *_logs(
            [
                (2010, "female", 64, 1.1, 0.8, False),
                (2010, "female", 66, 0.9, 0.7, False),
            ]
        )
    )
    # Where nobody is younger, it takes the next older one.
    engine = [1.1, 1.1, 1.1, 0.9, 0.9]
    disability = [0.8, 0.8, 0.8, 0.7, 0.7]
    assert factors.engine[0, 0, 63:68].tolist() == engine
    assert factors.disability[0, 0, 63:68].tolist() == disability
    # Without anybody of that sex, there's no factor at all.
    assert (factors.both[0, 1] == 1).all()


def test_if_everybody_is_80_or_older_younger_ages_take_that_factor():
    ages = [(2010, sex, 80, 0.9, 0.5, False) for sex in check.SEXES]
    factors = check.read_factors(*_logs(ages))
    assert (factors.engine[0, :, 65:81] == 0.9).all()
    assert (factors.disability[0, :, 65:81] == 0.5).all()


def test_every_result_counts_the_cells_without_other_deaths():
    text = _print("2010 2010 62 +: .5/1.2 .5/.8")
    target = _target(text)["main"]
    cells = [
        # Below 65, no cell counts.
        (2010, "female", 50, 1.0, 0.0, True),
        (2010, "female", 64, 1.0, 0.0, True),
        (2010, "female", 65, 1.0, 0.0, True),
        (2010, "male", 65, 1.0, 1.0, False),
        (2011, "male", 65, 1.0, 0.0, True),
        (2011, "male", 120, 1.0, 0.0, True),
    ]
    for count, rows in ((3, cells), (0, cells[3:4])):
        logs = _logs(rows)
        factors = check.read_factors(*logs)
        table = check.printed_life_years(target, factors)
        assert set(table["cells_without_other_deaths"]) == {count}
        notes = check.beside_the_pass(text, factors).notes
        assert any(note.startswith(f"in {count} cells") for note in notes)
    # A run without the disability part has no such cells to count.
    factors = check.read_factors(logs[0])
    assert factors.cells_without_other_deaths is None
    assert len(check.beside_the_pass(text, factors).notes) == 1


def test_the_target_beside_the_printed_years_is_the_checks_own():
    target = _target(_print(WIDE))["main"]
    log = {}
    model = dataclasses.replace(
        cases.right_model(cases.right_tables(_print(WIDE))["main"]),
        cell_log=log,
    )
    for year in (2010, 2100):
        people = check.made_up_people(target, year, cases.WEIGHT_COLUMN)
        model(people, PeriodContext(0, year, 0, {}))
    # On the made-up people, the run and the target are the same.
    table = check.printed_life_years(target, check.read_factors(log), model)
    assert table["years_of_life"].to_numpy() == pytest.approx(
        table["target"].to_numpy(), abs=1e-9
    )


class _EverybodyDies:
    """Draws of 0, so that the disability part logs every chance."""

    def random(self, size):
        return np.zeros(size)


@pytest.fixture(scope="module")
def real_run():
    """The engine inside the real disability part, 2010 to 2015."""
    copy = cases.right_copy()
    target = check.build_target(copy)["main"]
    rates = load_di_entitlement_rates()
    engine_log, disability_log, deaths = {}, {}, {}
    model = dataclasses.replace(
        cases.right_model(cases.right_tables(cases.right_text())["main"]),
        di_configuration=rates,
        cell_log=engine_log,
    )
    for year in range(2010, 2016):
        people = check.made_up_people(target, year, cases.WEIGHT_COLUMN)
        # Children have no disability benefit.
        people = people[people["age"] >= 40].reset_index(drop=True)
        for column in DI_STATE_COLUMNS:
            if column not in people:
                people[column] = pd.array([pd.NA] * len(people), dtype="Int64")
        people["di_converted"] = people["di_conversion_year"].notna()
        people["di_event"] = "none"
        apply_di_aware_mortality(
            people,
            PeriodContext(0, year, 0, {}),
            _EverybodyDies(),
            population_model=model,
            rates=rates,
            weight_column=cases.WEIGHT_COLUMN,
            death_log=deaths,
            cell_log=disability_log,
        )
        deaths[year] = deaths[year].merge(
            people[["person_id", check.EARNINGS_COLUMN]], on="person_id"
        )
    factors = check.read_factors(engine_log, disability_log)
    return copy, target, factors, deaths


def test_the_printed_years_come_from_the_chances_people_have(real_run):
    _, target, factors, deaths = real_run
    assert np.abs(factors.disability[..., 65:80] - 1).max() > 0.01
    table = check.printed_life_years(target, factors)
    for (year, sex, group), one in table.groupby(["year", "sex", "group"]):
        dead = deaths[year]
        dead = dead[
            (dead["sex"] == sex)
            & (dead[check.EARNINGS_COLUMN] == group)
            & ~dead["di_entitled"]
            & ~dead["di_origin_converted"]
        ]
        chance = np.zeros(check.MAX_AGE + 1)
        chance[dead["start_age"]] = dead["q_applied"]
        assert one["years_of_life"].item() == pytest.approx(
            check.years_of_life(chance), abs=1e-9
        )


@pytest.mark.parametrize(
    ("kind", "per", "low", "high"),
    [("chance", "1", 0.06, 0.02), ("rate", "100000", 6000, 2000)],
)
def test_the_level_by_hand(kind, per, low, high):
    text = _print(
        f"2008 2008 62 +: .25/{low} .75/{high}",
        f"2010 2010 62 74: .25/{low} .75/{high}",
        f"2010 2010 90 +: .25/{low} .75/{high}",
        f"2015 2015 65 69: .25/{low} .75/{high}",
        f"2015 2015 75 +: .25/{low} .75/{high}",
        per=per,
        kind=kind,
    )
    table = check.level(check.read_copy(text), _no_factors((2010, 2015)))
    study = 0.25 * 0.06 + 0.75 * 0.02
    if kind == "rate":
        study = 0.25 * 0.06 / 1.03 + 0.75 * 0.02 / 1.01
    assert table["study"].to_numpy() == pytest.approx(study)
    # The last printed year's open band ends with the study's oldest, who
    # are 2015 - 1 - 1931 = 83, and in 2010 nobody of theirs is 90 yet.
    ages = {(2010, 62): 74, (2010, 90): 90, (2015, 65): 69, (2015, 75): 83}
    assert len(table) == 2 * len(ages)
    for row in table.itertuples():
        last = ages[row.year, row.age_lower]
        s = check.SEXES.index(row.sex)
        chance = check.trustees_chances()[row.year - 2010, s]
        alive, weights, dead = 1.0, 0.0, 0.0
        for age in range(last + 1):
            if age >= row.age_lower:
                weights += alive
                dead += alive * chance[age]
            alive *= 1 - chance[age]
        assert row.none == pytest.approx(dead / weights, rel=1e-12)
        assert row.level == pytest.approx(study * weights / dead, rel=1e-12)


def _level(*bands):
    """The bands that get a level, and the study's average in each."""
    text = _print(*bands, per="1", kind="chance")
    table = check.level(check.read_copy(text), _no_factors((2010, 2015)))
    one = table[table["sex"] == "female"]
    assert len(table) == 2 * len(one)
    places = zip(one["year"], one["age_lower"], strict=True)
    return dict(zip(places, one["study"], strict=True))


def test_a_blank_rate_is_filled_before_the_level():
    level = _level(
        "2010 2010 62 64: .2/.01 .3/.02 .5/.03",
        "2010 2010 65 +: .2/- .3/.04 .5/.05",
    )
    filled = 0.01 * (0.3 * 0.04 + 0.5 * 0.05) / (0.3 * 0.02 + 0.5 * 0.03)
    assert level[2010, 65] == pytest.approx(0.2 * filled + 0.037)


def test_a_band_that_cant_be_filled_gets_no_level():
    level = _level(
        # These two share no group, and the third has all of them.
        "2010 2010 62 64: .5/.015 .5/-",
        "2010 2010 65 69: .5/- .5/.060",
        "2010 2010 70 +: .5/.08 .5/.07",
        # In this year, group 2 has no rate at all.
        "2015 2015 62 64: .5/.015 .5/-",
        "2015 2015 65 +: .5/.03 .5/-",
    )
    assert level == {(2010, 70): pytest.approx(0.075)}
    # Nor does a band whose sizes add up to nothing.
    level = _level(
        "2010 2010 62 64: 0/.01 0/.02", "2010 2010 65 +: .5/.03 .5/.04"
    )
    assert level == {(2010, 65): pytest.approx(0.035)}


def test_the_level_is_one_if_the_model_is_exactly_right(real_run):
    copy, target, factors, _ = real_run
    level = check.level(copy, factors)
    assert set(level["year"]) == {2010, 2012, 2014}
    assert (level["note"] == "").all()
    # Rates that would give each group its ratio times the chance in none.
    chance = {
        (row.sex, row.year, row.age_lower): row.none
        for row in level.itertuples()
    }

    def right(line):
        key = line.sex, line.year, line.age_lower
        if key not in chance:
            return line
        s = check.SEXES.index(line.sex)
        age = max(line.age_lower, 62)
        ratio = target.ratio[line.year - 2010, s, age, line.group - 1]
        value = ratio * chance[key]
        rate = value / (1 - value / 2) * copy.per_people
        return dataclasses.replace(line, rate=f"{rate:.12f}")

    exact = dataclasses.replace(
        copy, lines=tuple(right(line) for line in copy.lines)
    )
    table = check.level(exact, factors)
    assert table["level"].to_numpy() == pytest.approx(1, abs=1e-9)
    alone = check.level(exact, dataclasses.replace(factors, disability=None))
    assert (alone["note"] == "without the disability part").all()
