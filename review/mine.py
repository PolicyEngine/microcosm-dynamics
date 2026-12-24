"""The averages and the eight cases again, by plain loops: some ninety times faster than the program's. Invented wage index only."""
import numpy as np
from cutlib import cr

GROWTH = 1.04  # the invented index grows 4 percent a year


def records(frame):
    out = {}
    for p, y, v in zip(frame.person_id.tolist(), frame.year.tolist(), frame.earnings.tolist()): out.setdefault(p, {})[y] = v
    return out


def marriages(history):
    out = {}
    miss = lambda x: None if x is None or x != x else int(x)
    cols = [history[c].astype(object).where(history[c].notna(), None).tolist() for c in ("person_id", "marriage_order", "start_year", "episode_end_year", "how_ended", "spouse_person_id")]
    for p, o, s, e, how, x in zip(*cols): out.setdefault(int(p), []).append((miss(o), miss(s), miss(e), how, miss(x)))
    return out


def state(episodes, year):
    """(married or unknown or other, spouse, several marriages) at the end of the year."""
    on, undated = [], False
    for order, start, end, how, spouse in episodes:
        if start is None: undated = True; continue
        if start > year: continue
        if how == "intact" or (end is not None and end > year): on.append((start, order, spouse))
        elif end is None: undated = True
    if on: return "married", max(on, key=lambda m: m[:2])[2], len(on) > 1
    return ("unknown" if undated else "other"), None, False


def everybody(pop):
    pay, wed, roster = records(pop.careers), marriages(pop.marriages[0]), pop.marriages[1]; pool = pop.pool
    last = pool.income_year.tolist() if "income_year" in pool else [9999] * len(pool); rows = []
    for p, born, stop in zip(pool.person_id.tolist(), pool.birth_year.tolist(), last):
        own = {y: v for y, v in pay.get(p, {}).items() if born + 22 <= y <= min(born + 62, stop)}; flags = [False] * 8
        if not own: rows.append((np.nan, np.nan, 0, True, p not in roster, *flags[2:])); continue
        flags[1] = p not in roster; alone = together = 0.0
        for y, v in own.items():
            up = GROWTH ** max(0, born + 60 - y); alone += v * up; how, spouse, several = state(wed.get(p, ()), y); flags[3] |= several
            if how == "unknown": flags[2] = True
            if how == "married":
                if spouse is not None and (spouse in wed or spouse in roster):
                    back = state(wed.get(spouse, ()), y); flags[6] |= back[0] != "married" or back[1] != p
                if spouse is None or not any(yy <= stop for yy in pay.get(spouse, ())): flags[4] = True
                else:
                    if y not in pay[spouse]: flags[5] = True
                    v = (v + pay[spouse].get(y, 0.0)) / 2
            together += v * up
        rows.append((alone / len(own), together / len(own), len(own), *flags))
    return rows


def averaged(pop, option, main):
    """Stands in for the program's function of the same name."""
    if main is not None:
        out = main.copy()
        for c in ("own", "shared"): out[c] = out[c] * out.n_ages_covered / 41
        return out
    if not hasattr(pop, "again"): pop.again = everybody(pop)
    rows = pop.again; out = pop.pool.copy(); out["own"], out["shared"], out["n_ages_covered"] = ([r[i] for r in rows] for i in range(3))
    for i, c in enumerate(cr.CASES): out[c] = np.array([r[3 + i] for r in rows])
    gone = out[list(cr.CASES if option != cr.OWN_ONLY else cr.OWN_ONLY_EXCLUSIONS)].any(axis=1); out.loc[gone, "shared"] = np.nan
    return out
