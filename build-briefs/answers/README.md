# Settled questions of the open drafts, and how to carry them out

Each page here belongs to one draft pull request, by its number, and holds the owner's answers to that draft's open questions: what changes in the code, which tests come first, and the words of the description. You carry them out on the draft's own branch. You've built none of it, or you say so.

1. **Look first.** If the branch had a push in the last hour, leave it alone and take the next page. If a page's changes are there already, go on.
2. **Read** the page, the pull request's description, the module and its tests. `build-briefs/README.md` and `build-briefs/CHECK.md` give the rules of this repository; they hold here.
3. **Merge first** what the page names under "Order", or `master` if it says so.
4. **Tests first.** Write each named test, see it fail on the code as it is, for the reason that the page gives, and only then change the code. Work out the page's numbers again yourself. If yours differ, build what the page means, and say so in the pull request.
5. **Plant the page's faults,** one at a time, and see the named test fail.
6. **If a page is wrong or leaves two readings,** don't choose: refuse by name in the code, and put the question under "Open" with a case.
7. **The description** becomes the page's words where it gives them. Replace, don't append, and keep it under 300 words. State what the code does now, not its history.
8. **Push after each step.** The pull request stays a draft. `tests/tier_counts.json` and the list in `scripts/first_estimates_birth_evidence.py` stay as they are; the owner adds those lines.

Made-up data only, and none of the files that `build-briefs/README.md` closes. No input with a year outside 1900 to 2200 in any test, and no test that needs more than 1 GB of memory.
