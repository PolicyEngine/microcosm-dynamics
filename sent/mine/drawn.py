"""Small drawn books: not_covered never fails, price stops exactly for its reason 1, and
the month of each row is the first one that is named when each month is asked for alone."""
import random
import sys
import time
sys.path.insert(0, "scripts")
from joined_run_invented import cover, families, price as pricing
from joined_run_invented.book import month

def draw(rng):
    n = rng.randint(2, 6)
    people, links, pay = {}, [], {}
    for p in range(1, n + 1):
        born = rng.choice([rng.randint(1957, 1966), rng.randint(1959, 1966), rng.randint(1957, 2004), rng.randint(2003, 2026)]), rng.randint(1, 12)
        parents = None
        older = [q for q in people if people[q][0][0] + 16 <= born[0]]
        if born[0] > 1985 and older and rng.random() < 0.8:
            one = rng.choice(older)
            mates = [b for a, b, *_ in links if a == one] + [a for a, b, *_ in links if b == one]
            parents = one, rng.choice([None, *mates])
        death = (rng.randint(max(2015, born[0] + 1), 2032), rng.randint(1, 12)) if rng.random() < 0.3 else None
        award = (rng.randint(max(2015, born[0] + 18), 2029), rng.randint(1, 12)) if born[0] < 2009 and rng.random() < 0.35 else None
        claim = rng.randint(744, 840) if born[0] < 1985 and rng.random() < 0.8 else None
        people[p] = born, rng.choice(["male", "female"]), parents, death, award, claim
        if born[0] < 2008 and rng.random() < 0.8:
            pay[p] = born[0] + 22, rng.randint(2010, 2030), rng.choice([0.1, 0.3, 1.0, 1.5]), 0.0
        others = [q for q in people if people[q][0][0] < 2006 and abs(people[q][0][0] - born[0]) < 25 and not any(q in k[:2] for k in links)]
        if born[0] < 2006 and others and rng.random() < 0.8:
            other, year = rng.choice(others), max(born[0], people[others[0]][0][0]) + 20
            low = max(year, 1975)
            start = rng.choice([rng.randint(low, max(low, 2000)), rng.randint(max(low, 2023), 2030)]), rng.randint(1, 12)
            end, ended = None, ""
            dead = [people[q][3] for q in (p, other) if people[q][3]]
            if rng.random() < 0.4:
                end, ended = (start[0] + rng.choice([1, 9, 10, 11, 15, 25]), rng.randint(1, 12)), "divorce"
            if dead and (end is None or end >= min(dead)):
                end, ended = min(dead), "death"
            links.append((other, p, start, end, ended))
    return people, links, pay

rng, tried, books, stops, rows, start = random.Random(20261225), 0, 0, 0, {}, time.time()
laws, rises = [families.todays_law(), families.changed_law()], families.increases()
while books < 400 and time.time() - start < 300:
    tried += 1
    people, links, pay = draw(rng)
    families._PEOPLE, families._MARRIAGES = people, links
    families._PAY = dict.fromkeys(people, (1951, 1950, 0.0, 0.0)) | pay
    try:
        lives = families.invented_lives()
    except ValueError:
        continue
    first = month(rng.randint(2025, 2030), rng.randint(1, 12))
    last = first + rng.randint(0, 9)
    given = lives, laws, rises
    found = {r[1:2] + r[:1]: r[2:] for r in cover.not_covered(*given, first, last).itertuples(index=False, name=None)}
    alone = {}
    for now in range(first, last + 1):
        for r in cover.not_covered(*given, now, now).itertuples(index=False, name=None):
            alone.setdefault(r[1:2] + r[:1], r[2:])
    assert found == alone, (people, links, pay, first, last, found, alone)
    for law in laws:
        named = any(reason == 1 for reason, _ in {(r.reason, r.family) for r in cover.not_covered(lives, [law], rises, first, last).itertuples()})
        try:
            pricing.price(lives, law, rises, first, last)
            stopped = False
        except ValueError as error:
            assert "section 215(b)(2)(A)" in str(error), (error, people, links, pay)
            stopped = True
        assert named == stopped, (people, links, pay, first, last)
        stops += stopped
    books += 1
    for reason, _ in found:
        rows[reason] = rows.get(reason, 0) + 1
print(f"{books} books of {tried} drawn, {stops} stops of price, rows by reason {dict(sorted(rows.items()))}, {time.time() - start:.0f} s")
