"""A second answer to which families can't be priced, with its own code.

It reads the book's tables and the law's wage index, full retirement ages and
credit rates, and imports nothing from the program's price.py or cover.py.
"""

import math
from fractions import Fraction as F

import pandas as pd


def none(x):
    return None if pd.isna(x) else int(x)


def dime(x):
    return F(math.floor(x * 10), 10)


class Book:
    def __init__(self, lives):
        self.p, self.m = {}, []
        for r in lives.people.itertuples(index=False):
            self.p[int(r.person_id)] = dict(
                id=int(r.person_id),
                born=int(r.birth_month),
                par={
                    none(r.parent_person_id),
                    none(r.second_parent_person_id),
                }
                - {None},
                died=none(r.death_month),
                award=none(r.award_month),
                plan=none(r.claim_age_months),
                pay={},
            )
        for person, year, pay in lives.careers.itertuples(
            index=False, name=None
        ):
            self.p[int(person)]["pay"][int(year)] = float(pay)
        for r in lives.marriages.itertuples(index=False):
            self.m.append(
                (
                    int(r.person_id),
                    int(r.spouse_person_id),
                    int(r.start_month),
                    none(r.end_month),
                    r.ended,
                )
            )

    def family(self):
        root = {i: i for i in self.p}

        def find(i):
            while root[i] != i:
                i = root[i]
            return i

        pairs = [(a, b) for a, b, *_ in self.m]
        pairs += [(i, q) for i, x in self.p.items() for q in x["par"]]
        for a, b in pairs:
            a, b = find(a), find(b)
            root[max(a, b)] = min(a, b)
        return {i: find(i) for i in root}


def spouse_now(book, i, t):
    return next(
        (
            m[1]
            for m in book.m
            if m[0] == i and m[2] <= t and (m[3] is None or t < m[3])
        ),
        None,
    )


def alive(x, t):
    return x["born"] <= t and (x["died"] is None or t < x["died"])


class Law:
    """One person's record under one law, worked out from the Act."""

    def __init__(self, book, law, rises):
        self.book, self.law, self.rises = book, law, rises
        self.memo = {}

    def fra(self, x):
        return x["born"] + self.law.fra_months(x["born"] // 12)

    def claim(self, x):
        """The month of an own retirement claim, if it's ever made."""
        if x["award"] is not None or x["plan"] is None:
            return None
        t = x["born"] + x["plan"]
        return t if x["died"] is None or t < x["died"] else None

    def dates(self, x):
        got = [x["award"], self.claim(x), x["died"]]
        return [d for d in got if d is not None]

    def base(self, x, claims=None):
        """(year of first eligibility, amount in it) or None if uninsured.

        ``claims`` is a claim made for the question, in place of none.
        """
        key = x["id"], claims
        if key not in self.memo:
            self.memo[key] = self._base(x, claims)
        return self.memo[key]

    def _base(self, x, claims):
        dates = self.dates(x) if claims is None else [claims]
        if not dates:
            return None
        first, by = min(dates), x["born"] // 12
        dis = claims is None and x["award"] is not None
        dead = (
            claims is None
            and not dis
            and x["died"] is not None
            and x["died"] - x["born"] < 744
        )
        if dis:
            e = x["award"] // 12
        elif dead:
            e = x["died"] // 12
        else:
            e = by + 62
        quarters = 4 * sum(1 for y, v in x["pay"].items() if v > 0 and y < e)
        # 414(a)(1): one for each year after 21 and before e.
        if quarters < min(40, max(6, e - (by + 21) - 1)):
            return None
        at_death = claims is None and first == x["died"]
        upto = first // 12 - (0 if at_death else 1)
        nawi = self.law.nawi
        ix = e - 2
        indexed = sorted(
            (
                v * nawi[ix] / nawi[y] if y < ix else v
                for y, v in x["pay"].items()
                if y <= upto
            ),
            reverse=True,
        )
        elapsed = max(0, e - max(1950, by + 21) - 1)
        drop = min(5, elapsed // 5) if dis else 5
        n = max(2, elapsed - drop)
        average = math.floor(sum(indexed[:n]) / (12 * n))
        scale = nawi[ix] / nawi[1977]
        b1, b2 = (math.floor(b * scale + 0.5) for b in (180, 1085))
        cents = 90 * min(average, b1)
        cents += 32 * max(0, min(average, b2) - b1)
        cents += 15 * max(0, average - b2)
        return e, F(cents // 10, 10)

    def pia(self, x, t, claims=None):
        got = self.base(x, claims)
        if got is None:
            return F(0)
        e, amount = got
        for y in range(e, t // 12 + 1):
            if 12 * y + 11 <= t:
                rise = F(str(self.rises[y]))
                amount = dime(amount * (100 + rise) / 100)
        return amount

    def insured(self, x):
        return self.base(x) is not None

    def paid(self, x, t):
        """Alive, insured, and an own benefit has begun."""
        begun = [d for d in (x["award"], self.claim(x)) if d is not None]
        return any(d <= t for d in begun) and alive(x, t) and self.insured(x)

    def dead(self, x, t):
        return x["died"] is not None and x["died"] <= t and self.insured(x)

    def retired(self, x, t):
        c = self.claim(x)
        if x["award"] is not None:
            c = self.fra(x)
        return c is not None and c <= t

    def with_credits(self, x, t):
        """A dead worker's amount with all credits, 402(e)(2)(C)."""
        amount = self.pia(x, t)
        if x["award"] is not None:
            return amount
        until = self.claim(x)
        until = x["died"] if until is None else until
        n = max(0, min(until, x["born"] + 840) - self.fra(x))
        rate = [r for y, r in self.law.delayed_credit_by_birth_year]
        years = [y for y, r in self.law.delayed_credit_by_birth_year]
        k = max(i for i, y in enumerate(years) if y <= x["born"] // 12)
        yearly = F(rate[k]).limit_denominator(10000)
        return amount * (1 + n * yearly / 12)


def shared(book, a, b):
    return [c for c in book.p.values() if c["par"] == {a, b}]


def young(book, a, b, t):
    """A living, never married child under 16 of these two."""
    return any(
        alive(c, t)
        and t - c["born"] < 192
        and not any(m[0] == c["id"] and m[2] <= t for m in book.m)
        for c in shared(book, a, b)
    )


def reason1(L, x, last):
    a = x["award"]
    if a is None or a > last or not L.insured(x):
        return False
    by, ay = x["born"] // 12, a // 12
    elapsed = max(0, ay - max(1950, by + 21) - 1)
    if elapsed // 5 >= 3:
        return False
    for t in range(12 * 1951, 12 * ay):
        if x["pay"].get(t // 12, 0) > 0:
            continue
        adults = {x["id"]}
        for m in L.book.m:
            if m[0] == x["id"] and m[2] <= t and (m[3] is None or t <= m[3]):
                adults.add(m[1])
        for c in L.book.p.values():
            here = c["born"] <= t < c["born"] + 36
            here = here and (c["died"] is None or t <= c["died"])
            if here and c["par"] & adults:
                return True
    return False


def reason2(L, x, t):
    if x["award"] is None or x["award"] > t or not alive(x, t):
        return False
    if L.fra(x) <= t:
        return False
    return any(d > L.pia(x, t) for d in offers(L, x, t))


def offers(L, x, t):
    """What the records of a spouse or former ones could give."""
    book, i, age = L.book, x["id"], t - x["born"]
    wed = spouse_now(book, i, t)
    due = []
    for m in book.m:
        if m[0] != i or m[2] > t or (wed is not None and m[1] != wed):
            continue
        if wed is not None and not (m[3] is None or t < m[3]):
            continue
        w, long_ = book.p[m[1]], True
        if m[4] == "divorce" and m[3] <= t:
            long_ = m[3] - m[2] >= 120
        child = young(book, i, m[1], t)
        if L.paid(w, t):
            if (age >= 744 and long_) or (wed is not None and child):
                due.append(L.pia(w, t) / 2)
        if wed is None and L.dead(w, t):
            if child:
                due.append(L.pia(w, t) * 3 / 4)
            if long_ and age >= 720:
                due.append(L.with_credits(w, t))
            elif long_ and age >= 600:
                due.append(L.with_credits(w, t) * F(715, 1000))
    return due


def reason3(L, c, t, same_month=False):
    book = L.book
    if not alive(c, t) or t - c["born"] >= 216:
        return False
    if any(m[0] == c["id"] and m[2] <= t for m in book.m):
        return False
    for q in c["par"]:
        for m in book.m:
            if m[0] != q or m[1] in c["par"] or m[2] > t:
                continue
            if m[3] is not None:
                if m[4] == "divorce" and m[3] <= t:
                    continue
                if c["born"] > m[3] or (
                    c["born"] == m[3] and not same_month
                ):
                    continue
            s = book.p[m[1]]
            if L.paid(s, t) or L.dead(s, t):
                return True
    return False


def reason4(L, x, t, insured=True):
    """A survivor or spouse of a marriage that was too short."""
    book, i = L.book, x["id"]
    if not alive(x, t):
        return False
    for m in book.m:
        if m[0] != i or m[2] > t:
            continue
        w = book.p[m[1]]
        if m[4] == "death" and m[3] <= t and w["died"] == m[3]:
            joint = any(c["born"] <= m[3] for c in shared(book, i, m[1]))
            if m[3] - m[2] < 9 and not joint:
                if not insured or L.dead(w, t):
                    return True
        if (m[3] is None or t < m[3]) and t - m[2] < 12:
            joint = any(c["born"] <= t for c in shared(book, i, m[1]))
            if not joint and L.paid(w, t) and L.retired(x, t):
                return True
    return False


def reason5(L, x, t):
    book, i = L.book, x["id"]
    if not alive(x, t) or t - x["born"] < 744:
        return False
    if spouse_now(book, i, t) is not None:
        return False
    disabled = x["award"] is not None and x["award"] <= t
    if not (disabled or L.retired(x, t)):
        return False
    for m in book.m:
        if m[0] != i or m[4] != "divorce":
            continue
        if m[3] - m[2] < 120 or t - m[3] < 24:
            continue
        w = book.p[m[1]]
        if not alive(w, t) or t - w["born"] < 744:
            continue
        begun = [d for d in (w["award"], L.claim(w)) if d is not None]
        if any(d <= t for d in begun):
            continue
        if L.pia(w, t, claims=t) / 2 > L.pia(x, t):
            return True
    return False


def mine(lives, laws, rises, first, last, insured=True, same_month=False):
    """{(family, reason): (month, the people it holds for in that month)}."""
    book = Book(lives)
    fam, found = book.family(), {}

    def add(i, reason, t):
        old = found.get((fam[i], reason))
        if old is None or t < old[0]:
            found[fam[i], reason] = t, {i}
        elif t == old[0]:
            old[1].add(i)

    for law in laws:
        L = Law(book, law, rises)
        for i, x in book.p.items():
            if reason1(L, x, last):
                add(i, 1, max(first, x["award"]))
            tests = {
                2: reason2,
                3: lambda L, x, t: reason3(L, x, t, same_month),
                4: lambda L, x, t: reason4(L, x, t, insured),
                5: reason5,
            }
            for reason, test in tests.items():
                for t in range(first, last + 1):
                    if test(L, x, t):
                        add(i, reason, t)
                        break
    return found
