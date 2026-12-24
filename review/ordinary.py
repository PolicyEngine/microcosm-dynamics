"""Ordinary invented populations: what the file drops, and what a reader still works out."""
import sys, time
from collections import Counter, defaultdict
from itertools import combinations
import numpy as np, pandas as pd
from cutlib import *
import fixes, reader

cr._check_age = lambda *a: None
SPOUSE = 1_000_000


def lives(ids, birth, rng, last):
    """Marriages, histories and pay on record: spouses missing here and there, late starts, skipped years."""
    n = len(ids); rows, pay = [], []; spouse_of = {}
    never = rng.random(n) < 0.06; nohist = rng.random(n) < 0.05
    def marry(who, order, start, end, how, other):
        rows.append((who, order, start, end, how, other))
    for i in np.flatnonzero(~never):
        person, born = int(ids[i]), int(birth[i]); start = born + int(rng.integers(20, 31)); order = 1
        while order < 4:
            other = SPOUSE * order + person if rng.random() < 0.95 else None
            how, end = "intact", None
            u = rng.random()
            if u < 0.3: how, end = "divorce", start + int(rng.integers(3, 25))
            elif u < 0.45: how, end = "widowhood", start + int(rng.integers(20, 45))
            if end is not None and end > last: how, end = "intact", None
            begin = None if rng.random() < 0.015 else start
            marry(person, order, begin, end, how, other)
            if other is not None:
                spouse_of[other] = born + int(rng.integers(-4, 5))
                if rng.random() < 0.9:
                    marry(other, 1, begin if rng.random() < 0.98 else start + 2, end, how, person if rng.random() < 0.985 else None)
            if end is None or rng.random() < 0.45: break
            start = end + int(rng.integers(1, 6)); order += 1
            if start > last: break
    cols = ["person_id", "marriage_order", "start_year", "episode_end_year", "how_ended", "spouse_person_id"]
    h = pd.DataFrame(rows, columns=cols)
    for c in ("start_year", "episode_end_year", "spouse_person_id"): h[c] = h[c].astype("Int64")
    h["separation_year"] = pd.array([pd.NA] * len(h), "Int64")
    roster = (set(ids[~nohist].tolist()) | set(h.person_id[h.person_id >= SPOUSE].tolist()))
    h = h[h.person_id.isin(roster)].reset_index(drop=True)
    everybody = [(int(p), int(b), 0.03) for p, b in zip(ids, birth)] + [(p, b, 0.12) for p, b in spouse_of.items()]
    level_of = {}
    for person, born, none in everybody:
        if rng.random() < none: continue
        years = np.arange(max(1968, born + 22), last + 1)
        if rng.random() < 0.10: years = years[years >= rng.integers(1970, 1995)]
        if rng.random() < 0.10: years = years[rng.random(len(years)) < 0.93]
        if len(years) == 0: continue
        level = rng.lognormal(10, 0.8); level_of[person] = level
        amount = level * rng.lognormal(0, 0.3, len(years)) * (rng.random(len(years)) > rng.choice([0.03, 0.1, 0.4]))
        pay.append(pd.DataFrame(dict(person_id=person, year=years, earnings=amount)))
    return h, roster, pd.concat(pay, ignore_index=True), level_of


def cut(n, seed, params):
    rng = np.random.default_rng([24, 19, seed]); f = plain(n, rng, weights=rng.gamma(3, 1, n))
    # Two income years, not ten: the averages are worked out afresh for each.
    f["income_year"] = f["last_year"] = np.where(f.birth_year < 1941, 2007, 2012)
    f["family_unit_id"] = np.where(f.person_id < n * 0.2, f.person_id // 2, f.person_id)
    h, roster, pay, level = lives(f.person_id.to_numpy(), f.birth_year.to_numpy(), rng, 2012)
    low = f.person_id.map(level).fillna(12000).to_numpy(); chance = np.clip(0.11 * (22000 / low) ** 0.8, 0.01, 0.5)
    base = rng.random(n) < chance; f["poor_baseline"] = base; f["poor_reform"] = base | (rng.random(n) < 0.25 * chance)
    f.loc[rng.random(n) < 0.02, "race_ethnicity_report4"] = pd.NA; f.loc[rng.random(n) < 0.015, "education_years"] = pd.NA
    apart = (f.marital_status_4 == "married").to_numpy() & (rng.random(n) < 0.04)
    return population(f, pay, apart, (h, roster), params)


def figure(n, seed, params, draws=(0, 1)):
    rng = np.random.default_rng([24, 11, seed]); ids = np.arange(n); birth = rng.integers(1936, 1981, n); weight = rng.gamma(3, 1, n)
    h, roster, pay, _ = lives(ids, birth, rng, 2010)
    pool = pd.DataFrame(dict(person_id=ids, birth_year=birth, weight=weight)); pool["birth_cohort"] = cr.lm.ten_year_birth_cohort(pool.birth_year)
    config = cr.profile.ColaAgeProfileConfig(draw_indices=draws, allow_membership_difference=True); part = config.components[0]
    age = 2030 - birth; frames = []
    family = np.where(ids < n * 0.6, ids // 2, ids)
    for d in draws:
        on = rng.random(n) < np.where(age >= 67, np.clip(1.9 - age / 80, 0.1, 0.9), np.where(age >= 62, 0.5, 0.1))
        paid = rng.uniform(1, 2, n) * on; cutto = paid * rng.uniform(0.85, 0.95, n)
        frames.append(pool.drop(columns="birth_cohort").assign(family_unit_id=family, age=age, draw=d, beneficiary_base=on, beneficiary_reform=on,
            benefit_base=paid, benefit_reform=cutto, benefit_components=[{part: dict(base=a, reform=b)} for a, b in zip(paid, cutto)]))
    tab = dict(data_provenance=cr.gb.INVENTED, labels=[cr.gb.INVENTED_DATA_LABEL])
    return cr.Population(pd.concat(frames, ignore_index=True), pool, pay, (h, roster), params, tab, config=config)


def why(sample, mask):
    c = min((c for c in sample.counts(mask) if c.people), key=lambda c: c.people, default=None)
    if c is None: return None
    worst = [c for c in sample.counts(mask) if c.people and c.small()]
    if not worst: return None
    if any(c.people < 100 for c in worst): return "people"
    return "families" if any(c.families < 50 for c in worst) else "poor"


def moves(old, new, sets=False):
    k = len(old); rows = [m for r in range(1, k + 1) for m in combinations(range(k), r)] if sets else [(i,) for i in range(k)]
    for r in rows:
        a = np.logical_or.reduce([old[i] for i in r]); b = np.logical_or.reduce([new[i] for i in r])
        yield r, a & ~b; yield r, b & ~a


def short(text):
    for a, b in (("boomers_", ""), ("details_matter_", ""), ("_earnings", ""), ("POOLED_REGISTERED_SAMPLE", "POOLED"), ("SC_IN_COLLEGE", "COLLEGE"), ("separated_in_total_only", "APART")): text = text.replace(a, b)
    return text


def say(*parts): print(" ".join(map(str, parts)).replace("  ", " ")[:430], flush=True)


def look(pop, test, seed, tally):
    began = time.time(); fixes.use(); doc, res, marks, stop = publish(pop, test); s = res.sample; kept, out, apart = [], [], []
    main = {(b.table, b.group): b for b in res.blocks if b.option == cr.MAIN}
    for b in res.blocks:
        if b.option == cr.MAIN or b.table == cr.T21: continue
        name = short(f"{b.option} {b.group}"); tally["seen", name] += 1
        old, new = [c.mask for c in main[b.table, b.group].cells], [c.mask for c in b.cells]
        single = Counter(why(s, m) for _, m in moves(old, new)); single.pop(None, None)
        both = Counter(why(s, m) for r, m in moves(old, new, True) if len(r) == len(old)); both.pop(None, None)
        fewest = min((min(c.people for c in s.counts(m)) for _, m in moves(old, new) if m.any()), default=0)
        if (b.group, b.option) in marks.dropped:
            tally["dropped", name] += 1; reason = next((r for r in ("people", "families", "poor") if single[r]), "new rule")
            tally["dropped, by a row: " + reason if single else "dropped, only by all rows together or a later option", name] += 1
            tally["all rows together would drop it too", name] += bool(both)
            (apart if b.option == cr.APART else out).append(f"{name} {fewest}")
        else: kept.append(f"{name} {fewest}")
    for (table, group), b in main.items():
        if table == cr.T21: continue
        hidden = len(marks.hidden[group])
        if hidden: tally["main rows hidden", short(group)] += hidden
        if hidden == len(b.cells): tally["whole group hidden", short(group)] += 1
    if stop: tally["stops", stop] += 1
    for table, item in doc["tables"].items():
        if table == cr.T21: continue
        for g in item["groups"]:
            for line, share in g["left_out_percent"].items():
                kind = "share withheld" if share == cr.WITHHELD else "share of few" if share == cr.FEW else None
                if kind and g["option"] == cr.MAIN: tally[kind, short(g["group"]) + ": " + line] += 1
    cost = []
    for repair in ("left", "sets", "cases"):
        fixes.use(repair); again = cr.suppress(res)
        rows = [f"{short(g)} {len(again.hidden[g]) - len(marks.hidden[g])}" for g in marks.hidden if len(again.hidden[g]) > len(marks.hidden[g])]
        gone = [short(" ".join(x)) for x in again.dropped if x not in marks.dropped]; shares = [short(" ".join(x[::2])) for x in again.withheld - marks.withheld]
        for x in rows + gone + shares: tally["the repair '" + repair + "' also hides", x] += 1
        cost.append(f"{repair} {rows + gone + shares}")
    fixes.use()
    group, table = (cr.SHARED, cr.FIG3) if test != "uniform_cut" else (cr.COUPLE, cr.T19)
    b = main[table, group]; shares = block(doc, table, group)["left_out_percent"]; tag = f"{test[:4]} {seed}"
    say(tag, "| printed:", ", ".join(kept) or "none", "| dropped:", ", ".join(out), f"| APART dropped {len(apart)}" if apart else "", "|", [v if not isinstance(v, str) else v.split()[0] for v in shares.values()], stop, "| repairs hide", "; ".join(cost), f"| {time.time() - began:.0f} s")
    found = reader.shares(shares, b.lines, s)
    for text in found[:2]: print(f"  {tag} shares: {text}", flush=True)
    tally["a small group pinned by the shares", ""] += bool(found)
    if test == "uniform_cut":
        for g in (cr.OWN, cr.COUPLE):
            line = reader.fifths(doc, res, g); g == cr.OWN and say(" ", tag, short(line[0])); tally[line[1], short(g)] += 1
        o, c = ([x.mask for x in main[cr.T19, g].cells] for g in (cr.OWN, cr.COUPLE))
        few = [min(int((a & ~b).sum()), int((b & ~a).sum())) for a, b in zip(o, c)]; tally["own against shared under 100 in some fifth", ""] += min(few) < 100
        new = (pop.frame.poor_reform & ~pop.frame.poor_baseline).to_numpy(); n = [int((x.mask & new).sum()) for (t, _), b in main.items() if t == cr.T19 for x in b.cells if x.key not in marks.hidden[b.group]]
        tally["printed rows", ""] += len(n); tally["printed rows with 1 to 9 newly poor", ""] += sum(0 < k < 10 for k in n)


if __name__ == "__main__":
    import run_params
    kind, size, seeds, path = sys.argv[1], int(sys.argv[2]), [int(x) for x in sys.argv[3].split(",")], sys.argv[4]
    params = run_params.load(); tally = Counter()
    for seed in seeds:
        look(cut(size, seed, params) if kind == "cut" else figure(size, seed, params), "uniform_cut" if kind == "cut" else "cola", seed, tally)
        with open(path, "w") as f:
            for (a, b), v in tally.items(): f.write(f"{a} | {b}\t{v}\n")
