"""Tries odd inputs on the module; prints only what comes out."""
import numpy as np, pandas as pd
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.living_homes import *
from populace_dynamics.engine.loop import MaritalStepResult, PeriodContext
from tests.joined.test_living_homes import *

def say(label, function):
    try:
        out = function()
        if isinstance(out, pd.DataFrame):
            out = f"table of {len(out)}"
        print(f"{label}: {out}")
    except JoinedRunError as e:
        print(f"{label}: refused {e.code} | {e.detail[:90]}")
    except Exception as e:
        print(f"{label}: BARE {type(e).__name__} {str(e)[:80]}")

base = Years(year=2026).frame()
step = LivingHomes(rules(), 10)
ok = empty_rows("events")
def run(frame=base, events=ok, year=2026, draw=0, step=step):
    return called(step, frame, events, year=year, draw=draw)
# 1 ids and types
for kind in ("float64", "object", "int32", "Int64", "string"):
    say(f"person_id {kind}", lambda: run(base.astype({"person_id": kind})))
say("spouse float", lambda: run(base.astype({"spouse_person_id": "float64"})))
say("no table", lambda: run(frame=None))
say("a dict", lambda: census_families({"person_id": [1]}))
say("huge id", lambda: run(base.assign(person_id=base.person_id.replace(14, 900_000_000))))
# 2, 3 narrow and odd kinds
for year in (np.int16(2026), 2026.0, True, "2026", np.timedelta64(2026, "D")):
    say(f"year {year!r}", lambda: run(year=year))
for draw in (np.int8(1), -1, 1.5, None):
    say(f"draw {draw!r}, nobody to draw for", lambda: run(draw=draw))
    say(f"draw {draw!r}", lambda: run(draw=draw, step=LivingHomes(rules(drawn_leaving), 10)))
for seed in (True, np.int64(3), "3", None, -4):
    say(f"seed {seed!r}", lambda: LivingHomes(rules(), seed).seed)
for ages in ((np.int8(30), np.int8(59)), (np.timedelta64(30), 59), (30, np.nan), {30, 59}, (18, 10**6)):
    say(f"ages {ages!r}", lambda: rules(foster_ages=ages).foster_ages)
# 4, 5 chances
for kind in ("float16", "float32", "longdouble", "uint8", "complex128", "object", "bool", "datetime64[D]"):
    say(f"chances {kind}", lambda: run(step=LivingHomes(rules(lambda p, y: np.zeros(len(p)).astype(kind)), 10)))
say("chance -0.0", lambda: run(step=LivingHomes(rules(lambda p, y: np.full(len(p), -0.0)), 10)))
say("a Series", lambda: run(step=LivingHomes(rules(lambda p, y: pd.Series([0.0] * len(p))), 10)))
# 7 blank words
for word_ in (" ", "\t", "", None, 5):
    say(f"sex {word_!r}", lambda: run(base.assign(sex=pd.Series([word_] * len(base), dtype="object"))))
say("source blank", lambda: rules(source=" "))
say("source 7", lambda: rules(source=7))
# 11 edges
for age in (0, 1, 17, 18, 119, 120, 121, -1):
    frame = base.copy()
    who = frame.person_id == 14
    frame.loc[who, "birth_year"] = 2026 - age
    frame.loc[who, "age"] = age
    say(f"14 is {age}", lambda: home_of(run(frame))[14])
say("one person", lambda: home_of(run(base[base.person_id == 14])))
say("nobody", lambda: run(base.iloc[:0]))
say("nobody but a divorce", lambda: run(base.iloc[:0], divorces((1, 5))))
say("everybody in one home", lambda: set(home_of(run(base.assign(household_id=3))).values()))
say("home below 0", lambda: home_of(run(base.assign(household_id=-base.household_id)))[10])
# 13 two at once: wed and parted in one year, from one home and from two
for home in (1, 2):
    town = Years([(1, F, 1990, 1, *ALONE), (2, M, 1990, home, *ALONE)])
    say(f"wed and divorced, home {home}", lambda: town.go(("wedding", 1, 2), ("divorce", 1, 2)))
town = Years([(1, F, 1990, 1, 2, None, None), (2, M, 1990, 1, 1, None, None), (3, F, 1991, 1, *ALONE)])
say("two divorces of one person", lambda: town.go(("divorce", 1, 2), ("wedding", 1, 3), ("divorce", 1, 3)))
say("a divorce twice", lambda: Years([(1, F, 1990, 1, 2, None, None), (2, M, 1990, 1, 1, None, None)]).go(("divorce", 1, 2), ("divorce", 2, 1)))
# 14 left out
say("no events", lambda: step(base, PeriodContext(1, 2026, 0, {}), None, None))
say("events with one more column", lambda: run(events=ok.assign(more=1)))
# changed_since
homes = pd.DataFrame({"person_id": [1, 1, 1], "year": [2025, 2026, 2028], "household_id": [1, 1, 1]})
say("a year without a row", lambda: changed_since(homes, ok))
big = 900_000_000
homes = pd.DataFrame({"person_id": [big, big + 1], "year": [2025, 2026], "household_id": [5, 5]})
born = rows("events", (2026, None, "birth", big + 1, big, "drawn"), (2026, None, "death", big, None, "drawn"))
say("two huge ids", lambda: told(changed_since(homes, born), "household_id", "changed_since"))
say("changed_since of None", lambda: changed_since(None, ok))
say("one year only", lambda: told(changed_since(homes.iloc[:1], ok), "household_id", "changed_since"))
