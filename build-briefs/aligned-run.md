# Build the aligned run beside the unaligned one

## 1. What it's for

The model can choose which births and departures would meet outside totals (`open_population/alignment.py`), but no projection uses that choice. After this pull request, one call projects the same people twice, as drawn and with births and departures moved to the totals, and publishes what moved. Gates still score the unaligned run.

## 2. What to build

One new file, `src/populace_dynamics/aligned_run.py`, tested in `tests/test_aligned_run.py`. Keep that path: tests bar `alignment` imports in `open_population/`, and modules with "align" in their name from gate runs.

Rules, from `docs/design/open_population.md` §§3.1, 5.3, 5.4, 6.4 and 7: whole units at fixed weights, no choice of deaths, a complete table, nobody widowed by a departure. Bare file names are in `src/populace_dynamics/open_population/`.

- **`RunInputs`**, frozen: `initial_slice`, `modules` and `run_production`'s optional `emigration_hazard`, `scheduled_entries`, `schedule_builder`, `metadata` and `reserved_real_ids` (`harness.py`).
- **`margin_totals(result, cohorts, rules)`** returns `margin, year, stratum, total` in weighted persons. Causes and weights come from `result.events`, one `math.fsum` a cell. Rules label the year's opening slice joined with `cohorts[year]`, the entrants, once they carry `schedule.py`'s `entry_year` and `entry_kind`; for births, the mothers (`parent_person_id`) in the closing slice.
- **`run_aligned(make_inputs, request, *, bundle, rules, grid, rng_streams="direct")`** returns a frozen `AlignedPair`. `make_inputs()` gives each run fresh `RunInputs`. `request` is a `ProductionRequest`, `bundle` a `TargetBundle` in weighted persons. `rules` maps births, emigration, deaths and immigration to `rule(rows, year)`, one text label a row. `grid` is what `complete_table` takes.

**The unaligned run** is a plain `run_production`, finished first. Only `schedule_builder` is wrapped, to keep its frames as `cohorts`.

**The aligned run** is the same call with these two steps replaced where present, targets or not. Each labels the frame it receives, and chooses even from nobody, which refuses a positive target.

- **Departures.** Wrap the hazard. Take its probabilities and `exits._draw_ids`'s leads. A unit's uniform is the model's own: `DirectRNGStreams(draw_index, n_periods).tagged_child_generator(period_index, ProjectionModule.MORTALITY, EMIGRATION_STREAM_TAG, lead's ordinal).random()`. Its weight and contribution are the `fsum` of its members' weights. Call `select_units`, then return 1.0 for members of chosen units, otherwise 0.0. Offer `exit_unit_leads` and, for when nobody is left, `validate_empty_risk_set`, passing on the inner ones.
- **Births.** Wrap a `LiveRosterFertility`. `generate_events` on `dataclasses.replace(step, draws=...)` gives the women at risk and their uniforms (`step._uniforms`); `step._probabilities` gives the chances. The contribution is the woman's weight. Then run the step with draws of 0.0 for the chosen, `numpy.nextafter(1.0, 0.0)` for the rest.

**`AlignedPair`** has:

- `unaligned`, `aligned`, `choices`, `unaligned_table`, `aligned_table` (from `complete_table`);
- `displacement`, from `compare_tables` (each year's largest move, unsigned);
- `fidelity`: `check_fidelity` of every choice on the finished run, zero for a stratum without events, departures summed by unit first;
- `displaced`: margin, year, person, unit, stratum, weight, added or removed, for each person whose event a choice changed (for a birth, the mother).

## 3. What it refuses

New `OpenPopulationError` subclasses, by `code`:

- `MARGIN_NOT_ALIGNABLE`: a birth target without a `LiveRosterFertility`, or a departure target without a hazard.
- `ALIGNMENT_COVERAGE`: a target or grid year outside the run, a target missing from the grid, or a run year without all four margins there.
- `UNIT_SPANS_STRATA`: one unit, different labels.
- `STRATUM_CHANGED`: somebody whose event was chosen has another label afterwards.
- `CERTAIN_BIRTH_WITHHELD`: a woman with probability 1 who isn't chosen.
- `REPLAY_INPUTS_DIFFER`: opening slices, entrants or reserved IDs differ between the calls, or a step kept state: slices and events before the first year with a known target (without one, in all years), and that year's deaths and arrivals, must agree.
- `MARGIN_READOUT`: an event or a mother without a row, or not one label a row.

Existing refusals, such as `TARGET_ABOVE_MAXIMUM`, pass through.

## 4. Tests first

Shorten horizons as `test_harness.py` does, and make children with `_materializer` from `test_live_fertility.py` (`tests/open_population/`). Start in 2025; draw 0; tolerance 0. Departure uniforms of IDs 1 to 4 in 2026: 0.6745, 0.1267, 0.2001, 0.6736.

1. **Births.** Women 1, 2, 3 weigh 1, 2, 4; probability 0.5; injected draws 0.2, 0.6, 0.9; target 3; unaligned 1. Ranks 0.3, -0.1, -0.4 give sums 1, 3, 7: woman 2 is added, her child weighs 2, parities go from 0 to 1, 1, 0. A birth rule by parity raises `STRATUM_CHANGED`.
2. **A departed husband.** Husband 1 (weight 1.5, probability 0.25), wife 2 (1.25, 0), single man 3 (2, 0.5); target 3.5 in 2026. `ExitAwareMaritalStep` wraps `widowhood_marital_step`; `adopt_marital_state` is the fertility step (`cola_track_a/adapters.py`). Ranks 0.2999 (3) and -0.4245 (1): unaligned, 3 leaves (2.0); aligned, 1 too (3.5). Mortality removes 1 in 2027. Unaligned, the wife is widowed; aligned, she stays married, `spouse_abroad_person_id` 1, year 2026. Displacement: departures 1.5 in 2026, deaths 1.5 in 2027.
3. **Units.** Couple 1 and 2 (1.5 and 1.25, both 0.5, lead 1) in stratum A, target 2.75; singles 3 (2, 0.5) and 4 (1, 0.9) in B, target 2. Ranks -0.1745 in A, 0.2999 and 0.2264 in B: unaligned, 3 and 4 leave; aligned, 1, 2 and 3. A moves by 2.75, B by 1.
4. **Entrants.** 1 and 2 (weights 1, 2) start; 3 and 4 (4, 8) arrive in 2026 without an `entry_year` column; probability 0.5, no target. 2 and 3 leave: by year of entry, settled 2.0, arrived 4.0.

**Properties,** drawn rosters, all four margins, fixed seed:

- An empty bundle: both runs equal a plain `run_production`, frames and events.
- Targets in two years, one choice at a time in run order (a year's departures, then its births), each between 0 and the `maximum` that a pair with the earlier ones shows: every targeted cell passes, arrivals don't move, a fresh mortality step on the same rosters repeats the deaths, and the unaligned run still equals the plain one.

**Independent comparison.** For one year's units, without `alignment.py` or `streams.py`, the test ranks those with probability and weight above 0 by probability minus uniform, using `ProjectionRNGRegistry` (`engine/rng.py`) and `Fraction`. The prefix with the closest sum, then fewest changes, then no overshoot, then the shortest, must hold the same people.

**Faults a named test must catch:** a stateful mortality step shared by both runs; a member's uniform, not the lead's; departures made as deaths; additions netted against removals; a target year outside the run ignored.

## 5. What it must not touch

No existing file changes: those under `src/populace_dynamics` are sealed. The owner, not you, adds the lines to `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`) and `tests/tier_counts.json` before merging; until then two GitHub checks fail for that alone.

## 6. What stays open

- Real targets, tolerances and strata; whether to demand `bundle.require_frozen()`.
- Displacement limits (`corridor_status` stays `not_available`).
- Combining this with arrivals and departures settled together.

No claim about official totals or accuracy.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

- `RunInputs` says whether its sources are invented; if so, `run_production(…, invented_sources=True)`, and the result is a rehearsal. Targets come from `TargetBundle.from_controls`. Deaths of children born in either run are shown apart: their draws move with their place in the list of ids. One case joins live births with a death. Until girls born in the run join at 15, a production run with live births stops at the first girl's birth if it goes past 2039. That rule follows right after the refusal; until then the tests end before the first such birthday.
- `reserved_real_ids` has no default: pass every id of the source file, or `()` if nobody was left out. A function or class that hands it on has no default either.
