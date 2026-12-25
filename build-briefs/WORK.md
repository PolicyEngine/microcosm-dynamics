# Work list

You lead a small group of helper agents. Places in the cloud are few, so one session does what several did before. You don't build or check anything yourself.

## How

1. Read `README.md` beside this page. Then start one helper for each piece below, up to **five at a time**, in the order of the list. Each gets its own clone or Git worktree, its own folder for temporary files, and at most two processes for tests.
2. Give a helper the text of its piece word for word, and these lines: "Read README.md, and the pages that your piece names, from the branch build-briefs-2026-12-24. You've built none of this, so trust neither the code nor its tests. Leave every branch alone that your piece doesn't name. Push after each step, because this account may stop at any time. Nobody can answer questions: if the law or a choice is open, name it under "Open" in the pull request and decide nothing. The whole test files that touch the change are green at the end, with Black and Ruff at 79 characters, and the description stays under 300 words."
3. **When a helper ends, fetch this page again.** The owner adds pieces to it. Start the next one that nobody has taken yet. A piece is taken if a helper of yours has it, or if it says so here.
4. Before you count a piece as done: its branch is pushed, its description says what's true now, and the helper named the tests it ran. If something's missing, send the helper back once.
5. **Stop when no piece is left and no helper works.** Don't wait for GitHub's checks, and don't answer notices about them.

Two helpers may work on branches that stand on each other. The one above merges the newest version of the one below at the very end, and runs its tests once more.

## Pieces

**F. Pull request 742,** branch `projection-2024-to-2027`: benefits from 2024 to 2027. This one comes first. The second outside review asked for changes: five serious points and four smaller ones. Pages: `REPAIR.md`, `answers/742-review-2.md`.

**A. Pull request 756,** branch `build/repair-baselines`: chances of dying in the 2026 baselines. An outside review approved it and found eight smaller points. Pages: `REPAIR.md`, `answers/756-review.md`.

**B. Pull request 740,** branch `yearly-loop-made-up-families`: made-up families paid month by month under two laws. Check its repair, then carry out the answers. An earlier session may still be paying the last of its families: push only once the branch has been quiet for ten minutes, on top of the newest commit. Pages: `CHECK.md`, `REPAIR.md`, `answers/740.md`.

**C. Pull requests 773, 774 and 778,** branches `build/run-calendar`, `build/yearly-table` and `build/opening-records`: pieces of the joined yearly run. Check all three. The answers of 773 and 774 are carried out already, so check that too. Those of 778 are yours after the check. Pages: `CHECK.md`, `joined-CHECK.md`, `joined-run-calendar.md`, `joined-yearly-table.md`, `joined-opening-records.md`, `answers/773.md`, `answers/774.md`, `answers/778.md`.

**D. Pull requests 781 and 777,** branches `build/opening-places` and `build/invented-opening`: two more pieces of it. Check both, then carry out their answers. 777 holds pull requests 740 and 742: merge their newest versions at the very end, and those of 773 and 774 too. Pages: `CHECK.md`, `joined-CHECK.md`, `joined-opening-places.md`, `joined-invented-opening.md`, `answers/781.md`, `answers/777.md`.

**E. Pull requests 779 and 780,** branches `build/repair-baselines-2` and `build/repair-births-2`. Merge the newest versions of the pull requests that they stand on first, and check both. Pages: `CHECK.md`, `repair-CHECK.md`, `repair-README.md`, `repair-baselines.md`, `repair-births.md`, `answers/756.md`, `answers/706.md`, `answers/767.md`.

**G. Pull requests 704 and 758,** branches `build/beneficiary-type` and `build/benefit-totals`: types and totals of benefits. The outside review asked for changes. Pages: `REPAIR.md`, `answers/704-758-review.md`.

**H. Pull requests 728 and 726,** branches `build/claiming-months` and `build/monthly-claiming`: claiming by month. The outside review asked for changes. Pages: `REPAIR.md`, `answers/728-726-review.md`.
