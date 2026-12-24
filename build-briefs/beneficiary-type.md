# Give every beneficiary one type for each month

## 1. What it's for

The payment rules in `track_b/gross_benefits.py` say what each person gets in a month, but not what type of beneficiary that makes them. So a projection can't report results by type. Afterwards everybody has one type for the month, or a counted reason for none, and a code for the type rows of SSA's MINT8 tables (`docs/design/mortality_groups_financing.md`, section 3.1).

## 2. What to build

New file: `src/populace_dynamics/beneficiary_type.py`. `g` is `populace_dynamics.track_b.gross_benefits`. Amounts are dollars a month, as `Fraction`.

**`payment_type(own_kind, own_amount, role, auxiliary_amount)`** returns a type or `None`. `own_kind` is a `g.OwnBenefitKind` member or `None`, `role` a `g.Role` member or `None`.

1. Auxiliary amount above 0: the role's `value`.
2. Otherwise, own amount above 0: `retired_worker` or `disabled_worker`.
3. Otherwise `None`.

**`MINT8_CODES`** maps types to codes:

|Type|Code|
|-|-|
|`retired_worker`|`retired_worker_only`|
|`disabled_worker`|`disabled_worker_only`|
|`spouse`, `spouse_child_in_care`, `divorced_spouse`|`spousal`|
|`widow`, `surviving_divorced_spouse`, `disabled_widow`, `mother_father`|`widower`|
|`child`; `parent`|`unclassified:child`; `unclassified:parent`|

The source is SSA's guide, quoted in `estimates/group_breakdown.py` at `BENEFIT_TYPE_DIMENSION`. Its widow(er) and spousal rows include people with a lower worker benefit; children and parents have no row.

**`household_types(records, outcome, *, payment_month, params)`** returns a tuple of frozen `PersonType`, sorted by ID. `records` is the mapping of `g.HouseholdRecord` that went into `g.household_benefits` or `g.household_month_outcome`; `outcome` is the `g.FamilyOutcome` that came out (`g.evaluate_family` wraps the first). Check the outcome's class, then call `g.count_family_outcomes((outcome,))`, which raises on an altered result.

- **People:** every `beneficiary_id`, and every living `worker_id`; `SURVIVOR` records have none.
- **Own amount:** `worker_benefit` on the person's own record, otherwise `own_benefit` on their row. `None` there means no entitlement, so 0. The kind is the record's, or the declared `own_benefit.kind`.
- **Auxiliary amount:** the row's `auxiliary_payable`, already net of the own benefit.
- **Fields:** `person_id`, `status`, `beneficiary_type`, `mint8_code`, `reason`, `own_amount`, `auxiliary_amount`, `own_record_here` (their own record is in `records`).
- **Status:** `typed`; `unpaid`, for people paid nothing (reason `nothing_paid`, no code); `refused`, without amounts (`None`), code `unclassified:<reason>`.

**`type_table(people, weights)`** returns a DataFrame, a row a person: those fields, amounts as `float64`, and `weight` (`weights` is keyed by ID).

**`count_types(table)`** returns people and weight by status, type and reason. Group with `dropna=False`; pandas otherwise drops people without type.

## 3. What it refuses

Counted as `refused`, in this order:

- **Everyone in a household that the payment rules refused,** with their `reason.value`.
- **`deductions_applied`:** everyone, if any row has a `deduction`, `reserved_work_deduction` or `deduction_reason`. The result doesn't show a living worker's own deduction.
- **`disability_past_full_retirement_age`:** everyone on a `DISABILITY` record whose worker is past that age. The payment rules' docstring then wants a retirement record, with another family maximum, so the family's amounts are wrong. If the benefit stands only on a row, refuse that person alone, and only if their auxiliary amount is 0. The benefit ends with the month before "the month in which he attains retirement age" (42 U.S.C. 423(a)(1)). Birth year Y runs from 2 January Y to 1 January Y+1, so refuse once `12*year+month-1 >= 12*Y+params.fra_months(Y)+11`. Before that, or without a birth year on any record, the kind stands. MINT8's guide and `group_breakdowns/min_benefit.py` call these people retired workers; a wrong record isn't relabelled.
- **`role_without_type`:** one person, paid in a role outside the table. Draft pull request #671 adds one; until then the test patches the table.

`BeneficiaryTypeError`, a `ValueError`, stops the call for: anything but a `g.FamilyOutcome` with household benefits or a refusal; records that differ from the result in IDs, kind, PIA, maximum, roles or month; a person twice in `type_table`; weights that are missing, extra, negative or not finite. Messages never show an ID. The docstring says what can't be checked: an own benefit's kind and a refused household's records.

## 4. Tests first

`tests/test_beneficiary_type.py`, with `ssa_params()` from `tests/track_b_gross_benefit_support.py`. Declare each `g.RecordState` directly, for June 2024 unless given.

1. `test_dual_spouse_is_spousal`: Al, born 1955, retired, PIA $2,000, maximum $3,500. Bea, born 1956, has her own $600 (`own_benefit_first=True`) and her own record. Half of 2,000 less 600 is 400: `spouse`, `spousal`.
2. `test_unpaid_role_gives_no_type`: with $1,000 of her own she gets nothing from Al: `retired_worker`.
3. `test_dead_worker_is_nobody`: Dan's PIA is $1,000, the maximum $1,500, with `widow_drc_savings_clause=False`. A mother and two children have 750 each, cut to 500. Three people: `widower` and two `unclassified:child`.
4. `test_refused_household_keeps_everyone`: a child on Al's and Bea's records. Three refused, `combined_family_maximum`.
5. `test_disability_ends_at_full_retirement_age`: born 1956, 66 years and 4 months. The youngest get there on 30 April 2023: March is typed, April refused.
6. `test_unpaid_child_is_counted`: a disabled worker born 1980 with PIA and maximum of $800. The child gets 0, `unpaid`.
7. `test_late_disability_refuses_the_family`: the same, born 1950. Both refused: a retirement record with a maximum of $1,200 would pay the child 400.
8. `test_deductions_refuse_everyone`: Al's maximum is $3,000; a spouse born 1955 and a child get 500 each. `g.household_benefits_after_deductions` with `worker_deductions` of 100 each leaves them 400, but still shows Al's 2,000. Three refused.

**Properties,** on 200 invented households from `numpy.random.default_rng(20261224)`, covering every role and status. Declare `insured_at_death`, `child_in_care`, `first_entitlement_child_in_care` and `own_benefit_first` where needed.

- Everybody appears once, and the people and whole-number weights in `count_types` add up to the table's.
- Where nobody is refused, auxiliary amounts plus own amounts with `own_record_here` equal the result's `record_total`.

**Independent comparison:** `group_breakdowns.common.benefit_type`, older code. Feed it amounts read from the outcome, not from `PersonType`, for Bea `{"retired_worker": {"base": 600.0}, "spouse": {"base": 400.0}}`; its other names are `disabled_worker`, `aged_widow` (surviving divorced spouses too) and `disabled_widow`. The codes must agree, `None` for the unpaid. Leave out children, parents, mothers and fathers.

**Faults for tests 1 to 5 and 7, in order:** the own benefit decides first; a role gives a type even at 0; the dead worker is counted; refused households are dropped; the cohort's first month replaces its last; only the late worker is refused.

Of the older tests, run `tests/test_track_b_gross_benefits.py` and `tests/group_breakdowns/test_common.py`.

## 5. What it must not touch

Any existing file: those under `src/populace_dynamics` are sealed unless `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` lists them. Don't edit that script or `tests/tier_counts.json`. The owner adds both lines before merging; until then two GitHub checks fail for that reason alone.

## 6. What stays open

- **The year.** The guide types people for an analysis year, this for one month.
- **The earnings test.** These are types of gross benefits: somebody whose whole benefit is withheld is typed as if paid.
- **An excess below $1** sets the type, though 42 U.S.C. 415(g) rounds it away.
- **Mothers and fathers as `widower`** is our reading: their benefit goes to "the surviving spouse and every surviving divorced parent" (42 U.S.C. 402(g)(1)).

Nothing here claims agreement with a published count. MINT8's tables start at age 60; the caller filters.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
