# How to build these repairs

An audit of Microcosm Dynamics, PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits, found 58 faults where two modules meet. Each part is right alone, and together they give a wrong amount. The files `repair-NAME.md` beside this one say how to repair them, group by group. `README.md` in this folder holds too: its rules for all pieces, invented data only, and the list of files that stay closed. This page changes a few things.

**Read in this order:** this page, your group's page, then `repair-nine-more.md` where your page names it.

**The one rule above all: finished results stay as they are.** A finished run reproduces to the byte with the old rule. So a new rule gets a new name, and your page says which existing files may change. Change no other. If you find that a finished run or a test with a stored hash would move, stop that item, say so in the pull request, and go on with the next.

## The owner's answers, which win over the pages

1. `starting_stock/__init__.py` may change.
2. **Known years:** a year filled from its two neighbors and a year from an earnings model count as known, as in the finished runs, and the output shows both shares. A corrected run beside a finished one keeps the coverage rule and counts the people who fail it.
3. **Girls born in the run** join the fertility step at 15. The rule needs no forward earnings. The design note's section 3.6 gets the rule and one sentence: every year from 2040 on rests on it, and such years are conditional and never validated.
4. **The taxable maximum for 2027:** the 2026 baselines keep the Trustees' path ($190,200). A run that takes the announced increase of December 2026 takes the announced maximum ($192,300) too, and says so in its output.

## For each group, one after the other

1. Check the page against the code. If a line, a name or a hand number is wrong, the code or the law holds: say so. If a rule leaves two readings, take none, refuse by name and list the question.
2. Branch `build/repair-NAME` from the newest `origin/master`. If it exists already, look at its last push: less than an hour ago means that somebody is at work, so skip it; otherwise go on from it. **Push a first commit within ten minutes, and push after each step.** This account may stop without a warning, and only what you pushed survives.
3. **Tests first.** Each fault gets a test that fails on the code as it is, by the hand case on your page. Then the repair. Then the byte tests that your page asks for: old names, old inputs, old outputs.
4. Plant your page's faults, one at a time. A named test must fail each time, and pass again after.
5. Run your tests and the test files of every module that you changed and of its callers. Black at 79 characters, Ruff.
6. **A draft pull request,** at most 300 words: what went wrong for whom, with one example in dollars or people; what the code does now; which results can't move and why; the tests' numbers; what stays open. It names the public issues that it repairs as "Part of #N", or "Closes #N" if nothing of the issue is left. The audit's issues are #709 to #723, #730 to #736, #738, #739, #752 and #753: find yours by their titles. No label of ours, such as a fault's number, a group's name or a letter. Start it with "**Agent-written for Max**, by Claude Code for Max Ghenis." and end it with "Written by Claude Opus 5.6." and the line `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
7. If your page has a second pull request, build the first only, and list in it what the second needs.

A checker who has built none of it comes after you, and then an independent reviewer. The pull requests stay drafts.
