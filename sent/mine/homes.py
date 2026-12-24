"""Drawn households in the table's columns, with many people at the edges."""

import random

import numpy as np
import pandas as pd

import own

FACTORS = (0.7, 0.75, 0.8, 0.8667, 0.9333, 1.0, 1.08, 1.24, 1.32)
OLD = (59, 60, 61, 62, 63, 64, 65, 66, 67, 69, 70, 74, 80, 90, 98, 99, 105, 116)
MID = (18, 19, 25, 35, 44, 48, 49, 50, 52, 56, 57, 58, 59, 60, 61)
YOUNG = (0, 1, 7, 12, 13, 14, 15, 16, 17)


def money(luck, low, high):
    return round(luck.uniform(low, high), 2)


def person(luck, age, **cells):
    row = dict(
        year=2024, age=age, birth_year=2024 - age,
        sex=luck.choice(("female", "male")),
        weight=luck.choice((0.0, 1.0, 1000.5, 2500.25, 40.0)),
        earnings=luck.choice((0.0, 0.0, 30000.0, 90000.0)),
        marital_status="never_married" if age < 18 else luck.choice(
            ("never_married", "divorced", "widowed")),
        spouse_person_id=None, no_link_reason=None, partner_died_year=None,
        late_spouse_person_id=None, survivor_outcome=None,
        retirement=0.0, disability=0.0, survivors=0.0, dependents=0.0,
        family_role="none", care_child_person_id=None, worker_type="none",
        full_benefit=None, claim_factor=None, first_paid_year=None,
        claim_state="never" if age >= 70 else "not_yet",
        di_entitled=False, di_award_year=None, di_award_age=None,
        di_recovery_year=None, di_conversion_year=None, di_converted=False,
        di_event="opening", reports_disability=luck.random() < 0.25,
        source_year=luck.choice((2022, 2023, 2024, 2024)),
        two_benefits_possible=luck.random() < 0.1,
        support_clone_index=luck.choice((0, 0, 1)),
    )
    for c in own.RECORD:
        row["partner_" + c] = None
    row.update(cells)
    return row


def own_benefit(luck, row):
    age, dice = row["age"], luck.random()
    disabled = own.fra_year(row["birth_year"]) > 2024 and age >= 16
    if disabled and dice < 0.45:
        full = money(luck, 300, 2500)
        row.update(disability=full, full_benefit=full, claim_factor=1.0,
                   worker_type="disabled_worker", di_entitled=True)
    elif disabled and dice < 0.5 and age >= 18:
        row.update(disability=money(luck, 300, 900),
                   retirement=money(luck, 100, 900), di_entitled=True,
                   worker_type="two_worker_amounts")
    elif age >= 62 and dice < 0.85:
        full, factor = money(luck, 300, 3000), luck.choice(FACTORS)
        row.update(retirement=full * factor, full_benefit=full,
                   claim_factor=factor, worker_type="retired_worker",
                   first_paid_year=row["birth_year"] + luck.randint(62, 70))
    elif 50 <= age < 62 and dice < 0.55:
        row.update(retirement=money(luck, 100, 900),
                   worker_type="retirement_before_62")
    else:
        return
    row["claim_state"] = "paid"


def role(luck, row, name, young, kinds=("survivors", "dependents")):
    """Give an amount on somebody else's record, by this right."""
    picked = luck.choice((kinds[:1], kinds[-1:], kinds))
    for kind in picked:
        row[kind] = money(luck, 20, 1500)
    row["family_role"] = name
    if name == "carer":
        row["care_child_person_id"] = min(
            young, key=lambda r: (r["age"], r["person_id"]))["person_id"]


def a_home(luck):
    """The people of one home; numbers are given before."""
    kind, people = luck.random(), []
    if kind < 0.6:
        age = luck.choice(OLD + MID)
        gap = luck.choice((-9, -2, 0, 1, 3, 12))
        one = person(luck, age, marital_status="married")
        two = person(luck, min(max(age + gap, 18), 117),
                     marital_status="married")
        two["sex"] = "male" if one["sex"] == "female" else "female"
        people += [one, two]
    elif kind < 0.8:
        people.append(person(luck, luck.choice(OLD + MID),
                             marital_status="married",
                             no_link_reason=luck.choice(
                                 ("separated", "spouse_absent",
                                  "link_missing"))))
    else:
        people.append(person(luck, luck.choice(OLD + MID)))
    if luck.random() < 0.2:
        people.append(person(luck, luck.choice(OLD + MID)))
    for _ in range(luck.choice((0, 0, 0, 1, 1, 2, 3))):
        people.append(person(luck, luck.choice(YOUNG)))
    return people


def drawn(n, seed):
    """{number: person} for n homes; numbers have gaps and no order."""
    luck, everybody = random.Random(seed), {}
    numbers = luck.sample(range(1, 40 * n), 8 * n)
    for home in range(1, n + 1):
        people = a_home(luck)
        for row in people:
            row["person_id"], row["household_id"] = numbers.pop(), home
        if len(people) > 1 and people[0]["marital_status"] == "married" and (
            people[0]["no_link_reason"] is None
        ):
            one, two = people[:2]
            one["spouse_person_id"] = two["person_id"]
            two["spouse_person_id"] = one["person_id"]
        young = [r for r in people if r["age"] < 16]
        for row in people:
            if row["age"] >= 16:
                own_benefit(luck, row)
            if row["age"] < 18 or (row["age"] == 18 and luck.random() < 0.5):
                if luck.random() < 0.6:
                    role(luck, row, "child", young)
            elif luck.random() < 0.55:
                single = row["marital_status"] == "never_married"
                if single and luck.random() < 0.7:
                    role(luck, row, "adult_child", young)
                elif young and row["age"] < 66 and luck.random() < 0.8:
                    role(luck, row, "carer", young)
                else:
                    role(luck, row, "adult", young)
            everybody[row["person_id"]] = row
    return everybody


def cells(row):
    """A person's cells under the table's names."""
    return {("monthly_" + k if k in own.AMOUNTS else k): v
            for k, v in row.items()}


def table(people, columns, order=None):
    """The people as a table with the types of `columns`."""
    rows = [cells(r) for r in people.values()]
    frame = pd.DataFrame(rows).reindex(columns=list(columns)).astype(columns)
    if order is not None:
        frame = frame.sample(frac=1, random_state=order)
        frame.index = np.arange(len(frame)) * 3 + 7
    return frame


def people(frame):
    """The table as {number: person}, with None for a missing cell."""
    names = [c.removeprefix("monthly_") if c.startswith("monthly_") else c
             for c in frame.columns]
    lists = []
    for name in frame.columns:
        column = frame[name]
        missing = column.isna().tolist()
        lists.append([None if m else v for v, m in
                      zip(column.tolist(), missing, strict=True)])
    found = {}
    for values in zip(*lists, strict=True):
        row = dict(zip(names, values, strict=True))
        found[row["person_id"]] = row
    return found


def open_2024(people_):
    """The partners' records for the linked of 2024."""
    for r in people_.values():
        mate = people_.get(r["spouse_person_id"])
        if mate is not None:
            for c in own.RECORD:
                r["partner_" + c] = mate[c]
    return people_
