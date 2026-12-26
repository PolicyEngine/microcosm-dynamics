"""Each worked SSI example gets one outcome, and none is lost or flattered.

No rules engine runs here. The runner's own checks, in ``prepare``, need
none. A test of a missing interpreter points at a path that isn't there.
"""

from collections import Counter
from dataclasses import replace
from fractions import Fraction

import numpy as np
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
from populace_dynamics.income_resources.ssi.records import (
    Refusal,
    SSIResult,
)
from populace_dynamics.income_resources.ssi.runner import SSIRunner
from populace_dynamics.income_resources.ssi.worked_examples import (
    build_case,
    load_examples,
)

EXAMPLES = load_examples()
BY_KEY = {example.key: example for example in EXAMPLES.examples}
TODAY = tally_prepare(EXAMPLES)

# The refusal that each household should meet, written out by household.
EXPECTED_REFUSAL = {
    "C1": "interest",
    "C2": "negative_income",
    "C3": "veterans_benefits",
    "C5a": "immigration",
    "C5b": "immigration",
    "C6": "withdrawal",
    "C7": "shelter_inputs",
    "C8": "minimum",
    "C9": "food_2024",
    "C10": "joint_income",
    "C11": "immigration",
    "C12": "immigration",
    "C13": "joint_income",
    "D1": "couple",
    "D2": "couple",
    "D3": "couple",
    "D4": "couple",
    "D5": "couple",
    "D6": "under_65",
    "D7": "under_65",
    "D8": "couple",
    "D9": "couple",
    "D10": "couple",
    "D18": "couple",
    "D19": "couple",
    "D22": "under_65",
    "E1": "under_65",
    "E2": "under_65",
    "E7a": "couple",
    "E7b": "couple",
    "E17": "couple",
    "E18": "retirement_account",
    "E19": "retirement_account",
    "E26": "couple",
}
# The inputs that each refusal names, and whether the runner has it today.
REFUSALS = {
    "couple": (("resource_ownership",), True),
    "under_65": (("meets_ssi_disability_criteria",), True),
    "retirement_account": (("retirement_accounts",), True),
    "interest": (("interest_income", "dividend_income"), True),
    "negative_income": (("rental_income",), True),
    "veterans_benefits": (("veterans_benefits",), True),
    "immigration": (("immigration_status",), True),
    "withdrawal": (("retirement_distributions",), True),
    "shelter_inputs": (("ssi_receives_outside_shelter_support",), True),
    "minimum": (("ssi",), True),
    "food_2024": (("ssi_receives_food_from_others",), True),
    "joint_income": (("ssi_lives_in_medical_treatment_facility",), True),
}

# ``prepare`` accepts these households, and the runner refuses them once it
# has a result. So only a run of the engine can clear them.
REFUSED_ONLY_AFTER_A_RESULT = {"C8", "C10", "C13"}


def test_three_households_need_a_result_before_they_are_refused():
    assert (
        set(TODAY.keys(Outcome.ACCEPTED_SHOULD_REFUSE))
        == REFUSED_ONLY_AFTER_A_RESULT
    )


def test_every_household_lands_where_its_group_says():
    landed = {
        item.example.key: (item.example.group, item.outcome)
        for item in TODAY.outcomes
    }
    expected = {
        "A": Outcome.ACCEPTED_NOT_RUN,
        "B": Outcome.ACCEPTED_NOT_RUN,
        "C": Outcome.REFUSED_AS_EXPECTED,
        "D": Outcome.REFUSED_AS_EXPECTED,
        "E": Outcome.REFUSED_AS_EXPECTED,
        "F": Outcome.NO_INPUT,
    }
    wrong = {
        key: outcome
        for key, (group, outcome) in landed.items()
        if outcome is not expected[group]
    }
    assert wrong == dict.fromkeys(
        REFUSED_ONLY_AFTER_A_RESULT, Outcome.ACCEPTED_SHOULD_REFUSE
    )
    assert TODAY.counts == {
        Outcome.ACCEPTED_NOT_RUN: 70,
        Outcome.ACCEPTED_SHOULD_REFUSE: 3,
        Outcome.REFUSED_AS_EXPECTED: 31,
        Outcome.NO_INPUT: 12,
    }
    assert TODAY.denominator == 116


def test_each_household_names_its_own_refusal():
    named = {
        example.key: example.refusal
        for example in EXAMPLES.examples
        if example.refusal is not None
    }
    assert {key: item.name for key, item in named.items()} == EXPECTED_REFUSAL
    assert {
        item.name: (item.inputs, item.in_runner) for item in named.values()
    } == REFUSALS


def test_ten_guards_in_the_runner_stop_the_households_they_should():
    """The runner has other guards. No household here reaches them."""
    stopped = {
        item.example.key: item.reason
        for item in TODAY.outcomes
        if item.outcome is Outcome.REFUSED_AS_EXPECTED
    }
    there = {name for name, (_, in_runner) in REFUSALS.items() if in_runner}
    # Two of the runner's guards read a result, and none ran here.
    before_a_result = there - {"minimum", "joint_income"}
    assert stopped.keys() == {
        key
        for key, name in EXPECTED_REFUSAL.items()
        if name in before_a_result
    }
    # Ten guards, ten texts, and each household meets its own.
    assert len(set(stopped.values())) == len(before_a_result) == 10
    assert len(
        {(EXPECTED_REFUSAL[key], text) for key, text in stopped.items()}
    ) == len(before_a_result)


def test_households_are_counted_by_configuration():
    table = TODAY.by_configuration
    assert len(table) == 71
    assert table["Basic income"] == {Outcome.ACCEPTED_NOT_RUN: 15}
    assert table["Time-limited status"] == {Outcome.REFUSED_AS_EXPECTED: 2}
    assert table["Own retirement account"] == {Outcome.REFUSED_AS_EXPECTED: 2}
    assert table["State supplement"] == {Outcome.NO_INPUT: 2}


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
        item.example
        for item in TODAY.outcomes
        if item.outcome
        in (Outcome.ACCEPTED_NOT_RUN, Outcome.ACCEPTED_SHOULD_REFUSE)
    ]
    assert len(accepted) == 73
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


def annual_result(dollars):
    """What the runner returns for B1's one person."""
    return SSIResult(
        BY_KEY["B1"].example_id, 2026, ("p1",), (dollars,), {}, (), {}
    )


@pytest.mark.parametrize("as_held", [float, lambda x: float(np.float32(x))])
@pytest.mark.parametrize(
    ("dollars", "outcome"),
    [
        # B1's answer is 994 a month, or 11,928 a year.
        (11927.87, Outcome.DISAGREES),
        (11927.88, Outcome.AGREES),
        (11927.89, Outcome.AGREES),
        (11928.0, Outcome.AGREES),
        (11928.11, Outcome.AGREES),
        (11928.12, Outcome.AGREES),
        (11928.13, Outcome.DISAGREES),
    ],
)
def test_a_float_a_cent_away_agrees(as_held, dollars, outcome):
    """In double and in single precision. Neither holds most cents."""
    observed = read_engine_result(annual_result(as_held(dollars)))
    assert classify(BY_KEY["B1"], observed).outcome is outcome


def test_every_numeric_answer_has_the_same_float_boundary():
    for example in EXAMPLES.examples:
        if example.group not in "AB":
            continue
        for cents, outcome in (
            (12, Outcome.AGREES),
            (-12, Outcome.AGREES),
            (13, Outcome.DISAGREES),
            (-13, Outcome.DISAGREES),
        ):
            dollars = tuple(
                float(12 * answer.value + Fraction(cents, 100))
                for answer in example.answers
            )
            people = tuple(answer.person for answer in example.answers)
            result = SSIResult(
                example.example_id, 2026, people, dollars, {}, (), {}
            )
            observed = read_engine_result(result)
            assert classify(example, observed).outcome is outcome, example.key


@pytest.mark.parametrize("amount", [994.0, 994, True, "994", None])
def test_only_an_exact_fraction_is_an_engine_amount(amount):
    with pytest.raises(TypeError, match="exact fractions"):
        MonthlyAmounts({"p1": Fraction(994), "p2": amount})


def test_an_amount_cant_change_once_it_is_checked():
    """B10b's answer is no dollars, which ``False`` would equal."""
    amounts = {"p1": Fraction(5)}
    observed = MonthlyAmounts(amounts)
    amounts["p1"] = False
    assert classify(BY_KEY["B10b"], observed).outcome is Outcome.DISAGREES
    with pytest.raises(TypeError):
        observed.amounts["p1"] = False
    assert observed == MonthlyAmounts({"p1": Fraction(5)})


class Dollars(float):
    """A float with a name of its own."""


@pytest.mark.parametrize(
    "amount",
    [
        False,
        True,
        np.bool_(False),
        0,
        "0",
        None,
        # Both are floats to ``isinstance``, but neither is the plain type.
        Dollars(0),
        np.float64(0),
        np.float32(0),
    ],
)
def test_only_a_plain_float_is_read_from_an_engine(amount):
    with pytest.raises(TypeError, match="must be a plain float"):
        read_engine_result(annual_result(amount))


@pytest.mark.parametrize("key", ["B1", "C1", "D1"])
def test_an_unread_result_is_refused_rather_than_counted_as_not_run(key):
    example = BY_KEY[key]
    result = replace(annual_result(0.0), case_id=example.example_id)
    refusal = Refusal(example.example_id, "GAP", "Invented")
    for unread in (result, refusal, Fraction(994)):
        with pytest.raises(TypeError, match="isn't an observation"):
            classify(example, unread)


# Counting rules ----------------------------------------------------------------

WORDS = st.text(max_size=20)
NAMES = st.lists(WORDS, max_size=3).map(tuple)
CENTS = st.integers(-300, 300).map(lambda cents: Fraction(cents, 100))


def observations(example):
    """Any observation an example could meet, right or wrong."""
    if example.missing_fact is not None:
        return st.none()
    choices = [
        st.just(AcceptedNotRun()),
        st.builds(EngineFailed, WORDS),
        st.builds(Refused, WORDS, NAMES, WORDS, st.booleans()),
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
            st.builds(
                Refused,
                st.just(named.condition),
                st.just(named.inputs),
                st.just(named.detail),
                st.booleans(),
            )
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
    by_configuration = {row.configuration: Counter() for row in rows}
    for row in rows:
        only = classify(row, seen.get(row.example_id)).outcome
        by_configuration[row.configuration][only] += 1
    assert counted.by_configuration == by_configuration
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


def asked_an_engine(observed):
    """Written from the observation's type, apart from the module's count."""
    return isinstance(observed, (MonthlyAmounts, EngineFailed)) or (
        isinstance(observed, Refused) and observed.engine_asked
    )


@given(observed_rows())
@settings(deadline=None)
def test_agreement_shares_count_only_agreement(drawn):
    rows, seen = drawn
    counted = tally(rows, seen)
    agrees = sum(
        isinstance(seen.get(row.example_id), MonthlyAmounts)
        and row.refusal is None
        and all(
            abs(seen[row.example_id].amounts[item.person] - item.value)
            <= Fraction(1, 100)
            for item in row.answers
        )
        for row in rows
    )
    sent = sum(map(asked_an_engine, seen.values()))
    assert counted.counts[Outcome.AGREES] == agrees
    assert counted.sent_to_engine == sent
    if rows:
        assert counted.agreement_over_all == Fraction(agrees, len(rows))
    if sent:
        assert counted.agreement_over_sent == Fraction(agrees, sent)
    else:
        assert counted.agreement_over_sent is None


@given(observed_rows())
@settings(deadline=None)
def test_the_line_accounts_for_every_example_sent(drawn):
    """The four counts add up, however an example that was sent ended."""
    rows, seen = drawn
    counted = tally(rows, seen)
    agree = failed = refused = 0
    for row in rows:
        observed = seen.get(row.example_id)
        failed += isinstance(observed, EngineFailed)
        refused += isinstance(observed, Refused) and observed.engine_asked
        agree += classify(row, observed).outcome is Outcome.AGREES
    sent = sum(map(asked_an_engine, seen.values()))
    disagree = sent - agree - failed - refused
    assert counted.sent_line() == (
        f"{agree} agree, {disagree} disagree, {refused} refused after a "
        f"calculation, {failed} failed, of {sent} sent"
    )
    numbers = [
        row
        for row in rows
        if isinstance(seen.get(row.example_id), MonthlyAmounts)
    ]
    assert disagree == len(numbers) - agree


def test_the_line_with_nothing_sent_claims_nothing():
    assert TODAY.sent_line() == (
        "0 agree, 0 disagree, 0 refused after a calculation, 0 failed, "
        "of 0 sent"
    )


def test_a_refusal_after_a_result_matches_and_counts_as_sent():
    """The same refusal before a calculation matches, but wasn't sent."""
    example = BY_KEY["C10"]
    named = example.refusal
    before = Refused(named.condition, named.inputs, named.detail)
    for observed, sent in (
        (before, 0),
        (replace(before, engine_asked=True), 1),
    ):
        only = classify(example, observed)
        assert only.outcome is Outcome.REFUSED_AS_EXPECTED
        assert only.refused_by == "runner"
        counted = tally([example], {example.example_id: observed})
        assert counted.sent_to_engine == sent


def right_amounts(example):
    """The law's own answers, as if an engine had returned them."""
    return MonthlyAmounts(
        {answer.person: Fraction(answer.value) for answer in example.answers}
    )


@pytest.mark.parametrize("key", ["C1", "D1", "E1"])
def test_a_number_that_should_be_a_refusal_stays_in_the_denominator(key):
    number, refusable = BY_KEY["B1"], BY_KEY[key]
    right = {
        example.example_id: right_amounts(example)
        for example in (number, refusable)
    }
    counted = tally([number, refusable], right)
    assert counted.counts == {
        Outcome.AGREES: 1,
        Outcome.ACCEPTED_SHOULD_REFUSE: 1,
    }
    assert counted.sent_to_engine == 2
    assert counted.agreement_over_sent == Fraction(1, 2)
    # A household that was refused or never run wasn't sent.
    for unsent in (AcceptedNotRun(), Refused("GAP", (), "Invented")):
        counted = tally(
            [number, refusable], {**right, refusable.example_id: unsent}
        )
        assert counted.sent_to_engine == 1
        assert counted.agreement_over_sent == 1


def test_a_disagreement_and_a_failure_stay_in_the_denominator():
    right, wrong, failed = BY_KEY["B1"], BY_KEY["B2"], BY_KEY["C1"]
    counted = tally(
        [right, wrong, failed],
        {
            right.example_id: right_amounts(right),
            wrong.example_id: MonthlyAmounts({"p1": Fraction(994)}),
            failed.example_id: EngineFailed("Invented"),
        },
    )
    assert counted.counts == {
        Outcome.AGREES: 1,
        Outcome.DISAGREES: 1,
        Outcome.ENGINE_FAILED: 1,
    }
    assert counted.sent_to_engine == 3
    assert counted.agreement_over_sent == Fraction(1, 3)


def test_an_engine_that_answers_every_household_is_sent_all_of_them():
    counted = tally(
        EXAMPLES.examples,
        {
            example.example_id: right_amounts(example)
            for example in EXAMPLES.examples
            if example.missing_fact is None
        },
    )
    assert counted.sent_to_engine == 104
    assert counted.agreement_over_sent == Fraction(70, 104)
    # A number where a refusal was due isn't agreement.
    assert counted.sent_line() == (
        "70 agree, 34 disagree, 0 refused after a calculation, 0 failed, "
        "of 104 sent"
    )
    assert counted.agreement_over_all == Fraction(70, 116)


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


@given(st.sampled_from(NUMBERS), WORDS, NAMES, WORDS)
@settings(deadline=None)
def test_a_household_due_a_number_is_never_rightly_refused(
    example, condition, inputs, detail
):
    outcome = classify(example, Refused(condition, inputs, detail)).outcome
    assert outcome is Outcome.REFUSED_UNEXPECTEDLY


def test_a_real_refusal_isnt_right_for_a_household_due_a_number():
    real = {
        item.example.refusal
        for item in TODAY.outcomes
        if item.outcome is Outcome.REFUSED_AS_EXPECTED
    }
    assert {named.name for named in real} == {
        "couple",
        "under_65",
        "retirement_account",
        "immigration",
        "negative_income",
        "interest",
        "veterans_benefits",
        "withdrawal",
        "food_2024",
        "shelter_inputs",
    }
    for named in real:
        observed = Refused(named.condition, named.inputs, named.detail)
        for example in NUMBERS:
            outcome = classify(example, observed).outcome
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
