"""INVENTED DATA. The whole book of the loop, drawn people too, in ``not_covered`` and ``price``.

It prints counts and times, no dollars. The rows of the hand-written families have to be the same
as without the drawn people.
"""
import sys, time
from collections import Counter

sys.path.insert(0, "tests")
import pandas as pd  # noqa: E402
import test_joined_run_loop as t  # noqa: E402
from joined_run_invented import checks, cover, families, opening  # noqa: E402
from joined_run_invented import history as back  # noqa: E402
from joined_run_invented import price as pricing  # noqa: E402
from joined_run_invented.book import family_numbers, month  # noqa: E402

LAST = month(int(sys.argv[1]) if len(sys.argv) > 1 else 2034, 12)
HOMES = int(sys.argv[2]) if len(sys.argv) > 2 else opening.HOUSEHOLDS
LAWS = {"today": families.todays_law, "changed": families.changed_law}
script = opening.ten_families()
book = t.go(script, households=HOMES).book
rises, clock = families.increases(), time.perf_counter()


def lap(what):
    global clock
    now = time.perf_counter()
    print(f"{what}: {now - clock:.1f} s", flush=True)
    clock = now


part, names = back.hand_written_part(book, script)
number = family_numbers(book)
hand = {number[p] for p in part.people["person_id"]}
print("INVENTED DATA.", len(number), "people in", len(set(number.values())), "families,", len(hand), "of them hand-written")
named = cover.not_covered(book, [law() for law in LAWS.values()], rises, pricing.START, LAST)
lap("not_covered")
print("named, by reason:", dict(Counter(named["reason"])), "families:", named["family"].nunique(), "hand-written ones:", sorted(set(named["family"]) & hand))
out = set(named["family"])
rest = opening.only(book, {p for p, f in number.items() if f not in out})
for name, law in LAWS.items():
    try:
        priced = pricing.price(rest, law(), rises, pricing.START, LAST)
    except ValueError as error:
        print(name, "stopped:", error)
        continue
    lap(f"{name}: price, {len(rest.people)} people")
    checks.accounts(priced, rest, law(), rises, pricing.START, LAST)
    lap(f"{name}: accounts")
    found = priced.outcomes
    refused = found["reason"].ne("")
    print(name, "group months:", len(found), "refused:", dict(Counter(found.loc[refused, "reason"])))
    alone = pricing.price(part, law(), rises, pricing.START, LAST)
    for one, other in zip(priced[:2], alone[:2], strict=True):
        one = one[one["group"].map(number).isin(hand)].reset_index(drop=True)
        pd.testing.assert_frame_equal(one, other)
    lap(f"{name}: the hand-written families' rows are the same without the drawn people")
