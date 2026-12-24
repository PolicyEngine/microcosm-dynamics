"""Many invented households from 2024 to 2027 with the published figures.

Usage: big.py HOUSEHOLDS SEED [mixed]. It checks the identity between years with
its own arithmetic, and compares the deaths with the published chances. The
invented file pays disability benefits only from 25 to 61 and dependents'
amounts only to children. "mixed" makes half the retired workers of 62 to 66
disabled, and gives half the partner's full benefit to unpaid spouses.
"""
import collections
import resource
import sys
import time
import warnings
from functools import partial
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, "tests/from_2024")
from from_2024_figures import todays_law

from populace_dynamics.engine.di_entitlement_rates import load_di_entitlement_rates
from populace_dynamics.from_2024.deaths import death_step
from populace_dynamics.from_2024.in_payment import pay
from populace_dynamics.from_2024.runner import run
from populace_dynamics.from_2024.start_invented import invented_start
from populace_dynamics.from_2024.widowing import mark_deaths, marriage_step, new_widow
from populace_dynamics.from_2024.yearly_tables import YearlyTables

clock, spent = time.perf_counter, collections.Counter()


def note(what, since):
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6
    print(f"{what}: {clock() - since:.1f} s, peak memory so far {peak:.2f} GB", flush=True)


def timed(name, step):
    def call(*args, **figures):
        since = clock()
        try:
            return step(*args, **figures)
        finally:
            spent[name] += clock() - since

    return call


def mixed(first, seed):
    out, rng = first.copy(), np.random.default_rng(seed)
    pick = out["worker_type"].eq("retired_worker") & out["age"].between(62, 66) & (rng.random(len(out)) < 0.5)
    paid = out.loc[pick, "monthly_retirement"]
    out.loc[pick, "monthly_disability"] = paid
    out.loc[pick, "full_benefit"] = paid
    out.loc[pick, "monthly_retirement"] = 0.0
    out.loc[pick, "claim_factor"] = 1.0
    out.loc[pick, "worker_type"] = "disabled_worker"
    out.loc[pick, "first_paid_year"] = None
    out.loc[pick, ["di_entitled", "reports_disability"]] = True
    full = out.set_index("person_id")["full_benefit"]
    half = out["spouse_person_id"].astype("float64").map(full).fillna(0) / 2
    amounts = [c for c in out if c.startswith("monthly_")]
    gets = out[amounts].sum(axis=1).eq(0) & half.gt(0)
    young = out[out["age"] < 16].sort_values(["age", "person_id"]).drop_duplicates("household_id").set_index("household_id")["person_id"]
    child = out["household_id"].map(young).astype("Int64")
    carer = gets & out["age"].lt(62) & child.notna()
    out.loc[gets, "monthly_dependents"] = half[gets]
    out.loc[gets, "family_role"] = "adult"
    out.loc[carer, "family_role"] = "carer"
    out.loc[carer, "care_child_person_id"] = child[carer]
    print("made disabled", int(pick.sum()), "| paid as spouses", int(gets.sum()), "| of them carers", int(carer.sum()))
    return out


number, seed = int(sys.argv[1]), int(sys.argv[2])
since = clock()
law, rates = todays_law(), load_di_entitlement_rates()
first, dropped = invented_start(number, seed, law)
if sys.argv[3:] == ["mixed"]:
    first = mixed(first, seed)
note(f"{number} households, {len(first)} people: the first table", since)
tables = YearlyTables.published(SimpleNamespace(wage_base={}, pe_us_revision="none"))
print("increases", [tables.increase(y) for y in (2024, 2025, 2026)])
deaths, cells = {}, {}
since = clock()
with warnings.catch_warnings(record=True) as seen:
    warnings.simplefilter("always")
    done = run(
        first, tables=tables,
        death_step=partial(death_step, tables=tables, rates=rates, death_log=deaths, cell_log=cells),
        mark_deaths=timed("marks", mark_deaths), marriage_step=timed("marriage", marriage_step),
        pay=timed("pay, with new_widow", pay), new_widow=timed("new_widow", new_widow),
        params=law, di_rates=rates, seed=seed, links_dropped=dropped,
    )
note("the run to 2027", since)
print({name: round(seconds, 1) for name, seconds in spent.items()})
for text, times in collections.Counter(f"{w.category.__name__}: {str(w.message)[:150]}" for w in seen).items():
    print("warning,", times, "times:", text)
KINDS = ("retirement", "disability", "survivors", "dependents")
SAME = "household_id birth_year sex weight earnings reports_disability source_year two_benefits_possible support_clone_index".split()
bad = 0
for year, rise in ((2025, 0.025), (2026, 0.028), (2027, 0.036)):
    last, now, listed = (t.set_index("person_id") for t in (done.tables[year - 1], done.tables[year], done.changes[year]))
    gone = last.index.difference(now.index)
    faults = {
        "added": len(now.index.difference(last.index)),
        "gone and not logged as dead": len(gone.symmetric_difference(deaths[year]["person_id"])),
    }
    last = last.loc[now.index]
    faults["another cell that is constant"] = sum(int((now[c] != last[c]).sum()) for c in SAME)
    faults["age"] = int((now["age"] != last["age"] + 1).sum())
    compared = 0
    for kind in KINDS:
        raised = last[f"monthly_{kind}"] * (1 + rise)
        rows = listed[listed["kind"] == kind]
        faults[f"{kind} listed twice"] = int(rows.index.duplicated().sum())
        told = now.index.isin(rows.index)
        off = (now[f"monthly_{kind}"] - raised).abs() > 1e-6
        faults[f"{kind} off and not listed"] = int((off & ~told).sum())
        faults[f"{kind} listed and not off"] = int((~off & told).sum())
        faults[f"{kind} other amounts in the list"] = int(((rows["after"] - now.loc[rows.index, f"monthly_{kind}"]).abs() > 1e-6).sum() + ((rows["before"] - raised[rows.index]).abs() > 1e-6).sum())
        compared += len(now)
    late = now["late_spouse_person_id"].notna()
    full = last["partner_full_benefit"] * (1 + rise)
    faults["a late spouse's record"] = int(((now["partner_full_benefit"] - full).abs() > 1e-6)[late].sum())
    faults["a late spouse's record that came or went"] = int((now["partner_full_benefit"].isna() != full.isna())[late].sum())
    wrong = {k: v for k, v in faults.items() if v}
    bad += len(wrong)
    print(f"{year}: {len(now)} people, {len(gone)} died, {compared} amounts compared, {len(listed)} changes, {int(late.sum())} with a late spouse; faults: {wrong or 'none'}")
    # Deaths: people by the published chance of their age and sex.
    before = done.tables[year - 1]
    chance = tables.death_rates(year, before["age"].to_numpy(), before["sex"].to_numpy())
    over = float(cells[year]["unmatched_deaths"].sum())
    want, spread = chance.sum(), np.sqrt((chance * (1 - chance)).sum())
    print(f"   deaths expected {want:.0f}, drawn {len(gone)}, {(len(gone) - want) / spread:+.2f} standard errors; cells out of balance {int((cells[year]['unmatched_deaths'].abs() > 1e-9 * cells[year]['weight']).sum())} of {len(cells[year])}, weighted deaths too many there {over:,.0f} of {float(cells[year]['expected_deaths_population_model'].sum()):,.0f}")
    print("  ", {f"{k}, {r}": n for (k, r), n in listed.groupby(["kind", "reason"]).size().items()})
    w = now["weight"]
    print("   weighted dollars a month, billions:", {k: round(float((w * now[f"monthly_{k}"]).sum()) / 1e9, 3) for k in KINDS}, "outcomes", now["survivor_outcome"].value_counts().to_dict())
size = sum(int(t.memory_usage(deep=True).sum()) for t in done.tables.values())
print(f"the four tables together: {size / 1e9:.2f} GB; faults in all: {bad}")
sys.exit(bool(bad))
