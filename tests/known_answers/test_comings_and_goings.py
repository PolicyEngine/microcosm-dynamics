"""Births, arrivals and departures, against known answers."""

from collections import Counter
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.ss import benefits, statutory_aime
from populace_dynamics.track_b import gross_benefits as gross
from tests.known_answers import feed

known = feed.known("comings_and_goings.json")

GIRLS = Fraction(20, 41)
PARENTS = ("parent_person_id", "second_parent_person_id")


def _plain(value):
    """A cell of a table, or None if the model doesn't know it."""
    return None if pd.isna(value) else value


def _links(rows):
    """Spouses, parents and children so far, from the words in ``links``."""
    sex = {row["id"]: row["sex"] for row in rows}
    names = ("spouse_person_id", *PARENTS, "married_since")
    out = {number: dict.fromkeys(names) for number in sex}
    for row in rows:
        mine = out[row["id"]]
        for phrase in (row["links"] or "").split(", "):
            match phrase.split():
                case ["husband" | "wife", "of", other]:
                    mine["spouse_person_id"] = int(other)
                case ["married", "to", other, "since", year]:
                    mine["spouse_person_id"] = int(other)
                    mine["married_since"] = int(year)
                    out[int(other)]["married_since"] = int(year)
                case ["child" | "son", "of", *others]:
                    for other in others:
                        if other != "and":
                            father = sex[int(other)] == "male"
                            mine[PARENTS[father]] = int(other)
                case [] | ["mother", "of", _]:
                    # Her son's own row says it.
                    pass
                case _:
                    raise feed.KnownAnswerError(f"can't read {phrase!r}")
    so_far = Counter(row["parent_person_id"] for row in out.values())
    for number, row in out.items():
        row["parity"] = so_far[number] if sex[number] == "female" else None
    return out


def _finished(year, rows, links, **more):
    """Rows of a case as people of the open run, on 31 December."""
    columns = {
        "person_id": [row["id"] for row in rows],
        "sex": [row["sex"] for row in rows],
        "birth_year": [feed.year_and_month(row["born"])[0] for row in rows],
        "marital_status": [
            (
                "never_married"
                if links[row["id"]]["spouse_person_id"] is None
                else "married"
            )
            for row in rows
        ],
    }
    for name in next(iter(links.values())):
        columns[name] = [links[row["id"]][name] for row in rows]
    return feed.people(year, columns | more, feed.OPEN_COLUMNS)


def _women(year, count, born, sex="female", **more):
    """So many single people of one birth year, without children so far."""
    columns = {
        "sex": sex,
        "birth_year": [born] * count,
        "parity": 0 if sex == "female" else None,
    }
    return feed.people(year, columns | more, feed.OPEN_COLUMNS)


def _nobody(year):
    """An empty book."""
    return feed.people(year, {"sex": [], "birth_year": []}, feed.OPEN_COLUMNS)


def _by_age_reached(rates):
    """Rates by age as rates by the age that a woman reaches in a year.

    Birthdays spread over the year, so she lives half of it at each of the
    two ages. The open run's birth step reads its table that way.
    """
    ages = {age for lived in rates for age in (lived, lived + 1)}
    return {
        age: (rates.get(age - 1, 0) + rates.get(age, 0)) / 2 for age in ages
    }


def _births_at(rates):
    """A birth table with rates by age alone."""
    return feed.birth_table(lambda age, children, decade: rates.get(age, 0))


# -- 5.1 --------------------------------------------------------------------
class Village:
    """Case 5.1: its people, its rates of 1, and its books."""

    def __init__(self, case):
        self.case = case
        self.rows = feed.rows(
            case["people"],
            "id",
            "name",
            "sex",
            "born",
            "weight",
            "household",
            "links",
            "here_from",
            "leaves_on",
        )
        self.links = _links(self.rows)
        self.names = {row["id"]: row["name"] for row in self.rows}
        self.leaving = {}
        self.arriving = {}
        for row in self.rows:
            if row["leaves_on"]:
                year = feed.year_and_month(row["leaves_on"])[0]
                self.leaving.setdefault(year, set()).add(row["household"])
            if row["here_from"] != "start":
                year = feed.year_and_month(row["here_from"])[0]
                self.arriving.setdefault(year, []).append(row)
        one = case["tables"]["births_as_a_table_without_years"]
        cells = {tuple(cell) for cell in one["rate_1_at"]}
        self.births = feed.birth_table(lambda *cell: cell in cells)
        self.deaths = feed.deaths_by(
            {
                "sex": row["sex"],
                "year": row["year"],
                "ages": [row["from_age"], row["to_age"]],
                "q": 1,
            }
            for row in feed.rows(case["tables"]["death_chance_1"])
        )

    def finished(self, year, rows):
        return _finished(
            year,
            rows,
            self.links,
            weight=[row["weight"] for row in rows],
            household_id=[row["household"] for row in rows],
        )

    def start(self):
        rows = [row for row in self.rows if row["here_from"] == "start"]
        return self.finished(2025, rows)

    def leave(self, frame, context):
        """Whole households leave, with a chance of 1 in their year."""
        gone = self.leaving.get(context.year, set())
        return frame["household_id"].isin(gone).to_numpy(dtype=float)

    def run(self, start, first, last, **arrivals):
        return feed.open_run(
            start,
            first,
            last,
            births=self.births,
            deaths=self.deaths,
            leaving=self.leave,
            **arrivals,
        )

    def in_one_piece(self, last=2035):
        """The run with everybody who arrives as a finished row."""
        entries = {
            year: self.finished(year - 1, rows)
            for year, rows in self.arriving.items()
        }
        return self.run(self.start(), 2026, last, arrivals=entries)

    def books(self, *runs):
        """The table of the case, from the ledger and the years' ends."""
        kinds = ("births", "deaths", "arrivals", "departures")
        first = runs[0].slices[2025]
        table = {"start": [None] * 4 + [len(first), first["weight"].sum()]}
        for run in runs:
            for year in run.years:
                alive = run.slices[year]
                table[year] = [
                    *(len(run.flows(kind, year)) for kind in kinds),
                    len(alive),
                    alive["weight"].sum(),
                ]
        table["sum"] = [
            sum(len(run.flows(kind)) for run in runs) for kind in kinds
        ] + [None, None]
        return table

    def expected_books(self):
        rows = self.case["expected"]["books"]["rows"]
        return {row[0]: row[1:] for row in rows}

    def parents(self, run):
        """The parents' names of each year's children born in the run."""
        out = {}
        for event in run.flows("births"):
            child = run.slices[event.year].set_index("person_id")
            pair = child.loc[event.person_id, list(PARENTS)]
            out[str(event.year)] = [
                self.names.get(_plain(number)) for number in pair
            ]
        return out


@pytest.fixture(scope="module")
def village():
    return Village(known.cases["5.1"])


@pytest.fixture(scope="module")
def village_run(village):
    return village.in_one_piece()


def _ways_in(runs):
    """Every number with its way into the book, once for each time."""
    start = runs[0].slices[2025]["person_id"].tolist()
    flows = [
        event.person_id
        for run in runs
        for kind in ("births", "arrivals")
        for event in run.flows(kind)
    ]
    return start + flows


@known("5.1a")
def test_the_books_of_the_village(case, check, village, village_run):
    run, expected = village_run, case["expected"]
    assert feed.near(village.books(run), village.expected_books())
    assert village.parents(run) == expected["parents"]
    born = {event.person_id: event.year for event in run.flows("births")}
    left = [
        village.names.get(number, f"born in {born.get(number)}")
        for number in sorted(run.slices[2035]["person_id"])
    ]
    assert left == "Hal Ian Joy Kim Lee".split() + [
        "born in 2033",
        "born in 2035",
    ]
    ways_in = _ways_in([run])
    assert len(ways_in) == len(set(ways_in)) == expected["different_people"]
    ways_out = [
        event.person_id
        for kind in ("deaths", "departures")
        for event in run.flows(kind)
    ]
    assert len(ways_out) == len(set(ways_out))
    lee = next(row["id"] for row in village.rows if row["name"] == "Lee")
    assert lee in {event.person_id for event in run.flows("arrivals", 2028)}
    assert lee not in born


@known("5.1b")
def test_the_widow_of_the_village(case, check, village, village_run):
    assert case["expected"]["Bea"] == "a widow from 2026"
    bea = next(row["id"] for row in village.rows if row["name"] == "Bea")
    got = {}
    for year in village_run.years:
        alive = village_run.slices[year].set_index("person_id")
        if bea in alive.index:
            row = alive.loc[bea]
            got[year] = [row["marital_status"], _plain(row["widowhood_year"])]
    assert feed.near(got, dict.fromkeys(range(2026, 2031), ["widowed", 2026]))


@known("5.1c")
def test_the_village_after_a_restart(case, check, village):
    begun = village.in_one_piece(2032)
    again = village.run(feed.saved(begun), 2033, 2035)
    assert feed.near(village.books(begun, again), village.expected_books())
    numbers = _ways_in([begun, again])
    twice = [number for number, n in Counter(numbers).items() if n > 1]
    assert feed.near(twice, [])
    assert feed.near(len(set(numbers)), case["expected"]["different_people"])


@known("5.1d")
def test_the_village_with_arrivals_from_donors(case, check, village):
    builders = [
        feed.donors(
            village.finished(year - 1, rows),
            {year: sum(row["weight"] for row in rows)},
        )
        for year, rows in village.arriving.items()
    ]
    run = village.run(village.start(), 2026, 2035, builders=builders)
    # The builder gives new numbers and says which donor each came from.
    told = {}
    for alive in run.slices.values():
        if "donor_person_id" in alive:
            came = alive.loc[alive["donor_person_id"].notna()]
            told |= dict(
                zip(came["person_id"], came["donor_person_id"], strict=True)
            )
    names = {number: village.names[donor] for number, donor in told.items()}
    start = {
        row["id"]: row["name"]
        for row in village.rows
        if row["here_from"] == "start"
    }
    village = Village(case)
    village.names = start | names
    got = village.parents(run)
    years = ("2033", "2035")
    assert feed.near(
        {year: got.get(year) for year in years},
        {year: case["expected"]["parents"][year] for year in years},
    )


# -- 5.2 --------------------------------------------------------------------
def _whole(numbers):
    """Whole numbers with the same running total, to the nearest one."""
    return np.diff(np.round(np.cumsum([0, *numbers]))).astype(int)


@pytest.fixture(scope="module")
def generations():
    """Case 5.2 at a tenth of the size: births of twenty years at a time."""
    case = known.cases["5.2"]
    tables, smaller = case["tables"], case["size"]["divide_by"]
    assert tables["deaths"] == "none before 90, all at 90"
    assert Fraction(tables["girls_among_births"]) == GIRLS
    cohorts = range(1966, 2026)
    growth = {
        "steady": [1.0] * 60,
        "doubling": [2 ** ((born - 2025) / 20) for born in cohorts],
    }
    out = {}
    for form, by_cohort in growth.items():
        born, sexes = [], []
        for sex, number in (("female", 240), ("male", 252)):
            counts = _whole([number / smaller * size for size in by_cohort])
            sexes += [sex] * int(counts.sum())
            born += np.repeat(cohorts, counts).tolist()
        rate = tables["births_per_1000_women_at_20_to_39"][form] / 1000
        start = feed.people(
            2025,
            {
                "sex": sexes,
                "birth_year": born,
                "parity": [0 if sex == "female" else None for sex in sexes],
            },
            feed.OPEN_COLUMNS,
        )
        periods = case["expected"][form]["births"]
        last = max(int(period.split("-")[1]) for period in periods)
        run = feed.open_run(
            start,
            2026,
            last,
            births=_births_at(
                _by_age_reached(dict.fromkeys(range(20, 40), rate))
            ),
            girls=GIRLS,
            deaths=feed.deaths_by(
                [{"sex": "both", "year": "all", "ages": [90, 120], "q": 1}]
            ),
        )
        by_year = Counter(event.year for event in run.flows("births"))
        out[form] = {}
        for period in periods:
            first, end = map(int, period.split("-"))
            out[form][period] = sum(by_year[y] for y in range(first, end + 1))
    return out


def _compare_generations(case, got, wanted):
    """Births of the periods that ``wanted`` picks, in both forms."""
    picked, expected, tolerance = {}, {}, {}
    for form, births in got.items():
        periods = [period for period in births if wanted(period)]
        picked[form] = {period: births[period] for period in periods}
        expected[form] = {
            period: case["expected"][form]["births"][period]
            for period in periods
        }
        tolerance[form] = case["tolerance"][form]
    return feed.near(picked, expected, tolerance, case["size"]["divide_by"])


@known("5.2a")
def test_births_to_the_women_of_the_start(case, check, generations):
    assert _compare_generations(
        case, generations, lambda period: period == "2026-2045"
    )


@known("5.2b")
def test_births_to_the_next_generations(case, check, generations):
    assert _compare_generations(
        case, generations, lambda period: period != "2026-2045"
    )


# -- 5.3 --------------------------------------------------------------------
@pytest.fixture(scope="module")
def three_generations():
    """Case 5.3: a row for each birth, with what its mother is."""
    case = known.cases["5.3"]
    (group,) = case["people"]["groups"]
    assert group["born"] == "1 January 2006"
    first, last = case["tables"]["years"]
    rate = case["tables"]["births_per_1000_women_at_20"] / 1000
    # Born on 1 January, so she is 20 in the whole of the year.
    run = feed.open_run(
        _women(first - 1, group["count"], 2006),
        first,
        last,
        births=_births_at({20: rate}),
        girls=GIRLS,
    )
    births = []
    for year in run.years:
        alive = run.slices[year].set_index("person_id")
        children = alive.loc[
            [event.person_id for event in run.flows("births", year)]
        ]
        mothers = children["parent_person_id"].astype("int64").to_numpy()
        born = alive.loc[mothers, "birth_year"].astype("int64").to_numpy()
        births.append(
            pd.DataFrame(
                {
                    "year": year,
                    "girl": (children["sex"] == "female").to_numpy(),
                    "founder": mothers <= group["count"],
                    "mothers_age": year - born,
                }
            )
        )
    return pd.concat(births, ignore_index=True)


@known("5.3a")
def test_children_of_the_founders(case, check, three_generations):
    births = three_generations
    first = births.loc[births["year"] == 2026]
    got = {
        "children_2026": len(first),
        "daughters_2026": int(first["girl"].sum()),
        "births_2027_to_2045_and_2048": int(
            births["year"].between(2027, 2045).sum()
        ),
    }
    assert feed.near(
        got,
        {name: case["expected"][name] for name in got},
        case["tolerance"],
        case["size"]["divide_by"],
    )
    assert first["founder"].all()
    assert (first["mothers_age"] == 20).all()


@known("5.3b")
def test_grandchildren_of_the_founders(case, check, three_generations):
    births = three_generations
    grandchildren = births.loc[births["year"].isin([2046, 2047])]
    got = {
        "births_2046_and_2047": len(grandchildren),
        "births_2027_to_2045_and_2048": int((births["year"] == 2048).sum()),
    }
    assert feed.near(
        got,
        {name: case["expected"][name] for name in got},
        case["tolerance"],
        case["size"]["divide_by"],
    )
    assert not grandchildren["founder"].any()
    # A daughter of 2026 reaches 20 in 2046 and is 20 until 2047.
    assert grandchildren["mothers_age"].isin([20, 21]).all()


# -- 5.4 --------------------------------------------------------------------
def _expected_5_4(case, group):
    """Births and tolerances of a group in 2026 and 2027."""
    return [
        next(
            [row["2026"], row["2027"]]
            for row in (
                {str(name): value for name, value in given.items()}
                for given in feed.rows(case[part]["births"])
            )
            if row["group"] == group
        )
        for part in ("expected", "tolerance")
    ]


def _count_5_4(case, group):
    rows = feed.rows(case["people"], "group", "count", "born", "here")
    (row,) = (row for row in rows if row["group"] == group)
    assert row["born"] == "evenly over 1996"
    return row["count"]


def _births_by_year(run, years=(2026, 2027)):
    return [len(run.flows("births", year)) for year in years]


@pytest.fixture(scope="module")
def half_a_year_here():
    """Groups D and E, who arrive and who leave on 1 July 2026."""
    case = known.cases["5.4"]
    text = case["tables"]["births_per_1000_women"]["D and E"]
    assert text == "500 at each age from 28 to 33"
    births = _births_at(_by_age_reached(dict.fromkeys(range(28, 34), 0.5)))
    arrive = feed.open_run(
        _nobody(2025),
        2026,
        2028,
        births=births,
        arrivals={2026: _women(2025, _count_5_4(case, "D"), 1996)},
    )
    leave = feed.open_run(
        _women(2025, _count_5_4(case, "E"), 1996),
        2026,
        2028,
        births=births,
        leaving=lambda frame, context: [float(context.year == 2026)]
        * len(frame),
    )
    return {"D": arrive, "E": leave}


@known("5.4a")
def test_births_in_the_year_of_arrival(case, check, half_a_year_here):
    expected, tolerance = _expected_5_4(case, "D")
    got = _births_by_year(half_a_year_here["D"])
    assert feed.near(got[0], expected[0], tolerance[0])


@known("5.4b")
def test_births_by_the_age_reached_in_the_year(case, check):
    text = case["tables"]["births_per_1000_women"]["A, B and C"]
    assert text == "500 at 30"
    table = _by_age_reached({30: 0.5})
    assert table == {30: 0.25, 31: 0.25}
    run = feed.open_run(
        _women(2025, _count_5_4(case, "C"), 1996),
        2026,
        2028,
        births=_births_at(table),
    )
    expected, tolerance = _expected_5_4(case, "C")
    assert feed.near(_births_by_year(run), expected, tolerance)
    assert len(run.flows("births", 2028)) == case["expected"]["A_B_C_in_2028"]


@known("5.4b.b")
def test_births_at_published_rates(case, check):
    count = _count_5_4(case, "C")
    run = feed.closed_run(
        feed.people(2025, {"sex": "female", "birth_year": [1996] * count}),
        2028,
        births=dict.fromkeys(range(14, 50), 0.0) | {30: 0.5},
    )
    size = {year: len(alive) for year, alive in run.slices.items()}
    got = [size[year] - size[year - 1] for year in run.years]
    expected, tolerance = _expected_5_4(case, "C")
    expected.append(case["expected"]["A_B_C_in_2028"])
    assert feed.near(got, expected, [*tolerance, 0])


@known("5.4c")
def test_births_in_the_year_of_leaving(case, check, half_a_year_here):
    expected, tolerance = _expected_5_4(case, "E")
    got = _births_by_year(half_a_year_here["E"])
    assert feed.near(got[0], expected[0], tolerance[0])


@known("5.4d")
def test_births_in_the_next_year(case, check, half_a_year_here):
    for group in check["only"]:
        expected, tolerance = _expected_5_4(case, group)
        got = _births_by_year(half_a_year_here[group])
        assert feed.near(got[1], expected[1], tolerance[1], at=group)
    gone = case["expected"]["nobody_of_E_left"]
    assert half_a_year_here["E"].slices[gone].empty


# -- 5.5 --------------------------------------------------------------------
@known("5.5a")
def test_a_newborn_faces_the_first_year_once(case, check):
    (group,) = case["people"]["groups"]
    risk = case["tables"]["death_chance_before_the_first_birthday"]
    run = feed.open_run(
        _women(2025, group["count"], 1995),
        2026,
        2030,
        # A first child for certain, and no other.
        births=feed.birth_table(
            lambda age, children, decade: 28 <= age <= 33 and children == 0
        ),
        deaths=feed.deaths_by(
            [{"sex": "both", "year": "all", "ages": [0, 0], "q": risk}]
        ),
    )
    births = {event.person_id for event in run.flows("births")}
    assert len(births) == len(run.flows("births", 2026))
    children = {
        year: births & set(run.slices[year]["person_id"])
        for year in range(2027, 2031)
    }
    got = {"births_2026": len(births), "children_alive": len(children[2027])}
    expected = {
        "births_2026": case["expected"]["births_2026"],
        "children_alive": case["expected"]["children_alive"]["2027"],
    }
    assert feed.near(
        got, expected, case["tolerance"], case["size"]["divide_by"]
    )
    assert all(alive == children[2027] for alive in children.values())
    died = sum(
        event.person_id in births
        for year in (2026, 2027)
        for event in run.flows("deaths", year)
    )
    assert len(births) - died == len(children[2027])


# -- 5.6 --------------------------------------------------------------------
def _family_5_6(case):
    rows = feed.rows(
        case["people"], "id", "name", "sex", "born", "links", "pay_here"
    )
    return _finished(2026, rows, _links(rows), household_id=1)


def _books_5_6(run):
    """The family's year of arrival, by the donors' or the case's numbers."""
    alive = run.slices[2027]
    came = {event.person_id for event in run.flows("arrivals", 2027)}
    family = alive.loc[alive["person_id"].isin(came)].sort_values("person_id")
    number = family["person_id"].tolist()
    if "donor_person_id" in family:
        number = family["donor_person_id"].tolist()
    known_as = dict(zip(family["person_id"], number, strict=True))
    links = {}
    for name in ("spouse_person_id", *PARENTS):
        links[name] = [
            known_as.get(_plain(link), _plain(link)) for link in family[name]
        ]
    return {
        "arrivals": len(came),
        "families": family["household_id"].nunique(),
        "ages_on_31_december": family["age"].tolist(),
        "married_since": [_plain(y) for y in family["married_since"]][:2],
        "marital_status": [_plain(s) for s in family["marital_status"]][:2],
    } | links


def _expected_5_6(case):
    given = case["expected"]["books_2027"]
    return {
        "arrivals": given["arrivals"],
        "families": given["families"],
        "ages_on_31_december": given["ages_on_31_december"],
        "married_since": [given["married_since"]] * 2,
        "marital_status": ["married"] * 2,
        "spouse_person_id": [2, 1, None, None],
        "parent_person_id": [None, None, 2, 2],
        "second_parent_person_id": [None, None, 1, 1],
    }


@known("5.6a")
def test_a_family_arrives_as_finished_rows(case, check):
    run = feed.open_run(
        _nobody(2026), 2027, 2027, arrivals={2027: _family_5_6(case)}
    )
    assert feed.near(_books_5_6(run), _expected_5_6(case))


@known("5.6b")
def test_a_family_arrives_from_donors(case, check):
    run = feed.open_run(
        _nobody(2026),
        2027,
        2027,
        builders=[feed.donors(_family_5_6(case), {2027: 4})],
    )
    assert feed.near(_books_5_6(run), _expected_5_6(case))


@pytest.fixture(scope="module")
def flat():
    """The wage tables that the cases share, with no increases."""
    given = known.shared["wage_tables"]
    params = feed.parameters(given["wage_index"], given["taxable_maximum"])
    return feed.law(params, feed.increases({}, after=given["increases"]))


@known("5.6c")
def test_years_abroad_count_in_the_average(case, check, flat):
    params = flat.params
    (row,) = (r for r in feed.rows(case["people"]) if r["name"] == "Omar")
    text = "30,000 in 2027, 60,000 a year 2028 to 2048"
    assert row["pay_here"] == text
    pay = {2027: 30_000} | dict.fromkeys(range(2028, 2049), 60_000)
    born = feed.year_and_month(row["born"])[0]
    average = statutory_aime.aime(pay, born, params)
    got = {
        "average": average,
        "pia": benefits.pia(average, born + 62, params),
        "bend_points_2049": params.bend_points(2049),
    }
    assert feed.near(got, {name: case["expected"][name] for name in got})


# -- 5.7 --------------------------------------------------------------------
@known("5.7a")
def test_a_control_total_of_people(case, check):
    kinds = feed.rows(case["people"], "kind", "members")
    assert kinds == [
        {"kind": "X", "members": "a man born 2000"},
        {
            "kind": "Y",
            "members": "a man born 1995, his wife born 1997, "
            "their child born 2021",
        },
        {"kind": "Z", "members": "a man born 1985 and his wife born 1987"},
    ]
    pool = feed.people(
        2026,
        {
            "sex": ["male", "male", "female", "female", "male", "female"],
            "birth_year": [2000, 1995, 1997, 2021, 1985, 1987],
            "marital_status": [
                "never_married",
                "married",
                "married",
                "never_married",
                "married",
                "married",
            ],
            "spouse_person_id": [None, 3, 2, None, 6, 5],
            "parent_person_id": [None, None, None, 3, None, None],
            "second_parent_person_id": [None, None, None, 2, None, None],
            "household_id": [1, 2, 2, 2, 3, 3],
            "parity": [None, None, 1, 0, None, 0],
        },
        feed.OPEN_COLUMNS,
    )
    controls = {
        row["year"]: row["people"]
        for row in feed.rows(case["tables"]["controls"])
    }
    run = feed.open_run(
        _nobody(2026),
        min(controls),
        max(controls),
        builders=[feed.donors(pool, controls)],
    )
    names = ("people_arriving", "people_at_the_end")
    got = {
        year: [
            sum(event.weight for event in run.flows("arrivals", year)),
            run.slices[year]["weight"].sum(),
        ]
        for year in run.years
    }
    expected = {
        row["year"]: [row[name] for name in names]
        for row in feed.rows(case["expected"]["families"])
    }
    assert feed.near(got, expected, case["tolerance"]["families"])


# -- 5.8 --------------------------------------------------------------------
def _men_who_come(case, years):
    """A thousand single men, new numbers each year."""
    text = "1,000 single men born 1 July 1995, on 1 July of each year"
    assert case["people"]["arrive"].startswith(text)
    return {
        year: _women(
            year - 1,
            1_000,
            1995,
            sex="male",
            person_id=[10_000 * (year - 2020) + i for i in range(1_000)],
            foreign_born=True,
        )
        for year in years
    }


@known("5.8a")
def test_a_thousand_come_and_250_go(case, check):
    years = range(2026, 2036)
    text = "250 of those present on 1 January, on 1 July of each year"
    assert case["people"]["leave"] == text
    assert case["people"]["start"] == "2,000 single men born 1 July 1990"
    share = case["tables"]["entry_year_exit_share"]
    run = feed.open_run(
        _women(2025, 2_000, 1990, sex="male"),
        2026,
        2035,
        arrivals=_men_who_come(case, years),
        leaving=feed.leaving_at_a_total(dict.fromkeys(years, 250), share),
    )
    table = {
        row["count"]: {str(name): value for name, value in row.items()}
        for row in feed.rows(case["expected"]["by_year"])
    }
    arrivals = {year: len(run.flows("arrivals", year)) for year in years}
    assert feed.near(arrivals, dict.fromkeys(years, table["arrivals"]["2026"]))
    assert sum(arrivals.values()) == table["arrivals"]["ten years"]
    assert len(set(_ways_in([run]))) == case["expected"]["different_people"]
    for year in years:
        # The books close with what the ledger says of the year.
        change = arrivals[year] - len(run.flows("departures", year))
        size = len(run.slices[year - 1])
        assert len(run.slices[year]) == size + change
        # Nobody leaves in the year of arrival.
        came = {event.person_id for event in run.flows("arrivals", year)}
        gone = {event.person_id for event in run.flows("departures", year)}
        assert came.isdisjoint(gone)
    assert feed.near(
        len(run.slices[2035]),
        table["people_at_the_end"]["2035"],
        case["tolerance"]["people_2035_if_departures_are_drawn"],
    )


@known("5.8b")
def test_a_thousand_come_and_one_in_ten_goes(case, check):
    key = "with_a_chance_of_0.1_and_an_empty_start"
    run = feed.open_run(
        _nobody(2025),
        2026,
        2035,
        arrivals=_men_who_come(case, range(2026, 2036)),
        leaving=feed.spared_on_arrival(0.1),
    )
    expected = case["expected"][key]
    assert feed.near(
        {year: len(run.slices[int(year)]) for year in expected},
        expected,
        case["tolerance"][key],
        case["size"]["divide_by"],
    )


# -- 5.10 -------------------------------------------------------------------
def _family_5_10(average, pia, *children):
    """Tess, and children from the month after birth to the one before 18."""
    first_benefit = "2030-12"
    return {
        "records": {
            "columns": feed.RECORD,
            "rows": [
                [
                    "Tess",
                    "disability",
                    first_benefit,
                    None,
                    pia,
                    2030,
                    2000,
                    0,
                    0,
                    average,
                    None,
                ]
            ],
        },
        "beneficiaries": {
            "columns": feed.ROW,
            "rows": [
                [name, "Tess", "child", first, last, 0, None, None]
                for name, first, last in children
            ],
        },
    }


@known("5.10a")
def test_children_of_a_disabled_worker(case, check, flat):
    params, expected = flat.params, case["expected"]
    pay = dict.fromkeys(range(2022, 2030), 36_000)
    average = statutory_aime.aime(pay, 2000, params, disability_year=2030)
    pia = benefits.pia(average, 2030, params)
    assert feed.near(average, expected["average"])
    assert feed.near(pia, expected["pia"])
    assert feed.near(
        gross.disability_family_maximum(Fraction(str(pia)), average),
        expected["family_maximum"],
    )
    first = ("first child", expected["first_month"], expected["last_month"])
    # Born in March 2035, so the first whole month of life is April.
    second = ("second child", "2035-04", "2053-02")
    one = _family_5_10(average, pia, first)
    two = _family_5_10(average, pia, first, second)
    paid = {
        payment.person: payment.dollars
        for payment in feed.family_month(two, "2035-04", flat)
    }
    each = expected["child_a_month"]["two, each from 2035-04"]
    alone = expected["Tess_a_month_from_2030_12"]
    assert feed.near(
        paid, {"Tess": alone, "first child": each, "second child": each}
    )
    (before,) = feed.family_month(one, "2030-12", flat)
    assert feed.near(before.dollars, alone)
    got = {"Tess": [], "children": []}
    for family, year in (
        (one, 2032),
        (one, 2033),
        (one, 2034),
        (one, 2035),
        (two, 2035),
    ):
        sums = feed.family_sums(family, feed.months_of(year), flat, "person")
        got["Tess"].append(sums.pop("Tess"))
        got["children"].append(sum(sums.values()))
    for row in expected["by_year"]["rows"]:
        assert feed.near(got[row[0]], row[1:], at=row[0])
    months = [
        payment.dollars
        for month in feed.months("2032-01", "2050-12")
        for payment in feed.family_month(one, month, flat)
        if payment.person == "first child"
    ]
    assert set(months) == {expected["child_a_month"]["one"]}
    assert feed.near(len(months), expected["first_child_months"])
    assert feed.near(sum(months), expected["first_child_all"])


test_the_rest = known.the_rest()
