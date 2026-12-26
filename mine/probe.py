"""Own cases, and drawn runs against plain loops."""
import sys
import traceback
from collections import Counter, defaultdict
from fractions import Fraction as F

import numpy as np
import pandas as pd

sys.path.insert(0, ".")
import tests.joined.test_abroad_paid as t  # noqa: E402
from populace_dynamics.joined.abroad_paid import *  # noqa: E402,F403
from populace_dynamics.joined.payments import (  # noqa: E402
    family_months,
    listed_people,
    received,
)
from populace_dynamics.joined.price_group import (  # noqa: E402
    Lives,
    StandInRecords,
)

m, who, book_of, table = t.month, t.who, t.book_of, t.table
FUND = {"retirement": "r", "survivor": "r", "disability": "d"}


def none(x):
    return None if pd.isna(x) else x


def check_split(payments, months, book, split, years, law="today"):
    left = {p: none(d) for p, d in zip(book.people.person_id, book.people.departure_month)}
    people = book.people.set_index("person_id")
    away = lambda r: left[r.person_id] is not None and r.benefit_month >= left[r.person_id]
    rows = list(payments.itertuples(index=False))
    mine = [tuple(map(none, r[:-1])) for r in rows if away(r)]
    assert [tuple(map(none, r[:-1])) for r in split.abroad.itertuples(index=False)] == mine
    mine = [tuple(map(none, r)) for r in rows if not away(r)]
    assert [tuple(map(none, r)) for r in split.here.itertuples(index=False)] == mine
    count = Counter((r.worker_id, r.benefit_month) for r in rows if not away(r) and r.source == "rules" and none(r.worker_id) is not None)
    for r in split.record_months.itertuples(index=False):
        assert r.people == count[r.worker_id, r.benefit_month]
    names = ["law", "worker_id", "benefit_month", "record_kind", "reason"]
    assert split.record_months[names].fillna("").values.tolist() == months[names].fillna("").values.tolist()
    family_months(split.here, split.record_months, unknown_kind="retirement")
    for y in years:
        if len(split.here):
            received(split.here, listed_people(book, y), y, unknown_kind="retirement")
        got = abroad_list(book, y, split.abroad, here=split.here)  # noqa: F405
        right = []
        for p in sorted(left):
            d = left[p]
            if d is None or d // 12 > y:
                continue
            his = [r for r in rows if r.person_id == p and away(r) and r.paid_year == y]
            cents = sum(int(r.paid_cents) for r in his if none(r.paid_cents) is not None)
            no = any(none(r.reason) is not None for r in his)
            state = "paid" if cents else "refused" if no else "nothing"
            old = {(none(r.worker_id), r.record_kind) for r in rows if r.person_id == p and r.benefit_month == d - 1}
            new = {(none(r.worker_id), r.record_kind) for r in his} - old
            q = people.loc[p]
            right.append((p, d, 12 * y + 11 - d, q.weight, y - q.birth_year, state, None if state == "refused" else cents // 100, len(new), none(q.claim_plan)))
        assert [tuple(map(none, r)) for r in got.itertuples(index=False)] == right, (y, got.to_dict("records"), right)
    for unknown in ("retirement", "disability"):
        got = abroad_years(split.abroad, unknown_kind=unknown)  # noqa: F405
        cells = defaultdict(list)
        for r in rows:
            if away(r):
                kind = unknown if r.record_kind == "unknown" else r.record_kind
                cells[r.law, r.paid_year, FUND[kind]].append(r)
        assert len(got) == len(cells)
        right = []
        for (a, b, c), held in cells.items():
            w = {r.person_id: F(r.weight) if False else F(str(r.weight)) for r in held}
            ok = [r for r in held if none(r.reason) is None]
            right.append((a, b, len(w), sum(w.values()), sum(w[r.person_id] * int(r.paid_cents) for r in ok) if ok else None, len(held) - len(ok), sum((w[r.person_id] for r in held if none(r.reason) is not None), F())))
        mine = [(r.law, r.paid_year, r.people, r.weight, none(r.cents), r.refused_rows, r.refused_weight) for r in got.itertuples(index=False)]
        assert sorted(map(str, mine)) == sorted(map(str, right)), (mine, right)


class Pay(StandInRecords):
    """January raises the amount; after a departure nobody knows the pay."""

    def __init__(self, lives, law, left):
        super().__init__(lives, law)
        self.left = left

    def january(self, row, year):
        d = self.left.get(row["worker_id"])
        if d is not None and year >= d // 12:
            return "pay_unknown"
        return row | {"eligibility_dimes": row["eligibility_dimes"] + 7}


def drawn_run(seed):
    g = np.random.default_rng([77, seed])
    people, pay = {}, []
    for p in range(1, 7):
        y = int(g.integers(1963, 1972))
        plan = "never" if g.random() < 0.15 else int(g.integers(744, 841))
        leaves = divmod(int(g.integers(12 * 2025, 12 * 2036)), 12) if g.random() < 0.5 else None
        dies = None
        if leaves is None and g.random() < 0.25:
            dies = divmod(int(g.integers(12 * 2026, 12 * 2036)), 12)
        q = lambda x: None if x is None else (x[0], x[1] + 1)
        people[p] = who(round(float(g.uniform(1, 3000)), 2), (y, int(g.integers(1, 13)), int(g.integers(1, 29))), plan, q(leaves), q(dies))
        level = float(g.choice([0, 30_000, 60_000, 90_000]))
        for year in range(y + 22, 2036):
            if leaves and year >= leaves[0]:
                break
            pay.append((p, year, level, "projected", None))
    for p, (a, b) in ((7, (1, 2)), (8, (3, 4))):
        people[p] = who(5.5 * p, (int(g.integers(2012, 2023)), 5, 9), None, (int(g.integers(2025, 2036)), 7) if g.random() < 0.4 else None, None, parent_person_id=a, second_parent_person_id=b)
    marriages = []
    for a, b in ((1, 2), (3, 4), (5, 6)):
        start = (int(g.integers(1990, 2005)), 3)
        end = [people[x]["death_month"] for x in (a, b) if people[x]["death_month"]]
        if end:
            e = min(end)
            marriages.append((a, b, start, (e // 12, e % 12 + 1), "death"))
        elif g.random() < 0.4:
            marriages.append((a, b, start, (int(g.integers(2012, 2031)), 4), "divorce"))
        else:
            marriages.append((a, b, start))
    book = book_of(people, marriages, pay)
    files = [(6, "survivors", "adult", 700.0, None, None, None, "no_worker")] if g.random() < 0.5 else []
    return book, files


def one_run(seed, seen):
    book, files = drawn_run(seed)
    left = {p: none(d) for p, d in zip(book.people.person_id, book.people.departure_month)}
    ways = {}
    stayed = as_if_here(book)  # noqa: F405
    for name, held in (("with", left), ("without", {})):
        ask = Pay(Lives.of(stayed), t.LAW, held)
        before = book.digest()
        between = RecordsAbroad(ask, book) if name == "with" else ask  # noqa: F405
        ways[name] = *t.priced(stayed, between, (2038, 11), files), between
        assert before == book.digest()
    payments, months, between = ways["with"]
    first = min([d for d in left.values() if d is not None], default=10**6)
    for k in (0, 1):
        a, b = (ways[w][k] for w in ("with", "without"))
        a, b = (x[x.benefit_month <= first].reset_index(drop=True) for x in (a, b))
        pd.testing.assert_frame_equal(a, b)
    touched = between.touched()
    claims = set(touched[touched.rule == CLAIM_AFTER_LEAVING].person_id)  # noqa: F405
    assert all(left[p] is not None for p in touched.person_id)
    lost = payments[payments.reason.isin(["pay_unknown", CLAIM_AFTER_LEAVING])]  # noqa: F405
    # Nobody's unknown pay after a departure reaches the payments.
    assert not (lost.reason == "pay_unknown").any(), lost[lost.reason == "pay_unknown"].head(3).to_dict("records")
    # Whoever is refused is linked with a claim abroad in the same month:
    # through shared records or shared people.
    for now, rows in lost.groupby("benefit_month"):
        seen_people = set(claims)
        rows = [(r.worker_id, r.person_id) for r in rows.itertuples()]
        for _ in range(8):
            for a, b in rows:
                if {a, b} & seen_people:
                    seen_people |= {a, b}
        assert {b for _, b in rows} <= seen_people
    away = {p for p, d in left.items() if d is not None}
    seen["refused at home"] += int((~lost.person_id.isin(away)).sum())
    split = split_abroad(payments, months, book)  # noqa: F405
    check_split(payments.reset_index(drop=True), months.reset_index(drop=True), book, split, range(2025, 2039))
    seen.update({"abroad rows": len(split.abroad), "refused": int(split.abroad.reason.notna().sum()), "claims": len(claims), "january": len(touched) - len(claims), "leavers": sum(d is not None for d in left.values())})
    if len(split.abroad):
        seen.update(split.abroad.role.tolist())


def case_c():
    book = book_of({1: who(leaves=(2030, 6)), 2: who(), 3: who(leaves=(2030, 6))})
    now = t.span((2030, 6), (2030, 11))
    rows = t.paid_rows(now[:3], 1, 1, 100) + t.paid_rows(now[3:], 1, 1, None) + t.paid_rows(now, 3, 3, None)
    months = t.on_record(now[:3], 1, 1) + t.on_record(now[3:], 1, 1, "late") + t.on_record(now, 3, 1, "late")
    s = split_abroad(table("payments", rows), table("record_months", months), book)  # noqa: F405
    f = abroad_list(book, 2030, s.abroad, here=s.here)  # noqa: F405
    print("C", f[["state", "dollars", "new_rights"]].fillna(-1).values.tolist())


def case_b_e():
    kid = {"born": (2012, 7, 9), "plan": None, "parent_person_id": 1}
    book = book_of({1: who(leaves=(2030, 3)), 2: who(**kid), 3: who(leaves=(2030, 1))})
    r = t.through(book, t.Later(book, {1: 1_000, 3: 100}), (2031, 11))
    print("E", t.dollars(r.here, 1), t.dollars(r.abroad, 1), t.dollars(r.here, 2), t.dollars(r.abroad, 2))
    x = r.split.record_months
    print("E people", [int(x[(x.worker_id == 1) & (x.benefit_month == m(w))].people.iloc[0]) for w in ((2030, 2), (2030, 3), (2030, 6), (2030, 7))])
    print("B", t.dollars(r.here, 3), t.dollars(r.abroad, 3), t.listed(book, 2030, r.split)[3])


def case_a():
    book = book_of({1: who(10.0, leaves=(2031, 4)), 2: who(20.0)}, [(1, 2, (1990, 1))])
    r = t.through(book, t.Later(book, {1: 1_000}), (2032, 11))
    print("A", t.dollars(r.here, 1)[2031], t.dollars(r.abroad, 1)[2031], t.dollars(r.here, 2)[2031], t.listed(book, 2031, r.split))


def empty():
    book = book_of({1: who(leaves=(2030, 6)), 2: who()})
    s = split_abroad(t.empty_rows("payments"), t.empty_rows("record_months"), book)  # noqa: F405
    print("empty", t.listed(book, 2031, s), len(abroad_years(s.abroad, unknown_kind="retirement")), s.abroad.dtypes.equals(t.empty_rows("payments").dtypes))  # noqa: F405


for f in (case_a, case_b_e, case_c, empty):
    try:
        f()
    except Exception:
        print("FAILED", f.__name__, traceback.format_exc()[-900:])
SEEDS = 130
seen, bad = Counter(), 0
for seed in range(SEEDS):
    try:
        one_run(seed, seen)
    except Exception:
        bad += 1
        if bad <= 4:
            print("FAILED seed", seed, traceback.format_exc()[-1300:])
print("drawn runs", SEEDS - bad, "right,", bad, "wrong;", dict(seen))
rng_bad = 0
for seed in range(40):
    p, mm, b = t.drawn(np.random.default_rng([5, seed]))
    p, mm = (x[x.law == "today"].reset_index(drop=True) for x in (p, mm))
    try:
        check_split(p, mm, b, split_abroad(p, mm, b), (2029, 2030, 2031))  # noqa: F405
    except Exception:
        rng_bad += 1
        if rng_bad <= 2:
            print("FAILED set", seed, traceback.format_exc()[-1300:])
print("drawn sets", 40 - rng_bad, "right,", rng_bad, "wrong")
