"""Cases worked out by hand before the code was read."""
import hashlib
import numpy as np, pandas as pd
from tests.open_population import test_living_marriages as T
from populace_dynamics.open_population.events import EventLedger, FlowEvent
from populace_dynamics.engine.accounting import PopulationEventKind as K
def go(frame, book, deaths=T.man_of_77, year=2026):
    return T.step(deaths).bind(book)(frame, T.context(year), None)
def say(name, f):
    try: f(); print("as by hand:", name)
    except AssertionError as e: print("OTHER:", name, str(e)[:200])
    except Exception as e: print("ERROR:", name, type(e).__name__, str(e)[:200])
S = ("marital_status", "spouse_person_id", "no_link_reason", "widowhood_year", "late_spouse_person_id", *T.ROSTER["couple"])
def a():
    f = T.aged(T.roster(2025, T.person(40, "male", 1950, 41, marriage_year=1980), T.person(41, "female", 1955, 40, marriage_year=1980)), 41)
    r = go(f, T.ledger(("death", 2026, 41)))
    assert T.cells(r.sim_years, *S)[40] == ("widowed", None, None, 2026, 41, None, None, None)
    assert T.counted(r) == {("widowed", "male"): (1, 1040.0)} and r.panel.empty
def b():
    f = T.aged(T.roster(2025, *(T.person(n, "female", y, "spouse_absent") for n, y in ((1, 2012), (2, 2013), (3, 1907), (4, 1906)))))
    asked = []
    r = go(f, T.ledger(), lambda t, y: asked.extend(t["age"]) or np.zeros(len(t)))
    assert sorted(asked) == [15, 120], asked
    assert T.counted(r) == {("partner_died", "female"): (1, 1004.0), ("partner_alive", "female"): (2, 2004.0), ("partner_too_young", "female"): (1, 1002.0)}
def c():
    f = T.aged(T.roster(2025, T.person(1, "female", 1980, 2), T.person(2, "male", 1978, 1)), 2)
    r = go(f, T.ledger(("departure", 2026, 2)))
    assert T.cells(r.sim_years, *S)[1] == ("married", None, "abroad", None, None, None, 2, 2026)
    f = T.aged(T.roster(2025, T.person(1, "female", 1980, "link_missing"))); f["sex"] = pd.Series([None], dtype="object")
    T.refused("BAD_WORD", go, f, T.ledger())
def d():
    f = T.roster(2026, T.person(1, "female", 1980, 2))
    T.refused("LINK_TO_NOBODY", go, f, T.ledger(("departure", 2025, 2)))
    T.refused("LINK_TO_NOBODY", go, f, T.ledger(("death", 2025, 2)))
    T.refused("LINK_TO_NOBODY", go, f, EventLedger([FlowEvent(2, 2026, K.OTHER_EXIT, 1.0)]))
    # She came a year ago, so she isn't new any more.
    T.refused("LINK_TO_NOBODY", go, f, T.ledger(("death", 2024, 2), ("arrival", 2025, 1)))
def e():
    f = T.aged(T.roster(2027, T.person(50, "female", 1960, 51, marriage_year=1990)))
    r = go(f, T.ledger(("arrival", 2028, 50, 51), ("death", 2028, 51)), year=2028)
    assert T.cells(r.sim_years, *S)[50] == ("widowed", None, None, 2028, 51, None, None, None)
    assert T.counted(r) == {("arrived_widowed", "female"): (1, 1050.0)}
    r = go(f, T.ledger(("arrival", 2028, 50), ("departure", 2026, 51), ("death", 2027, 51)), year=2028)
    assert T.cells(r.sim_years, *S)[50][:5] == ("widowed", None, None, 2027, 51)
def w():
    f = T.roster(2026, T.person(1, "female", 1980, 2, marriage_year=2026), T.person(2, "male", 1978, 1, marriage_year=2026))
    r = go(f, T.ledger(("arrival", 2026, 1, 2)))
    assert T.cells(r.sim_years, *S)[1] == ("married", 2, None, None, None, 2026, None, None)
def n():
    for who, year, want in ((9, 2026, .2429), (10, 2027, .1707), (9, 2030, .3543)):
        text = f"joined_run|10|partner death chance|{year}|{who}".encode()
        assert round(int.from_bytes(hashlib.sha256(text).digest()[:8], "big") / 2**64, 4) == want
def i():
    for who in (5.0, 5.5, True, "5", None):
        try: book = EventLedger([FlowEvent(who, 2026, K.DEATH, 1.0)])
        except Exception as x: print("  a ledger with", type(who).__name__, "stops itself:", type(x).__name__); continue
        try: go(T.one(), book); print("  went through:", type(who).__name__)
        except Exception as x: print("  the step stops", type(who).__name__, "with", getattr(x, "code", type(x).__name__))
    T.refused("WRONG_INPUT", T.step().bind, "a ledger")
for name, f in dict(A=a, B=b, C=c, D=d, E=e, wedding_this_year=w, the_draw=n, ids=i).items(): say(name, f)
