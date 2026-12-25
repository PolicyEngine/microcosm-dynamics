# Work list

You lead a small group of helper agents. Places in the cloud are few, so one session does what several did before. You don't build or check anything yourself.

## How

1. Read `README.md` beside this page. Then start one helper for each piece below, up to **five at a time**, in the order of the list. Each gets its own clone or Git worktree, its own folder for temporary files, and at most two processes for tests.
2. Give a helper the text of its piece word for word, and these lines: "Read README.md, and the pages that your piece names, from the branch build-briefs-2026-12-24. You've built none of this, so trust neither the code nor its tests. Leave every branch alone that your piece doesn't name. Push after each step, because this account may stop at any time. Nobody can answer questions: if the law or a choice is open, name it under "Open" in the pull request and decide nothing. The whole test files that touch the change are green at the end, with Black and Ruff at 79 characters, and the description stays under 300 words."
3. **When a helper ends, fetch this page again.** The owner adds pieces to it. Start the next one that nobody has taken yet. A piece is taken if a helper of yours has it, if somebody has claimed it, or if it says so here.
   **Claim before you start a helper:** a second session with this page may run at the same time. For piece B, for example: `K=$(git commit-tree -m "claim B $(date -u +%s%N) $RANDOM" $(git rev-parse FETCH_HEAD^{tree})); git push origin "$K:refs/heads/claim/B"`. If the push goes through, the piece is yours. If git rejects it because the branch exists, the other session has it: take the next one. Never force it, and leave the claims standing at the end.
4. Before you count a piece as done: its branch is pushed, its description says what's true now, and the helper named the tests it ran. If something's missing, send the helper back once.
   **Look at the branch once more before each push.** The session that first wrote a draft can wake up when a review is posted, and repair the same points. If its branch has moved, the helper merges that commit, keeps the better version of each point, keeps the tests of both, runs them all, and says in the pull request that two repairs were joined. It never forces a push.
5. **Stop when no piece is left and no helper works.** Don't wait for GitHub's checks, and don't answer notices about them.

Two helpers may work on branches that stand on each other. The one above merges the newest version of the one below at the very end, and runs its tests once more.

## Pieces

**F. Pull request 742** is taken by the owner. Leave its branch alone.

**A. Pull request 756** is taken by the owner. Leave its branch alone.

**B. Pull request 740,** branch `yearly-loop-made-up-families`: made-up families paid month by month under two laws. Check its repair, then carry out the answers. The session that repaired it has finished. Pages: `CHECK.md`, `REPAIR.md`, `answers/740.md`.

**C. Pull requests 773, 774 and 778,** branches `build/run-calendar`, `build/yearly-table` and `build/opening-records`: pieces of the joined yearly run. Check all three. The answers of 773 and 774 are carried out already, so check that too. Those of 778 are yours after the check. Pages: `CHECK.md`, `joined-CHECK.md`, `joined-run-calendar.md`, `joined-yearly-table.md`, `joined-opening-records.md`, `answers/773.md`, `answers/774.md`, `answers/778.md`.

**D. Pull requests 781 and 777,** branches `build/opening-places` and `build/invented-opening`: two more pieces of it. Check both, then carry out their answers. 777 holds pull requests 740 and 742: merge their newest versions at the very end, and those of 773 and 774 too. Pages: `CHECK.md`, `joined-CHECK.md`, `joined-opening-places.md`, `joined-invented-opening.md`, `answers/781.md`, `answers/777.md`.

**E. Pull requests 779 and 780,** branches `build/repair-baselines-2` and `build/repair-births-2`. Merge the newest versions of the pull requests that they stand on first, and check both. Pages: `CHECK.md`, `repair-CHECK.md`, `repair-README.md`, `repair-baselines.md`, `repair-births.md`, `answers/756.md`, `answers/706.md`, `answers/767.md`.

**G. Pull requests 704 and 758** are taken by the owner. Leave their branches alone.

**H. Pull requests 728 and 726,** branches `build/claiming-months` and `build/monthly-claiming`: claiming by month. The outside review asked for changes. Pages: `REPAIR.md`, `answers/728-726-review.md`.

**I. Pull request 694** is done. Leave its branch alone.

**J. Pull requests 695, 696 and 706** are taken by the owner. Leave their branches alone.

**K. Pull requests 705 and 764** are taken by the owner. Leave their branches alone.

**L. Pull requests 708 and 759** are taken by the owner. Leave their branches alone.

**M. Pull requests 745, 747, 748 and 749:** four measures and scores. The outside review asked for changes in all four. One helper, 749 first. Pages: `REPAIR.md`, `answers/745-747-748-749-review.md`.

**N. Pull requests 757 and 760** are taken by the owner. Leave their branches alone.

**O. Pull requests 727, 729 and 763:** starting facts about people. The outside review asked for changes in 727 and 763 and made three points on 729. One helper. Pages: `REPAIR.md`, `answers/727-729-763-review.md`.

**P. Pull requests 699 and 750:** families of recent immigrants, and the gate on their first years. The outside review asked for changes in both. One helper. Pages: `REPAIR.md`, `answers/699-750-review.md`.

**Q. Pull requests 765 and 724:** the retirement earnings test from year to year, and the benefit comparison under any baseline. The outside review asked for changes in both. One helper, 724's first point first. Pages: `REPAIR.md`, `answers/765-724-review.md`.

**R. Pull requests 768 and 703:** five refusals of input, and the projection that meets targets for births and departures. The outside review asked for changes in both. One helper. Pages: `REPAIR.md`, `answers/768-703-review.md`.

**The joined yearly run, second part.** Nine new modules and one page of tables. Each builder reads `README.md`, `joined-CHECK.md` and its own page, and builds on made-up people only. All choices in the pages are settled. A piece starts when what it waits for is pushed; until then take the next one. When a builder ends, a second helper who hasn't seen the work checks it with `joined-CHECK.md`.

**S. All new tables:** `joined-tables.md`. Waits for piece C's repair of 774.

**T. A month for every event, and the book of a run's lives:** `joined-lives-book.md`. Waits for S. This one goes before U to Y, because the first run hangs on it.

**U. The law of a run:** `joined-run-law.md`. Waits for piece C's repair of 773, and stands on 695 and 706.

**V. A person's first amounts:** `joined-first-amounts.md`. Waits for S, and stands on 696.

**W. A quick answer on whether somebody is insured:** `joined-quick-insured.md`. Waits for S, and stands on 695 and 696.

**X. The price of a family group for a year:** `joined-price-group.md`. Waits for T and piece B's repair of 740.

**Y. What's paid, and from which fund:** `joined-payments.md`. Can start when X has pushed its class `GroupYear`, and stands on 705.

**Pieces A to Y are done** (25 December, 12:10 UTC). What's left:

**Z. Which pay counts, for the joined run:** `joined-covered-pay.md`. Stands on 783, 755, 746, 696 and 705. Merge the newest version of each.

**AA. Pay from 2024 on for the people of the start file:** `joined-pay-start-2024.md`. Stands on 783 and 751. Its page asks who fits an earnings law whose last year is 2024. That's this piece too: a small script that fits it on a made-up panel with a seed of its own, never on the run's own people, with one test that the two seeds differ.

**AB. The first joined run:** `joined-joined-run.md`. Stands on 788 and everything under it (789, 786, 783), on 777, 778 and 781, and on 742. It gets the strongest helper and starts at once. 742 gets a repair today: merge its newest version at the very end, and run everything once more. If the run stops because of a difference that no reason explains, that's a result: write the smallest case that shows it into the pull request, under "Open", and don't widen a limit to get past it.

**AC. A second look at the chain from end to end.** Starts when AB is pushed, with a helper who built or checked none of it. Take 60 and 400 made-up homes and four seeds, two laws, 2025 to 2027. Follow ten people of different kinds by hand from the start file to the last payment, with the law's own rules. Then plant ten faults across the modules, one at a time, and see whether the run stops or its tests fail. Write what you find into AB's pull request, repair nothing in the other branches, and list each fault with its place.

**AD. Four finished modules that waited for others.** Their branches hold the new files on the main branch, and no pull request exists yet. Texts: `held/NAME.md` (title and description) and `held/NAME-brief.md` (what the builder was asked for). One helper, one after the other: merge what the module stands on, adapt it to the newest names, run its tests and those of its neighbors, then open a draft pull request with the description brought up to date.
- `build/accounts-feed` stands on 705 and 764.
- `build/earnings-recorder` stands on 755.
- `build/ssi-inputs` stands on 768.
- `build/insured-awards` stands on 754 and 769. 787 answers insured status by a count first: say in the description how the two fit together.

**AE. The same fault in a sister module (issue 782).** Pull request 724 repaired it in `cola_track_a/benefits.py`: a spouse's or widow's amount that only the changed law makes payable was dropped. `fra68_track/benefits.py` has the same two lines. Repair it there in the same way, as a draft pull request of its own on the main branch: the old behaviour stays the default under a name that says what it does, and nothing that older runs computed moves by a byte. Then count, on the project's made-up people only, how many people each of the two comparisons drops and by how much the average moves, and write that into the pull request.

**AT. Do the repairs repair what they say? Hold them against the known answers.** Pull request 790 sends invented people through whole projections and compares 161 results with answers worked out beforehand; 53 fail as expected, each with a named fault. The open repairs are 754, 755, 756, 761, 764, 766, 767, 768, 769, 770 and 771. One helper, one repair after the other, on scratch branches of your own that nobody merges:
1. Merge 790 and the repair on the newest main branch and run `tests/known_answers`. Strict marks that turn red as "passes unexpectedly" are the repair at work.
2. Write a table: the repair, the checks whose fault its description claims to repair, the checks that turned, and the checks that should have turned and didn't, or turned without a reason. For each of the last two kinds, read the code and say why. **An answer or a tolerance never changes.** If you think an answer is wrong, say so and leave it.
3. Where a repair renames or replaces what `feed.py` calls, adapt `feed.py` on that scratch branch, and only the feeding: the helper may never supply what the model should work out itself.
4. Then merge all repairs together in the order 756, 754, 755, 761, 766, 767, 768, 764, 769, 770, 771, solve the conflicts, and run once more. Which checks are still red with everything merged? That list is the result that matters most.
Push the changes to `feed.py` and the marks as one draft pull request on top of 790, with the table in its description, titled "Take off the marks that the repairs earn". A repair that doesn't do what it says gets a comment on its own pull request with the check's name and both numbers, and its sweep helper or the next one repairs it.

**AU. WITHDRAWN (12:40Z).** The three modules exist already, in pull request 728, and their repair is done. Whoever has begun: push nothing, open no pull request, and take another piece. If you found a fault in the brief, or a place where 728 differs from it, write it as a comment on 728.

**A sweep of drafts before their first outside reading:** `SWEEP.md`, one helper for each line.
- **AF.** 783, 784 and 785.
- **AG.** 786 and 787.
- **AH.** 789 and 788. Starts when AB has pushed. One more thing for `price_group.py` (issue 794): the widow or widower of a worker who took an early old-age benefit, then got a disability benefit and died before full retirement age. Until the month in which the worker would have reached that age, the limit of 402(e)(2)(D) and (f)(2)(D) is the worker's amount after the early months: basic amount 1,500.00, nine months early, 1,425.00. Test that by hand. **From that month on, the owner has settled a reading:** the months after the death stay out of the reduction if the disability benefit was still running at the death, so the limit stays 1,425.00. The manual's page on the case (RS 00615.320, part B.3) bases it on "the converted RIB rates", which supposes that the benefit ran on. A general sentence of RS 00615.598, part B, would give 1,162.50. The reading's name is `us:oasdi-arf-dib-months-after-death`: put it into a field `readings` (a tuple, empty otherwise) of every result that uses it, for widows and widowers alike, count those people, and quote both pages under "Open". Nobody is refused for it.
- **AI.** 773, 774 and 778.
- **AJ.** 777 and 781.
- **AK.** 737 and 761.
- **AL.** 762, 746 and 772.
- **AM.** 770, 775 and 776.
- **AN.** 767, 780 and 779.
- **AO.** 771 and 740.
- **AP.** 754 and 769.
- **AQ.** 755 and 766.
- **AR.** 725, 751 and 707.
- **AS.** 700 and 702.
