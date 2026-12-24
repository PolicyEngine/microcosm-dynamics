# Two laws on eleven invented families

INVENTED DATA - NOT A RESULT

This program takes the lives of eleven invented families, sets each person's claim and conversion dates under a law, and pays every family month by month with `track_b/gross_benefits.py`. It does so under today's full retirement ages and under a changed law, in which they are 66 for births from 1965 on. Both laws read the same book of lives, and the book has no place for a date that a law sets.

## Run it

    python scripts/joined_run_invented/run.py
    pytest tests/test_joined_run_invented.py

It takes no path, reads no data file and writes none. It prints dollars by law, family and role for each year, the months that were refused, and its time and memory. A year in which every month was refused shows `refused`, because no amount is known. In a year with some refused months, their number stands in brackets beside the sum of the others.

## Amounts worked out by hand

`by_hand.csv` holds what an agent from another company's model answered to 57 questions. It worked from the law, without seeing the program. The tests compare the two:

- 51 answers matched at once.
- 3 matched after a second reading, marked `second`: we had stated a rule unclearly, and the agent had given these amounts for its other reading.
- 3 can't be compared, because the payment rules refuse that family's month, June 2028.

The agent worked from an earlier version of `facts.md`. The page here is the amended one: since the answers came, rules 6, 8 and 9 say more and rule 23 is new. None of the four changes an amount in the program.

## Stand-ins

`stand_in_insured` takes the place of the insured-status test. It counts four credits for each year with pay before first eligibility. Its inputs are simpler than the real test's: yearly pay only, and nothing about recent work. It's there to keep the program small.

## Where it departs from the law

- **Credits for a late claim** count at once here. Under the law they count from the next January on, or from age 70 if that comes first (section 202(w)(3), 42 U.S.C. 402(w)(3)). Family 11 shows it: the wife claims in November 2025, four months after her full retirement age. Part 2 of this work, in which a yearly loop writes the book, is to pay them from January.
- **After a disability benefit** has turned into a retirement or survivor's benefit, SSA also works out the amount as if there had been no disability, and pays from the higher one (POMS RS 00605.005). The program doesn't.
- **The widow or widower of a worker who died before 62** can get an amount worked out at a later year's wages (42 U.S.C. 402(e)(2)(B)). The program leaves it out.

## What it can't show

- Whether any amount is right. Only `by_hand.csv` speaks to that, for a few months.
- Anything about real people: wages, lives and laws are invented.
- A full retirement age above 67, or a change to survivors' full retirement ages.
- Awards from 62 on, recovery from disability, the earnings test, short marriages, or a divorced spouse who is paid before the worker is.
- Families that the payment rules refuse, such as a child of two paid workers.
- A move from one former spouse's record to another's. In the month when the benefit starts, the program picks the record of the latest marriage on which the person is entitled, and stays with it. If an increase later ends that and another record would pay, it refuses the family from then on.

Nothing here enters the model. A component that faces a gate enters only after it passes.
