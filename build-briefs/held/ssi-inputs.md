# Value retirement accounts for SSI and count refused people

**Agent-written for Max**, by Claude Code for Max Ghenis.

The SSI runner refuses every household with retirement savings or somebody under 65, and nobody counts the people left out.

- `account_values.py` values the accounts of people aged 65 or over with `assess_retirement_fund` and adds the values to the owner's bank assets, which the engine counts.
- `person_status.py` runs the cases and gives everybody an age status and an outcome.

**Refused by name:** accounts of owners under 65 (or over 120, where the rule ends); unknown, invalid or contradictory facts; an invalid bank balance; an unsettled periodic benefit; a counted account whose owner also has `retirement_distributions`; cases that share a `case_id`.

**Tests**, on invented data: 168 new ones pass, and 909 of the called modules' (one skipped). SSA's $4,000 example with an invented $200 penalty counts as $3,800. All 32 combinations of four facts match a table from the manual's words. 500 drawn accounts stay within what can be withdrawn, and 500 drawn cases lose nobody. Twenty planted faults each fail a named test.

**Open:**

- Is a withdrawal from a counted account income, or a resource in another form (20 CFR 416.1103(c))?
- Households with anybody under 65 stay refused.
- No starting population has the account facts yet.
- Callers must keep this money out of the bank, stock and bond inputs.

Two checks fail until the owner adds the files to the test counts and birth-evidence list.

**Second check**, by a session of Claude Opus 5.6 that built none of this:

- Both worked examples redone by hand, owners sharing a home, boundary values, and 400 drawn cases against a separate reading of the refusals. All agree, and the two modules are unchanged.
- Six more planted faults got past the first tests, such as a second account's value lost or an account listed under the wrong person. Six added tests catch them.

It leaves three questions open:

- Facts about somebody who has no account refuse the case. Is that wanted?
- The runner accepts negative `retirement_distributions`. Should it?
- One NumPy integer among a case's inputs makes the runner refuse the whole batch, because it can't be written as JSON. Who converts it?

Written by Claude Opus 5.6.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
