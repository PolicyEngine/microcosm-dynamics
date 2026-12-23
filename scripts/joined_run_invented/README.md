# Two laws on eleven invented families

INVENTED DATA - NOT A RESULT

This program takes the lives of eleven invented families, sets each person's claim and conversion dates under a law, and pays every family month by month with `track_b/gross_benefits.py`. It does so under today's full retirement ages and under a changed law, in which they are 66 for births from 1965 on. Both laws read the same book of lives, and the book has no place for a date that a law sets.

## Run it

    python scripts/joined_run_invented/run.py
    pytest tests/test_joined_run_invented.py

It takes no path, reads no data file and writes none. It prints dollars by law, family and role for each year, the months that the payment rules refused, and its time and memory. `by_hand.csv` holds amounts that an agent from another company's model worked out from the law without seeing the program, and the tests compare the two. `facts.md` is the page that it worked from. In its last column, `second` marks three amounts that the agent gave as the other reading of a rule that we had stated unclearly. The payment rules refuse three of the months in it.

## Stand-ins

`stand_in_insured` takes the place of the insured-status test. It counts four credits for each year with pay before first eligibility. Its inputs are simpler than the real test's: yearly pay only, and nothing about recent work. It's there to keep the program small.

## What it can't show

- Whether any amount is right. Only `by_hand.csv` speaks to that, for a few months.
- Anything about real people: wages, lives and laws are invented.
- Two higher amounts that the law can give. When a disability benefit turns into a retirement or survivor's benefit, SSA also works out the amount as if there had been no disability, and pays from the higher one (POMS RS 00605.005). The widow or widower of a worker who died before 62 can get an amount worked out at a later year's wages (42 U.S.C. 402(e)(2)(B)).
- A full retirement age above 67, or a change to survivors' full retirement ages.
- Awards from 62 on, recovery from disability, the earnings test, short marriages, or a divorced spouse who is paid before the worker is.
- Families that the payment rules refuse, such as a child of two paid workers.

Nothing here enters the model. A component that faces a gate enters only after it passes.
