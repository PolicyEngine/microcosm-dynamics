"""Reading a prior table and deciding when a prior may stand in.

Every prior, source name and probability here is INVENTED. None comes from
a survey, an agency or a paper.
"""

import itertools
import json
from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st

from populace_dynamics.income_resources.coverage_facts import (
    EXCLUSIONS,
    PROBABILITY_DENOMINATOR,
    UNKNOWN,
    ComponentError,
    CoverageContractError,
    EarningsComponent,
    FactValueError,
    PriorError,
    PriorRoleError,
    PriorScope,
    PriorTable,
    PriorYearError,
    ReasonCode,
    SettingsError,
    UnknownExclusionError,
    UnknownFactError,
)
from populace_dynamics.income_resources.coverage_priors import (
    PRIOR_FIELDS,
    ExclusionStanding,
    PriorOutcome,
    read_prior,
    read_prior_table,
    use_prior,
)

#: INVENTED. The numerators are plain counting numbers on purpose.
CELL = {"government_level": "state", "occupation": "clerical"}
RULED_OUT = ExclusionStanding.RULED_OUT
WAITING = (ExclusionStanding.UNLIKELY, ExclusionStanding.UNKNOWN)


def _record(included=("state_local",), not_included=(), **changes):
    scope = dict.fromkeys(EXCLUSIONS, "not_stated")
    scope.update(dict.fromkeys(included, "included"))
    scope.update(dict.fromkeys(not_included, "not_included"))
    return {
        "prior_id": "invented_prior",
        "source_id": "invented_source",
        "role": "prior",
        "first_year": 1970,
        "last_year": 1979,
        "cell": dict(CELL),
        "noncovered_numerator": 12345,
        "probability_denominator": 2**20,
        "scope": scope,
        **changes,
    }


def _component(**changes):
    fields = {
        "component_id": "invented",
        "income_year": 1975,
        "remuneration_type": "wage",
        "amount_cents": 1_111_11,
        "all_counted_pay_of_one_employer": True,
        "job_months": UNKNOWN,
        "facts": dict(CELL),
        **changes,
    }
    return EarningsComponent(**fields)


def _standings(**changes):
    return {**dict.fromkeys(EXCLUSIONS, RULED_OUT), **changes}


# --- Reading ------------------------------------------------------------


def test_a_complete_record_is_read_as_given():
    record = json.loads(json.dumps(_record(not_included=("railroad",))))
    prior = read_prior(record)
    assert prior.prior_id == "invented_prior"
    assert prior.noncovered_numerator == 12345
    assert dict(prior.cell) == CELL
    assert prior.scope_of("state_local") is PriorScope.INCLUDED
    assert prior.scope_of("railroad") is PriorScope.NOT_INCLUDED
    assert prior.scope_of("students") is PriorScope.NOT_STATED
    assert prior.scope.keys() == EXCLUSIONS.keys()


@pytest.mark.parametrize("name", PRIOR_FIELDS)
def test_no_field_has_a_default(name):
    record = _record()
    del record[name]
    with pytest.raises(PriorError) as caught:
        read_prior(record)
    kind = {
        "role": PriorRoleError,
        "first_year": PriorYearError,
        "last_year": PriorYearError,
    }.get(name, PriorError)
    assert type(caught.value) is kind


def test_an_extra_field_is_refused():
    with pytest.raises(PriorError, match="comment"):
        read_prior(_record(comment="invented"))


@pytest.mark.parametrize("name", EXCLUSIONS)
def test_every_exclusion_needs_a_stated_scope(name):
    """Silence is written "not_stated"; it's never read into a gap."""
    record = _record(included=("state_local", "students"))
    del record["scope"][name]
    with pytest.raises(PriorError, match=name):
        read_prior(record)


@pytest.mark.parametrize("role", ["check", "Prior", "", None, True])
def test_a_check_or_an_unknown_role_gives_no_prior(role):
    with pytest.raises(PriorRoleError):
        read_prior(_record(role=role))


@pytest.mark.parametrize(
    "years", [(1967, 1970), (1970, 2027), (1979, 1970), ("1970", 1979)]
)
def test_unusable_years_are_refused(years):
    with pytest.raises(PriorYearError):
        read_prior(_record(first_year=years[0], last_year=years[1]))


@pytest.mark.parametrize(
    "numerator",
    [-1, 2**20 + 1, 0.5, 12345.0, Fraction(1, 2), "12345", True, None],
)
def test_a_numerator_off_the_grid_is_refused(numerator):
    with pytest.raises(PriorError):
        read_prior(_record(noncovered_numerator=numerator))


@pytest.mark.parametrize("numerator", [0, 1, 2**20])
def test_the_grid_includes_both_ends(numerator):
    prior = read_prior(_record(noncovered_numerator=numerator))
    assert prior.noncovered_numerator == numerator


@pytest.mark.parametrize("denominator", [1000, 2**19, 2.0**20, "1048576"])
def test_another_denominator_is_refused(denominator):
    with pytest.raises(PriorError, match="2\\*\\*20"):
        read_prior(_record(probability_denominator=denominator))


def test_a_malformed_scope_is_refused():
    with pytest.raises(PriorError):
        read_prior(_record(scope=["state_local"]))
    wrong = _record()
    wrong["scope"]["students"] = "unknown"
    with pytest.raises(PriorError, match="students"):
        read_prior(wrong)
    extra = _record()
    extra["scope"]["no_such_exclusion"] = "included"
    with pytest.raises(UnknownExclusionError):
        read_prior(extra)
    with pytest.raises(PriorError, match="includes no exclusion"):
        read_prior(_record(included=()))


def test_a_malformed_cell_is_refused():
    with pytest.raises(PriorError):
        read_prior(_record(cell={}))
    with pytest.raises(UnknownFactError):
        read_prior(_record(cell={"no_such_fact": True}))
    with pytest.raises(FactValueError):
        read_prior(_record(cell={"government_level": "no_such_level"}))


def test_two_priors_that_fit_one_component_are_refused():
    first = _record()
    same = _record(prior_id="invented_two", noncovered_numerator=54321)
    with pytest.raises(PriorError, match="same component"):
        read_prior_table([first, same])
    wider = {**same, "cell": {"government_level": "state"}}
    with pytest.raises(PriorError, match="same component"):
        read_prior_table([first, wider])
    one_year = {**same, "first_year": 1979, "last_year": 1985}
    with pytest.raises(PriorError, match="same component"):
        read_prior_table([first, one_year])
    with pytest.raises(PriorError, match="same prior_id"):
        read_prior_table(
            [first, {**first, "first_year": 1980, "last_year": 1985}]
        )


def test_separate_cells_and_years_make_a_table():
    later = _record(prior_id="later", first_year=1980, last_year=1985)
    other = _record(prior_id="other", cell={**CELL, "occupation": "craft"})
    table = read_prior_table([_record(), later, other])
    assert len(table.priors) == 3
    assert read_prior_table([]) == PriorTable.empty()


@pytest.mark.parametrize("records", ["", b"", {}, None, 5, _record()])
def test_a_table_is_a_list_of_records(records):
    with pytest.raises(PriorError):
        read_prior_table(records)


def test_a_record_is_an_object():
    with pytest.raises(PriorError):
        read_prior_table(["invented"])


# --- Applying -----------------------------------------------------------


def test_every_standing_against_every_scope():
    """Three exclusions, each with every standing and every scope: the
    prior is applied exactly if nothing is established or a question of
    law, something is open, and the prior includes all that's open and
    nothing that the facts rule out."""
    names = ("state_local", "students", "tips_pay")
    component = _component()
    seen = set()
    for scopes in itertools.product(PriorScope, repeat=3):
        # A prior has to include something, so a fourth exclusion that the
        # rare rule sets aside keeps the record valid.
        record = _record(included=("railroad",))
        record["scope"].update(
            {n: s.value for n, s in zip(names, scopes, strict=True)}
        )
        table = read_prior_table([record])
        for standings in itertools.product(ExclusionStanding, repeat=3):
            given_now = dict(zip(names, standings, strict=True))
            given_now["railroad"] = ExclusionStanding.SET_ASIDE
            use = use_prior(table, component, _standings(**given_now))
            too_wide = any(
                scope is PriorScope.INCLUDED and standing is RULED_OUT
                for scope, standing in zip(scopes, standings, strict=True)
            )
            open_scopes = {
                scope
                for scope, standing in zip(scopes, standings, strict=True)
                if standing in WAITING
            }
            if ExclusionStanding.ESTABLISHED in standings:
                expected = PriorOutcome.EXCLUSION_ESTABLISHED
            elif ExclusionStanding.LAW_OPEN in standings:
                expected = PriorOutcome.UNRESOLVED
            elif not open_scopes:
                expected = PriorOutcome.NOTHING_OPEN
            elif open_scopes == {PriorScope.INCLUDED} and not too_wide:
                expected = PriorOutcome.APPLIED
            else:
                expected = PriorOutcome.UNRESOLVED
            assert use.outcome is expected
            applied = expected is PriorOutcome.APPLIED
            assert (use.numerators is not None) == applied
            assert use.reasons
            code = ReasonCode.PRIOR_INCLUDES_RULED_OUT
            assert (code in {r.code for r in use.reasons}) == (
                use.prior is not None and too_wide
            )
            seen.add(expected)
    assert seen == set(PriorOutcome)


def test_an_applied_prior_divides_the_probability():
    table = read_prior_table([_record()])
    use = use_prior(table, _component(), _standings(state_local=WAITING[1]))
    assert use.outcome is PriorOutcome.APPLIED
    assert use.prior is table.priors[0]
    assert use.numerators.noncovered == 12345
    assert use.numerators.covered_wage == PROBABILITY_DENOMINATOR - 12345
    assert use.numerators.covered_self_employment == 0
    assert use.numerators.unresolved == 0
    assert [r.code for r in use.reasons] == [ReasonCode.PRIOR_APPLIED]
    assert use.reasons[0].exclusion_id == "state_local"


def test_an_established_exclusion_never_consults_the_table():
    """Not even to find that its years leave out the component's."""
    table = read_prior_table([_record()])
    late = _component(income_year=1990)
    use = use_prior(
        table,
        late,
        _standings(
            students=ExclusionStanding.ESTABLISHED, state_local=WAITING[1]
        ),
    )
    assert use.outcome is PriorOutcome.EXCLUSION_ESTABLISHED
    assert use.prior is None
    assert [r.exclusion_id for r in use.reasons] == ["students"]
    nothing = use_prior(table, late, _standings())
    assert nothing.outcome is PriorOutcome.NOTHING_OPEN
    assert nothing.prior is None


def test_a_prior_needed_outside_its_years_is_an_error():
    table = read_prior_table([_record()])
    for year in (1970, 1979):
        use = use_prior(
            table,
            _component(income_year=year),
            _standings(state_local=WAITING[1]),
        )
        assert use.outcome is PriorOutcome.APPLIED
    for year in (1969, 1980):
        with pytest.raises(PriorYearError):
            use_prior(
                table,
                _component(income_year=year),
                _standings(state_local=WAITING[1]),
            )


@pytest.mark.parametrize("facts", [{}, {"government_level": "state"}])
def test_a_cell_the_component_doesnt_record_doesnt_fit(facts):
    for table in (read_prior_table([_record()]), PriorTable.empty()):
        use = use_prior(
            table,
            _component(facts=facts),
            _standings(state_local=WAITING[1]),
        )
        assert use.outcome is PriorOutcome.UNRESOLVED
        assert use.prior is None
        assert [r.code for r in use.reasons] == [ReasonCode.NO_PRIOR_FITS]


@pytest.mark.parametrize(
    ("scope", "standing", "code"),
    [
        (
            "not_stated",
            ExclusionStanding.UNKNOWN,
            ReasonCode.PRIOR_SCOPE_NOT_STATED,
        ),
        (
            "not_stated",
            ExclusionStanding.UNLIKELY,
            ReasonCode.PRIOR_SCOPE_NOT_STATED,
        ),
        (
            "not_included",
            ExclusionStanding.UNKNOWN,
            ReasonCode.FACT_MISSING,
        ),
        (
            "not_included",
            ExclusionStanding.UNLIKELY,
            ReasonCode.EXCLUSION_NOT_RULED_OUT,
        ),
    ],
)
def test_the_reason_names_what_blocks_the_prior(scope, standing, code):
    record = _record()
    record["scope"]["students"] = scope
    table = read_prior_table([record])
    use = use_prior(
        table,
        _component(),
        _standings(state_local=WAITING[1], students=standing),
    )
    assert use.outcome is PriorOutcome.UNRESOLVED
    assert use.prior is table.priors[0]
    assert [(r.code, r.exclusion_id) for r in use.reasons] == [
        (code, "students")
    ]
    freed = use_prior(table, _component(), _standings(state_local=WAITING[1]))
    assert freed.outcome is PriorOutcome.APPLIED


def test_a_prior_never_answers_a_question_of_law():
    """Not even one about an exclusion that the prior includes."""
    use = use_prior(
        read_prior_table([_record()]),
        _component(),
        _standings(state_local=ExclusionStanding.LAW_OPEN),
    )
    assert use.outcome is PriorOutcome.UNRESOLVED
    assert [r.code for r in use.reasons] == [ReasonCode.LAW_OPEN]


@given(st.integers(0, 2**20), st.integers(0, 2**20))
def test_a_higher_prior_never_raises_coverage(one, two):
    low, high = sorted((one, two))
    covered = [
        use_prior(
            read_prior_table([_record(noncovered_numerator=numerator)]),
            _component(),
            _standings(state_local=WAITING[1]),
        ).numerators.covered_wage
        for numerator in (low, high)
    ]
    assert covered[0] >= covered[1]


@given(st.permutations(list(EXCLUSIONS)), st.data())
def test_the_order_of_the_exclusions_changes_nothing(order, data):
    standings = {
        name: data.draw(st.sampled_from(ExclusionStanding)) for name in order
    }
    table = read_prior_table([_record()])
    use = use_prior(table, _component(), standings)
    in_order = {name: standings[name] for name in EXCLUSIONS}
    assert use == use_prior(table, _component(), in_order)


def test_incomplete_or_malformed_input_is_an_error():
    table = PriorTable.empty()
    missing = _standings()
    del missing["students"]
    with pytest.raises(SettingsError, match="students"):
        use_prior(table, _component(), missing)
    with pytest.raises(UnknownExclusionError):
        use_prior(table, _component(), _standings(no_such=RULED_OUT))
    with pytest.raises(SettingsError):
        use_prior(table, _component(), _standings(students="unknown"))
    with pytest.raises(SettingsError):
        use_prior(table, _component(), list(EXCLUSIONS))
    with pytest.raises(PriorError):
        use_prior(None, _component(), _standings())
    with pytest.raises(ComponentError):
        use_prior(
            table,
            _component(remuneration_type="self_employment"),
            _standings(),
        )
    for error in (PriorError, PriorRoleError, PriorYearError, SettingsError):
        assert issubclass(error, CoverageContractError)
