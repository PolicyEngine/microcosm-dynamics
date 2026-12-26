"""Compare value_case with the rule written again, in whole cents."""

import random
import sys
from dataclasses import replace
from fractions import Fraction

import numpy as np
import pandas as pd

sys.path[:0] = ["src", "."]
from populace_dynamics.income_resources.retirement_resources import (
    PeriodicPaymentStatus as S,
)
from populace_dynamics.income_resources.ssi.account_values import *  # noqa
from populace_dynamics.income_resources.ssi.account_values import (
    AccountFacts,
    value_case,
)
from populace_dynamics.income_resources.ssi.person_status import (
    count_rules,
    run_counted,
)
from populace_dynamics.income_resources.ssi.records import (
    BatchResult,
    Refusal,
    RetirementAccount,
    SSIResult,
)
from populace_dynamics.income_resources.ssi.runner import prepare
from tests.income_resources.ssi_invented import invented_case

R = random.Random(798)


def kind(cents):
    x = cents / 100
    pick = R.random()
    if pick < 0.2:
        return np.float64(x)
    if pick < 0.4 and cents % 100 == 0:
        return R.choice([np.int64, np.int32, np.int16, np.uint16])(cents // 100)
    return x


def flag(value):
    return np.bool_(value) if R.random() < 0.3 else value


def draw():
    balance = R.choice([0, 1, 100, R.randrange(3_000_000), 100 * R.randrange(9_000)])
    access = R.random() < 0.75
    most = R.choice([0, balance, R.randrange(balance + 1)]) if access else 0
    if R.random() < 0.04:
        most = balance + 1
    if R.random() < 0.04 and not access:
        most = 1
    status = R.choice([S.NOT_ELIGIBLE] * 4 + [S.RECEIVING, S.DENIED] * 2 + [S.ELIGIBLE_ELECTION_UNRESOLVED])
    if R.random() < 0.7 and status == S.ELIGIBLE_ELECTION_UNRESOLVED:
        status = S.DENIED
    eligible = status in (S.RECEIVING, S.ELIGIBLE_ELECTION_UNRESOLVED)
    if R.random() < 0.03:
        eligible = not eligible
    leave, left = R.random() < 0.3, R.random() < 0.5
    penalty = R.choice([0, 0, 1, R.randrange(balance + 200)])
    out = R.choice([0, 0, most, R.randrange(most + 1)]) if most else R.choice([0, 0, 0, 5, 700])
    if R.random() < 0.03:
        out = most + 1
    return balance, access, most, status, eligible, leave, left, penalty, out


def expected(rows, received, bank):
    income = 0
    for balance, access, most, status, eligible, leave, left, penalty, out in rows:
        if eligible != (status in (S.RECEIVING, S.ELIGIBLE_ELECTION_UNRESOLVED)):
            return None
        if status == S.ELIGIBLE_ELECTION_UNRESOLVED or most > balance:
            return None
        if most and not access:
            return None
        if out and ((leave and not left) or (access and out > most)):
            return None
        if access and most and not (leave and not left):
            bank += max(most - penalty, 0)
        else:
            income += out
    if sum(row[-1] for row in rows) != received:
        return None
    return bank, income


class Paying:
    def run_many(self, cases):
        out = []
        for case in cases:
            job = prepare(case)[0]
            ids = tuple(p.person_id for p in case.household.people)
            amounts = tuple(
                p["bank_account_assets"] * 0 + 1.0 for p in job["people"]
            )
            out.append(SSIResult(case.case_id, 2026, ids, amounts, {"ssi_if_takes_up": amounts}, (), {}))
        return BatchResult(tuple(out))


seen = {"refused": 0, "valued": 0, "wrong": 0, "unlike": 0}
cases, facts, right = [], [], []
for number in range(6_000):
    rows = [draw() for _ in range(R.randrange(4))]
    received = sum(row[-1] for row in rows) + (R.choice([1, -1, 500]) if R.random() < 0.05 else 0)
    if received < 0:
        received = 0
    bank = R.randrange(200_000)
    case = invented_case(f"INVENTED_{number}", age=kind(100 * R.randrange(65, 121)), bank_account_assets=kind(bank), retirement_distributions=kind(received))
    person = replace(
        case.household.people[0],
        retirement_accounts=tuple(
            RetirementAccount(kind(b), flag(a), flag(e), flag(lv), kind(p), 0)
            for b, a, m, s, e, lv, lf, p, o in rows
        ),
    )
    case = replace(case, household=replace(case.household, people=(person,)))
    given = {"INVENTED_P": [AccountFacts(kind(m), s, flag(lf), kind(o)) for b, a, m, s, e, lv, lf, p, o in rows]} if rows else {}
    want = expected(rows, received, bank)
    first, second = value_case(case, given), value_case(case, given)
    seen["unlike"] += first != second
    if (first.case is None) != (want is None):
        seen["wrong"] += 1
        print("status", rows, received, first.refusal)
    elif want is None:
        seen["refused"] += 1
    else:
        seen["valued"] += 1
        values = prepare(first.case)[0]["people"][0]
        got = (values["bank_account_assets"] * 100, values["retirement_distributions"] * 100)
        if any(abs(x - y) > 1e-6 for x, y in zip(got, want)):
            seen["wrong"] += 1
            print("value", rows, received, got, want)
    cases.append(case), facts.append(given), right.append((want, received))
print(seen)
run = run_counted(cases, facts, Paying())
touched = [r - w[1] for w, r in right if w and r != w[1]]
print(count_rules(run.people).to_dict("records"), len(touched), sum(touched) / 100)
print("accounts of refused cases that name the rule:", int((run.accounts["rule"].notna() & run.accounts["case_index"].isin(run.people.loc[run.people["outcome"] == "refused", "case_index"])).sum()))

print("--- single cases")


def show(name, function):
    try:
        found = function()
    except Exception as error:
        found = f"{type(error).__name__}: {str(error)[:90]}"
    print(f"{name}: {found}")


base = invented_case()
ok = AccountFacts(4_000, S.NOT_ELIGIBLE, False, 0)


def after(**inputs):
    def go():
        valued = value_case(invented_case(**inputs), {})
        return valued.refusal and valued.refusal.condition or prepare(valued.case)[0]["year"]
    return go


for name, value in {"True": True, "np.True_": np.True_, "None": None, "nan": float("nan"), "pd.NA": pd.NA, "NaT": pd.NaT, "mask": np.ma.masked, "0-d": np.array(5), "text": "5", "blank": " ", "Fraction": Fraction(1, 3), "NumPy length": np.timedelta64(5, "D"), "pandas length": pd.Timedelta(5, "D"), "-0.0": -0.0, "-0.004": -0.004, "0.009": 0.009, "0.01": 0.01}.items():
    show(f"distributions {name}", after(retirement_distributions=value))
show("True as a name of an input", lambda: value_case(replace(base, parameter_overrides={True: 1}), {}).refusal)
show("facts for True", lambda: value_case(base, {True: [ok]}))
show("facts for None", lambda: value_case(base, {None: []}))
show("NumPy text as ID", lambda: value_case(base, {np.str_("INVENTED_P"): []}).refusal)
show("ownership np.True_", lambda: prepare(value_case(replace(base, household=replace(base.household, resource_ownership_validated=np.True_)), {}).case)[0]["year"])
