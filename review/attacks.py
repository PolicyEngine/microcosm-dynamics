"""My attacks on small groups. Everybody weighs the same, so shares are people. The truth stands beside what the file shows."""
import copy, sys
import numpy as np, pandas as pd
from world import *

def build(atoms, loose=False, seed=1):
    """One line for each kind of people. Their fifths are set by the averages, and checked after the run."""
    rng = np.random.default_rng([51, seed]); f = {}
    d = [dict(dict(poor=0, new=0, own=0, main=0, every=None, only=None, cases=(), edu=12, race=None), **a) for a in atoms]
    k = np.repeat(np.arange(len(d)), [a["n"] for a in d]); n = len(k); order = np.arange(n) - np.searchsorted(k, k)
    col = lambda name: np.array([a[name] for a in d])[k]
    for a in d:
        a["every"] = a["main"] if a["every"] is None else a["every"]; a["only"] = a["main"] if a["only"] is None else a["only"]; a["old"] = a.get("old", a["own"])
    poor = order < col("poor"); new = ~poor & (order < col("poor") + col("new"))
    frame = cut_frame(n, rng, np.ones(n), poor, new); frame["family_unit_id"] = np.arange(n)
    edu = np.array([-1 if a["edu"] is None else a["edu"] for a in d])[k]
    frame["education_years"] = pd.array(edu, "Int64"); frame.loc[edu < 0, "education_years"] = pd.NA
    jitter = np.random.default_rng(3).permutation(n) / n * .5
    v = lambda name: np.where(col(name) > 0, col(name) + jitter, np.nan)
    if loose:  # averages at random for whoever isn't left out; only the main shared fifths are set
        w = v; no = lambda *c: np.array([bool(set(a["cases"]) & set(c)) for a in d])[k]; r = rng.permutation(n) + 1.0
        v = lambda name: w(name) if name in ("main", "every") else np.where(no(1) if name in ("own", "old") else no(1, 2, 4, 7, 8), np.nan, r)
    cases = [np.array([i in a["cases"] for a in d])[k] for i in range(1, 9)]
    pop = cut_pop(frame, work(frame, rng), pools(frame, v("own"), v("main"), (v("old"), v("every")), v("only"), cases))
    return pop, k, d


def truth(res, k, d, loose):
    """The program gave everybody the fifth that I wanted."""
    for option, name, group in ((cr.MAIN, "main", cr.COUPLE), (cr.ALL, "every", cr.COUPLE), (cr.OWN_ONLY, "only", cr.COUPLE), (cr.MAIN, "own", cr.OWN))[:2 if loose else 4]:
        b = next(b for b in res.blocks if (b.table, b.group, b.option) == (cr.T19, group, option)); want = np.array([a[name] for a in d])[k]
        for i, c in enumerate(b.cells, 1): assert np.array_equal(c.mask, want == i), (option, name, i, c.mask.sum(), (want == i).sum())


def show(title, atoms, groups=((cr.COUPLE, cr.MAIN),), table=cr.T19, loose=False):
    pop, k, d = build(atoms, loose); doc, res, marks, stop = publish(pop, "uniform_cut"); truth(res, k, d, loose)
    say("\n#", title, "|", len(k), "people |", stop or "check passes", "| dropped", [f"{g} {o}" for g, o in marks.dropped if o != cr.APART], "| withheld", sorted(f"{g} {o} {n}" for g, o, n in marks.withheld))
    say("  total", rates(doc, table, "total"), "after the cut", rates(doc, cr.T21, "total"))
    for g, o in groups:
        b = get(doc, table, g, o); say("  ", g, o, rates(doc, table, g, o), counts(doc, table, g, o) if b else "not printed", list(b["left_out_percent"].values()) if b else "")
    return doc, res, marks, k, d


def balance(m, size):
    """Everybody else stays. Each fifth has the same size before and after."""
    m = m.copy(); assert (m.sum(0) == m.sum(1)).all(), (m.sum(0), m.sum(1)); np.fill_diagonal(m, size - m.sum(1)); return m


def one():
    m = np.zeros((5, 5), int)
    # Leavers of {1}: 170, {1,2}: 120, {1,2,3}: 110, {1..4}: 110, and the same the other way.
    for i, j, v in ((0, 1, 120), (1, 0, 170), (0, 2, 50), (1, 2, 70), (2, 1, 120), (2, 3, 110), (3, 2, 110), (3, 4, 110), (4, 3, 110)): m[i, j] = v
    m = balance(m, 600)
    atoms = [dict(n=int(m[i, j]), own=i + 1, main=i + 1, every=j + 1, old=i + 1, poor=40 if (i, j) == (0, 2) else 0, new=0) for i in range(5) for j in range(5) if m[i, j]]
    show("1. All 40 poor people are 40 of the 50 who move from fifth 1 to fifth 3", atoms, ((cr.COUPLE, cr.MAIN), (cr.COUPLE, cr.ALL)))
    # The same with some poor people everywhere.
    for a in atoms:
        if a["n"] > 300: a["poor"] = 12
    show("1b. The same, with 12 poor people in each fifth who stay", atoms, ((cr.COUPLE, cr.MAIN), (cr.COUPLE, cr.ALL)))


def three():
    # 20 people in each of the 125 combinations of three fifths. So each two options share 100 people in every cell.
    atoms = [dict(n=20, own=a + 1, old=a + 1, main=a + 1, every=b + 1, only=c + 1, poor=20 if (a, b, c) == (0, 1, 2) else 0) for a in range(5) for b in range(5) for c in range(5)]
    show("2. Three options: the only 20 poor people are in fifth 1, 2 and 3. Any two options share at least 100 people", atoms, ((cr.COUPLE, cr.MAIN), (cr.COUPLE, cr.ALL), (cr.COUPLE, cr.OWN_ONLY)))


def fifths(n, poor, **more):
    return [dict(dict(n=n, poor=poor, own=i, main=i), **more) for i in range(1, 6)]


def lines():
    base = fifths(128, 13)
    def go(title, *kinds):
        atoms = base + [dict(n=n, poor=n // 8, cases=c) for n, c in kinds]
        show(title, atoms, loose=True)
    go("3a. Case 7 has 90 people, and nobody meets two cases", (140, (5,)), (130, (6,)), (90, (7,)))
    go("3b. The same, but one person meets cases 5 and 6", (139, (5,)), (129, (6,)), (90, (7,)), (1, (5, 6)))
    go("3c. Two cases of 95 people each, and nobody meets two", (310, (5,)), (95, (3,)), (95, (7,)))
    go("3d. Three cases of 97, and one person meets two", (300, (5,)), (97, (3,)), (96, (6,)), (97, (7,)), (1, (5, 6)))


def outside():
    atoms = [dict(n=n, poor=n // 10, own=i, main=i, edu=e) for i in range(1, 6) for e, n in ((10, 130), (12, 130), (16, 130))]
    show("4. Education: 50 people without an answer, 40 of them poor. The three rows have the same rate", atoms + [dict(n=10, poor=8, own=i, main=i, edu=None) for i in range(1, 6)], ((cr.EDUCATION, cr.MAIN), ("boomers_race", cr.MAIN)))


def both():
    # 250 people have no own fifth. 60 more have one but no shared one, 50 of them poor.
    atoms = [dict(n=169, poor=15, own=j, only=i, main=i) for i in range(1, 6) for j in (i, i % 5 + 1)]
    atoms += [dict(n=12, poor=10, own=i, only=i, cases=(5,)) for i in range(1, 6)] + [dict(n=250, poor=25, cases=(1,))]
    show("5. 60 people have an own fifth and no shared one, and 50 of them are poor", atoms, ((cr.OWN, cr.MAIN), (cr.COUPLE, cr.MAIN)))


def alone():
    show("6. 120 people without an own record, 4 of them poor", fifths(176, 18) + [dict(n=120, poor=4, cases=(1,))], ((cr.OWN, cr.MAIN),))
    show("6b. The same with 14 poor", fifths(176, 18) + [dict(n=120, poor=14, cases=(1,))], ((cr.OWN, cr.MAIN),))


def six():
    # Table 6: 2,000 people, 60 of them with no sex on record. 45 of those receive a minimum.
    def cell(option, row, n, k): return dict(option=option, row=row, defined=True, unweighted_n=n, unweighted_receiving=k, share_percent=100 * k / n, design_se=dict(se=1.), floor=dict(mean=1.))
    cells = [cell(o, r, n, k) for o in (2, 3, 4, 5) for r, n, k in (("all", 2000, 239), ("men", 970, 97), ("women", 970, 97))]
    n = {r: dict(unweighted=m, weighted=float(m)) for r, m in (("all", 2000), ("men", 970), ("women", 970))}
    s = copy.deepcopy(cr.SETTINGS["minimum_benefit"]); blocks = cr.minimum_blocks(dict(rows=dict(MS0=dict(tabulation=dict(cells=cells, n_column=n)))), REG)
    res = cr.Results(s, blocks, None, {}); marks = cr.suppress(res); doc = cr.public_document(res, marks, REG)
    try: cr.check_public(doc, res, REG); stop = "check passes"
    except Exception as e: stop = f"STOPS {e}"
    say("\n# 7. Table 6: 60 of 2,000 people have no sex on record, and 45 of them receive a minimum |", stop)
    for g in ("total", "minimum_benefit_sex"): say("  ", g, rates(doc, cr.T6, g), counts(doc, cr.T6, g), list(get(doc, cr.T6, g)["left_out_percent"].values()))


ALL_OF_THEM = dict(six=six, moves=one, three=three, lines=lines, outside=outside, both=both, alone=alone)
if __name__ == "__main__":
    for name in sys.argv[1:] or ALL_OF_THEM: ALL_OF_THEM[name]()
