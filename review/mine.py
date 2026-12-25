"""Made-up people, and a second reading of the written rule for the file."""
import copy
import importlib.util
import json
import math
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from populace_dynamics.estimates import group_breakdown as gb
from populace_dynamics.estimates import uniform_cut_tabulation as ut
from populace_dynamics.group_breakdowns import common, compared_tables
from populace_dynamics.group_breakdowns import compared_run as cr
from populace_dynamics.ss.params import SSAParameters

SEEDS = (0, 1, 2)
F2, F3 = "details_matter_figure_2", "details_matter_figure_3"
T19, T21 = "boomers_table_19", "boomers_table_21"
T6 = "minimum_benefit_table_6_2025"
NO = "Not printed: too few people or cases in a row, even after merging."
HALF = "Under half of the people have a fifth. We draw no conclusion."
B, P = "from the blind test", "post hoc"
POINTER = "https://github.com/PolicyEngine/microcosm-dynamics/issues/42#issuecomment-1"
COMMIT = "0123456789" * 4

FIFTHS = [
    [("Lowest fifth", [0]), ("Second fifth", [1]), ("Middle fifth", [2]), ("Fourth fifth", [3]), ("Highest fifth", [4])],
    [("Lowest two fifths", [0, 1]), ("Middle fifth", [2]), ("Highest two fifths", [3, 4])],
    [("Lowest two fifths", [0, 1]), ("Highest three fifths", [2, 3, 4])],
]
# name, steps, rows of the finished test, name of the people without, their row
RULE = {
    "A": ("Age in 2030", [
        [("50–61", [0]), ("62–64", [1]), ("65–69", [2]), ("70–79", [3]), ("80+", [4])],
        [("50–64", [0, 1]), ("65–69", [2]), ("70–79", [3]), ("80+", [4])],
        [("50–64", [0, 1]), ("65+", [2, 3, 4])]],
        {"50–61", "62–64", "65–69", "70–79", "80+"}, None, None),
    "B": ("Shared earnings", FIFTHS, set(), "no fifth", 2),
    "C": ("Sex", [[("Women", [0]), ("Men", [1])]], {"Women", "Men"}, None, None),
    "D": ("Marital status", [
        [("Married", [0]), ("Widowed", [1]), ("Divorced", [2]), ("Never married", [3])],
        [("Married", [0]), ("Widowed", [1]), ("Divorced or never married", [2, 3])],
        [("Married", [0]), ("Not married", [1, 2, 3])]],
        {"Married", "Widowed", "Divorced", "Never married"}, "not known", 3),
    "E": ("Race and ethnicity", [
        [("White", [0]), ("Black", [1]), ("Hispanic", [2]), ("Other", [3])],
        [("White", [0]), ("Black", [1]), ("Hispanic or other", [2, 3])],
        [("White", [0]), ("Black, Hispanic or other", [1, 2, 3])]],
        set(), "no answer", 3),
    "F": ("Years of schooling", [
        [("0–11", [0]), ("12–15", [1]), ("16+", [2])],
        [("0–11", [0]), ("12+", [1, 2])],
        [("0–15", [0, 1]), ("16+", [2])]],
        set(), "no answer", 1),
    "G": ("Years in the labor force", [
        [("Under 20", [0]), ("20–29", [1]), ("30–34", [2]), ("35+", [3])],
        [("Under 30", [0, 1]), ("30–34", [2]), ("35+", [3])],
        [("Under 30", [0, 1]), ("30+", [2, 3])]],
        set(), "record too short", 1),
    "H": ("Own earnings", FIFTHS, set(), "no fifth", 2),
}


def load_old(path):
    spec = importlib.util.spec_from_file_location("old_compared_run", path)
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules["old_compared_run"] = module
    spec.loader.exec_module(module)
    return module


def once(value, places):
    unit = Decimal(1).scaleb(-places)
    out = float(Decimal(float(value)).quantize(unit, rounding=ROUND_HALF_EVEN))
    return 0.0 if out == 0 else out


def to_50(n):
    return 50 * math.floor(n / 50 + 0.5)


def pick(letter, group, passes):
    """The rows by points 6 to 8, as (label, source, members), or None."""
    name, steps, blind, own, joins = RULE[letter]
    missing = group == -1
    apart = own is not None and passes(missing)
    if own is None and missing.any():
        raise RuntimeError("the program must stop")
    for step in steps:
        rows = []
        for label, holds in step:
            members = np.isin(group, holds)
            if own and not apart and joins in holds:
                members = members | missing
                label = f"{label}, or {own}"
            rows.append((label, B if label in blind else P, members))
        if apart:
            rows.append((own[0].upper() + own[1:], P, missing))
        if all(passes(members) for _, _, members in rows):
            return rows
    return None


def entry(letter, rows, numbers, note):
    """One breakdown of the file. ``numbers`` works out a row's results."""
    name = RULE[letter][0]
    if rows is None:
        return dict(group=name, not_printed=NO)
    done = []
    for label, source, members in rows:
        n, results = numbers(members)
        done.append(dict(label=label, people=to_50(n), source=source, results=results))
    if any(r["percent"] is None for row in done for r in row["results"].values()):
        return dict(group=name, not_printed=NO)
    out = dict(group=name, rows=done)
    if note:
        out["note"] = HALF
    return out


def beside(value):
    return "not available" if value is None else once(value, 2)


def quintiles(value, weight):
    """0 to 4 by weight, a tie with a cut in the lower fifth, -1 for nobody."""
    out = np.full(len(value), -1)
    known = ~np.isnan(value)
    order = np.argsort(value[known], kind="stable")
    v, w = value[known][order], weight[known][order]
    total, run = w.sum(), np.cumsum(w)
    cuts = [v[np.flatnonzero(run >= total * k / 5 - 1e-9)[0]] for k in (1, 2, 3, 4)]
    out[known] = [sum(x > c for c in cuts) for x in value[known]]
    return out


# ---------------------------------------------------------------- test 2
FLAT = SSAParameters(
    nawi=dict.fromkeys(range(1951, 2100), 1.0),
    wage_base=dict.fromkeys(range(1951, 2100), 1.0),
    pia_factors=(0.9, 0.32, 0.15),
    fra_months_by_birth_year=[],
    early_monthly_rates=(0.0, 0.0),
    early_first_bracket_months=36,
    pe_us_revision="invented",
)
NO_MARRIAGE = pd.DataFrame(
    columns=["person_id", "marriage_order", "start_year", "spouse_person_id",
             "episode_end_year", "separation_year", "how_ended"])
MARITAL = ["married", "widowed", "divorced", "never_married", "unclassified"]
RACES = ["White, non-hispanic", "Black, non-hispanic", "Hispanic", "Other", None]


def cut_group(p):
    """Everybody's place in the first step's rows, from the raw answers."""
    school = np.select([p.school < 12, p.school < 16, p.school >= 16], [0, 1, 2], -1)
    seen = p.seen.to_numpy()
    years = np.where(seen >= 21, 41 * p.worked.to_numpy() // np.maximum(seen, 1), -1)
    labor = np.select([years < 0, years < 20, years < 30, years < 35], [-1, 0, 1, 2], 3)
    pay = np.where(seen > 0, p.level * p.worked / np.maximum(seen, 1), np.nan)
    return dict(
        C=p.sex.to_numpy(),
        D=np.where(p.marital == 4, -1, p.marital),
        E=np.where(p.race == 4, -1, p.race),
        F=school, G=labor, H=quintiles(pay, p.weight.to_numpy(float)))


def cut_people(p, module=cr):
    """``p`` has one line for each person, in numbers only."""
    ids = np.arange(len(p)) + 10
    frame = pd.DataFrame(dict(
        observation_id=[f"{i}:o" for i in ids], person_id=ids,
        family_unit_id=p.family.to_numpy(), weight=p.weight.to_numpy(float),
        sex=np.array(["female", "male"])[p.sex],
        marital_status=np.array(MARITAL)[p.marital],
        marital_status_4=np.array(MARITAL)[p.marital],
        race_ethnicity_report4=np.array(RACES, dtype=object)[p.race],
        education_years=p.school.to_numpy(float), birth_year=p.birth.to_numpy(),
        income_year=p.birth.to_numpy() + 67, last_year=p.birth.to_numpy() + 67,
        stratum=p.stratum.to_numpy(), cluster=p.cluster.to_numpy(),
        poor_baseline=p.before.to_numpy(bool), poor_reform=p.after.to_numpy(bool)))
    records = [
        (i, born + 22 + k, float(level) if k < worked else 0.0)
        for i, born, level, worked, seen in zip(ids, p.birth, p.level, p.worked, p.seen)
        for k in range(seen)]
    design = frame[["stratum", "cluster"]].drop_duplicates()
    known = set(ids[~p.no_history.to_numpy(bool)])
    return module.Population(
        frame, frame, pd.DataFrame(records, columns=["person_id", "year", "earnings"]),
        (NO_MARRIAGE, known), FLAT,
        ut.tabulate_uniform_cut(frame, data_provenance=gb.INVENTED,
                                config=ut.TabulationConfig(floor_seeds=SEEDS), design=design),
        design=design)


def standard_error(p, members, poor):
    w = p.weight.to_numpy(float) * members
    if w.sum() <= 0:
        return None
    z = pd.Series(w * (poor - (w * poor).sum() / w.sum()) / w.sum())
    total = z.groupby([p.stratum.to_numpy(), p.cluster.to_numpy()]).sum()
    var = sum(len(c) / (len(c) - 1) * ((c - c.mean()) ** 2).sum()
              for _, c in total.groupby(level=0) if len(c) > 1)
    return 100 * math.sqrt(var)


def cut_expected(p):
    w, before, after = p.weight.to_numpy(float), p.before.to_numpy(bool), p.after.to_numpy(bool)
    halves = gb.half_split_masks(p.family.tolist(), SEEDS)

    def passes(both):
        def good(m):
            n = m.sum()
            if n < 100 or p.family[m].nunique() < 50:
                return False
            special = [before[m].sum()]
            if both:
                special += [after[m].sum()]
            special += [n - s for s in special]
            if both:
                special += [(after & ~before)[m].sum(), (before & ~after)[m].sum()]
            return all(s == 0 or s >= 10 for s in special)
        return good

    def share(m, poor):
        return 100 * w[m & poor].sum() / w[m].sum() if w[m].sum() > 0 else None

    def numbers(poor, statistic):
        def one(m):
            gaps = []
            for a in halves.values():
                x, y = share(m & a, poor), share(m & ~a, poor)
                if x is not None and y is not None:
                    gaps.append(abs(x - y))
            gap = np.mean(gaps) if len(gaps) > 1 else None
            value = share(m, poor)
            return m.sum(), {statistic: dict(
                percent=None if value is None else once(value, 1),
                design_se=beside(standard_error(p, m, poor)), half_sample_gap=beside(gap))}
        return one

    tables = {T19: [], T21: []}
    for letter, group in cut_group(p).items():
        rows = pick(letter, group, passes(True))
        shown = [T19, T21] if rows else [T19]
        rows = rows or pick(letter, group, passes(False))
        note = letter == "H" and w[group >= 0].sum() < 0.5 * w.sum() - 1e-9
        for table, poor, statistic in ((T19, before, "poverty_rate_current_law"),
                                       (T21, after, "poverty_rate_proposal")):
            tables[table].append(entry(letter, rows if table in shown else None,
                                       numbers(poor, statistic), note))
    return tables


def random_cut(rng):
    n = int(rng.integers(420, 1100))
    kinds = lambda size, thin: rng.choice(size, n, p=rng.dirichlet(np.full(size, thin)))
    p = pd.DataFrame(dict(sex=(rng.random(n) < rng.uniform(0.2, 0.8)).astype(int)))
    lost = rng.choice([0.0, 0.02, 0.1, 0.2])
    p["marital"] = np.where(rng.random(n) < lost, 4, kinds(4, 3))
    lost = rng.choice([0.0, 0.02, 0.15, 0.25])
    p["race"] = np.where(rng.random(n) < lost, 4, kinds(4, 2))
    p["school"] = np.array([8, 11, 12, 15, 16, 17.0])[kinds(6, 2)]
    p.loc[rng.random(n) < rng.choice([0, 0.03, 0.2]), "school"] = np.nan
    p["seen"] = np.array([0, 1, 20, 21, 30, 41])[kinds(6, 1.5)]
    p["worked"] = np.floor((p.seen + 1) * rng.random(n) ** rng.uniform(0.2, 1)).astype(int).clip(upper=p.seen)
    p["level"] = rng.integers(1, 40, n) * 1000
    p["birth"] = rng.integers(1936, 1946, n)
    p["weight"] = rng.uniform(0.5, 3, n)
    if rng.random() < 0.3:
        p.loc[p.seen == 0, "weight"] *= 30
    rate = rng.choice([0.01, 0.03, 0.08, 0.2, 0.5, 0.97])
    p["before"] = rng.random(n) < rate
    p["after"] = p.before | (rng.random(n) < rng.choice([0, 0.02, 0.05, 0.1, 0.3]))
    if rng.random() < 0.4:
        p.loc[rng.random(n) < rng.choice([0.01, 0.05, 0.2]), "after"] = False
    many = rng.choice([n, n // 2, 200, 120])
    p["family"] = rng.integers(0, many, n)
    p["stratum"] = p.family % 7
    p["cluster"] = p.family % 21
    p["no_history"] = rng.random(n) < 0.05
    return p


# ---------------------------------------------------------- tests 1 and 3
def projected(p, base, reform, module=cr, dead=60):
    """``p``: age, family, weight, pay (nothing for no record), spouse."""
    n, ids = len(p), np.arange(len(p)) + 10
    base, reform = np.atleast_2d(base), np.atleast_2d(reform)
    born = 2030 - p.age.to_numpy()
    late = np.arange(dead) + 10 + n
    owners = ids[p.pay.notna()]
    careers = pd.DataFrame(dict(
        person_id=np.r_[owners, late], year=np.r_[p.year[p.pay.notna()], np.full(dead, 2005)],
        earnings=np.r_[p.pay.dropna(), np.arange(dead) * 700.0 + 1]))
    pool = pd.DataFrame(dict(
        person_id=np.r_[ids, late], birth_year=np.r_[born, 1945 + np.arange(dead) % 30],
        weight=np.r_[p.weight, np.ones(dead)]))
    pool["birth_cohort"] = pool.birth_year // 10 * 10
    config = module.profile.ColaAgeProfileConfig(
        draw_indices=range(len(base)), allow_membership_difference=True, floor_seeds=SEEDS)
    part = config.components[0]
    frame = pd.concat([pd.DataFrame(dict(
        draw=d, person_id=ids, family_unit_id=p.family.to_numpy(), birth_year=born,
        age=p.age.to_numpy(), weight=p.weight.to_numpy(float),
        beneficiary_base=base[d] > 0, beneficiary_reform=reform[d] > 0,
        benefit_base=base[d], benefit_reform=reform[d],
        benefit_components=[{part: dict(base=a, reform=b)} for a, b in zip(base[d], reform[d])]))
        for d in range(len(base))], ignore_index=True)
    wed = np.flatnonzero(p.spouse >= 0)
    marriages = pd.DataFrame(dict(
        person_id=ids[wed], marriage_order=1, start_year=1990, spouse_person_id=ids[p.spouse.to_numpy()[wed]],
        episode_end_year=pd.NA, separation_year=pd.NA, how_ended="intact")) if len(wed) else NO_MARRIAGE
    return module.Population(
        frame, pool, careers, (marriages, set(pool.person_id)), FLAT,
        module.profile.tabulate_cola_age_profile(frame, data_provenance=gb.INVENTED, config=config),
        config=config)


def shared_fifths(p, dead=60):
    pay = p.pay.to_numpy(float)
    mate = p.spouse.to_numpy()
    half = np.where(mate >= 0, (pay + pay[mate]) / 2, pay)
    value = np.r_[half, np.arange(dead) * 700.0 + 1]
    weight = np.r_[p.weight, np.ones(dead)].astype(float)
    decade = np.r_[2030 - p.age, 1945 + np.arange(dead) % 30] // 10
    out = np.full(len(value), -1)
    for d in np.unique(decade):
        out[decade == d] = quintiles(value[decade == d], weight[decade == d])
    return out[: len(p)]


def projected_expected(p, base, reform):
    base, reform = np.atleast_2d(base), np.atleast_2d(reform)
    w, families = p.weight.to_numpy(float), p.family.to_numpy()
    halves = gb.half_split_masks(np.tile(families, len(base)).tolist(), SEEDS)
    halves = {k: v[: len(p)] for k, v in halves.items()}
    paid = [(b > 0, r > 0, (b > 0) & (r > 0)) for b, r in zip(base, reform)]

    def passes(m):
        return all((m & s).sum() >= 100 and len(np.unique(families[m & s])) >= 50
                   for draw in paid for s in draw)

    def change(m, d):
        x, y, both = (m & s for s in paid[d])
        if not w[x].sum() > 0 or not w[y].sum() > 0:
            return None, None
        mean = 100 * (np.average(reform[d][y], weights=w[y]) / np.average(base[d][x], weights=w[x]) - 1)
        if not w[both].sum() > 0:
            return mean, None
        each = 100 * np.average(reform[d][both] / base[d][both] - 1, weights=w[both])
        return mean, each

    def over(m, k):
        values = [change(m, d)[k] for d in range(len(base))]
        return None if None in values else values

    def numbers(m):
        n = min((m & s).sum() for draw in paid for s in draw)
        results = {}
        for k, name in enumerate(("ratio_of_scenario_means", "mean_of_individual_ratios")):
            values, gaps = over(m, k), []
            for a in halves.values():
                x, y = over(m & a, k), over(m & ~a, k)
                if x and y:
                    gaps.append(abs(np.mean(x) - np.mean(y)))
            spread = np.std(values, ddof=1) if values and len(values) > 1 else None
            results[name] = dict(
                percent=None if values is None else once(np.mean(values), 1),
                draw_sd=beside(spread), half_sample_gap=beside(np.mean(gaps) if len(gaps) > 1 else None))
        return n, results

    age = p.age.to_numpy()
    ages = np.select([age < 62, age < 65, age < 70, age < 80], [0, 1, 2, 3], 4)
    fifth = shared_fifths(p)
    lacking = np.mean([w[(x | y) & (fifth < 0)].sum() / w[x | y].sum() for x, y, _ in paid])
    return {F2: [entry("A", pick("A", ages, passes), numbers, False)],
            F3: [entry("B", pick("B", fifth, passes), numbers, lacking > 0.5 + 1e-9)]}


def random_projected(rng):
    n = int(rng.integers(500, 1300))
    ages = [rng.integers(a, b, n) for a, b in ((50, 62), (62, 65), (65, 70), (70, 80), (80, 96))]
    kind = rng.choice(5, n, p=rng.dirichlet(np.full(5, 3)))
    p = pd.DataFrame(dict(age=np.choose(kind, ages)))
    p["year"] = np.where(p.age <= 87, 2005, 1980)
    p["pay"] = rng.integers(0, 60, n) * 1000.0
    p.loc[rng.random(n) < rng.choice([0, 0.05, 0.12, 0.3]), "pay"] = np.nan
    p["weight"] = rng.uniform(0.5, 3, n)
    if rng.random() < 0.3:
        p.loc[p.pay.isna(), "weight"] *= 30
    p["family"] = rng.integers(0, rng.choice([n, n // 2, 150, 90]), n)
    p["spouse"] = -1
    young = rng.permutation(np.flatnonzero(p.age <= 87))[: 2 * (n // 8)]
    one, two = young[: n // 8], young[n // 8:]
    p.loc[one, "spouse"], p.loc[two, "spouse"] = two, one
    draws = int(rng.integers(1, 4))
    base = rng.uniform(500, 2500, (draws, n)) * (rng.random((draws, n)) > rng.choice([0, 0.05, 0.2]))
    reform = base * (1 - rng.uniform(0, 0.2, n)) * (rng.random((draws, n)) > rng.choice([0, 0.03]))
    if rng.random() < 0.4:
        extra = (base == 0) & (rng.random((draws, n)) < 0.3)
        reform = np.where(extra, 800.0, reform)
    return p, base, reform


# ---------------------------------------------------------------- test 4
def source_6(men, women, unknown, get, numbers=None):
    """``get[option]`` has the men, women and all who receive it."""
    people = dict(men=men, women=women, all=men + women + unknown)
    cells = [dict(option=o, row=row, defined=True, unweighted_n=n, unweighted_receiving=get[o][i],
                  weighted_n=float(n), share_percent=(numbers or {}).get((o, row), 7.0 * o + i + 0.0499),
                  design_se=dict(se=o + i / 10 + 0.0049), floor=dict(mean=o / 10 + i + 0.0051))
             for o in (2, 3, 4, 5) for i, (row, n) in enumerate(people.items())]
    counts = {k: dict(unweighted=n, weighted=float(n)) for k, n in people.items()}
    return dict(rows=dict(MS0=dict(tabulation=dict(cells=cells, n_column=counts))))


def expected_6(source):
    tab = source["rows"]["MS0"]["tabulation"]
    n = {k: v["unweighted"] for k, v in tab["n_column"].items()}
    cell = {(c["option"], c["row"]): c for c in tab["cells"]}

    def good(row):
        if n[row] < 100:
            return False
        for o in (2, 3, 4, 5):
            yes = cell[o, row]["unweighted_receiving"]
            if 0 < yes < 10 or 0 < n[row] - yes < 10:
                return False
        return True

    step = [("Men", "men"), ("Women", "women")]
    if n["all"] > n["men"] + n["women"] or not all(good(r) for _, r in step):
        step = [("All", "all")] if good("all") else None
    if step is None:
        return {T6: [dict(group="Sex", not_printed=NO)]}
    return {T6: [dict(group="Sex", rows=[dict(
        label=label, people=to_50(n[row]), source=B,
        results={f"option_{o}": dict(
            percent=once(cell[o, row]["share_percent"], 1),
            design_se=once(cell[o, row]["design_se"]["se"], 2),
            half_sample_gap=once(cell[o, row]["floor"]["mean"], 2)) for o in (3, 2, 5, 4)})
        for label, row in step])]}


# ------------------------------------------------------------- the file
def finish(results, register):
    document = cr.public_document(results, register, registration=dict(pointer=POINTER, commit=COMMIT))
    cr.recount(document, results)
    text = cr.file_text(document)
    cr.check_public(text, register)
    return json.loads(text)


def tables_of(document):
    return {t: e["groups"] for t, e in document["tables"].items()}


def differences(ours, theirs):
    out = []
    if list(ours) != list(theirs):
        out.append(("tables", list(ours), list(theirs)))
    for t in ours:
        for x, y in zip(ours[t], theirs[t], strict=True):
            if json.dumps(x) != json.dumps(y):
                out.append((t, x, y))
    return out


def compare_old(old, new_pop, old_pop, new, was, settings, register):
    """The same averages, fifths and unmerged numbers, in every digit."""
    out = []
    a = cr.Assignments(register, new_pop)
    b = old.Assignments(register, old_pop)
    pool, other = a.pool(), b.pool(old.MAIN)
    if not all(pool[c].equals(other[c]) for c in ("person_id", "weight", "own", "shared", *cr.CASES)):
        out.append("averages")
    if not new_pop.frame.equals(old_pop.frame):
        out.append("frames")
    for table in settings["tables"]:
        x, y = a.assign(table), b.assign(table, old.MAIN)
        for group in cr._groups(register, table):
            for key in cr._rows(register, group):
                if not np.array_equal(x.mask(group, key), y.mask(group, key)):
                    out.append(("rows", table, group, key))
    before = {(k.table, k.group): k for k in was.blocks if k.option == old.MAIN}
    same = 0
    for block in new.blocks:
        theirs = before[block.table, block.breakdown.group].cells
        for cell in block.cells:
            first = [i for i in cell.row.parts if i >= 0]
            if len(first) != 1 or not np.array_equal(cell.mask, theirs[first[0]].mask):
                continue
            mine = [(e.statistic, e.value, e.spread, e.gap) for e in cell.estimates]
            his = [(e.statistic, e.value, e.spread, e.gap) for e in theirs[first[0]].estimates]
            same += 1
            if mine != his:
                out.append(("numbers", block.table, cell.row.label))
    return out, same
