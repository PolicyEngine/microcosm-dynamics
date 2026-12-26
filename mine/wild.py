"""wild786.py FIRST LAST [mix|one|early]: histories in which the book refuses parts of lives, until 7.5 s are over."""
import time, os
BUDGET = float(os.environ.get("BUDGET", "7.6"))
W0 = time.time()
import random, sys, collections
import pandas as pd
from populace_dynamics.joined.run_calendar import JoinedRunError
from tests.joined import test_lives_book as T

UN = {"spouse_person_id": None}
DENSE = "dense" in sys.argv


class Wild(T.Town):
    """A town that remembers who left, and whose spouse that is."""

    def __init__(self, seed):
        super().__init__(pd.DataFrame({"person_id": [0], "year": [2024]}))
        self.draw = random.Random(seed)
        self.people, *self.parts = T.drawn_start(self.draw, 0)
        for p, cells in self.people.items():
            if not cells["di_entitled"] and self.draw.random() < 0.15:
                cells |= {"di_recovery_year": 2015}
            if self.draw.random() < 0.3:
                cells |= {"claim_plan": "drawn", "claim_at_fra": False, "claim_age_months": 800}
        self.away, self.theirs = {}, {}
        self.unused = list(range(999, 100, -1))

    def year_of_events(self):
        d, people, happen = self.draw, self.people, self.happen
        used, left_now, born_now, back_now = set(), set(), set(), set()
        for _ in range(d.randint(8, 24) if DENSE else d.randint(0, 12)):
            kind = d.choice(["wedding"] * 6 + ["divorce"] * 4 + ["departure"] * 2 + ["return"] * 3 + ["partner_death", "death", "award", "recovery"] if DENSE else ["arrival", "baby", "birth", "wedding", "wedding", "wedding", "divorce", "divorce", "partner_death",
                             "award", "award", "recovery", "recovery", "death", "departure", "return", "plan"])
            ids = [p for p in people]
            if not ids:
                kind = "arrival"
            who = d.choice(ids) if ids else None
            mine = people.get(who)
            if kind == "arrival" and len(people) < 14:
                extra = d.choice([{}, {}, {"marital_status": "married", "no_link_reason": "separated"}, {"marital_status": "divorced"}])
                happen("arrival", self.unused.pop(), birth_year=d.randint(1950, 2004), **extra)
            elif kind == "baby":
                happen("arrival", self.unused.pop(), birth_year=self.year + 1, birth_month=d.randint(1, 12))
            elif kind == "birth" and mine["sex"] == "female" and mine["birth_year"] < 2015:
                born_now.add(self.unused[-1]); happen("birth", self.unused.pop(), who)
            elif kind == "wedding":
                free = [p for p in ids if people[p]["marital_status"] != "married" and people[p]["birth_year"] < 2015]
                if len(free) > 1:
                    happen("wedding", *d.sample(free, 2))
            elif kind == "divorce" and mine["marital_status"] == "married":
                other = mine["spouse_person_id"] if mine["spouse_person_id"] is not None else self.theirs.get(who)
                if other in left_now:
                    continue
                happen("divorce", who, None if other in self.away and d.random() < 0.5 else other)
                if other in self.away:
                    self.away[other] |= UN | {"marital_status": "divorced", "no_link_reason": None}
                self.theirs.pop(who, None); self.theirs.pop(other, None)
            elif kind == "partner_death" and mine["marital_status"] == "married" and mine["spouse_person_id"] is None and (kind, who) not in used:
                used.add((kind, who)); happen(kind, who)
                other = self.theirs.pop(who, None)
                self.away.pop(other, None); self.theirs.pop(other, None)
            elif kind == "award" and not mine["di_entitled"] and (kind, who) not in used:
                used.add((kind, who)); happen(kind, who)
            elif kind == "recovery" and mine["di_entitled"] and (kind, who) not in used:
                used.add((kind, who)); happen(kind, who)
            elif kind in ("death", "departure") and d.random() < 0.6 and not (kind == "death" and who in back_now and mine["spouse_person_id"] is not None):
                other = mine["spouse_person_id"]
                happen(kind, who)
                gone_other = self.theirs.pop(who, None)
                if kind == "departure":
                    left_now.add(who)
                    if who not in born_now:
                        self.away[who] = mine | UN
                    if other is not None:
                        self.theirs[other], self.theirs[who] = who, other
                        if who in self.away:
                            self.away[who] |= {"marital_status": "married"}
                    elif gone_other is not None:
                        self.theirs[who] = gone_other
                elif gone_other in self.away:
                    self.away[gone_other] |= {"marital_status": "widowed", "no_link_reason": None, "widowhood_year": self.year + 1}
                    self.theirs.pop(gone_other, None)
            elif kind == "return":
                back = [p for p in self.away if p not in left_now and p not in self.came]
                if back:
                    who = d.choice(back); cells = self.away.pop(who) | {"entry_kind": "immigrant_cohort"}; other = self.theirs.get(who)
                    if other in people:
                        self.theirs.pop(who); self.theirs.pop(other)
                        cells |= {"spouse_person_id": other, "no_link_reason": None}
                        people[other] |= {"spouse_person_id": who, "no_link_reason": None}
                    elif other is not None:
                        cells |= {"no_link_reason": "abroad"}
                    people[who] = cells; self.came.add(who); back_now.add(who)
                    self.events.append((self.year + 1, None, "arrival", who, None, None))
            elif kind == "plan" and mine["claim_plan"] is not None:
                people[who] = mine | {"claim_age_months": d.randint(744, 840)}
        alone = [p for p, c in people.items() if c["marital_status"] == "married" and c["spouse_person_id"] is None and p not in self.theirs]
        if len(alone) > 1 and d.random() < 0.5:
            one, two = alone[:2]
            for a, b in ((one, two), (two, one)):
                people[a] |= {"spouse_person_id": b, "no_link_reason": None}


def history(seed, mix=None, last=2029, one=False):
    town = Wild(seed); book = T.EventBook()
    first = town.frame(town.people.values())
    book.start(first, groups=T.STAGE_1, seed=seed, **T.as_tables(town.parts, mix))
    rosters = [first]; what = []
    for year in range(2025, last + 1):
        town.year_of_events(); what = list(town.events)
        try:
            if one:
                months = [book.add(k, year, p, o) for _, _, k, p, o, _ in what]
                born = {p: m for m, (_, _, k, p, _, _) in zip(months, what) if k == "birth"}
                for c in (*town.people.values(), *town.newcomers):
                    if c["person_id"] in born:
                        c["birth_month"] = born[c["person_id"]] % 12 + 1
                town.year += 1
                roster = town.frame(town.people.values()); gone = town.frame(town.newcomers) if town.newcomers else None
                town.events, town.came, town.newcomers = [], set(), []
                book.close_year(roster, gone)
            else:
                roster, _ = town.close(book, mix)
            rosters.append(roster)
        except JoinedRunError as error:
            raise RuntimeError(f"seed {seed} {year}: {error} | " + ", ".join(f"{k} {p}{'' if o is None else '-' + str(o)}" for _, _, k, p, o, _ in what)) from None
    return book, rosters


first, last = int(sys.argv[1]), int(sys.argv[2]); how = sys.argv[3].split()[0] if len(sys.argv) > 3 else "mix"
seen, bad, done = collections.Counter(), 0, 0
W1 = time.time()
for seed in range(first, last):
    if time.time() - W0 > BUDGET:
        break
    try:
        book, rosters = history(seed, random.Random(seed), one=how == "one")
        found = book.book()
        back = {p: y for p, r, y in T.whom(found) if r == T.BACK}
        wanted = sum(back.get(p, 9999) > int(r["year"].iloc[0]) for r in rosters if len(r) for p in r["person_id"])
        got = T.gives_back(found, {2024 + i: r for i, r in enumerate(rosters)})
        assert got == wanted, f"seed {seed}: {got} compared, not {wanted}"
        if how == "mix":
            again, _ = history(seed, random.Random(seed + 7))
            assert again.book().digest() == found.digest(), f"seed {seed}: the order of rows matters"
        if how == "early":
            stop = 2025 + seed % 4
            early, _ = history(seed, random.Random(seed), last=stop)
            assert early.book().digest() == book.book(stop).digest(), f"seed {seed}: the book of {stop} knows later things"
        seen.update(found.refusals())
    except (AssertionError, RuntimeError) as error:
        bad += 1; print("BAD", str(error)[:600])
    except Exception as error:
        import traceback
        bad += 1; print("BARE", seed, type(error).__name__, str(error)[:200], [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(error.__traceback__)][-3:])
    done = seed + 1
print(f"import {W1-W0:.1f} s, next seed {done}, bad {bad}, {dict(+seen)}")
