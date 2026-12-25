"""The helper itself: its marks, its refusals and its comparisons."""

import pandas as pd
import pytest

from populace_dynamics.baselines.tr2026_intermediate import TR2026Intermediate
from tests.known_answers import feed


def _content(**check):
    base = {"id": "1", "step": 1, "today": "pass", "because": "", "new": []}
    checks = [base | {"fault": []} | check]
    return {"shared": {}, "cases": [{"id": "a", "checks": checks}]}


def _marks(**check):
    known = feed.Known("invented", _content(**check))
    (given,) = known("1").args[1]
    return known, given.marks


def test_marks_come_from_the_word_in_today():
    assert not _marks(today="pass")[1]
    _, (mark,) = _marks(today="fail", fault=[2], new=["a-name"])
    assert mark.name == "xfail" and mark.kwargs["strict"]
    assert mark.kwargs["reason"] == "fault 2, a-name"
    assert mark.kwargs["raises"] is AssertionError
    name = "FamilyConfigurationUnsupported"
    _, (mark,) = _marks(today="fail", fault=[46], raises=name)
    assert mark.kwargs["raises"].__name__ == name


@pytest.mark.parametrize(
    "check",
    [
        {"today": "skip"},
        {"today": "fail"},
        {"today": "fail", "fault": [1], "raises": "Exception"},
        {"today": "waits"},
    ],
)
def test_a_check_with_an_unknown_word_or_no_reason_is_refused(check):
    with pytest.raises(feed.KnownAnswerError):
        feed.Known("invented", _content(**check))


def test_a_check_has_one_test():
    known, _ = _marks()
    with pytest.raises(feed.KnownAnswerError, match="has a test already"):
        known("1")
    with pytest.raises(feed.KnownAnswerError, match="has no check"):
        known("2")
    waiting = feed.Known("invented", _content(today="waits", because="why"))
    with pytest.raises(feed.KnownAnswerError, match="waits"):
        waiting("1")


def test_a_check_without_a_test_is_found():
    forgotten = feed.Known("invented", _content())
    with pytest.raises(AssertionError):
        forgotten.the_rest()(None)
    known, _ = _marks()
    known.the_rest()(None)
    waiting = feed.Known("invented", _content(today="waits", because="why"))
    waiting.the_rest()(None)
    later = feed.Known("invented", _content(step=99))
    later.the_rest()(None)


def test_what_the_feed_can_not_hand_on_is_refused():
    table = {"columns": ["id", "born", "height"], "rows": [[1, 1965, 170]]}
    assert feed.rows(table)[0]["height"] == 170
    with pytest.raises(feed.KnownAnswerError, match="height"):
        feed.rows(table, "id", "born")
    with pytest.raises(feed.KnownAnswerError, match="can't read"):
        feed.by_year({"about 1977": 1.0})
    with pytest.raises(feed.KnownAnswerError, match="after 2026"):
        feed.parameters({"1977 and later": 1.0}, {"2027": 190_000})
    with pytest.raises(feed.KnownAnswerError, match="needs the increases"):
        feed.parameters({"1977 and later": 1.0}, {"2026": 184_500})
    rules = feed.law(
        feed.parameters({"1977 and later": 9_779.44}, 1e6),
        feed.increases({}, after=0),
    )
    cousin = {
        "records": {
            "columns": feed.RECORD,
            "rows": [
                ["he", "retirement", "2032-01", None, 1_000, 2027]
                + [1965, 0, 0, None, None]
            ],
        },
        "beneficiaries": {
            "columns": feed.ROW,
            "rows": [
                ["she", "he", "cousin", "2032-01"] + [None, 0, None, None]
            ],
        },
    }
    with pytest.raises(feed.KnownAnswerError, match="cousin"):
        feed.family_month(cousin, "2032-01", rules)


def test_near_allows_the_tolerance_and_no_more():
    assert feed.near(1.0, 1)
    assert not feed.near(1.01, 1)
    assert feed.near({"a": [1, 2.4]}, {"a": [1, 2]}, {"a": [0, 0.5]})
    assert not feed.near({"a": [1, 2.4]}, {"a": [1, 2]}, {"a": [0.5, 0]})
    assert not feed.near({"a": 1}, {"a": 1, "b": 0})
    assert not feed.near([1], [1, 1])
    assert not feed.near(float("nan"), 0, 1e9)
    assert not feed.near(None, 0)
    assert feed.near(None, None) and not feed.near(0, None)
    assert not feed.near(1e10 + 1, 1e10) and feed.near(0.1 + 0.2, 0.3)
    # A hundredth of the people: the counts by 100, the tolerance by 10.
    assert feed.near(10.9, 1_000, 10, 100)
    assert not feed.near(11.1, 1_000, 10, 100)
    assert "got 1.01, expected 1" in repr(feed.near(1.01, 1))


def test_years_months_and_increases():
    assert feed.by_year({"1976 and 1977": 1, "2099 and later": 2}) == {
        1976: 1,
        1977: 1,
        2099: 2,
        2100: 2,
    }
    assert feed.months("2034-11", "2035-02") == [
        "2034-11",
        "2034-12",
        "2035-01",
        "2035-02",
    ]
    assert feed.months("2035-02", "2035-01") == []
    percents = feed.increases({"2027": 2.8}, before=0)
    assert percents[2026] == 0 and percents[2027] == 2.8
    assert 2028 not in percents
    assert feed.fractions(percents)[2027] == 0.028
    assert feed.exact(percents)[2027] * 10 == 28


def test_tables_go_in_through_the_baselines_own_method(monkeypatch):
    """So whatever that method learns to work out reaches the cases."""

    def ssa_parameters(self, params):
        rates = self.cola_rates(2027, 2028).by_determination_year
        return self.awi(2027, 2028), rates[2027], params.wage_base

    monkeypatch.setattr(TR2026Intermediate, "ssa_parameters", ssa_parameters)
    index = {"1977 and later": 5.0}
    got = feed.parameters(index, {"2026": 7}, {2027: 3})
    assert got == ({2027: 5.0, 2028: 5.0}, 0.03, {2026: 7.0})
    # One amount for all years: no increase, so nothing to work out.
    assert feed.parameters(index, 7)[1:] == (0, {1937: 7.0})


def test_a_year_without_tables_can_not_have_pay():
    params = feed.parameters({"1977 and later": 60_000.0}, 1e6)
    filled = feed.from_1951(params, {1976: 0, 1977: 1_000})
    assert filled.nawi[1951] == 1.0 and filled.nawi[1977] == 60_000.0
    with pytest.raises(feed.KnownAnswerError, match="1976"):
        feed.from_1951(params, {1976: 1})


def test_a_month_without_a_record_pays_nobody():
    rules = feed.law(
        feed.parameters({"1977 and later": 60_000.0}, 1e6),
        feed.increases({}, after=0),
    )
    nobody = {
        "records": {"columns": feed.RECORD, "rows": []},
        "beneficiaries": {"columns": feed.ROW, "rows": []},
    }
    assert feed.family_month(nobody, "2032-01", rules) == ()
    child = ["one", "he", "child", "2032-01", None, 0, None, None]
    nobody["beneficiaries"]["rows"].append(child)
    with pytest.raises(feed.KnownAnswerError, match="nobody has a record"):
        feed.family_month(nobody, "2032-01", rules)


def test_the_career_table_of_the_estimates_needs_an_even_2013():
    params = feed.parameters({"1977 and later": 60_000.0}, 1e6)
    percents = feed.increases({}, after=0)
    pay = dict.fromkeys(range(1987, 2027), 48_000)
    person = feed.Person("one", "1965-01-02", pay, claims_in="2027-01")
    assert feed.first_award(person, params, percents).aime == 4_000
    # 2021 is the year that becomes 2013.
    uneven = feed.Person("one", "1965-01-02", pay | {2021: 0}, "2027-01")
    with pytest.raises(feed.KnownAnswerError, match="2013"):
        feed.first_award(uneven, params, percents)


def test_bands_include_their_ends():
    assert feed.within([3, 5], [[3, 5], [3, 5]])
    assert not feed.within([2], [[3, 5]])
    assert not feed.within({"a": 6}, {"a": [3, 5]})
    assert feed.within({"a": 0}, {"a": [0, 0]})


def test_people_get_the_usual_and_nothing_unknown():
    given = {"sex": "female", "birth_year": [1965, 1930]}
    two = feed.people(2026, given | {"claim_year": [None, 1992]})
    assert two["person_id"].tolist() == [1, 2]
    assert two["age"].tolist() == [61, 96]
    assert two["claim_year"].isna().tolist() == [True, False]
    assert not two["claimed"].any() and two["weight"].tolist() == [1, 1]
    nobody = feed.people(2026, {"sex": [], "birth_year": []})
    assert nobody.empty and (nobody.dtypes == two.dtypes).all()
    with pytest.raises(feed.KnownAnswerError, match="height"):
        feed.people(2026, given | {"height": 170})
    with pytest.raises(feed.KnownAnswerError, match="household_id"):
        feed.people(2026, given | {"household_id": 1})
    assert feed.people(2026, given, feed.OPEN_COLUMNS)["parity"].isna().all()
    with pytest.raises(feed.KnownAnswerError, match="weight"):
        feed.people(2026, given | {"weight": [1.0]})


def test_chances_of_death_stand_where_the_case_puts_them():
    spell = {"sex": "male", "year": 2027, "ages": [70, 120], "q": 0.5}
    table = feed.deaths_by([spell, spell | {"sex": "both", "year": "all"}])
    assert table(2030)["female"][69:71].tolist() == [0, 0.5]
    alone = feed.deaths_by([spell])
    assert alone(2027)["male"][120] == 0.5
    assert not alone(2027)["female"].any() and not alone(2028)["male"].any()
    with pytest.raises(feed.KnownAnswerError, match="chances of death"):
        feed.deaths_by([{"sex": "male", "q": 0.5}])


def test_a_closed_run_has_the_random_numbers_of_the_loop():
    """The open run's streams only save time."""
    start = feed.people(
        2026,
        {
            "sex": ["female", "male"] * 20,
            "birth_year": [1965, 1996] * 20,
            "di_entitled": [True, False, False, False] * 10,
        },
    )
    settings = {
        "deaths": feed.deaths_by(
            [{"sex": "both", "year": "all", "ages": [0, 120], "q": 0.2}]
        ),
        "claim_shares": dict.fromkeys(
            ("female", "male"), {62: 1, 63: 1, 64: 1}
        ),
        "births": {31: 0.5, 62: 0.5},
    }
    one = feed.closed_run(start, 2030, **settings)
    two = feed.closed_run(start, 2030, direct=False, **settings)
    other = feed.closed_run(start, 2030, seed=1, **settings)
    for year in range(2026, 2031):
        pd.testing.assert_frame_equal(one.slices[year], two.slices[year])
    assert len(one.slices[2030]) > len(start) * 0.8**4
    assert not one.slices[2030].equals(other.slices[2030])


def _claimants(year, *claims):
    return pd.DataFrame(
        {
            "person_id": range(1, len(claims) + 1),
            "year": year,
            "claimed": [claim is not None for claim in claims],
            "claim_year": pd.array(claims, dtype="Int64"),
        }
    )


def test_a_run_tells_new_claims_from_changed_ones():
    run = feed.Run(
        {
            2026: _claimants(2026, 2020, None, None),
            2027: _claimants(2027, 2020, 2027, None),
            2028: _claimants(2028, 2028, None, 2028),
        }
    )
    assert run.years == [2027, 2028]
    assert run.new_claims(2027)["person_id"].tolist() == [2]
    assert run.new_claims(2028)["person_id"].tolist() == [3]
    # The first gets another year, the second loses the claim.
    assert run.changed_claims() == 2
    # A claim that is new in 2028, but dated a year later.
    late = feed.Run(run.slices | {2028: _claimants(2028, 2020, 2027, 2029)})
    with pytest.raises(AssertionError, match="2028 are dated"):
        late.new_claims(2028)
    left = feed.saved(run, ["claim_year"])
    assert set(left["year"]) == {2028} and "claim_year" not in left


def test_two_builders_can_not_fill_one_year():
    nobody = feed.people(
        2026, {"sex": [], "birth_year": []}, feed.OPEN_COLUMNS
    )
    with pytest.raises(feed.KnownAnswerError, match="same year"):
        feed.open_run(
            nobody, 2027, 2027, builders=[lambda allocator: {2027: None}] * 2
        )
