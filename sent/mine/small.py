import time; t = time.time()
from drawn import *
from ten import TEN
from populace_dynamics.from_2024 import widowing as w
from populace_dynamics.ss.params import SSAParameters
PARAMS = SSAParameters(nawi={y: 2800 * 1.04 ** (y - 1951) for y in range(1951, 2061)}, wage_base={1951: 1e9}, pia_factors=(0.9, 0.32, 0.15),
    fra_months_by_birth_year=[(1900, 780), (1943, 792), (1960, 804)], early_monthly_rates=(5 / 900, 5 / 1200), early_first_bracket_months=36,
    delayed_credit_by_birth_year=[(1900, 0.08)], pe_us_revision="INVENTED")
def row(k):
    return pd.Series(dict(age=k["age"], birth_year=k["born"], monthly_retirement=float(k["own"]), monthly_disability=0.0, monthly_survivors=float(k["earlier"]), late_spouse_person_id=k["late"] or pd.NA,
        partner_claim_state=k["state"], partner_full_benefit=np.nan if k["full"] is None else float(k["full"]), partner_claim_factor=np.nan if k["factor"] is None else float(k["factor"])))
if __name__ == "__main__":
    print("imports", round(time.time() - t, 2))
    for name, want, outcome, k in TEN:
        got, said = w.new_widow(row(k), params=PARAMS); print("ok " if said == outcome and abs(got - float(want)) < 1e-8 else "BAD", name, got, said)
    people, deaths = draw(60); want, asked = expected(people, deaths); got, called = actual(people, deaths, w, PARAMS)
    print(len(want), "rows, different:", compare(want, got)[:5]); print("asked the same:", asked == set(called), len(called)); print(round(time.time() - t, 2), "s")
