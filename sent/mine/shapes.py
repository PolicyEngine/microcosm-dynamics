"""Draws small books and prices each with two versions of the program.

Usage: drawn.py OLD NEW TESTS SEED BOOKS PROCESSES [SECONDS]

OLD and NEW are folders that hold joined_run_invented, TESTS is the one with
the test file. Every difference between the two is put down to the change that
makes it. Every reduction for age of the new version is counted a second way.
"""

import importlib
import random
import sys
import time
import traceback
from collections import Counter
from multiprocessing import Pool
from types import SimpleNamespace

OLD, NEW, TESTS = sys.argv[1:4]
SEED, BOOKS, PROCESSES = map(int, sys.argv[4:7])
SECONDS = int(sys.argv[7]) if len(sys.argv) > 7 else 600
START, LAST = 12 * 2025, 12 * 2034 + 11


def m(year, number):
    return 12 * year + number - 1


def text(value):
    return value and (value // 12, value % 12 + 1)


def one_version(folder):
    for name in [n for n in sys.modules if n.startswith("joined_run_inv")]:
        del sys.modules[name]
    sys.path.insert(0, folder)
    names = "families", "price", "checks", "book"
    found = {n: importlib.import_module(f"joined_run_invented.{n}") for n in names}
    sys.path.remove(folder)
    return SimpleNamespace(**found)


# Books -----------------------------------------------------------------------


def near(r, born):
    """A month near an age that matters."""
    age = r.choice([744, 744, 791, 792, 793, 803, 804, 804, 805, 840])
    return born + age + r.choice([0, 0, 0, -1, 1, -5, 5, -12, 12, 24])


def older_couple(r):
    """She or he turns 62 to 70 in these years, and marries once or more.

    In every other book a long marriage to somebody who is paid ends in
    divorce between 62 and full retirement age, and a child is born then.
    """
    born, close = m(r.randint(1959, 1967), r.randint(1, 12)), r.random() < 0.5
    plan = r.choice([744, 744, 744, 745, 750, 768, 803, 804, 805, 840, None])
    people = {1: [born, "female", None, None, None, plan]}
    pay = {1: (born // 12 + 22, 2024, r.choice([0.0, 0.0, 0.0, 0.1, 0.3]), 0.0)}
    for n in (2, 3):
        man = m(r.randint(1950, 1970), r.randint(1, 12))
        award = man + r.randint(400, 743) if r.random() < 0.3 else None
        if award and award > m(2033, 1):
            award = None
        death = near(r, born) if r.random() < 0.3 else None
        if death and (death <= START - 60 or (award and death <= award)):
            death = None
        his_plan = r.choice([744, 744, 744, 756, 804, 816, 840])
        people[n] = [man, "male", None, death, award, his_plan]
        share = r.choice([1.0, 1.0, 1.4, 1.8]) if n == 2 else r.choice([0.0, 0.7, 1.4])
        pay[n] = (man // 12 + 22, 2024, share, 0.0)
    if close:
        people[1][5] = r.choice([744, 744, 745, 756])
        pay[1] = (1951, 1950, 0.0, 0.0)
        people[2] = [m(r.randint(1950, 1962), 3), "male", None, None, None, 744]
    links, now = [], 0
    for turn in range(r.choice([1, 2, 2, 2, 3])):
        man = 2 if turn == 0 or r.random() < 0.3 else 3
        both = max(people[1][0], people[man][0]) + 217
        if turn == 0:
            end = near(r, born)
            start = max(both, end - r.choice([110, 119, 120, 200, 250, 300, 400]))
            if close:
                end = max(START + 1, born + 744) + r.randint(0, 70)
                start = end - r.choice([120, 200, 300])
        else:
            start = max(both, now + r.choice([0, 0, 1, 2, 6, 12, 24]))
            end = start + r.choice([1, 2, 5, 12, 13, 30, 120])
        ended, death = "divorce", people[man][3]
        if death and end >= death:
            end, ended = death, "death"
        if start >= end or start > m(2034, 1):
            break
        if end > LAST or (ended == "divorce" and r.random() < 0.1):
            end, ended = None, ""
        links.append((man, 1, text(start), text(end), ended))
        if end is None:
            break
        now = end
    for _ in range(r.choice([0, 1, 1, 2, 2, 3])):
        man = r.choice([2, 2, 2, 3])
        marks = [near(r, born)] + 2 * [12 * link[3][0] + link[3][1] - 1 for link in links if link[3]]
        birth = r.choice(marks) + r.choice([0, 0, -1, 1, 2, 3, 7, 15, 30, -100])
        death = birth + r.choice([1, 2, 5, 12, 20]) if r.random() < 0.6 else None
        if close and links[0][3]:
            man, end = 2, 12 * links[0][3][0] + links[0][3][1] - 1
            birth = end + r.randint(-4, 14)
            death = birth + r.randint(1, 24) if r.random() < 0.8 else None
        if birth >= min(LAST, people[man][3] or LAST) or birth < people[1][0] + 240:
            continue
        if death and death > LAST:
            death = None
        n = len(people) + 1
        people[n] = [birth, "male", (1, man), death, None, None]
        pay[n] = (1951, 1950, 0.0, 0.0)
    if r.random() < 0.5:
        # The woman and the men change places in the book.
        for person in people.values():
            if person[2] is None:
                person[1] = {"male": "female", "female": "male"}[person[1]]
    return people, links, pay


def young_worker(r):
    """An award before 37, years without pay, and small children."""
    born = m(r.randint(1994, 2004), r.randint(1, 12))
    award = max(START, born + r.randint(300, 440)) + r.randint(0, 60)
    last_paid = award // 12 - 1 - r.choice([0, 1, 1, 2, 3])
    first = born // 12 + 22
    people = {
        1: [born, "male", None, None, min(award, LAST), None],
        2: [m(r.randint(1994, 2004), 5), "female", None, None, None, None],
    }
    pay = {1: (first, max(first + 1, last_paid), 0.8, 0.0), 2: (1951, 1950, 0.0, 0.0)}
    unpaid = m(last_paid + 1, 1)
    links, start, end = [], unpaid, None
    if r.random() < 0.8:
        start = max(born + 220, people[2][0] + 220, unpaid + r.randint(-40, 14))
        end = start + r.randint(1, 40)
        if end >= LAST:
            end = None
        links.append((1, 2, text(start), text(end), "divorce" if end else ""))
    if r.random() < 0.6:
        # One year without pay, in which a marriage and a child of the spouse
        # alone come and go.
        year = r.randint(2025, 2032)
        a, b = m(year, r.randint(1, 12)), m(year, r.randint(1, 12))
        people[1][4], pay[1] = m(year + 1, r.randint(1, 12)), (first, year - 1, 0.8, 0.0)
        birth, death, start, end = r.choice([
            (b, None, a - 30, a), (a - 36, None, b, None), (a - 20, a, b, None),
            (a - 20, a, b, b + 9), (b, None, a, None), (b - 30, b, a - 5, a)])
        people[3] = [birth, "female", (r.choice([1, 2, 2, 2]), None), death, None, None]
        pay[3] = (1951, 1950, 0.0, 0.0)
        return people, [(1, 2, text(start), text(end), "divorce" if end else "")], pay
    for n in range(3, 3 + r.choice([1, 1, 2])):
        birth = r.choice([unpaid - 36, unpaid, end or unpaid, end or unpaid, start - 36]) + r.randint(-9, 9)
        death = birth + r.randint(1, 30) if r.random() < 0.4 else None
        people[n] = [birth, "female", r.choice([(1, None), (2, None), (2, None), (2, 1)])]
        people[n] += [death if death and death <= LAST else None, None, None]
        pay[n] = (1951, 1950, 0.0, 0.0)
    return people, links, pay


def december(r):
    """A divorced spouse whose care of a child ends about when benefits rise.

    The worker has other children too, and the spouse may marry again.
    """
    hers, year = m(r.randint(1959, 1965), r.randint(1, 12)), r.randint(2027, 2032)
    ends = m(year, r.choice([10, 11, 12, 12, 12, 12])) + r.choice([0, 0, 0, 12])
    divorce = ends - r.randint(1, 30)
    birth = r.choice([divorce - r.randint(0, 25), hers + 744 - r.randint(1, 30)])
    birth = min(birth, divorce)
    people = {
        1: [m(r.randint(1957, 1964), 4), "male", None, r.choice([None, None, ends + 3]), None, r.choice([744, 744, 760])],
        2: [hers, "female", None, None, None, r.choice([744, 744, 750])],
        3: [m(1960, 5), "male", None, None, None, 744],
        4: [birth, "male", (1, 2), ends, None, None],
    }
    for n in range(5, 5 + r.choice([0, 1, 1, 1, 1, 2])):
        died = ends + r.randint(-1, 4) if r.random() < 0.3 else None
        people[n] = [m(r.randint(2010, 2024), 6), "female", (1, r.choice([None, None, None, None, 2])), died, None, None]
    pay = dict.fromkeys(people, (1951, 1950, 0.0, 0.0))
    pay[1] = (people[1][0] // 12 + 22, 2024, r.choice([0.5, 1.0, 1.6]), 0.0)
    links = [(1, 2, text(divorce - r.choice([119, 120, 240, 240, 300, 300])), text(divorce), "divorce")]
    if r.random() < 0.85:
        links.append((3, 2, text(ends + r.randint(0, 5)), None, ""))
    return people, links, pay


def a_book(r):
    kind = r.random()
    kind = young_worker if kind < 0.25 else december if kind < 0.5 else older_couple
    people, links, pay = kind(r)
    table = {
        n: (text(born), sex, parents, text(death), text(award), plan)
        for n, (born, sex, parents, death, award, plan) in people.items()
    }
    return table, links, pay


# Two versions ----------------------------------------------------------------


def undone(new, old_count, old_first):
    """The new ``start_of`` without one of its two changes, or without both."""
    p = new.price
    spouses = p.Role.SPOUSE, p.Role.DIVORCED_SPOUSE

    def start_of(case, person, place, past, now):
        widow, care = place.role in p.WIDOWS, place.child is not None
        if not widow and place.role not in spouses:
            return p.Start(0, False)
        key = place.worker, person.id
        first = past.care.setdefault((*key, widow), care)
        if not old_first:
            first = False
            if place.role is spouses[1]:
                first = past.care.setdefault((*key, "divorced"), care)
        months = past.had.setdefault((*key, widow), [])
        if care and not widow and not old_count:
            return p.Start(0, first)
        months.append(now)
        return p.Start(p.reduction_months(person, widow, months, case.law), first)

    return start_of


def priced(version, book, law):
    """The rows, or the message of a refused book."""
    families = version.families
    families._PEOPLE, families._MARRIAGES, families._PAY = book
    try:
        lives = families.invented_lives()
    except ValueError as error:
        return None, f"no book: {error}"
    laws = getattr(families, law)(), families.increases()
    try:
        return (lives, *laws), version.price.price(lives, *laws, START, LAST)
    except ValueError as error:
        return (lives, *laws), str(error)


def rows_of(result):
    """(month, worker, person, role) to dollars; a refused person has no role."""
    paid = result.paid[["month", "worker_id", "person_id", "role", "dollars"]]
    found = {}
    for now, worker, person, role, dollars in paid.itertuples(index=False):
        refused = role == "refused"
        found[now, person, 0 if refused else worker] = "refused" if refused else (role, int(dollars))
    return found


def differences(one, other):
    """What each person's month was and is."""
    old, new = rows_of(one), rows_of(other)
    found = Counter()
    for key in sorted(old.keys() | new.keys()):
        was, now = old.get(key), new.get(key)
        if was != now:
            kinds = ["none" if x is None else "refused" if x == "refused" else "paid" for x in (was, now)]
            found[" to ".join(kinds)] += 1
    return found


def after_a_refused_december(result):
    """Months that are paid though what is protected isn't known.

    By the answers of the payment rules alone: the family maximum cut a record's
    benefits in November, December is refused, and somebody whom the maximum
    can cut is still or again on the record.
    """
    cut, doubt, paid, refused = {}, set(), [], 0
    reasons = {(r.month, r.group): r.reason for r in result.outcomes.itertuples()}
    for (now, group), (outcome, people) in sorted(result.given.items()):
        if outcome.unsupported is not None:
            if now % 12 == 11:
                doubt |= {w for w in people if cut.get(w) == now - 1}
            continue
        for key, record in outcome.benefits.records.items():
            if record.family_maximum_binding:
                cut[int(key)] = now
            under = [b for b in record.beneficiaries if b.subject_to_family_maximum]
            if int(key) in doubt and under:
                refused += 1
                if not reasons[now, group]:
                    paid.append((text(now), group))
    program = sum(
        reason == "savings_clause_history_unknown" and result.given[key][0].unsupported is None
        for key, reason in reasons.items()
    )
    return paid, refused, program


def small_child_month(new, given):
    """Whether some base year without pay has the month that is asked for."""
    lives, law, _ = given
    case = new.price.people_of(lives, law)
    for p in case.values():
        if p.disable is None:
            continue
        for now in range(p.born, 12 * (p.disable // 12)):
            if p.pay.get(now // 12):
                continue
            for child in case.values():
                alive = child.born <= now and (child.death is None or now <= child.death)
                if not alive or now - child.born >= 36:
                    continue
                for parent in child.parents:
                    if parent == p.id:
                        return True
                    for link in p.marriages:
                        if link.spouse == parent and link.start <= now and (link.end is None or now <= link.end):
                            return True
    return False


# The second way to count ------------------------------------------------------


def counted_again(new, tests, given, tally):
    """Each reduction of this book by the count that the tests use."""
    p, law = new.price, given[1]
    case = p.case_of(*given, START, LAST)
    counts, wrong, left = {}, [], set()
    first = min([START, *(x.born + 720 for x in case.people.values())])
    months = {now: (places, open_) for now, places, open_ in p.follow(case, LAST)}
    pairs = {pair for places, _ in months.values() for pair in places}
    for worker, person in pairs:
        if worker == person:
            continue
        who = case.people[person]
        for widow in (False, True):
            full = 720 + p.widow_period(who) if widow else law.fra_months(who.born // 12)
            count, seen, divorced = tests.Count(), set(), False
            for now in range(first, LAST + 1):
                places, open_ = months.get(now, ({}, ()))
                if person in open_:
                    # A refused choice among former spouses: no amount of it
                    # is paid, now or in the months that build on it.
                    left.add(person)
                    break
                place = places.get((worker, person))
                state = tests.NOTHING
                role = place and place.role
                if role in p.WIDOWS:
                    state = tests.REDUCED if widow else tests.NOTHING
                elif role in (p.Role.SPOUSE, p.Role.DIVORCED_SPOUSE, p.Role.SPOUSE_CHILD_IN_CARE) and not widow:
                    state = tests.REDUCED if place.child is None else tests.CARE
                this = role is p.Role.DIVORCED_SPOUSE
                count = count.then(state, now - who.born, full, widow, this)
                if state != tests.NOTHING:
                    seen.add("divorced" if this else state)
                    if place.child is not None and this:
                        seen.add("care after a divorce")
                if state == tests.REDUCED:
                    right = count.months(now - who.born, full)
                    asked = bool(count.care) if this else False
                    tally["months counted twice"] += 1
                    if place.start != (right, asked):
                        wrong.append((text(now), worker, person, tuple(place.start), right, asked))
            if seen:
                tally["benefits counted twice"] += 1
                tally["  of these with " + ", ".join(sorted(seen))] += 1
    tally["people whose choice of a record is refused"] += len(left)
    return wrong


def one_book(number):
    r, tally, odd = random.Random(f"{SEED}-{number}"), Counter(), []
    old, new, tests = VERSIONS
    book = a_book(r)
    law = ("todays_law", "changed_law")[number % 2]
    try:
        given, was = priced(old, book, law)
        given, now = priced(new, book, law)
        if given is None:
            assert was == now
            return number, Counter({"books that can't be": 1}), []
        tally["books"] += 1
        refused = [isinstance(x, str) for x in (was, now)]
        if any(refused):
            messages = ["paid" if not no else "215(b)(2)(A)" if "215(b)" in x else x for no, x in zip(refused, (was, now))]
            tally[f"book {messages[0]}, now {messages[1]}"] += 1
            if was != now and "215(b)" not in f"{was if refused[0] else ''}{now if refused[1] else ''}":
                odd.append(("unexplained message", was, now))
            if "215(b)(2)(A)" in messages:
                month_there = small_child_month(new, given)
                if refused[1] != month_there:
                    odd.append(("point 5 is wrong", month_there, str(was)[:120], str(now)[:120]))
                if refused[0] != refused[1]:
                    tally["DIFFERENT by point 5"] += 1
                elif was != now:
                    tally["DIFFERENT by point 5, in the year that is named"] += 1
        if not refused[1]:
            new.checks.accounts(now, *given, START, LAST)
            reasons = now.outcomes["reason"].value_counts()
            for reason, months in reasons.items():
                tally[f"group months: {reason or 'paid'}"] += int(months)
            paid, open_records, program = after_a_refused_december(now)
            if paid or (program > 0) != (open_records > 0):
                odd.append(("after a refused December", paid[:3], open_records, program))
            tally["group months that the program refuses after a refused December"] += program
            if number % 4 == 1:
                first = START + 7 * (number % 17)
                later = new.price.price(*given, first, LAST)
                for name in ("paid", "outcomes", "records"):
                    table = getattr(now, name)
                    table = table[table["month"] >= first].reset_index(drop=True)
                    if not table.equals(getattr(later, name)):
                        odd.append(("a later first month differs", name, text(first)))
                tally["priced again from a later first month"] += 1
            wrong = counted_again(new, tests, given, tally)
            if wrong:
                odd.append(("counted differently", len(wrong), wrong[:3]))
        if not any(refused):
            found = differences(was, now)
            if not found:
                tally["same rows in both"] += 1
            else:
                real, why = (new.price.start_of, new.price.protection_unknown), None
                variants = [
                    ("December", (False, False), True), ("point 1", (True, False), False), ("point 2", (False, True), False),
                    ("points 1 and 2", (True, True), False), ("point 1 and December", (True, False), True),
                    ("point 2 and December", (False, True), True), ("points 1 and 2 and December", (True, True), True),
                ]
                for name, undo, forgets in variants:
                    if any(undo):
                        new.price.start_of = undone(new, *undo)
                    if forgets:
                        new.price.protection_unknown = lambda *_: False
                    try:
                        if not differences(was, priced(new, book, law)[1]):
                            why = name
                            break
                    finally:
                        new.price.start_of, new.price.protection_unknown = real
                tally[f"DIFFERENT by {why}"] += 1
                for kind, rows in found.items():
                    tally[f"  rows by {why}, {kind}"] += rows
                if why is None:
                    odd.append(("unexplained", dict(found)))
        if not refused[1] and number % 3 == 0:
            other = ("changed_law", "todays_law")[number % 2]
            both = [now, priced(new, book, other)[1]]
            if not isinstance(both[1], str):
                pair = both if law == "todays_law" else both[::-1]
                try:
                    rows = new.checks.older_groups_match(given[0], *pair)
                    tally["two laws: " + ("older rows are the same" if rows else "nobody older alone")] += 1
                except AssertionError as error:
                    tally[f"two laws: {error}"] += 1
                    odd.append(("two laws", str(error)))
    except Exception:
        odd.append(("crash", traceback.format_exc()[-900:]))
    if odd:
        odd.append((law, *book))
    return number, tally, odd


VERSIONS = []


def ready():
    old, new = one_version(OLD), one_version(NEW)
    # The tests import the program again, from the folder beside them.
    sys.path.insert(0, TESTS)
    tests = importlib.import_module("test_joined_run_invented")
    VERSIONS[:] = [old, new, tests]


if __name__ == "__main__":
    clock, total, shown = time.time(), Counter(), 0
    if PROCESSES == 1:
        ready()
        results = map(one_book, range(BOOKS))
        pool = None
    else:
        pool = Pool(PROCESSES, initializer=ready)
        results = pool.imap(one_book, range(BOOKS))
    for number, tally, odd in results:
        total += tally
        if odd:
            total["ODD books"] += 1
            if shown < 5:
                print("ODD", number, *odd, sep="\n   ", flush=True)
            shown += 1
        if time.time() - clock > SECONDS:
            print("stopped for the time after book", number)
            break
    if pool:
        pool.terminate()
    for name, count in sorted(total.items()):
        print(f"{count:7} {name}")
    print(f"{time.time() - clock:.0f} seconds")
