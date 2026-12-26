"""Random histories against a second account of every marriage and disability, kept from the events alone."""
import collections, os, random, sys, time
sys.argv, args = ["wild", "0", "0"], sys.argv
sys.path.insert(0, "mine")
import wild as X
T, log = X.T, []
plain = X.Wild.year_of_events
def year_of_events(self):
    plain(self); log.append(list(self.events))
X.Wild.year_of_events = year_of_events
PART = T.lives_book.REFUSALS

def account(town_start, rosters):
    """Each one's marriages [spouse, how it ended, told], and periods [(award year, recovery year)]."""
    m, d = collections.defaultdict(list), collections.defaultdict(list)
    first = rosters[0]
    for a, b, *_, ended, _ in town_start[0]:
        m[a].append([b, ended, True])
    for p, _ in town_start[1]:
        d[p].append([None, None])
    noname = set()
    def open_of(p):
        return m[p][-1] if m[p] and m[p][-1][1] == "" else None
    def finish(p, how):
        mine = open_of(p)
        if mine is None:
            return
        other = open_of(mine[0]); mine[1] = how
        if other is not None and other[0] == p: other[1] = how
    for events, roster in zip(log, rosters[1:]):
        year = events[0][0] if events else None
        for _, _, kind, p, o, _ in events:
            if kind == "wedding":
                m[p].append([o, "", True]); m[o].append([p, "", True])
            elif kind == "divorce":
                if open_of(p) is None: noname.add(p)
                finish(p, "divorce")
            elif kind in ("death", "partner_death"): finish(p, "death")
            elif kind == "award": d[p].append([year, None])
            elif kind == "recovery": d[p][-1][1] = year
        for a, b in T.told(roster, "person_id", "spouse_person_id"):
            if b is not None and (open_of(a) is None or open_of(a)[0] != b):
                m[a].append([b, "", False])
    return m, d, noname

lo, hi, budget, one = int(args[1]), int(args[2]), float(args[3]), len(args) > 4
start, bad, n, seen = time.time(), 0, 0, collections.Counter()
for seed in range(lo, hi):
    if time.time() - start > budget: break
    log.clear(); town = X.Wild(seed); parts = town.parts
    try:
        book, rosters = X.history(seed, random.Random(seed), one=one)
    except RuntimeError as error:
        bad += 1; print("STOP", str(error)[:400]); continue
    n += 1
    found = book.book(); m, d, noname = account(parts, rosters)
    refused = collections.defaultdict(set)
    for p, rule, _ in T.whom(found): refused[PART[rule]].add(p); seen[rule] += 1
    faults = []
    rows = collections.defaultdict(list)
    for p, s, a, z, how in T.told(found.marriages, "person_id", "spouse_person_id", "start_month", "end_month", "ended"): rows[p].append((a, z, s, how))
    for p in {*m, *rows}:
        got = sorted(rows[p], key=lambda r: (r[0], r[1] or 10**6))
        truth = [(s, how) for s, how, told in m[p] if told]
        if p not in refused["marriages"]:
            if [(r[2], r[3]) for r in got] != truth or len(truth) != len(m[p]): faults.append(f"marriages of {p}: {got} not {m[p]}")
        else:
            if len(got) == len(m[p]) and p not in noname: faults.append(f"{p} refused without need {got} {m[p]}")
            it = iter(truth)
            if not all((r[2], r[3]) in it for r in got): faults.append(f"{p}: {got} not among {m[p]}")
        for a, b in zip(got, got[1:]):
            if a[1] is None or b[0] < a[1] or b[0] <= a[0]: faults.append(f"{p}: two at once {a} {b}")
        if any(r[1] is not None and r[1] < r[0] for r in got): faults.append(f"{p}: ends before its start")
    for p in noname - refused["marriages"]: faults.append(f"{p} divorced nobody and isn't named")
    table = collections.defaultdict(list)
    for p, *r in T.told(found.disability_periods, "person_id", "start_month", "award_month", "end_month"): table[p].append(r)
    for p in {*d, *table}:
        got = sorted(table[p], key=lambda r: r[1])
        if p not in refused["disability"]:
            years = [(None if i == 0 and w[0] is None else r[1] // 12, r[2] and r[2] // 12) for i, (r, w) in enumerate(zip(got, d[p]))]
            if len(got) != len(d[p]) or years != [tuple(w) for w in d[p]]: faults.append(f"periods of {p}: {got} not {d[p]}")
        last = None
        for s, a, z in got:
            quick = last is not None and a - last <= 63
            if s != (a if quick else a - 5) or (last is not None and a < last + 3) or (z is not None and z < a): faults.append(f"{p}: wrong wait {got}")
            last = z
    when = collections.defaultdict(dict)
    for y, month, kind, p, o, _ in T.told(found.events, "year", "month", "kind", "person_id", "other_person_id", "source"):
        if month // 12 != y: faults.append(f"{kind} outside its year")
        for who in (p, o):
            if who is not None: when[who, y].setdefault("came" if kind in ("birth", "arrival") and who == p else "left" if kind in ("death", "departure") else "mid", []).append(month)
    for (p, y), w in when.items():
        lo_, hi_ = w.get("came", [0])[0], w.get("left", [10**6])[0]
        if any(not lo_ <= x <= hi_ for x in w.get("mid", [])) or lo_ > hi_: faults.append(f"{p} in {y}: {w}")
    if faults: bad += 1; print("BAD", seed, " | ".join(faults)[:700])
print(f"{n} histories, {bad} bad, {dict(seen)}")
