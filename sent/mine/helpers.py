"""Offer the word helpers chosen letters, and the scene chosen pairs."""

import importlib
import random

A = importlib.import_module("tests.group_breakdowns.test_compared_tables")
B = importlib.import_module("tests.group_breakdowns.test_source_groups")


class Stub:
    def __init__(self, words):
        self.words = list(words)

    def integers(self, *_, **__):
        return len(self.words[0])

    def choice(self, letters, size):
        return list(self.words.pop(0))


DRAWS = random.Random(7)


def fresh():
    return "".join(DRAWS.choices("bcdghjkpqtvwxyz", k=12))


for name, module in (("A", A), ("B", B)):
    keep = module.RNG
    good = "qzxjvkwpqzx"
    offers = ["population", "unclassified", "denominator"]
    if name == "A":
        offers.append("unsupported")
    else:
        offers += ["qqqqmaleqqqq", "qqqqnanqqqqq", "qqinfqqqqqqq"]
    module.RNG = Stub([good])
    assert module.word() == good
    offers += [good, good[:10], good[1:], "ab" + good + "cd"]
    for offer in offers:
        module.RNG = Stub([offer, fresh()])
        state = "TAKEN" if module.word() == offer else "drawn again"
        print(name, "offered", offer, "->", state)
    module.RNG = keep

old = B.spread


def blank_first(items, size):
    items = list(items)
    if items and isinstance(items[0], tuple):
        blank = [p for p in items if p[0] is None]
        return (blank * size)[:size]
    return old(items, size)


B.spread = blank_first
for table in (B.TABLE_19, B.TABLE_21, B.TABLE_6):
    least = min(
        sum(s is not None for s in B.small(table)[1]["people"]["sex"])
        for _ in range(50)
    )
    print(table, "fewest people with a sex:", least)
B.spread = old
