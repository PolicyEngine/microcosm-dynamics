"""A few couples by hand. The wage index is flat, so pay stays as it is."""

from dataclasses import replace

import compare3
import invent3
import oracle3

c, cr = compare3.c, compare3.cr
FLAT = {y: 100.0 for y in range(1951, 2061)}


def couple(name, mine, theirs, want, *, birth=1950, spouse=1950, start=1980,
           age=None, weight=1.0, known=True, sex="male"):
    w = invent3.World(1, 0)
    me = w.person(birth, weight=1.0)
    you = w.person(spouse, anchor=age is not None, age=age, weight=weight, sex=sex)
    w.kind[me] = name
    w.pay[me] = [(y, v, y - birth) for y, v in mine]
    w.pay[you] = [(y, v, y - spouse if known else None) for y, v in theirs]
    link = dict(start=start, how="intact", end=None, separation=None)
    w.report(me, birth, 1, spouse=you, **link)
    w.report(you, spouse if known else None, 1, spouse=me, **link)
    other = w.person(1951, weight=1.0)  # So that the ranking isn't empty.
    w.pay[other] = [(1990, 50.0, 39)]
    w.never(other, 1951)
    params = replace(c.invented_inputs(7).params, nawi=FLAT)
    try:
        pop, _ = c.opening_population(w, params, "cola")
        got = []
        for option in (cr.MAIN, cr.OWN_ONLY):
            row = cr._averaged(pop, option, None).set_index("person_id").loc[me]
            got += [round(float(row.shared), 4), [n for n, x in enumerate(cr.CASES, 1) if row[x]]]
    except Exception as e:
        got = f"stops, {type(e).__name__}: {str(e)[:70]}"
    a = c.answers(w, FLAT)[1][me]
    print(f"{name}: {got}  by hand {want}; slow {a['main']['shared']} {sorted(a['main']['cases'])}")


P90 = [(1990, 100.0)]
couple("a loss in a year nobody needs", P90, [(1985, -5.0), (1990, 300.0)], 200)
couple("a loss in the needed year", P90, [(1985, 300.0), (1990, -5.0)], 50)
couple("the only year on record is a loss", P90, [(1990, -5.0)], 50)
couple("a loss of a cent", P90, [(1990, -0.01)], 50)
couple("1996 a loss at 40, 1997 skipped, 1998 paid", [(1996, 100.0), (1998, 100.0)],
       [(1996, -900.0), (1998, 300.0)], "(50 + 125 + 200) / 3 = 125", spouse=1956)
couple("1996 a loss at 21, 1997 skipped", [(1998, 100.0)], [(1996, -900.0), (1998, 300.0)],
       "(100 + 75... only 1998: 200", spouse=1975, start=1997)
couple("the same with own pay in 1997's neighbors", [(1996, 100.0), (1998, 100.0)],
       [(1996, -900.0), (1998, 300.0)], "(100 + (100 + 150) / 2 + 200) / 3 = 141.6667", spouse=1975, start=1997)
couple("age only in the wave, a loss in 2006", [(2006, 100.0), (2008, 100.0)],
       [(2006, -7.0), (2008, 300.0)], "(50 + 125 + 200) / 3 = 125", birth=1975, spouse=1983,
       start=2005, age=27, known=False)
couple("the same with weight zero in the wave", [(2006, 100.0), (2008, 100.0)],
       [(2006, -7.0), (2008, 300.0)], "nan and case 5, or 125 if the age counts", birth=1975, spouse=1983,
       start=2005, age=27, weight=0.0, known=False)
couple("the same with weight zero, birth year on record", [(2006, 100.0), (2008, 100.0)],
       [(2006, -7.0), (2008, 300.0)], "125", birth=1975, spouse=1983, start=2005, age=27, weight=0.0)
couple("two rows of one year, 300 and -5", P90, [(1990, 300.0), (1990, -5.0)], "200 by row, 197.5 by year")
couple("a missing answer beside a loss in one year", P90, [(1990, None), (1990, -5.0)], 50)
couple("a loss of the person in the cohort", [(1990, -5.0)], [(1990, 300.0)], "stops")
couple("the cohort's loss at 21, nothing skipped beside it", [(1971, -5.0), (1990, 100.0)], [(1990, 300.0)], "200")
couple("two rows of one year, 300 and -300", P90, [(1990, 300.0), (1990, -300.0)], "200 by row, 50 by year")
couple("the cohort's loss at 21, 1997 skipped beside it", [(1996, -100.0), (1998, 300.0)], [(1997, 0.0), (1998, 300.0)],
       "own 1997 is 100 as in the finished tests, 150 by the rule", birth=1975, spouse=1975, start=1997)
couple("the same loss of a spouse outside the cohort, both paid 300 in 1998", [(1996, 0.0), (1998, 300.0)],
       [(1996, -100.0), (1998, 300.0)], "own 150 and theirs 150 in 1997", birth=1975, spouse=1975, start=1997)
