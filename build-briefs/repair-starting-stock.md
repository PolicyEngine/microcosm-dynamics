# The starting stock: whose benefit, claimed when, and cut by what

Faults 16 (with N2), 17, 8 (the stock's columns), 6 (the stock's half), 25, 34, 35 and N1.

## 1. What it's for

`starting_stock/` turns the 2024 file's yearly Social Security dollars into claim ages and full monthly benefits (PIAs). Eight readings are wrong or say nothing. The projection from 2024 reads this table first, so this group goes first.

## 2. What to build

Files: `starting_stock/assembly.py`, `limits.py`, `claim_age.py`, `pia.py`, `__init__.py`, `frame_start/invented.py`, and `tests/starting_stock/`.

**Claim outcomes (6, 34), in `claim_age.py`.** An outcome is a column of SSA's table: `62` to `64`, `65_before_fra`, `65_at_fra`, `65_after_fra`, the same three for 66, `67` to `69` (even thirds of SSA's `age67_69`) and `70`. Each stands at its first month of age: 12 × age; the person's own full retirement age (FRA) for "at"; for "after", FRA + 1 or 12 × age, whichever is later. The factor comes from that month, so a claim at FRA gives 1 (42 U.S.C. 402(q)(1), 416(l)).

`award_counts(reference)` reads `raw` of `load_claim_age_reference(path).row(sex, year)` (`claiming.py`) and returns typed `AwardCounts`: percent × `number_thousands`, without conversions. An outcome's year is birth year + month // 12. The table starts in 1998, so earlier years take that row, and the limit `claim_row_before_1998` counts these people. `draw_claim_age` and `claim_age_posterior` take `AwardCounts` only: shares of two years have different bases.

**Credits (25), in `pia.py`:** to age 70 (402(w)(2)(A)), `max_delayed_months=60` whatever the bundle says.

**Whose record (17, 35).** The file has two reason codes a row: 1 retired, 2 disabled, 3 widowed, 4 spouse, 5 surviving child, 6 dependent child, 7 for a child, 8 other. Check the CPS wording first.

- New type `disabled_on_another_record`, without a PIA: disability and no retirement dollars, beside reason 5 or 6, or beside 3 from age 50 until FRA (402(d)(1)(B)(ii), (e)(1)(B)(ii), (f)). **Beside 4 he stays a disabled worker:** no spouse's benefit is paid for a disability. All other disabled workers count in `disability_record_assumed_own`.
- Link a dependent's amount to the spouse only if a reason is 4. A spouse with the flag below can be linked too. An amount above half of his PIA keeps the link and counts in `dependents_dollars_above_half`, because that PIA rests on a drawn claim age. The rest count in `dependents_dollars_unlinked`.

**Columns (8), in `assembly.py`:** `claimed` and `claim_at_fra` (bool), `claim_year` and `claim_age_months` (`Int64`). The first line that fits holds:

| Who | `claimed` | `claim_year` |
|---|---|---|
| retired worker | true | birth year + month // 12 |
| other retirement dollars | true | missing |
| `disabled_on_another_record` | false | missing |
| disability dollars, FRA reached by the payment year | true: a retirement benefit now (402(a), 423(a)(1)) | missing |
| other disability dollars | false | missing |
| dependents' dollars, 62 or older | true: filing for one is filing for both (402(r)) | missing |
| everybody else, widows without an own amount too | false | missing |

Deemed filing doesn't reach a spouse with a child in care, so `claimed_beside_a_child` counts people of 62 and over with a spouse's amount and somebody under 16 in the household (`household_id`).

**The earnings test (16, N2)** cuts retirement, survivors' and dependents' benefits under FRA (403(b), (f)). New required argument `earnings_test_limits`, by income year (`track_b/parameters/ret_v1.yaml`): 2022 19,560 and 51,960; 2023 21,240 and 56,520; 2024 22,320 and 59,520. **Take the row's own `source_year` and age:** to 66 the lower limit holds, at 67 the higher one, from 68 none. That's the lowest limit that any birth month allows, so it flags too many, never too few. Whoever has such dollars and `employment_income` + `self_employment_income` above the limit gets the flag `limit_earnings_test`, and so does a dependent linked to a flagged worker (403(b)(1)(B)).

A flagged **retired worker's PIA is missing**; the dollars stay. Never add the cut back: in the first year a month without work loses nothing (20 CFR 404.435), and the file has no months.

**N1.** `disability_after_early_claim` counts disabled workers of 62 and over: an earlier claim may have cut their benefit for life (402(q)(2)).

**Invented frame:** some spouses with reason 4, mothers paid for a child, disabled people with 3, 4 or 6, and pay above the limit.

## 3. What it refuses

`StockAssemblyError`, with step and number of rows, never a value: `shares_not_counts`, `earnings_test_limits_missing` (for a source year), `earnings_columns_missing`, `no_row_for_year` (after 2025).

## 4. Tests, before the code

By hand, dollars of 2024 unless noted:

| Case | Today | Right |
|---|---|---|
| 1. Born 1960, claimed at 62, PIA 2,000, earned 40,000: 16,800 − 8,840 = 7,960 paid | PIA 947.62 | missing, flagged, 7,960 kept |
| 2. She earned 60,000 from January to June and claimed in July: 8,400 paid | 1,000.00 | missing, flagged. Adding back 18,840 would give 3,242.86 |
| 3. Widow of 62, 18,000 a year, earned 40,000: 9,160 paid | no word | flagged |
| 4. Man of 58, 900 a month, reasons 2 and 6; the same with 2 and 4 | disabled worker, 900, both | another's record, none; disabled worker, 900 |
| 5. Born 1957, `66_at_fra` (798 months), 2,000 a month | factor 0.9667, PIA 2,068.97 | 1 and 2,000 |
| 6. Born 1949, claimed at 62, 1,500 a month | no claim columns | `claimed`, 2011, 744 |
| 7. Born 1940, claimed at 70, 2,630 a month | PIA 2,054.69 | 2,000 (54 months, 31.5 percent) |
| 8. 1,000 awards with 20 percent at 62; a year later 2,000 with 10 percent at 63; age 63 | a chance of 0.667 for 62 | 0.5 |
| 9. Woman of 64 with 400 a month for her son, reasons 1 and 7; husband's PIA 900 | linked to him | no link, counted |
| 10. Reason 4, 1,000 a month; husband's PIA drawn as 1,400 | linked | linked, counted above half |
| 11. Rows of 2022: age 64 with pay of 22,000; age 67 with 45,000 | no word | flagged; not flagged |
| 12. Born 1940, `66_after_fra` (FRA 786) | – | month 792, factor 1.035 |
| 13. Born 1935, retired | – | row of 1998, counted |

Properties, on invented frames: nobody lost, weights and monthly dollars unchanged; every count equals its rows; `claimed` is never missing; shuffled rows change no draw; factor × PIA gives the monthly amount back for every unflagged retiree.

Independent check: PIA and reduction of 200 drawn retirees against `track_b/gross_benefits.py`, which works in months.

| Fault to plant | Test that catches it |
|---|---|
| at-FRA claims at 12 × 66 | case 5 |
| shares instead of counts | case 8 |
| the flag looks at retirement dollars only | case 3 |
| the cut is added back | case 2 |
| the link ignores the reason | case 9 |

## 5. Finished runs, and who has to follow

No finished run uses `starting_stock`, and no script imports it. `from_2024/start_invented.py` and `joined_run_invented/opening.py` (neither on main) have to change in the same step: the page `repair-from-2024.md` says how `from_2024/` changes.

## 6. What stays open

- The date behind the file's ages. If it's a survey month, part of the birth years are off by one.
- Whether the file puts a child's amount in a parent's row; the count of case 9 will say.
- People whose whole benefit was withheld leave no trace.
- Every claim stands at its column's first month, so apart from the flags a PIA can only be too high. Say so in `claim_month`.

**How to work.** `repair-README.md` holds, except that this page names existing files that change. `claiming.py`, `ss/benefits.py` and `ss/params.py` are sealed. Run `tests/starting_stock/` and `tests/frame_start/`.

## Added on 24 December, after the pages were finished

A later check found nine more differences. `repair-nine-more.md` explains each, with a case, the source, the smallest repair and the test. These belong to you, and they count like the items above:

- **I:** a count, `could_have_been_withheld`: people from 62 to full retirement age with no benefit and pay above the earnings test's limit. No amount and no claim for them. The text says that it's an upper bound.

## How to build it together with the projection from 2024

`from_2024/` lies in pull request 742, branch `projection-2024-to-2027`. Start `build/repair-starting-stock` from that branch's head. **Do this page and `repair-from-2024.md` in one pull request,** because either one alone stops the first table: first the stock with its tests, then the projection's side "in one step", then the three small faults "by themselves". The pull request goes against `master` as a draft and shows 742's change too: say in its first lines which commits belong to it. An outside review of 742 is under way, so its files may still change: keep your changes small and in commits of their own. `joined_run_invented/` belongs to pull request 740: list what it has to change, and don't touch it.
