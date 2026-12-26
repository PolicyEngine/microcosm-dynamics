"""Try the 16 kinds of fault on pay_start_2024 and print what comes out."""
import sys, warnings
warnings.simplefilter("ignore")
from decimal import Decimal
from fractions import Fraction
import numpy as np, pandas as pd
sys.path.insert(0, "scripts")
import tests.joined.test_pay_start_2024 as t
from populace_dynamics.joined import pay_start_2024 as m
from populace_dynamics.joined.run_calendar import JoinedRunError
A, C = m.NO_PAY_AFTER_THE_AWARD, m.NO_PAY_AFTER_THE_CLAIM
def show(name, f):
    try:
        out = f()
        print("  ", name, "->", str(out).replace("\n", " | ")[:110])
    except JoinedRunError as e:
        print("ok", name, "->", str(e)[:100])
    except Exception as e:
        print("!!", name, "->", type(e).__name__, str(e)[:90])
P = t.panel((1, 2022, 500.0, 40, 2.0), (1, 2024, 1000.0, 42, 3.0), (2, 2024, 600.0, 30, 4.0))
IX = {2022: 1000.0, 2024: 1000.0}
def ref(p=P, ix=IX): return m.reference_group(p, ix).values.tolist()
def put(col, row, val, kind="object"):
    p = P.copy(); p[col] = p[col].astype(kind); p.loc[row, col] = val; return p
print("PANEL"); show("plain", ref)
show("Float64 NA pay", lambda: ref(put("earnings", 0, pd.NA, "Float64")))
show("Float64 NA weight", lambda: ref(put("weight", 1, pd.NA, "Float64")))
show("text pay", lambda: ref(put("earnings", 0, "500")))
show("yes as pay", lambda: ref(P.assign(earnings=[True, False, True])))
show("one yes among pay", lambda: ref(put("earnings", 0, True)))
show("None pay", lambda: ref(put("earnings", 0, None)))
show("timedelta pay", lambda: ref(P.assign(earnings=pd.to_timedelta([1, 2, 3], unit="D"))))
show("id True", lambda: ref(put("person_id", 0, True)))
show("id 1.0", lambda: ref(P.assign(person_id=[1.0, 1.0, 2.0])))
show("id text", lambda: ref(P.assign(person_id=["1", "1", " "])))
show("id bool col", lambda: ref(P.assign(person_id=[True, True, False])))
show("period text", lambda: ref(P.assign(period=["2022", "2024", "2024"])))
show("period inf", lambda: ref(P.assign(period=[np.inf, 2024, 2024])))
show("Int64 id NA", lambda: ref(put("person_id", 0, pd.NA, "Int64")))
show("column twice", lambda: ref(pd.concat([P, P[["weight"]]], axis=1)))
show("same labels", lambda: ref(P.set_axis([7, 7, 7])))
for n, v in {"yes": True, "text": "1000", "None": None, "NA": pd.NA, "masked": np.ma.masked, "days": np.timedelta64(1000, "D"), "Decimal": Decimal(1000), "Fraction": Fraction(1000), "int16": np.int16(1000), "inf": np.inf}.items():
    show("index " + n, lambda v=v: ref(ix={2022: v, 2024: 1000.0}))
print("START")
ros, past = t.people_of_2024((11, 1980, t.KNOWN), (12, 1970, t.KNOWN))
def st(r=ros, p=past, ix=t.INDEX):
    s = m.law_state(r, p, t.REFERENCE, ix); return s.people.values.tolist(), s.left_out.values.tolist()
show("plain", st)
show("labels", lambda: st(ros.set_axis([3, 3]), past.set_axis([5] * 4)) == st())
show("stranger's pay", lambda: st(p=past.assign(person_id=past.person_id.replace(12, 99))))
show("index yes", lambda: st(ix=t.INDEX | {2022: True}))
model = t.model_for(ros, past)
show("with_memory labels", lambda: m.with_memory(ros.set_axis([3, 3]), model)[["person_id", "earnings", "gen_earn_w2"]].values.tolist())
none, nopay = t.people_of_2024()
show("with_memory nobody", lambda: (m.check_memory(m.with_memory(none, t.model_for(none, nopay))), "empty fine"))
print("AWARD")
def aw(year=2026, rule=A, **c):
    r = t.inside(year, **c); s = m.pay_after_award(r, rule); return s.roster["earnings"].tolist()
show("ended in the award year 2020", lambda: aw(di_award_year=2020, di_recovery_year=2020))
show("award 2015, not entitled, end unknown", lambda: aw(di_award_year=2015))
show("entitled, award 2020 recovery 2022", lambda: aw(di_entitled=True, di_award_year=2020, di_recovery_year=2022))
show("award ahead 2027, entitled", lambda: aw(di_entitled=True, di_award_year=2027))
show("recovery ahead 2030", lambda: aw(di_award_year=2020, di_recovery_year=2030))
show("conversion ahead", lambda: aw(di_award_year=2020, di_conversion_year=2030))
show("empty roster", lambda: m.pay_after_award(t.inside(2026).iloc[:0], A).people)
show("rule NA", lambda: aw(rule=pd.NA)); show("rule list", lambda: aw(rule=[A])); show("rule array", lambda: aw(rule=np.array([A, A])))
show("labels twice", lambda: m.pay_after_award(t.inside(2026, di_entitled=True, di_award_year=2020).set_axis([4, 4]), A).roster["earnings"].tolist())
print("CLAIM")
def cl(year=2026, who=(), **c):
    r = t.inside(year, **c); return m.pay_after_claim(r, C, not_insured=who).roster["earnings"].tolist()
show("claim 2024 hidden by award 2026", lambda: cl(claimed=False, claim_plan="drawn", claim_year=2024, di_entitled=True, di_award_year=2026))
show("file claim hidden", lambda: cl(claimed=False, claim_plan="file", di_entitled=True, di_award_year=2026))
for n, w in {"yes": [True], "float": [11.0], "text": ["11"], "string": "11", "None in": [None], "NaN": [np.nan], "NA": [pd.NA], "None": None, "number": 11, "masked": np.ma.array([11], mask=[True]), "int8": np.array([11], np.int8), "days": np.array([11], "m8[D]"), "twice": [11, 11]}.items():
    show("not_insured " + n, lambda w=w: cl(who=w, claimed=True))
print("MEMORY")
def me(year, **c): m.check_memory(t.inside(year, **c)); return "passes"
show("odd pay not the last one", lambda: me(2025, earnings=30_000.0))
show("2024 pay not that of 2024", lambda: me(2024, realized_earn_2014=1.0))
show("2025 last not 2024's", lambda: me(2025, gen_earn_w2=1.0, earnings=1.0))
show("2024 w4 not 2022's", lambda: me(2024, gen_earn_w4=1.0))
show("2026 w4 not 2024's", lambda: me(2026, gen_earn_w4=1.0))
print("SCRIPT")
w = t.todays_law().nawi; pan = t.program.made_up_panel
show("index lacks a year", lambda: pan({k: v for k, v in w.items() if k != 2010}, seed=3, people=20).shape)
show("index NaN", lambda: pan(w | {2010: np.nan}, seed=3, people=20)["earnings"].isna().sum())
show("index yes", lambda: pan(w | {2010: True}, seed=3, people=20).shape)
show("index text", lambda: pan(w | {2010: "x"}, seed=3, people=20).shape)
for n, v in {"yes": True, "2.5": 2.5, "text": "20", "0": 0, "-1": -1}.items():
    show("people " + n, lambda v=v: pan(w, seed=3, people=v).shape)
show("seed -1", lambda: pan(w, seed=-1, people=20).shape); show("seed 1.0", lambda: pan(w, seed=1.0, people=20).shape)
