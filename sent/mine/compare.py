"""Compares not_covered with a second answer on drawn books, and own benefits
with credits counted month by month: compare.py FIRST_SEED BOOKS SECONDS"""

import collections
import math
import os
import sys
import time
from fractions import Fraction as F
from multiprocessing import Pool

sys.path.insert(0, "scripts")
from books import LAST, drawn
from joined_run_invented.book import family_numbers, month
from joined_run_invented import cover
from joined_run_invented.cover import not_covered
from joined_run_invented.families import changed_law, increases, todays_law
from joined_run_invented.price import price
from mine import Book, Law, alive, dime, mine, offers

T, C, UP = todays_law(), changed_law(), increases(LAST)
END = time.time() + float(sys.argv[3]) if len(sys.argv) > 3 else 1e18


def own_dollars(L, x, t):
    """An own retirement benefit in whole dollars, with 402(q) and (w)."""
    claim, full, at70 = L.claim(x), L.fra(x), x["born"] + 840
    factor = F(1)
    for n in range(full - claim):
        factor -= F(5, 900) if n < 36 else F(5, 1200)
    got = [
        k
        for k in range(full, min(claim, at70))
        if t >= at70 or k // 12 < t // 12
    ]
    factor += len(got) * F(2, 300)
    return math.floor(dime(L.pia(x, t) * factor))


def amounts(lives, law, first, last):
    """The amounts behind reasons 2 and 5, one by one."""
    case = cover.case_of(lives, law, UP, first, last)
    L, odd, n = Law(Book(lives), law, UP), [], 0
    for t in {first, (first + last) // 2, last}:
        for i, x in L.book.p.items():
            if not alive(x, t):
                continue
            person = case.people[i]
            if x["award"] is not None and x["award"] <= t < L.fra(x):
                a = sorted(d for d in cover.amounts_while_disabled(case, person, t) if d)
                b = sorted(d for d in offers(L, x, t) if d)
                n += len(b)
                if a != b or cover.own_amount(case, person, t) != L.pia(x, t):
                    odd.append(("offers", i, t, a, b))
            begun = [d for d in (x["award"], L.claim(x)) if d is not None]
            if t - x["born"] >= 744 and not any(d <= t for d in begun):
                n += 1
                a = cover.amount_from_a_claim(case, person, t)
                if a != L.pia(x, t, claims=t):
                    odd.append(("claim", i, t, a, L.pia(x, t, claims=t)))
    return odd, n


def one(seed):
    try:
        return answer(seed)
    except Exception as error:
        return seed, "failed", [(type(error).__name__, str(error)[:200])], [], 0, 0


def answer(seed):
    if time.time() > END:
        return None
    try:
        lives, first, last, kind = drawn(seed)
    except ValueError as error:
        return seed, "no book", str(error)[:60], [], 0, 0
    laws = [[T, C], [C], [T]][seed % 3 if seed % 5 == 0 else 0]
    table = not_covered(lives, laws, UP, first, last)
    theirs = {(r.family, r.reason): (r.month, r.person_id) for r in table.itertuples()}
    assert len(theirs) == len(table)
    odd = []
    second = mine(lives, laws, UP, first, last, insured=False)
    ours = {k: (t, min(who)) for k, (t, who) in second.items()}
    for key in ours.keys() | theirs.keys():
        if ours.get(key) != theirs.get(key):
            odd.append((key, "second", ours.get(key), "program", theirs.get(key)))
    strict = {k: v[0] for k, v in mine(lives, laws, UP, first, last, insured=True).items()}
    loose = {k: v[0] for k, v in second.items()}
    if strict != loose:
        kind += "+uninsured"
    if Book(lives).family() != family_numbers(lives):
        odd.append("families differ")
    more, checked = amounts(lives, laws[0], first, last)
    odd += more
    counted = 0
    if seed % 2 == 0:
        law = laws[-1]
        book = Book(lives)
        L = Law(book, law, UP)
        stops = any(r == 1 for _, r in mine(lives, [law], UP, first, last))
        try:
            paid = price(lives, law, UP, first, last).paid
        except ValueError as error:
            if not stops or "215(b)(2)(A)" not in str(error):
                odd.append(("price", str(error)[:90]))
            paid = None
        else:
            if stops:
                odd.append("price goes on")
        if paid is not None:
            for r in paid[paid["role"] == "retired_worker"].itertuples():
                x = book.p[r.person_id]
                if x["award"] is None:
                    counted += 1
                    want = own_dollars(L, x, r.month)
                    if want != r.dollars:
                        odd.append(("own", r.person_id, r.month, want, r.dollars))
    hits = [(r, "first" if t == first else "later") for (_, r), t in loose.items()]
    return seed, kind, odd, hits, counted, checked


if __name__ == "__main__":
    start, books = int(sys.argv[1]), int(sys.argv[2])
    clock, amounts_seen = time.time(), 0
    done, kinds, hits, odd, own, bad = 0, *(collections.Counter() for _ in range(2)), [], 0, collections.Counter()
    with Pool(int(os.environ.get("POOL", 3))) as pool:
        for got in pool.imap_unordered(one, range(start, start + books), 10):
            if got is None:
                continue
            if got[1] == "no book":
                bad[got[2]] += 1
                continue
            seed, kind, odds, found, counted, checked = got
            amounts_seen += checked
            done += 1
            own += counted
            kinds[kind] += 1
            hits.update(found)
            if odds:
                odd.append((seed, kind, odds))
    print(f"{done} books in {time.time() - clock:.0f} s; no book: {dict(bad)}")
    print("kinds", dict(kinds))
    print("rows by reason", sorted(hits.items()))
    print(own, "own benefits compared,", amounts_seen, "other amounts")
    print(len(odd), "books with a difference")
    for line in sorted(odd, key=lambda o: o[0])[:25]:
        print("  ", str(line)[:400])
