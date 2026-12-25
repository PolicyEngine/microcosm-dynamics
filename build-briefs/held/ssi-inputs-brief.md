# Value retirement accounts for SSI, and count everybody it refuses

## 1. What it's for

The SSI runner refuses every household with money in a retirement account or somebody under 65, and nothing counts the people left out. The rule that values such accounts has merged, but no module calls it. After this pull request the accounts of people 65 and over reach the runner at the value that counts, and everybody has a status and an outcome.

## 2. What to build

Two new files in `src/populace_dynamics/income_resources/ssi/` use `assess_retirement_fund` (`../retirement_resources.py`) and `records.py`. Money is dollars of the case's year.

### `account_values.py`

**`AccountFacts`**, frozen, no defaults; `None` or `NaN` is unknown:

- `withdrawable`: what the owner can take out now, before penalty and tax. For a fund paid only on leaving the job, this and the account's `lump_sum_access` say what leaving would free
- `periodic_status`: a `PeriodicPaymentStatus`
- `separated_from_employer`: Boolean

**`value_account(person, account, facts) -> AccountValue`**, with `countable_value`, `reason` (the rule's), `refusal`, `detail`. It calls `assess_retirement_fund` with `maximum_lump_sum=withdrawable`, `lump_sum_available=lump_sum_access`, `withdrawal_requires_separation=employment_exit_required`, `early_withdrawal_penalty=withdrawal_penalty`, `ordinary_taxes_due=taxes`, the input `age` as `owner_age`, `additional_tax_amount=0` and `ELIGIBLE_INDIVIDUAL` (the runner works out SSI for everybody it accepts). Make NumPy numbers and Booleans plain first; the rule refuses them.

SSA's manual, SI 01120.210 (`docs/design/income_and_resources.md`, section 2.4), sets the rule: a fund "is a resource if he/she has the option of withdrawing a lump sum", worth what can be withdrawn less the plan's penalty. Ordinary taxes aren't deducted. A fund paid only on leaving the current job counts 0. From 65 on there's no additional tax, so either `AdditionalTaxTreatment` gives the same value: 26 U.S.C. 72(t)(2)(A)(i) exempts distributions "made on or after the date on which the employee attains age 59½".

**`value_case(case, facts) -> ValuedCase`**, with `case`, `refusal` and `accounts`. `facts` maps `person_id` to one `AccountFacts` per account, in order. The engine counts only bank, stock and bond assets, so the new `Case` adds the values to the owner's `bank_account_assets`, which only `ssi_countable_resources` reads (`inventory.json`), and empties `retirement_accounts`. If an account has no value, `case` is `None` and `refusal` a `Refusal` with the first reason as `condition`; `accounts` still lists all.

### `person_status.py`

**`age_status(person) -> AgeStatus`**: `aged_65_or_over`, `under_65_unsupported` or `age_unknown` (missing, Boolean, not finite, or outside 0 to 125). SSI also covers blind and disabled people (42 U.S.C. 1382c(a)(1)), but the model can't tell who they are, so `is_blind` and `meets_ssi_disability_criteria` change nothing.

**`run_counted(cases, facts, runner) -> CountedRun`** takes one mapping of facts per case, and an `SSIRunner` or anything with its `run_many`. It refuses every case whose `case_id` isn't unique in the list (`INPUT_CONTRACT_GAP`), but still lists its accounts: the runner would accept a twin whose double was refused here. It hands the other valued cases to `run_many` in one call and returns all outcomes in the order of `cases`. `CountedRun` holds `batch` (a `BatchResult`; `runner.accounting` misses the cases refused here) and two pandas tables, positions from 0:

- `people`: `case_index`, `case_id`, `person_id`, `status`, `outcome` (`computed`, `refused`), the case's `condition` (missing if computed), `potential_ssi` (`potential_federal_ssi`, a year's sum; missing if refused, never 0).
- `accounts`: `case_index`, `person_id`, `account` (its position) and the fields of `AccountValue`.

**`count_people(people)`** returns `status`, `outcome`, `condition` and `people`, which add up to everybody.

## 3. What it refuses

An account, and so its case, for the first of these (`AccountRefusal`, a `str` enum whose values are the names):

- `OWNER_AGE_UNKNOWN`, `OWNER_UNDER_65` (the runner refuses both households anyway).
- `ACCOUNT_FACT_UNKNOWN`, naming the fields, the account's own included.
- `ACCOUNT_FACTS_CONFLICT`: `periodic_payment_eligible` not true for exactly `RECEIVING` and `ELIGIBLE_ELECTION_UNRESOLVED`; money withdrawable without access; all accounts of an owner whose facts differ from them in number.
- `PERIODIC_BENEFIT_NOT_SETTLED`: `ELIGIBLE_ELECTION_UNRESOLVED`, checked before calling the rule, which gives 0 without access. People "are not eligible for SSI benefits" if they don't apply for their other benefits (20 CFR 416.210(a)), and the case's income lacks that pension.
- `ACCOUNT_INPUT_INVALID`: `assess_retirement_fund` raises.
- `BANK_ASSETS_INVALID`: the owner's `bank_account_assets` is missing, Boolean, not finite or below 0. The runner refuses that; adding a value would hide it.
- `WITHDRAWAL_READING_OPEN`: a value above 0 while the owner's `retirement_distributions` is above 0 too (part 6). The runner refuses a missing or invalid one.

The runner's refusals keep their names. `ValueError` stops everything: facts about nobody in the case, lists of unequal length, other types than those in `records.py`, outcomes that don't match the cases handed over in number, `case_id` and `person_ids`.

## 4. Tests, before the code

`test_ssi_account_values.py` and `test_ssi_person_status.py` in `tests/income_resources/`, with `invented_case` from `ssi_invented.py`. Unless named: employed, the whole balance withdrawable, `NOT_ELIGIBLE`, no penalty.

1. Balance 4,000 from SSA's own example (SI 01120.210, F), the rest invented: age exactly 65, bank 500, penalty 200, ordinary taxes 600. Value 3,800, bank 4,300, and `prepare` (`ssi/runner.py`) gives the same job as for a hand-written case with 4,300 and no account. A bank of −500 gives `BANK_ASSETS_INVALID`, age 64 `OWNER_UNDER_65`.
2. Age 68, bank 600. Balance 10,000, withdrawable 1,000, penalty 100: 900. Balance 5,000, all withdrawable but only on leaving the job: 0. Balance 7,000, no access, nothing withdrawable: 0. Bank 1,500.
3. Age 72, balance 1,500: counted for `RECEIVING` and `DENIED`, refused for `ELIGIBLE_ELECTION_UNRESOLVED` with or without access, and for `retirement_distributions` of 1,200 in the year.
4. Four cases: a couple aged 70 (computed); a 75-year-old with `withdrawable` unknown; an 80-year-old living with a 40- and a 10-year-old; somebody without an age. Seven people: four aged (two computed, two refused), two under 65, one unknown. Conditions: `ACCOUNT_FACT_UNKNOWN`, `RULES_ENGINE_GAP`, `INPUT_CONTRACT_GAP`.
5. Two cases with one `case_id`, one of them with `withdrawable` unknown: both `INPUT_CONTRACT_GAP`, the account listed with its own reason.

The tests' runner calls `prepare`, turns its errors into refusals and pays the others an invented amount.

Drawn with a fixed seed, 500 cases:

- Every person and account has one row, and shuffling the cases changes only `case_index`.
- A value lies between 0 and `withdrawable`, and a higher balance alone doesn't change it.

Independent: a table in the test, from the words above and not the rule's code. At 70, with a balance of 5,000, a penalty of 100 and, with access, 3,000 withdrawable, the 32 combinations of status, access, job exit and separation give the refusal for an unresolved election, else 0 for a job-bound fund of somebody still employed, else 0 without access, else 2,900.

Faults to catch: a negative bank hidden by the value (1); the whole balance counted (2); the job-bound fund counted (2); an unknown amount read as 0 (4); computed people lost because `groupby` drops a missing `condition` (4); a refused person given 0 dollars (4); a twin accepted (5).

## 5. What it must not touch

Existing files stay as they are. The owner, not the builder, adds the modules to `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` and the tests to `tests/tier_counts.json`. Until then two GitHub checks fail for that reason alone.

## 6. What stays open

- Households with somebody under 65, their accounts, and whether the additional tax is a penalty.
- The engine counts `retirement_distributions` as income. By 20 CFR 416.1103(c), receipts from the sale of a resource "are not income but are resources that have changed their form". Does that cover withdrawals from a counted account? Until the owner says, both together are refused.
- `input_contract.json` marks access, periodic payments, job exit, penalties and taxes as missing for all three populations, so their accounts stay refused.
- The caller has to leave these accounts' money out of the bank, stock and bond inputs, and put what somebody `RECEIVING` gets into the income inputs. Nothing here can check it.
- Take-up, weights and months. Nobody is said to receive SSI.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

The amounts come from `year_overrides(parameters)` of `income_resources/ssi/year_overrides.py` and carry their year. A case for another year is refused: `AMOUNTS_OF_ANOTHER_YEAR`. `ssi/parameters.py` doesn't change.
