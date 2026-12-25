# A national starting population from the American Community Survey of 2013

## 1. What it's for

The model can read a one-year file of the American Community Survey (ACS), link household members and move ages to one date, but no projection can start from it. After this pull request, one call turns the 2013 file into an opening roster for the open-population harness, weights unchanged. Two reports show that it gives back the file's weighted counts exactly, and how many family links are known.

The rules are in `docs/design/open_population.md`, §3.1 (the national start) and §5.4.

## 2. What to build

New files: `src/populace_dynamics/open_population/national_start.py` and `tests/open_population/test_national_start.py`. Modules named without a folder are in that package.

**`build_national_start(acs, rule, *, seed) -> NationalStart`** takes an `AcsYear` (`acs_reader.py`) and an `AttainedAgeRule` (`acs_bridge.py`, like these functions):

1. `household_links(acs.persons)` links only what the relationship to the reference person settles.
2. `attained_ages(ages, rule, year=2013, seed=seed)` takes all rows in the reader's order.
3. Whoever becomes -1 wasn't born by the rule's date. Set them aside; `origin` keeps them.
4. `restrict_links(links, unit)` renumbers the links. `unit` is the household's number, missing for those set aside.

`NationalStart` is a frozen dataclass (`eq=False`, like `AcsYear`) with `year`, `roster`, `origin`, `rule` and `seed`.

**`roster`** has a row per person alive at the date, in the reader's order:

|Column|Value|
|-|-|
|`person_id`|1, 2, 3 … without gaps, int64|
|`year`, `age`, `birth_year`|2013; age at the date; 2013 less that age; int64|
|`sex`, `marital_status`, `citizenship`, `stratum`|text; `stratum` from `household_links`|
|`weight`, `start_weight`|the person weight, float64|
|`household_id`|the household's rank in the whole file, from 1|
|`spouse_person_id`, `partner_person_id`, `parent_person_id`, `second_parent_person_id`|the link's new row plus 1, or missing|
|`spouse_link`, `partner_link`, `parent_link`|text: the tie's status at the start, from step 4|
|`foreign_born`|bool (`FOREIGN_BORN_COLUMN`, `conventions.py`)|
|`entry_year`|as reported, for natives too, or missing|
|`entry_kind`|`ENTRY_KIND_INCUMBENT` (`engine/entrant_schedule.py`)|

Household, links and entry year are nullable `Int64`: plain integers turn into floats when births join.

**`origin`** has a row per person in the file, in the same order: `household`, `person_number`, `person_id` (missing if set aside), `weight`, `interview_age`, `attained_age`, `relationship`.

**`check_reproduction(acs, start) -> DataFrame`** has a row per cell of the margins `all`, `interview_age`, `sex`, `nativity`, `citizenship`, `marital_status`, `relationship` and `entry_year` (with a cell "missing"). Columns: `margin`, `cell` (both text), `file_people`, `file_weight`, `roster_people`, `roster_weight`, `set_aside_people`, `set_aside_weight`. The roster's side reads its own columns, and `origin` only for interview age and relationship. Values of people set aside come from `acs`. In every cell, file = roster + set aside, without a tolerance: one `math.fsum` over both groups equals `weighted_total(acs, mask)`.

**`link_coverage(start) -> DataFrame`** has `tie` (spouse, partner, parent), `stratum`, `status`, `people` and `weight`, for the roster: 36 rows, zeros included.

## 3. What it refuses

New subclasses of `OpenPopulationError`, each with a `code`:

- `StartYearRefused`: anything but an `AcsYear` of 2013.
- `InvalidStartConcept`: no people; no `relationship` or `marital_status` column; a sex other than "female" or "male"; a nativity other than "native" or "foreign_born"; an entry year after 2013.
- `UnbornPersonHoldsTie`: a living person's link leads to somebody set aside. For the living, compare the filled cells of all four `_row` columns before and after step 4: the status hides a lost second parent.
- `StartNotReproduced`: raised by `check_reproduction`, never by the build. It names the margin and cell that differ, or the people: `origin` must list the file's records in order, with the roster's `person_id`s, missing exactly where `attained_age` is -1.

Refusals of the called functions pass through. Kept and counted: a missing entry year, an unknown link, group quarters, and an entry year before `birth_year`, which can be one too late.

## 4. Tests, written first

Write the invented file as CSV with the survey's column names (SERIALNO, SPORDER, PWGTP, AGEP, SEX, NATIVITY, CIT, YOEP, RELP, MAR, PWGTP1, PWGTP2) and read it with `read_acs_year`, as `tests/open_population/test_acs_reader.py` does. Invent the codes, and say so.

|Record|Relationship|Sex|Age|Marital status|Weight|
|-|-|-|-|-|-|
|101-1|reference_person|male|30|married|20|
|101-2|unmarried_partner|female|29|divorced|21|
|101-3|child|male|0|never_married|22|
|101-4|other_member|female|45|married|8|
|102-1|reference_person|female|40|married|10|
|102-2|spouse|male|42|married|11|
|102-3|child|female|10|never_married|12|
|102-4|parent|female|70|widowed|9|
|103-1|institutional_resident|female|85|widowed|30|
|104-1|noninstitutional_resident|male|19|never_married|5|

102-1 and 104-1 are foreign-born and `not_a_citizen`; only 102-1 gives an entry year, 1995. The others are native and `citizen_by_birth`.

1. **Both shares 0.** Ten people, 148: women 90, men 58; native 133, foreign-born 15. Partners 1 and 2, spouses 5 and 6; 3 has parent 1, 7 has 5, 5 has 8. The girl was born in 2003.
2. **Younger share 1, older 0.** The boy is set aside: 1 person, 22. Nine people stay, 126. Spouses 4 and 5; 6 has parent 4, 4 has 7. The girl was born in 2004.
3. **Coverage in case 1,** weight (people). Spouse: linked 21 (2), not_in_household 20 (1), unknown 8 (1), no_relation 99 (6). Partner: linked 41 (2), unknown 97 (7), no_relation 10 (1). Parent: linked 44 (3), not_in_household 20 (1), unknown 84 (6).
4. **A run.** Case 1 through `run_gate` (`gates.py`) to 2014. `PeriodModules` (`engine/loop.py`) gets `advance_age` (`engine/steps.py`) and `ExitAwareMaritalStep(no_marital_transitions)` (`relational.py`, `exits.py`); every other step returns its frame. With `emigration_hazard` 1 for person 6 and 0 for the rest, 137 remain, and person 5 stays married with `spouse_abroad_person_id` 6.

**Properties,** on 50 files of ten households from `numpy.random.default_rng(20131224)`, both shares 1/8. Reference persons, spouses, partners and parents are at least 16. Together the files set somebody aside and hold a second parent.

- Weights equal the records', and every cell adds up. Couples' links are mutual and within one household.
- Shuffling the lines changes nothing. Another seed changes only ages, birth years, who is set aside and the numbering.

**Independent comparison.** A recount reads the CSV text with `csv.DictReader`, finds couples and parents by looping over each household, and calls no function of the package. Compare totals, margins and linked weight by tie, on the ten people and the 50 files, with both shares 0 and with younger share 1, which sets aside exactly the people of age 0.

|Fault|Test|
|-|-|
|links numbered before the unborn leave|`test_links_follow_the_new_numbers`|
|age -1 raised to 0|`test_unborn_are_set_aside_and_counted`|
|a missing entry year written as 0|`test_unknown_entry_year_stays_missing`|
|group quarters marked as set aside|`test_only_the_unborn_are_set_aside`|
|`foreign_born` reversed|`test_recount_from_the_text`|
|a parent of 0 beside one of 60, lost silently|`test_unborn_parent_is_refused`|

Each refusal has a test: for `StartNotReproduced`, also change one weight on the roster.

## 5. What it must not touch

Existing files stay as they are. That includes `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` and `tests/tier_counts.json`: the owner adds a line to each before merging, and until then two checks on GitHub fail for that reason alone. Don't import `alignment.py`: an existing test forbids it. Keep labels such as OP5 out of names, titles and comments.

## 6. What stays open

- **The date.** `docs/design/open_population_op0_1.md` proposes 1 July 2013, which nobody has frozen; this piece doesn't check `rule.source`. The engine takes age as year less birth year, as on 31 December. With 1 July, about half the birth years are one too late, and nobody born later in 2013 is there. People who came in 2013 after the date stay, because the file gives no month.
- **The code map** decides whether "separated" counts as married. The map, the file's digest and the replicate factor aren't registered yet.
- **Group quarters** stay as separate strata, as that note proposes.
- **Later steps refuse** a roster without `parity` (`live_fertility.py`), a foreign-born person without an entry year (`exit_law.py`), and a birth to a mother linked to both a spouse and a partner (`newborn.py`).
- **`parent_person_id`** may be a father; for newborns it's the mother.

This pull request reads no real file and claims nothing about the real population.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

`reserved_real_ids` has no default: pass every id of the source file, or `()` if nobody was left out. A function or class that hands it on has no default either.
