"""Compares the module with rules written out row by row, on drawn made-up rosters of many column types."""
import random
from fractions import Fraction
import numpy as np, pandas as pd
from populace_dynamics.open_population.coming_of_age import CLOSED, PROCESSES, AdmissionRule, admit, outside_counts
from populace_dynamics.open_population.conventions import ConventionSource, ConventionStatus
from populace_dynamics.engine.entrant_domains import outside_process
from populace_dynamics.joined.run_calendar import JoinedRunError
S = ConventionSource("invented", ConventionStatus.INVENTED)
FIVE = ("marital", "fertility", "disability", "earnings", "claiming")
r = random.Random(1226); wrong = []; tried = [0]
def ask(name, good, seen=""):
    tried[0] += 1
    if not good: wrong.append((name, seen))
def code(f, *a):
    try: f(*a); return "ok"
    except JoinedRunError as e: return e.code
    except Exception as e: return f"BARE {type(e).__name__} {str(e)[:80]}"
def person(i, year):
    kind = r.choice(["incumbent", "maternal_birth", "immigrant_cohort"])
    birth = r.randint(max(1925, year - 105), year); entry = None
    if kind == "maternal_birth": birth = entry = r.randint(2025, year)
    if kind == "immigrant_cohort": entry = r.randint(max(2025, birth), year)
    p = {"person_id": i, "year": year, "birth_year": birth, "age": year - birth, "sex": r.choice(["female", "male"]), "weight": r.choice([0.1, 0.2, 0.7, 1.5, 1e6, 1e-3]), "entry_kind": kind, "entry_year": entry}
    for f in FIVE: p["out_of_domain_" + f] = r.choice([True, True, False]) if kind == "maternal_birth" else r.choice([False] * 5 + [True, None])
    return p
def allowed(p, process, law):
    if law is CLOSED or p["entry_kind"] == "incumbent" or (process == "marital" and p["entry_kind"] != "maternal_birth"): return False
    return p["year"] - p["birth_year"] >= law.age and p["year"] - p["entry_year"] >= law.years_here
KINDS = {"entry_kind": ["object", "category", "string"], "sex": ["object", "category", "string"], "birth_year": ["int64", "Int64", "int16", "object"], "age": ["int64", "Int64", "uint8", "object"], "person_id": ["int64", "Int64", "uint64", "object"], "year": ["int64", "Int64", "int16"], "entry_year": ["Int64", "Int32", "object"], "weight": ["float64", "Float64", "object"]}
for n in range(1500):
    year = r.randint(2025, 2100); people = [person(i, year) for i in r.sample(range(10**6), r.randint(0, 9))]
    laws = {p: r.choice([CLOSED, AdmissionRule(r.randint(25 if p == "earnings" else 0, 70), r.randint(0, 20), S)]) for p in r.sample(PROCESSES, 4)}
    t = pd.DataFrame(people, columns=list(person(0, year)))
    for c, kinds in KINDS.items(): t[c] = t[c].astype("Int64").astype(r.choice(kinds)) if c == "entry_year" else t[c].astype(r.choice(kinds))
    if r.random() < .5: t.index = [r.choice("ab") for _ in people]
    before = t.copy(deep=True); given = dict(laws); out = admit(t, r.choice([year, np.int64(year), np.int16(year)]), laws)
    try: pd.testing.assert_frame_equal(t, before); same = True
    except AssertionError: same = False
    ask("caller's table", same and laws == given)
    for process in PROCESSES:
        want = [allowed(p, process, laws[process]) for p in people]
        ask("let in " + process, out["admitted_" + process].tolist() == want and out["admitted_" + process].dtype == bool, (n, want))
        ask("marker " + process, out["out_of_domain_" + process].tolist() == [bool(p["out_of_domain_" + process]) and not w for p, w in zip(people, want)])
    ask("fertility", out["out_of_domain_fertility"].tolist() == [bool(p["out_of_domain_fertility"]) for p in people])
    again = admit(out, year, laws); ask("twice", again.equals(out))
    # a later year with the same rules never puts anybody out
    if year < 2100:
        later = out.assign(year=year + 1, age=out["age"].astype("int64") + 1); ask("next year", code(admit, later, year + 1, laws) == "ok")
        stricter = {p: CLOSED for p in PROCESSES}; anyone = any(allowed(p, q, laws[q]) for p in people for q in PROCESSES)
        ask("closed later", code(admit, later, year + 1, stricter) == ("LET_IN_AND_OUT_AGAIN" if anyone else "ok"))
    counts = outside_counts(out, year); want = {}
    for p in people:
        for q in PROCESSES:
            if p["entry_kind"] == "incumbent" or (q == "marital" and p["entry_kind"] != "maternal_birth"): continue
            key = (year, q, p["entry_kind"], p["sex"], p["age"], allowed(p, q, laws[q])); a = want.setdefault(key, [0, Fraction(0)]); a[0] += 1; a[1] += Fraction(p["weight"])
    got = {tuple(row[:6]): (row[6], row[7]) for row in counts.itertuples(index=False, name=None)}
    ask("counts", got == {k: (a, float(b)) for k, (a, b) in want.items()} and len(counts) == len(want), (n, got, want))
    mixed = out.iloc[r.sample(range(len(out)), len(out))]; ask("order", outside_counts(mixed, year).equals(counts))
    for q in ("disability", "claiming", "earnings"):
        outside = outside_process(out, q); ask("steps agree " + q, sum(o for o, p in zip(outside, people) if p["entry_kind"] != "incumbent") == counts.loc[(counts["process"] == q) & ~counts["let_in"], "people"].sum())
t = pd.DataFrame([person(1, 2050)]); shut = dict.fromkeys(PROCESSES, CLOSED)
for name, laws, want in (("true as a name", shut | {True: CLOSED}, "UNKNOWN_PROCESS"), ("none as a name", shut | {None: CLOSED}, "UNKNOWN_PROCESS"), ("tuple as a name", shut | {("marital",): CLOSED}, "UNKNOWN_PROCESS"), ("a rule's class", shut | {"marital": AdmissionRule}, "RULE_MISSING"), ("true as a rule", shut | {"marital": True}, "RULE_MISSING"), ("capital", {**shut, "Marital": CLOSED}, "UNKNOWN_PROCESS"), ("a list", list(shut.items()), "RULE_MISSING"), ("a series", pd.Series(shut), "RULE_MISSING"), ("NumPy text as names", {np.str_(k): v for k, v in shut.items()}, "ok")):
    ask(name, code(admit, t, 2050, laws) == want, code(admit, t, 2050, laws))
print("oracle:", tried[0], "comparisons,", len(wrong), "wrong"); print(*[str(w)[:300] for w in wrong[:8]], sep="\n")
