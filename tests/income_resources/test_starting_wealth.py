"""Starting wealth, accounts and pension status of invented families."""

from __future__ import annotations

import re
from dataclasses import FrozenInstanceError
from functools import cache

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.data import employer_dc, family_income
from populace_dynamics.data import psid_income_wealth as later_wealth
from populace_dynamics.data.psid_income_items import wave_registry
from populace_dynamics.data.psid_income_items_registry import MISSING
from populace_dynamics.income_resources.starting_wealth import (
    StartingWealthError,
    pension_concepts,
    starting_state,
)

WAVES = (2013, 2015, 2017, 2019, 2021, 2023)
SLOTS = ("job", "job_second", "previous_1", "previous_2", "previous_more")
OTHER_PROPERTY = (
    "farm_business_asset",
    "other_real_estate_asset",
    "vehicles",
    "other_assets",
)
DEBTS = (
    *("farm_business_debt", "other_real_estate_debt", "credit_card_debt"),
    *("student_loan_debt", "medical_debt", "legal_debt"),
    *("family_loan_debt", "other_debt"),
)


def liquid(wave):
    bonds = ("cd_bonds_treasury",) if wave >= 2019 else ()
    return ("checking_saving", "stocks", *bonds)


# --- invented answers, decoded with the registry's codes --------------------


@cache
def items_of(wave):
    return {item.key: item for item in wave_registry(wave).items}


def decode(item, number):
    """The reader's pair for one code: a value, if it is one, and a state."""
    (code,) = [c for c in item.codes if c.low <= number <= c.high]
    return (None if code.meaning in MISSING else number), code.meaning


def items_frame(wave, families):
    """One row a family; ``families`` maps interviews to named codes.

    An adult's opening questions are answered "no" (code 5) and the
    others not asked (code 0), except where a family names a code. A wife
    whose family has ``wife=False`` gets code 0 everywhere.
    """
    columns = {"wave": [], "interview": []}
    for interview, named in families.items():
        columns["wave"].append(wave)
        columns["interview"].append(interview)
        named = dict(named)
        wife = named.pop("wife", True)
        for key in pension_concepts():
            opening = key.endswith(
                ("coverage", "tax_deferred", "pensions_receipt")
            )
            number = named.pop(key, 5 if opening else 0)
            if key.startswith("wife_") and not wife:
                number = 0
            value, state = decode(items_of(wave)[key], number)
            columns.setdefault(key, []).append(value)
            columns.setdefault(f"{key}_state", []).append(state)
        assert not named, named
    frame = pd.DataFrame(columns)
    for key in pension_concepts():
        frame[key] = frame[key].astype("Int64")
        frame[f"{key}_state"] = frame[f"{key}_state"].astype("string")
    return frame


def wealth_frame(wave, families):
    """One row a family; amounts not named are 0 and the totals fit."""
    rows = []
    for interview, named in families.items():
        row = dict.fromkeys(
            (*liquid(wave), "ira_annuity", *OTHER_PROPERTY, *DEBTS), 0
        )
        row["home_equity"] = 0
        row.update(named)
        assets = (*liquid(wave), "ira_annuity", *OTHER_PROPERTY)
        total = sum(row[a] for a in assets) - sum(row[d] for d in DEBTS)
        row.setdefault("wealth1", total)
        row.setdefault("wealth2", total + row["home_equity"])
        rows.append({"wave": wave, "interview": interview, **row})
    return pd.DataFrame(rows)


CASE_1_WEALTH = {
    "farm_business_asset": 50_000,
    "vehicles": 20_000,
    "checking_saving": 12_000,
    "cd_bonds_treasury": 8_000,
    "stocks": 30_000,
    "ira_annuity": 100_000,
    "farm_business_debt": 20_000,
    "credit_card_debt": 10_000,
    "home_equity": -10_000,
}
CASE_1_ITEMS = {
    "head_coverage": 1,
    "head_current_type": 7,
    "head_current_amount": 40_000,
    "head_previous_coverage": 1,
    "head_previous_plans": 1,
    "head_another_plan": 5,
    "head_1_type": 5,
    "head_1_dc_disposition": 2,
    "head_1_dc_amount": 25_000,
}


def one(wave=2019, wealth=None, **items):
    """The state of a single family, by its named amounts and codes."""
    return starting_state(
        wealth_frame(wave, {7: wealth or {}}), items_frame(wave, {7: items})
    )


def household(state, interview=7):
    rows = state.households.set_index("interview")
    return rows.loc[interview]


def plan(state, adult, slot, interview=7):
    rows = state.plans.set_index(["interview", "adult", "slot"])
    row = rows.loc[(interview, adult, slot)]
    return row["account_state"], row["balance"], row["pension_state"]


def person(state, adult, interview=7):
    row = state.people.set_index(["interview", "adult"]).loc[
        (interview, adult)
    ]
    return row["present"], row["has_pension_income"]


def refused(call, code):
    with pytest.raises(StartingWealthError) as caught:
        call()
    assert isinstance(caught.value, ValueError)
    assert caught.value.code == code


# --- the six families worked out by hand -------------------------------------


def test_parts_of_net_worth_and_accounts():
    state = one(wealth=CASE_1_WEALTH, **CASE_1_ITEMS)
    row = household(state)
    assert row["liquid_assets"] == 50_000
    assert row["ira_annuity"] == 100_000
    assert row["other_property"] == 70_000
    assert row["home_equity"] == -10_000
    assert row["debts"] == 30_000
    assert row["wealth_state"] == "complete"
    assert row["net_worth"] == 180_000
    assert plan(state, "head", "job") == ("balance", 40_000, "covered")
    assert plan(state, "head", "previous_1") == ("moved_to_ira", pd.NA, "none")
    assert plan(state, "head", "previous_2") == ("none", pd.NA, "none")
    assert row["accounts_known"] == 40_000
    assert row["accounts_unknown"] == 0
    assert row["net_worth_with_accounts"] == 220_000
    assert state.households["net_worth"].dtype == pd.Int64Dtype()


def test_a_missing_part_and_totals_that_do_not_fit():
    whole = wealth_frame(2019, {7: CASE_1_WEALTH})
    items = items_frame(2019, {7: CASE_1_ITEMS})
    missing = whole.astype({"stocks": "Int64"})
    missing["stocks"] = pd.NA
    row = household(starting_state(missing, items))
    assert row["wealth_state"] == "part_missing"
    assert row["liquid_assets"] is pd.NA
    assert row["net_worth"] is pd.NA
    assert row["net_worth_with_accounts"] is pd.NA
    before = household(starting_state(whole, items))
    for group in ("ira_annuity", "other_property", "home_equity", "debts"):
        assert row[group] == before[group]

    for off, state, worth in (
        (10, "complete", 180_000),
        (-10, "complete", 180_000),
        (11, "does_not_add_up", pd.NA),
        (-11, "does_not_add_up", pd.NA),
    ):
        moved = whole.assign(
            wealth1=whole["wealth1"] + off, wealth2=whole["wealth2"] + off
        )
        row = household(starting_state(moved, items))
        assert (row["wealth_state"], row["net_worth"]) == (state, worth)
        # The second total has its own check.
        moved = whole.assign(wealth2=whole["wealth2"] + off)
        row = household(starting_state(moved, items))
        assert (row["wealth_state"], row["net_worth"]) == (state, worth)
    for total in ("wealth1", "wealth2", "home_equity"):
        gone = whole.astype({total: "Int64"})
        gone[total] = pd.NA
        row = household(starting_state(gone, items))
        assert row["wealth_state"] == "part_missing"
        assert row["liquid_assets"] == 50_000


@pytest.mark.parametrize("wave", WAVES)
def test_each_missing_part_blanks_only_its_own_group(wave):
    groups = {
        "liquid_assets": liquid(wave),
        "ira_annuity": ("ira_annuity",),
        "other_property": OTHER_PROPERTY,
        "home_equity": ("home_equity",),
        "debts": DEBTS,
    }
    parts = [(group, part) for group in groups for part in groups[group]]
    # One family for each part, which lacks just that one.
    families = dict.fromkeys(range(1, len(parts) + 1), {})
    wealth = wealth_frame(wave, families)
    wealth = wealth.astype({part: "Int64" for _, part in parts})
    for row, (_, part) in enumerate(parts):
        wealth.loc[row, part] = pd.NA
    state = starting_state(wealth, items_frame(wave, families))
    for interview, (group, part) in enumerate(parts, 1):
        row = household(state, interview)
        assert row["wealth_state"] == "part_missing", part
        assert row["net_worth"] is pd.NA
        assert [name for name in groups if row[name] is pd.NA] == [group]


def test_the_second_total_is_checked_against_the_first():
    whole = wealth_frame(2019, {7: CASE_1_WEALTH})
    items = items_frame(2019, {7: CASE_1_ITEMS})
    # wealth1 is 10 off its parts, and wealth2 10, 11 and -11 off wealth1.
    for second, state in (
        (20, "complete"),
        (21, "does_not_add_up"),
        (-1, "does_not_add_up"),
    ):
        moved = whole.assign(
            wealth1=whole["wealth1"] + 10, wealth2=whole["wealth2"] + second
        )
        row = household(starting_state(moved, items))
        assert row["wealth_state"] == state


def test_an_unknown_balance_is_counted_and_not_read_as_zero():
    state = one(
        wealth=CASE_1_WEALTH,
        **CASE_1_ITEMS,
        wife_coverage=1,
        wife_current_type=5,
        wife_current_amount=999_999_998,
    )
    row = household(state)
    assert plan(state, "wife", "job") == ("balance_unknown", pd.NA, "none")
    assert row["accounts_known"] == 40_000
    assert row["accounts_unknown"] == 1
    assert row["net_worth_with_accounts"] is pd.NA
    assert row["net_worth"] == 180_000


@pytest.mark.parametrize(
    "named",
    [
        {"head_coverage": 8},  # plan_unknown
        {"head_1_type": 5, "head_1_dc_disposition": 7},  # outcome_unknown
        {"head_current_type": 5},  # balance_unknown
        {"head_tax_deferred": 1},  # balance_not_asked
    ],
)
def test_each_kind_of_unknown_account_is_counted(named):
    row = household(one(wealth=CASE_1_WEALTH, **named))
    assert row["accounts_unknown"] == 1
    assert row["net_worth_with_accounts"] is pd.NA
    assert row["net_worth"] == 180_000


def test_former_plans_with_a_formula():
    state = one(
        head_previous_coverage=1,
        head_previous_plans=2,
        head_1_type=1,
        head_1_status_1=1,
        head_1_status_2=2,
        head_1_dc_disposition=3,
        head_1_dc_amount=9_000,
        head_2_type=7,
        head_2_status_1=1,
        head_2_combo_disposition=3,
        head_2_combo_amount=30_000,
        head_2_dc_disposition=3,
        head_2_dc_amount=30_000,
    )
    assert plan(state, "head", "previous_1") == (
        *("balance", 9_000, "receiving"),
    )
    assert plan(state, "head", "previous_2") == (
        *("balance", 30_000, "expected"),
    )
    assert plan(state, "head", "previous_more") == ("none", pd.NA, "none")
    assert household(state)["accounts_known"] == 39_000
    assert household(state)["accounts_unknown"] == 0


def test_code_zero_is_a_balance_only_where_the_codebook_says_so():
    for wave, expected in (
        (2013, ("zero_balance", 0, "none")),
        (2019, ("balance_unknown", pd.NA, "none")),
    ):
        state = one(wave, head_coverage=1, head_current_type=5)
        assert plan(state, "head", "job") == expected
        assert household(state)["accounts_unknown"] == int(wave == 2019)


def test_no_spouse():
    state = one(wife=False)
    assert person(state, "head") == ("yes", "no")
    assert person(state, "wife") == ("no", "no_such_adult")
    for slot in SLOTS:
        assert plan(state, "wife", slot) == (
            *("no_such_adult", pd.NA, "no_such_adult"),
        )
    assert household(state)["accounts_unknown"] == 0
    assert household(state)["net_worth_with_accounts"] == 0
    # In 2013, code 0 also holds wives without income.
    state = one(2013, wife=False)
    assert person(state, "wife") == ("unknown", "presence_unknown")
    assert plan(state, "wife", "job") == (
        *("presence_unknown", pd.NA, "presence_unknown"),
    )
    assert household(state)["accounts_unknown"] == 0


def test_the_single_code_of_2021_for_no_answer():
    # That wave files "don't know" and "refused" as "unanswered".
    state = one(
        2021,
        head_previous_coverage=1,
        head_previous_plans=8,
        head_another_plan=5,
        head_1_type=1,
        head_1_status_1=9,
    )
    assert plan(state, "head", "previous_1") == ("none", pd.NA, "unknown")
    # No answer on the number, and no other plan, mean one plan.
    for slot in ("previous_2", "previous_more"):
        assert plan(state, "head", slot) == ("none", pd.NA, "none")


@pytest.mark.parametrize("wave", WAVES[1:])
def test_from_2015_code_zero_everywhere_means_no_wife(wave):
    state = one(wave, wife=False)
    assert person(state, "wife") == ("no", "no_such_adult")
    assert plan(state, "wife", "job")[0] == "no_such_adult"


@pytest.mark.parametrize("wave", WAVES[1:])
@pytest.mark.parametrize("number", [1, 5, 8, 9])
def test_a_wife_is_there_if_her_only_answer_is_on_pension_income(wave, number):
    concept = "wife_retirement_pensions_receipt"
    codes = {
        key: 0 for key in pension_concepts() if key.startswith("wife_")
    } | {concept: number}
    state = one(wave, **codes)
    word = {1: "yes", 5: "no"}.get(number, "unknown")
    assert person(state, "wife") == ("yes", word)
    # Her plans have their own states, not those of somebody absent.
    unasked = "not_asked_or_unknown" if wave <= 2017 else "not_asked"
    assert plan(state, "wife", "job") == (unasked, pd.NA, unasked)
    assert plan(state, "wife", "previous_1") == (
        *("not_asked", pd.NA, "not_asked"),
    )


# --- each rule ---------------------------------------------------------------


@pytest.mark.parametrize(
    "named, slot, expected",
    [
        # 1. The opening question, if the type isn't there.
        ({"coverage": 5}, "job", ("none", "none")),
        ({"coverage": 0}, "job", ("not_asked", "not_asked")),
        ({"coverage": 8}, "job", ("plan_unknown", "unknown")),
        ({"coverage": 1}, "job", ("plan_unknown", "unknown")),
        ({"tax_deferred": 5}, "job_second", ("none", "none")),
        ({"tax_deferred": 0}, "job_second", ("not_asked", "none")),
        ({"tax_deferred": 9}, "job_second", ("plan_unknown", "none")),
        ({"tax_deferred": 1}, "job_second", ("balance_not_asked", "none")),
        *(
            ({"previous_coverage": number}, slot, states)
            for number, states in (
                (5, ("none", "none")),
                (0, ("not_asked", "not_asked")),
                (9, ("plan_unknown", "unknown")),
                (1, ("plan_unknown", "unknown")),
            )
            for slot in ("previous_1", "previous_2", "previous_more")
        ),
        *(
            (
                {"previous_coverage": 1, "previous_plans": plans},
                slot,
                {
                    "none": ("none", "none"),
                    "unknown": ("plan_unknown", "unknown"),
                    "more": ("balance_not_asked", "unknown"),
                }[expected],
            )
            for plans, slot, expected in (
                (1, "previous_1", "unknown"),
                (1, "previous_2", "none"),
                (1, "previous_more", "none"),
                (2, "previous_2", "unknown"),
                (2, "previous_more", "none"),
                (3, "previous_2", "unknown"),
                (3, "previous_more", "more"),
                (5, "previous_more", "more"),
                (8, "previous_2", "unknown"),
                (8, "previous_more", "unknown"),
            )
        ),
        *(
            (
                {
                    "previous_coverage": 1,
                    "previous_plans": 9,
                    "another_plan": another,
                },
                slot,
                states,
            )
            for another, states in (
                (5, ("none", "none")),
                (1, ("plan_unknown", "unknown")),
                (8, ("plan_unknown", "unknown")),
            )
            for slot in ("previous_2", "previous_more")
        ),
        # 2. Where the account is.
        ({"current_type": 1}, "job", ("none", "covered")),
        ({"current_type": 8}, "job", ("plan_unknown", "unknown")),
        ({"current_type": 9}, "job", ("plan_unknown", "unknown")),
        ({"1_type": 1}, "previous_1", ("none", "unknown")),
        ({"1_type": 8}, "previous_1", ("plan_unknown", "unknown")),
        ({"2_type": 9}, "previous_2", ("plan_unknown", "unknown")),
        (
            {"1_type": 9, "1_dc_disposition": 3, "1_dc_amount": 5},
            "previous_1",
            ("plan_unknown", "unknown"),
        ),
        (
            {"1_type": 8, "1_dc_disposition": 3, "1_dc_amount": 5},
            "previous_1",
            ("balance", "unknown"),
        ),
        # A "both" plan never reads the account items.
        (
            {"1_type": 7, "1_dc_disposition": 3, "1_dc_amount": 5},
            "previous_1",
            ("outcome_unknown", "unknown"),
        ),
        # 3. What became of it.
        *(
            (
                {"2_type": kind, f"2_{part}_disposition": number},
                "previous_2",
                (state, pension),
            )
            for kind, part, pension in (
                (7, "combo", "unknown"),
                (5, "dc", "none"),
            )
            for number, state in (
                (1, "withdrawn" if part == "combo" else "transferred"),
                (2, "moved_to_ira"),
                (4, "annuitized"),
                (7, "outcome_unknown"),
                (8, "outcome_unknown"),
                (9, "outcome_unknown"),
                (0, "outcome_unknown"),
            )
        ),
        # The part paid by a formula.
        ({"1_type": 5, "1_status_1": 2}, "previous_1", (None, "none")),
        ({"1_type": 1, "1_status_1": 1}, "previous_1", (None, "expected")),
        ({"1_type": 1, "1_status_6": 2}, "previous_1", (None, "receiving")),
        ({"1_type": 9, "1_status_1": 2}, "previous_1", (None, "receiving")),
        ({"1_type": 1, "1_status_1": 3}, "previous_1", (None, "ended")),
        ({"1_type": 1, "1_status_1": 5}, "previous_1", (None, "ended")),
        ({"1_type": 1, "1_status_1": 7}, "previous_1", (None, "unknown")),
        ({"1_type": 1, "1_status_1": 8}, "previous_1", (None, "unknown")),
        (
            {"1_type": 1, "1_status_1": 4, "1_status_2": 7},
            "previous_1",
            (None, "unknown"),
        ),
        (
            {"1_type": 1, "1_status_1": 7, "1_status_2": 1},
            "previous_1",
            (None, "expected"),
        ),
    ],
)
@pytest.mark.parametrize("adult", ["head", "wife"])
def test_each_answer_gives_its_state(adult, named, slot, expected):
    codes = {f"{adult}_{key}": value for key, value in named.items()}
    if adult == "wife":
        # She's there, whatever the other answers say.
        codes.setdefault("wife_retirement_pensions_receipt", 1)
    state = one(**codes)
    account, _, pension = plan(state, adult, slot)
    if expected[0] is not None:
        assert account == expected[0]
    assert pension == expected[1]


@pytest.mark.parametrize("plan_number", [1, 2])
@pytest.mark.parametrize("adult", ["head", "wife"])
@pytest.mark.parametrize("wave", [2013, 2021, 2023])
def test_each_of_the_six_answers_on_status_is_read(wave, adult, plan_number):
    """The deciding answer stands in each place in turn, among others."""
    expected, receiving, ended, other = 1, 2, 3, 7
    cases = [
        (place, filler, answer, state)
        for place in range(1, 7)
        for filler, answer, state in (
            (expected, receiving, "receiving"),
            (other, receiving, "receiving"),
            (ended, expected, "expected"),
            (other, expected, "expected"),
            (ended, other, "unknown"),
            # One answer is enough not to be silent.
            (0, ended, "ended"),
        )
    ]
    # The codebook has codes for no answer in the first place only.
    cases += [(1, ended, number, "unknown") for number in (8, 9)]
    families = {
        interview: {
            f"{adult}_{plan_number}_type": 1,
            **{
                f"{adult}_{plan_number}_status_{number}": (
                    answer if number == place else filler
                )
                for number in range(1, 7)
            },
        }
        for interview, (place, filler, answer, _) in enumerate(cases, 1)
    }
    state = starting_state(
        wealth_frame(wave, dict.fromkeys(families, {})),
        items_frame(wave, families),
    )
    for interview, case in enumerate(cases, 1):
        slot = f"previous_{plan_number}"
        assert plan(state, adult, slot, interview)[2] == case[-1], case


@pytest.mark.parametrize(
    "number, state, balance",
    [
        (1, "balance", 1),
        (99_999_997, "balance_top_coded", 99_999_997),
        (99_999_998, "balance_unknown", pd.NA),
        (99_999_999, "balance_unknown", pd.NA),
        (0, "zero_balance", 0),
    ],
)
def test_the_amount_left_in_a_former_plan(number, state, balance):
    made = one(
        head_1_type=7, head_1_combo_disposition=3, head_1_combo_amount=number
    )
    assert plan(made, "head", "previous_1")[:2] == (state, balance)
    known = 0 if balance is pd.NA else balance
    assert household(made)["accounts_known"] == known


def test_whether_there_was_pension_income_last_year():
    for number, answer in ((1, "yes"), (5, "no"), (8, "unknown")):
        state = one(head_retirement_pensions_receipt=number)
        assert person(state, "head") == ("yes", answer)
    state = one(wife_retirement_pensions_receipt=0)
    assert person(state, "wife") == ("yes", "not_asked")
    # Other tables have a column of this name in dollars.
    assert "pension_income" not in state.people


@pytest.mark.parametrize("adult", ["head", "wife"])
@pytest.mark.parametrize("wave", WAVES)
def test_until_2017_not_asked_can_hide_a_job(wave, adult):
    codes = {f"{adult}_coverage": 0, f"{adult}_tax_deferred": 0}
    state = one(wave, wealth=CASE_1_WEALTH, **codes)
    unsure = wave <= 2017
    word = "not_asked_or_unknown" if unsure else "not_asked"
    assert plan(state, adult, "job") == (word, pd.NA, word)
    assert plan(state, adult, "job_second") == (word, pd.NA, "none")
    row = household(state)
    assert row["accounts_perhaps_unknown"] == (2 if unsure else 0)
    assert row["accounts_unknown"] == 0
    # The word marks the sum and doesn't take it away.
    assert row["net_worth_with_accounts"] == row["net_worth"]
    counts = state.counts.set_index(["table", "column", "state"])["rows"]
    assert counts["plans", "account_state", word] == 2
    assert counts["plans", "pension_state", word] == 1


@pytest.mark.parametrize("wave", WAVES)
def test_a_wife_who_was_not_asked_about_pensions(wave):
    state = one(wave, wife_retirement_pensions_receipt=0)
    word = "not_asked_or_unknown" if wave == 2013 else "not_asked"
    assert person(state, "wife") == ("yes", word)
    counts = state.counts.set_index(["table", "column", "state"])["rows"]
    assert counts["people", "has_pension_income", word] == 1
    assert household(state)["accounts_perhaps_unknown"] == 0


def test_the_list_of_unsure_questions_matches_the_codebook():
    checked = unsure = 0
    slots = {
        "coverage": "job",
        "tax_deferred": "job_second",
        "previous_coverage": "previous_1",
    }
    for wave in WAVES:
        for adult in ("head", "wife"):
            for concept in (*slots, "retirement_pensions_receipt"):
                key = f"{adult}_{concept}"
                zero = [c for c in items_of(wave)[key].codes if c.low == 0]
                if not zero:
                    continue
                clauses = zero[0].text.removeprefix("Inap.:").split(";")
                says_unknown = any(
                    re.match(r"(DK|NA)\b.* whether ", clause.strip())
                    for clause in clauses
                )
                state = one(wave, **{key: 0})
                if concept in slots:
                    got = plan(state, adult, slots[concept])[0]
                else:
                    got = person(state, adult)[1]
                assert got == (
                    "not_asked_or_unknown" if says_unknown else "not_asked"
                ), (wave, key)
                checked += 1
                unsure += says_unknown
    # A head is always asked about pensions.
    assert (checked, unsure) == (6 * 7, 13)


def test_the_code_zero_list_matches_the_codebook():
    phrases = {"no money accumulated yet", "zero", "nothing"}
    checked = 0
    for wave in WAVES:
        # One family for each amount, whose account holds code 0.
        families, expected = {}, {}
        for key, item in items_of(wave).items():
            if not key.endswith(
                ("current_amount", "combo_amount", "dc_amount")
            ):
                continue
            adult, _, rest = key.partition("_")
            (zero,) = [c for c in item.codes if c.low <= 0 <= c.high]
            clauses = zero.text.removeprefix("Inap.:").split(";")
            says_nothing = bool(phrases & {c.strip() for c in clauses})
            named = {f"{adult}_retirement_pensions_receipt": 1}
            if rest == "current_amount":
                slot = "job"
                named[f"{adult}_current_type"] = 5
            else:
                slot = f"previous_{rest[0]}"
                named[f"{adult}_{rest[0]}_type"] = 7 if "combo" in rest else 5
                named[f"{adult}_{rest.replace('amount', 'disposition')}"] = 3
            number = len(families) + 1
            families[number] = named
            expected[number] = (key, adult, slot, says_nothing)
        state = starting_state(
            wealth_frame(wave, dict.fromkeys(families, {})),
            items_frame(wave, families),
        )
        for number, (key, adult, slot, says_nothing) in expected.items():
            assert plan(state, adult, slot, number)[0] == (
                "zero_balance" if says_nothing else "balance_unknown"
            ), (wave, key)
            checked += 1
    assert checked == 6 * 2 * 5


def test_a_family_in_one_table_stays():
    state = starting_state(
        wealth_frame(2019, {3: CASE_1_WEALTH, 1: {}}),
        items_frame(2019, {1: {}, 2: CASE_1_ITEMS}),
    )
    assert state.households["interview"].tolist() == [1, 2, 3]
    no_wealth = household(state, 2)
    assert no_wealth["wealth_state"] == "no_wealth_record"
    assert no_wealth["net_worth"] is pd.NA
    assert no_wealth["liquid_assets"] is pd.NA
    assert no_wealth["accounts_known"] == 40_000
    no_items = household(state, 3)
    assert no_items["net_worth"] == 180_000
    assert no_items["accounts_known"] == 0
    assert no_items["accounts_unknown"] == 10
    assert no_items["net_worth_with_accounts"] is pd.NA
    for adult, present in (("head", "yes"), ("wife", "unknown")):
        assert person(state, adult, 3) == (present, "no_pension_record")
        for slot in SLOTS:
            assert plan(state, adult, slot, 3) == (
                *("no_pension_record", pd.NA, "no_pension_record"),
            )


def test_an_empty_table_loses_nobody():
    wealth, items = both()
    state = starting_state(wealth, items.iloc[:0])
    assert household(state)["accounts_unknown"] == 10
    state = starting_state(wealth.iloc[:0], items)
    assert household(state)["wealth_state"] == "no_wealth_record"


def test_order_and_shape():
    state = starting_state(
        wealth_frame(2023, {9: {}, 4: {}}), items_frame(2023, {4: {}, 9: {}})
    )
    keys = state.plans[["interview", "adult", "slot"]]
    assert [tuple(key) for key in keys.itertuples(index=False)] == [
        (interview, adult, slot)
        for interview in (4, 9)
        for adult in ("head", "wife")
        for slot in SLOTS
    ]
    assert state.people["adult"].tolist() == ["head", "wife"] * 2
    assert state.counts.columns.tolist() == [
        *("table", "column", "state", "rows"),
    ]
    with pytest.raises(FrozenInstanceError):
        state.plans = None
    # The reader's own names, once each.
    concepts = pension_concepts()
    assert isinstance(concepts, tuple)
    assert len(set(concepts)) == len(concepts) == 2 * (8 + 2 * 11)
    for wave in WAVES:
        assert set(concepts) <= set(items_of(wave))


@pytest.mark.parametrize("empty", [None, 0, 1])
def test_families_are_sorted_if_both_tables_share_an_order(empty):
    """Both tables come from one family file, so both can keep its order."""
    frames = [
        wealth_frame(2019, {9: {"stocks": 900}, 4: {"stocks": 400}}),
        items_frame(2019, {9: {}, 4: {}}),
    ]
    if empty is not None:
        frames[empty] = frames[empty].iloc[:0]
    state = starting_state(*frames)
    assert state.households["interview"].tolist() == [4, 9]
    assert state.people["interview"].tolist() == [4, 4, 9, 9]
    if empty != 0:
        assert state.households["net_worth"].tolist() == [400, 900]


@pytest.mark.parametrize("plans", [6, 7])
def test_2023_counts_up_to_seven_former_plans(plans):
    state = one(2023, head_previous_coverage=1, head_previous_plans=plans)
    account, _, pension = plan(state, "head", "previous_more")
    assert (account, pension) == ("balance_not_asked", "unknown")


@pytest.mark.parametrize(
    "plans, unknown", [(1, 1), (2, 2), (3, 3), (4, 3), (5, 3)]
)
def test_all_earlier_plans_after_the_second_share_a_place(plans, unknown):
    """Nobody described any of the former plans, only how many there are."""
    state = one(head_previous_coverage=1, head_previous_plans=plans)
    assert household(state)["accounts_unknown"] == unknown
    assert (state.plans["adult"] == "head").sum() == 5


# --- refusals ----------------------------------------------------------------


def both(wave=2019):
    return wealth_frame(wave, {7: {}}), items_frame(wave, {7: {}})


def test_waves():
    wealth, items = both()
    for wave in (2011, 2014, 2025):
        refused(
            lambda wave=wave: starting_state(
                wealth.assign(wave=wave), items.assign(wave=wave)
            ),
            "WAVE_NOT_COVERED",
        )
    refused(
        lambda: starting_state(wealth.assign(wave=2021), items), "WAVES_DIFFER"
    )
    two = pd.concat([wealth, wealth.assign(wave=2021, interview=8)])
    refused(lambda: starting_state(two, items), "WAVES_DIFFER")
    refused(
        lambda: starting_state(wealth.iloc[:0], items.iloc[:0]),
        "WAVE_NOT_COVERED",
    )


@pytest.mark.parametrize(
    "side, column",
    [
        *((0, name) for name in ("wave", "interview", "stocks", "wealth2")),
        *((0, name) for name in ("cd_bonds_treasury", "home_equity")),
        *((1, name) for name in ("wave", "interview", "head_coverage")),
        *((1, name) for name in ("wife_2_status_6", "wife_1_type_state")),
    ],
)
def test_missing_columns(side, column):
    frames = list(both())
    frames[side] = frames[side].drop(columns=column)
    refused(lambda: starting_state(*frames), "COLUMN_MISSING")


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("bad", [0, -3, None, 1.5, "7", "twice"])
def test_interviews(side, bad):
    frames = list(both())
    if bad == "twice":
        frames[side] = pd.concat([frames[side]] * 2)
    else:
        column = pd.Series([bad], dtype=object)
        frames[side] = frames[side].assign(interview=column)
    refused(lambda: starting_state(*frames), "INTERVIEW_INVALID")


@pytest.mark.parametrize(
    "key, state",
    [
        ("head_coverage", "maybe"),
        ("head_coverage", "formula"),
        ("head_coverage", None),
        # In 2019 the item has no code for an unanswered question, and the
        # head is always asked about last year's pensions.
        ("head_current_type", "unanswered"),
        ("head_retirement_pensions_receipt", "not_applicable"),
        ("wife_1_combo_disposition", "transferred"),
    ],
)
def test_states_outside_the_codes(key, state):
    wealth, items = both()
    items[f"{key}_state"] = pd.Series([state], dtype="string")
    refused(lambda: starting_state(wealth, items), "UNKNOWN_ANSWER")


@pytest.mark.parametrize(
    "key, value, state",
    [
        ("head_coverage", 1, "no"),
        ("head_coverage", None, "no"),
        ("head_current_amount", 0, "not_applicable"),
        ("head_current_amount", 999_999_998, "dont_know"),
        ("head_current_amount", None, "reported"),
        ("head_current_amount", 0, "reported"),
        ("head_current_amount", 999_999_997, "reported"),
        ("head_current_amount", 5, "top_code"),
        ("head_current_amount", 10.5, "reported"),
        ("head_previous_plans", 6, "reported"),
        ("wife_coverage", 1, "no"),
        ("wife_2_dc_amount", None, "reported"),
    ],
)
def test_values_that_contradict_their_state(key, value, state):
    wealth, items = both()
    items[key] = pd.Series([value], dtype="Float64")
    items[f"{key}_state"] = state
    refused(lambda: starting_state(wealth, items), "VALUE_AND_STATE_DISAGREE")


@pytest.mark.parametrize("bad", [0.5, np.inf, "12", True])
def test_wealth_is_in_whole_dollars(bad):
    wealth, items = both()
    wealth["stocks"] = pd.Series([bad], dtype=object)
    refused(lambda: starting_state(wealth, items), "AMOUNT_INVALID")


# --- drawn families ----------------------------------------------------------


@cache
def drawn(wave):
    """300 families, a tenth of them in one table only."""
    rng = np.random.default_rng([20261224, wave])
    parts = (*liquid(wave), "ira_annuity", *OTHER_PROPERTY)
    wealth, items = {}, {}
    for interview in rng.permutation(np.arange(1, 301)).tolist():
        where = rng.random()
        if where >= 0.05:
            amounts = {
                name: int(rng.integers(0, 200_000)) * int(rng.random() < 0.6)
                for name in (*parts, *DEBTS)
            }
            amounts["home_equity"] = int(rng.integers(-50_000, 400_000))
            wealth[interview] = amounts
        if where < 0.05 or where >= 0.1:
            codes = {"wife": bool(rng.random() < 0.6)}
            for key in pension_concepts():
                code = rng.choice(np.array(items_of(wave)[key].codes, object))
                codes[key] = int(rng.integers(code.low, code.high + 1))
            items[interview] = codes
    return wealth_frame(wave, wealth), items_frame(wave, items)


TABLES = ("households", "plans", "people")


@pytest.mark.parametrize("wave", WAVES)
def test_drawn_families_add_up(wave):
    wealth, items = drawn(wave)
    state = starting_state(wealth, items)
    everybody = sorted({*wealth["interview"], *items["interview"]})
    assert len(everybody) == 300
    assert not set(wealth["interview"]) == set(items["interview"])
    households = state.households
    assert households["interview"].tolist() == everybody
    has_wealth = households["interview"].isin(wealth["interview"])
    assert (
        households["wealth_state"]
        .eq("complete")
        .astype(bool)
        .equals(has_wealth.astype(bool))
    )
    parts = households[
        ["liquid_assets", "ira_annuity", "other_property", "home_equity"]
    ].sum(axis=1, skipna=False)
    pd.testing.assert_series_equal(
        households["net_worth"],
        parts - households["debts"],
        check_names=False,
    )
    raw = wealth.set_index("interview")["wealth2"]
    assert (
        households.set_index("interview")["net_worth"].dropna().astype(int)
        == raw.sort_index()
    ).all()

    per_family = {"households": 1, "plans": 10, "people": 2}
    totals = state.counts.groupby(["table", "column"])["rows"].sum()
    assert set(totals.index) == {
        ("households", "wealth_state"),
        ("plans", "account_state"),
        ("plans", "pension_state"),
        ("people", "present"),
        ("people", "has_pension_income"),
    }
    for (table, _), rows in totals.items():
        assert rows == 300 * per_family[table]
    for row in state.counts.itertuples():
        column = getattr(state, row.table)[row.column]
        assert row.rows == (column == row.state).sum()

    plans = state.plans
    holds = plans["account_state"].isin(
        ["balance", "balance_top_coded", "zero_balance"]
    )
    assert plans["balance"].notna().equals(holds)
    sums = plans.groupby("interview")["balance"].sum()
    assert households["accounts_known"].tolist() == sums.tolist()


@pytest.mark.parametrize("wave", WAVES)
def test_one_family_never_changes_another(wave):
    wealth, items = drawn(wave)
    before = starting_state(wealth, items)

    def others(state, but):
        return [
            getattr(state, name)
            .query("interview != @but")
            .reset_index(drop=True)
            for name in TABLES
        ]

    def same(after, but=-1):
        for left, right in zip(
            others(before, but), others(after, but), strict=True
        ):
            pd.testing.assert_frame_equal(left, right)

    same(
        starting_state(
            wealth.sample(frac=1, random_state=1),
            items.sample(frac=1, random_state=2),
        )
    )
    one_less = wealth.astype({"vehicles": "Int64"})
    one_less.loc[5, "vehicles"] = pd.NA
    changed = int(wealth.loc[5, "interview"])
    after = starting_state(one_less, items)
    same(after, changed)
    row = household(after, changed)
    assert row["wealth_state"] == "part_missing"
    assert row["other_property"] is pd.NA
    more_wealth = pd.concat([wealth, wealth_frame(wave, {999: {}})])
    more_items = pd.concat([items, items_frame(wave, {999: {}})])
    same(starting_state(more_wealth, more_items), 999)


# --- the same accounts summed from raw codes ----------------------------------


def test_accounts_equal_the_sum_from_raw_codes():
    wave, size = 2013, 500
    rng = np.random.default_rng(20261224)
    raw = {"interview": np.arange(1, size + 1)}
    families = {number: {} for number in raw["interview"].tolist()}
    for name in employer_dc.employer_dc_variables(wave):
        if name == "interview":
            continue
        key = name.replace("_prev1_", "_1_").replace("_prev2_", "_2_")
        if name.endswith("_type"):
            numbers = rng.choice([0, 1, 5, 7, 8, 9], size)
        elif name.endswith("_disposition"):
            numbers = rng.choice(
                [0, 1, 2, 3, 4, 7, 8, 9],
                size,
                p=[0.05, 0.05, 0.2, 0.5, 0.05, 0.05, 0.05, 0.05],
            )
        else:
            top = 999_999_997 if "current" in name else 99_999_997
            numbers = np.where(
                rng.random(size) < 0.7,
                rng.integers(1, 500_000, size),
                rng.choice([top, top + 1, top + 2], size),
            )
        raw[name] = numbers
        for number, family in zip(
            numbers.tolist(), families.values(), strict=True
        ):
            family[key] = number
    expected = employer_dc.employer_dc_balances(pd.DataFrame(raw), wave)
    state = starting_state(
        wealth_frame(wave, dict.fromkeys(families, {})),
        items_frame(wave, families),
    )
    assert state.households["accounts_known"].tolist() == (
        expected["employer_dc"].tolist()
    )
    assert (expected["employer_dc"] > 0).sum() > 300
    for name, column in (
        ("moved_to_ira", "employer_dc_ira_rollover_items"),
        ("balance_unknown", "employer_dc_unreported"),
        ("balance_top_coded", "employer_dc_top_coded"),
    ):
        made = (
            (state.plans["account_state"] == name)
            .groupby(state.plans["interview"])
            .sum()
        )
        assert made.tolist() == expected[column].tolist()
        assert made.sum() > 100


def test_parts_are_the_readers_own():
    """The invented frames use each wave's registered parts."""
    for wave in WAVES:
        if wave == 2013:
            assets = family_income.WEALTH1_ASSETS[wave]
            debts = family_income.WEALTH1_DEBTS[wave]
        else:
            registry = later_wealth.wave_registry(wave)
            assets = registry["wealth_assets"]
            debts = registry["wealth_debts"]
        assert set(assets) == {*liquid(wave), "ira_annuity", *OTHER_PROPERTY}
        assert set(debts) == set(DEBTS)
