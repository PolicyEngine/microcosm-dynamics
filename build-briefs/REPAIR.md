# Repairing a pull request after its outside review

An outside reader (another model, which saw only a copy of the files) reviewed the pull request. The review stands there as a comment: "Agent review for Max". The page `answers/NUMBER-review.md` says what the owner decided about each point.

1. Read `README.md` beside this page for the rules, then the piece's own brief if there's one, the review's comment and the answers page. Read comments with `git` and plain web requests to `api.github.com/repos/PolicyEngine/microcosm-dynamics/issues/NUMBER/comments?per_page=100`, or with the GitHub tools that you have.
2. **Believe neither side.** Work each finding out by hand first. If the reviewer is wrong, leave the code, add the case as a test if there's none, and say in the pull request why.
3. For each finding that holds: a test that fails before, then the repair, then a push. A repair that only refuses more than before needs a reason in the module's docstring.
4. Look for the same fault elsewhere in the change. A reviewer names one place.
5. Plant five faults of your own in the lines that you changed, and see named tests fail.
6. Run the whole test files that touch the changed modules, with Black and Ruff at 79 characters.
7. The description stays under 300 words, says what's true now, and drops what's settled. One line in it says: "The outside review of COMMIT found N points; they're repaired in COMMIT." with "said VERDICT" if it approved.

Leave the branches of other pull requests alone. A second outside review follows, so nothing merges now.
