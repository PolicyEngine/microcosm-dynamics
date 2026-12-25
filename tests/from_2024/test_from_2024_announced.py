"""The amounts announced for 2027, and the Trustees' series carried on them.

The amounts are compared with the saved notice in two ways: with the list at
its start, and with each formula worked again from the figures in its text.
The Trustees' figures are read here from the captured file itself.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from populace_dynamics.data import tr2026
from populace_dynamics.from_2024.announced import (
    ANNOUNCED,
    Amount,
    with_announced,
)

FOLDER = (
    Path(__file__).resolve().parents[2] / "data" / "external" / "fr_2026_21796"
)
NOTICE = (FOLDER / "notice.txt").read_text(encoding="utf-8")
#: The notice in one line, without the marks of its printed pages.
FLAT = " ".join(re.sub(r"\[\[Page \d+\]\]", " ", NOTICE).split())
LIST, BODY = FLAT.split("According to section 215(i)(2)(D) of the Act", 1)
INDEX_2025 = Decimal("72800.33")


def number(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def report(name: str) -> dict[int, Amount]:
    """A series of the captured Trustees tables, 2023 to 2100 at most."""
    table, column = {
        "wage_index": ("VI.G1", "awi"),
        "increase": ("V.C1", "cola_percent"),
    }[name]
    path = tr2026.DATA_DIR / "tr2026_parameters.json"
    captured = json.loads(path.read_text())["tables"][table]
    place = captured["columns"].index(column)
    return {
        row[0]: Amount(
            row[place],
            "report",
            f"{table} {row[0]}",
            "actual" if row[1] == "historical" else "projected",
        )
        for row in captured["rows"]
        if row[0] >= 2023
    }


# --- the notice ---------------------------------------------------------


def test_the_saved_notice_is_the_one_in_its_provenance():
    written = (FOLDER / "provenance.md").read_text(encoding="utf-8")
    digest = hashlib.sha256((FOLDER / "notice.txt").read_bytes()).hexdigest()
    assert f"SHA-256 of `notice.txt` (39,431 bytes):\n  `{digest}`" in written


#: The sentence of the opening list that gives each amount.
IN_THE_LIST = {
    ("increase", 2026): r"Because of the ([\d.]+) percent cost-of-living",
    ("wage_index", 2025): (
        r"The national average wage index for 2025 is \$([\d,]+\.\d\d)\."
    ),
    ("taxable_maximum", 2027): (
        r"contribution and benefit base will be \$([\d,]+) for remuneration "
        r"paid in 2027"
    ),
    ("quarter_of_coverage", 2027): (
        r"credited with a quarter of coverage will be \$([\d,]+)\."
    ),
    ("first_bend_point", 2027): (
        r"primary insurance amount \(PIA\) formula .* in 2027, will be "
        r"\$([\d,]+) and \$[\d,]+\. \(4\)"
    ),
    ("second_bend_point", 2027): (
        r"primary insurance amount \(PIA\) formula .* in 2027, will be "
        r"\$[\d,]+ and \$([\d,]+)\. \(4\)"
    ),
    ("first_family_bend_point", 2027): (
        r"maximum family benefits .* in 2027, will be \$([\d,]+), \$"
    ),
    ("second_family_bend_point", 2027): (
        r"maximum family benefits .* in 2027, will be \$[\d,]+, \$([\d,]+), "
    ),
    ("third_family_bend_point", 2027): (
        r"maximum family benefits .* in 2027, will be \$[\d,]+, \$[\d,]+, "
        r"and \$([\d,]+)\."
    ),
    ("earnings_test_lower", 2027): (
        r"calendar year 2027 will be \$([\d,]+) for beneficiaries who will "
        r"attain .* after 2027"
    ),
    ("earnings_test_higher", 2027): (
        r"after 2027 and \$([\d,]+) for those who attain NRA in 2027"
    ),
}


@pytest.mark.parametrize("key", IN_THE_LIST, ids=lambda key: key[0])
def test_each_amount_is_in_the_opening_list(key):
    listed = number(re.search(IN_THE_LIST[key], LIST).group(1))
    # The list gives the earnings test by the month, the law's year is 12.
    months = 12 if key[0].startswith("earnings_test") else 1
    assert Decimal(str(ANNOUNCED[key].value)) == listed * months


def test_no_amount_is_held_that_this_file_does_not_check():
    assert set(ANNOUNCED) == set(IN_THE_LIST)


#: The base amount in the law, the year whose wage index divides, and what
#: the result is rounded to. The numbers themselves come from the notice.
FORMULAS = {
    "taxable_maximum": (60_600, 1992, 300),
    "quarter_of_coverage": (250, 1976, 10),
    "first_bend_point": (180, 1977, 1),
    "second_bend_point": (1_085, 1977, 1),
    "first_family_bend_point": (230, 1977, 1),
    "second_family_bend_point": (332, 1977, 1),
    "third_family_bend_point": (433, 1977, 1),
    "earnings_test_lower": (670, 1992, 10),
    "earnings_test_higher": (2_500, 2000, 10),
}


def rounded(value: Decimal, step: Decimal | int) -> Decimal:
    step = Decimal(step)
    return (value / step).quantize(Decimal(1), ROUND_HALF_UP) * step


@pytest.mark.parametrize("name", FORMULAS)
def test_each_formula_gives_its_amount(name):
    base, year, step = FORMULAS[name]
    assert f"${base:,}" in BODY
    index = number(
        re.search(rf"(?:that )?for {year} \(\$([\d,.]+)\)", BODY).group(1)
    )
    unrounded = base * INDEX_2025 / index
    # The notice prints the result before rounding too, to the cent.
    assert f"${rounded(unrounded, Decimal('0.01')):,}" in BODY
    months = 12 if name.startswith("earnings_test") else 1
    amount = rounded(unrounded, step) * months
    assert ANNOUNCED[name, 2027].value == float(amount)
    assert f"${amount:,}" in BODY


def test_the_increase_is_the_change_in_third_quarter_prices():
    months = [
        [
            number(value)
            for value in re.search(
                rf"for July {year}, ([\d.]+); for August {year}, ([\d.]+); "
                rf"and for September {year}, ([\d]+\.[\d]+)",
                BODY,
            ).groups()
        ]
        for year in (2025, 2026)
    ]
    before, after = (rounded(sum(m) / 3, Decimal("0.001")) for m in months)
    percent = rounded((after / before - 1) * 100, Decimal("0.1"))
    assert (before, after) == (Decimal("317.265"), Decimal("328.746"))
    assert ANNOUNCED["increase", 2026].value == float(percent)


def test_the_wage_index_grew_as_average_wages_did():
    index, now, before = (
        number(value)
        for value in re.search(
            r"index for 2024 \(\$([\d,.]+)\) by the ratio of the average "
            r"wage for 2025 \(\$([\d,.]+)\) to that for 2024 "
            r"\(\$([\d,.]+)\) produces",
            BODY,
        ).groups()
    )
    assert float(index) == report("wage_index")[2024].value
    grown = rounded(index * now / before, Decimal("0.01"))
    assert ANNOUNCED["wage_index", 2025].value == float(grown)


def test_each_place_is_the_page_and_section_with_the_amount():
    first = "[[Page 67380]]" + NOTICE
    pages = dict(
        zip(
            re.findall(r"\[\[Page (\d+)\]\]", first),
            re.split(r"\[\[Page \d+\]\]", first)[1:],
            strict=True,
        )
    )
    for (name, _), amount in ANNOUNCED.items():
        page, section = re.fullmatch(
            r'91 FR (\d+), "(.+)"', amount.place
        ).groups()
        assert f"\n{section}\n" in pages[page]
        text = " ".join(pages[page].rsplit(f"\n{section}\n", 1)[1].split())
        shown = {
            "increase": f"{amount.value} percent",
            "wage_index": f"${amount.value:,.2f}",
        }.get(name, f"${amount.value:,.0f}")
        assert shown in text
        assert "91 FR 67380" in amount.source and "2027" in amount.source
        assert amount.standing == "announced"


def test_the_amounts_cannot_be_changed():
    with pytest.raises(TypeError):
        ANNOUNCED["wage_index", 2025] = ANNOUNCED["taxable_maximum", 2027]
    with pytest.raises(AttributeError):
        ANNOUNCED["wage_index", 2025].value = 0.0


# --- the Trustees' series -----------------------------------------------


def test_the_wage_index_grows_from_the_announced_level():
    """By hand, with the report's 72,025.07, 75,246.70 and 78,286.92.

    75,246.70 / 72,025.07 = 1.0447293, and 72,800.33 times that is 76,056.64.
    78,286.92 / 75,246.70 = 1.0404034, and 76,056.64 times that is 79,129.58.
    """
    index = with_announced(
        "wage_index", report("wage_index"), range(2025, 2028)
    )
    assert index[2025] == ANNOUNCED["wage_index", 2025]
    assert index[2025].value == 72_800.33
    assert index[2026].value == pytest.approx(76_056.64, abs=0.005)
    assert index[2027].value == pytest.approx(79_129.58, abs=0.005)


def test_every_later_year_has_the_reports_own_growth():
    before = report("wage_index")
    after = with_announced("wage_index", before, range(2025, 2101))
    assert len(after) == 76
    for year in range(2026, 2101):
        assert after[year].value / after[year - 1].value == pytest.approx(
            before[year].value / before[year - 1].value, rel=1e-12
        )


def test_a_later_increase_stays_as_the_report_has_it():
    """An increase is growth already: December 2027 keeps its 2.4 percent."""
    increases = report("increase")
    after = with_announced("increase", increases, [2025, 2026, 2027])
    assert [after[year].value for year in after] == [2.8, 3.6, 2.4]
    assert after[2027] is increases[2027]


@pytest.mark.parametrize(
    ("name", "years"),
    [("wage_index", (2023, 2024)), ("increase", (2023, 2024, 2025))],
)
def test_years_before_the_notice_are_the_reports(name, years):
    given = report(name)
    copy = dict(given)
    after = with_announced(name, given, years)
    assert list(after) == list(years)
    assert all(after[year] is given[year] for year in years)
    assert given == copy


def test_the_announced_maximum_follows_those_already_known():
    known = {2026: Amount(184_500.0, "list", "2026", "actual")}
    after = with_announced("taxable_maximum", known, [2026, 2027])
    assert after == {
        2026: known[2026],
        2027: ANNOUNCED["taxable_maximum", 2027],
    }
    # A forecast of the same year gives way to it.
    forecast = known | {2027: Amount(190_200.0, "list", "2027", "projected")}
    assert with_announced("taxable_maximum", forecast, [2026, 2027]) == after


def test_every_figure_says_where_it_stands():
    index = with_announced(
        "wage_index", report("wage_index"), range(2024, 2028)
    )
    assert {year: cell.standing for year, cell in index.items()} == {
        2024: "actual",
        2025: "announced",
        2026: "projected",
        2027: "projected",
    }
    assert "91 FR 67382" in index[2025].place
    # A figure from both says so.
    assert "report" in index[2026].source and "91 FR" in index[2026].source
    assert "VI.G1 2026" in index[2026].place
    assert "91 FR 67382" in index[2026].place


def test_a_year_that_nobody_has_is_refused():
    index, increases = report("wage_index"), report("increase")
    with pytest.raises(LookupError, match="no wage index for 2101"):
        with_announced("wage_index", index, [2100, 2101])
    with pytest.raises(LookupError, match="no increase for 2036"):
        with_announced("increase", increases, [2036])
    with pytest.raises(LookupError, match="no taxable maximum for 2026"):
        with_announced("taxable_maximum", {}, [2026, 2027])
    # Without the report's own 2025 its growth to 2026 isn't known.
    del index[2025]
    assert with_announced("wage_index", index, [2025])[2025].value > 0
    with pytest.raises(LookupError, match="no wage index for 2026.*2025"):
        with_announced("wage_index", index, [2026])


def test_a_later_maximum_is_refused_even_with_a_forecast():
    """One made with the old wage index would be too low."""
    forecast = {
        year: Amount(value, "list", str(year), "projected")
        for year, value in ((2027, 190_200.0), (2028, 198_900.0))
    }
    for given in ({}, forecast):
        with pytest.raises(LookupError, match="no taxable maximum for 2028"):
            with_announced("taxable_maximum", given, [2028])


def test_a_series_that_the_notice_does_not_change_is_refused():
    with pytest.raises(ValueError, match="death_rate"):
        with_announced("death_rate", {}, [2027])
