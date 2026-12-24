# Turn American Community Survey records into immigrant families

## 1. What it's for

The model reads a year of the American Community Survey, finds household ties and sizes yearly arrivals to the Trustees' controls. But nothing picks out the immigrants, and arrivals carry no spouse, parent or household. After this pull request, a survey year gives families of immigrants, and cohorts keep their ties, weights and unknowns.

## 2. What to build

`src/populace_dynamics/open_population/immigrant_families.py`, for `docs/design/open_population.md` §3.1 (immigrant entry) and §5.4. Files without a folder sit beside it.

**`ArrivalRule(years_back, family, source)`**: frozen, no defaults: `docs/design/open_population_op0_1.md` leaves both choices open. Entry years from the survey year less `years_back` (a whole number, 0 or more) through the survey year are recent. `family` is `LINKED` or `LINKED_SAME_ENTRY_YEAR` of a new `Enum`, `FamilyRule`; `source` a `ConventionSource` (`conventions.py`).

**`immigrant_families(acs, rule, *, age_rule, seed)`** takes an `AcsYear` (`acs_reader.py`) whose `persons` also hold `relationship` and `marital_status`, and an `AttainedAgeRule` (`acs_bridge.py`, like the functions called here). On the whole file:

1. Call `household_links(persons)` and `attained_ages(persons["age"], age_rule, year=acs.year, seed=seed)`.
2. An immigrant is foreign-born, with a recent entry year and attained age 0 or more. Count everybody else under the first reason that fits: `native_recent_entry` (from Puerto Rico, say), `native`, `entry_year_unknown`, `arrived_earlier`, `not_born_at_reference_date`.
3. A family is all immigrants whom spouse, partner and parent links connect, also through somebody who isn't an immigrant. `LINKED_SAME_ENTRY_YEAR` then splits it by entry year.
4. Call `restrict_links(links, labels)`, one label for each family or lone immigrant, `None` for others. It calls a cut tie `not_in_household`: write `outside_family` where the survey had `linked` and no tie is left.

It returns a frozen `ImmigrantFamilies`: `year`, both rules, `seed` and three tables.

- `persons`: `person_id` (year × 10,000,000 + the row in `acs.persons`, from 0), `family_id` (its smallest `person_id`), `household`, `person_number`, `weight`, `entry_age` (attained), `sex`, `citizenship`, `reported_entry_year`, `marital_status`, `stratum`, `spouse_id`, `partner_id`, `parent_id`, `second_parent_id`, `spouse_link`, `partner_link`, `parent_link`
- `left_out` by reason and `ties` by link and status: people and weight, zeros included

**`donor_rows(families)`** returns the columns that `build_entrant_schedule` (`engine/entrant_schedule.py`) requires. `peinusyr`, `prcitshp` and `penatvty` are another survey's codes, so prefix this survey's values: `acs:2013`, `acs:not_a_citizen`, `acs:foreign_born`.

**`link_families(schedule, families, *, largest_household_id)`** takes the `EntrantSchedule` that a builder from `inflow_schedule_builder` (`inflow_controls.py`) made of these donors. It returns a new one, IDs and weights unchanged, with new columns:

- `household_id`: one new number a family, counting on from `largest_household_id` by year, then `family_id`
- `spouse_person_id`, `partner_person_id`, `parent_person_id` (either sex), `second_parent_person_id`: people of the same cohort, found through `donor_person_id`
- `marital_status`, `citizenship`, `stratum`, the three link statuses, `donor_entry_year` (the survey's; `entry_year` is the activation year)
- `parity`: missing, so live fertility stops with `ParitySeedMissing`

Added IDs, years and parity are nullable `Int64`. `provenance["families"]` holds year, seed, both rules, `left_out` and `ties`, ready for `json.dumps`.

## 3. What it refuses

New refusals subclass `OpenPopulationError` with their own `code`; those of called functions pass through.

- `InvalidArrivalRule`: a malformed rule; either rule's source not frozen (`ConventionSource.require_frozen`) while `schedule.provenance["timing_bridge"]["production"]` is true
- `InvalidImmigrantRecords`: anywhere in the file, a label other than `female`/`male`, `native`/`foreign_born`, `citizen_by_birth`/`naturalized`/`not_a_citizen`, nativity and citizenship that disagree, or an entry after the survey year; an immigrant of weight 0; donors from an empty pool
- `HoldoutReadRefused` (`acs_reader.py`): donors from `ACS_HOLDOUT_YEARS`
- `InvalidLinkedSchedule`: no such production record; a cohort whose donors aren't exactly `persons`; a negative or fractional `largest_household_id`

## 4. Tests, written before the code

`tests/open_population/test_immigrant_families.py` writes invented CSV files in the public 2010–2014 layout for `read_acs_year`: SERIALNO, SPORDER, PWGTP, AGEP, SEX (1 male, 2 female), CIT (1–3 by birth, 4 naturalized, 5 not a citizen), NATIVITY (1 native for CIT 1–3, else 2), YOEP (blank if none; the concept map needs `""`), MAR (1 and 4 married, 2 widowed, 3 divorced, 5 never), RELP (00 reference person, 01 spouse, 02–04 child, 06 parent, 13 partner, 16 institutional and 17 other group quarters, otherwise other member), PWGTP1–80 (factor 0.05).

Survey of 2013, `years_back` 1. Household and person, weight, age, sex, CIT, YOEP (`.` is blank), MAR, RELP:

```
A1 100 34 F 5 2012 1 00
A2 120 36 M 5 2013 1 01
A3  90  7 M 5 2013 5 02
A4  80  0 F 1  .   5 02
B1 200 50 M 1  .   1 00
B2 150 41 F 5 2013 1 01
B3 130 12 M 5 2013 5 04
B4  70 45 M 4 1999 5 05
C1  25 20 M 5 2013 5 17
D1  10 28 M 2 2013 5 00
D2   5 33 F 5  .   5 12
```

1. **Linked, both age shares 0.** Six immigrants, 615: families A1–A3 (310) and B2–B3 (280), C1 alone. Left out, in step 2's order: 10, 280, 5, 70, 0. Spouse: 220 linked, 150 outside, 245 no relation. Partner: 100 no relation, 515 unknown. Parent: 90 linked, 130 outside, 100 not in household, 295 unknown.
2. **Same entry year.** A1 stands alone, A2 and A3 are a family. Outside: spouse 370, parent 220.
3. **Everybody a year younger (`younger_share` 1), A3 aged 0.** Entry ages 33, 35, 40, 11, 19. Not born: 1 person, 90.
4. **Cohorts.** Case 1, linked inside the `schedule_builder` of `prepare_scheduled_entries` (`schedule.py`): roster IDs end at 5, households at 3; no deaths or exits; 1.23 thousand in 2014, 0.615 in 2015. 2014: weights 200, 240, 180, 300, 260, 50; IDs 6–11; households 4, 4, 4, 5, 5, 6; 6 and 7 are spouses, 6 is 8's parent. 2015: IDs 12–17; households 7–9; 12 and 13 are spouses.

**Properties**, 200 drawn files built with `AcsYear(…)`, fixed seed: immigrants plus `left_out` equal the file in people and weight; shuffled rows change nothing.

**Independent comparison:** draw true families first, some with partners, two parents or natives, and write each as a survey household with ties to the reference person only. Under both rules, the result must give back the families, the integer sums and, by kind, each tie inside a family. The generator uses nothing from `acs_bridge.py`.

**Faults to catch,** a test each: `test_natives_with_a_recent_entry_stay_out`; `test_a_native_can_connect_a_family` (B1 connects B2 and B3); `test_a_cut_tie_is_not_called_not_in_household`; `test_a_missing_entry_year_is_not_an_earlier_arrival`; `test_a_cohort_links_only_its_own_people`.

## 5. What it must not touch

Add only these two files: `src/populace_dynamics` is sealed, except for files on `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py`. Don't edit that script or `tests/tier_counts.json`: the owner adds both lines before merging, and until then two GitHub checks fail for that reason alone.

## 6. What stays open

For the owner: window, family rule, age rule, parity seed, pooling of survey years, whether couples need one weight, and §3.1's disability proxy. Both family rules follow ties, not shared homes: an immigrant child of natives gets a household alone. The codes above need checking against the public dictionary. Ages and ties are the interview's, not the arrival's. This claims nothing about real immigrants or legal status.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

`entry_age` is the age on 31 December of the year before the arrival; pass `entry_age_as_of="december_31_before_arrival"`. Whoever comes out at −1 was born in the year of arrival: list them with their weight. `link_families(…, parity=None)` takes earlier births by donor `person_id`; whoever is missing there stays missing.
