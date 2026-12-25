# Facts for the questions

INVENTED DATA. No person, wage or increase here is real.

The agent that worked out `by_hand.csv` got this page and the families as CSV files; `families.py` holds the same families and questions. After its answers came, we changed rules 3, 4, 6, 8, 9, 12 and 17 and added rule 23. Rule 3 said that credits are paid in full from the first month, and now follows the law. That changes what the program pays person 112 in November and December 2025, and no question is about these two months. Rules 4, 6 and 8 now say where the run departs from the law, rule 9 what the program does, and rule 12 whose months count. Rule 17 ended the benefit for the care of a child at 60 for everybody, which was wrong; nobody in the eleven families has such a short marriage. Rules 4, 6, 8, 9, 12, 17 and 23 change no amount of these families.

**The question.** For each row of `questions.csv`: how many dollars of Social Security benefits is this person paid for this month under this law? Count every benefit that the person gets for the month, on any record. Answer 0 if there is none. The law is the Social Security Act as it stands for months from 2025 on, except for what this page says.

**The tables.** Months are written year-month. An empty cell means: parent unknown, still alive, never disabled, no claim plan, still married. Nobody without a death month dies before 2035. `careers.csv` gives pay in dollars for each year; `homes.csv` says who lives together in each year.

**Money.** Whole dollars a month, before any Medicare premium or tax. Each benefit is rounded down to a whole dollar by itself, and a person with two benefits gets the sum of the two rounded amounts.

## Made-up parameters

- The national average wage index is 2800 × 1.04^(year − 1951) dollars for every year from 1951 to 2060, not rounded. It takes the place of the real index everywhere in the law, 1977 included. The law's own 1979 dollar amounts stay as they are.
- No yearly limit on taxed pay ever binds.
- Benefits rise by 2.0 percent every December from 1983 to 2034, starting with that December's benefit. The first rise that counts for a worker is the one in December of the year of first eligibility.

|Year of birth|Full retirement age under `today`|Under `changed`|
|-|-|-|
|1957|66 years 6 months|the same|
|1958|66 years 8 months|the same|
|1959|66 years 10 months|the same|
|1960 to 1964|67 years|the same|
|1965 or later|67 years|66 years|

The changed law holds for all months and for a person's own and spouse's benefits. It leaves the full retirement age of widows and widowers as it is in the statute, and changes nothing else.

## The run's own legal choices

1. Everybody is born on the 2nd of a month, so a person has reached an age for the whole of the calendar month in which the birthday falls.
2. A person's own retirement benefit starts in the month in which they reach `claim_age_months`, and never earlier or later.
3. Credits for waiting past full retirement age count up to the month before the claim. Each year pays those from before its January, and from the month of turning 70 on all are paid. Widows, widowers and surviving divorced spouses get all of them at once.
4. `award_month` is the first month of a disability benefit. The disability began in the same calendar year, and it never ends before full retirement age. (The law has a waiting period of five months, so for most awards from January to May it began in the year before: 42 U.S.C. 423(c)(2). The amount can then be too high or too low.)
5. A claim plan has no effect for somebody who was awarded a disability benefit first.
6. A disability benefit becomes a retirement benefit of the same amount in the month in which the worker reaches full retirement age under the law in question. (The law compares that amount with the one worked out as if there had been no disability, and pays from the higher: POMS RS 00605.005, B.3 and C.4. The run leaves the second one out. It bears on families 6 and 7.)
7. The year of first eligibility is the year of the award; without one, the year of death if the worker died before 62; otherwise the year in which the worker turns 62.
8. The basic amount set at a disability award outlives the worker: every survivor's benefit starts from it, the widow's or widower's included. (The law can give the widow or widower of a worker who died before 62 a higher amount, worked out from the worker's pay at a later year's wages: 42 U.S.C. 402(e)(2)(B) and (f)(2)(B). The run leaves it out. It bears on family 6 from 2033 on.)
9. Pay counts up to the year before the first award or claim, or through the year of death if there was neither. Later pay never changes an amount.
10. A worker counts as insured, for every kind of benefit, if four times the number of years with pay before the year of first eligibility is at least the number of years after the one in which the worker turned 21 and before the year of first eligibility (at least 6, at most 40). There is no other test, such as one of recent work.
11. A husband or wife without a child in care starts to get a spouse's benefit in the first month in which the worker is paid and they have reached their own claim month or, if disabled, full retirement age. A divorced spouse starts by the same rule, so never before the worker is paid. A husband or wife who cares for the couple's child under 16 gets the benefit at any age, not reduced for age.
12. A divorced spouse, or a surviving divorced spouse from 60 on, needs 120 months of marriage and must be unmarried. The 120 months are those of one marriage. Two marriages to the same worker that reach them only together don't occur here.
13. A widow or widower gets a survivor's benefit from the month of the death or from the month of turning 60, whichever is later, whatever their own claim month, and only while unmarried.
14. Reductions for age are fixed by the age in the month in which that kind of benefit starts. Turning from a spouse into a widow starts a new kind.
15. A disabled adult gets nothing on another person's record before the disability benefit has become a retirement benefit.
16. An adult uses one other person's record at most: the current spouse's, otherwise that of the latest marriage that gives a benefit.
17. A widow, widower or surviving divorced spouse under 60 gets a mother's or father's benefit while unmarried, if the child of the two is under 16. A surviving divorced spouse who was married for less than 120 months gets it from 60 on too. Every parent counts as caring for their own child under 16, wherever the child lives.
18. A child is entitled on the record of each parent who is paid or dead, until the month before the 18th birthday. There are no benefits for students, stepchildren or disabled children.
19. A worker gets nothing for the month of death. Survivors are paid from that month on. A marriage counts for the months before the one in which it ends.
20. Every marriage here lasted long enough for the law's one-year and nine-month rules.
21. Nobody loses a benefit because of work, a public pension or anything else outside these tables.
22. All months before 2025 count as known: no family carries a protected amount from them into 2025.
23. The run leaves out the law's special minimum amount for long careers at low pay (42 U.S.C. 415(a)(1)(C)), so such a benefit can be too low.
