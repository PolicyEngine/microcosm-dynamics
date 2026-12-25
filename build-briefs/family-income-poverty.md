# Add up family income under four definitions, and test it for poverty

## 1. What it's for

The model can't add up a family's income or say who is poor. After this pull request it can, from each person's yearly amounts, with income as the Census Bureau, DYNASIM or MINT counts it. Everybody left unknown is counted.

## 2. What to build

Two new files in `src/populace_dynamics/income_resources/` (design: `docs/design/income_and_resources.md`, section 3.2).

### `income_concepts.py`

`add_up_income(people, definition, *, co_resident_assets=None) -> DataFrame`

`people` has, per person and year, `person_id`, `year`, `household_id`, `family_id`, `spouse_person_id` (blank if none), `is_householder` (one per family, not per household; a family of one needs none), `age`, `weight`, and ten yearly amounts in that year's dollars. `NaN` is unknown, 0 none. A joint amount stands on one person. Each year stands alone.

|Amount|`money_income`|`annuitized_assets`|`mint8_household`|`dynasim3_total`|
|-|-|-|-|-|
|`earnings`, `social_security`, `ssi`, `db_pension`|yes|yes|yes|yes|
|`means_tested_cash` (other welfare), `other_cash` (veterans' and unemployment benefits, workers' compensation, alimony, child support, help from others)|yes|yes|yes|no|
|`asset_income`, `retirement_account_income`, as received|yes|no|no|no|
|`asset_annuity` (on savings and retirement accounts, priced by the caller)|no|yes|yes|yes|
|`imputed_rent`|no|no|no|yes|
|Unit|family|family|household|household|

Sources:

- `money_income`: Census's official measure: relatives' cash before taxes, no capital gains or noncash benefits.
- `annuitized_assets`: Butrica and Uccello, *How Will Boomers Fare at Retirement?* (2004), p. 24: the same, with an annuity for asset income, here for every relative.
- `mint8_household`: SSA's guide to its MINT8 tables lists the marked amounts (the table above holds all that you need from it; don't open the guide in the repository), with "asset income (annuitized)" and "non-spousal co-residents' income".
- `dynasim3_total`: the 2004 report's list, p. 31. We read its financial assets and retirement accounts as the annuity.

**Co-residents.** Under a household definition, a person's own part includes a spouse there; everybody else is a co-resident. The caller must choose how a co-resident's assets count: `"annuity"`, or `"received"` (`asset_income` and `retirement_account_income` instead).

It returns `person_id`, `year`, `definition`, `unit_id`, ten `counted_` columns (own part, or whole family), `co_resident_income` (0 for a family), `income`, `not_counted` (the unit's other amounts), `status` (`resolved`, `unresolved`), `reason` (each cause once, sorted, joined with `;`). An unknown counted amount makes `income` and its column (or `co_resident_income`) `NaN`; an unknown uncounted one, only `not_counted`. Add with `math.fsum`.

### `poverty_status.py`

- `load_thresholds() -> ThresholdTable(matrix, weighted_average, source)` reads `data/external/census_poverty_thresholds_1982_2022.json`: `matrix[year][row][children]` and `weighted_average[year][row]`, with text keys; make years and children whole numbers. Rows: `one_under_65`, `one_65_plus`, `two_under_65`, `two_65_plus`, `three` to `eight`, `nine_plus`. Import `TRACK_M_THRESHOLDS_PATH`, `TRACK_M_THRESHOLDS_SHA256` and `ThresholdYearMissingError` from `src/populace_dynamics/min_benefit_track_m/thresholds.py`.
- `extend_thresholds(table, *, base_year, years, price_index, index_name) -> ThresholdTable` holds only `years`: each cell of `base_year` times `price_index[year] / price_index[base_year]`, unrounded; `source` keeps `index_name`. Census uses the annual average CPI-U; `cpiu_index(year)` in `src/populace_dynamics/data/cbo2026.py` covers 1996 to 2100.
- `poverty_status(people, incomes, thresholds, *, rule)` returns `person_id`, `year`, `weight`, `income`, `family_size`, `children`, `threshold`, `status` (`poor`, `not_poor`, `unresolved`), `reason`. Poor means strictly below. Rule `"matrix"` (official): row by family size and, for one or two people, the householder's age; column by people under 18 besides householder and spouse, at most 8. Rule `"weighted_average_65_plus"` (our repeat of the 2004 report): size alone, the 65-and-over row for one or two.
- `poverty_rates(status)`, by year: `people`, `people_unresolved`, `weight`, `weight_unresolved`, `weight_poor`, `rate` (poor over resolved weight; `NaN` if nobody is resolved).

## 3. What it refuses

It raises:

- `UnknownIncomeDefinition`: any other name.
- `CoResidentReadingRequired`: a household definition without the co-resident choice.
- `PovertyIncomeNotDefined`: poverty under a household definition. MINT8's guide says only that "how asset income is counted" differs.
- `ThresholdYearMissingError`: a year that the table lacks.
- `ValueError`: another file hash; a missing column, household, householder mark, weight or index; a repeated person and year; a spouse link one-sided or to nobody that year; a couple in one household but two families; a family in two households; that choice for a family definition; another choice or rule; `incomes` with several definitions or other people and years; an index not above zero; an infinite amount, or a negative one outside `earnings` and `asset_income`.

It leaves people `unresolved`, with the reason, for:

- an unknown counted amount in the unit (`unknown:earnings`);
- under a family definition, an unknown `family_id` in the household (every amount `NaN`);
- for poverty, an unknown age in the family (weighted rule: only of somebody alone); somebody alone under 15; under the matrix rule, a larger family without exactly one householder.

## 4. Tests, written first

In `tests/income_resources/`: `test_income_concepts.py`, `test_poverty_status.py`.

By hand:

1. 2012, a couple of 70: Social Security 8,000 and 4,500, asset income 700, account income 800, annuity 1,300, imputed rent 2,000. In table order, with either choice: 14,000, 13,800, 13,800, 15,800. The weighted line is 13,892: poor on annuitized assets, not on money income.
2. 2010, a householder of 67 (Social Security 12,000), her grandson of 16 (earnings 2,973) and a lodger of 40, his own family (earnings 30,000). Her family has the matrix line, 14,973: not poor. With 2,972 both are poor. With the grandson's earnings unknown both are unresolved, the lodger not poor. MINT8 gives all three 44,973 either way. With the lodger's `family_id` unknown, money income leaves all unresolved, MINT8 none.
3. MINT8, a widow (Social Security 10,000, asset income 300, annuity 900) and her son (earnings 20,000, asset income 100, annuity 500): `"annuity"` gives both 31,400; `"received"` gives her 31,000, him 30,800.
4. Weights 1 poor, 2 and 3 not poor, 4 unresolved: rate 1/6, unresolved weight 4.
5. 2008, a family of 11, weighted rule: 44,346.

Properties, on drawn whole-dollar households with a fixed seed:

- `counted_` columns plus `co_resident_income` equal `income`; with `not_counted` they equal the unit's ten amounts. Row order changes nothing.
- Blanking one amount leaves exactly the people whose income counts it unresolved. Nobody disappears.
- `annuitized_assets` equals `money_income` less `asset_income` and `retirement_account_income`, plus `asset_annuity`, summed without the module's table.

Independent comparison: BLS's annual CPI-U, 188.9 and 229.594, moves the 2004 matrix to within 2 dollars of the file's 2012 matrix in all 48 cells.

A named test must catch each fault: an unknown read as zero; asset income and annuity both counted; "at or below" for "below"; the lodger in the family; the unresolved missing from the rates.

## 5. What it must not touch

Every existing file under `src/populace_dynamics` is sealed, `income_resources/__init__.py` included. Import nothing from `estimates/` or `uniform_cut_track_u*/`; check with `barred_attempts` from `tests/barred_imports.py`. Don't edit `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner adds both lines before merging. Until then two GitHub checks fail for that reason alone.

## 6. What stays open

For the owner: how MINT8 counts a co-resident's assets, and assets in its poverty income; whether the 2004 report annuitizes assets of relatives other than the spouse, and means annuities on page 31; whether one-time withdrawals are account income; the Census rules, to check on the Bureau's page; and a comparison with `u2_adjusted_incomes`, which removes only the head's account income.

The projection from 2024 names no family or householder and holds December's benefits, so an adapter must follow. This piece projects nothing and compares no published result. Thresholds after 2022 are extensions, not Census's; weighted ones inherit 2022's rounding to 10 dollars.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
