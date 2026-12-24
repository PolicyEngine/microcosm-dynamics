"""new_widow against the law in fractions, and the time for a large table. Everybody is invented."""
import resource
import time
from collections import Counter
from fractions import Fraction as F
from types import SimpleNamespace

import numpy as np
import pandas as pd

from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.engine.rng import ProjectionRNGRegistry
from populace_dynamics.from_2024.widowing import mark_deaths, marriage_step, new_widow
from populace_dynamics.from_2024.yearly_tables import YearlyTables
from populace_dynamics.ss.params import SSAParameters

PARAMS = SSAParameters(nawi={2000: 1.0}, wage_base={1951: 1e9}, pia_factors=(0.9, 0.32, 0.15), fra_months_by_birth_year=[(1900, 780)],
                       early_monthly_rates=(5 / 900, 5 / 1200), early_first_bracket_months=36, pe_us_revision="INVENTED")


def months_to_full_age(born):
    """From 60, for a birthday on 1 July: 65 to 1939, 66 for 1945 to 1956, 67 from 1962, two months a year between."""
    return 60 + 2 * min(max(born - 1939, 0), 6) + 2 * min(max(born - 1956, 0), 6)


def by_law(row):
    cents = {k: F(str(row[k])) for k in ("partner_full_benefit", "partner_claim_factor", "monthly_retirement", "monthly_disability", "monthly_survivors")}
    paid, own = cents["monthly_survivors"], cents["monthly_retirement"] + cents["monthly_disability"]
    if row["age"] < 60:
        return paid, "waiting"
    span = months_to_full_age(row["birth_year"])
    keep = 1 - F(285, 1000) * max(0, span - 12 * (row["age"] - 60)) / span
    full, factor = cents["partner_full_benefit"], cents["partner_claim_factor"]
    amount = full * max(factor, 1) * keep
    if factor < 1:
        amount = min(amount, full * max(factor, F(825, 1000)))
    if amount - own < F(1, 100):
        return paid, "own_is_larger"
    if amount - own - paid < F(1, 100):
        return paid, "earlier_is_larger"
    return amount - own, "started"


rng, seen, worst = np.random.default_rng(20261224), Counter(), 0.0
start = time.perf_counter()
for _ in range(20_000):
    born, year = int(rng.integers(1925, 1975)), int(rng.integers(2025, 2028))
    row = {"age": year - born, "birth_year": born, "late_spouse_person_id": 1, "partner_claim_state": "paid",
           "partner_full_benefit": round(float(rng.uniform(300, 4000)), 2), "partner_claim_factor": float(rng.choice([0.7, 0.75, 0.8, 0.866, 0.95, 1.0, 1.0, 1.08, 1.24, 1.32])),
           "monthly_retirement": round(float(rng.uniform(0, 2500)), 2) * float(rng.random() < 0.5), "monthly_disability": round(float(rng.uniform(0, 1500)), 2) * float(rng.random() < 0.1),
           "monthly_survivors": round(float(rng.uniform(0, 2500)), 2) * float(rng.random() < 0.3)}
    (ours, outcome), (law, right) = new_widow(row, params=PARAMS), by_law(row)
    seen[right] += 1
    worst = max(worst, abs(ours - float(law)))
    assert outcome == right, (row, ours, outcome, float(law), right)
print("20,000 drawn rows against fractions:", dict(seen), "largest difference", worst, "dollars;", round(time.perf_counter() - start, 1), "s")
assert worst < 1e-6

n = 100_000
men = pd.DataFrame({"person_id": np.arange(1, n + 1), "birth_year": rng.integers(1930, 1990, n), "sex": "male"})
women = pd.DataFrame({"person_id": np.arange(n + 1, 2 * n + 1), "birth_year": men["birth_year"] + 2, "sex": "female"})
linked = rng.random(n) < 0.6
gone = ~linked & (rng.random(n) < 0.1)
for one, other in ((men, women), (women, men)):
    one["marital_status"] = np.where(linked | gone, "married", "never_married")
    one["spouse_person_id"] = other["person_id"].astype("Int64").where(linked)
    one["no_link_reason"] = pd.Series(np.where(gone, "separated", None), dtype=object)
frame = pd.concat([men, women], ignore_index=True).assign(year=2024)
frame["age"] = 2024 - frame["birth_year"]
for column in ("partner_died_year", "late_spouse_person_id"):
    frame[column] = pd.array([pd.NA] * len(frame), dtype="Int64")
frame["survivor_outcome"] = pd.Series([None] * len(frame), dtype=object)
tables = YearlyTables.published(SimpleNamespace(wage_base={}, pe_us_revision="none"))
ordinals = {p: i for i, p in enumerate(frame["person_id"].tolist())}
for year in (2025, 2026, 2027):
    chance = tables.death_rates(year, frame["age"].to_numpy(), frame["sex"].to_numpy())
    alive = frame[rng.random(len(frame)) >= chance].reset_index(drop=True)
    context = PeriodContext(year - 2024, year, 0, {}, ProjectionRNGRegistry(0, 3), ordinals)
    start = time.perf_counter()
    marked = mark_deaths(frame, alive, year)
    first = time.perf_counter() - start
    aged = marked.assign(age=marked["age"] + 1, year=year)
    start = time.perf_counter()
    result = marriage_step(aged, context, rng, death_rate=tables.death_rate, partner_age_gap=2).sim_years
    second = time.perf_counter() - start
    unlinked = aged["marital_status"].eq("married") & aged["spouse_person_id"].isna()
    new = result["partner_died_year"].eq(year).fillna(False)
    ages = aged.loc[unlinked, ["age", "sex"]]
    wife = ages["sex"].eq("female")
    expected = tables.death_rates(year, np.clip(ages["age"] - 1 + np.where(wife, 2, -2), 18, 119).to_numpy(np.int64), np.where(wife, "male", "female")).sum()
    drawn = int((new & unlinked).sum())
    print(year, len(aged), "people; new widow(er)s with a link", int((new & ~unlinked).sum()), "without", drawn, "of", int(unlinked.sum()),
          f"where {expected:.1f} are expected; mark_deaths {first:.2f} s, marriage_step {second:.2f} s")
    left = aged["spouse_person_id"].notna() & ~aged["spouse_person_id"].isin(aged["person_id"])
    assert (new & ~unlinked).tolist() == left.tolist() and left.any()
    assert abs(drawn - expected) < 4 * expected**0.5 + 1
    frame = aged.drop(columns=[c for c in result if c not in ("person_id", "year")]).join(result.drop(columns=["person_id", "year"]))
    link = frame.dropna(subset=["spouse_person_id"]).set_index("person_id")["spouse_person_id"]
    assert (link.reindex(link.to_numpy(dtype=np.int64)).to_numpy(dtype=np.int64) == link.index).all()
    assert frame.loc[frame["spouse_person_id"].notna(), "marital_status"].eq("married").all()
    assert (frame["survivor_outcome"].notna() == frame["partner_died_year"].notna()).all()
nobody = frame.iloc[:0]
assert len(mark_deaths(frame, nobody, 2028)) == 0
assert len(marriage_step(nobody, context, rng, death_rate=tables.death_rate, partner_age_gap=2).sim_years) == 0
print("a table that nobody survives in: no row, no error")
print("memory at most", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "MB")
