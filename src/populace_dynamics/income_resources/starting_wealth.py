"""Each family's starting wealth, employer accounts and pension status.

Implement docs/design/income_and_resources.md §4.1 for the PSID waves
2013 to 2023. The readers give each family's answers; this module
turns one wave of them into a state to project from: the parts of net
worth, up to five employer plans for each adult, and whether an adult has
a pension paid by a formula. A household is a PSID family unit, and
``wife`` is its head's spouse or partner.

Nothing unknown becomes zero. A missing part of wealth leaves its group
and net worth null, an unknown plan or balance is counted in
``accounts_unknown``, and a family that only one table holds stays, with
states that say so. ``StartingState.counts`` counts every state.

Each adult has five places. The last one stands for all earlier plans
after the second. ``accounts_unknown`` counts places, so it can be lower
than the number of plans that nobody described.

The rules for a plan, in order:

1. Without a plan type, the opening question says whether there's a plan.
2. The type says where the questionnaire asks about the account. A former
   "both" plan is read from its ``combo_`` items only, because the ``dc_``
   items can ask about the same account again (data/employer_dc.py).
3. A former plan's account counts only if it was left to accumulate. A
   rollover is in the family's ``ira_annuity`` already.
4. Code 0 of an amount is a balance of zero only where the codebook says
   so (:data:`_ZERO_IS_A_BALANCE`). Elsewhere the balance is unknown.

It ages no wealth, prices no annuity and doesn't validate the survey.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from populace_dynamics.data import family_income, psid_income_wealth
from populace_dynamics.data.psid_income_items import wave_registry
from populace_dynamics.data.psid_income_items_registry import MISSING, Item

__all__ = [
    "StartingState",
    "StartingWealthError",
    "pension_concepts",
    "starting_state",
]

_WAVES = (2013, 2015, 2017, 2019, 2021, 2023)
_ADULTS = ("head", "wife")
_SLOTS = ("job", "job_second", "previous_1", "previous_2", "previous_more")
_STATUSES = tuple(f"status_{number}" for number in range(1, 7))
_CONCEPTS = (
    "retirement_pensions_receipt",
    "coverage",
    "current_type",
    "current_amount",
    "tax_deferred",
    "previous_coverage",
    "previous_plans",
    "another_plan",
    *(
        f"{number}_{name}"
        for number in (1, 2)
        for name in (
            "type",
            "combo_disposition",
            "combo_amount",
            "dc_disposition",
            "dc_amount",
            *_STATUSES,
        )
    ),
)
_NO_ANSWER = MISSING - {"not_applicable"}
_LIQUID = ("checking_saving", "stocks", "cd_bonds_treasury")

#: Amounts whose code 0 the codebook also gives for an empty account: "no
#: money accumulated yet", "zero" or "nothing". By adult, concept and wave.
_ZERO_IS_A_BALANCE = frozenset(
    {
        *(
            (adult, "current_amount", wave)
            for adult in _ADULTS
            for wave in (2013, 2015, 2017)
        ),
        *(
            (adult, "1_combo_amount", wave)
            for adult in _ADULTS
            for wave in _WAVES
        ),
        *(("head", "2_combo_amount", wave) for wave in _WAVES),
    }
)
#: Questions whose code 0 the codebook also gives for people of whom nobody
#: knows whether they work or, for the pensions, had any income. So "not
#: asked" can hide a plan there. By adult, concept and wave.
_ZERO_CAN_BE_UNKNOWN = frozenset(
    {
        *(
            (adult, concept, wave)
            for adult in _ADULTS
            for concept in ("coverage", "tax_deferred")
            for wave in (2013, 2015, 2017)
        ),
        ("wife", "retirement_pensions_receipt", 2013),
    }
)

_WEALTH_STATES = (
    "complete",
    "part_missing",
    "does_not_add_up",
    "no_wealth_record",
)
_ABSENT_STATES = ("no_such_adult", "presence_unknown", "no_pension_record")
_ACCOUNT_STATES = (
    "balance",
    "balance_top_coded",
    "zero_balance",
    "balance_unknown",
    "balance_not_asked",
    "moved_to_ira",
    "withdrawn",
    "annuitized",
    "transferred",
    "outcome_unknown",
    "none",
    "not_asked",
    "not_asked_or_unknown",
    "plan_unknown",
    *_ABSENT_STATES,
)
_UNKNOWN_ACCOUNTS = (
    "plan_unknown",
    "outcome_unknown",
    "balance_unknown",
    "balance_not_asked",
    "no_pension_record",
)
_PENSION_STATES = (
    "covered",
    "receiving",
    "expected",
    "ended",
    "none",
    "not_asked",
    "not_asked_or_unknown",
    "unknown",
    *_ABSENT_STATES,
)
_PRESENT = ("yes", "no", "unknown")
_HAS_PENSION_INCOME = (
    "yes",
    "no",
    "not_asked",
    "not_asked_or_unknown",
    "unknown",
    *_ABSENT_STATES,
)


class StartingWealthError(ValueError):
    """Tables that can't give a starting state, with a ``code``."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        super().__init__(f"{code}: {detail}")


@dataclass(frozen=True)
class StartingState:
    """One wave's families, their adults and plans, and every state's count.

    ``households`` has a row per family, ``people`` two and ``plans`` ten,
    sorted by interview, head first, slots as listed. Money is in whole
    dollars and null where unknown.

    ``net_worth_with_accounts`` adds the accounts of the head and the wife.
    The survey never asks about other members' accounts. A top-coded balance
    counts with its code's lowest amount, so the sum is then a lower bound.
    In 2013 to 2017 ``accounts_perhaps_unknown`` counts plans that nobody was
    asked about because nobody knew whether the person worked, or because
    they didn't. The survey fills gaps in wealth itself. ``complete``
    therefore means that no part is null, not that every part was reported.
    """

    wave: int
    households: pd.DataFrame
    plans: pd.DataFrame
    people: pd.DataFrame
    counts: pd.DataFrame


def pension_concepts() -> tuple[str, ...]:
    """The items that :func:`starting_state` needs, for both adults."""

    return tuple(
        f"{adult}_{concept}" for adult in _ADULTS for concept in _CONCEPTS
    )


# --- checks ------------------------------------------------------------------


def _need(frame: pd.DataFrame, columns, table: str) -> None:
    names = list(frame.columns)
    missing = [name for name in columns if names.count(name) != 1]
    if missing:
        raise StartingWealthError(
            "COLUMN_MISSING",
            f"the {table} table needs one column each of {missing[:5]}",
        )


def _one_wave(wealth: pd.DataFrame, items: pd.DataFrame) -> int:
    waves = {
        None if pd.isna(wave) else wave
        for frame in (wealth, items)
        for wave in frame["wave"].unique()
    }
    if len(waves) > 1:
        raise StartingWealthError(
            "WAVES_DIFFER",
            f"the tables hold the waves {sorted(map(str, waves))}",
        )
    wave = next(iter(waves), None)
    if wave not in _WAVES:
        raise StartingWealthError(
            "WAVE_NOT_COVERED", f"wave {wave} isn't one of {_WAVES}"
        )
    return int(wave)


def _whole(column: pd.Series) -> pd.Series | None:
    """Whole numbers as Int64, or None if a cell is anything else."""

    cells = column.dropna()
    kind = pd.api.types.infer_dtype(cells, skipna=False)
    if len(cells) and kind not in (
        "integer",
        "floating",
        "mixed-integer-float",
    ):
        return None
    # Converting a nullable float would cut 10.5 to 10 without a word.
    if any(cell % 1 != 0 for cell in cells.unique()):
        return None
    try:
        return column.astype("Int64")
    except (OverflowError, TypeError, ValueError):
        return None


def _by_interview(frame: pd.DataFrame, table: str) -> pd.DataFrame:
    ids = _whole(frame["interview"])
    if (
        ids is None
        or ids.isna().any()
        or (ids <= 0).any()
        or ids.duplicated().any()
    ):
        raise StartingWealthError(
            "INTERVIEW_INVALID",
            f"the {table} table needs one positive whole number a family",
        )
    return frame.set_axis(pd.Index(ids.astype("int64"), name="interview"))


def _check_answer(frame: pd.DataFrame, key: str, item: Item) -> pd.Series:
    """The item's values, if each belongs to its state."""

    state = frame[f"{key}_state"]
    known = {code.meaning for code in item.codes}
    strange = ~state.isin(known)
    if strange.any():
        raise StartingWealthError(
            "UNKNOWN_ANSWER",
            f"{key} has no answer {state[strange].iloc[0]!r}",
        )
    value = _whole(frame[key])
    if value is None:
        raise StartingWealthError(
            "VALUE_AND_STATE_DISAGREE", f"{key} isn't a whole number"
        )
    fits = value.isna() & state.isin(MISSING)
    for code in item.codes:
        if code.meaning not in MISSING:
            fits |= (state == code.meaning) & value.between(
                code.low, code.high
            ).fillna(False)
    if not fits.all():
        wrong = state[~fits].iloc[0]
        raise StartingWealthError(
            "VALUE_AND_STATE_DISAGREE",
            f"{key} has a value that isn't one of {wrong!r}",
        )
    return value


# --- wealth ------------------------------------------------------------------


def _wealth_parts(wave: int) -> tuple[list[str], list[str]]:
    if wave in family_income.WEALTH1_ASSETS:
        return (
            list(family_income.WEALTH1_ASSETS[wave]),
            list(family_income.WEALTH1_DEBTS[wave]),
        )
    registry = psid_income_wealth.wave_registry(wave)
    return list(registry["wealth_assets"]), list(registry["wealth_debts"])


def _wealth_columns(
    wealth: pd.DataFrame, families: pd.Index, wave: int
) -> pd.DataFrame:
    assets, debts = _wealth_parts(wave)
    names = [*assets, *debts, "home_equity", "wealth1", "wealth2"]
    _need(wealth, names, "wealth")
    money = {}
    for name in names:
        amount = _whole(wealth[name])
        if amount is None:
            raise StartingWealthError(
                "AMOUNT_INVALID", f"{name} isn't in whole dollars"
            )
        money[name] = amount
    money = pd.DataFrame(money, index=wealth.index)

    def total(parts):
        # One null part makes its whole group null.
        return money[parts].sum(axis=1, skipna=False).astype("Int64")

    out = pd.DataFrame(index=wealth.index)
    out["liquid_assets"] = total([a for a in assets if a in _LIQUID])
    out["ira_annuity"] = money["ira_annuity"]
    out["other_property"] = total(
        [a for a in assets if a not in _LIQUID and a != "ira_annuity"]
    )
    out["home_equity"] = money["home_equity"]
    out["debts"] = total(debts)
    tolerance = family_income.RECONCILIATION_TOLERANCE
    without_home = total(assets) - out["debts"]
    fits = ((money["wealth1"] - without_home).abs() <= tolerance) & (
        (money["wealth2"] - money["wealth1"] - money["home_equity"]).abs()
        <= tolerance
    )
    missing = money.isna().any(axis=1)
    state = np.select(
        [missing, ~fits.fillna(False).astype(bool)],
        ["part_missing", "does_not_add_up"],
        "complete",
    )
    out["wealth_state"] = pd.Series(state, index=out.index, dtype="string")
    out["net_worth"] = (without_home + out["home_equity"]).where(
        out["wealth_state"] == "complete"
    )
    out = out.reindex(families)
    out["wealth_state"] = out["wealth_state"].fillna("no_wealth_record")
    return out


# --- plans -------------------------------------------------------------------


def _unasked(adult: str, concept: str, wave: int) -> str:
    """What code 0 of an opening question says."""
    if (adult, concept, wave) in _ZERO_CAN_BE_UNKNOWN:
        return "not_asked_or_unknown"
    return "not_asked"


class _Adult:
    """One adult's answers, and the state of each plan by the rules."""

    def __init__(
        self,
        adult: str,
        wave: int,
        states: dict[str, np.ndarray],
        values: dict[str, pd.Series],
    ) -> None:
        self.adult = adult
        self.wave = wave
        self.states = states
        self.values = values

    def _is(self, concept: str, *answers: str) -> np.ndarray:
        return np.isin(self.states[concept], answers)

    def _opening(self, concept: str) -> np.ndarray:
        """Rule 1 for an opening question, before what "yes" adds."""
        return np.select(
            [self._is(concept, "no"), self._is(concept, "not_applicable")],
            ["none", _unasked(self.adult, concept, self.wave)],
            "plan_unknown",
        ).astype(object)

    def _amount(self, concept: str) -> np.ndarray:
        """Rule 4: what the answer on an amount says."""
        zero = (self.adult, concept, self.wave) in _ZERO_IS_A_BALANCE
        return np.select(
            [
                self._is(concept, "reported"),
                self._is(concept, "top_code"),
                self._is(concept, "not_applicable"),
            ],
            [
                "balance",
                "balance_top_coded",
                "zero_balance" if zero else "balance_unknown",
            ],
            "balance_unknown",
        ).astype(object)

    def _balance(self, concept: str, account: np.ndarray) -> pd.Series:
        """The amount beside an account state of rule 4."""
        value = self.values[concept].mask(account == "zero_balance", 0)
        return value.where(
            np.isin(account, ("balance", "balance_top_coded", "zero_balance"))
        )

    def job(self) -> tuple[np.ndarray, pd.Series, np.ndarray]:
        kind = "current_type"
        opening = self._opening("coverage")
        untyped = self._is(kind, "not_applicable")
        account = np.select(
            [
                untyped,
                self._is(kind, "account", "both"),
                self._is(kind, "formula"),
            ],
            [opening, self._amount("current_amount"), "none"],
            "plan_unknown",
        ).astype(object)
        pension = np.select(
            [
                untyped,
                self._is(kind, "formula", "both"),
                self._is(kind, "account"),
            ],
            [_carried(opening), "covered", "none"],
            "unknown",
        ).astype(object)
        return account, self._balance("current_amount", account), pension

    def job_second(self) -> tuple[np.ndarray, pd.Series, np.ndarray]:
        account = self._opening("tax_deferred")
        account[self._is("tax_deferred", "yes")] = "balance_not_asked"
        return account, self._nothing(), np.full(len(account), "none", object)

    def previous(
        self, number: int
    ) -> tuple[np.ndarray, pd.Series, np.ndarray]:
        kind = f"{number}_type"
        opening = self._opening("previous_coverage")
        if number == 2:
            yes = self._is("previous_coverage", "yes")
            opening[yes & (self._plans() == 1)] = "none"
        combo = self._former(f"{number}_combo")
        account_items = self._former(f"{number}_dc")
        unasked = self._is(f"{number}_dc_disposition", "not_applicable")
        untyped = self._is(kind, "not_applicable")
        both = self._is(kind, "both")
        account = np.select(
            [
                untyped,
                both,
                self._is(kind, "formula") & unasked,
                self._is(kind, "dont_know") & unasked,
                self._is(kind, "account", "formula", "dont_know"),
            ],
            [opening, combo, "none", "plan_unknown", account_items],
            "plan_unknown",
        ).astype(object)
        balance = self._balance(f"{number}_dc_amount", account).mask(
            both, self._balance(f"{number}_combo_amount", account)
        )
        answers = np.array(
            [self.states[f"{number}_{name}"] for name in _STATUSES]
        )
        unclear = np.isin(answers, ("other", *_NO_ANSWER)).any(axis=0)
        silent = (answers == "not_applicable").all(axis=0)
        pension = np.select(
            [
                untyped,
                self._is(kind, "account"),
                (answers == "receiving_now").any(axis=0),
                (answers == "future_benefits").any(axis=0),
                unclear | silent,
            ],
            [_carried(opening), "none", "receiving", "expected", "unknown"],
            "ended",
        ).astype(object)
        return account, balance, pension

    def previous_more(self) -> tuple[np.ndarray, pd.Series, np.ndarray]:
        account = self._opening("previous_coverage")
        yes = self._is("previous_coverage", "yes")
        plans = self._plans()
        account[yes & np.isin(plans, (1, 2))] = "none"
        account[yes & (plans >= 3)] = "balance_not_asked"
        return account, self._nothing(), _carried(account)

    def _nothing(self) -> pd.Series:
        size = len(self.states["coverage"])
        return pd.Series([pd.NA] * size, dtype="Int64")

    def _plans(self) -> np.ndarray:
        """How many former plans there are, with 0 for unknown."""
        plans = self.values["previous_plans"].fillna(0).to_numpy(np.int64)
        only_one = self._is("previous_plans", *_NO_ANSWER) & self._is(
            "another_plan", "no"
        )
        return np.where(only_one, 1, plans)

    def _former(self, part: str) -> np.ndarray:
        """Rule 3: what became of a former plan's account."""
        disposition = f"{part}_disposition"
        kept = ("withdrawn", "annuitized", "transferred")
        return np.select(
            [
                self._is(disposition, "left_to_accumulate"),
                self._is(disposition, "rollover"),
                *(self._is(disposition, name) for name in kept),
            ],
            [self._amount(f"{part}_amount"), "moved_to_ira", *kept],
            "outcome_unknown",
        ).astype(object)


def _carried(account: np.ndarray) -> np.ndarray:
    """The pension state where the opening question decided."""
    decided = ("none", "not_asked", "not_asked_or_unknown")
    return np.where(np.isin(account, decided), account, "unknown").astype(
        object
    )


def _adult_tables(
    adult: str, wave: int, items: pd.DataFrame, families: pd.Index
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One adult's rows of ``people`` and ``plans``, for every family."""

    states = {
        concept: items[f"{adult}_{concept}_state"].to_numpy(dtype=object)
        for concept in _CONCEPTS
    }
    values = {
        concept: items[f"{adult}_{concept}"].reset_index(drop=True)
        for concept in ("current_amount", "previous_plans")
    } | {
        f"{number}_{part}_amount": items[
            f"{adult}_{number}_{part}_amount"
        ].reset_index(drop=True)
        for number in (1, 2)
        for part in ("combo", "dc")
    }
    size = len(items)
    present = np.full(size, "yes", dtype=object)
    if adult == "wife":
        silent = np.all(
            [answers == "not_applicable" for answers in states.values()],
            axis=0,
        )
        # In 2013, code 0 also holds wives without income.
        present[silent] = "unknown" if wave == 2013 else "no"
    outside = np.where(
        present == "no", "no_such_adult", "presence_unknown"
    ).astype(object)
    away = present != "yes"

    concept = "retirement_pensions_receipt"
    receipt = states[concept]
    income = np.select(
        [
            np.isin(receipt, ("yes", "no")),
            receipt == "not_applicable",
        ],
        [receipt, _unasked(adult, concept, wave)],
        "unknown",
    ).astype(object)
    income[away] = outside[away]
    no_record = "no_pension_record"
    people = (
        pd.DataFrame(
            {"present": present, "has_pension_income": income},
            index=items.index,
        )
        .reindex(families)
        .fillna(
            {
                "present": "yes" if adult == "head" else "unknown",
                "has_pension_income": no_record,
            }
        )
    )
    people.insert(0, "adult", adult)

    answers = _Adult(adult, wave, states, values)
    blocks = []
    for slot, (account, balance, pension) in zip(
        _SLOTS,
        (
            answers.job(),
            answers.job_second(),
            answers.previous(1),
            answers.previous(2),
            answers.previous_more(),
        ),
        strict=True,
    ):
        account[away] = outside[away]
        pension[away] = outside[away]
        block = (
            pd.DataFrame(
                {
                    "account_state": account,
                    "balance": balance.mask(away).array,
                    "pension_state": pension,
                },
                index=items.index,
            )
            .reindex(families)
            .fillna({"account_state": no_record, "pension_state": no_record})
        )
        block.insert(0, "slot", slot)
        block.insert(0, "adult", adult)
        blocks.append(block)
    return people, pd.concat(blocks)


def _sorted(blocks: list[pd.DataFrame]) -> pd.DataFrame:
    """Rows by interview, and within one in the order of the blocks."""

    table = pd.concat(blocks).sort_index(kind="stable").reset_index()
    texts = [name for name in table if name not in ("interview", "balance")]
    return table.astype(dict.fromkeys(texts, "string"))


def _counts(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for table, column, states in (
        ("households", "wealth_state", _WEALTH_STATES),
        ("plans", "account_state", _ACCOUNT_STATES),
        ("plans", "pension_state", _PENSION_STATES),
        ("people", "present", _PRESENT),
        ("people", "has_pension_income", _HAS_PENSION_INCOME),
    ):
        found = tables[table][column].value_counts()
        for state in states:
            rows.append((table, column, state, int(found.get(state, 0))))
    return pd.DataFrame(rows, columns=["table", "column", "state", "rows"])


def starting_state(wealth: pd.DataFrame, items: pd.DataFrame) -> StartingState:
    """The starting state of every family in either of one wave's tables.

    ``wealth`` comes from ``read_family_wealth`` (family_income.py for
    2013, psid_income_wealth.py later), ``items`` from
    ``read_family_items`` with :func:`pension_concepts`.
    """

    _need(wealth, ("wave", "interview"), "wealth")
    _need(items, ("wave", "interview"), "items")
    wave = _one_wave(wealth, items)
    concepts = pension_concepts()
    _need(
        items,
        [name for key in concepts for name in (key, f"{key}_state")],
        "items",
    )
    wealth = _by_interview(wealth, "wealth")
    items = _by_interview(items, "items")
    registry = {item.key: item for item in wave_registry(wave).items}
    items = pd.DataFrame(
        {
            name: column
            for key in concepts
            for name, column in (
                (key, _check_answer(items, key, registry[key])),
                (f"{key}_state", items[f"{key}_state"]),
            )
        },
        index=items.index,
    )
    # Without sort=True, two equal indexes would keep their shared order.
    families = wealth.index.union(items.index, sort=True).rename("interview")
    households = _wealth_columns(wealth, families, wave)

    adults = [_adult_tables(adult, wave, items, families) for adult in _ADULTS]
    people = _sorted([table for table, _ in adults])
    plans = _sorted([table for _, table in adults])
    by_family = plans.groupby("interview")
    households["accounts_known"] = by_family["balance"].sum()
    for name, states in (
        ("accounts_unknown", _UNKNOWN_ACCOUNTS),
        ("accounts_perhaps_unknown", ("not_asked_or_unknown",)),
    ):
        households[name] = (
            plans["account_state"]
            .isin(states)
            .groupby(plans["interview"])
            .sum()
            .astype("Int64")
        )
    households["net_worth_with_accounts"] = (
        households["net_worth"] + households["accounts_known"]
    ).where(households["accounts_unknown"] == 0)
    households = households.reset_index()
    return StartingState(
        wave=wave,
        households=households,
        plans=plans,
        people=people,
        counts=_counts(
            {"households": households, "plans": plans, "people": people}
        ),
    )
