# Two laws on eleven invented families

INVENTED DATA - NOT A RESULT

This program takes the lives of eleven invented families, sets each person's claim and conversion dates under a law, and pays every family month by month with `track_b/gross_benefits.py`. It does so under today's full retirement ages and under a changed law, in which they are 66 for births from 1965 on. Both laws read the same book of lives, and the book has no place for a date that a law sets.

A family is everybody who is linked by marriage or parenthood, also through others, and also after a divorce or a death. It has the lowest of their numbers. So the output says 11 to 111 for families 1 to 11 of `families.py` and `facts.md`.

## Run it

    python scripts/joined_run_invented/run.py
    pytest tests/test_joined_run_invented.py

It takes no path, reads no data file and writes none. First it asks `not_covered` for five kinds of families that the program can't pay as the law does. If there are any, it names them and stops. Otherwise it prints dollars by law, family and role for each year, the months that were refused, and its time and memory. A year in which every month was refused shows `refused`, because no amount is known. In a year with some refused months, their number stands in brackets beside the sum of the others.

## Amounts worked out by hand

`by_hand.csv` holds what an agent from another company's model answered to 57 questions. It worked from the law, without seeing the program. The tests compare the two:

- 51 answers matched at once.
- 3 matched after a second reading, marked `second`: we had stated a rule unclearly, and the agent had given these amounts for its other reading.
- 3 can't be compared, because the payment rules refuse that family's month, June 2028.

The agent worked from an earlier version of `facts.md`. The page here is the amended one: since the answers came, rule 3 has changed, rules 6, 8 and 9 say more and rule 23 is new. Rule 3 changes what the program pays one wife in November and December 2025, and no question is about these two months. The other four change no amount in the program.

## What the checks cover

`checks.accounts` compares every row with the answer that the payment rules gave: record, person, month and amount, zeros included. A refused month has to have a reason in words and one row for each living member, on a record of theirs. It takes the roles from the same function that `price` uses, so it finds lost or changed rows, but no wrong rule about who gets what. For the eleven families the tests hold the months of every role, worked out by hand from `facts.md`.

The number of calls in the output counts group months, paid or refused, whether the payment rules refused them or this program did. It leaves out the questions about who is entitled.

## Stand-ins

`stand_in_insured` takes the place of the insured-status test. It counts four credits for each year with pay before first eligibility. Its inputs are simpler than the real test's: yearly pay only, and nothing about recent work. It's there to keep the program small.

## Where it departs from the law

- **After a disability benefit** has turned into a retirement or survivor's benefit, SSA also works out the amount as if there had been no disability, and pays from the higher one (POMS RS 00605.005). The program doesn't.
- **The widow or widower of a worker who died before 62** can get an amount worked out at a later year's wages (42 U.S.C. 402(e)(2)(B)). The program leaves it out.
- **Two records at once.** Somebody with a claim on two former spouses' records gets the larger benefit under the law (42 U.S.C. 402(k)(2)(B)). Here it's the one from the latest marriage that gives a benefit, even if an earlier one would pay more.
- **A marriage after 60** doesn't end a widow's or widower's benefit under the law (42 U.S.C. 402(e)(3)), and a marriage between two people with certain benefits ends neither's (402(b)(3) and (g)(3)). Here any marriage ends a benefit on a former spouse's record.
- **Pay after the claim** can raise a benefit under the law (42 U.S.C. 415(f)). Here it never does.
- **A widow or widower of 60 or over with a child under 16** can get the mother's or father's rate for a time. The law later takes those months out of the reduction for age (42 U.S.C. 402(q)(7)(D)). The program doesn't.

## Books that it refuses

It checks the tables that it gets, also if they were changed after the book was built. It stops before it prices anything, and names what is wrong:

- **A child under 3 and a year without pay,** for a worker disabled before about 37. Section 215(b)(2)(A) can leave such a year out of the average if the two lived together, and the book doesn't say that. The child can be the worker's or, during a marriage, the spouse's. One month of the year is enough, also the one in which the child dies or the marriage ends. This covers each insured worker's disability award that has begun by the end of the months asked for, also if nobody is left to be paid on that record. It doesn't cover a worker who isn't insured or whose award comes later.
- **Pay above the made-up ceiling** of a billion dollars a year.
- **A marriage that ended before 18,** of somebody with a parent in the book. Whether a child's benefit can start after it depends on what came before (section 202(d)(1)). It refuses all these books, also where the parent's record could never have paid.
- **Awards from 62 on or before 18, and claims outside 62 to 70.**
- **Inputs that are too short:** careers, wage index, increases or the book itself. The increases start in 1983, so nobody can have become eligible before that year.
- **Lives that contradict themselves,** such as two marriages at once or pay after a death.

A family can also be refused month by month. The payment rules do that, for example for a child of two paid workers. The program does it in two cases. One is described last below. The other follows a refused December. If the family maximum cut the benefits on a record in November, section 203(a)(5) can protect that total from the increase on, and the payment rules don't look back over a refused month. If November is refused as well, the program doesn't look into the household's records one by one: each of its records counts as cut, so it refuses more than it must. All later months in which somebody's benefit could be higher for it are refused too. A worker who is alone on the record goes on being paid, because the maximum never reduces the worker's own benefit. That's a choice: the payment rules themselves would refuse such a month if a benefit was reduced for age and they had seen the family change in December.

## What it can't show

- Whether any amount is right. Only `by_hand.csv` speaks to that, for a few months.
- Anything about real people: wages, lives and laws are invented.
- A full retirement age above 67, or a change to survivors' full retirement ages.
- Recovery from disability, the earnings test, what a parent's record gives students and adults who were disabled before 22, and what the record of a dead child gives a parent who was supported by that child (42 U.S.C. 402(h)). `not_covered` says nothing of these.
- What a husband, wife, widow or widower can get at any age for the care of a worker's child whose other parent is somebody else (402(b)(1)(B), (c)(1)(B) and (g)(1)(E)). `price` pays only for the care of a child of the two, and `not_covered` doesn't name these families.
- What the law pays the families that `not_covered` names, with the first of the months asked for in which it's so. `price` refuses only reason 1. It pays the others, and the amounts can be wrong. They need not be: for 3 and 4 `not_covered` doesn't ask whether anything is due, and for 2 it compares amounts before the reduction for age and the family maximum:
  1. A disabled worker with a small child and a year without pay, see above.
  2. A disabled person who could get more on the record of a spouse, or of a former one, than their own benefit is (42 U.S.C. 402(b), (c) and (e) to (g)).
  3. A child under 18 with a stepparent who is paid, or who has died insured (416(e)). Here a divorce ends that tie from its month on, though the law still pays for that month (402(d)(1)(H)). A death doesn't end it.
  4. A death less than 9 months after the wedding, or a spouse's benefit less than 12 months after it, if the two have no child together (416(b) and (c)). The law also accepts certain earlier benefits, which the book doesn't show.
  5. A divorced spouse who could already get a benefit on the record of a worker who hasn't claimed yet (402(b)(4)(A) and (c)(4)(A)).

  Reasons 2, 4 and 5 can also lie before the months asked for. A reduction for age depends on the month in which a benefit starts. If `price` started one in another month than the law and still pays it, `not_covered` gives the first of the months asked for. For example, a wife claims at 62 in 2023, in the month of the wedding. The law pays her a spouse's benefit from a year later on, with a smaller reduction. `price` keeps the larger one, so she's named for January 2025.
- Some moves from one former spouse's record to another's. The program picks the record of the latest marriage on which the person is entitled, and stays with it while that lasts. When the role changes, it picks again. The person's own claim leads to another record only if it ends the benefit that is being paid. If an increase ends the entitlement, or a January in which the person's own credits start to count, and an earlier marriage's record would pay, it refuses the family, until the person marries again or no former spouse's record is left. If no earlier one would pay, it looks for a record again, month by month.

Nothing here enters the model. A component that faces a gate enters only after it passes.
