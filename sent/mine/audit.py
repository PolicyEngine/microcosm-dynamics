"""The book against what the loop itself says it did, and against itself."""
import collections, gzip, os, pickle, sys
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("CB_OUT", os.path.join(here, "../../out/scripts")))
import mine
from mine import number, rows_of
txt = lambda m: None if m is None else f"{m // 12}-{m % 12 + 1:02d}"


def audit(k, script, say):
    book, opened = mine.as_plain(k["book"]), mine.as_plain(k["open_book"])
    people, wed, pay, home = (book[n] for n in ("people", "marriages", "careers", "homes"))
    hand = {int(p) for p in script.people["person_id"]}
    years = [int(s["year"].iloc[0]) for s in k["slices"]]
    roster = {y: {int(r["person_id"]): r for r in rows_of(s)} for y, s in zip(years, k["slices"])}
    note = collections.Counter()

    # 1. Facts that must not change from one December to the next.
    was = {}
    for y in years:
        for p, r in roster[y].items():
            for cell in ("sex", "weight", "birth_year", "parent_person_id", "second_parent_person_id", "di_award_year", "claim_age", "claim_year"):
                v = r[cell]
                v = None if mine.blank(v) else v
                old = was.get((p, cell))
                if old is not None and old != v or (cell not in ("di_award_year", "claim_age", "claim_year") and (p, cell) in was and old != v):
                    say(f"{y}: {p}'s {cell} goes from {old} to {v}")
                was[p, cell] = v
            b = people.get(p)
            if b is None:
                say(f"{y}: {p} isn't in the book"); continue
            # 2. Age: the loop's own age, not the year of birth.
            if y - b["born"] // 12 != int(r["age"]) or int(r["birth_year"]) != b["born"] // 12:
                say(f"{y}: {p} is {r['age']} in the loop, {y - b['born'] // 12} in the book")
            if b["death"] is not None and b["death"] <= y * 12 + 11:
                say(f"{y}: {p} is there after the death in {txt(b['death'])}")
            if bool(r["di_entitled"]) and b["award"] is None or (b["award"] is not None and b["award"] // 12 <= y) != (not mine.blank(r["di_award_year"])):
                say(f"{y}: {p}'s award")
            if r["marital_status"] == "married" and mine.blank(r["spouse_person_id"]):
                say(f"{y}: {p} married to nobody")
            c = b["plan"] is not None and b["born"] + b["plan"] <= y * 12 + 11
            if b["award"] is None and c != bool(r["claimed"]):
                say(f"{y}: {p}'s claim: loop {r['claimed']}, book {c}")
            if b["award"] is None and c and number(r["claim_year"]) != (b["born"] + b["plan"]) // 12:
                say(f"{y}: {p}'s claim year: loop {r['claim_year']}, book {(b['born'] + b['plan']) // 12}")
    # 3. Everybody in the book was once in a roster, or was dead before.
    ever = set().union(*roster.values())
    for p, b in people.items():
        if p not in ever and not (p in opened["people"] and b["death"] is not None and b["death"] <= 2024 * 12 + 11):
            say(f"{p} is in the book only")
        if b["death"] is None and p not in roster[years[-1]]:
            say(f"{p} is alive in the book, but not in the last roster")
        for q in b["parents"]:
            if q is not None:
                older = b["born"] - people[q]["born"]
                d = people[q]["death"]
                if older < 16 * 12:
                    say(f"{p}'s parent {q} is {older / 12:.1f} years older")
                if d is not None and d < b["born"]:
                    say(f"{p} was born in {txt(b['born'])} after the death of parent {q} in {txt(d)}")
    # 4. The gate's own list of births and deaths.
    by = collections.defaultdict(set)
    for kind, y, p in k["events"]:
        by[kind].add((y, p))
    mine_ = {"death": {(b["death"] // 12, p) for p, b in people.items() if b["death"] is not None and b["death"] // 12 > 2024},
             "birth": {(b["born"] // 12, p) for p, b in people.items() if b["born"] // 12 > 2024}}
    for kind in mine_:
        if by[kind] != mine_[kind]:
            say(f"{kind}: gate {sorted(by[kind] - mine_[kind])}, book {sorted(mine_[kind] - by[kind])}")
    # 5. The marriage step's own list of events.
    loop = collections.Counter()
    for panel in k["panels"]:
        for r in rows_of(panel):
            loop[int(r["year"]), r["event"], tuple(sorted((int(r["person_id"]), int(r["spouse_person_id"]))))] += 1
    mine2 = collections.Counter()
    for (p, start), (q, end, why) in wed.items():
        if p > q:
            continue
        if start // 12 > 2024:
            mine2[start // 12, "married", (p, q)] += 1
        if end is not None and end // 12 > 2024:
            both = people[p]["death"], people[q]["death"]
            same = None not in both and both[0] // 12 == both[1] // 12
            if why == "death" and same:
                note["both died in one year"] += 1
                continue
            mine2[end // 12, {"death": "widowed", "divorce": "divorced"}[why], (p, q)] += 1
    if loop != mine2:
        say(f"weddings and partings: loop only {list((loop - mine2).items())}, book only {list((mine2 - loop).items())}")
    # 6. Marriages, by month.
    spans = collections.defaultdict(list)
    for (p, start), (q, end, why) in wed.items():
        if wed.get((q, start), (None,))[0] != p or wed[q, start][1:] != (end, why):
            say(f"{p} and {q} disagree")
        spans[p].append((start, end if end is not None else 10**9, q))
        for one in (p, q):
            if start < people[one]["born"] + 192:
                note["a wedding before 16"] += 1; say(f"{one} marries in {txt(start)}, born {txt(people[one]['born'])}")
            d = people[one]["death"]
            if d is not None and (end is None or end > d or start >= d):
                say(f"{one}'s marriage outlives them")
        a, b = people[p], people[q]
        if q in a["parents"] or p in b["parents"] or {x for x in a["parents"] if x} & {x for x in b["parents"] if x}:
            say(f"{p} and {q} are near kin")
    for p, s in spans.items():
        s.sort()
        for (_, e, q), (b, _, r) in zip(s, s[1:]):
            if e > b:
                say(f"{p} is married to {q} and {r}")
            if q == r:
                say(f"{p} marries {q} twice")
    # 7. Nothing after a death; no year missing.
    for name, table, begin in (("pay", pay, lambda p: max(people[p]["born"] // 12 + 22, 1951)), ("home", home, lambda p: max(people[p]["born"] // 12, 2025))):
        have = collections.defaultdict(set)
        for p, y in table:
            have[p].add(y)
        for p, b in people.items():
            stop = 2035 if b["death"] is None else b["death"] // 12
            want = set(range(begin(p), stop))
            if have[p] != want:
                say(f"{name} of {p}: more {sorted(have[p] - want)}, missing {sorted(want - have[p])}")
    # 8. Pay after an award or a claim; pay that comes back.
    for (p, y), v in pay.items():
        b = people[p]
        if v and y > 2024 and p not in hand:
            stop = min([x // 12 for x in (b["award"], None if b["plan"] is None else b["born"] + b["plan"]) if x is not None], default=9999)
            if y >= stop:
                note["pay in or after the year of an award or claim"] += 1
        if v != roster[y][p]["earnings"] if y >= 2024 and p in roster.get(y, {}) else False:
            say(f"{p}'s pay in {y}")
        if p in people and v and y > 2025 and not pay.get((p, y - 1), 1) and p not in hand:
            say(f"{p} earns again in {y}")
    # 9. Births close together, and births before the wedding.
    kids = collections.defaultdict(list)
    for p, b in people.items():
        if b["born"] // 12 > 2024 and p not in hand:
            kids[b["parents"][0]].append((b["born"], p))
            if len(set(b["parents"])) != 2 or None in b["parents"]:
                say(f"newborn {p} has parents {b['parents']}")
            m, f = b["parents"]
            if people[m]["sex"] != "female":
                say(f"mother {m} is a man")
            if people[f]["sex"] != "male":
                note["second parent is a woman"] += 1
            together = [s for (x, s), (q, e, _) in wed.items() if x == m and q == f and s <= b["born"] and (e is None or e > b["born"])]
            if not together:
                note["a birth before the month of the wedding, same year"] += 1
    for m, k2 in kids.items():
        # the mother's younger children of the table count too
        k2 += [(b["born"], p) for p, b in people.items() if m in b["parents"] and b["born"] // 12 == 2024]
        k2.sort()
        for (a, p), (b, q) in zip(k2, k2[1:]):
            if b - a < 9:
                note["siblings less than 9 months apart"] += 1
                note[f"  {m}: {p} {txt(a)}, {q} {txt(b)}"] += 1
    # 10. Dies in the year of the claim: claimed in the book only.
    for p, b in people.items():
        if b["death"] is not None and b["death"] // 12 > 2024 and b["plan"] is not None and b["award"] is None and p not in hand:
            c = b["born"] + b["plan"]
            if c // 12 == b["death"] // 12:
                note["claim birthday before the death, same year" if c < b["death"] else "claim birthday not before the death, same year"] += 1
    note["people"] = len(people); note["newborns"] = len(by["birth"]); note["dead"] = len(by["death"])
    return note


if __name__ == "__main__":
    from joined_run_invented import opening
    script = opening.ten_families()
    total = collections.Counter()
    for a in sys.argv[1:]:
        with gzip.open(os.path.join(here, f"seed-{a}.pkl.gz")) as f:
            k = pickle.load(f)
        said = []
        n = audit(k, script, said.append)
        total.update(n)
        print("seed", a, "wrong:", len(said)); [print("   ", s) for s in said[:12]]
        print("   ", dict(n))
    print(dict(total))
