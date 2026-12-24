"""Draws small books and prices each with two versions of the program, under both laws.

Usage: drawn.py OLD NEW TESTS SEED BOOKS PROCESSES SECONDS

Row by row, every difference has to go away when the new version decides as the old
one did what a refused December leaves open. And it has to be a month that the rule
names, worked out here a second way from the answers of the payment rules.
"""

import random
import sys
import time
import traceback
from collections import Counter
from multiprocessing import Pool

import shapes
from shapes import LAST, START, m, text

OPEN = "savings_clause_history_unknown"
VERSIONS = []


def linked(r):
    """Two workers who are married to each other, and each one's former spouse.

    Children whose care a divorced spouse had end it around a November or December,
    so that one record after the other is refused.
    """
    later = r.random() < 0.5
    year, years = r.randint(2029, 2033) if later else r.randint(2026, 2031), (1964, 1967) if later else (1961, 1964)
    end, plan = m(year, 12) + r.choice([0, 0, 0, -1, 1, 5]), r.choice([744, 744, 744, 760])
    people, pay = {}, {}
    for n in (1, 2, 3, 4):
        born = m(r.randint(*years), r.randint(1, 12))
        people[n] = [born, "male", None, None, None, plan if n in (1, 3) else 744]
        pay[n] = (born // 12 + 22, 2024, r.choice([0.6, 1.0, 1.0, 1.6]) if n in (1, 3) else 0.0, 0.0)
    claimed = max(people[n][0] + 760 for n in people)
    first = max(START + 3, claimed + r.randint(0, 6))
    if first > end - 4:
        return shapes.december(r)
    links = [
        (1, 2, text(first - r.choice([130, 240, 420])), text(first), "divorce"),
        (3, 4, text(first - r.choice([130, 240, 420])), text(first), "divorce"),
    ]
    stays = r.random() < 0.3
    links.append((1, 3, text(first + 1), None if stays else text(end), "" if stays else "divorce"))
    if r.random() < 0.8:
        links.append((2, 4, text(end + r.choice([1, 1, 2, 6])), None, ""))
    ends = m(year, 12) + r.choice([0, 0, 0, -1, 1]) if r.random() < 0.8 else None
    others = m(year, 11) + r.choice([0, 0, 0, -1, 1])
    for parents, died in (((1, 2), ends), ((3, 4), others)):
        people[len(people) + 1] = [first - r.randint(0, 9), "female", parents, died, None, None]
    for _ in range(r.choice([0, 1, 1, 1, 2])):
        born = m(r.randint(2010, 2024), r.randint(1, 12)) if r.random() < 0.8 else end + 1
        died = end + r.randint(-1, 3) if r.random() < 0.3 else None
        if died and died <= born:
            died = None
        people[len(people) + 1] = [born, "male", (r.choice([1, 1, 3]), None), died, None, None]
    return people, links, pay | {n: (1951, 1950, 0.0, 0.0) for n in people if n > 4}


def a_book(r):
    if r.random() >= 0.5:
        return shapes.a_book(r)
    people, links, pay = linked(r)
    table = {n: (text(b), sex, parents, text(d), text(a), plan) for n, (b, sex, parents, d, a, plan) in people.items()}
    return table, links, pay


def named_by_the_rule(result, refused_november):
    """The months that a refused December leaves open, by group.

    ``refused_november`` says if a record of a household that is refused in November
    counts as cut.
    """
    cut, doubt, found = {}, set(), set()
    for (now, group), (outcome, people) in sorted(result.given.items()):
        if outcome.unsupported is not None:
            if now % 12 == 11:
                doubt |= {w for w in people if cut.get(w) == now - 1}
            if refused_november and now % 12 == 10:
                cut |= dict.fromkeys(people, now)
            continue
        for key, record in outcome.benefits.records.items():
            if record.family_maximum_binding:
                cut[int(key)] = now
            if int(key) in doubt and any(b.subject_to_family_maximum for b in record.beneficiaries):
                found.add((now, group))
    return found


def reasons(result):
    return {(row.month, row.group): row.reason for row in result.outcomes.itertuples()}


def one_law(book, law, number, tally, odd):
    old, new = VERSIONS
    given, was = shapes.priced(old, book, law)
    given, now = shapes.priced(new, book, law)
    if given is None:
        assert was == now
        tally["the lives contradict themselves"] += 1
        return
    if isinstance(was, str) or isinstance(now, str):
        if was != now:
            odd.append(("a book is refused by one version", str(was)[:120], str(now)[:120]))
        tally["the book is refused, with the same words" if was == now else "BOOK DIFFERENT"] += 1
        return
    new.checks.accounts(now, *given, START, LAST)
    before, after = reasons(was), reasons(now)
    named, earlier = named_by_the_rule(now, True), named_by_the_rule(now, False)
    program = {key for key, reason in after.items() if reason and now.given[key][0].unsupported is None}
    choice = {key for key in program if after[key] != OPEN}
    if named - choice != program - choice:
        odd.append(("the rule names other months", sorted(named ^ program)[:4]))
    tally["group months that the new version refuses by its own rule"] += len(program)
    if any(born[0] >= 1965 for born, *_ in book[0].values()):
        tally["  books with somebody born from 1965 on"] += 1
    changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
    rows = shapes.differences(was, now)
    if not rows and not changed:
        tally["same rows"] += 1
    else:
        real = new.price.protection_unknown
        new.price.protection_unknown = old.price.protection_unknown
        try:
            undone = shapes.priced(new, book, law)[1]
        finally:
            new.price.protection_unknown = real
        by_the_rule = not shapes.differences(was, undone) and reasons(undone) == before
        right = changed == named - earlier - choice and all(not before[k] and after[k] == OPEN for k in changed)
        tally["DIFFERENT by the refused November" if by_the_rule and right else "DIFFERENT and unexplained"] += 1
        tally["  group months that were paid and are refused now"] += len(changed)
        for kind, count in rows.items():
            tally[f"  person rows, {kind}"] += count
        if not (by_the_rule and right):
            odd.append(("unexplained", by_the_rule, right, sorted(changed)[:4], dict(rows)))
    if number % 4 == 0:
        first = START + 5 * (number % 19)
        later = new.price.price(*given, first, LAST)
        for name in ("paid", "outcomes", "records"):
            table = getattr(now, name)
            table = table[table["month"] >= first].reset_index(drop=True)
            if not table.equals(getattr(later, name)):
                odd.append(("a later first month differs", name, text(first)))
        tally["priced again from a later first month"] += 1


def one_book(number):
    r, tally, odd = random.Random(f"{shapes.SEED}-{number}"), Counter(), []
    book = a_book(r)
    for law in ("todays_law", "changed_law"):
        mine = Counter()
        try:
            one_law(book, law, number, mine, odd)
        except Exception:
            odd.append(("crash", traceback.format_exc()[-900:]))
        for name, count in mine.items():
            tally[f"{law}: {name}"] += count
    if odd:
        odd.append(book)
    return tally, odd


def ready():
    VERSIONS[:] = [shapes.one_version(shapes.OLD), shapes.one_version(shapes.NEW)]


if __name__ == "__main__":
    clock, total, shown, books = time.time(), Counter(), 0, 0
    pool = None
    if shapes.PROCESSES == 1:
        ready()
        results = map(one_book, range(shapes.BOOKS))
    else:
        pool = Pool(shapes.PROCESSES, initializer=ready)
        results = pool.imap(one_book, range(shapes.BOOKS))
    for tally, odd in results:
        total += tally
        books += 1
        total["books with a difference under some law"] += any("DIFFERENT" in name for name in tally)
        total["ODD books"] += bool(odd)
        if odd and shown < 5:
            print("ODD", books - 1, *odd, sep="\n   ", flush=True)
            shown += 1
        if time.time() - clock > shapes.SECONDS:
            print("stopped for the time")
            break
    if pool:
        pool.terminate()
    print(books, "books, each under both laws, seed", shapes.SEED)
    for name, count in sorted(total.items()):
        print(f"{count:7} {name}")
    print(f"{time.time() - clock:.0f} seconds")
