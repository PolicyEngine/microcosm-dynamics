"""Months before the window, on drawn books: later.py FIRST_SEED BOOKS SECONDS

1. Who is named, against a second answer: mine.py for the months in the window,
   and for earlier ones the months in which the law would pay on a record and
   price doesn't, or the other way round.
2. The payment rules once more with the law's months in place of price's own.
   Families that nobody names must get the same dollars.
"""

import collections
import os
import random
import sys
import time
from multiprocessing import Pool

sys.path.insert(0, "scripts")
from aimed import aimed
from books import LAST, drawn
from joined_run_invented import price as P
from joined_run_invented.book import family_numbers, month
from joined_run_invented.cover import not_covered
from joined_run_invented.families import changed_law, increases, todays_law
from mine import F, Book, Law, alive, mine, shared, spouse_now, young

T, C, UP = todays_law(), changed_law(), increases(LAST)
END = time.time() + float(sys.argv[3]) if len(sys.argv) > 3 else 1e18


def links_with(L, i, w, t):
    """(start, end, how) of the marriages of the two so far."""
    return [m[2:] for m in L.book.m if m[:2] == (i, w) and m[2] <= t]


def law_too(L, i, w, t):
    """Reasons 2 and 5: the law can pay on this record, and price doesn't."""
    book, x, y = L.book, L.book.p[i], L.book.p[w]
    age, wed = t - x["born"], spouse_now(book, i, t)
    if not alive(x, t) or (wed is not None and wed != w):
        return False
    own = L.pia(x, t)
    disabled = x["award"] is not None and x["award"] <= t < L.fra(x)
    for start, end, how in links_with(L, i, w, t):
        ended = how if end is not None and end <= t else ""
        if wed is not None and ended:
            continue
        long_ = ended != "divorce" or end - start >= 120
        if disabled and L.paid(y, t):
            care = not ended and young(book, i, w, t)
            if (age >= 744 and long_ or care) and L.pia(y, t) / 2 > own:
                return True
        if disabled and L.dead(y, t) and wed is None:
            due = [L.pia(y, t) * F(3, 4)] if young(book, i, w, t) else []
            if long_ and age >= 600:
                due.append(L.with_credits(y, t) * (1 if age >= 720 else F(715, 1000)))
            if any(d > own for d in due):
                return True
        begun = [d for d in (y["award"], L.claim(y)) if d is not None]
        waits = alive(y, t) and not any(d <= t for d in begun)
        if (
            wed is None
            and how == "divorce"
            and end - start >= 120
            and t - end >= 24
            and age >= 744
            and t - y["born"] >= 744
            and waits
            and (disabled or L.retired(x, t))
            and L.pia(y, t, claims=t) / 2 > own
        ):
            return True
    return False


def price_only(L, i, w, t):
    """Reason 4: a spouse of less than a year, without a child of the two."""
    x, y = L.book.p[i], L.book.p[w]
    if not (alive(x, t) and L.retired(x, t) and L.paid(y, t)):
        return False
    for start, end, _ in links_with(L, i, w, t):
        if (end is None or t < end) and t - start < 12:
            return not any(c["born"] <= t for c in shared(L.book, i, w))
    return False


def used_in(L, case, first, last):
    """The others' records that the program has a person on, and since when."""
    used = {}
    for t, places, _ in P.follow(case, last):
        for w, i in places:
            if w != i and t >= first:
                used.setdefault((i, w, alive(L.book.p[w], t)), t)
    return used


def with_the_laws_months(L, lives, law, first, last):
    """price, with each reduction for age counted from the law's months."""
    real, memo = P.start_of, {}

    def start_of(case, person, place, past, now):
        found = real(case, person, place, past, now)
        widow = place.role in P.WIDOWS
        if place.child is not None and not widow:
            return found
        i, w = person.id, place.worker
        if (i, w, widow) not in memo:
            memo[i, w, widow] = [], []
            for t in range(person.born, last + 1):
                if alive(L.book.p[w], t) == widow:
                    continue
                if law_too(L, i, w, t) and (t - person.born >= 720 or not widow) and (widow or not young(L.book, i, w, t)):
                    memo[i, w, widow][0].append(t)
                if price_only(L, i, w, t):
                    memo[i, w, widow][1].append(t)
        more, less = memo[i, w, widow]
        had = {*past.had[w, i, widow], *more} - {*less}
        months = sorted(t for t in had if t <= now) or [now]
        return found._replace(reduction=P.reduction_months(person, widow, months, case.law))

    P.start_of = start_of
    try:
        return P.price(lives, law, UP, first, last).paid
    finally:
        P.start_of = real


def one(seed):
    if time.time() > END:
        return None
    try:
        return answer(seed)
    except Exception as error:
        return seed, "failed", [f"{type(error).__name__}: {str(error)[:200]}"], [], []


def answer(seed):
    r = random.Random(seed + 7)
    try:
        if seed < 100000:
            lives, first, _, kind = drawn(seed)
        else:
            lives, first, kind = aimed(seed)
    except ValueError as error:
        return seed, "no book", [str(error)[:50]], [], []
    if kind == "step" and seed % 5:
        return seed, "no book", ["a stepfamily, left out"], [], []
    if seed < 100000:
        first = min(first + r.choice([0, 3, 6, 9, 12, 13, 18, 24, 36, 60]), month(LAST, 1))
    last = min(first + r.choice([0, 5, 11]), month(LAST, 12))
    laws = r.choice([[T], [C], [T, C]])
    table = not_covered(lives, laws, UP, first, last)
    theirs = {(row.family, row.reason): row.month for row in table.itertuples()}
    inside = {k: t for k, (t, _) in mine(lives, laws, UP, first, last, insured=False).items()}
    ours, book, odd, notes = dict(inside), Book(lives), [], []
    number = book.family()
    for law in laws:
        L, case = Law(book, law, UP), P.case_of(lives, law, UP, first, last)
        for i, w, living in used_in(L, case, first, last):
            x = book.p[i]
            for t in range(x["born"], min(first, L.fra(x))):
                if alive(book.p[w], t) != living:
                    continue
                if price_only(L, i, w, t):
                    ours[number[i], 4] = first
                if law_too(L, i, w, t):
                    disabled = x["award"] is not None and x["award"] <= t
                    paid = L.paid(book.p[w], t) or not living
                    if disabled and paid:
                        ours[number[i], 2] = first
                    if living and not paid:
                        ours[number[i], 5] = first
    if ours != theirs:
        odd.append(("named", "second", ours, "program", theirs))
    earlier = {k for k in ours if ours[k] != inside.get(k)}
    law = laws[0]
    if not any(k[1] == 1 for k in ours):
        named = {f for f, _ in ({(a, b) for a, b, *_ in not_covered(lives, [law], UP, first, last).itertuples(index=False)})}
        within = {f for f, _ in mine(lives, [law], UP, first, last, insured=False)}
        L = Law(book, law, UP)
        a = P.price(lives, law, UP, first, last).paid
        b = with_the_laws_months(L, lives, law, first, last)
        keys = ["month", "worker_id", "person_id", "role"]
        assert a[keys].equals(b[keys])
        moved = {number[i] for i in a.loc[a["dollars"].fillna(-1) != b["dollars"].fillna(-1), "person_id"]}
        if moved - named:
            odd.append(("not named, and other dollars", sorted(moved - named), a["dollars"].tolist()[:4], b["dollars"].tolist()[:4]))
        for f in set(number.values()):
            if f in named - within:
                notes.append("named for earlier months: " + ("other dollars" if f in moved else "the same dollars"))
            elif f in moved:
                notes.append("other dollars, named in the window")
            elif f not in named:
                notes.append("not named, the same dollars")
    return seed, kind, odd, [r for _, r in earlier], notes


if __name__ == "__main__":
    start, books = int(sys.argv[1]), int(sys.argv[2])
    clock, done, bad = time.time(), 0, collections.Counter()
    rows, said, odd, same = collections.Counter(), collections.Counter(), [], []
    with Pool(int(os.environ.get("POOL", 3))) as pool:
        for got in pool.imap_unordered(one, range(start, start + books), 5):
            if got is None:
                continue
            seed, kind, odds, reasons, notes = got
            if kind == "no book":
                bad[odds[0]] += 1
                continue
            done += 1
            rows.update(reasons)
            said.update(notes)
            same += [(seed, reasons)] * any("the same dollars" in n and "earlier" in n for n in notes)
            if odds:
                odd.append((seed, kind, odds))
    print(f"{done} books in {time.time() - clock:.0f} s; no book: {dict(bad)}")
    print("rows only for earlier months, by reason", sorted(rows.items()))
    print("families", dict(said))
    print("named for earlier months, with the same dollars:", sorted(same)[:25])
    print(len(odd), "books with a difference")
    for line in sorted(odd, key=lambda o: o[0])[:20]:
        print("  ", str(line)[:420])
