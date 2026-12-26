"""More cases worked out by hand: types, missing cells and calls in a row."""
import numpy as np, pandas as pd
from pandas.testing import assert_frame_equal as same
from tests.open_population import test_living_marriages as T
from populace_dynamics.open_population.living_marriages import LivingMarriages, OutsidePartners, NOBODY_MARRIES_OR_DIVORCES as N
from populace_dynamics.open_population.events import EventLedger, FlowEvent
from populace_dynamics.engine.accounting import PopulationEventKind as K
def say(name, f):
    try: print("as by hand:", name, f() or "")
    except AssertionError as e: print("OTHER:", name, str(e)[:200])
    except Exception as e: print("ERROR:", name, type(e).__name__, str(e)[:200])
lone = lambda *n: T.roster(2026, *(T.person(i, "female", 1950, "separated") for i in n))
def numpy_numbers():
    gap = {"female": np.int64(-2), "male": np.int32(2)}
    a = LivingMarriages(OutsidePartners(T.always(.3), gap, T.MADE_UP), N, np.int64(10)).bind(T.ledger())
    b = T.step(T.always(.3)).bind(T.ledger())
    for y in range(2026, 2031):
        f = T.roster(y, *(T.person(i, "male", 1960, "separated") for i in range(1, 30)))
        x, z = a(f, T.context(np.int64(y), np.int64(1)), None), b(f, T.context(y, 1), None)
        same(x.sim_years, z.sim_years); same(x.panel, z.panel); same(x.exposure, z.exposure)
def kinds_of_chances():
    want = T.step(T.always(.5)).bind(T.ledger())(lone(*range(1, 20)), T.context(2026), None).panel
    for make in (lambda n: np.full(n, .5, "float32"), lambda n: [.5] * n, lambda n: pd.Series([.5] * n, index=range(n, 0, -1)), lambda n: pd.array([.5] * n, dtype="Float64"), lambda n: pd.Series([.5] * n, dtype="Float64")):
        got = T.step(lambda t, y: make(len(t))).bind(T.ledger())(lone(*range(1, 20)), T.context(2026), None).panel
        same(got, want)
    assert len(T.step(lambda t, y: np.ones(len(t), int)).bind(T.ledger())(lone(1, 2), T.context(2026), None).panel) == 2
    T.refused("BAD_CHANCE", T.step(lambda t, y: pd.array([.5, pd.NA], dtype="Float64")).bind(T.ledger()), lone(1, 2), T.context(2026), None)
def missing_kinds():
    f = T.one()
    for gone in (None, np.nan, pd.NA, pd.NaT, float("nan")):
        g = f.copy(); g["no_link_reason"] = pd.Series([gone, gone, "separated"], dtype="object")
        r = T.step(T.always(1.)).bind(T.ledger(("death", 2027, 988)))(g, T.context(2026), None)
        assert T.cells(r.sim_years, "marital_status", "no_link_reason") == {987: ("married", None), 988: ("married", None), 989: ("widowed", None)}
        h = g.copy(); h.loc[2, "marital_status"] = gone
        T.refused("BAD_WORD", T.step().bind(T.ledger()), h, T.context(2026), None)
def yes_as_id():
    f = lone(1); f["person_id"] = True
    T.refused("WRONG_COLUMNS", T.step().bind(T.ledger()), f, T.context(2026), None)
    f = lone(1); f["person_id"] = pd.array([1], dtype="Int64")
    T.refused("WRONG_COLUMNS", T.step().bind(T.ledger()), f, T.context(2026), None)
    T.refused("NOT_A_WHOLE_NUMBER", T.step, seed=True)
def neighbours():
    big = 2**53
    f = T.roster(2026, T.person(1, "female", 1950, big + 1), T.person(big, "male", 1950))
    r = T.step().bind(T.ledger(("death", 2026, big + 1)))(f, T.context(2026), None)
    assert T.cells(r.sim_years, "late_spouse_person_id")[1] == (big + 1,)
    T.refused("LINK_TO_NOBODY", T.step().bind(T.ledger(("death", 2026, big + 2))), f, T.context(2026), None)
    T.refused("LEFT_AND_STILL_THERE", T.step().bind(T.ledger(("death", 2026, big))), f, T.context(2026), None)
def twice_and_changes():
    book, frame, first = T.in_2026(T.always(.5)); keep = first.sim_years.copy()
    bound = T.step(T.always(.5)).bind(book)
    a = bound(frame, T.context(2026), None); b = bound(frame, T.context(2026), None)
    same(a.sim_years, b.sim_years); same(a.panel, b.panel); same(a.exposure, b.exposure)
    frame["marital_status"] = "divorced"; frame["person_id"] = 0
    same(a.sim_years, keep)
def numpy_ids_in_ledger():
    book = EventLedger([FlowEvent(np.int64(2), 2026, K.DEATH, 1.0)])
    r = T.step().bind(book)(T.roster(2026, T.person(1, "female", 1950, 2)), T.context(2026), None)
    assert T.cells(r.sim_years, "late_spouse_person_id")[1] == (2,)
def other_exit_cannot_be():
    try: FlowEvent(2, 2026, K.OTHER_EXIT, 1.0)
    except Exception as e: return type(e).__name__
    raise AssertionError("possible")
def book_and_a_couple_that_comes():
    table = T.roster(2025, *T.VILLAGE[:6])
    come = T.roster(2027, T.person(31, "female", 1951, 32), T.person(32, "male", 1950, 31)).assign(entry_kind=T.ENTRY_KIND_IMMIGRANT)
    hist = (("arrival", 2028, 31, 32),)
    found = T.run(T.step(T.always(0.)), table, hist, come=come)
    assert T.cells(found.projection.slices[-1], "spouse_person_id")[31] == (32,)
    book = T.EventBook()
    book.start(table, groups=T.GROUPS, marriages=T.couples(*((a, a + 1, 12 * T.SINCE[a], None, "", True) for a in (1, 3, 5))), awards=T.empty_rows("awards"), past_pay=T.empty_rows("past_pay"), seed=10)
    try:
        for f in found.projection.slices[1:]:
            y = int(f["year"].iloc[0])
            book.add_rows(T.rows("events", *((y, None, "arrival", e.person_id, None, "drawn") for e in found.events if e.year == y)))
            book.close_year(f[list(T.COLUMNS)])
    except Exception as e: return f"{y} {getattr(e, 'code', type(e).__name__)} {str(e)[:120]}"
    return "the book takes them"
for f in (numpy_numbers, kinds_of_chances, missing_kinds, yes_as_id, neighbours, twice_and_changes, numpy_ids_in_ledger, other_exit_cannot_be, book_and_a_couple_that_comes): say(f.__name__, f)
