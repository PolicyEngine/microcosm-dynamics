"""Random small books. Usage: fuzz.py SCRIPTS SEED BOOKS

Every accepted book has to give rows that pass the accounts, and the same rows
from a later first month. Prints how the books ended and each odd one.
"""
import random
import sys
from collections import Counter

sys.path.insert(0, sys.argv[1])
from joined_run_invented import checks, families
from joined_run_invented import price as pricing
from joined_run_invented.book import month

LAWS = families.todays_law, families.changed_law
START, YEARS = month(2025, 1), 5


def when(value):
    return value // 12, value % 12 + 1


def a_book(r):
    people, links, pay = {}, [], {}
    adults = r.randint(2, 4)
    for n in range(1, adults + 1):
        born = month(r.randint(1950, 1985), r.randint(1, 12))
        death = r.choice([None, None, month(r.randint(2015, 2029), r.randint(1, 12))])
        award = born + r.randint(300, 743) if r.random() < 0.3 else None
        if award and (award >= month(2029, 1) or (death and award >= death)):
            award = None
        plan = r.choice([None, 744, 744, 768, 804, 820, 840])
        people[n] = [born, r.choice(["male", "female"]), None, death, award, plan]
        first = born // 12 + 22
        pay[n] = (first, first + r.randint(5, 40), r.choice([0.1, 0.4, 0.9, 1.6]), 0.0)
    her, now = adults, 0
    for man in range(1, adults):
        start = max(now, people[her][0] + 216, people[man][0] + 216) + r.randint(1, 150)
        lasts = r.choice([60, 119, 120, 130, 200, 400])
        ends = [d for d in (people[her][3], people[man][3]) if d]
        if start >= min([month(2028, 1), *ends]):
            continue
        end, why = start + lasts, "divorce"
        if ends and end >= min(ends):
            end, why = min(ends), "death"
        if end >= month(2029, 6):
            end, why = None, ""
        links.append((man, her, when(start), end and when(end), why))
        if r.random() < 0.6:
            top = min([month(2029, 1), end or month(2029, 1), *ends])
            if start < top:
                n = len(people) + 1
                people[n] = [r.randrange(start, top), "male", (her, man), None, None, None]
                pay[n] = (1951, 1950, 0.0, 0.0)
        if end is None or (people[her][3] and end >= people[her][3]):
            break
        now = end
    table = {}
    for n, (born, sex, parents, death, award, plan) in people.items():
        table[n] = when(born), sex, parents, death and when(death), award and when(award), plan
    return table, links, pay


def shape(message):
    return "".join(c for c in message if not c.isdigit())[:110]


r, ends, odd = random.Random(int(sys.argv[2])), Counter(), []
for number in range(int(sys.argv[3])):
    families._PEOPLE, families._MARRIAGES, families._PAY = a_book(r)
    try:
        lives = families.invented_lives()
    except ValueError as error:
        ends["no book: " + shape(str(error))] += 1
        continue
    law = LAWS[number % 2]()
    first = START + r.randrange(12 * YEARS)
    last = first + r.randint(0, 14)
    given = lives, law, families.increases()
    try:
        whole = pricing.price(*given, START, last)
        checks.accounts(whole, *given, START, last)
        later = pricing.price(*given, first, last)
        for name in ("paid", "outcomes", "records"):
            table = getattr(whole, name)
            table = table[table["month"] >= first].reset_index(drop=True)
            assert table.equals(getattr(later, name)), "a later start differs"
        ends["priced"] += 1
        for reason, months in whole.outcomes["reason"].value_counts().items():
            ends[f"  months: {reason or 'paid'}"] += months
    except Exception as error:
        kind = type(error).__name__
        ends[f"{kind}: {shape(str(error))}"] += 1
        if kind != "ValueError":
            odd.append((number, kind, str(error)[:200], families._PEOPLE, families._MARRIAGES))
for name, count in sorted(ends.items()):
    print(count, name)
for one in odd[:6]:
    print(one)
