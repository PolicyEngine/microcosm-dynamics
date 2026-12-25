"""Random made-up people: the program against a second reading of the rule.

    python random_people.py OLD SECONDS PROCESSES [FIRST]
"""
import sys
import time
from collections import Counter
from multiprocessing import Pool

import mine as m
import numpy as np

cr = m.cr
REG = m.compared_tables.load_register()
OLD = m.load_old(sys.argv[1]) if len(sys.argv) > 1 else None


def tally(tables):
    seen = Counter()
    letters = {spec[0]: letter for letter, spec in m.RULE.items()} | {"Sex": "C"}
    for table, items in tables.items():
        for item in items:
            letter = "I" if table == m.T6 else letters[item["group"]]
            rows = item.get("rows")
            if not rows:
                seen[letter, "not printed" + (" in 21" if table == m.T21 else "")] += 1
                continue
            own = m.RULE[letter][3] if letter != "I" else None
            last = own is not None and rows[-1]["label"].lower() == own
            seen[letter, f"{len(rows) - last} rows" + (" and one apart" if last else "")] += 1
            seen[letter, "note"] += "note" in item
    return seen


END = [np.inf]


def until(end):
    END[0] = end


def one(seed):
    if time.time() > END[0]:
        return None
    rng = np.random.default_rng([2026, seed])
    kind = seed % 4
    wrong, seen, same = [], Counter(), 0
    start = time.time()
    try:
        if kind == 3:
            for _ in range(200):
                men, women = (int(x) for x in rng.choice([60, 99, 100, 130, 400, 975], 2))
                unknown = int(rng.choice([0, 0, 0, 1, 30]))
                n = men + women + unknown
                get = {}
                for o in (2, 3, 4, 5):
                    a, b = (int(rng.choice([0, 9, 10, 40, k - 10, k - 9, k])) if rng.random() < 0.25 else 40 for k in (men, women))
                    get[o] = (a, b, min(n, a + b + int(rng.integers(0, unknown + 1))))
                source = m.source_6(men, women, unknown, get, {(o, r): float(rng.uniform(-0.1, 100)) for o in get for r in ("men", "women", "all")})
                results = cr.minimum_results(source, cr.SETTINGS["minimum_benefit"])
                tables = m.tables_of(m.finish(results, REG))
                wrong += m.differences(m.expected_6(source), tables)
                seen += tally(tables)
            return seed, wrong, seen, same, time.time() - start
        if kind == 2 or kind == 0:
            settings = cr.SETTINGS["uniform_cut"]
            p = m.random_cut(rng)
            make = lambda module: m.cut_people(p, module)
            expected = m.cut_expected(p)
        else:
            settings = cr.SETTINGS["cola" if seed % 8 == 1 else "fra68"]
            p, base, reform = m.random_projected(rng)
            make = lambda module: m.projected(p, base, reform, module)
            expected = m.projected_expected(p, base, reform)
        pop = make(cr)
        results = cr.tabulate(pop, settings, REG)
        tables = m.tables_of(m.finish(results, REG))
        wrong += m.differences(expected, tables)
        seen += tally(tables)
        if OLD and seed % 3 == 0:
            twin = make(OLD)
            was = OLD.tabulate(twin, OLD.SETTINGS[settings["test"]], REG)
            other, same = m.compare_old(OLD, pop, twin, results, was, settings, REG)
            wrong += [("old and new", x) for x in other]
            if pop.tabulation != twin.tabulation:
                wrong.append("the finished test differs")
    except Exception as error:
        import traceback
        wrong.append("".join(traceback.format_exception(error))[-700:])
    return seed, wrong, seen, same, time.time() - start


def main():
    seconds, workers = float(sys.argv[2]), int(sys.argv[3])
    first = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    start, seen, runs, bad, same, compared, longest = time.time(), Counter(), Counter(), 0, 0, 0, 0

    until(start + seconds)
    seeds = range(first, first + 3000)
    with Pool(workers, until, (start + seconds,)) as pool:
        for found in pool.imap(one, seeds) if workers > 1 else map(one, seeds):
            if found is None:
                break
            seed, wrong, more, equal, spent = found
            runs[seed % 4] += 1
            seen += more
            same += equal
            compared += equal > 0
            longest = max(longest, spent)
            if wrong:
                bad += 1
                if bad < 7:
                    print("DIFFERS seed", seed, len(wrong), str(wrong[0])[:1500])
    print("populations: test 2", runs[0] + runs[2], "| tests 1 and 3", runs[1], "| test 4", 200 * runs[3],
          "| with a difference", bad, "| slowest", round(longest, 1), "s")
    print("old and new:", compared, "populations with", same, "unmerged rows alike in every digit")
    for letter in "ABCDEFGHI":
        print(letter, ", ".join(f"{k}: {v}" for (x, k), v in sorted(seen.items()) if x == letter and v))


if __name__ == "__main__":
    main()
