"""Deaths, chances of death and survivors, against known answers."""

import math

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.steps import AgeSexMortalityModel
from tests.known_answers import feed

known = feed.known("deaths.json")

#: The last 31 December before the first projected year, as ``shared`` says.
START = 2025
#: A step that draws births, with nobody to give birth.
NO_BIRTHS = dict.fromkeys(range(14, 50), 0.0)


# -- 1.1 --------------------------------------------------------------------
def _twenty(case, year=START, only=None):
    """The case's people. A run has no place for a former spouse or parents."""
    rows = feed.rows(
        case["people"],
        "id",
        "sex",
        "born",
        "status",
        "spouse",
        "former_spouse",
        "parents",
        "widowed_in",
    )
    rows = [row for row in rows if only is None or row["id"] in only]
    names = {
        "person_id": "id",
        "sex": "sex",
        "birth_year": "born",
        "marital_status": "status",
        "spouse_person_id": "spouse",
        "widowhood_year": "widowed_in",
    }
    columns = {
        name: [row[given] for row in rows] for name, given in names.items()
    }
    return feed.people(year, columns)


def _widowed_in(since, year):
    """Those of the widowed whose spouse died in the year."""
    return sorted(since.index[since.eq(year).to_numpy(dtype=bool)].tolist())


def _compare_twenty(case, run, at_the_start=None):
    """The table by year, and everybody whom the case names."""
    expected = case["expected"]
    status = ("widowed", "married", "divorced", "never_married")
    counts = {name: {} for name in ("deaths", "alive", *status)}
    counts["newly_widowed_alive"] = {}
    wives = {}
    linked_to_the_dead = 0
    for year, alive in run.slices.items():
        counts["alive"][year] = len(alive)
        for name in status:
            counts[name][year] = int((alive["marital_status"] == name).sum())
        widowed = alive.loc[alive["marital_status"] == "widowed"]
        wives[year] = widowed.set_index("person_id")["widowhood_year"]
        married = alive.loc[alive["marital_status"] == "married"]
        spouse = married["spouse_person_id"]
        linked_to_the_dead += int((~spouse.isin(alive["person_id"])).sum())
        if year in run.deaths:
            counts["deaths"][year] = len(run.deaths[year])
            new = _widowed_in(wives[year], year)
            counts["newly_widowed_alive"][year] = len(new)
    table = {}
    for row in feed.rows(expected["by_year"]):
        name = row.pop("count")
        table[name] = {y: n for y, n in row.items() if n is not None}
        if at_the_start and START in table[name]:
            table[name][START] = at_the_start[name]
    last = run.slices[2030]
    divorced = last.loc[last["marital_status"] == "divorced"]
    # A widow's benefit needs the link to her late husband. For whoever
    # was widowed before the start, neither the case nor a run has one.
    spouses = {row["id"]: row["spouse"] for row in feed.rows(case["people"])}
    widowed = last.loc[last["marital_status"] == "widowed"]
    late = {
        person: None if pd.isna(spouse) else int(spouse)
        for person, spouse in zip(
            widowed["person_id"], widowed["late_spouse_person_id"], strict=True
        )
    }
    got = {
        "by_year": counts,
        "die": {
            year: sorted(run.deaths[int(year)]["person_id"].tolist())
            for year in expected["die"]
        },
        "newly_widowed_alive": {
            year: _widowed_in(wives[int(year)], int(year))
            for year in expected["newly_widowed_alive"]
        },
        "widowhood_year_in_2030": {
            str(person): year for person, year in wives[2030].items()
        },
        "still_divorced_in_2030": divorced["person_id"].tolist(),
        "current_marriages_to_a_dead_person": linked_to_the_dead,
        "among_the_living_widowed": [
            person
            for person in expected["never_among_the_living_widowed"]
            if any(person in by_year.index for by_year in wives.values())
        ],
    }
    wanted = {name: expected[name] for name in got if name in expected}
    wanted |= {"by_year": table, "among_the_living_widowed": []}
    got["late_spouses_in_2030"] = late
    wanted["late_spouses_in_2030"] = {
        int(person): spouses[int(person)]
        for person in expected["widowhood_year_in_2030"]
    }
    return feed.near(got, wanted)


def _deaths_1_1(case):
    assert case["tables"]["q_elsewhere"] == 0
    return feed.deaths_by(case["tables"]["q"])


@known("1.1a")
def test_twenty_people_and_certain_deaths(case, check):
    run = feed.closed_run(_twenty(case), 2030, deaths=_deaths_1_1(case))
    assert _compare_twenty(case, run)


@known("1.1b")
def test_widows_in_a_run_with_a_birth_step(case, check):
    run = feed.closed_run(
        _twenty(case), 2030, deaths=_deaths_1_1(case), births=NO_BIRTHS
    )
    assert _compare_twenty(case, run)


@known("1.1c")
def test_widows_among_those_who_arrived(case, check):
    families = case["expected"]["families_arrive"]
    everybody = {row["id"] for row in feed.rows(case["people"])}
    year = families["arrive_in"]
    run = feed.closed_run(
        _twenty(case, only=everybody - set(families["ids"])),
        2030,
        deaths=_deaths_1_1(case),
        arrivals={year: _twenty(case, year - 1, families["ids"])},
    )
    assert _compare_twenty(case, run, families["at_the_start"])


# -- 1.2 --------------------------------------------------------------------
@known("1.2a")
def test_dying_starts_at_the_seventieth_birthday(case, check):
    smaller = case["size"]["divide_by"]
    sexes, born = [], []
    for group in case["people"]["groups"]:
        sexes += [group["sex"]] * (group["count"] // smaller)
        born += [group["born"]] * (group["count"] // smaller)
    assert len(born) == case["size"]["use"]
    run = feed.closed_run(
        feed.people(START, {"sex": sexes, "birth_year": born}),
        2034,
        deaths=feed.deaths_by(case["tables"]["q"]),
    )
    expected = case["expected"]["alive"]
    got = {year: len(run.slices[int(year)]) for year in expected}
    assert feed.near(got, expected, case["tolerance"]["alive"], smaller)


# -- 1.3 --------------------------------------------------------------------
def _families(case, count):
    """Husbands, then wives, then daughters, each in the families' order."""
    (group,) = case["people"]["groups"]
    husband, wife, daughter = feed.rows(group["members"])
    families = np.arange(1, count + 1)
    columns = {
        "sex": [],
        "birth_year": [],
        "marital_status": [],
        "spouse_person_id": [],
    }
    for member, spouse in (
        (husband, families + count),
        (wife, families),
        (daughter, [None] * count),
    ):
        columns["sex"] += [member["sex"]] * count
        columns["birth_year"] += [member["born"]] * count
        columns["marital_status"] += [member["status"]] * count
        columns["spouse_person_id"] += list(spouse)
    return feed.people(START, columns)


def _couples(run, count):
    """Counts of couples and of the widowed, and the rules for every run."""
    names = (
        "couples_intact widows widowers neither_alive"
        " newly_widowed_women newly_widowed_men"
    ).split()
    got = {name: [] for name in names}
    broken = []
    ever = {}
    before = np.zeros(count, dtype=bool)
    for year in run.years:
        now = run.slices[year].set_index("person_id")
        ids = np.arange(1, 3 * count + 1)
        alive = np.isin(ids, now.index)
        now = now.reindex(ids)
        him, her, girl = np.split(ids - 1, 3)
        state = now["marital_status"].astype(object)
        widowed = (state == "widowed").to_numpy(dtype=bool)
        spouse = now["spouse_person_id"].fillna(0).to_numpy(dtype=np.int64)
        linked = spouse == np.concatenate([her + 1, him + 1, girl * 0 - 1])
        together = linked & (state == "married").to_numpy(dtype=bool)
        since = now["widowhood_year"].fillna(0).to_numpy(dtype=np.int64)
        got["couples_intact"].append((together[him] & together[her]).sum())
        got["widows"].append(widowed[her].sum())
        got["widowers"].append(widowed[him].sum())
        got["neither_alive"].append((~alive[him] & ~alive[her]).sum())
        got["newly_widowed_women"].append((since[her] == year).sum())
        got["newly_widowed_men"].append((since[him] == year).sum())
        # Exact in every run. First, each couple is in one of four states.
        if sum(got[name][-1] for name in names[:4]) != count:
            broken.append(f"{year}: couples don't add up")
        # Widows are those of last year, and the new ones, less who died.
        died = (before & ~alive[her]).sum()
        new = got["newly_widowed_women"][-1]
        if got["widows"][-1] != before.sum() + new - died:
            broken.append(f"{year}: widows don't add up")
        before = widowed[her]
        # Nobody is widowed twice.
        for person in ids[since > 0]:
            first = since[person - 1]
            if ever.setdefault(person, first) != first:
                broken.append(f"{year}: {person} is widowed again")
        # The daughters see the same, and none of them dies.
        one = (~alive[him] & alive[her]).sum(), (
            alive[him] & ~alive[her]
        ).sum()
        if one != (got["widows"][-1], got["widowers"][-1]):
            broken.append(f"{year}: daughters count other widows")
        if not alive[girl].all():
            broken.append(f"{year}: a daughter died")
    return got, broken


def _compare_couples(case, births):
    count = case["size"]["use"]
    run = feed.closed_run(
        _families(case, count),
        case["expected"]["years"][-1],
        deaths=feed.deaths_by(case["tables"]["q"]),
        births=births,
    )
    got, broken = _couples(run, count)
    assert broken == []
    expected = {name: case["expected"][name] for name in got}
    return feed.near(
        got, expected, case["tolerance"], case["size"]["divide_by"]
    )


@known("1.3a")
def test_couples_at_constant_rates(case, check):
    assert _compare_couples(case, None)


@known("1.3b")
def test_couples_in_a_run_with_a_birth_step(case, check):
    assert _compare_couples(case, NO_BIRTHS)


# -- 1.4 --------------------------------------------------------------------
def _with_disabled(disabled, others, weight=1.0):
    """So many disabled workers and others, half of each sex."""
    size = disabled + others
    return feed.people(
        START,
        {
            "sex": np.where(np.arange(size) % 2, "male", "female").tolist(),
            "birth_year": [1975] * size,
            "di_entitled": [True] * disabled + [False] * others,
            "di_award_year": [2020] * disabled + [None] * others,
            "weight": [weight] * disabled + [1.0] * others,
        },
    )


def _compare_disabled(case, start):
    tables, expected = case["tables"], case["expected"]
    (row,) = tables["q"]
    all_q, own_q = row["q"], tables["disabled_workers_q"]
    run = feed.closed_run(
        start,
        expected["years"][-1],
        deaths=feed.deaths_by(tables["q"]),
        disabled_deaths=own_q,
    )
    weight = start.set_index("person_id")["weight"]
    names = ("all_deaths", "disabled_workers", "others")
    got = {name: [] for name in names}
    rates, rule = {}, {}
    for year in expected["years"]:
        log, before = run.deaths[year], run.slices[year - 1]
        entitled = log["di_entitled"].to_numpy(dtype=bool)
        dead = log["person_id"].map(weight).to_numpy()
        got["all_deaths"].append(dead.sum())
        got["disabled_workers"].append(dead[entitled].sum())
        got["others"].append(dead[~entitled].sum())
        for sex, group in before.groupby("sex"):
            own = group["di_entitled"].to_numpy(dtype=bool)
            size = group["weight"].to_numpy()
            d, o = size[own].sum(), size[~own].sum()
            rule[f"{sex} {year}"] = (all_q * (d + o) - own_q * d) / o
            used = log.loc[~entitled & (log["sex"] == sex), "q_applied"]
            assert used.nunique() == 1
            rates[f"{sex} {year}"] = used.iloc[0]
    tolerance = case["tolerance"]
    assert feed.near(rates, rule, tolerance["others_rate"])
    wanted = {name: expected[name] for name in names}
    return feed.near(got, wanted, tolerance, case["size"]["divide_by"])


@known("1.4a")
def test_disabled_workers_and_others_add_up(case, check):
    smaller = case["size"]["divide_by"]
    own, rest = case["people"]["groups"]
    start = _with_disabled(own["count"] // smaller, rest["count"] // smaller)
    assert len(start) == case["size"]["use"]
    assert _compare_disabled(case, start)


@known("1.4b")
def test_disabled_workers_and_others_add_up_with_weights(case, check):
    text = case["people"]["weighted_form"]
    assert text.startswith("10,000 records of weight 0.5 stand for the 5,000")
    smaller = case["size"]["divide_by"]
    rest = case["people"]["groups"][1]
    start = _with_disabled(10_000 // smaller, rest["count"] // smaller, 0.5)
    assert _compare_disabled(case, start)


@known("1.4c")
def test_too_many_disabled_deaths_are_reported(case, check):
    (row,) = case["tables"]["q"]
    own_q = case["tables"]["disabled_workers_q"]
    half = case["size"]["use"] // 2
    with pytest.warns(RuntimeWarning, match="exceed"):
        run = feed.closed_run(
            _with_disabled(half, half),
            START + 1,
            deaths=feed.deaths_by(case["tables"]["q"]),
            disabled_deaths=own_q,
        )
    cells = run.cells[START + 1]
    assert cells["infeasible"].all()
    # "Report by how much its deaths exceed the table's."
    table = cells["expected_deaths_population_model"].sum()
    excess = cells["expected_deaths_applied"].sum() - table
    assert feed.near(excess, own_q * half - row["q"] * 2 * half, 1e-6)


# -- 1.5 --------------------------------------------------------------------
@pytest.fixture(scope="module")
def straight_lives():
    """Case 1.5 to the last death."""
    case = known.cases["1.5"]
    (group,) = case["people"]["groups"]
    count = case["size"]["use"]
    husband, wife = feed.rows(group["members"])
    families = np.arange(1, count + 1)
    start = feed.people(
        START,
        {
            "sex": [husband["sex"]] * count + [wife["sex"]] * count,
            "birth_year": [husband["born"]] * count + [wife["born"]] * count,
            "marital_status": ["married"] * (2 * count),
            "spouse_person_id": [*(families + count), *families],
        },
    )
    # The case's formula: one in (100 - x), and certain death from 99 on.
    chances = [1 / (100 - x) if x < 99 else 1.0 for x in range(121)]
    run = feed.closed_run(
        start,
        case["tables"]["last_year"],
        deaths=lambda year: {"male": chances, "female": chances},
    )
    died = {
        person: year
        for year, log in run.deaths.items()
        for person in log["person_id"]
    }
    # Who is alive at the end has no year of death.
    return run, [
        (died.get(i, math.inf), died.get(i + count, math.inf))
        for i in families
    ]


def _widows(run, year):
    alive = run.slices[year]
    widowed = alive["marital_status"] == "widowed"
    return int((widowed & (alive["sex"] == "female")).sum())


@known("1.5a")
def test_straight_lives_before_the_last_years(case, check, straight_lives):
    run, died = straight_lives
    expected, tolerance = case["expected"], case["tolerance"]
    smaller = case["size"]["divide_by"]
    spans = {
        "husbands_deaths": (0, range(2026, 2040), "each_year_2026_to_2039"),
        "wives_deaths": (1, range(2026, 2045), "each_year_2026_to_2044"),
    }
    for name, (who, years, key) in spans.items():
        got = {y: sum(pair[who] == y for pair in died) for y in years}
        assert feed.near(
            got,
            dict.fromkeys(years, expected[name][key]),
            tolerance[name][key],
            smaller,
            at=name,
        )
    made = {
        "widows_made": sum(his < hers for his, hers in died),
        "widowers_made": sum(his > hers for his, hers in died),
        "both_in_one_year": sum(his == hers for his, hers in died),
    }
    wanted = {name: expected[name] for name in made}
    assert feed.near(made, wanted, tolerance, smaller)
    # "Each marriage ends once", also in the run's own words.
    widowed = {"female": 0, "male": 0}
    for year in run.years:
        alive = run.slices[year]
        for sex, group in alive.groupby("sex"):
            widowed[sex] += int((group["widowhood_year"] == year).sum())
    assert widowed["female"] == made["widows_made"]
    assert widowed["male"] == made["widowers_made"]
    years = ("2030", "2035")
    assert feed.near(
        {year: _widows(run, int(year)) for year in years},
        {year: expected["widows_alive"][year] for year in years},
        tolerance["widows_alive"],
        smaller,
    )
    assert max(his for his, _ in died) <= 2040
    assert max(hers for _, hers in died) <= 2045
    # "Nobody dies at 100 or older": the log has the age of 31 December.
    assert max(log["start_age"].max() for log in run.deaths.values()) < 100


@known("1.5b")
def test_straight_lives_in_the_last_years(case, check, straight_lives):
    run, died = straight_lives
    expected, tolerance = case["expected"], case["tolerance"]
    got = {
        "husbands_deaths": sum(his == 2040 for his, _ in died),
        "wives_deaths": sum(hers == 2045 for _, hers in died),
        "widows_alive": _widows(run, 2040),
    }
    last = {
        "husbands_deaths": "2040",
        "wives_deaths": "2045",
        "widows_alive": "2040",
    }
    assert feed.near(
        got,
        {name: expected[name][year] for name, year in last.items()},
        {name: tolerance[name][year] for name, year in last.items()},
        case["size"]["divide_by"],
    )


# -- 1.6 --------------------------------------------------------------------
@known("1.6a")
def test_a_closed_population_of_all_ages(case, check):
    smaller = case["size"]["divide_by"]
    top = {"male": 100, "female": 110}
    sexes, born = [], []
    for sex, end in top.items():
        for age in range(end):
            # The case has 10 x (end - 0.5 - age) people of an age. A tenth
            # isn't whole, so even ages are rounded up and odd ones down.
            count = end - age - age % 2
            sexes += [sex] * count
            born += [START - age] * count
    assert len(born) == case["size"]["use"]
    chances = {
        sex: [1 / (end - x) if x < end - 1 else 1.0 for x in range(121)]
        for sex, end in top.items()
    }
    run = feed.closed_run(
        feed.people(START, {"sex": sexes, "birth_year": born}),
        case["expected"]["years"][-1],
        deaths=lambda year: chances,
    )
    got = {"men_alive": [], "women_alive": []}
    for year in run.years:
        alive, before = run.slices[year], run.slices[year - 1]
        # "Alive at the end = alive at the start less deaths, for each sex."
        for sex, name in (("male", "men_alive"), ("female", "women_alive")):
            now = int((alive["sex"] == sex).sum())
            died = int((run.deaths[year]["sex"] == sex).sum())
            assert now == int((before["sex"] == sex).sum()) - died
            got[name].append(now)
        assert set(alive["person_id"]) <= set(before["person_id"])
        men = alive.loc[alive["sex"] == "male", "age"]
        assert men.max() < 100
    assert feed.near(
        got,
        {name: case["expected"][name] for name in got},
        case["tolerance"],
        smaller,
    )
    key = "deaths_of_five_years_by_age_at_the_start_of_the_year"
    log = pd.concat(run.deaths.values())
    for row, allowed in zip(
        feed.rows(case["expected"][key]),
        feed.rows(case["tolerance"][key]),
        strict=True,
    ):
        ages = log.loc[log["sex"] == row["sex"], "start_age"] // 10
        for column, decades in {
            "0-9": [0],
            "each ten years from 10-19 to 80-89": range(1, 9),
            "90-99": [9],
            "100-109": [10],
        }.items():
            if row[column] is None:
                assert not ages.isin(decades).any()
                continue
            assert feed.near(
                {decade: int((ages == decade).sum()) for decade in decades},
                dict.fromkeys(decades, row[column]),
                allowed[column],
                smaller,
                at=row["sex"],
            )


@known("1.6b")
def test_everybody_ages_half_a_year_on_average_in_a_year(case, check):
    """A table goes by exact age, and birthdays spread over the year."""
    # The case's formula: one in (top - x), and certain death at the end.
    top = {"male": 100, "female": 110}
    baseline = feed.InventedBaseline(
        table=lambda year: {
            sex: [1 / (end - x) if x < end - 1 else 1.0 for x in range(121)]
            for sex, end in top.items()
        }
    )
    ages = {
        sex: [*range(case["tolerance"]["chance_up_to_age"][sex] + 1), end - 1]
        for sex, end in top.items()
    }
    # The rule in the case's ``expected``: 1/(99.5 - x) and 1/(109.5 - x).
    expected = {
        f"{sex} {x}": 1 / (end - 0.5 - x) if x < end - 1 else 1.0
        for sex, end in top.items()
        for x in ages[sex]
    }
    for year in case["expected"]["years"]:
        people = pd.DataFrame(
            {"sex": sex, "birth_year": year - 1 - x}
            for sex in top
            for x in ages[sex]
        )
        got = feed.chances_of_death(baseline, people, year)
        assert feed.near(
            dict(zip(expected, got, strict=True)),
            expected,
            case["tolerance"]["chance"],
        )


@known("1.8a")
def test_the_published_table_gives_each_group_its_chance(case, check):
    groups = {group["name"]: group for group in case["people"]["groups"]}
    years = case["tables"]["years"]
    cells = case["tables"]["q_at_the_age_on_31_december_before_and_one_higher"]

    def table(year):
        chances = {"male": [0.0] * 121, "female": [0.0] * 121}
        for name, group in groups.items():
            age = year - 1 - group["born"]
            pair = cells[name][years.index(year)]
            chances[group["sex"]][age : age + 2] = pair
        return chances

    baseline = feed.InventedBaseline(table=table)
    people = pd.DataFrame(
        {"sex": group["sex"], "birth_year": group["born"]}
        for group in groups.values()
    )
    by_year = [
        feed.chances_of_death(baseline, people, year)
        for year in case["expected"]["years"]
    ]
    got = {
        name: [chances[row] for chances in by_year]
        for row, name in enumerate(groups)
    }
    assert feed.near(
        got, case["expected"]["chance"], case["tolerance"]["chance"]
    )


# -- 1.9 --------------------------------------------------------------------
def _alive_1_9(case, name, count, **deaths):
    """People alive at the end of each year, of one of the three groups."""
    (group,) = (g for g in case["people"]["groups"] if g["name"] == name)
    assert group["sex"] == "half of each"
    half = count // 2
    run = feed.closed_run(
        feed.people(
            START,
            {
                "sex": ["female"] * half + ["male"] * half,
                "birth_year": [group["born"]] * count,
            },
        ),
        case["expected"]["years"][-1],
        **deaths,
    )
    return [len(run.slices[year]) for year in case["expected"]["years"]]


def _compare_last_row(case, name):
    """With q = 0.40 from 100 on, deaths are even within the year."""
    key = f"group_{name.lower()}"
    first = case["tables"]["first_until_there_is_a_rule_for_an_open_row"]
    got = _alive_1_9(
        case, name, case["size"]["use"], deaths=feed.deaths_by([first])
    )
    return feed.near(
        got,
        case["expected"][key]["even_deaths"],
        case["tolerance"][key],
        case["size"]["divide_by"],
    )


@known("1.9a")
def test_people_past_the_last_row(case, check):
    assert _compare_last_row(case, "A")


@known("1.9b")
def test_people_who_reach_the_last_row_during_the_year(case, check):
    assert _compare_last_row(case, "B")


def _compare_oldest(case, **deaths):
    first, *_, last = _alive_1_9(case, "C", case["size"]["group_c"], **deaths)
    expected = case["expected"]["group_c"]
    assert first <= expected["alive_2026_at_most"]
    assert last <= expected["alive_2030_at_most"]


@known("1.9d")
def test_the_oldest_on_a_table_that_ends_at_119(case, check):
    table = case["tables"]["second"]
    assert table["rows"] == [0, 119]
    chances = [0.0] * 119 + [table["q_119"]]
    _compare_oldest(
        case, deaths=lambda year: {"male": chances, "female": chances}
    )


@known("1.9e")
def test_the_oldest_on_a_law_by_age_bands(case, check):
    bands = ((0, 118), (119, 120))
    chances = (0.0, case["tables"]["second"]["q_119"])
    law = AgeSexMortalityModel(
        bands,
        {
            (AgeSexMortalityModel.band_label(*band), sex): chance
            for band, chance in zip(bands, chances, strict=True)
            for sex in ("female", "male")
        },
    )
    _compare_oldest(case, mortality=law)


test_the_rest = known.the_rest()
