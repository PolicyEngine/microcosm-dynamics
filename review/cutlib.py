"""An invented population for the uniform cut, run through the program itself."""
import copy
import numpy as np, pandas as pd
from populace_dynamics.group_breakdowns import compared_run as cr, compared_tables

REGISTER = compared_tables.load_register()
LEFT = "all left out"
cr._check_poverty = lambda *a: None  # no finished test to compare with


def settings(test="uniform_cut"):
    out = copy.deepcopy(cr.SETTINGS[test])
    out.update(parent_sha256="0" * 64, environment_sha256="0" * 64)
    return out


def plain(n, rng, poor=0.12, more=0.03, weights=None):
    """n people with everything a row needs. Two in three live in couples."""
    ids = np.arange(n)
    birth = rng.integers(1936, 1946, n)
    base = rng.random(n) < poor
    frame = pd.DataFrame(dict(
        person_id=ids, observation_id=[f"o{i}" for i in ids],
        family_unit_id=np.where(ids % 3 < 2, ids // 3 * 3, ids),
        weight=np.ones(n) if weights is None else weights,
        sex=np.where(rng.random(n) < 0.54, "female", "male"),
        marital_status_4=rng.choice(["married", "widowed", "divorced", "never_married"], n, p=[0.6, 0.18, 0.15, 0.07]),
        birth_year=birth, stratum=ids % 40, cluster=ids // 40 % 2,
        poor_baseline=base, poor_reform=base | (rng.random(n) < more),
        income_year=birth + 67, last_year=birth + 67,
        race_ethnicity_report4=rng.choice(["White, non-hispanic", "Black, non-hispanic", "Hispanic", "Other"], n, p=[0.6, 0.2, 0.12, 0.08]),
    ))
    frame["marital_status"] = frame.marital_status_4
    frame["education_years"] = pd.array(rng.choice([8, 10, 12, 14, 16, 17], n), "Int64")
    frame["birth_cohort"] = cr.lm.ten_year_birth_cohort(frame.birth_year)
    return frame


def careers_of(frame, rng, share=0.9):
    """Only the labor-force rows read these when the averages are supplied."""
    years = np.arange(22, 63)
    seen = rng.random((len(frame), 41)) < share
    paid = rng.random((len(frame), 41)) < rng.uniform(0.3, 1, (len(frame), 1))
    who, at = np.nonzero(seen)
    return pd.DataFrame(dict(person_id=frame.person_id.to_numpy()[who],
                             year=frame.birth_year.to_numpy()[who] + years[at],
                             earnings=np.where(paid[who, at], 100.0, 0.0)))


def population(frame, careers, separated=None, marriages=None, params=None):
    design = frame[["stratum", "cluster"]].drop_duplicates()
    tab = dict(data_provenance=cr.gb.INVENTED, labels=[cr.gb.INVENTED_DATA_LABEL],
               config=dict(floor_seeds=[0, 1]), cells=[])
    return cr.Population(frame, frame, careers, marriages, params, tab, design=design,
                         separated=np.zeros(len(frame), bool) if separated is None else separated)


def supply(pools):
    """Hand the program these averages and cases: {option: frame with own, shared, cases}."""
    def averaged(pop, option, main):
        return pools.get(option, pools[cr.MAIN])
    cr._averaged = averaged


def pool_of(frame, own, shared, cases=None):
    out = frame.copy(); out["own"] = own; out["shared"] = shared; out["n_ages_covered"] = 41
    for i, c in enumerate(cr.CASES, 1):
        out[c] = np.zeros(len(frame), bool) if cases is None or i not in cases else cases[i]
    return out


def publish(pop, test="uniform_cut"):
    results = cr.tabulate(pop, settings(test), REGISTER)
    marks = cr.suppress(results)
    doc = cr.public_document(results, marks, REGISTER)
    try:
        cr.check_public(doc, results, REGISTER); stop = ""
    except Exception as e:
        stop = f"STOPS: {e}"
    return doc, results, marks, stop


def block(doc, table, group, option="main"):
    return next((b for b in doc["tables"][table]["groups"] if b["group"] == group and b["option"] == option), None)


def percents(doc, table, group, option="main"):
    b = block(doc, table, group, option)
    return None if b is None else [next(iter(r["results"].values()))["percent"] if "results" in r else None for r in b["rows"]]
