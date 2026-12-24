# Tax on benefits: the same worked examples on two PolicyEngine-US releases

## 1. What it's for

`src/populace_dynamics/tax_on_benefits.py` splits a household's federal income tax on Social Security between the Old-Age, Survivors, and Disability Insurance (OASDI) funds and Hospital Insurance (HI), but it accepts only policyengine-us 2.61.0. Later releases changed how they tax benefits: 2.238.4 lets the income in 26 U.S.C. 86(b)(2) fall below zero, and 2.238.5 bounds each spouse's share. After this pull request, a script runs the thirteen worked units on 2.61.0 and a current release and records which numbers moved.

## 2. What to build

`scripts/compare_tax_on_benefits_releases.py` holds:

- `EngineRelease(version, core_version, package_record_digest, wheel_sha256)`, frozen. `PINNED` takes the first and third from `PE_US_VERSION` and `PE_US_PACKAGE_RECORD_DIGEST` in `tax_on_benefits.py`. Its core is 3.33.12 and its wheel `069b150a34e569ce2fb19744e382947036546dae580b5b7d610acedd86c84679` (`docs/design/f1_tax_on_benefits.md`).
- `read_release(path)` returns the current release from `docs/design/tax_on_benefits_current_release.json`.
- `worked_units()` returns thirteen `WorkedUnit(name, year, unit, hand)`. Copy inputs and hand values from the fixture `results` and the tests in `tests/test_tax_on_benefits_oracle.py` (seven for 2026, six for 2024). `hand` holds the primary OASDI, HI and total, annual dollars as `Decimal`.
- `use_release(release)`, a context manager, sets the two constants of `tax_on_benefits` and restores them, also after an error. `tax_on_benefits_batch` reads both at each call.
- `run_unit(worked, release, python)` calls `tax_on_benefits_batch({name: unit}, year, python=python)` inside `use_release` and returns a `UnitOutcome(name, status, message, values)`. `values` maps 58 names to `Decimal`: `inclusion.` (2), `primary.` and `netted.` (3 each), `none.`, `pre_1993.` and `current.` (both readings and the 12 `LIABILITY_VARIABLES`), and `pe_us.` (8).
- `definition_gaps(components)` names each identity (docstring of `chapter1_liability`) that fails in a liability state:
  - `income_tax_before_refundable_credits` = `income_tax_before_credits`, plus `net_investment_income_tax`, `recapture_of_investment_credit`, `unreported_payroll_tax` and `qualified_retirement_penalty`, less `income_tax_capped_non_refundable_credits`;
  - `income_tax` = `income_tax_before_refundable_credits` − `income_tax_refundable_credits`.
- `compare(old, new)` takes two mappings of outcomes and returns a row for each unit and value: hand value or `None`, old, new, new minus old, and `SAME` or `CHANGED`. The tolerance everywhere is the larger of $0.01 and four times `float32_step` (`bridge/policyengine_us.py`) of the unit's largest liability on either side.
- `main`: `run --release pinned|current --python PATH --out FILE` checks the installation with `inspect_installation`, saves after each unit and skips finished ones; `compare --old FILE --new FILE --out FILE` writes `docs/design/tax_on_benefits_release_comparison.json`, with both releases, date, commit and every outcome, amounts as decimal strings.

**Despite the closing paragraph, download the two engines and, if it's missing, Python 3.13, nothing else.** Each engine gets a Python 3.13 environment outside the repository, from PyPI by name: `policyengine-us==2.61.0` with `policyengine-core==3.33.12`, and the current release with the core it resolves. "Current" is PyPI's newest release on the day you start, neither yanked nor a pre-release. `package_record_digest(text, "policyengine_us/")[0]` (same bridge file) gives the digest from the RECORD inside the published wheel. Commit the release file before the first run. After a result, don't change release, units, hand values or tolerance.

## 3. What it refuses

- `ReleaseRecordError`: a field missing or blank; a digest that isn't 64 hexadecimal digits; a current release older than 2.238.5 (compare numbers: as text, 2.61.0 sorts after it); an output file that another release or core started; two files of one version.
- `CoreVersionError`: the installed `core_version` isn't the release's.
- A unit without a sound answer gets the first status that applies instead of `OK`, never a zero:
  - `SECTION_86_MISMATCH` (`Section86MismatchError`);
  - `TIMED_OUT` (`PolicyEngineUSUnavailable` whose `__cause__` is `subprocess.TimeoutExpired`): a request stops after 1,800 seconds, which a busy machine can exceed. The next start runs it again; the committed record holds none;
  - `ENGINE_FAILED` (any other `PolicyEngineUSUnavailable`);
  - `DEFINITION_DRIFT` (a gap; values kept);
  - `INCLUSION_IGNORED` (values kept): `income_tax` is equal in all three states but `pe_us.tob_revenue_total` isn't 0, so the fixed inclusion no longer reaches the tax.

  `compare` lists such a unit as `NOT_COMPARED`; compared and not compared add up to thirteen. Any other error, such as the bridge's `UnpublishedSourceError`, ends the run.

## 4. Tests, written before the code

`tests/test_tax_on_benefits_releases.py` needs no engine. Import the script with `scripts/` on `sys.path` and replace `run_policyengine_us_variables` as `_invented_bridge` in `tests/test_tax_on_benefits.py` does. Keep the interpreter variables' names out of it: the test tiers go by the text. By hand, in dollars:

1. **Single, 70, 2026,** benefits 20,000, interest 30,000. Taxable benefits 0, 7,500 (rule before 1993) and 9,600. Deductions 24,150; 10 percent to 12,400, then 12. Tax 585, 1,354, 1,606: OASDI 769, HI 252, total 1,021. If a second release gives 1,630 for 1,606, HI and total rise by 24, OASDI by 0.
2. **Investment income:** benefits 40,000, interest 190,000. Tax 33,842, 38,642, 42,328, so 4,800, 3,686, 8,486. With net investment income tax of 912, `income_tax_before_refundable_credits` is 43,240; 43,265 is a gap.
3. **Earned income credit,** 2024: tax 500, 800, 800; credit 300, 100, 100. Primary 300, 0, 300; netted 500, 0, 500.

Properties, on 200 outcomes drawn with `numpy.random.default_rng(20261224)`, liabilities under 50,000: an `OK` outcome against itself gives only `SAME`; swapping releases flips every change and keeps every status; 1 dollar more in one value marks only that row.

A last test checks the committed record: thirteen answers from 2.61.0 that meet the hand values, thirteen outcomes from the current release, and changes and statuses recomputed from its own amounts.

**Independent comparison.** `section86_inclusions` (`section86.py`) codes the statute without the engine. `tests/test_tax_on_benefits_releases_oracle.py` takes its interpreters from `POPULACE_DYNAMICS_PE_US_PYTHON` (2.61.0) and `POPULACE_DYNAMICS_PE_US_CURRENT_PYTHON`, and skips without them. It reproduces the record's first unit on both, runs `_boundary_units()` of `tests/test_section86_oracle.py`, built by `_situation` there, for 2024 and 2026 through `run_policyengine_us_variables` (`bridge/policyengine_us_named.py`), and compares both taxable amounts with `section86_inclusions` on the unit's own `benefits` and `modified_agi`, not the engine's.

Name a test for each fault: both columns from 2.61.0; constants not restored after an error; a failed unit counted as unchanged; another core accepted; a new tax term unnoticed; an ignored inclusion reported as `OK`.

## 5. What it must not touch

Every file under `src/populace_dynamics` is sealed unless it's on `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py`. This piece changes no existing file. Don't edit that script or `tests/tier_counts.json`: the owner adds the tests' counts before merging, and until then that check on GitHub fails.

## 6. What stays open

- Whether the adapter moves to the current release: the owner's decision. A changed number, a status other than `OK`, or a live test that fails on the current release is a finding: name the first component that moved, change neither number nor test, and open the pull request all the same.
- The adapter refuses negative amounts, so these units can't reach the change in 2.238.4. Nor do they cover 2027, dependents' own returns or spouses' separate shares.
- If an engine can't be installed or keeps timing out, leave out the record and its test, and say so.

It claims nothing beyond these invented units.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
