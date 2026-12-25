# Two laws on eleven invented families

INVENTED DATA - NOT A RESULT

This program takes the lives of eleven invented families, sets each person's claim and conversion dates under a law, and pays every family month by month with `track_b/gross_benefits.py`. It does so under today's full retirement ages and under a changed law, in which they are 66 for births from 1965 on. Both laws read the same book of lives, and the book has no place for a date that a law sets.

A family is everybody who is linked by marriage or parenthood, also through others, and also after a divorce or a death. It has the lowest of their numbers. So the output says 11 to 111 for families 1 to 11 of `families.py` and `facts.md`.

## Run it

    python scripts/joined_run_invented/run.py
    pytest tests/test_joined_run_invented.py

It takes no path, reads no data file and writes none. First it asks `not_covered` for seven kinds of families that the program can't pay as the law does. If there are any, it names them and stops. Otherwise it prints dollars by law, family and role for each year, the months that were refused, and its time and memory. The dollars are the benefits for the twelve months of that year. Social Security pays a month's benefit in the month after, so they aren't what a family receives from January to December. A year in which every month asked for was refused shows `refused`, because no amount is known. In a year with some refused months, their number stands in brackets beside the sum of the others, also if that sum is 0.

## Amounts worked out by hand

`by_hand.csv` holds what an agent from another company's model answered to 57 questions. It worked from the law, without seeing the program. The tests compare the two:

- 51 answers matched at once.
- 3 matched after a second reading, marked `second`: we had stated a rule unclearly, and the agent had given these amounts for its other reading.
- 3 can't be compared, because the payment rules refuse that family's month, June 2028.

The agent worked from an earlier version of `facts.md`. The page here is the amended one: since the answers came, rules 3 and 17 have changed, rules 4, 6, 8, 9 and 12 say more and rule 23 is new. Rule 3 changes what the program pays one wife in November and December 2025, and no question is about these two months. The other seven change no amount of the eleven families.

## What the checks cover

`checks.accounts` compares every row with the answer that the payment rules gave: record, person, month and amount, zeros included. A refused month has to have a reason in words and one row for each living member, on a record of theirs. It takes the roles from the same function that `price` uses, so it finds lost or changed rows, but no wrong rule about who gets what. For the eleven families the tests hold the months of every role, worked out by hand from `facts.md`.

The number of calls in the output counts group months, paid or refused, whether the payment rules refused them or this program did. It leaves out the questions about who is entitled.

## Stand-ins

`stand_in_insured` takes the place of the insured-status test. It counts four credits for each year with pay before first eligibility. Its inputs are simpler than the real test's: yearly pay only, and nothing about recent work. It's there to keep the program small.

## Where it departs from the law

A departure can make a payment too high or too low.

- **After a disability benefit** has turned into a retirement or survivor's benefit, SSA also works out the amount as if there had been no disability, and pays from the higher one (POMS RS 00605.005). The program doesn't.
- **The special minimum** for long careers at low pay (42 U.S.C. 415(a)(1)(C)) is left out, so such a benefit can be too low.
- **The start of a disability.** The program lets it begin in the calendar year of the award, the first month of the benefit. The law has a waiting period of five months (42 U.S.C. 423(c)(2)), so for most awards from January to May it began in the year before. Then the year of first eligibility, the years that count and the seven years of reasons 2 and 7 below are wrong, and the amount can be too high or too low. The loop draws such awards.
- **The widow or widower of a worker who died before 62** can get an amount worked out at a later year's wages (42 U.S.C. 402(e)(2)(B)). The program leaves it out.
- **Two records at once.** Somebody with a claim on two former spouses' records gets the larger benefit under the law (42 U.S.C. 402(k)(2)(B)). Here it's the one that the person is already on or, when a benefit starts, the one from the latest marriage that gives a benefit, even if the other would pay more. After a move to another record the reduction for age counts from the move. `not_covered` names these people (reason 6 below). For comparison we assume that each qualifying record starts accruing reduction months when it's first available under our filing rules, including months when another record pays more. The statute leaves this open. For somebody who has claimed on both records, 20 CFR 404.411(a) and 404.407(e) point to it, because each benefit is cut for age before the larger one is chosen. A divorced spouse's months run from the claim, never from 62 (42 U.S.C. 402(q)(6)(A)(ii)). Who claimed on one record alone doesn't get the other one's benefit. The book doesn't say who did, so we assume a claim on each.
- **A marriage after 60** doesn't end a widow's or widower's benefit under the law (42 U.S.C. 402(e)(3)), and a marriage between two people with certain benefits ends neither's (402(b)(3) and (g)(3)). Here any marriage ends a benefit on a former spouse's record. If a marriage after 60 ends, the benefit starts again with a smaller reduction for age than the law's. `not_covered` names the widow or widower (reason 7 below), and not the two people with certain benefits.
- **Pay after the claim** can raise a benefit under the law (42 U.S.C. 415(f)). Here it never does.
- **A widow or widower of 60 or over with a child under 16** can get the mother's or father's rate for a time. The law later takes those months out of the reduction for age (42 U.S.C. 402(q)(7)(D)). The program doesn't.

## Two marriages to the same worker

A divorced spouse needs ten years of marriage "immediately before" the divorce (42 U.S.C. 416(d), 20 CFR 404.331(a)(2)). If the two were married to each other more than once, the program follows the Social Security Administration's manual (POMS RS 00202.005, section A):

- The ten years run from the first wedding to the last divorce, with the gap, if "the remarriage took place no later than the calendar year immediately following the calendar year of the divorce". With more than two marriages it asks this of each gap.
- Ten years before an earlier divorce are enough too, whatever came after it.

The manual's page speaks of living workers. The program does the same for a surviving divorced spouse. That's our reading: 20 CFR 404.336(a)(2) asks for the ten years in the same words, "at least 10 years immediately before your divorce became final".

Only the ten years are counted so. For a benefit soon after the wedding (reason 4 below) each marriage counts by itself.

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
- What the law pays the families that `not_covered` names, with the first of the months asked for in which it's so. `price` refuses only reason 1. It pays the others, and the amounts can be wrong. They need not be: for 3 and 4 `not_covered` doesn't ask whether anything is due, and for 2 it compares amounts before the reduction for age and the family maximum. For 6 and 7 it compares what each record pays by itself, without the family maximum. It also leaves out some of what the law asks or accepts: for 2 that a wedding is a year old; for 4 that somebody had certain benefits before the wedding or could have had them, an adoption, an accident, and a second wedding of the same two (416(b), (c) and (k)); for 5 that another former spouse's record pays more:
  1. A disabled worker with a small child and a year without pay, see above.
  2. A disabled person who could get more on the record of a spouse, or of a former one, than their own benefit is (42 U.S.C. 402(b), (c) and (e) to (g)). The law pays it only on an application, which the book doesn't show. Under 60, a widow's or widower's disability has to begin within seven years of the death, or of the last month with their child in care (402(e)(4)). The book gives only the year in which it began, so the program takes that year's January.
  3. A child under 18 with a stepparent who is paid, or who has died insured (416(e)). Here a divorce ends that tie from its month on, though the law still pays for that month (402(d)(1)(H)). A death doesn't end it.
  4. A death less than 9 months after the wedding, or a spouse's benefit less than 12 months after it, if the two have no child together (416(b) and (c)).
  5. A divorced spouse who could already get a benefit on the record of a worker who hasn't claimed yet (402(b)(4)(A) and (c)(4)(A)).
  6. Somebody with benefits on the records of two former spouses, if the larger of the two (402(k)(2)(B)) is another amount than `price` pays. How many months of reduction each one has is our assumption, see above.
  7. A widow or widower who has married again after 60, or after 50 if disabled by then and within seven years of the death (402(e)(4)). Here too the disability counts from January of its year. For the law that marriage never was, so the benefit goes on (402(e)(3)). `price` stops it.

  Reasons 2, 4 and 5 can also lie before the months asked for. A reduction for age depends on the month in which a benefit starts. If, for one of these three reasons, `price` started one in another month than the law and still pays it, `not_covered` gives the first of the months asked for. For example, a wife claims at 62 in 2023, in the month of the wedding. The law pays her a spouse's benefit from a year later on, with a smaller reduction. `price` keeps the larger one, so she's named for January 2025. Reasons 6 and 7 need no such look: they compare the amounts of the months asked for, and count the reduction for age from the start.
- Some moves from one former spouse's record to another's. The program picks the record of the latest marriage on which the person is entitled, and stays with it while that lasts. When the role changes, it picks again. The person's own claim leads to another record only if it ends the benefit that is being paid. If an increase ends the entitlement, or a January in which the person's own credits start to count, and an earlier marriage's record would pay, it refuses the family, until the person marries again or no former spouse's record is left. If no earlier one would pay, it looks for a record again, month by month.

Nothing here enters the model. A component that faces a gate enters only after it passes.

## The yearly loop

INVENTED DATA here too. The model's own yearly loop, `run_gate` in `open_population/gates.py`, writes a second book of lives, from the end of 2024 to the end of 2034. `opening.py` makes up the people with whom it starts, `steps.py` runs the loop, and `history.py` turns its yearly rosters into a book. It reads no survey record and gives no result: it shows that the parts work together. No program prices this book yet. Only a test does, for the hand-written families in it.

    pytest tests/test_joined_run_loop.py

Two kinds of people go through the loop together:

- **Drawn people** come from 60 households of `draw_invented_frame`, which makes up a table in the layout of the model's starting frame. It gives each person's home, partner, age, sex, weight, pay and benefits of one year. All of that is made up.
- **The hand-written families** above, without family 1: the loop plans claims in whole years, and its husband claims at 64 years and 3 months.

### The steps and their made-up rates

|Step|Function|Made-up rate|
|-|-|-|
|Start|the model's `prepare_opening_di_state`||
|Deaths|the model's `apply_di_aware_mortality`|a year: 0.0002 at birth and 8 percent more with every year of age; three times that for the disabled|
|Age|the model's `advance_age`||
|Marriage|a stand-in, `StandInMarriage`|a year: a divorce for 4 percent of couples; 8 percent of single people look for a partner|
|Births|the model's `LiveRosterFertility` and `append_newborn_packet`, after a stand-in, `link_then_births`|a year: 10 percent at 20 to 40 with fewer than three children, otherwise 0.1 percent from 15 to 49; half are boys|
|Disability|the model's `apply_di_entitlement`|a year: 1.5 percent for those who are 25 to 60 at its start; nobody recovers|
|Pay|the model's `apply_earnings`, with a stand-in, `StandInPay`|0.2 to 1.4 times the wage index at 22, then 4 percent a year more|
|Claims|the model's `apply_claiming`|one plan for life: a claim at 62 to 70, with chances of 30, 10, 10, 10, 10, 20, 3, 2 and 5 percent. It's drawn at 50, or in 2025 for those who are older and have none|
|Homes|a stand-in, `StandInHome`||

- **`StandInMarriage`** takes the place of the model's marriage step. A partner's death ends a marriage, then come the divorces, then the weddings. Single people of 19 to 59 stand in line by year of birth and number, and each takes the next one who isn't a parent, child, sibling or former partner. Left out are the disabled, everybody with a child under 18, and whoever's marriage has changed in that year. So stepchildren stay rare. Sex plays no part, here or in the couples and former couples at the start: about half of them are of one sex, and about half of the newborns have two mothers. The table names parents only for people under 18, so two grown people of one home can marry, whatever they are to each other.
- **`link_then_births`** tells the model's births who has a partner. Only a woman with a partner can have a child. That is a made-up rule, so that every newborn has two parents. Of her children only those count of whom she's the first parent, and at the start only those under 18, because the table names no others. Her draw is the model's own.
- **`StandInPay`** takes the place of the model's estimated earnings process. There is no pay before the year of turning 22, nor from the year of an award or a claim on. Who has no pay in 2024 at 22 or over never has any again. One exception: who is 61 at the start gets a claim plan after the pay of 2025, so a claim at 62 leaves that year's pay.
- **`StandInHome`** takes the place of the model's household step. At a wedding the partner with the higher number moves in with the other. At a divorce that partner moves to a new home. Children under 18 live with the first of their parents who is alive.
- **Two of these four do what the model has no step for yet.** Its marriage step gives each person a status and names no partner, and its household step gives a home's size and no number. The book needs both.
- **Other functions for the same steps.** `engine/assembly.py` puts the model's steps together too, but with other functions for deaths, births and disability: `apply_mortality`, `apply_fertility` and `simulate_reproduction`.
- **Who dies** does nothing else in that year.
- **The loop's own change** from a disability to a retirement benefit happens at 70 and stays out of the book, because a law sets that month.
- **The hand-written families** go through the same functions, with chances of 0 or 1. Only for a birth it's the random number that is set, so that the birth is certain or impossible. The disability step takes chances by age and sex, so the program calls it once for the drawn people and once each for the hand-written people with and without an award in that year. Their marriages, pay and homes come from their book. Only the sex of the child born in 2026 is drawn.

In the loop, the model's functions take their random numbers from its own streams, by the seed, the step, the year and the person's place among all numbers at the start; newborns come after those. So one family more or less changes the luck of others. The table comes from numpy's random numbers for the seed. Every other choice comes from a hash of the seed, the kind of choice, the year if it has one, and the people's numbers. For ages of 80 and over, and for the claims of those with retirement dollars, it's the model's own hash. So neither the order of the rows nor the clock changes anything.

### The drawn people's past

The table shows one year. The rest is made up, and every value is equally likely unless this says otherwise:

- **Age.** The table's 80 stands for 80 to 84, and its 85 for 85 to 95. Ages here and in the loop count calendar years. So by months somebody can have been 15 at a wedding in 2022, and a parent can be less than 16 years older than the child.
- **Singles.** Grown people without a partner at home are widowed or never married if the table says so. All others count as divorced, also those whom the table calls separated, or married to somebody who lives elsewhere.
- **Parents.** Only people under 18 have them: the home's couple, the woman first (of two women or two men the lower number), or else the oldest adult. If one of them isn't 16 to 50 years older than the child, both are unknown.
- **Weddings** of couples came between the year in which the younger one turned 19 and 2022, or in 2022 for younger couples.
- **Former partners.** The divorced of 30 or over pair off by age. Their wedding has the same rule as the couples', and the divorce came after that year and by 2023.
- **Late partners.** Each widowed person of 30 or over gets one, with weight 0 and a number from 201 on. The late partner was of the other sex, was born from 1929 on and within four years of the survivor, and died in 2014 to 2023. The wedding came two calendar years or more before that, and not before the year in which the younger one turned 19. The plan for a claim is at any age from 62 to 70, so some had claimed before they died. They are the second parent of the survivor's children under 18 who were born before the death and are at least 16 years younger.
- **Awards.** Disability dollars in the table mean an award in a year from the one of turning 26 to 2024.
- **Claims.** Who has retirement dollars has claimed at an age reached by then, with the chances above. Who has none claims at a later age up to 70 or, from 70 on, claimed at 70. Nobody under 62 has a plan at the start.
- **Pay** before 2024 is one share of the wage index, 0.2 to 1.4, in every year from 22 to the award or claim. Pay in 2024 is the table's, wages and self-employment together and never below 0, also after an award or a claim.
- **Survivors' and dependents' benefits** in the table change nothing.

`Opening.left_out` names the people for whom something is missing: disability dollars before 26, pay before 22, the divorced and widowed without a former partner, children whose parents are unknown, survivors' and dependents' benefits, and those who are separated or whose partner lives elsewhere, because the book has them divorced.

### From years to months

The loop knows the year of an event. Its month in the book comes from the hash, or for the hand-written families from their book. A drawn month comes from the hash alone. So two children of one mother can be born less than nine months apart, and a child can be born some months before its parents' wedding in the same year.

A claim comes in the month of the birthday. So it can come before a death in the same year. That person has claimed in the book, but not in the loop. The book has no pay and no home for the year of a death.

A person or an event that can't be worked out stops the program.

### What the tests check

1. The table, the opening book and the loop's first roster have the same people, sexes, weights and partners. The table and the roster have the same homes; the book has homes from 2025 on.
2. Nobody comes or goes without a birth or a death, and both parents of a newborn are there.
3. The book alone gives back every December's roster: people, parents, partner, year of award, claim, pay and home. This check sees no months.
4. Partners name each other and share a home, and children live where the rule says.
5. The hand-written families come back as they went in, and are paid the same.
6. Rows in another order give the same book, and a month doesn't come from the year alone.
7. Every step changes a drawn person.
8. The drawn people's past, worked out again by other code, is the same.

The first seven are named `test_check_1` to `test_check_7`, and the eighth `test_check_14`. Two more hold that the steps are the model's own functions with the rates above. One looks at the functions and numbers that the loop gets. The other calls the functions again for each December, with the numbers of this page, and gets the same deaths, ages, births, awards and claims by the next one.
