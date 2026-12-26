"""Odd inputs: what comes back, or the name of the refusal. '!!' marks an error without a name."""
import sys
from decimal import Decimal
from fractions import Fraction
import numpy as np, pandas as pd
import tests.joined.test_pay_start_2024 as T
from populace_dynamics.joined.pay_start_2024 import *
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.older_earnings import OlderEarningsError
def t(name, f):
    try: out = f()
    except (JoinedRunError, OlderEarningsError) as e: print("ok", name, "->", str(e)[:110]); return
    except Exception as e: print("!!", name, "->", type(e).__name__, str(e)[:90]); return
    print("  ", name, "->", str(out).replace("\n", " | ")[:120])
A, C = NO_PAY_AFTER_THE_AWARD, NO_PAY_AFTER_THE_CLAIM
def aw(r, rule=A): s = pay_after_award(r, rule); return s.roster["earnings"].tolist(), s.people["person_id"].tolist(), s.after_recovery["person_id"].tolist()
def cl(r, rule=C, who=()): s = pay_after_claim(r, rule, not_insured=who); return s.roster["earnings"].tolist(), s.people["person_id"].tolist()
I = T.inside
part = sys.argv[1]
if part == "rules":
    r = I(2026, di_entitled=True, di_award_year=2020)
    t("shuffled", lambda: aw(r.iloc[::-1])); t("labels twice", lambda: aw(r.set_axis([4, 4]))); t("labels text", lambda: aw(r.set_axis(["b", "a"])))
    t("Int64 earnings", lambda: aw(r.astype({"earnings": "Float64"}))); t("domain boolean", lambda: aw(r.astype({"earnings_domain": "boolean"})))
    t("float32", lambda: aw(r.astype({"earnings": "float32"}))); t("extra column", lambda: aw(r.assign(more=1)))
    t("twice the same", lambda: (aw(r), aw(r))); t("rule np.str_", lambda: aw(r, np.str_(A)))
    t("entitled and converted", lambda: aw(I(2026, di_entitled=True, di_award_year=2020, di_conversion_year=2025)))
    t("recovery and award this year, runs", lambda: aw(I(2026, di_entitled=True, di_award_year=2026, di_recovery_year=2026)))
    t("recovery this year, old award year, runs again", lambda: aw(I(2026, di_entitled=True, di_award_year=2020, di_recovery_year=2026)))
    t("recovered last year, awarded again this year", lambda: aw(I(2026, di_entitled=True, di_award_year=2026, di_recovery_year=2025)))
    t("recovered 2025, award year unknown", lambda: aw(I(2026, di_recovery_year=2025)))
    s = pay_after_award(r, A); r2 = r.copy(); r.loc[:, "earnings"] = 5.0; t("caller changes the roster afterwards", lambda: s.roster["earnings"].tolist()); r = r2
    c = I(2026, claimed=True, claim_year=2025)
    t("not_insured set", lambda: cl(c, who={11})); t("not_insured dict", lambda: cl(c, who={11: False})); t("not_insured Series", lambda: cl(c, who=pd.Series([11], index=[3])))
    t("not_insured bytes", lambda: cl(c, who=b"\x0b")); t("not_insured mask", lambda: cl(c, who=c["claimed"])); t("not_insured frame", lambda: cl(c, who=c[["person_id"]]))
    t("not_insured 2-d", lambda: cl(c, who=np.array([[11]]))); t("not_insured 0-d", lambda: cl(c, who=np.array(11))); t("claim ahead but claimed", lambda: cl(I(2026, claimed=True, claim_year=2027)))
    t("roster of 2-year mix", lambda: aw(pd.concat([I(2026).iloc[:1], I(2025).iloc[1:]]))); t("empty", lambda: aw(r.iloc[:0])); t("empty claim", lambda: cl(r.iloc[:0], who=[1]))
    t("year 2100", lambda: aw(r.assign(year=2100))); t("year 2023", lambda: cl(r.assign(year=2023)))
else:
    ros, past = T.people_of_2024((11, 1980, T.KNOWN), (12, 1955, {2024: 0.0}), (13, 1999, {2023: 5.0, 2024: 7.0}), (14, 1954, T.KNOWN))
    REF, IX, F, O = T.REFERENCE, T.INDEX, T.FITTED, T.OLDER
    show = lambda s: (s.people.round(4).values.tolist(), s.left_out.values.tolist())
    t("state", lambda: show(law_state(ros, past, REF, IX)))
    for name, ix in (("Series", pd.Series(IX)), ("Fractions", {y: Fraction(1000) for y in IX}), ("float keys", {float(y): v for y, v in IX.items()}), ("text keys", {str(y): v for y, v in IX.items()}), ("None", None), ("list", [1, 2]), ("bool wage", IX | {2024: True}), ("sNaN", IX | {2024: Decimal("sNaN")}), ("complex", IX | {2024: 1000 + 0j}), ("0-d array", IX | {2024: np.array(1000.0)})):
        t("index " + name, lambda: show(law_state(ros, past, REF, ix))[0][0])
    t("reference int", lambda: show(law_state(ros, past, REF.astype({"value": int}), IX))); t("reference inf weight", lambda: show(law_state(ros, past, REF.assign(weight=np.inf), IX)))
    t("past object labor", lambda: show(law_state(ros, past.astype({"labor": object}), REF, IX))); t("past of 1800", lambda: show(law_state(ros, past.assign(year=past["year"] - 124), REF, IX)))
    t("empty past", lambda: show(law_state(ros, past.iloc[:0], REF, IX)))
    st = law_state(ros, past, REF, IX); m = generator_for(st, F, O, index=IX); a = with_memory(ros, m)
    t("memory twice", lambda: with_memory(a, m).equals(a)); st.people["u_w"] = .5; t("state changed later", lambda: with_memory(ros, m).equals(a))
    t("columns turned", lambda: with_memory(ros[list(ros)[::-1]], m)["earnings"].tolist()); t("shuffled", lambda: with_memory(ros.iloc[::-1], m)["earnings"].tolist())
    t("state int pay", lambda: generator_for(LawState(st.people.astype({"pay_2024": int}), st.left_out), F, O, index=IX)); t("no state people", lambda: len(generator_for(LawState(st.people.iloc[:0], st.left_out), F, O, index=IX).domain_person_ids))
    P = T.panel((1, 2022, 500.0, 40, 2.0), (1, 2024, 1000.0, 42, 3.0), (2, 2024, 0.0, 25, 1.0), (3, 2024, 9.0, 64, 1.0))
    t("panel", lambda: reference_group(P, IX).values.tolist())
    for name, kinds in (("int8 age", {"age": "int8"}), ("uint64 id", {"person_id": "uint64"}), ("Int64 all", {"person_id": "Int64", "period": "Int64", "age": "Int64"}), ("float32 pay", {"earnings": "float32"}), ("category id", {"person_id": "category"}), ("object pay", {"earnings": object}), ("bool weight", {"weight": bool}), ("complex pay", {"earnings": complex})):
        t("panel " + name, lambda: reference_group(P.astype(kinds), IX).values.tolist())
    t("panel shuffled, labels twice", lambda: reference_group(P.iloc[[2, 1, 3, 0]].set_axis([1, 1, 1, 1]), IX).values.tolist())
    t("panel age 24.5", lambda: reference_group(P.assign(age=24.5), IX)); t("panel age 40.5", lambda: reference_group(P.assign(age=40.5), IX).values.tolist()); t("panel None", lambda: reference_group(None, IX))
    import fit_pay_law_2024 as S
    w = T.todays_law().nawi
    t("one person", lambda: S.made_up_panel(w, seed=5, people=1).shape); t("np seed", lambda: S.made_up_panel(w, seed=np.int8(5), people=np.int16(3)).equals(S.made_up_panel(w, seed=5, people=3)))
    t("run seed yes", lambda: S.fit_pay_law(w, run_seed=True)); t("run seed text", lambda: S.fit_pay_law(w, run_seed="1")); t("seed equal as numpy", lambda: S.fit_pay_law(w, run_seed=np.int64(S.FIT_SEED)))
