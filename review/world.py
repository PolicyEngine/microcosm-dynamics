"""Invented people through the real program. Only the averages and cases are mine, as arrays instead of careers."""
import copy
import numpy as np, pandas as pd
from populace_dynamics.group_breakdowns import compared_run as cr, compared_tables

REG = compared_tables.load_register()
LEFT = "all left out"
C = cr.CASES
cr._check_poverty = cr._check_age = lambda *a: None  # there's no finished test to copy from
RACES = ["White, non-hispanic", "Black, non-hispanic", "Hispanic", "Other"]


def mine(pop, option, main):
    return pop.mine[option].copy()


cr._averaged = mine


def pools(pool, own, main, every, only, cases):
    """The three pools the program asks for: averages and the eight cases, one line for each person."""
    out = {}
    for name, a, b in ((cr.MAIN, own, main), (cr.ALL, every[0], every[1]), (cr.OWN_ONLY, own, only)):
        f = pool.copy(); f["own"], f["shared"], f["n_ages_covered"] = a, b, 41
        for i, c in enumerate(C): f[c] = cases[i]
        out[name] = f
    return out


def cut_frame(n, rng, weight, poor, new, **more):
    ids = np.arange(n); birth = rng.integers(1936, 1946, n)
    f = pd.DataFrame(dict(person_id=ids, observation_id=[f"o{i}" for i in ids], family_unit_id=np.where(ids < n * .5, ids // 2, ids), weight=weight,
        sex=np.where(rng.random(n) < .54, "female", "male"), marital_status_4=rng.choice(["married", "widowed", "divorced", "never_married"], n, p=[.6, .18, .15, .07]),
        birth_year=birth, stratum=ids % 40, cluster=ids // 40 % 2, poor_baseline=poor, poor_reform=poor | new, income_year=birth + 67, last_year=birth + 67,
        race_ethnicity_report4=rng.choice(RACES, n, p=[.62, .2, .11, .07])))
    f["education_years"] = pd.array(rng.choice([8, 10, 12, 14, 16, 17], n), "Int64")
    for k, v in more.items(): f[k] = v
    f["marital_status"] = f.marital_status_4; f["birth_cohort"] = cr.lm.ten_year_birth_cohort(f.birth_year)
    return f


def work(frame, rng, share=.9, paid=None):
    """Careers for the rows on years in the labor force."""
    n = len(frame); seen = rng.random((n, 41)) < share
    worked = rng.random((n, 41)) < (rng.uniform(.3, 1, (n, 1)) if paid is None else paid)
    who, at = np.nonzero(seen)
    return pd.DataFrame(dict(person_id=who, year=frame.birth_year.to_numpy()[who] + 22 + at, earnings=np.where(worked[who, at], 100.0, 0.0)))


def cut_pop(frame, careers, mine_, apart=None):
    tab = dict(data_provenance=cr.gb.INVENTED, labels=[cr.gb.INVENTED_DATA_LABEL], config=dict(floor_seeds=[0, 1]), cells=[])
    pop = cr.Population(frame, frame, careers, None, None, tab, design=frame[["stratum", "cluster"]].drop_duplicates(),
                        separated=np.zeros(len(frame), bool) if apart is None else apart)
    pop.mine = mine_; return pop


def paid_pop(pool, on, off, mine_, family, test, rng):
    """Benefits in 2030. ``on`` and ``off`` say who gets one in each draw, without and with the change."""
    draws = tuple(range(len(on))); config = cr.profile.ColaAgeProfileConfig(draw_indices=draws, allow_membership_difference=test == "fra68")
    part = config.components[0]; frames = []; age = 2030 - pool.birth_year.to_numpy(); n = len(pool)
    for d in draws:
        a = rng.uniform(1, 2, n) * on[d]; b = rng.uniform(1, 2, n) * .9 * off[d]
        rows = pool.drop(columns="birth_cohort").assign(family_unit_id=family, age=age, draw=d, beneficiary_base=a > 0, beneficiary_reform=b > 0,
            benefit_base=a, benefit_reform=b, benefit_components=[{part: dict(base=x, reform=y)} for x, y in zip(a, b)])
        frames.append(rows[on[d] | off[d]])
    tab = dict(data_provenance=cr.gb.INVENTED, labels=[cr.gb.INVENTED_DATA_LABEL])
    pop = cr.Population(pd.concat(frames, ignore_index=True), pool, None, None, None, tab, config=config); pop.mine = mine_; return pop


def publish(pop, test):
    s = copy.deepcopy(cr.SETTINGS[test]); s.update(parent_sha256="0" * 64, environment_sha256="0" * 64)
    res = cr.tabulate(pop, s, REG); marks = cr.suppress(res); doc = cr.public_document(res, marks, REG)
    try: cr.check_public(doc, res, REG); stop = ""
    except Exception as e: stop = f"STOPS: {type(e).__name__} {e}"
    return doc, res, marks, stop


def get(doc, table, group, option=cr.MAIN):
    return next((b for b in doc["tables"][table]["groups"] if b["group"] == group and b["option"] == option), None)


def rates(doc, table, group, option=cr.MAIN):
    b = get(doc, table, group, option)
    return None if b is None else [next(iter(r["results"].values()))["percent"] if "results" in r else None for r in b["rows"]]


def counts(doc, table, group, option=cr.MAIN):
    return [r.get("people") for r in get(doc, table, group, option)["rows"]]


def say(*x): print(" ".join(map(str, x))[:640], flush=True)
