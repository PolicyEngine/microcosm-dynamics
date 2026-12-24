"""Each worked SSI example gets one outcome, and none is lost or flattered.

No rules engine runs here. The runner's own checks, in ``prepare``, need
none. A test of a missing interpreter points at a path that isn't there.
"""

from dataclasses import replace
from fractions import Fraction

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources.ssi.example_outcomes import (
    PASSES,
    TOLERANCE,
    UNSCORED,
    AcceptedNotRun,
    EngineFailed,
    MonthlyAmounts,
    Outcome,
    Refused,
    classify,
    read_engine_result,
    tally,
    tally_prepare,
)
from populace_dynamics.income_resources.ssi.records import SSIResult
from populace_dynamics.income_resources.ssi.runner import SSIRunner
from populace_dynamics.income_resources.ssi.worked_examples import (
    build_case,
    load_examples,
)

EXAMPLES = load_examples()
BY_KEY = {example.key: example for example in EXAMPLES.examples}
TODAY = tally_prepare(EXAMPLES)

# The runner accepts these households today, but should refuse them. For
# most, its engine or its inputs can't reach the law's answer. C5b's answer
# may come out right, but its record is the same as C5a's, whose answer
# differs. A new guard shortens this list.
ACCEPTED_BUT_SHOULD_BE_REFUSED = {
    "C1",
    "C2",
    "C3",
    "C5a",
    "C5b",
    "C6",
    "C7",
    "C8",
    "C9",
    "C10",
    "C11",
    "C12",
    "C13",
}


def test_households_accepted_today_that_should_be_refused():
    assert (
        set(TODAY.keys(Outcome.ACCEPTED_SHOULD_REFUSE))
        == ACCEPTED_BUT_SHOULD_BE_REFUSED
    )


def test_every_household_lands_where_its_group_says():
    landed = {
        item.example.key: (item.example.group, item.outcome)
        for item in TODAY.outcomes
    }
    expected = {
        "A": Outcome.ACCEPTED_NOT_RUN,
        "B": Outcome.ACCEPTED_NOT_RUN,
        "C": Outcome.ACCEPTED_SHOULD_REFUSE,
        "D": Outcome.REFUSED_AS_EXPECTED,
        "E": Outcome.REFUSED_AS_EXPECTED,
        "F": Outcome.NO_INPUT,
    }
    wrong = {
        key: outcome
        for key, (group, outcome) in landed.items()
        if outcome is not expected[group]
    }
    assert not wrong
    assert TODAY.counts == {
        Outcome.ACCEPTED_NOT_RUN: 70,
        Outcome.ACCEPTED_SHOULD_REFUSE: 13,
        Outcome.REFUSED_AS_EXPECTED: 21,
        Outcome.NO_INPUT: 12,
    }
    assert TODAY.denominator == 116


def test_each_guard_in_the_runner_stops_some_household():
    named = {
        example.refusal.name: example.refusal.in_runner
        for example in EXAMPLES.examples
        if example.refusal is not None
    }
    stopped = {
        item.example.refusal.name
        for item in TODAY.outcomes
        if item.outcome is Outcome.REFUSED_AS_EXPECTED
    }
    assert stopped == {name for name, exists in named.items() if exists}
    assert stopped == {"couple", "under_65", "retirement_account"}


def test_the_pass_mark_is_fixed():
    """Written out here, so that loosening it fails."""
    assert TOLERANCE == Fraction(1, 100)
    assert PASSES == {
        Outcome.AGREES,
        Outcome.REFUSED_AS_EXPECTED,
        Outcome.NO_INPUT,
    }
    assert UNSCORED == {Outcome.ACCEPTED_NOT_RUN}


def test_nothing_run_is_not_agreement():
    assert TODAY.counts[Outcome.AGREES] == 0
    assert TODAY.sent_to_engine == 0
    assert TODAY.agreement_over_all == 0
    assert TODAY.agreement_over_sent is None
    assert Outcome.ACCEPTED_NOT_RUN not in PASSES
    assert not UNSCORED & PASSES


def test_a_missing_interpreter_is_a_failure_for_every_accepted_household(
    tmp_path,
):
    accepted = [
        example for example in EXAMPLES.examples if example.group in "ABC"
    ]
    runner = SSIRunner(python=tmp_path / "no-interpreter-here")
    results = runner.run_many(
        [build_case(item, EXAMPLES.runner_defaults) for item in accepted]
    )
    counted = tally(
        accepted,
        {
            result.case_id: read_engine_result(result)
            for result in results.outcomes
        },
    )
    assert counted.counts == {Outcome.ENGINE_FAILED: len(accepted)}
    assert counted.agreement_over_sent == 0


def test_annual_engine_results_become_months():
    result = SSIResult(
        "INVENTED", 2026, ("p1", "p2"), (120.0, 6.0), {}, (), {}
    )
    assert read_engine_result(result) == MonthlyAmounts(
        {"p1": Fraction(10), "p2": Fraction(1, 2)}
    )


# Counting rules ----------------------------------------------------------------

WORDS = st.text(max_size=20)
CENTS = st.integers(-300, 300).map(lambda cents: Fraction(cents, 100))


def observations(example):
    """Any observation an example could meet, right or wrong."""
    if example.missing_fact is not None:
        return st.none()
    choices = [
        st.just(AcceptedNotRun()),
        st.builds(EngineFailed, WORDS),
        st.builds(Refused, WORDS, st.tuples(WORDS), WORDS),
        CENTS.map(
            lambda gap: MonthlyAmounts(
                {
                    answer.person: Fraction(answer.value) + gap
                    for answer in example.answers
                }
            )
        ),
    ]
    if example.refusal is not None:
        named = example.refusal
        choices.append(
            st.just(Refused(named.condition, named.inputs, named.detail))
        )
        choices.append(st.just(EngineFailed(named.detail)))
    return st.one_of(choices)


@st.composite
def observed_rows(draw, min_size=0):
    rows = draw(
        st.lists(
            st.sampled_from(EXAMPLES.examples),
            unique_by=lambda example: example.example_id,
            min_size=min_size,
            max_size=8,
        )
    )
    seen = {row.example_id: draw(observations(row)) for row in rows}
    return rows, {name: item for name, item in seen.items() if item}


@given(observed_rows(min_size=1))
@settings(deadline=None)
def test_outcomes_sum_and_a_new_row_adds_one(drawn):
    rows, seen = drawn
    counted = tally(rows, seen)
    assert sum(counted.counts.values()) == counted.denominator == len(rows)
    assert (
        sum(sum(row.values()) for row in counted.by_configuration.values())
        == counted.denominator
    )
    last = rows[-1].example_id
    fewer = tally(
        rows[:-1], {name: item for name, item in seen.items() if name != last}
    )
    assert counted.outcomes[:-1] == fewer.outcomes
    gained = counted.counts - fewer.counts
    assert sum(gained.values()) == 1
    assert not fewer.counts - counted.counts


@given(observed_rows(), st.randoms(use_true_random=False))
@settings(deadline=None)
def test_order_changes_no_outcome(drawn, random):
    rows, seen = drawn
    mixed = list(rows)
    random.shuffle(mixed)

    def by_id(counted):
        return {
            item.example.example_id: item.outcome for item in counted.outcomes
        }

    assert by_id(tally(rows, seen)) == by_id(tally(mixed, seen))


@given(observed_rows())
@settings(deadline=None)
def test_agreement_shares_count_only_agreement(drawn):
    counted = tally(*drawn)
    agrees = sum(
        isinstance(drawn[1].get(item.example.example_id), MonthlyAmounts)
        and item.outcome is Outcome.AGREES
        for item in counted.outcomes
    )
    assert counted.counts[Outcome.AGREES] == agrees
    if counted.denominator:
        assert counted.agreement_over_all == Fraction(
            agrees, counted.denominator
        )
    if counted.sent_to_engine:
        assert counted.agreement_over_sent == Fraction(
            agrees, counted.sent_to_engine
        )
    else:
        assert counted.agreement_over_sent is None


OBSERVED = [row for row in EXAMPLES.examples if row.missing_fact is None]
REFUSABLE = [row for row in OBSERVED if row.refusal is not None]
NUMBERS = [row for row in OBSERVED if row.refusal is None]


@given(st.sampled_from(OBSERVED), WORDS)
@settings(deadline=None)
def test_a_failed_engine_never_passes(example, words):
    texts = [words]
    if example.refusal is not None:
        texts.append(example.refusal.detail)
    for detail in texts:
        outcome = classify(example, EngineFailed(detail)).outcome
        assert outcome is Outcome.ENGINE_FAILED
        assert outcome not in PASSES


@given(st.sampled_from(REFUSABLE), WORDS.filter(bool))
@settings(deadline=None)
def test_a_refusal_matches_on_all_three_parts(example, extra):
    named = example.refusal
    exact = Refused(named.condition, named.inputs, named.detail)
    assert classify(example, exact).outcome is Outcome.REFUSED_AS_EXPECTED
    for changed in (
        replace(exact, condition=named.condition + extra),
        replace(exact, inputs=(*named.inputs, extra)),
        replace(exact, detail=named.detail + extra),
        # What the runner's own record holds, prefix and all.
        replace(
            exact,
            detail=f"{named.condition}: {', '.join(named.inputs)}: "
            f"{named.detail}",
        ),
    ):
        outcome = classify(example, changed).outcome
        assert outcome is Outcome.REFUSED_UNEXPECTEDLY


@given(st.sampled_from(NUMBERS), WORDS, WORDS)
@settings(deadline=None)
def test_a_household_due_a_number_is_never_rightly_refused(
    example, condition, detail
):
    outcome = classify(example, Refused(condition, (), detail)).outcome
    assert outcome is Outcome.REFUSED_UNEXPECTEDLY


@given(st.sampled_from(NUMBERS), st.data())
@settings(deadline=None)
def test_agreement_is_within_a_cent_for_every_person(example, data):
    right = {answer.person: answer.value for answer in example.answers}
    person = data.draw(st.sampled_from(sorted(right)))
    gap = data.draw(
        st.sampled_from([TOLERANCE, -TOLERANCE])
        | st.fractions(
            min_value=Fraction(-1, 10),
            max_value=Fraction(1, 10),
            max_denominator=1000,
        )
    )
    moved = {**right, person: right[person] + gap}
    outcome = classify(example, MonthlyAmounts(moved)).outcome
    assert outcome is (
        Outcome.AGREES if abs(gap) <= TOLERANCE else Outcome.DISAGREES
    )
    del moved[person]
    absent = classify(example, MonthlyAmounts(moved)).outcome
    assert absent is Outcome.DISAGREES


@given(st.sampled_from(REFUSABLE), CENTS)
@settings(deadline=None)
def test_an_accepted_household_that_should_be_refused_never_passes(
    example, gap
):
    """Not even when the engine happens to give the law's number."""
    amounts = {
        answer.person: Fraction(answer.value) + gap
        for answer in example.answers
    }
    for observed in (AcceptedNotRun(), MonthlyAmounts(amounts)):
        outcome = classify(example, observed).outcome
        assert outcome is Outcome.ACCEPTED_SHOULD_REFUSE
        assert outcome not in PASSES


def test_missing_stray_and_repeated_rows_are_refused():
    number, missing = BY_KEY["B1"], BY_KEY["F1"]
    accepted = AcceptedNotRun()
    with pytest.raises(ValueError, match="observe every example"):
        tally([number], {})
    with pytest.raises(ValueError, match="observe every example"):
        tally([missing], {missing.example_id: accepted})
    with pytest.raises(ValueError, match="without an example"):
        tally([number], {number.example_id: accepted, "stray": accepted})
    with pytest.raises(ValueError, match="only once"):
        tally([number, number], {number.example_id: accepted})
    assert classify(missing, None).refused_by == "suite"
