"""Benefits of spouses, widows, children and divorced wives."""

import copy

import pytest

from tests.known_answers import feed

known = feed.known("families.json")

SHARED = known.shared
SPELL = ("from", "to")


@pytest.fixture(scope="module")
def flat():
    """The tables that all cases share: flat wages and no increases."""
    params = feed.parameters(SHARED["wage_index"], SHARED["taxable_maximum"])
    return feed.law(params, feed.increases({}, after=SHARED["increases"]))


def _pay_for(pia, born):
    """The yearly pay that gives a PIA by the table that all cases share."""
    (pay,) = {
        row["pay_a_year"]
        for row in feed.rows(SHARED["pay_table"])
        if row["pia"] == pia
    }
    return dict.fromkeys(range(born + 22, born + 62), pay)


def _by_person(periods, month, rules, record=None):
    """Dollars by person in one month, on one record or on all."""
    out = {}
    for payment in feed.family_month(periods, month, rules):
        if record in (None, payment.record):
            out.setdefault(payment.person, 0)
            out[payment.person] += payment.dollars
    return out


def _spells(rows, years):
    """Each row of a table by month, with the open end closed.

    The months between the rows and around them are not in the table.
    """
    for row in rows:
        last = row["to"] or f"{years[-1]}-12"
        yield row, feed.months(row["from"], last)


def _total(periods, year, rules):
    months = feed.months_of(year)
    return sum(feed.family_sums(periods, months, rules, "person").values())


# -- 4.1 --------------------------------------------------------------------
def _month_before(year, month):
    return f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"


def _couple(case, his_month, her_month=None):
    """The periods of one couple, from the example and the case's rule.

    He dies in that month of 2035. She dies in 2035 too, or else lives to
    the end of the example. Nobody has a month from the month of death on.
    """
    example = copy.deepcopy(case["periods"]["example_couple_9_of_set_a"])
    last = "2041-12" if her_month is None else _month_before(2035, her_month)
    his_last, death = _month_before(2035, his_month), f"2035-{his_month:02d}"
    kinds = {row["kind"]: row for row in feed.rows(example["records"])}
    assert kinds["survivor"]["to"] == "2041-12"
    records = []
    for row in feed.rows(example["records"], *feed.RECORD):
        if row["record"] == "she":
            row["to"] = last
        elif row["kind"] == "retirement":
            row["to"] = his_last
        else:
            row["from"], row["to"] = death, last
        records.append(list(row.values()))
    members = []
    for row in feed.rows(example["beneficiaries"], *feed.ROW):
        if row["role"] == "spouse":
            row["to"] = min(his_last, last)
        else:
            row["from"], row["to"] = death, last
        members.append(list(row.values()))
    example["records"]["rows"] = records
    example["beneficiaries"]["rows"] = members
    return example


def _sets(case):
    twelve = range(1, 13)
    return (
        [_couple(case, k) for k in twelve],
        [_couple(case, j, k) for j in twelve for k in twelve],
    )


KINDS_4_1 = {
    ("he", "own"): "his_own",
    ("she", "own"): "her_own",
    ("she", "spouse"): "wife's_part",
    ("she", "widow"): "widow's_part",
}


def _by_kind(couples, year, rules):
    out = dict.fromkeys(KINDS_4_1.values(), 0)
    for couple in couples:
        sums = feed.family_sums(
            couple, feed.months_of(year), rules, "person", "part"
        )
        for key, dollars in sums.items():
            out[KINDS_4_1[key]] += dollars
    return out


@known("4.1a")
def test_a_death_in_every_month_of_the_year(case, check, flat):
    set_a, set_b = _sets(case)
    expected = case["expected"]
    assert set_a[8] == case["periods"]["example_couple_9_of_set_a"]
    people = [
        feed.family_sums(couple, feed.months_of(2035), flat, "person")
        for couple in set_a
    ]
    wanted = expected["set_a_2035"]
    assert feed.near([sums["he"] for sums in people], wanted["he"])
    assert feed.near([sums["she"] for sums in people], wanted["she"])
    couples = [sum(sums.values()) for sums in people]
    assert feed.near(couples, wanted["couple"])
    assert feed.near(sum(couples), wanted["sum"])
    assert feed.near(_by_kind(set_a, 2035, flat), wanted["by_kind"])
    for year in (2034, 2036):
        total = sum(_total(couple, year, flat) for couple in set_a)
        assert feed.near(total, expected[f"set_a_{year}"])
    # "3,000 (min(j, k) - 1) + 2,000 |j - k|" for each couple of set b.
    wanted = expected["set_b_2035"]
    rule = [
        3_000 * (min(j, k) - 1) + 2_000 * abs(j - k)
        for j in range(1, 13)
        for k in range(1, 13)
    ]
    couples = [_total(couple, 2035, flat) for couple in set_b]
    assert feed.near(couples, rule)
    assert feed.near(sum(couples), wanted["sum"])
    assert feed.near(_by_kind(set_b, 2035, flat), wanted["by_kind"])
    total = sum(_total(couple, 2036, flat) for couple in set_b)
    assert feed.near(total, expected["set_b_2036"])
    for k in range(1, 13):
        paid = _by_person(set_b[13 * (k - 1)], f"2035-{k:02d}", flat)
        assert feed.near(
            sum(paid.values()),
            expected["widows_in_the_12_couples_who_die_in_one_month"],
        )


# -- 4.2 --------------------------------------------------------------------
@known("4.2a")
def test_four_couples_and_four_ways_to_claim(case, check, flat):
    by_year = feed.rows(case["expected"]["by_year_he_and_she"])
    years = [row["year"] for row in by_year]
    for row, months in _spells(feed.rows(case["expected"]["by_month"]), years):
        for month in months:
            paid = _by_person(case["periods"][row["couple"]], month, flat)
            got = [paid.get("he", 0), paid.get("she", 0)]
            assert feed.near(got, [row["he"], row["she"]], at=month)
    for row in by_year:
        year = row.pop("year")
        got = {}
        for couple in row:
            sums = feed.family_sums(
                case["periods"][couple], feed.months_of(year), flat, "person"
            )
            got[couple] = [sums["he"], sums["she"]]
        assert feed.near(got, row, at=year)


def _yearly_couples(case, check, flat):
    """He and she in years without an event, from the yearly reader."""
    columns = ("he_is_born", "she_is_born", "his_pia", "her_pia")
    columns = ("couple", *columns, "he_claims", "she_claims")
    couples = {
        row["couple"]: row for row in feed.rows(case["people"], *columns)
    }
    got, expected = {}, {}
    for year in (2036, 2037):
        wanted = {
            row["year"]: row
            for row in feed.rows(case["expected"]["by_year_he_and_she"])
        }[year]
        for name in check["only"]:
            row = couples[name]
            people = []
            for who, other in (("he", "she"), ("she", "he")):
                his = "his" if who == "he" else "her"
                born = row[f"{who}_is_born"]
                pay = _pay_for(row[f"{his}_pia"], int(born[:4]))
                claim = row[f"{who}_claims"]
                people.append(feed.Person(who, born, pay, claim, spouse=other))
            answer = feed.yearly_reader(
                people, year, flat.params, flat.percents
            )
            got[name, year] = [
                12 * feed.whole_dollars(answer.monthly(who))
                for who in ("he", "she")
            ]
            expected[name, year] = wanted[name]
    return feed.near(got, expected)


@known("4.2b")
def test_her_own_credits_come_off_the_wifes_part(case, check, flat):
    assert _yearly_couples(case, check, flat)


@known("4.2c")
def test_couples_in_whole_years(case, check, flat):
    assert _yearly_couples(case, check, flat)


# -- 4.3 --------------------------------------------------------------------
AGES_4_3 = {"60": 0, "63_and_6_months": 1, "67": 2}


def _husbands(case):
    *columns, wives = case["people"]["husbands"]["columns"]
    assert columns == ["row", "born", "pia", "claims_in", "dies_in"]
    assert wives.startswith("wives_born")
    return {
        row["row"]: row | {"wives": row.pop(wives)}
        for row in feed.rows(case["people"]["husbands"])
    }


@known("4.3a")
def test_eighteen_widows_of_the_same_record(case, check, flat):
    husbands, periods = _husbands(case), case["periods"]
    expected = {
        row.pop("row"): row for row in feed.rows(case["expected"]["a_month"])
    }
    records = feed.rows(
        periods["records"],
        "row",
        "kind",
        "from",
        "pia",
        "year_of_the_formula",
        "reduced_benefit_he_took",
        "base_with_credits",
    )
    got = {row["row"]: {} for row in records}
    a_year = 0
    for row in records:
        born = int(husbands[row["row"]]["born"][:4])
        for age, early in periods["widow_months_early"].items():
            widow = {
                "records": {
                    "columns": feed.RECORD,
                    "rows": [
                        [
                            "he",
                            row["kind"],
                            row["from"],
                            None,
                            row["pia"],
                            row["year_of_the_formula"],
                            born,
                            0,
                            0,
                            None,
                            row["reduced_benefit_he_took"],
                        ]
                    ],
                },
                "beneficiaries": {
                    "columns": feed.ROW,
                    "rows": [
                        [
                            "she",
                            "he",
                            "widow",
                            row["from"],
                            None,
                            early,
                            periods["reduction_period"],
                            row["base_with_credits"],
                        ]
                    ],
                },
            }
            paid = _by_person(widow, row["from"], flat)
            got[row["row"]][age] = paid["she"]
            a_year += _total(widow, 2037, flat)
            first = _total(widow, int(row["from"][:4]), flat)
            months = case["expected"]["months_in_the_year_of_death"]
            assert first == months * paid["she"]
    assert feed.near(got, expected)
    total = sum(sum(row.values()) for row in got.values())
    assert feed.near(total, case["expected"]["sum_a_month"])
    assert feed.near(a_year, case["expected"]["a_year_from_2037"])


@known("4.3b")
def test_his_credits_reach_the_widow(case, check, flat):
    row = _husbands(case)["e"]
    assert row["claims_in"] == "never"
    pay = _pay_for(row["pia"], int(row["born"][:4]))
    he = feed.Person("he", row["born"], pay, dies_in=row["dies_in"])
    she = feed.Person("she", row["wives"][AGES_4_3["67"]], spouse="he")
    answer = feed.yearly_reader([he, she], 2037, flat.params, flat.percents)
    got = feed.whole_dollars(answer.monthly("she"))
    # 24 credits in whole years are right for a reader without months.
    accepted = check["accept"]
    assert got in accepted, f"got {got}, expected one of {accepted}"


# -- 4.4 --------------------------------------------------------------------
def _families_4_4(case):
    assert case["periods"]["B"] == "as A with a PIA of 3,200"
    second = copy.deepcopy(case["periods"]["A"])
    pia = feed.RECORD.index("pia")
    for row in second["records"]["rows"]:
        row[pia] = 3_200
    return {"A": case["periods"]["A"], "B": second}


@known("4.4a")
def test_the_family_maximum_as_the_children_grow_up(case, check, flat):
    families = _families_4_4(case)
    years = case["expected"]["by_year"]["years"]
    for name, periods in families.items():
        for row, months in _spells(
            feed.rows(case["expected"]["by_month"]), years
        ):
            for month in months:
                paid = list(_by_person(periods, month, flat).values())
                each = [row[f"{name}_each"]] * row["entitled"]
                assert feed.near(paid, each, at=month)
                assert feed.near(sum(paid), row[f"{name}_family"], at=month)
        got = [_total(periods, year, flat) for year in years]
        assert feed.near(got, case["expected"]["by_year"][name])
    sums = feed.family_sums(
        families["A"], feed.months_of(2032), flat, "person"
    )
    assert feed.near(sums, case["expected"]["A_in_2032"])


# -- 4.5 --------------------------------------------------------------------
def _families_4_5(case):
    periods = dict(case["periods"])
    text = "as 5c with a PIA of 720 and an average of 800"
    assert periods["5c low"] == text
    low = copy.deepcopy(periods["5c"])
    for row in low["records"]["rows"]:
        row[feed.RECORD.index("pia")] = 720
        if row[feed.RECORD.index("average")] is not None:
            row[feed.RECORD.index("average")] = 800
    return periods | {"5c low": low}


@known("4.5a")
def test_a_living_workers_family_at_the_maximum(case, check, flat):
    families = _families_4_5(case)
    for row, months in _spells(
        feed.rows(case["expected"]["by_month"]), [2041]
    ):
        for month in months:
            paid = {"he": 0, "wife_own": 0, "wife_part": 0}
            children = []
            for payment in feed.family_month(
                families[row["family"]], month, flat
            ):
                if payment.person == "wife":
                    own = payment.part == "own"
                    key = "wife_own" if own else "wife_part"
                    paid[key] += payment.dollars
                elif payment.person == "he":
                    paid["he"] += payment.dollars
                else:
                    children.append(payment.dollars)
            total = sum(paid.values()) + sum(children)
            assert feed.near(
                paid, {name: row[name] for name in paid}, at=month
            )
            each = [row["each_child"]] * len(children)
            assert feed.near(children, each, at=month)
            assert feed.near(total, row["family_sum"], at=month)
    for text, amounts in case["expected"]["by_year"].items():
        name, first = text.split(" from ")
        got = [
            _total(families[name], int(first) + later, flat)
            for later in range(len(amounts))
        ]
        assert feed.near(got, amounts, at=name)


# -- 4.6 --------------------------------------------------------------------
@known("4.6a")
def test_what_remarriage_does_to_four_widows(case, check, flat):
    by_year = feed.rows(case["expected"]["by_year"])
    years = [row["year"] for row in by_year]
    for row, months in _spells(feed.rows(case["expected"]["by_month"]), years):
        for month in months:
            woman = row["woman"]
            paid = _by_person(case["periods"][woman], month, flat)
            assert feed.near(paid.get(woman, 0), row["a_month"], at=month)
    for row in by_year:
        year, together = row.pop("year"), row.pop("together")
        got = {
            woman: feed.family_sums(
                case["periods"][woman], feed.months_of(year), flat, "person"
            )[woman]
            for woman in row
        }
        assert feed.near(got, row, at=year)
        assert feed.near(sum(got.values()), together, at=year)


@known("4.6b")
def test_the_larger_of_two_benefits_from_both_records(case, check, flat):
    added = feed.rows(check["add_to_periods"], *feed.ROW)
    for woman in ("C", "B"):
        periods = copy.deepcopy(case["periods"][woman])
        # C's row on the first record is there until 2039-12 already.
        periods["beneficiaries"]["rows"] += [
            list(row.values()) for row in added if row["person"] == woman
        ]
        for row in feed.rows(case["expected"]["by_month"]):
            first = max(row["from"], "2038-07" if woman == "C" else "2040-01")
            last = row["to"] or "2040-12"
            if row["woman"] != woman or first > last:
                continue
            for month in feed.months(first, last):
                paid = _by_person(periods, month, flat)
                assert feed.near(paid[woman], row["a_month"], at=month)


# -- 4.7 --------------------------------------------------------------------
@known("4.7a")
def test_one_record_and_four_marriages(case, check, flat):
    amounts = case["expected"]["on_his_record_by_year"]
    for row, months in _spells(
        feed.rows(case["expected"]["by_month"]), amounts["years"]
    ):
        everybody = [
            name for name in row if name not in (*SPELL, "on_his_record")
        ]
        for month in months:
            paid = _by_person(case["periods"], month, flat)
            got = {name: paid.get(name, 0) for name in everybody}
            assert feed.near(got, {name: row[name] for name in got}, at=month)
            total = sum(paid.values())
            assert feed.near(total, row["on_his_record"], at=month)
    got = [_total(case["periods"], year, flat) for year in amounts["years"]]
    assert feed.near(got, amounts["amount"])


# -- 4.8 --------------------------------------------------------------------
@known("4.8a")
def test_a_widow_has_a_full_age_of_her_own(case, check, flat):
    for row, months in _spells(
        feed.rows(case["expected"]["by_month"]), [2032]
    ):
        name = row["person"]
        for month in months:
            paid = _by_person(case["periods"][name], month, flat)
            assert feed.near(paid[name], row["a_month"], at=month)
    for text, amounts in case["expected"]["by_year"].items():
        name, first = text.split(" from ")
        got = [
            feed.family_sums(
                case["periods"][name],
                feed.months_of(int(first) + later),
                flat,
                "person",
            )[name]
            for later in range(len(amounts))
        ]
        assert feed.near(got, amounts, at=name)


@known("4.8b")
def test_a_widows_reduction_in_the_yearly_reader(case, check, flat):
    (row,) = (r for r in feed.rows(case["people"]) if r["person"] == "W")
    text = "born 1961-12-02, PIA 1,640, never claim, die in 2027-12"
    assert case["events"]["husbands"] == text
    she = feed.Person(
        "W",
        row["born"],
        _pay_for(row["pia"], 1961),
        claims_in=row["own_benefit_from"],
        spouse="he",
    )
    he = feed.Person(
        "he", "1961-12-02", _pay_for(1_640, 1961), dies_in="2027-12"
    )
    answer = feed.yearly_reader([she, he], 2028, flat.params, flat.percents)
    expected = feed.rows(case["expected"]["by_month"])[0]
    assert expected["from"] < "2028-01" and expected["to"] > "2028-12"
    assert feed.near(
        feed.whole_dollars(answer.monthly("W")), expected["a_month"]
    )


# -- 4.9 --------------------------------------------------------------------
@known("4.9a")
def test_increases_before_and_after_a_death(case, check, flat):
    tables = case["tables"]
    percents = feed.increases(
        tables["increases_percent_by_december"],
        before=tables["other_years"],
        after=tables["other_years"],
    )
    rules = feed.law(flat.params, percents)
    assert case["periods"]["9b"] == "as family A of 4.4"
    children = known.cases["4.4"]["periods"]["A"]
    periods = case["periods"] | {"9b": children}
    # The module cuts her own part and the part on top separately, which
    # the case allows: a dollar less a month, in 9a and 9c alone.
    allowed = (0, 1)
    for name in ("9a", "9c"):
        for row, months in _spells(feed.rows(case["expected"][name]), [2033]):
            for month in months:
                paid = _by_person(periods[name], month, rules)
                assert feed.near(paid.get("he", 0), row["he"], at=month)
                less = row["she"] - paid.get("she", 0)
                assert less in allowed, f"{month}: {less} less than expected"
    for row, months in _spells(feed.rows(case["expected"]["9b"]), [2037]):
        for month in months:
            paid = list(_by_person(periods["9b"], month, rules).values())
            assert feed.near(paid, [row["each"]] * len(paid), at=month)
            assert feed.near(sum(paid), row["family"], at=month)
    for text, amounts in case["expected"]["by_year"].items():
        name, first = text.split(" from ")
        for later, amount in enumerate(amounts):
            less = amount - _total(periods[name], int(first) + later, rules)
            most = 0 if name == "9b" else 12
            assert 0 <= less <= most, f"{name}: {less} less than {amount}"


# -- All families together --------------------------------------------------
@known("4.all.a")
def test_all_families_together(case, check, flat):
    cases = known.cases
    set_a, set_b = _sets(cases["4.1"])
    families = [
        *set_a,
        *set_b,
        *cases["4.2"]["periods"].values(),
        *_families_4_4(cases["4.4"]).values(),
        *_families_4_5(cases["4.5"]).values(),
        *cases["4.6"]["periods"].values(),
        cases["4.7"]["periods"],
    ]
    years = case["expected"]["years"]
    got = [
        sum(_total(periods, year, flat) for periods in families)
        for year in years
    ]
    assert feed.near(got, case["expected"]["all_benefits"])


test_the_rest = known.the_rest()
