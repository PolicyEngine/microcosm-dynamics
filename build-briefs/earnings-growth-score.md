# Earnings growth and persistence: a report-only score for two sets of careers

**1. What it's for**

The model can't compare earnings growth and persistence between two sets of careers. `earnings_cells` in `harness/m6_cells.py` serves one gate, and drops unknown pay without a count. After this pull request, two career tables give one table of differences and a count of every row.

**2. What to build**

One new module, `src/populace_dynamics/harness/career_change_score.py`:

- `CareerSet(name, concept, rows)`, a frozen dataclass. `concept` names the pay, such as "labor income". `rows` is a DataFrame, copied, with a row per person and year: `person_id`, `year`, `age`, `sex` ("female" or "male"), `earnings` (that year's dollars; missing is unknown, 0 is no pay) and `weight`.
- `ScoreSettings(start_years, horizon, age_bands, min_people)`, frozen, without defaults: `horizon` in years, bands such as `(25, 34)` with both ends.
- `score_career_changes(reference, candidate, settings, wage_index) -> CareerChangeScore`. `wage_index` maps years to numbers.
- `CareerChangeScore`: `reference_name`, `candidate_name`, `concept`, `settings` and the DataFrames `cells` and `counts`.

**Pairs.** A row in start year t is paired with the person's row in year t + `horizon`. Band, sex and weight come from the start row. The first class that fits holds it:

| Class | Start pay | End pay |
|---|---|---|
| `start_unknown` | unknown | anything |
| `end_missing` | known | no row |
| `end_unknown` | known | unknown |
| `neither` | 0 | 0 |
| `stopped` | > 0 | 0 |
| `started` | 0 | > 0 |
| `both` | > 0 | > 0 |

`counts` has the columns `set` ("reference" or "candidate"), `band_low`, `band_high`, `sex`, `class`, `rows` and `weight`, zeros included. Two more classes, with missing bands, hold the set's other rows: `outside_bands` (start years) and `other_year`.

**Measures,** by band and sex, start years pooled. x is ln(start pay / its year's index), y the same for end pay, both rounded to 12 decimals so that equal pay ties.

| Measure | Weighted definition |
|---|---|
| `stay` | `both` over `both` and `stopped` |
| `start` | `started` over `started` and `neither` |
| `growth_mean`, `growth_sd` | mean, standard deviation of y − x in `both` |
| `persistence` | correlation of x and y in `both` |
| `rank_persistence` | correlation of their ranks in `both` |

Rows of weight 0 enter `counts` only. Call `weighted_moments(x, w)` in `harness/moments.py` for mean and deviation, and `weighted_spearman(x, y, weights)` in `harness/epuf_cells.py` for ranks. Check part 3 first: `weighted_spearman` can return a number for a constant.

`cells` has a line for each band, sex and measure: `band_low`, `band_high`, `sex`, `measure`, `reference`, `candidate`, `difference` (candidate minus reference), `people_reference`, `people_candidate` (different people in the measure's classes), `refusal_reference` and `refusal_candidate` (else empty text).

**3. What it refuses**

The refused side of a cell gets NaN and the first reason that applies; the difference is NaN:

- `too_few_people`: fewer than `min_people`, or under three pairs for `rank_persistence`.
- `no_spread`: all x or all y are equal, for both persistence measures.

`CareersNotComparable(ValueError)`, with a `reason` and details, stops the whole score:

- `concept_differs`: labor income isn't covered earnings.
- `years_not_covered`: a set has no row in a start or end year.
- `index_year_missing`: the index lacks one.

Malformed input raises a plain `ValueError`: a missing column, person, year, age or weight; two rows for a person and year; negative or infinite pay or weight; a fractional age; an unknown or changing sex label; start years or bands that are empty, repeated, reversed or overlapping; a horizon or `min_people` below 1; an index value that isn't positive and finite.

**4. Tests, before the code: `tests/harness/test_career_change_score.py`**

Weights, index, horizon and `min_people` are 1 unless stated.

**Case 1.** Women of 34 in 2010, the start year, horizon 2, band 25–34, index 100, then 110:

| | 2010 | 2012 | Weight |
|---|---|---|---|
| A | 20,000 | 44,000 | 1 |
| B | 40,000 | 44,000 | 1 |
| C | 10,000 | 0 | 2, then 9 |
| D | 0 | 11,000 | 1 |
| E | 0 | 0 | 3 |
| F | 30,000 | unknown | 1 |
| G | 12,000 | no row; 50,000 in 2013 | 2 |
| H | unknown | 5,000 | 1 |

`stay` is 2/4 and `start` 1/4. Against the index, A doubles and B stands still, so `growth_mean` and `growth_sd` are ln 2 / 2 = 0.3466. Both end at 400: `persistence` is `no_spread`. `both` has 2 rows, each other class 1; the weights, in the class table's order, are 1, 2, 1, 3, 2, 1, 2. `other_year` has 8 rows and weight 19: 16 and 31 in all. With 33,000 for F in the candidate, `stay` is 3/5 (+0.1) and `growth_mean` ln 2 / 3 = 0.2310 (−0.1155).

**Case 2.** Four men of 40, band 35–44, earn 20,000, 40,000, 80,000 and 160,000. Next year it's 40,000, 20,000, 160,000 and 80,000 in the reference, and unchanged in the candidate. Both persistence measures are 0.6 against 1 (+0.4).

**Case 3.** In both sets, a woman of 44 earns 10,000, 20,000 and 10,000. With two start years and bands 35–44 and 45–54, `growth_mean` is ln 2, then −ln 2. With one band 35–54 and `min_people` 2, it's `too_few_people`: two pairs, one person.

**Case 4.** Four women earn index / 3, with index 1,000, 1,100 and 1,300. Over two start years, `rank_persistence` is `no_spread`; unrounded, it can read −1.

**Refusals:** a test for each name in part 3.

**Properties,** on careers drawn with a fixed seed:

- With random zeros, unknowns, missing rows and weights of 0, the counts add up to each set's rows and weight.
- **A planted change shows.** Draw 20,000 women a side, 30 in the first of three years, band 25–34. Log pay is ln 40,000 + v, where v starts as 0.6 z, then v(t) = φ v(t − 1) + 0.6 √(1 − φ²) z, with z standard normal. With φ 0.9 in the reference and 0.7 in the candidate, `persistence` differs by −0.20 at horizon 1 (two start years) and −0.32 at horizon 2 (one), within 0.03.

**Independent comparison:** the test pairs rows through a dictionary and repeats each pair by its whole-number weight, sometimes 0. Plain counts give `stay` and `start`; `numpy.mean`, `numpy.std`, `numpy.corrcoef` and `scipy.stats.spearmanr` the rest, all to 1e-9.

**Five faults,** each caught by a named test. In case 1:

- the end row's weight (`stay` 2/11);
- unknown pay read as zero (both shares 2/5);
- the person's next row, whatever its year (`stay` 4/6);
- no index (`growth_mean` 0.4419).

In case 2: reference minus candidate (−0.4).

**5. What it must not touch**

Every file under `src/populace_dynamics` is sealed unless `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` lists it, and none has to change. Don't edit that script or `tests/tier_counts.json`: the owner adds both lines before merging, and until then two GitHub checks fail for that reason alone.

**6. What stays open**

- **Which sets, years, bands and smallest cell.** Real careers need a registration first.
- **How large a difference is large.** There are no error bars.
- **False zeros.** `apply_earnings` in `engine/steps.py` writes 0 for people whose pay it doesn't draw; a projection's table has to pass that as missing.
- **Business losses,** since negative pay is refused.
- **What this doesn't claim.** It's no gate. A difference can come from who is in a cell.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
