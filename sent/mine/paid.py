"""INVENTED DATA. Who is paid when, against the lives in the book. Counts only, no dollars. Usage: paid.py SEED [HOMES]"""
import collections, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mine  # noqa: E402
from joined_run_invented import cover, families, history as theirs, opening, price as pricing, steps  # noqa: E402
from joined_run_invented.book import family_numbers  # noqa: E402

seed, homes, t0 = int(sys.argv[1]), int((sys.argv + ["60"])[2]), time.time()
script = opening.ten_families()
_, start = opening.drawn_opening(seed, script, homes)
run = steps.run_loop(start, seed, script)
book = theirs.history(start.book, run.slices, run.death_log, seed, script)
FIRST, LAST = 2025 * 12, 2034 * 12 + 11
law, rises, number = families.todays_law(), families.increases(), family_numbers(book)
named = cover.not_covered(book, [law], rises, FIRST, LAST)
out = set(named["family"])
rest = opening.only(book, {p for p, f in number.items() if f not in out})
priced = pricing.price(rest, law, rises, FIRST, LAST)
b, said, roles = mine.as_plain(rest), [], collections.Counter()
people, wed = b["people"], collections.defaultdict(list)
for (p, s), (q, e, why) in b["marriages"].items():
    wed[p].append((s, e, why, q))
lives = lambda p, m: people[p]["born"] <= m and (people[p]["death"] is None or m < people[p]["death"])
def claim(p):
    r = people[p]
    if r["award"] is not None or r["plan"] is None: return None
    c = r["born"] + r["plan"]
    return c if r["death"] is None or c < r["death"] else None
seen, group, own, other = set(), {}, collections.defaultdict(set), collections.Counter()
for r in mine.rows_of(priced.paid):
    m, g, w, p, role = r["month"], r["group"], r["worker_id"], r["person_id"], r["role"]
    roles[role] += 1
    say = lambda s: said.append(f"{m // 12}-{m % 12 + 1:02d} {p} as {role} on {w}: {s}")
    if (m, w, p) in seen: say("twice on one record")
    seen.add((m, w, p))
    if group.setdefault((m, p), g) != g: say("in two groups")
    if not lives(p, m): say("not alive")
    now = [q for s, e, _, q in wed[p] if s <= m and (e is None or m < e)]
    if len(now) > 1: say("two marriages")
    if role in ("retired_worker", "disabled_worker"):
        own[p].add(m)
        if w != p: say("another's own benefit")
        c, a = claim(p), people[p]["award"]
        if (a is None or a > m) and (c is None or c > m): say("before any claim or award")
    elif role == "refused":
        own[p].add(m)
    else:
        other[m, p] += 1
        if other[m, p] == 2 and role != "child": say("two benefits on others' records")
        if role == "child":
            if w not in people[p]["parents"]: say("not the parent")
            if m >= people[p]["born"] + 216: say("18 or over")
        elif role in ("spouse", "spouse_child_in_care"):
            if now != [w]: say("not married to the worker")
        elif "divorced" in role:
            if not any(q == w and why == "divorce" and e <= m for s, e, why, q in wed[p]): say("never divorced from the worker")
        elif role == "mother_father":  # a former spouse with the worker's child counts too, 402(g)
            if not any(q == w and e is not None and e <= m for s, e, why, q in wed[p]): say("no former partner of the worker")
        elif not any(q == w and why == "death" and e <= m for s, e, why, q in wed[p]): say("no widow of the worker")
        gone = not lives(w, m)
        if role != "child" and gone != any(x in role for x in ("widow", "surviving", "mother", "father")): say("the worker's death and the role disagree")
# Nobody with a claim or an award and enough years of pay is left out in a month of life.
checked = 0
for p, r in people.items():
    since = claim(p) if r["award"] is None else r["award"]
    if since is None: continue
    limit = r["born"] // 12 + 62 if r["award"] is None else r["award"] // 12
    years = sum(v > 0 for (q, y), v in b["careers"].items() if q == p and y < limit)
    if years < (10 if r["award"] is None else max(2, (limit - r["born"] // 12 - 22 + 3) // 4)): continue
    want = {m for m in range(max(since, FIRST), LAST + 1) if lives(p, m)}
    checked += 1
    if not want <= own[p]: said.append(f"{p} lacks {len(want - own[p])} months of {len(want)}, the first {min(want - own[p])}")
print(f"seed {seed}: {len(book.people)} people, {len(out)} families not covered {dict(collections.Counter(named['reason']))}, {len(priced.paid)} rows, {checked} workers with a benefit of their own, roles {dict(roles)}")
print(f"seed {seed}: wrong {len(said)}", said[:6], f"{time.time() - t0:.0f} s")
