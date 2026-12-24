"""The drawn books in which a refused month of the old program is paid now.

Usage: again.py OLD NEW TESTS SEED BOOKS 1. Shows each such stretch of months with
both reasons, and checks a later first month on every third of these books.
"""
import random
import sys
import time
from itertools import groupby

import drawn

drawn.ready()
old, new, _ = drawn.VERSIONS
Role = new.price.Role
clock, looked, shown, later = time.time(), 0, 0, 0
for number in range(drawn.BOOKS):
    book = drawn.a_book(random.Random(f"{drawn.SEED}-{number}"))
    law = ("todays_law", "changed_law")[number % 2]
    new.families._PEOPLE, new.families._MARRIAGES, new.families._PAY = book
    try:
        lives = new.families.invented_lives()
        laws = getattr(new.families, law)(), new.families.increases()
        case = new.price.case_of(lives, *laws, drawn.START, drawn.LAST)
    except ValueError:
        continue
    asked = any(
        place.role is Role.DIVORCED_SPOUSE and place.start.child_in_care
        for _, places, _ in new.price.follow(case, drawn.LAST)
        for place in places.values()
    )
    if not asked:
        continue
    looked += 1
    was, now = (drawn.priced(v, book, law)[1] for v in (old, new))
    if looked % 3 == 0:
        first = drawn.START + 7 * (number % 13)
        cut = new.price.price(lives, *laws, first, drawn.LAST)
        for name in ("paid", "outcomes", "records"):
            table = getattr(now, name)
            table = table[table["month"] >= first].reset_index(drop=True)
            assert table.equals(getattr(cut, name)), (number, name)
        later += 1
    reasons = [{(r.month, r.group): r.reason for r in v.outcomes.itertuples()} for v in (was, now)]
    odd = [key for key, reason in reasons[1].items() if not reason and reasons[0].get(key)]
    if not odd:
        continue
    shown += 1
    print("BOOK", number, law)
    for line in (*book[0].items(), *book[1]):
        print("  ", line)
    everything = sorted(set(reasons[0]) | set(reasons[1]))
    for group in sorted({g for _, g in everything}):
        months = [(m, reasons[0].get((m, group)), reasons[1].get((m, group))) for m, g in everything if g == group]
        for key, part in groupby(months, key=lambda x: x[1:]):
            part = list(part)
            paid = now.paid[now.paid["month"].eq(part[0][0]) & now.paid["group"].eq(group)]
            who = [(r.worker_id, r.person_id, r.role, str(r.dollars)) for r in paid.itertuples()]
            print("   group", group, drawn.text(part[0][0]), "to", drawn.text(part[-1][0]), "was", repr(key[0]), "now", repr(key[1]), who)
print(looked, "books looked at,", shown, "shown,", later, "with a later first month,", round(time.time() - clock), "seconds")
