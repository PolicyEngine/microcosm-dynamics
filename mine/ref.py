"""A second way to the same homes, families and changes, on random people."""
import hashlib
import random
import sys
import time
from collections import Counter

import numpy as np
import pandas as pd

from populace_dynamics.joined.living_homes import (
    LivingHomes, census_families, changed_since)
from populace_dynamics.joined.run_calendar import JoinedRunError
from tests.joined.test_living_homes import called, frame_of, home_of, rules
from tests.joined.test_lives_book import told
from tests.joined.test_yearly_table import rows

N = 10**10


class No(Exception):
    pass


def lot(seed, kind, person, year, draw):
    seed = f"{seed}.{draw}" if draw else seed
    text = f"joined_run|{seed}|{kind}|{year}|{person}"
    return int(hashlib.sha256(text.encode()).hexdigest()[:16], 16)


def step(people, divorces, chance, ages, seed, year, draw):
    old = {i: p["household_id"] for i, p in people.items()}
    par = {i: [q for q in (p["parent_person_id"], p["second_parent_person_id"])
               if q is not None and q in people] for i, p in people.items()}
    known = {i: {p["parent_person_id"], p["second_parent_person_id"]} - {None}
             for i, p in people.items()}
    age = {i: year - p["birth_year"] for i, p in people.items()}
    married = {i for i, p in people.items() if p["marital_status"] == "married"}
    link = {i: p["spouse_person_id"] for i, p in people.items()}
    home = lambda i: any(old[q] == old[i] for q in par[i])
    minor = {i for i in people if age[i] < 18 and i not in married}
    trail = {i: [(old[i], None)] for i in people}

    def go(i, to, why):
        if trail[i][-1][0] != to:
            trail[i].append((to, why))

    busy = set()
    for i in sorted(people):
        j = link[i]
        if j is None or j < i or old[i] == old[j]:
            continue
        busy |= {i, j}
        match home(i), home(j):
            case True, True:
                go(i, year * N + i, "wedding"), go(j, year * N + i, "wedding")
            case True, False:
                go(i, old[j], "wedding")
            case _:
                go(j, old[i], "wedding")
    unclear = 0
    for i, j in {tuple(sorted(d)) for d in divorces}:
        if old[i] != old[j] or link[i] == j:
            continue
        busy |= {i, j}
        who = i if home(j) and not home(i) else j
        if link[who] is None:
            go(who, year * N + who, "divorce")
        elif trail[who][-1][0] == old[who]:
            unclear += 1
    if unclear:
        raise No("DIVORCED_AND_MARRIED_AGAIN")
    for i in people:
        if age[i] >= 18 and i not in married and home(i) and i not in busy:
            if lot(seed, "leaving home chance", i, year, draw) < (
                    chance(age[i], people[i]["sex"]) * 2**64):
                go(i, year * N + i, "left_the_parents")
    done = set()

    def along(i):
        if i in done or i not in minor:
            return
        done.add(i)
        for q in par[i]:
            if old[q] == old[i]:
                along(q)
                go(i, trail[q][-1][0], "with_a_parent")
                return

    for i in people:
        along(i)
    now = {i: t[-1][0] for i, t in trail.items()}
    good = {now[i] for i in people if i not in minor}
    alone = {i for i in people if now[i] not in good}
    couples = sorted({now[i] for i in people if link[i] is not None
                      and ages[0] <= age[i] <= ages[1]
                      and ages[0] <= age[link[i]] <= ages[1]})
    lost, where = 0, {}

    def final(i):
        if i not in alone:
            return now[i]
        if i not in where:
            sib = [k for k in people if age[k] >= 18 and known[k] & known[i]]
            if par[i]:
                where[i] = final(par[i][0])
            elif sib:
                where[i] = now[min(sib, key=lambda k: (-age[k], k))]
            elif couples:
                low = min(k for k in alone if now[k] == now[i])
                where[i] = couples[
                    lot(seed, "foster home", low, year, draw) % len(couples)]
            else:
                raise No("NO_HOME_FOR_A_CHILD")
        return where[i]

    for i in alone:
        go(i, final(i), "child_alone")
    end = {i: t[-1] for i, t in trail.items()}
    return ({i: e[0] for i, e in end.items()},
            [(i, old[i], *end[i]) for i in sorted(end) if end[i][0] != old[i]])


def families(people, year):
    out = {}
    ids = list(people)
    home = {i: people[i]["household_id"] for i in ids}
    known = {i: {people[i]["parent_person_id"],
                 people[i]["second_parent_person_id"]} - {None} for i in ids}
    for h in set(home.values()):
        here = [i for i in ids if home[i] == h]
        left, groups = set(here), []
        while left:
            group, new = set(), {left.pop()}
            while new:
                group |= new
                new = {j for j in here if j not in group and any(
                    people[i]["spouse_person_id"] == j or j in known[i]
                    or i in known[j] or known[i] & known[j] for i in group)}
            left -= group
            groups.append(group)
        head = min(here, key=lambda i: (people[i]["birth_year"], i))
        own = next(g for g in groups if head in g)
        for g in list(groups):
            if g is not own and all(
                    year - people[i]["birth_year"] < 18 for i in g):
                own |= g
                groups.remove(g)
        for g in groups:
            for i in g:
                out[i] = (year, h, min(g), i == head)
    return out


def drawn(r, year):
    n, homes = r.randint(1, 13), r.randint(1, 6)
    ids = r.sample(range(1, 60), n)
    people = {}
    for i in ids:
        style = r.random()
        born = year - (r.randint(0, 19) if style < 0.55 else r.randint(16, 70))
        status = r.choice(["never_married", "divorced", "widowed"])
        if year - born > 15 and r.random() < 0.1:
            status = "married"  # The spouse has no row.
        people[i] = dict(person_id=i, birth_year=born, sex=r.choice(["female",
            "male"]), marital_status=status, spouse_person_id=None,
            household_id=r.randint(1, homes))
    free = [i for i in ids if year - people[i]["birth_year"] > 15]
    r.shuffle(free)
    for i, j in zip(free[::2], free[1::2]):
        if r.random() < 0.5:
            for a, b in ((i, j), (j, i)):
                people[a] |= dict(marital_status="married", spouse_person_id=b)
            if r.random() < 0.5:
                people[i]["household_id"] = people[j]["household_id"]
    for i in ids:
        for name in ("parent_person_id", "second_parent_person_id"):
            older = [j for j in ids
                     if people[j]["birth_year"] < people[i]["birth_year"]]
            u = r.random()
            q = (None if u < 0.3 else r.choice([900, 901, 902]) if u < 0.45
                 or not older else r.choice(older))
            people[i][name] = q
            if q in people and r.random() < 0.5:
                people[i]["household_id"] = people[q]["household_id"]
    pairs = []
    for _ in range(r.choice([0, 1, 1, 2])):
        if len(free) > 1:
            two = r.sample(free, 2)
            pairs.append(two)
            if r.random() < 0.6 and all(
                    people[i]["spouse_person_id"] is None for i in two):
                people[two[0]]["household_id"] = people[two[1]]["household_id"]
    return people, pairs


def main():
    count, bad = Counter(), 0
    until = time.time() + 240
    for seed in range(10**6):
        if time.time() > until or bad > 5:
            break
        r = random.Random(seed)
        year, draw = r.randint(2025, 2099), r.choice([0, 0, 3])
        people, pairs = drawn(r, year)
        ages = r.choice([(30, 59), (18, 70), (40, 45)])
        level = r.choice([0.0, 0.5, 1.0])
        chance = lambda a, s: level if s == "male" or a > 25 else level / 2
        try:
            want = step(people, pairs, chance, ages, seed, year, draw)
        except No as no:
            want = str(no)
        frame = frame_of(people.values(), year)
        kept = frame.copy()
        ev = rows("events", *((year, None, "divorce", *p, "drawn")
                              for p in pairs)).drop_duplicates()
        ev = ev.sample(frac=1, random_state=seed % 1000)
        lead = lambda t, y: np.array(
            [chance(a, s) for a, s in zip(t["age"], t["sex"])], dtype=float)
        log = {}
        do = LivingHomes(rules(lead, ages), seed, log)
        try:
            out = called(do, frame, ev, draw=draw)
            got = (home_of(out), told(log[year], *log[year]))
            again = called(do, frame, ev, draw=draw)
            if not again.equals(out):
                print("SECOND CALL DIFFERS", seed)
                bad += 1
        except JoinedRunError as error:
            got = error.code
        if got != want:
            bad += 1
            print("DIFFERS", seed, want, got, pairs)
        if not frame.equals(kept):
            bad += 1
            print("CHANGED ITS INPUT", seed)
        count[got if isinstance(got, str) else "homes"] += 1
        if not isinstance(got, str):
            count.update(w for *_, w in got[1])
        table = census_families(frame)
        fam = {c[0]: c[1:] for c in told(table, *table)}
        if fam != families(people, year):
            bad += 1
            print("FAMILIES", seed)
    print("step and families:", dict(count), "bad", bad)
    history()


def history():
    bad, seen, until = 0, Counter(), time.time() + 150
    for seed in range(10**6):
        if time.time() > until or bad > 5:
            break
        r = random.Random(seed)
        now = {i: r.randint(1, 4) for i in range(1, r.randint(2, 7))}
        years, evs, fresh, gone = [now], [], 20, set()
        for y in range(2026, 2031):
            now, ev = dict(now), []
            for i in list(now):
                u = r.random()
                if u < 0.08:
                    ev.append((r.choice(["death", "departure"]), i, None))
                    del now[i]
                    gone.add(i)
                elif u < 0.2:
                    now[i] = r.randint(1, 8)
            for _ in range(r.choice([0, 0, 1, 2])):
                kind = r.choice(["birth", "arrival"])
                fresh += 1
                who = fresh
                if kind == "arrival" and gone and r.random() < 0.4:
                    who = gone.pop()
                    if any(e[1] == who for e in ev):
                        continue
                ev.append((kind, who, None))
                now[who] = r.randint(1, 8)
            if len(now) > 1 and r.random() < 0.4:
                ev.append((r.choice(["wedding", "divorce"]),
                           *r.sample(sorted(now), 2)))
            years.append(now)
            evs.append(ev)
        want, known = {}, set()
        for k, homes in enumerate(years):
            y, new = 2025 + k, set()
            for h in set(homes.values()):
                want.setdefault(h, None)
                here = {i for i in homes if homes[i] == h}
                if k and want[h] is None:
                    ev = evs[k - 1]
                    was = {i for i in years[k - 1] if years[k - 1][i] == h}
                    born = {e[1] for e in ev if e[0] == "birth"}
                    came = born | {e[1] for e in ev if e[0] == "arrival"}
                    hit = (was - here or here - was - born or h not in known
                           or any(e[0] in ("wedding", "divorce")
                                  and {e[1], e[2]} <= here for e in ev))
                    if hit and not (h not in known and here <= came):
                        want[h] = y
            known |= set(homes.values())
        table = pd.DataFrame(
            [(i, 2025 + k, h) for k, homes in enumerate(years)
             for i, h in homes.items()],
            columns=["person_id", "year", "household_id"]).astype("int64")
        events = rows("events", *((2026 + k, None, *e, "drawn")
                                  for k, ev in enumerate(evs) for e in ev))
        if len(table) == 0:
            continue
        # A first December without people has no year of its own here.
        if table["year"].min() != 2025:
            continue
        got = dict(told(changed_since(table.sample(frac=1, random_state=1),
                                      events), "household_id",
                        "changed_since"))
        seen["with a change"] += sum(v is not None for v in got.values())
        seen["without"] += sum(v is None for v in got.values())
        if got != want:
            bad += 1
            print("CHANGES", seed, want, got)
    print("changes:", dict(seen), "bad", bad)


if __name__ == "__main__":
    main()
