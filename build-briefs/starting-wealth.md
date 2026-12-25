# Each household's starting wealth, retirement accounts and pension status

## 1. What it's for

The repository reads the PSID's answers on wealth, accounts and pensions, but nothing turns them into a state to project from (`docs/design/income_and_resources.md`, section 4.1, row WP1). This pull request gives each family of the waves 2013 to 2023 its parts of net worth, its employer accounts and each adult's pension status. Everything unknown is counted.

## 2. What to build

`src/populace_dynamics/income_resources/starting_wealth.py`. A household is a PSID family unit; `wife` is its head's spouse or partner.

- **`pension_concepts() -> tuple[str, ...]`**: the concepts below for both adults, for `read_family_items` in `data/psid_income_items.py`.
- **`starting_state(wealth, items) -> StartingState`**: one wave's frames from `read_family_wealth` (`data/family_income.py` for 2013, `data/psid_income_wealth.py` later) and `read_family_items`. The frozen result holds the DataFrames in bold, sorted by `interview`, head first, slots as listed. Money is whole dollars, `Int64`, null where unknown.

**`households`**, a row for each family in either table: `liquid_assets` (`checking_saving`, `stocks` and, from 2019, `cd_bonds_treasury`), `ira_annuity`, `other_property` (the other assets), `home_equity`, `debts` (all) and `net_worth`, the first four less `debts`. The wave's assets and debts are `WEALTH1_ASSETS[2013]` and `WEALTH1_DEBTS[2013]` in `family_income.py`, or `wave_registry(wave)["wealth_assets"]` and `["wealth_debts"]` in `psid_income_wealth.py`. Assets less debts must equal `wealth1`, and `wealth1` plus `home_equity` must equal `wealth2`, within `RECONCILIATION_TOLERANCE` (10 dollars). `wealth_state` is `complete`, `part_missing` (a null part or total), `does_not_add_up` or `no_wealth_record`; only `complete` has a `net_worth`. A null part makes only its own group null.

**`plans`**, ten rows a family: `adult` by `slot` (`job`, `job_second`, `previous_1`, `previous_2`, `previous_more`), with `account_state`, `balance` and `pension_state`. The rules read the `_state` columns (`previous_plans` by number), named without `head_` or `wife_`, and without `1_` or `2_` where both plans work alike. "No answer" is any state in `MISSING` (`data/psid_income_items_registry.py`) but `not_applicable`.

1. *Is there a plan?* If the type (`current_type`, `1_type`, `2_type`) is `not_applicable`, or the slot has none, the opening question decides: `coverage` for `job`, `tax_deferred` for `job_second`, `previous_coverage` for the others. `no` gives `none`, `not_applicable` gives `not_asked`, the rest `plan_unknown`. But after `yes`, `job_second` is `balance_not_asked`; `previous_2` is `none` if `previous_plans` is 1; `previous_more` is `none` if it's 1 or 2, `balance_not_asked` from 3. Where `previous_plans` has no answer, `no` to `another_plan` means 1.
2. *Where is the account?* `job`: in `current_amount` for `account` and `both`; `formula` gives `none`, no answer `plan_unknown`. Previous plans: `both` reads `combo_disposition` and `combo_amount` only; the `dc_` items ask about that account again (top of `data/employer_dc.py`). `account` reads `dc_disposition` and `dc_amount`. So do `formula` and `dont_know`, unless `dc_disposition` is `not_applicable`: then `none` and `plan_unknown`. `na_or_refused` gives `plan_unknown`.
3. *What became of it?* `left_to_accumulate` reads the amount. `rollover` gives `moved_to_ira`, as `ira_annuity` holds it. `withdrawn`, `annuitized` and `transferred` keep their names; the rest is `outcome_unknown`.
4. *The amount.* `reported` gives `balance`, `top_code` gives `balance_top_coded`, no answer `balance_unknown`. `not_applicable`, code 0, gives `zero_balance`, with 0, only where the code's text says "no money accumulated yet", "zero" or "nothing": `current_amount` in 2013 to 2017, `1_combo_amount`, and the head's `2_combo_amount`. Elsewhere it gives `balance_unknown`.

`pension_state` is the part paid by a formula. `job`: `covered` for `formula` and `both`, `none` for `account`, else `unknown`. Previous plans: `none` for `account`; otherwise any `receiving_now` in `status_1` to `status_6` gives `receiving`; else any `future_benefits` `expected`; else any `other` or no answer, or nothing at all, `unknown`; else `ended`. Where rule 1 decided, `none` and `not_asked` carry over and the rest is `unknown`. But `job_second` is always `none`.

**`people`**, by `adult`, has `pension_income`, last year's, from `retirement_pensions_receipt` (`yes`, `no`, `not_asked` or `unknown`), and `present`: `yes` for the head, and for a wife with any item that isn't `not_applicable`; otherwise `no` from 2015 and `unknown` in 2013, when code 0 also holds wives without income. In both cases her other states are `no_such_adult` or `presence_unknown`, and none counts as an unknown account.

`households` also gets `accounts_known` (the balances' sum), `accounts_unknown` (the number of plans in `plan_unknown`, `outcome_unknown`, `balance_unknown`, `balance_not_asked` or `no_pension_record`) and `net_worth_with_accounts`, null unless that number is 0.

**`counts`**: `table`, `column`, `state` and `rows`, for the state columns, `present` and `pension_income`.

## 3. What it refuses

`StartingWealthError(ValueError)` with a `code`: `WAVE_NOT_COVERED`, `WAVES_DIFFER`, `COLUMN_MISSING`, `INTERVIEW_INVALID` (missing, repeated or not positive), `UNKNOWN_ANSWER` (a state outside the item's codes), `VALUE_AND_STATE_DISAGREE` (a number outside that state's codes or beside a state in `MISSING`, or a null beside any other). `wave_registry(wave).items` in `psid_income_items.py` has the codes.

A family in only one table stays: as `no_wealth_record`, or with `no_pension_record` in every state but `present`, which is `unknown` for the wife.

## 4. Tests, before the code

`tests/income_resources/test_starting_wealth.py`. By hand, for 2019; amounts not named are 0, questions not named answered no, `previous_plans` as it fits:

1. Farm 50,000, vehicles 20,000, checking 12,000, bonds 8,000, stocks 30,000, IRA 100,000, farm debt 20,000, credit cards 10,000, home equity -10,000. Liquid 50,000, other property 70,000, debts 30,000, `wealth1` 190,000, net worth 180,000. The head's job plan is `both` with 40,000 (`covered`); a former employer's 25,000 was rolled over. Accounts 40,000, with net worth 220,000.
2. `stocks` null: liquid assets and net worth null, other groups unchanged. `wealth1` and `wealth2` both 10 higher: still 180,000; 11 higher: `does_not_add_up`.
3. Case 1, and the wife's job account is `dont_know`: 40,000 known, one unknown, `net_worth_with_accounts` null, net worth 180,000.
4. A former `formula` plan with `future_benefits` in `status_1`, `receiving_now` in `status_2` and 9,000 left; a former `both` plan with `future_benefits` and 30,000 left, given again in the `dc_` items. Accounts 39,000, not 69,000; `receiving` and `expected`.
5. A job plan of type `account`, amount code 0: `zero_balance` in 2013, `balance_unknown` in 2019.
6. No spouse: the wife's `present` is `no`, `accounts_unknown` 0.

Drawn with a fixed seed, 300 families a wave, a tenth in only one table:

- The parts add up to net worth, and `counts` to one, ten and two rows a family.
- Making a part null, shuffling, or adding a family changes nobody else's rows.

Independent: `employer_dc_balances` in `employer_dc.py` sums the same accounts from raw codes (its `head_prev1_dc_amount` is `head_1_dc_amount` here). Draw types, dispositions and amounts (never 0) independently for 500 families of 2013, and decode them with the registry's codes. For each family `accounts_known` equals `employer_dc`, and the plans in `moved_to_ira`, `balance_unknown` and `balance_top_coded` equal `employer_dc_ira_rollover_items`, `employer_dc_unreported` and `employer_dc_top_coded`. Rule 4's list matches the registry's texts.

Faults to catch: a null part read as 0 (2); an unknown balance as 0 (3); a rollover counted (1); a `both` account counted twice (4); `receiving_now` missed (4); a family in one table dropped (drawn).

## 5. What it must not touch

Existing files stay as they are. The owner, not the builder, adds the module to `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` and the tests to `tests/tier_counts.json`. Until then two GitHub checks fail for that reason alone.

## 6. What stays open

- Waves before 2013, Microcosm's own population, and the link to a projection's people.
- Vesting, benefit amounts, withdrawals, periodic payments, access to an account, whose the wealth is, and other members' accounts (never asked).
- The PSID fills gaps in wealth, so only invented data gives `part_missing`. Its `_acc` flags aren't carried over.
- In 2013 to 2017 `not_asked` can hide a job, as code 0 also holds unknown work status.
- `pension_income` leaves out annuities and IRAs; the plan questions can leave out pensions already being paid.
- `employer_dc_balances` checks the code only. It reads the questionnaire the same way.

It doesn't age wealth, price an annuity or validate the survey.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 25 December, after all pieces were read together

This replaces what the sections above say about the same thing.

The text column `pension_income` becomes `has_pension_income`, with the same three words. Another table of the model has a column `pension_income` in dollars, and one name mustn't mean both. Change it everywhere in the module, its tests and the description.
