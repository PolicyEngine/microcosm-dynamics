# An entry point for projections under the 2026 baseline

## 1. What it's for

`run_track_a` in `cola_track_a/runner.py` compares benefits with and without a one-point cut in each yearly increase, under the 2008 Trustees' baseline. Under a 2026 baseline it stops, because 2009, 2010 and 2015 brought no increase and 2016 only 0.3 percent, and its labels would say "TR2008". This pull request runs it on invented people under any registered baseline, with a rule for those years and its own labels.

## 2. What to build

`src/populace_dynamics/baselines/labelled_run.py`. Paths below are in `src/populace_dynamics`; `sb` is `scenario_benefits.py`. Increases are fractions (0.027) by determination year, paid from the next January.

**The rule.** An increase is due only for a quarter "with respect to which the applicable increase percentage is greater than zero" (42 U.S.C. 415(i)(1)(B)). So a cut can cancel an increase, but never lowers a benefit. The caller names `sb.NegativeRatePolicy.REFUSE` or `FLOOR_AT_ZERO`. `REFUSE` wants every reformed increase above zero, so under a 2026 baseline it stops every row, even with a cut of 0.

**`increase_years(cola, reform, *, last) -> tuple[IncreaseYear, ...]`:** each year from `reform.first_reduced_determination_year` through `last`, with `year`, `baseline`, `reformed`, `taken` and `status`: `NO_INCREASE` (baseline 0), `CUT_IN_PART` (baseline below the cut) or `CUT_IN_FULL`. `reform.reduced_rate` raises under `REFUSE`, so call it on a copy with `FLOOR_AT_ZERO`. Nothing carries over.

**`check_mortality(baseline, model, years) -> dict[int, str]`:** `model.probabilities_for_year(frame, year)` at ages 0 to 120 for both sexes must equal `baseline.qx(year)` exactly. Returns `baseline.value_sources(year)["mortality"]` by year.

**`run_labelled(baseline_name, config: TrackAConfig, *, no_increase, base_params=None, seed=INVENTED_SEED) -> LabelledRun`:**

1. `get_baseline(baseline_name)`, `track_a_config_for(config, baseline)`, `config.check_runnable()`.
2. `increase_years` for each of `config.rows` (`REGISTERED_ROWS` in `cola_track_a/config.py`) through `reference_year`, from `baseline.cola_rates(config.tr2008_first_rate_year, config.reference_year)`. `REFUSE` acts here.
3. `build_track_a_inputs(config, baseline, data_provenance="invented", base_params=base_params, invented_seed=seed)` of `baselines/track_a.py`. This takes about 14 seconds, so put the later steps in a private function for the tests.
4. `check_mortality` for the projected years.
5. For each draw, `project_track_a(inputs, config, draw_index=draw, death_log=log)`.
6. Benefits, with `BenefitContext` and `StateLookups` of `cola_track_a/benefits.py`, used as in `run_track_a`. The `_Calculator` behind `reference_benefit_rows` always uses `REFUSE`. So call that function with `annual_reduction=0.0` in the config, for baseline amounts and counters. Then a subclass of `_Calculator`, whose `reform` has the caller's policy and the real cut, runs `opening_person` or `projected_person` for each person, by `basis`. The reformed amounts, times 12, replace `benefit_reform` and each component's `reform`. The subclass's `reduced_count`, which gives `reduced_increases`, counts only years whose baseline increase is above zero.

**`LabelledRun`** (frozen) holds `rows` (a table by row, with only the columns of `reference_benefit_rows` and `age_reference`), `counters` (the first pass's, by row, over all draws), `death_logs` (by draw, wave and year) and `record`, plain JSON with text keys:

- `data_provenance`: "invented". `labels`: `INVENTED_COHORT_LABEL`, `TRACK_A_LABELS[1:]` and "not a registered comparison".
- `baseline`: name and vintage. `rate_path`: the baseline's name.
- `mortality`: the model's class, `year_axis` true, step 4's sources, `model.provenance["age_convention"]`.
- `no_increase`: the policy, the cut, each row's `increase_years`.
- `config`: `config.as_dict()`. Under a 2026 baseline, `tr2008_alternative`, `tr2008_first_rate_year` and `mortality_base_year` move to the mapping `config_not_used`.
- `people`, by row and draw: opening, died, alive, with and without a benefit.
- `inputs`: `inputs.provenance["baseline"]`.

## 3. What it refuses

`LabelledRunRefusal(ValueError)` has a `reason`:

- `no_increase_rule_missing`: `no_increase` is `None`, or neither a policy nor its value ("refuse", "floor_at_zero").
- `increase_too_small`, with the row and all its years.
- `mortality_differs`, with the years.
- `baseline_amount_differs`: the two passes disagree.
- `no_reformed_benefit`: no positive reformed amount, with each `person_id`.
- `people_do_not_add_up`: opening isn't died plus alive, or a row holds somebody dead.

Other errors pass through.

## 4. Tests, before the code: `tests/baselines/test_labelled_run.py`

Pass `invented_base_params()` of `test_invented_smoke.py`. By hand, under `tr2026_intermediate`, whose increases from 2009 on are 0, 0, 3.6, 1.7, 1.5, 1.7, 0, 0.3, 2.0, 2.8, 1.6, 1.3, 5.9, 8.7, 3.2, 2.5, 2.8 and 2.7 percent, then 2.4 through 2030:

1. **Years.** A point from 2009 on: `NO_INCREASE` in 2009, 2010 and 2015, `CUT_IN_PART` in 2016 (0.3 taken), `CUT_IN_FULL` in the other 18. `REFUSE` names those four years.
2. **One benefit,** through the subclass's `_worker_paths`: a `PiaRecord` of 1,000 with eligibility and entitlement in 2009 and a claim factor of 1. In 2016, 2017 and 2018 it's 1,087.50, 1,090.70 and 1,112.50 without the cut, 1,045.40, 1,045.40 and 1,055.80 with it. In R0 in 2030, `reduced_count` gives 18.
3. **Deaths.** At 65 in 2026, `qx` is 0.015998 for men and 0.009809 for women. `check_mortality` accepts the baseline's model, and refuses 0.015999 for those men, naming 2026 alone.
4. **Labels** for R0, draw 0, also under `cbo2026_long_term`. `rate_path` is the baseline's name. Without `inputs` and `config_not_used`, `record` has no "tr2008" in any spelling. `json.loads(json.dumps(record))` equals `record`. The statuses through 2025 are case 1's. Under `tr2026_intermediate`, 2023's source is `tr2026_death_probs_historical`, 2024's `tr2026_death_probs_alt2`.

**The 2008 baseline doesn't change.** For R0, R1, R2 and R6, draws 0 and 1, under both policies, give `rows` to `tabulate_cola_age_profile` (`estimates/cola_age_profile.py`) with the arguments of `run_track_a`, its three labels and `a1_parameter_block()` among them. As JSON with sorted keys, each table has the bytes of `run_track_a`'s `["rows"][row]["tabulation"]`, and `counters` equal its `benefit_counters`.

**Properties,** with `numpy.random.default_rng(20261224)`:

- On 500 drawn paths, a third of the increases zero: no reformed increase is negative or above the baseline's, and no benefit falls. On 200 more, with increases of 1.1 to 9 percent, both policies agree.
- With three seeds of people, under `FLOOR_AT_ZERO`: another cut changes no death or baseline amount, and a cut of 0 makes both amounts equal.

**Independent comparison.** Amounts whose `basis` is `opening_stock` aren't rounded. So in R0, reformed over baseline is the product of `(1+reformed)/(1+baseline)` for 2009 to 2029, within 1e-12. Work it out in `Fraction`s from the percentages above, without the module: 0.844449.

**Five faults,** each caught by a named test:

1. The cut goes below zero: 0.813633.
2. Increases below a point stay whole: 0.846983.
3. The unused part is taken later: 0.814153.
4. `check_mortality` gets the 2008 model with the 2026 baseline.
5. `reduced_count` includes 2009, 2010 and 2015: 21.

Also run `tests/baselines/`.

## 5. What it must not touch

No existing file has to change; those under `src/populace_dynamics` are sealed. Don't edit `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner adds both lines before merging, and until then two checks on GitHub fail for that reason alone.

## 6. What stays open

- **Which policy counts** on real people. That run needs a registration and its own entry point.
- **The start** is 2010 (R6: 2008), as in `run_track_a`. The projection from 2024 is separate.
- **The next increase.** The law measures it from the last quarter that brought one (415(i)(1)(D)). So without 2016's, 2017's could be larger. That isn't modeled.
- **Half a year.** Deaths use the chance at the exact age; people are half a year older on average.
- **Disability rates** stay those of 2008.
- **Not claimed:** a table by age, anything about real people.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

`check_mortality` compares `model.probabilities_for_year` with `baseline.population_mortality(range(year, year + 1))`, not with `baseline.qx(year)`: `qx` is the chance at an exact age. People start in 2008 and 2010, before the first quiet row, so the run passes `claiming="old_whole_ages"` and takes `reference_benefit_rows` under every baseline. `record["rules"]` names both. It's about mortality only.
