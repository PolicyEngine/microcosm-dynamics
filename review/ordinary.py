"""Ordinary invented populations: lives in arrays, averages and cases worked out in arrays, everything after that by the program."""
import sys, time
from collections import Counter
from readers import *

G = 1.04


def lives(n, born, last, rng):
    """Own average, shared average under each option, and the eight cases."""
    year = born[:, None] + np.arange(22, 63); live = (year >= 1968) & (year <= last[:, None]); up = G ** np.arange(38, -3, -1.0).clip(0)
    def record(none, late, holes, a=None):
        m = live.copy(); m[rng.random(n) < none] = False
        s = np.where(rng.random(n) < late, rng.integers(1, 20, n), 0); m &= np.arange(41) >= (s + (1968 - born - 22).clip(0))[:, None]
        return m & ~((rng.random(n) < holes)[:, None] & (rng.random((n, 41)) < .07))
    level = rng.lognormal(10, .75, n); tie = rng.lognormal(10, .75, n) ** .7 * level ** .3
    def pay(level):
        off = rng.choice([.02, .08, .35, .7], n, p=[.45, .3, .17, .08])
        return level[:, None] * rng.lognormal(0, .35, (n, 41)) * (rng.random((n, 41)) >= off[:, None]) * np.linspace(.6, 1.3, 41)
    mine_, theirs = pay(level), pay(tie); own = record(.03, .1, .1)
    # Up to two marriages. The second spouse has a record of their own.
    never, nohist = rng.random(n) < .07, rng.random(n) < .05; age = np.arange(22, 63)
    a1 = rng.integers(20, 32, n); long = np.where(rng.random(n) < .33, rng.integers(3, 25, n), np.where(rng.random(n) < .2, rng.integers(20, 40, n), 99)); b1 = a1 + long
    again = (rng.random(n) < .55) & (b1 < 60); a2 = b1 + rng.integers(1, 7, n); b2 = np.where(rng.random(n) < .25, a2 + rng.integers(4, 20, n), 99)
    double = again & (rng.random(n) < .006); a2 = np.where(double, b1 - 1, a2)
    one = (age >= a1[:, None]) & (age < b1[:, None]) & ~never[:, None]; two = (age >= a2[:, None]) & (age < b2[:, None]) & (again & ~never)[:, None]
    undated = ~never & (rng.random(n) < .012); one &= ~undated[:, None]; unknown = undated[:, None] & ~two
    s1, s2 = record(.1, .12, .12), record(.1, .12, .12); lost1, lost2 = rng.random(n) < .04, rng.random(n) < .04; s1[lost1] = s2[lost2] = False
    odd1, odd2 = rng.random(n) < .012, rng.random(n) < .012
    wed = one | two; spouse = np.where(two, s2, s1); has = np.where(two, s2.any(1)[:, None], s1.any(1)[:, None]); odd = np.where(two, odd2[:, None], odd1[:, None])
    see = own & ~nohist[:, None]; c = np.zeros((8, n), bool)
    c[0] = ~own.any(1); c[1] = nohist; c[2] = (see & unknown).any(1); c[3] = (see & one & two).any(1)
    c[4] = (see & wed & ~has).any(1); c[5] = (see & wed & has & ~spouse).any(1); c[6] = (see & wed & odd).any(1); c[7] = ~c[:7].any(0) & (rng.random(n) < .002)
    k = own.sum(1).clip(1); value = mine_ * up; other = theirs * up * spouse
    half = np.where(wed, (value + other) / 2, value); alone = np.where(wed & has, (value + other) / 2, value)
    none = c[0]; mean = lambda x: np.where(none, np.nan, (x * own).sum(1) / k)
    gone, out = c.any(0), c[[0, 1, 3, 6, 7]].any(0); own_avg, main = mean(value), np.where(gone, np.nan, mean(half)); only = np.where(out, np.nan, mean(alone))
    kept = own.sum(1) / 41
    state = np.where(never, "never_married", np.where(wed[:, -1] | undated, "married", np.where(rng.random(n) < .5, "divorced", "widowed")))
    return own_avg, main, (own_avg * kept, main * kept), only, list(c), own, mine_ > 0, level, state


def cut(n, seed):
    rng = np.random.default_rng([24, 12, 3, seed]); born = rng.integers(1936, 1946, n); last = born + 67
    own, main, every, only, c, seen, worked, level, state = lives(n, born, last, rng)
    race = rng.choice(RACES, n, p=[.6, .27, .08, .05]); weight = rng.gamma(4, .25, n) * np.where(race == RACES[1], .45, 1.2)
    chance = np.clip(.10 * (20000 / level) ** .8 * np.where(state == "married", .7, 1.5), .004, .6); base = rng.random(n) < chance; new = ~base & (rng.random(n) < .22 * chance)
    f = cut_frame(n, rng, weight, base, new, birth_year=born, income_year=last, last_year=last, race_ethnicity_report4=race, marital_status_4=state)
    f.loc[rng.random(n) < .012, "race_ethnicity_report4"] = pd.NA; f.loc[rng.random(n) < .02, "education_years"] = pd.NA
    who, at = np.nonzero(seen); careers = pd.DataFrame(dict(person_id=who, year=born[who] + 22 + at, earnings=np.where(worked[who, at], 100., 0.)))
    apart = (state == "married") & (rng.random(n) < .03)
    return cut_pop(f, careers, pools(f, own, main, every, only, c), apart), np.array(c)


def figure(n, seed, test, draws=2):
    rng = np.random.default_rng([24, 12, 4, seed]); born = rng.integers(1936, 1981, n); last = np.full(n, 2010)
    own, main, every, only, c, *_ = lives(n, born, last, rng); age = 2030 - born
    pool = pd.DataFrame(dict(person_id=np.arange(n), birth_year=born, weight=rng.gamma(3, .33, n))); pool["birth_cohort"] = cr.lm.ten_year_birth_cohort(pool.birth_year)
    alive = np.where(age >= 67, np.clip(1.75 - age / 85, .2, .93), .93); gets = np.where(age >= 67, 1, np.where(age >= 62, .55, .11))
    on = [(rng.random(n) < alive) & (rng.random(n) < gets) for _ in range(draws)]
    # The higher retirement age leaves a few without a benefit.
    off = [d & ~((rng.random(n) < .004) & (test == "fra68")) for d in on]
    fam = np.where(np.arange(n) < n * .75, np.arange(n) // 2, np.arange(n))
    return paid_pop(pool, on, off, pools(pool, own, main, every, only, c), fam, test, rng), np.array(c)


SHORT = (("boomers_", ""), ("details_matter_", ""), ("_earnings", ""), ("POOLED_REGISTERED_SAMPLE", "POOLED"), ("SC_IN_COLLEGE", "COLLEGE"), ("separated_in_total_only", "APART"), ("spouse unknown or without a career", "c5"), ("spouse year missing", "c6"), ("all left out", "all"), ("spouse record disagrees", "c7"), ("no own record at ages 22–62", "c1"), ("no marriage history", "c2"), ("unknown marital status", "c3"), ("multiple marriages in force", "c4"), ("wage index missing", "c8"))


SHOW = 3


def short(t):
    for a, b in SHORT: t = str(t).replace(a, b)
    return t


def look(pop, c, test, tag, tally):
    t0 = time.process_time(); doc, res, marks, stop = publish(pop, test); t1 = time.process_time(); s = res.sample; f = s.frame
    tally["runs"] += 1; tally["stops " + stop] += bool(stop)
    seen = sorted({(b.group, b.option) for b in res.blocks if b.option != cr.MAIN})
    for g, o in seen: tally[short(f"option {o} {g}: " + ("dropped" if (g, o) in marks.dropped else "printed"))] += 1
    hidden = {short(g): f"{len(h)}/{len(cr._rows(REG, g))}" for g, h in marks.hidden.items() if h}
    for g, h in marks.hidden.items(): tally[short(f"rows hidden {g}: {len(h)} of {len(cr._rows(REG, g))}")] += bool(h)
    tally["seconds"] += round(t1 - t0); tally["slowest"] = max(tally["slowest"], round(t1 - t0))
    for g, o, name in marks.withheld: tally[short(f"share withheld {g} {o} {name}")] += 1
    table, group = (cr.T19, cr.COUPLE) if test == "uniform_cut" else (cr.FIG3, cr.SHARED)
    n = 50 * round(len(f) / 50) if test == "uniform_cut" else int(np.mean([r.sum() for r in s.recipients]))
    blocks = shares_of(doc, table, group); who = c[:, f.person_id.to_numpy()]
    found = pinned(blocks, who, s.recipients, n)
    tally["populations with a small group's size within 50 people"] += bool(found)
    for name, low, high, real in found[:4]: tally[f"pinned: {name}"] += 1
    extra = ""
    if test == "uniform_cut":
        for g in ("boomers_race", cr.EDUCATION, cr.LABOR):
            b = next(b for b in res.blocks if (b.table, b.group, b.option) == (cr.T19, g, cr.MAIN)); out = b.lines[LEFT]; poor = int((out & f.poor_baseline.to_numpy()).sum()); r = rest(doc, g)
            if r: extra += f" {short(g)}: {int(out.sum())} out, {poor} poor, sure {r[0]:.0f}-{r[1]:.0f}, guess {r[2]:.0f};"; tally[f"{short(g)}: surely at least one poor person left out"] += r[0] > .5
            else: extra += f" {short(g)}: hidden;"
        lone = [next(b for b in res.blocks if (b.table, b.group, b.option) == (cr.T19, g, cr.MAIN)).lines[LEFT] for g in (cr.OWN, cr.COUPLE)]
        gap = lone[1] & ~lone[0]; k = min(int((gap & f.poor_baseline).sum()), int((gap & f.poor_reform).sum())); extra += f" own but no shared fifth: {int(gap.sum())}, {k} poor"
        tally["own but no shared fifth: under a limit"] += cr._unsafe_difference(s, gap); tally["and all ten fifths printed"] += cr._unsafe_difference(s, gap) and not marks.hidden[cr.OWN] and not marks.hidden[cr.COUPLE]
        for g in (cr.OWN, cr.COUPLE):
            j = jumps(res, marks, g); tally[f"{short(g)}: poor people surely moved in a group under 100"] += bool(j)
            if j: extra += f" jumps {short(g)} {len(j)} {j[0]}"
            tally[f"{short(g)}: exactly one fifth hidden"] += len(marks.hidden[g]) == 1
    v = blocks[cr.MAIN].values(); [tally.update({short(f"few or withheld: {name}"): isinstance(x, str)}) for name, x in blocks[cr.MAIN].items()]; values = [x if not isinstance(x, str) else "few" if x == cr.FEW else "-" for x in v]
    fewest = {short(o + " " + g): min(min(x.people for x in s.counts(m)) for m in cr._changes({b.table: b for b in res.blocks if b.group == g and b.option == cr.MAIN and b.table == t}, {b.table: b for b in res.blocks if b.group == g and b.option == o and b.table == t}) or [0]) if any(True for _ in cr._changes({b.table: b for b in res.blocks if b.group == g and b.option == cr.MAIN and b.table == t}, {b.table: b for b in res.blocks if b.group == g and b.option == o and b.table == t})) else 0 for g, o in seen for t in [cr.T19 if test == "uniform_cut" else cr.FIG3] if o != cr.APART}
    global SHOW
    SHOW -= 1
    if SHOW >= 0 or stop or found: say(tag, len(f), "rows |", stop or "ok", "| hidden", hidden, "| fewest movers", fewest, "| shares", values, "| pinned", found[:3], "|" + extra, f"| {t1 - t0:.1f} s")
    return doc, res, marks


def compare(a, b, tally):
    """Test 1 against test 3 on the same people."""
    x, y = (get(d, cr.FIG3, cr.SHARED)["left_out_percent"] for d in (a, b)); tally["tests 1 and 3: the same shares"] += x == y; tally["tests 1 and 3: different shares"] += x != y
    p, q = ([c for t in (cr.FIG2, cr.FIG3) for c in counts(d, t, cr.AGE if t == cr.FIG2 else cr.SHARED)] for d in (a, b)); return p, q


if __name__ == "__main__":
    kind, size, first, last = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]); draws = int(sys.argv[5]); SHOW = int(sys.argv[7]); tally = Counter()
    for seed in range(first, last):
        if kind == "cut": look(*cut(size, seed), "uniform_cut", f"cut {size} #{seed}", tally)
        else:
            both = [look(*figure(size, seed, t, draws), t, f"{t} {size} #{seed}", tally)[0] for t in cr.PROJECTIONS[:(2 if kind == "both" else 1)]]
            if len(both) == 2: say("   people in test 1, then in test 3:", *compare(*both, tally))
        open(f"{sys.argv[6]}", "w").write(f"TALLY {kind} {size}, {tally['runs']} runs\n" + "".join(f"{v}\t{k}\n" for k, v in sorted(tally.items()) if v))
