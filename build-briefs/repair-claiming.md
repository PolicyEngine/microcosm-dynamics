# Claims among the months still ahead, with full retirement age as its own outcome

Faults 1, 6 (new claims), 8 (the refusal) and 33.

## 1. What it's for

`engine/claiming.py` draws a claim age from 62 to 70 for everybody who hasn't claimed, also from ages that are past. Those people all claim in the first projected year. It takes claims at full retirement age (FRA) as claims at 66 and 0 months, and the table's row from the year of the draw. This group adds a step that draws a **month** among those still ahead, under the law at each person's birth date.

## 2. What to build

It stands on `claim_months.py` (pull request 728, branch `build/claiming-months`, with `not_before` and `at_fra`) and on `outside_process` (pull request 754, branch `build/repair-disability-domain`).

**New module `src/populace_dynamics/claiming_by_month.py`**

`claim_by_month(frame, context, rng, *, months, last_row, seed, claim_log=None)` is a claiming step for `PeriodModules`. `months` maps a sex and a claim year to a `ClaimMonths` from `quiet_months`, before `at_own_fra`. **`last_row` is the last year whose row is used, and has no default:** 2020, and 2019 in a second run, because 2020 was the first year of the pandemic (the owner's ruling). The run's record names it.

1. **Who is asked:** people without `claimed`, `di_entitled` or `di_converted`, from the year in which their first claim month falls (744 months of age for births on the 2nd of a month, 745 for all others; 42 U.S.C. 402(a)). Nobody whom `outside_process(frame, "claiming")` names is asked. Conversions at FRA go through without a draw, as today, for everybody.
2. **Nothing left, before any row or FRA is looked up:** whoever has reached month 840 by 31 December of the year before stays unclaimed, `claim_plan` "no_month_left". Waiting past 70 earns nothing (402(w)(2)(A)), but nobody may invent a claim either.
3. **The plan** is drawn once, in the first year in which somebody is asked. The FRA comes from the birth date (`fra_birth_year`, `fra_months`), and `at_own_fra` moves the pile there.
4. **Months ahead:** the first is January of the year, or the first claim month if that's later. Going up by year of age, the chance of a claim within a year of age is what's still ahead of its share, over that and all later shares. **The row is that of the calendar year in which this year of age begins** (33), or `last_row` if that's earlier. With one row, this is the share among the months ahead. One word from `draw_word(person_id, draw_seed, "month")` picks the month. `draw_seed` comes by SHA-256 from `seed` and `context.draw_index`: otherwise every draw of a run would have the same claims.
5. **What it writes:** `claim_age_months` (`Int64`), `claim_at_fra` (bool), `claim_age` (months // 12), `claimed`, and `claim_year`, the calendar year of that month, not of the birthday. `claim_log[year]` counts people and weight outside and without a month left.

**Birth date.** The step reads `birth_month`, as the disability step does, and `birth_day`. `draw_birth_dates(person_ids, birth_years, *, seed)` in the same module gives even dates by SHA-256 for frames that have only a year, with the label `BIRTH_DATE_DRAWN`.

**`baselines/track_a.py`.** Its invented people start in 2008 and 2010, before the first quiet row, so the new step can't serve them. `project_track_a` gets the argument `claiming`, without a default under the 2026 baselines: `CLAIMING_RULE_UNSTATED`. `"old_whole_ages"` keeps today's step; `"by_month"` puts the new one into a copy of the module set and stops by name if a row or an FRA is missing. Under `TR2008Legacy` only `"old_whole_ages"` goes. `inputs_provenance["baseline"]["claiming_rule"]` names the rule.

## 3. What it refuses

`ClaimingPlanError(ValueError)` with a `code`:

- `CLAIM_HISTORY_MISSING` (8): no `claimed` or `claim_year` column, or `claimed` missing for somebody asked whose first claim month lies in or before this year. For everybody younger it's false by law, so births and arrivals don't stop the run.
- `BIRTH_DATE_MISSING`; `ROW_MISSING` (a year before 2009); `PLAN_WITHOUT_MONTH`: a whole-age plan from the old step.

## 4. Tests, before the code

By hand: men, the row of 2020 without conversions (62: 23.5, 63: 5.8, 64: 6.1, 65: 10.6, at FRA 19.5, 66 after FRA 5.0, 67 to 69: 7.0, 70: 6.1; together 83.6), even months, unclaimed on 31 December 2024.

| Case | Old step: claims in 2025 | Right |
|---|---|---|
| 1. Born 15 June 1961: 762 months are past, and 2025 holds months 763 to 774 | 0.4234 | 5.975 / 56.7167 = 717/6806 = 0.1053 |
| 2. Born 15 August 1958, FRA 800, in April 2025: 797 to 808 | 0.8712 | 46835/70848 = 0.6611. Month 800 has 0.5577: the pile, 0.5450, and a month of claims after FRA, 0.0127 |
| 3. Case 2 by whole ages, plans of 66 left out | – | 0.1781 is the trap: it shuts out all claims at FRA |
| 4. Born 15 March 1960, plan at FRA | 66, claimed in 2026, factor 0.9333 | month 804, March 2027, factor 1 |
| 5. Born 1953, 71, unclaimed; a widow born in 1935, unclaimed | claim in 2025 | "no_month_left", counted, no refusal |
| 6. Born 1949, `claimed` with 2011 | – | unchanged. Without the column: `CLAIM_HISTORY_MISSING` |
| 7. Two invented rows with ages 62, 63, 64: 2025 has 0.5, 0.25, 0.25 and 2026 has 0.2, 0.6, 0.2. Person of 62 | 0.5, 0.25, 0.25 | 0.5, 0.375, 0.125: at 63 it's 0.6 of 0.8 |
| 8. A child born in 2026 and an immigrant of 63, both without `claimed` | – | no stop; he isn't asked and counts as outside |

Properties:

- **Restart:** 2,000 people who turn 62 from 2009 on (births from 1947), in one run to 2030, and the same people stopped at the end of 2024, their open plans dropped, and restarted. New claims in 2025 agree within four standard errors. (The old step, on people from 2003, gave 319 and 593.)
- No claim before 62 or before the first projected January.
- Shuffling rows or adding people changes nobody's month. Two draws give different months, the same draw twice the same.
- Shares over many draws come back within four standard errors.

Independent check: for births from 1955 to 1962, count months day by day with `datetime`, without `claim_months.py`, and compare claim year and FRA month.

| Fault to plant | Test that catches it |
|---|---|
| past months keep their share | case 1 |
| the pile stays at 792 | case 4 |
| months counted from January, not from the birthday | case 2 |
| the row of the draw's year | case 7 |
| a missing `claimed` read as false | case 6 |

## 5. How finished runs keep their numbers

The old step's files don't change by a byte, and finished runs go on calling them. `tests/test_old_claiming_step.py` reads names and attributes in the syntax trees of `src/` and `scripts/`, not only import lines, and lists who uses:

- `engine.claiming`, or `apply_claiming` of `engine.steps`: `cola_track_a/adapters.py`, `engine/assembly.py`;
- `build_period_modules`: `cola_track_a/runner.py`, `track_a_v2/structural.py`, `baselines/track_a.py`;
- `assemble_period_modules`: `engine/__init__.py`, `harness/m6_runner.py`.

A new name fails with "use claim_by_month". If `joined_run_invented/` merges first, its `opening.py`, `steps.py` and `history.py` go on the list "until the owner changes over".

`test_track_a_inputs.py` and `test_invented_smoke.py` in `tests/baselines/` belong to `baselines`; this group merges last and adds only `claiming=` to their calls. Must pass untouched: `tests/test_m6_claiming_successor.py`, `tests/cola_track_a/`, `tests/track_a_v2/`, `tests/acola_track/`, `tests/baselines/test_legacy_differential.py`.

## 6. What stays open

- The months within an age: `EVEN_MONTHS` is an assumption, and no default.
- That claims at FRA move on to 67 for births from 1960 is an inference: they moved from 65 to 66 in 2009. Label: `PILE_AT_67_ASSUMED`.
- Shares come from awards, so everybody claims by 70. `monthly-claiming` has the insured test, and replaces this step once careers have joined.

**How to work.** `repair-README.md` holds; one existing file changes, `baselines/track_a.py`.

## How to stand on two pieces that aren't on the main branch yet

Start `build/repair-claiming` from `build/claiming-months` and merge `build/repair-disability-domain` into it. The pull request goes against `master` as a draft, so it shows their changes too: say in its first lines which commits belong to it. If one of the two branches gets new commits while you work, merge them and run your tests again. `tests/baselines/` changes in `build/repair-baselines` (pull request 756) too: add only the word `claiming=` to the calls there.
