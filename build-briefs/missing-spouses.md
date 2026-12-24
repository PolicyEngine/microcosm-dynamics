# Spouses for cohort members whose husband or wife isn't in the cohort

## 1. What it's for

In the projection from the 2010 or 2008 cohort, only another member's death widows anybody. Members whose spouse is outside it, or has no number, stay married for life (`docs/design/track-a-assembly.md`, "Named gaps"). After this pull request a run can give each of them one spouse, whose death widows them, or say why not; other runs don't change.

## 2. What to build

One new module, `src/populace_dynamics/cola_track_a/outside_spouses.py`. Short paths start at `src/populace_dynamics/`.

**`find_outside_spouses(members, *, opening_year, birth_year_gap=None, known_sex=None, known_dead=())`** returns a frozen `OutsideSpouses(opening_year, table, account)`.

- `members` has a row a person: `person_id`, `sex` ("female" or "male"), `birth_year`, `marital_status`, and nullable `spouse_person_id` and `linked_spouse_birth_year`. That's `TrackACohort.persons` (`cola_track_a/opening.py`) with `marital_status_opening` renamed; `opening_year` is `cohort.start_year`.
- `table` has a row, sorted by `person_id`, for each married member whose spouse's number is missing or no member's: `person_id`, `spouse_person_id`, `spouse_sex`, `sex_source`, `spouse_birth_year`, `birth_year_source`, `refusal`.
- Sex is `known_sex[spouse_person_id]` ("recorded"), otherwise the other sex ("assumed_other"). The birth year is `linked_spouse_birth_year` ("recorded"), otherwise the member's own plus `birth_year_gap[member's sex]` years ("gap").
- `known_dead` holds the numbers of spouses dead by the opening year's end, never later.
- `account`, a dictionary: `by_status` (members by marital status, "unknown" included), `rostered` (married, the spouse is a member), `not_mutual` (rostered, not named back), `outside` and `refused` (by reason). Married = rostered + outside + refused.

**`outside_spouse_step(inner, spouses, *, death_probabilities, log)`** returns a `MaritalStep` (`engine/loop.py`). In year Y it:

1. calls `inner(frame, context, rng)`, normally `widowhood_marital_step` (`cola_track_a/adapters.py`);
2. asks `death_probabilities(spouse_frame, Y)` for each living spouse whose member is in the frame. `spouse_frame` has `sex` and `age`, Y - 1 less the birth year (`cola_track_a/mortality.py`, "Conventions"; `Tr2008YearAwareMortality.probabilities_for_year` there fits). Ages can pass 120;
3. draws `context.rng_registry.tagged_child_generator(context.period_index, "marital_core", 0x4F5553, context.person_ordinals[person_id]).random()`. A draw below the chance is a death, as in `apply_mortality` (`engine/steps.py`);
4. writes a death into the same five columns as `widowhood_marital_step`, keeping data types. Without a number, `late_spouse_person_id` stays missing;
5. writes `log[Y]`, a row for each spouse alive at the start of Y: `person_id`, `age`, `probability`, `outcome` ("alive", "died", or "member_gone": not drawn, `probability` missing). `log` is one run's own dictionary, empty at first; this year's "alive" are next year's spouses.

It returns `dataclasses.replace(result, sim_years=...)`. Spouses get no row or weight. To switch the step on: `dataclasses.replace(build_period_modules(...), marital_core=...)`.

## 3. What it refuses

**In the table,** by the first that fits. These members stay married, without a draw:

- `named_by_member`: a married member names this person.
- `spouse_named_twice`: two members name one outsider.
- `spouse_dead_at_opening`: in `known_dead`.
- `spouse_birth_year_unknown`: none recorded, no gap.
- `spouse_age_out_of_range`: under 15 (`START_AGE`, `data/transitions.py`) or over 120 (`MAX_AGE`, `engine/di_entitlement_rates.py`) in the opening year.

**As an `OutsideSpouseError(ValueError)` with a `code`:**

- `INPUT_MALFORMED`: a missing column or marital status, a repeated ID, another sex, a member without a birth year or married to themselves, a gap that isn't a whole number for both sexes.
- `CHANCE_MALFORMED`: missing, outside 0 to 1, or the wrong number.
- `LOG_OUT_OF_STEP`: a used log in the first year, a missing last year, or `opening_year` + `period_index` isn't Y.
- `MARRIAGE_CHANGED`: `inner` returns a living spouse's member unmarried or with another link.
- `INNER_DRAWS_WIDOWHOOD`: `inner` returns a `panel`: `engine/marital.py` already widows by chance.
- `NO_PERSON_STREAMS`: no `rng_registry`.

## 4. Tests, written first

In `tests/cola_track_a/test_outside_spouses.py`. By hand:

1. **Rosa,** born 1950, is married to 900, born 1932. The run opens in 2010. The chance is 0 below 80, then 1. Ages asked: 78, 79, 80. She's widowed in 2013, late spouse 900.
2. **No number.** The gap is 3 for men, -3 for women. A man born 1950 gets a wife born 1953, asked for in 2011 at 57; a woman born 1950 a husband born 1947, at 63.
3. **Eleven members.** 1 and 2 name each other; 3 names 900, born 1932; 4 and 10 name nobody; 5 and 6 name 901, born 1960; 7 names 902, birth year unknown; 8 is divorced; 9 "unknown"; 11 names 10. With gaps: 3 rostered (one not mutual), 3 outside (3, 4, 7), 3 refused (5, 6, 10). Without gaps, 4 and 7 are refused too: 3, 1, 5.

On drawn data (fixed seed), through `ProjectionEngine`:

4. **Against the merged step.** Draw 60 couples, and chances of 0 or 1 by year, age and sex. Run 2010 to 2020 with the spouses outside, then as members under `apply_mortality` and `widowhood_marital_step`. The living members' five columns agree every year. Include deaths of a spouse, a member, and both in one year.
5. **Nothing else moves.** From the invented cohort of `tests/cola_track_a/test_assembly.py` (seed 7), drop one partner of every second couple in `members`, the opening slice and `roster_ids`: 208 members stay, 126 married: 84 rostered, 42 outside. The step changes no column but those five. At chances of 0.3, putting the lowest-numbered outside member's spouse in `known_dead` changes nobody else's outcome.
6. **Ages, against a published table.** In `data/external/nchs_life_tables_2010.json` (`tables.male`: rows with `age`, `qx`, `lx`), `lx` is 63,519.05 at 75 and 34,247.09 at 85. Marry 600 women who never die to men born in 1935, with that `qx`. For each still married in 2020, the ten logged `1 - probability` multiply to 0.53916. The share widowed is within 0.08 of 0.4608.
7. **Refusals.** One case for each refusal and code, with ages 14, 15, 120 and 121.

|Fault|Caught by|
|-|-|
|Age at the year's end|1 (2012), 6 (0.50333)|
|One stream for all spouses|5|
|Member's birth year for a missing one|3|
|A second spouse for 10|3|
|A spouse lost from the log|4, 5: first year's rows = `outside`, later rows = last year's "alive"|

## 5. What it must not touch

Add the module and its test file, nothing else: existing files under `src/populace_dynamics` are sealed. Don't edit `scripts/first_estimates_birth_evidence.py` (`POST_REVIEW_SOURCE_EXCLUSIONS`) or `tests/tier_counts.json`: the owner adds both lines before merging; until then two GitHub checks fail for that alone. `src/populace_dynamics/from_2024/` widows its own unlinked partners: import nothing from it.

## 6. What stays open

- The gap for unknown birth years. `docs/design/psid2010-cohort.md` says how many married members have no spouse's number: about one in a hundred. One gap for all gives too few early deaths and, from about age 70, too many over 20 years.
- A few spouses had died by 2010; `TrackACohort` doesn't carry `known_dead`, so they'd count as living.
- Whether a registered run uses the step: `run_track_a` builds its own modules.
- By the cohort's default, separated members count as married.
- Not claimed: any change in a benefit (`cola_track_a/benefits.py` projects none on an outside spouse's record; one drawn in the opening year goes on), new marriages, divorces, or agreement with published widowhood.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
