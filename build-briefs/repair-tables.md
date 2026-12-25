# Tables by group: respondents, not rows, and years that were recorded

Faults 22, 3 (the table side) and 58.

## 1. What it's for

The 2024 file can hold copies of a survey respondent. Every table counts them as people, so a row of 60 respondents and their copies passes SSA's rule of 100. And the tables by lifetime earnings average over years that nobody recorded, as if they were years without pay. The first table by group from 2024 meets the first fault, a table by earnings meets the second once careers join.

## 2. What to build

**First pull request.** Files: `estimates/cola_age_profile.py`, `estimates/group_breakdown.py`, and two new modules in `group_breakdowns/`.

- **`respondents.py` (22).** `respondent_ids(frame)` gives `source_person_id` if the frame has that column, otherwise `person_id`. A frame that has `support_clone_index` or `support_channel` and no `source_person_id` is refused: it says that it holds copies and not whose. So is a `source_person_id` that's missing for some rows. `count_respondents(frame, mask)` counts different ids.
- **The two table modules** use it wherever they count people for a rule or a note: `n_base`, `n_reform`, `n_alternative`, the cell counts behind `_n_flags` and `_numerator_flag`, and the units of `half_split_masks`. A respondent and all copies fall on one side of a split; if the split goes by family, families that share a respondent go together. Weighted sums, means and ratios keep using every row with its own weight: the copies carry weight that belongs to the population.
- Beside each count the table prints `rows`, but only if `source_person_id` is there.
- **`recorded_years.py` (3, 58).** `averages_on_record(careers, persons, params, marriages, rule)` takes the `Career` objects of `career_coverage.py` (group `careers-and-pay`) and its `CoverageRule`. It passes only recorded or named-rule years to `report_average_indexed_earnings_22_62` and `initial_aime_at_62`, so their count of covered ages is right too. Everybody without a `Career`, a spouse included, is unclassified, with the reason. So is somebody whose marriage record is missing (58): never "never married". `fifths_on_record(...)` ranks the classified people only and gives people and weight of the others, by reason, age and sex.

**Second pull request,** after #701 has merged, because it changes the same file: `group_breakdowns/compared_run.py:848-907`, where `Counts` takes `count_respondents` and families of different respondents.

## 3. What it refuses

`RespondentError(ValueError)`: `SOURCE_PERSON_MISSING`, `SOURCE_PERSON_GAPS`. `RecordedYearsError`: `COVERAGE_RULE_MISSING`, `ORIGIN_MISSING`. None of them prints an id.

## 4. Tests, before the code

By hand:

| Case | Today | Right |
|---|---|---|
| 1. 60 women and 60 men, one copy of each | 120 in each row, the table prints | 60 in each row, `ssa_disclosure_below_100` in both |
| 2. 100 women, one copy of 40 of them | 140 | 100, printed; `rows` 140 |
| 3. Nine respondents with a decrease, each copied once | numerator 18: no flag | 9: `ssa_numerator_1_to_9` |
| 4. A frame with `support_clone_index` only | counts rows | `SOURCE_PERSON_MISSING` |
| 5. $60,000 in 2006, 2008 and 2010, nobody asked about the rest; the code fills 2005, 2007 and 2009 | $9,645 a year over 39 "covered" ages, from six years | unclassified, `coverage_too_low` (6 of 40 years with the filled ones, 3 without) |
| 6. The same three years, every other year known and 0 | 4,748 | 4,748: these are true zeros |
| 7. Wife 2 names husband 1; nobody has a marriage record for him; 40,000 and 10,000 a year for 40 years at 10 percent | shares of 160,000 and 100,000: 260,000 where 200,000 was paid | he is unclassified; hers is 100,000 |

By hand for 6, indexed to the wages of 2010: (64,691.81 + 60,491.87 + 60,000.00) / 39 = 4,748.30. For 7: each year they pay 5,000 together, half is 2,500, times 40 is 100,000.

Properties:

- **Without `source_person_id`, `support_clone_index` and `support_channel`, every table comes out as today, byte for byte.**
- Copying every respondent k times, with 1/k of the weight each, changes no weighted number, no count of respondents and no flag.
- The gap between two halves, with exact copies: over 200 splits its mean is that of the table without copies (today 0.69 of it).
- More unknown years never move somebody from "unclassified" into a fifth.
- Classified and unclassified weight add up to the population's.

Independent check: count respondents with a set of ids in plain Python, row by row, for 50 drawn frames.

| Fault to plant | Test that catches it |
|---|---|
| counts still by `person_id` | case 1 |
| copies on both sides of a split | the property on halves |
| weights divided by the copies again | the property on k copies |
| unknown years passed on as 0 | case 5 |
| no marriage record read as single | case 7 |

## 5. How finished runs keep their numbers

In every finished table each row is a respondent of its own, and no frame has the three columns, so the byte test above covers them. `group_breakdowns/common.py`, `min_benefit.py`, `estimates/lifetime_measures.py`, `cola_track_a/opening.py` and the registered scripts don't change: the group programs run their parents again and compare the whole result.

`tests/test_old_group_averages.py` reads names and attributes in the syntax trees, not only import lines. It lists who may use `_lifetime_side` (`common.py`), `averages` (`compared_run.py`) and the shared average of `min_benefit.py`: today's scripts and modules. Others fail with "use recorded_years".

If somebody runs `scripts/run_min_benefit_groups_registered.py` again, the hashes that it records change and the amounts don't: it lists both table modules and every file in `group_breakdowns/`.

Must pass untouched: `tests/estimates/`, `tests/group_breakdowns/`, `tests/test_track_c_track_a_artifact_binding.py`. `tests/estimates/test_coordinator.py` lists the files in `estimates/`, so the new modules go into `group_breakdowns/`.

## 6. Who has to follow, and what stays open

- **`from_2024/columns.py`** keeps `support_clone_index` and drops `source_person_id`. It has to carry both, or the first table stops by name (`from-2024.md`). **`benefit-rules`** carries `source_person_id` into its rows, or copies would count as people again.
- **`earnings-growth-score`** makes the same mistake with `min_people`.
- **How many copies the 2024 file holds:** nobody has counted. The first real read can, without opening an amount.
- **Copies whose benefit was drawn anew** are still one respondent for SSA's rule. For the noise between halves the truth lies somewhere between one and two people; this repair takes the safe side.
- **Does #701 count a spouse's unknown years as zero?** By its title it brings every spouse's pay in. `recorded_years.py` handles both careers itself, but the reviewer of #701 should know.
- The coverage rule is the one in `careers-and-pay`: the owner has accepted it, and the caller names it.
- A corrected run of the group tables beside the finished one takes `recorded_years.py`, and needs its own registration.

**How to work.** The shared rules in the briefs' `README.md` hold, except that this page names existing files that change. `respondents.py` can start at once, `recorded_years.py` waits for `career_coverage.py`.
