**Agent-written for Max**, by Claude Code for Max Ghenis.

Two reports set deaths beside published numbers, without pass or fail.

- `projected_deaths_check.py` compares a projection's deaths by year, sex and age band with the 2026 Trustees Report's chances and the 2010 and 2023 life tables of the National Center for Health Statistics (NCHS). Its record fits the empty place in `build_mortality_anchor_disclosure`.
- `disabled_worker_deaths_check.py` gives Social Security's rolls of disabled workers the model's death rates, beside Table 50's deaths for 2007, 2008 and 2023. `scripts/report_disabled_worker_deaths.py` writes it to a new file; no result is given here.

**Refused, by name:** missing or repeated rows, unusable values, uncovered years, log cells of several ages, unnamed sources, changed tables, rates by award year, and rates fitted to Table 50.

**Tests:** 136 passed on GitHub. An invented 30 deaths among 1,500 men come out 16.07 percent above the Trustees' and 17.86 above NCHS's. The chances match both publishers' printed person-years, and the moved rates match the mortality step within 1e-12. Named tests caught the five planted faults. Of the called modules' tests, 182 pass and one is skipped.

**Open:**

- Nothing in the harness passes a record to the disclosure yet, and its text always names NCHS as the source.
- `from_cell_log` also needs the log's `band_upper`, to see whether a cell is one age.
- Deaths in the year of birth are missing.
- The test counts and the birth-evidence list need their lines.

## Second check

Another session, which built none of this, worked out both hand cases again from the published tables and wrote 60 test cases of its own. Two repairs:

- The first module's text said that deaths in the year of arrival are in no row. The loop adds scheduled entries before that year's mortality step, so they are. The text now says so.
- A table file that isn't JSON gets the named refusal.

Of five more planted faults, the tests caught one. Five new tests catch them all: unequal weights, each December's last age, each year's chances, the script's chances, and the order of the reasons for leaving people out.

**Open:** the 15 new cases passed on a small copy of the repository. GitHub hasn't run them, nor the tests that read the whole source tree.

**Question:** should people whom the loop adds in a year count in that year?

Written by Claude Opus 5.6.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
