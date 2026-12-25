# Award disability benefits to insured people only

**Agent-written for Max**, by Claude Code for Max Ghenis.

Today anybody from 18 to retirement age can be awarded a disabled worker's benefit. This new module, `insured_awards.py`, asks the insured-status rule first and awards to insured people only. Recoveries, conversions and draws stay the same. People whom the rule can't settle get no award and are counted separately, with the reason. No existing file changes, so no run uses it yet.

**It refuses** tables with missing or overlapping cells, bad numbers, a wrong unit or the wrong base; draws that go by row; and records that contradict the person. `BAD_CELL`, for a malformed cell, is an extra code.

**Tests:** 87, all passing on GitHub.

- With everybody insured, three years equal today's step in every cell.
- For 200 invented careers, a separate count of quarters gives the same statuses (66 insured, 107 not, 27 unsettled) and the same 17 awards.
- All five planted faults were caught.
- 431 tests in three neighbouring files pass.

**Open questions**

- In which months must a person be insured? The model draws a year.
- The repository has no award rates per insured worker or insured shares.
- Pay after 2027, even zero, is unsettled unless the caller counts the quarters.
- The rule stops the run if an earlier disability period lasts into the month asked.
- A million questions take hours.

Two checks fail until the owner lists the new files.

**Second check**

A second Claude agent checked this against the brief and the law. The module needed no repair and is unchanged.

- **Its own 12 tests pass** (not in this pull request). They compare 600 invented careers with its own count of quarters, some under 31 or with an earlier disability period. They also check the step against one person at a time and inside the projection loop.
- **Five more planted faults** all got past the first 81 tests. Five added tests now catch them: the logged chance, the first unsettled month, the note on unknown years, the lowest award age, and "no earlier period" filled in by a convention.

**Also open**

- Only the birth year is compared with the frame, not the month.
- An earlier disability period that began without insured status leaves the person unsettled, under the reason `disability_boundary_assignments_unsupported`.

Written by Claude Opus 5.6.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
