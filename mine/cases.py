"""Compare the module with plain Python that shares no code with it."""
import hashlib, random, traceback
from calendar import monthrange
from collections import Counter
from datetime import date, timedelta
from fractions import Fraction as F
import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal
import tests.open_population.test_origins as T
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.yearly_table import ROSTER, WORDS, check_year
from populace_dynamics.open_population import origins as O

def h(kind, p, seed=10, draw=0):
    s = f"{seed}.{draw}" if draw else str(seed)
    return int.from_bytes(hashlib.sha256(f"joined_run|{s}|{kind}|{p}".encode()).digest()[:8], "big")
def val(x): return None if pd.isna(x) else x
def rows(t): return {r["person_id"]: {k: val(v) for k, v in r.items()} for r in t.astype("object").to_dict("records")}
bad = Counter(); done = Counter()
def same(what, a, b):
    done[what] += 1
    if a != b:
        bad[what] += 1
        if bad[what] < 4: print("DIFFERS", what, a, b)
def code(what, wanted, f, *a, **k):
    done["refusals"] += 1
    try: f(*a, **k); got = "taken"
    except JoinedRunError as e: got = str(e).split(":")[0].split()[0]; got = getattr(e, "code", got)
    except Exception as e: got = "BARE " + type(e).__name__ + " " + str(e)[:80]
    if got != wanted: print("ODD", what, "->", got, "wanted", wanted)

def want_births(people, step, shares, to, draw=0):
    """people: id -> (age, sex, home, p1, p2)"""
    out, rule = {}, {}
    for w, (age, sex, home, *_) in people.items():
        if sex == "male" or age >= 50: out[w] = None; continue
        n = sum(1 for c, v in people.items() if w in v[3:] and (c, w) not in step)
        if age < 15: out[w] = 0; continue
        poss = any(v[2] == home and v[0] < 18 and 15 <= age - v[0] <= 49 and (c, w) not in step
                   and all(p is None or (c, p) in step for p in v[3:]) for c, v in people.items())
        if age <= to and not poss: out[w] = n; rule[w] = "counted"; continue
        rule[w] = "drawn_older" if age > to else "drawn_possible_child"
        left = {k: s for k, s in sorted(shares.items()) if k >= n and s > 0}
        out[w] = n; u, run = F(h("births_so_far", w, draw=draw), 2**64), F(0)
        for k, s in left.items():
            run += s / sum(left.values())
            if run > u: out[w] = k; break
    return out, rule

for number in range(400):
    r = random.Random(9000 + number)
    people, step = {}, set()
    for home in range(1, r.randrange(2, 8)):
        ids = []
        for _ in range(r.randrange(1, 7)):
            p = r.randrange(1, 10**6)
            if p in people: continue
            parents = [r.choice([None, None, *ids, 999_999_999]) for _ in range(2)]
            people[p] = (r.randrange(0, 62), r.choice(["male", "female", "female"]), home, *parents)
            ids.append(p)
            for q in set(parents) - {None}:
                if r.random() < .25: step.add((p, q))
    parts = [r.randrange(0, 5) for _ in range(r.randrange(1, 6))]
    if not sum(parts): parts[0] = 1
    shares = {k + r.randrange(2): F(x, sum(parts)) for k, x in zip(range(0, 20, 2), parts)}
    to = r.randrange(15, 50)
    table = T.roster(2024, *((p, {"birth_year": 2024 - v[0], "sex": v[1], "household_id": v[2], "parent_person_id": v[3],
        "second_parent_person_id": v[4], "weight": r.random() * 1000 + 1}) for p, v in people.items()), groups=("core", "marriage", "parents"))
    wide = table.astype({"person_id": "Int64", "household_id": "Int64", "age": "Int64"}) if number % 2 else table
    found = O.births_so_far(wide, O.BirthsRule(to, shares, T.SOURCE), step_pairs=T.pairs(*step), seed=10, draw=number % 3)
    right, rule = want_births(people, step, shares, to, draw=number % 3)
    same("births", T.parities(found.table), right)
    counts = {x.word: x.people for x in found.counts.itertuples()}
    for word in ("counted", "drawn_older", "drawn_possible_child"): same("births counts", counts[word], sum(v == word for v in rule.values()))
    w = dict(zip(table["person_id"], table["weight"]))
    weights = {x.word: x.weight for x in found.counts.itertuples()}
    for word in ("counted", "drawn_older"): same("births weights", round(weights[word], 6), round(sum(w[p] for p, v in rule.items() if v == word), 6))

# The start
for number in range(300):
    r = random.Random(500 + number)
    ids = r.sample(range(1, 10**6), r.randrange(1, 12))
    born = {p: r.randrange(1935, 2025) for p in ids}
    lists = O.CodeLists({1: True, 2: False}, {1: "citizen_by_birth", 2: "naturalized", 3: "not_a_citizen", 4: "unknown"},
        {0: None, **{k: (a := r.randrange(1900, 2025), a + r.randrange(0, 40)) for k in range(1, 6)}}, {k: f"race {k}" for k in range(3)}, T.SOURCE)
    rec = []
    for p in [*ids, 5_000_000]:
        away = r.random() < .6
        rec.append({"person_id": p, "cps_nativity_code": 1 if away else 2, "cps_citizenship_code": r.choice([1, 2, 3, 4] if away else [1, 4]),
            "cps_year_of_entry_code": r.randrange(1 if away else 0, 6), "cps_educational_attainment": r.choice([None, "a", "b"]), "race_code": r.choice([None, 0, 1, 2])})
    r.shuffle(rec)
    codes = pd.DataFrame(rec); codes["race_code"] = codes["race_code"].astype("Int64")
    if number % 3 == 0: codes["cps_educational_attainment"] = codes["cps_educational_attainment"].astype("string")
    if number % 3 == 1: codes["cps_educational_attainment"] = codes["cps_educational_attainment"].astype("str")
    table = T.core(*born.items())
    got = O.origins_2024(table, codes, lists, span_rule="even", education_from=25, seed=10)
    by = {x["person_id"]: x for x in rec}; early = drawn = 0
    for p, row in rows(got.table).items():
        x, span = by[p], lists.entry_years[by[p]["cps_year_of_entry_code"]]
        entry = None
        if span:
            left = [y for y in range(span[0], span[1] + 1) if born[p] <= y <= 2024]
            entry = left[h("entry_year", p) * len(left) // 2**64] if left else born[p]
            early += not left; drawn += len(left) > 1
        edu = x["cps_educational_attainment"]
        same("start", (row["foreign_born"], row["entry_year"], row["citizenship"], row["education"], row["race_hispanic_origin"], row["stratum"], row["parity"]),
            (x["cps_nativity_code"] == 1, entry, lists.citizenship[x["cps_citizenship_code"]], "unknown" if edu is None or 2024 - born[p] < 25 else edu,
             "unknown" if x["race_code"] is None else f"race {x['race_code']}", "household", None))
    c = {x.word: x.people for x in got.counts.itertuples()}
    same("start counts", (c["entry_before_birth"], c["entry_drawn"]), (early, drawn))
    check_year(got.table, 2024, groups=("core", "origins"))

# Births of a year
for number in range(60):
    r = random.Random(70 + number); year = r.randrange(2025, 2100)
    mothers = r.sample(range(1, 5000), r.randrange(1, 8))
    first = T.roster(year, *((m, {"birth_year": year - r.randrange(15, 50), "race_hispanic_origin": r.choice("abc"), "stratum": r.choice("xyz"), "parity": r.randrange(4)}) for m in mothers))
    some = r.sample(mothers, r.randrange(1, len(mothers) + 1))
    frame = T.packet(first, *sorted(some), first=9000).sample(frac=1, random_state=number)
    kids = dict(zip(frame["person_id"].tolist(), frame["birth_year"].tolist()))
    months = {np.int64(k): 12 * year + r.randrange(12) for k, y in kids.items() if y == year}
    got = O.newborn_facts(frame, months, groups=tuple(ROSTER), seed=10)
    table = got.table[list(T.kinds())]; check_year(table, year, groups=tuple(ROSTER)); all_ = rows(table); before = rows(frame)
    for k, m in months.items():
        row, mum = all_[int(k)], all_[before[int(k)]["parent_person_id"]]
        size = monthrange(year, m % 12 + 1)[1]
        same("births of a year", [row[n] for n in ("birth_month", "birth_day", "entry_year", "citizenship", "race_hispanic_origin", "stratum", "claimed", "foreign_born", "weight", "household_id", "parity", "education")],
            [m % 12 + 1, 1 + h("birth_day", int(k)) * size // 2**64, year, "citizen_by_birth", mum["race_hispanic_origin"], mum["stratum"], False, False, before[int(k)]["weight"], before[int(k)]["household_id"], before[int(k)]["parity"], "unknown"])
    for m in mothers: same("mothers stay", all_[m], rows(first)[m])

# Arrivals of each status pass the checks of the year
for number in range(40):
    r = random.Random(number); n = 6; year = r.randrange(2026, 2060)
    status = [r.choice(WORDS["roster"]["marital_status"]) for _ in range(n)]
    donors = [{"entry_age": r.randrange(0, 80), "is_female": r.random() < .5, "prcitshp": r.choice([1, 4, 5, 9])} for _ in range(n)]
    plan = T.cohort(*donors, year=year, marital_status=status); log = {}
    out = T.facts(plan, log=log, draw=number % 2); f = out.frames[year]
    base = T.roster(year, (1, {})); frame = pd.concat([base, f.assign(year=year, age=year - f["birth_year"])], ignore_index=True)
    try: check_year(O.newborn_facts(frame, {}, groups=tuple(ROSTER), seed=10).table[list(T.kinds())], year, groups=tuple(ROSTER))
    except Exception as e: print("ARRIVALS", set(status), e); bad["arrivals"] += 1
    for p, row in rows(f).items():
        d = date(row["birth_year"], 1, 1); size = (date(row["birth_year"] + 1, 1, 1) - d).days
        d += timedelta(days=h("birth_date", p, draw=number % 2) * size // 2**64)
        age = row["age"]
        right, _ = want_births({p: (age, row["sex"], 1, None, None)}, set(), T.RULE.shares, 40, draw=number % 2)
        same("arrivals", (row["birth_month"], row["birth_day"], row["parity"], row["no_link_reason"], row["entry_year"]),
            (d.month, d.day, right[p], "spouse_absent" if row["marital_status"] == "married" else None, year))

# Odd inputs
frame = T.packet(T.next_year(T.roster(2025, *T.HOME)), 4); ask = lambda f=frame, m={100: 24316}, **k: O.newborn_facts(f, m, **({"groups": tuple(ROSTER), "seed": 10} | k))
code("month as np.bool_", "NOT_A_WHOLE_NUMBER", ask, m={100: np.True_})
code("child id True", "NOT_A_WHOLE_NUMBER", ask, m={True: 24316})
code("child id np.uint8 of another", "NEWBORN_NOT_LISTED", ask, m={np.uint8(100): 24316, 7: 24316})
code("float weight id", "WRONG_COLUMNS", ask, f=frame.astype({"person_id": "float64"}))
code("mother text", "NOT_A_WHOLE_NUMBER", ask, f=frame.assign(parent_person_id=frame["parent_person_id"].astype("object").map(lambda x: x if pd.isna(x) else str(x))))
code("groups None", "GROUP_WITHOUT_CELLS", ask, groups=None)
code("groups with None", "GROUP_WITHOUT_CELLS", ask, groups=(None,))
code("groups with a list", "GROUP_WITHOUT_CELLS", ask, groups=(["pay"],))
code("groups a generator", "taken", ask, groups=(g for g in ROSTER))
code("months a Series", "NOT_A_MAPPING", ask, m=pd.Series({100: 24316}))
code("year missing", "CELL_MISSING", ask, f=frame.assign(year=pd.array([None] * len(frame), dtype="Int64")))
code("birth year missing of a mother", "CELL_MISSING", ask, f=frame.assign(birth_year=frame["birth_year"].astype("Int64").mask(frame["person_id"] == 4)))
code("birth year missing of the child", "NEWBORN_NOT_LISTED", ask, f=frame.assign(birth_year=frame["birth_year"].astype("Int64").mask(frame["person_id"] == 100)))
code("id missing", "NOT_A_WHOLE_NUMBER", ask, f=frame.assign(person_id=frame["person_id"].astype("Int64").mask(frame["person_id"] == 8)))
code("mother herself the child", "taken", ask, f=frame.assign(parent_person_id=frame["parent_person_id"].mask(frame["person_id"] == 100, 100)))
code("a column twice", "WRONG_COLUMNS", ask, f=pd.concat([frame, frame[["age"]]], axis=1))
code("columns in two levels", "WRONG_COLUMNS", ask, f=pd.DataFrame({("a", "b"): [1]}))
t = T.family(*T.WOMEN)
code("sex None", "BAD_WORD", T.had, t.assign(sex=None)); code("sex NaN", "BAD_WORD", T.had, t.assign(sex=t["sex"].astype("string").mask(t["person_id"] == 10)))
code("age missing", "CELL_MISSING", T.had, t.assign(age=t["age"].astype("Int64").mask(t["person_id"] == 10)))
code("parents as floats", "NOT_A_WHOLE_NUMBER", T.had, t.assign(parent_person_id=t["parent_person_id"].astype("float64")))
code("no parents known, floats", "taken", T.had, t.assign(parent_person_id=np.nan))
code("home as true/false", "WRONG_COLUMNS", T.had, t.assign(household_id=True))
code("rule a dict", "WRONG_ARGUMENT", T.had, t, {})
code("weight none", "BAD_WEIGHT", T.had, t.assign(weight=np.inf))
code("age negative", "WRONG_AGE", T.had, t.assign(age=-1))
s, c = T.core((1, 1980)), T.persons([1])
code("nativity Int64", "WRONG_COLUMNS", T.started, s, c.astype({"cps_nativity_code": "Int64"}))
code("race code as float", "WRONG_COLUMNS", T.started, s, c.assign(race_code=1.0))
code("education a number", "WRONG_COLUMNS", T.started, s, c.assign(cps_educational_attainment=5))
code("education list", "BAD_WORD", T.started, s, c.assign(cps_educational_attainment=pd.Series([["a"]], dtype="object")))
code("span rule np.str_", "taken", T.started, s, c, span_rule=np.str_("even"))
code("education_from True", "NOT_A_WHOLE_NUMBER", T.started, s, c, education_from=True)
code("span with True", "NOT_A_WHOLE_NUMBER", O.CodeLists, {1: True}, {1: "unknown"}, {1: (True, 2000)}, {}, T.SOURCE)
code("span NaN", "BAD_CODE_LIST", O.CodeLists, {1: True}, {1: "unknown"}, {1: np.nan}, {}, T.SOURCE)
code("flag NA", "BAD_CODE_LIST", O.CodeLists, {1: pd.NA}, {1: "unknown"}, {}, {}, T.SOURCE)
code("word NA", "BAD_CODE_LIST", O.CodeLists, {1: True}, {1: pd.NA}, {}, {}, T.SOURCE)
code("share NA", "NOT_A_NUMBER", O.BirthsRule, 40, {0: pd.NA}, T.SOURCE)
code("empty cohort", "taken", lambda: T.facts(O.EntrantSchedule(frames={2027: T.cohort().frames[2027][:0]}, alignment={}, provenance={})))
code("no cohort", "taken", lambda: T.facts(O.EntrantSchedule(frames={}, alignment={}, provenance={})))
code("cohort key True", "NOT_A_WHOLE_NUMBER", lambda: O.arrival_facts(O.EntrantSchedule(frames={True: T.cohort().frames[2027]}, alignment={}, provenance={}), T.LISTS, T.RULE, step_pairs=T.pairs(), groups=(), seed=10))
code("spouse id True", "NOT_A_WHOLE_NUMBER", T.facts, T.cohort(spouse_person_id=pd.Series([True], dtype="object")))
code("citizenship missing", "CODE_NOT_LISTED", T.facts, T.cohort(donor_prcitshp=pd.array([None], dtype="Int64")))
# Two calls with the same inputs, and what the caller changes afterwards
plan = T.cohort(); one, two = T.facts(plan), T.facts(plan)
assert_frame_equal(one.frames[2027], two.frames[2027])
raw = O.arrival_facts(plan, T.LISTS, T.RULE, step_pairs=T.pairs(), groups=(), seed=10)
raw.frames[2027].loc[:, "birth_year"] = 1; raw.provenance["x"] = 1; raw.alignment[2027]["x"] = 1
same("inputs apart", (plan.frames[2027]["birth_year"].tolist(), "x" in plan.provenance, "x" in plan.alignment[2027]), ([1986], False, False))
print("done", dict(done)); print("WRONG", dict(bad))
