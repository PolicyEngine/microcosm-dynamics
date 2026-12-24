"""A few people by hand."""

import sys
from dataclasses import replace

import compare as c
import invent
import oracle
import pandas as pd


class Empty(invent.World):
    def __init__(self):
        super().__init__(1, 0)


def couple(theirs, mine_pay, their_pay, *, anchor=None, history=True, ages=True,
           birth=1950, start=1980, said=True):
    w = Empty()
    me, you = w.person(birth), w.next
    w.next += 1
    w.sex[you] = "male"
    w.kind[me] = "by hand"
    if anchor is not None:
        w.anchor[you] = dict(age=anchor, weight=1.0)
    w.pay[me] = [(y, v, y - birth) for y, v in mine_pay.items()]
    w.pay[you] = [(y, v, y - theirs if ages else None) for y, v in their_pay.items()]
    link = dict(start=start, how="intact", end=None, separation=None)
    w.report(me, birth, 1, spouse=you, **link)
    if history:
        w.report(you, theirs if said else None, 1, spouse=me, **link)
    # Somebody else, so that the ranking isn't empty.
    other = w.person(1951)
    w.pay[other] = [(1990, 50.0, 39)]
    w.never(other, 1951)
    return w, me


flat = {y: 100.0 for y in range(1951, 2061)}


def show(name, w, me):
    params = replace(c.invented_inputs(7).params, nawi=flat)
    try:
        pop, _ = c.opening_population(w, params, "cola")
        main = cr_values(pop, c.cr.MAIN, me)
        own = cr_values(pop, c.cr.OWN_ONLY, me)
        got = f"program: main {main}, OWN_ONLY {own}"
    except Exception as e:
        got = f"program stops: {type(e).__name__}: {str(e)[:90]}"
    _, expected = c.answers(w, flat)
    a = expected[me]
    print(f"{name}: {got}")
    print("    by the plan: main", a["main"]["shared"], sorted(a["main"]["cases"]),
          "OWN_ONLY", a["OWN_ONLY"]["shared"])


def cr_values(pop, option, me):
    row = c.cr._averaged(pop, option, None).set_index("person_id").loc[me]
    return row.shared, [n for n, x in enumerate(c.cr.CASES, 1) if row[x]]


pay = {1990: 100.0}
show("late spouse paid 300", *couple(1950, pay, {1990: 300.0}))
show("spouse of 1984 in the 2011 wave, age from pay",
     *couple(1984, {2008: 100.0}, {2008: 300.0}, birth=1975, start=2006, said=False, anchor=27))
show("the same, age only in the 2011 wave",
     *couple(1984, {2008: 100.0}, {2008: 300.0}, birth=1975, start=2006, said=False, ages=False, anchor=27))
show("late spouse with a loss of 5 in 1985, when the person has no pay",
     *couple(1950, pay, {1985: -5.0, 1990: 300.0}))
show("spouse born in 1990", *couple(1990, {2008: 100.0}, {2008: 300.0}, birth=1975, start=2007))
show("spouse aged 21 in the year", *couple(1960, {1981: 100.0}, {1981: 300.0, 1990: 300.0}, birth=1955, start=1980))
show("spouse with pay in 2011 and 2012 only", *couple(1950, pay, {2011: 9.0, 2012: 9.0}))
w, me = couple(1950, pay, {1990: 300.0})
w.history[me], w.pay[me + 1] = [], []
w.never(me, 1950)
show("nobody with a spouse outside", w, me)

# Test 2 reads everybody's pay, also that of strangers.
w = invent.World(3, 1, births=(1936, 1945))
stranger = w.next
w.pay[stranger] = [(1990, -5.0, 40)]
try:
    made = c.cut_population(w, replace(c.invented_inputs(7).params, nawi=flat))
    c.cr._averaged(made, c.cr.MAIN, None)
    print("test 2, a stranger's loss: no stop")
except Exception as e:
    print(f"test 2, a stranger's loss: program stops: {type(e).__name__}: {str(e)[:90]}")
