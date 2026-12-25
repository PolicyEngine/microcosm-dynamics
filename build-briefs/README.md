# How to build these pieces

This branch holds briefs for small, separate builds in Microcosm Dynamics, PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Each file beside this one is one piece. Don't merge this branch, and don't copy the briefs into yours.

Nobody can answer questions while you work, so the briefs hold everything that you need. **If a brief isn't here, or says that the piece shouldn't be built now, skip that piece.** If that leaves you with nothing, push a branch `build/NAME` for your first piece with one file, `NOTE.md`, that says what you didn't find, and stop. Don't make up a task.

## For each piece, one after the other

1. Read its brief in full, and check the functions that it names against the code. If the code differs from the brief, the code holds. Say so in the pull request.
2. Make a new branch `build/NAME` from the newest `origin/master`. If that branch or a pull request for the piece exists already, skip the piece. **Within ten minutes, push a first commit:** the test file, or a short plan as a file that you take out again later. Nobody can see that you're working otherwise.
3. Write the tests first and see them fail. Then write the code. Push after each step that works.
4. Open a draft pull request against `master`, as the brief's last paragraph says. End its description with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`, and each commit message with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.
5. Plant the brief's five faults one at a time, see the named test fail for each, and take them out again. Give the results in the pull request.
6. Read your own change once more from start to end as a stranger would, and correct what you find. Then go on to the next piece. If one gets stuck, push what you have, say in its pull request what's missing, and go on.

## Rules for all pieces

- New files only, unless the brief says otherwise.
- Invented data only. No survey file, no download of data, and no request to a government site. If a rule or a figure is missing, raise a named refusal and list the question.
- Don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`, and no file whose name holds `depletion_cut`, `adjusted_poverty`, `uniform_cut_track_u`, `mint8_table_user_guide`, `m6_projection_engine`, `minimum_benefits_comparison`, `urban2010_`, `boomers2004_` or `trust_fund_interest_rates`. Code and tests may import what they need. They hold results of finished tests, and a builder who knows those can't build a piece that a later test has to judge.
- Each piece needs an independent review before it merges, so it stays a draft.
- Two checks on GitHub fail until the owner adds two lines: the test counts (`tests/tier_counts.json`) and the birth-evidence file list. That's expected. Don't edit those files.
- Work labels such as WP1, OP5 or R7, and the names of other models, stay out of titles, pull request texts, names and comments, unless a brief puts one into the code itself.
- Don't comment on other pull requests or issues.
- **Don't wait for GitHub's checks.** They take about an hour, and other sessions need your place in the cloud. Run the tests here, push, and stop as soon as your last pull request is up. If a notice about a check wakes you later, answer in one line and stop again.
