# Benefits from 2024 to 2027: repairs after the second outside review

Pull request 742, branch `projection-2024-to-2027`. The second review is the newest comment "Agent review for Max" there. It confirmed all ten repairs of the first round and found five serious points and four smaller ones. A third round will look at nothing but these, so repair them completely.

1. **Two children in care.** Look at every child who's in the widow's care for evidence that a benefit is paid on the late husband's record, before you choose one. One such child is enough for the minimum of 75 percent (manual page RS 00615.340, 42 U.S.C. 402(q)(5)(D) or wherever the captured text has it). Case: the reviewer's wife of 59 with children of 11 and 7 gets $1,500, not $1,430. The same with the ages swapped, and with three children.
2. **Care that ends in the year of a recovery.** Settle who's in care first, then work out her benefit. Case: she recovers at 61 in the year in which her child turns 16, or dies: $1,430. If the child turns 16 a year later: $1,500 in the first year, then $1,430.
3. **Retirement and disability recorded together.** Read 42 U.S.C. 402(q)(3)(E) in `tests/data/track_b/arf_recompute_sources/lii_usc_402q_415f_excerpts.txt`. If somebody was entitled to a retirement benefit before the widow's benefit, the whole widow's benefit is reduced under paragraph (1). So (E) comes first, before the split of (C). Case: 63 years old, $700 retirement, $300 disability, $2,000 unreduced: $674.29 added, not $723.14. Work it out yourself. That the file records two benefits of her own at once, where the law pays the larger one, stays as recorded. It's a named assumption, and the run counts the people it concerns.
4. **Reasons that contradict the household.** `worker_not_paid` needs the linked worker's own entitlement to have ended in that year. `reached_18` can only end or lower a child's benefit, never raise it. Go through every reason in the same way: whose entitlement ended or changed, by which event, and in which direction the amount may move. Put that into one table in the module, and let the checker read the table. A test walks through each line of it with one right and one wrong case.
5. **A missing claim status of a known late partner** is refused as wrong input by name, `None` and `pd.NA` alike. "Not known" is a word of its own, and gives the unknown outcome instead of `partner_not_paid`.
6. **Three more contradictions,** all refused: `started` with nothing paid; a first payment in 2027 on a row of 2024; another person as the late spouse with the same amount.
7. **The faults that got through:** add the two-child cases, the replacement of a child by another one on another record, and the recovery in 2026 (seed 2, a man of 51, chances .4 and .3, draw .45472, right answer .5).
8. **The printed text on credited months** says: months in which the minimum really raised the payment.
9. **The comments on sources** name the captured text of 402(q), and no longer say that it's missing.

**What the checker promises.** Write it into its docstring as a list, one line for each promise, and let the description claim just that. It guards against mistakes of this program and of the tables handed to it. It isn't meant to catch every table that somebody could invent.

Look for each fault elsewhere too, above all 2 (any order of events within one year) and 4. Then compare the made-up people before and after: say how many amounts moved, and why each did.

Pull requests 770, 775, 777 and others hold this branch. Leave them alone: their own sessions merge your newest version.
