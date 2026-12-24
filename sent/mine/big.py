import sys, time, traceback, random
from collections import Counter
from datetime import date
from functools import partial
import drawn
from drawn import *
from small import PARAMS, row
from law import span, widows
from populace_dynamics.from_2024 import widowing as w
from populace_dynamics.engine.loop import PeriodModules
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.track_b.gross_benefits import (Beneficiary, FamilyKind, HouseholdRecord, InsuredAtDeath, OwnBenefit, OwnBenefitKind, Role, WorkerRecord, YearMonth,
    household_benefits, record_state, widow_reduction_period_months)
bad = 0
def part(name):
    def go(f):
        global bad; t = time.time(); print("---", name)
        try: ok = f()
        except Exception: traceback.print_exc(limit=4); ok = False
        bad += ok is False; print("   =>", "ok" if ok is not False else "NOT OK", round(time.time() - t, 1), "s", flush=True)
    return go

@part("A. 1,500 households, three orders of rows")
def _():
    people, deaths = draw(1500); want, asked = expected(people, deaths); r = random.Random(1); ok = True
    for name, order in [("as drawn", None), ("by number", sorted(range(len(people)), key=lambda i: people[i]["person_id"])), ("shuffled", r.sample(range(len(people)), len(people)))]:
        got, called = actual(people, deaths, w, PARAMS, order=order); d = compare(want, got); ok &= not d and asked == set(called)
        print("  ", name, len(got), "rows, different", len(d), d[:3], "largest gap in dollars", max(abs(want[k][6] - got[k][6]) for k in want), "asked the same", asked == set(called))
    print("  ", Counter(v[5] for v in want.values())); return ok

@part("B. every year of birth 1890-1970, ages 60 and up, five factors")
def _():
    n = worst = 0; spans = [b for b in range(1890, 1971) if widow_reduction_period_months(date(b, 7, 1)) != span(b)]
    for born in range(1905, 1968):
        for y in (2025, 2026, 2027):
            if y - born < 60: continue
            for factor in ("0.7", "0.8", "0.9", "1", "1.24"):
                k = dict(late=1, state="paid", full=F(173337, 100), factor=F(factor), born=born, age=y - born, own=F(0), earlier=F(0))
                got, said = w.new_widow(row(k), params=PARAMS); worst = max(worst, abs(got - float(widows(k["full"], k["factor"], born, y - born)))); n += 1; assert said == "started"
    print("  ", n, "rows, worst", worst, "spans that differ", spans); return worst < 1e-8 and not spans

def pay(f, y):
    f = f.copy(); f[["monthly_retirement", "monthly_disability", "monthly_survivors", "full_benefit", "partner_full_benefit"]] *= 1 + float(RISES[y - 1])
    for i in f.index[f["survivor_outcome"].isin(OPEN)]:
        amount, said = w.new_widow(f.loc[i], params=PARAMS); f.at[i, "monthly_survivors"] = amount; f.at[i, "survivor_outcome"] = said
    return f

def gate(people, deaths, rate, luck):
    def die(f, context, rng):
        left = f[~f["person_id"].isin(deaths[context.year])].reset_index(drop=True); return w.mark_deaths(f, left, context.year)
    def marry(f, context, rng):
        for i in f["person_id"]: luck[int(i), context.year] = context.person_generator("marital_core", int(i)).random()
        return w.marriage_step(f, context, rng, death_rate=rate, partner_age_gap=GAP)
    def copy(f, context, marital, rng):
        s = marital.sim_years.set_index("person_id").loc[f["person_id"]]; return f.assign(**{c: s[c].set_axis(f.index) for c in COUPLE})
    idle = lambda f, *_: f
    m = PeriodModules(mortality=die, aging=advance_age, marital_core=marry, fertility=copy, disability=idle, earnings=idle, claiming=lambda f, c, *_: pay(f, c.year), household_composition=lambda f, *_: partners(f.copy()))
    slices = run_gate(partners(table(people)), m, GateRunRequest(horizon=2027, draw_index=1, start_year=2024)).projection.slices
    no = lambda x: None if pd.isna(x) else x
    return {(r.person_id, r.year): (r.marital_status, no(r.spouse_person_id), no(r.no_link_reason), no(r.partner_died_year), no(r.late_spouse_person_id), no(r.survivor_outcome), r.monthly_survivors) for s in slices[1:] for r in s.itertuples()}

class Luck:
    def __init__(self, x): self.x = x
    def random(self): return self.x

@part("C. 600 households in the project's own loop, with its own draws and the published chances")
def _():
    from populace_dynamics.from_2024.yearly_tables import YearlyTables
    tables = YearlyTables.published(PARAMS); people, deaths = draw(600); luck = {}; got = gate(people, deaths, tables.death_rate, luck)
    keep = drawn.stream, drawn.chance; drawn.stream, drawn.chance = (lambda i, y: Luck(luck[i, y])), tables.death_rate
    try: want, _ = expected(people, deaths)
    finally: drawn.stream, drawn.chance = keep
    d = compare(want, got); print("  ", len(got), "rows, different", len(d), d[:3]); 
    ends = [(y, a, s, tables.death_rate(y, a, s)) for y in (2025, 2027) for a in (18, 119) for s in ("female", "male")]; print("  ", ends)
    big = max(p["person_id"] for p in people) + 1; extra = dict(people[0], person_id=big, household_id=10**6, status="married", spouse=None, reason="separated", partner=None)
    more = gate(people + [extra], deaths, tables.death_rate, {}); same = {k: v for k, v in more.items() if k[0] != big} == got
    low = gate(people + [dict(extra, person_id=0)], deaths, tables.death_rate, {}); moved = sum(low[k] != v for k, v in got.items())
    print("   one more person with the highest number: nobody else changes:", same, "| with the lowest number: rows of others that change:", moved); return not d and same

@part("D. household_benefits, November 2027, 400 drawn widow(er)s, half with an own benefit")
def _():
    r = random.Random(7); gaps, dec, n, refused = [], [], 0, Counter(); tenth = lambda x: F(int(x * 10), 10)
    while n < 400:
        born, died, his = r.randint(1932, 1965), r.choice([2025, 2026, 2027]), r.randint(1932, 1961); full = F(r.randint(800, 3500)); factor = F(r.choice([70, 75, 80, 90, 95, 100, 100, 108, 124]), 100); own = F(r.randint(200, 1500)) if r.random() < .5 else F(0)
        k = None
        for y in range(died, 2028):
            up = F(1)
            for q in range(2024, y): up *= 1 + RISES[q]
            k = dict(late=1, state="paid", full=full * up, factor=factor, born=born, age=y - born, own=own * up, earlier=F(0)); got, said = w.new_widow(row(k), params=PARAMS)
            if answer(**k)[1] == "started": break
        if answer(**k)[1] != "started": assert said != "started"; continue
        for q in range(y, 2027): got *= 1 + float(RISES[q])
        n += 1; up = F(1)
        for q in range(2024, 2027): up *= 1 + RISES[q]
        rec = dict(kind=FamilyKind.SURVIVOR, eligibility_year=2024, eligibility_pia=full, cola_percents=tuple(100 * RISES[q] for q in (2024, 2025, 2026)), worker_birth_year=his, insured_at_death=InsuredAtDeath.FULLY)
        state = record_state(WorkerRecord(**rec), PARAMS); paid = tenth(state.pia * factor)
        if factor < 1: state = record_state(WorkerRecord(**rec, rib_lim_benefit=paid), PARAMS)
        s = span(born); mine = OwnBenefit(OwnBenefitKind.OLD_AGE, tenth(own * up), birth_year=born) if own else None
        b = Beneficiary(beneficiary_id="w", role=Role.WIDOW, reduction_months=max(0, s - 12 * (y - born - 60)), reduction_period_months=s, birth_year=born, original_benefit_basis=paid if factor > 1 else None, own_benefit=mine)
        try: out = household_benefits({"h": HouseholdRecord("he", state, (b,))}, payment_month=YearMonth(2027, 11), params=PARAMS)
        except Exception as e: refused[type(e).__name__ + str(e)[:80]] += 1; continue
        gaps.append((abs(float(out.records["h"].beneficiaries[0].auxiliary_payable) - got), born, died, y, float(full), float(factor), float(own)))
    print("  ", len(gaps), "compared, refused", dict(refused), "largest three gaps", sorted(gaps)[-3:]); return len(gaps) > 200 and max(gaps)[0] < 0.5

@part("E. edges: big numbers, repeated index labels, nobody, a stand-alone row, types")
def _():
    a, b = 2**53 + 1, 2**53 + 2; base = dict(draw(1)[0][0], full=F(1000), factor=F(1), ret=F(1000), dis=F(0), state="paid", sur=F(0), birth_year=1950, reason=None, status="married", partner=None)
    P = lambda i, j, sex, **k: dict(base, person_id=i, spouse=j, sex=sex, **k)
    f = partners(table([P(a, 11, "male"), P(11, a, "female"), P(b, 12, "male"), P(12, b, "female")])); g = f[f["person_id"] != a].copy(); g.index = [0, 0, 0]
    m = w.mark_deaths(f, g, 2025); print("   marked:", dict(zip(m["person_id"], m["partner_died_year"]))); m["age"] += 1; m["year"] = 2025
    ctx = SimpleNamespace(year=2025, person_generator=lambda mod, i: stream(i, 2025)); step = lambda x, rate=lambda *_: 0.0, **k: w.marriage_step(x, ctx, None, death_rate=rate, partner_age_gap=k.get("gap", 2)).sim_years
    s = step(m); print(s.to_string()); ok = s["marital_status"].tolist() == ["widowed", "married", "married"] and s["late_spouse_person_id"].tolist()[0] == a
    ok &= (s.dtypes == m[s.columns].dtypes).all(); print("   nobody:", step(m[:0]).shape, "| types kept:", (s.dtypes == m[s.columns].dtypes).all())
    for name, change in [("own amount missing", dict(monthly_retirement=np.nan)), ("earlier amount missing", dict(monthly_survivors=np.nan)), ("factor missing", dict(partner_claim_factor=np.nan)), ("state None", dict(partner_claim_state=None)), ("state NaN", dict(partner_claim_state=np.nan)),
                         ("full 0", dict(partner_full_benefit=0.0)), ("no link, None", dict(late_spouse_person_id=None)), ("no link, NaN", dict(late_spouse_person_id=np.nan)), ("late spouse number 0", dict(late_spouse_person_id=0)), ("59", dict(age=59, birth_year=1966)), ("60", dict(age=60, birth_year=1965))]:
        k = row(dict(late=1, state="paid", full=F(1000), factor=F(1), born=1950, age=75, own=F(0), earlier=F(100)))
        for c, v in change.items(): k[c] = v
        try: print("  ", name, "->", w.new_widow(k, params=PARAMS))
        except Exception as e: print("  ", name, "->", type(e).__name__, e)
    one = table([dict(base, person_id=5, spouse=None, sex="female", reason="separated")]); one["age"] += 1; one["year"] = 2025
    for gap in (0, -4, np.int64(2), 2.5):
        seen = []; r = step(one, lambda *c: seen.append(c) or 1.0, gap=gap); print("   gap", gap, "asked", seen, r["marital_status"].tolist())
    return ok

@part("F. two events in one year")
def _():
    for name, own_r, own_d in [("conversion in the year of the death: own amount as disability", 0, 900), ("the same as retirement", 900, 0)]:
        k = row(dict(late=1, state="paid", full=F(1500), factor=F(1), born=1959, age=66, own=F(0), earlier=F(0))); k["monthly_retirement"], k["monthly_disability"] = float(own_r), float(own_d); print("  ", name, w.new_widow(k, params=PARAMS))
    k = dict(late=1, state="paid", full=F(1500), factor=F(1), born=1965, age=60, own=F(0), earlier=F(0)); print("   60 in the year of the death", w.new_widow(row(k), params=PARAMS), float(answer(**k)[0]))

@part("G. time: 100,000 people without a link, one year, and 20,000 new_widow rows")
def _():
    r = np.random.default_rng(1); n = 100_000; f = pd.DataFrame(dict(person_id=np.arange(n), year=2025, age=r.integers(20, 90, n), sex=np.where(r.random(n) < .5, "male", "female"), marital_status="married", no_link_reason="separated", survivor_outcome=None))
    for c in ("spouse_person_id", "partner_died_year", "late_spouse_person_id"): f[c] = pd.array([None] * n, dtype="Int64")
    t = time.time(); s = w.marriage_step(f, SimpleNamespace(year=2025, person_generator=lambda m, i: stream(i, 2025)), None, death_rate=lambda *_: .1, partner_age_gap=2).sim_years; print("   step", round(time.time() - t, 1), "s, widowed", s["marital_status"].eq("widowed").mean())
    k = row(dict(late=1, state="paid", full=F(1500), factor=F(1), born=1965, age=60, own=F(0), earlier=F(0))); t = time.time()
    for _ in range(20000): w.new_widow(k, params=PARAMS)
    print("   20,000 answers", round(time.time() - t, 1), "s")
print(bad, "parts not ok"); sys.exit(bool(bad))
