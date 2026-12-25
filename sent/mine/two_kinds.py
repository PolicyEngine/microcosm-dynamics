"""Both programs and the fourth reading on prints of two kinds."""

import re
import sys
import time
from collections import Counter

import compare_prints as P
import mine
import prints
import prints2
from tools import E, R, attempt, first_copy

SAME = 1e-9


def first(text):
    out = P.first(text)
    made = R.engine_tables(first_copy(text)).coefficients
    out["listed"] = {run: set(t["year"]) for run, t in made.items()}
    return out


def why(said):
    said = re.sub(r"'[^']*'|\([^)]*\)|\d+", "#", said.partition(": ")[2])
    for part, short in (
        ("chance above", "a chance above 1"),
        ("share are empty", "shared groups of size 0"),
        ("add to zero", "sizes add to 0"),
        ("add up to nothing", "sizes add to 0"),
        ("in full for sex", "a sex without a print"),
        ("every group prints", "a sex without a print"),
        ("has no print", "a sex without a print"),
        ("must cover the sexes", "a sex without a print"),
        ("no rate stands", "U and K without a rate"),
        ("without a rate", "U and K without a rate"),
        ("0-", "a band past 120"),
        ("is no band", "a band past 120"),
        ("goes past", "a band past 120"),
        ("overlap", "bands overlap"),
        ("must end before", "bands overlap"),
    ):
        if part in said:
            return short
    return said[:60]


def main():
    kind, begin, limit = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
    draw = {"first": prints.draw, "second": prints2.draw}[kind]
    start, seed = time.time(), begin
    count, tags, stops, odd = Counter(), Counter(), Counter(), Counter()
    worst, examples = 0.0, {}
    while time.time() - start < limit:
        text, of = draw(seed)
        seed += 1
        tags.update(of)
        a, ea = attempt(lambda: first(text))
        b, eb = attempt(lambda: P.second(text))
        c, ec = attempt(lambda: mine.arrays(text))
        got = [x for x in (a, b, c) if x is not None]
        said = tuple(why(x) if x else "goes on" for x in (ea, eb, ec))
        if a is not None and c is not None:
            count["wrong years listed"] += a["listed"] != c["listed"]
        if not got:
            count["all three refuse"] += 1
            stops[said] += 1
            continue
        big = max((mine.gap(x, y) for x in got for y in got), default=0)
        if len(got) == 3 and big <= SAME:
            count["the same in all three"] += 1
            worst = max(worst, big)
            count["  with the run before the pandemic"] += (
                "before_pandemic" in c["numbers"])
            # Would the other readings of an open word show here?
            for name, how in (("first band's sizes", {"none_reaches":
                                                      "first"}),
                              ("a stop at size 0", {"zero": "stop"})):
                d, _ = attempt(lambda: mine.arrays(text, **how))
                count[f"  other reading shows: {name}"] += (
                    d is None or mine.gap(c, d) > SAME)
            continue
        count["different"] += 1
        if len(got) > 1 and big > SAME:
            count["  two that go on give different numbers"] += 1
            said += (f"numbers {big:.2g}",)
        elif len(got) > 1:
            count["  those that go on are the same"] += 1
        odd[said] += 1
        examples.setdefault(said, []).append(seed - 1)
    print("prints of the", kind, "kind:", seed - begin, "from seed", begin,
          "seconds", round(time.time() - start))
    for k, v in count.items():
        print("  ", k, v)
    print("   largest difference where alike", worst)
    print("   why all three refuse:", dict(stops))
    print("   different ones (first, second, fourth reading):")
    for said, n in odd.most_common(12):
        print("    ", n, said, "seeds", examples[said][:3])
    print("   awkward:", dict(tags.most_common()))


if __name__ == "__main__":
    main()
