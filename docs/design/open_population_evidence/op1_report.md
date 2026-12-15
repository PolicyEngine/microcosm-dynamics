# OP1 implementation report

## 1. Changes and design

The review fixes implement `docs/design/open_population.md` on master,
revision 14, SHA-256
`ca67cbfdb7c94d0de10ad304f4bb9744da90af076f54061a146a45a870ecf339`.
`git diff 5c82dbd9 origin/master -- docs/design/open_population.md` confirms
that OP1's milestone row, horizon rule and stock-flow properties did not
change since revision 12. Revision 14 clarifies §7's alignment death property:
mortality receives the previous year's roster plus that year's scheduled
entrants. The seam appends entrants before mortality
(`src/populace_dynamics/engine/loop.py:271–297`), and OP1 declares their
arrivals before delegating the call
(`src/populace_dynamics/open_population/harness.py:226–235`).

Base: `7e635bba`, branch `openpop-op1-harness-20261024`. `daa1f58d` merged
master `4e20c6e4` into the branch, and `fa862935` merged master `d8302233`
for the coordinator's tier slot.

The build's sandbox could not write `.git`, so the main session committed
its tree in logical steps on this branch: `7d321aef` (the fast path, its
tests and the reducer exclusions), `a8c627a8` (the review fixes) and
`0d0c073c` (a production test at the registered 2100 horizon). The
measurement and this report followed in `3d69b1fc`. Review r2's three minor
findings are fixed in `1647a4ba`, and review r3's minor finding in the commit
after the master merge `daa1f58d` (§4). No history was rewritten.

`run_production(initial, modules,
ProductionRequest("tr2026_intermediate"), ...)` projects to 2100.
Shorter reads use `result.read_prefix(year)`. Production results carry
`kind="production"` and their scenario; gates carry `kind="gate"` and
`scenario=None` (`open_population/harness.py:301–328`,
`open_population/gates.py:76–88`). Production metadata stays open for OP6.

The scope remains accounting conformance and seam mechanics. The build
admits no demographic law or population forecast.

## 2. Resource measurements and stream cost

Measurements use invented rosters, emigration probability 0.02 and 75
projected years, 2026–2100. The script and the detailed results are
`op1_run_size.py` and `op1_run_size.json` beside this report. Each roster
size and emigration stream runs in its own worker process, one at a time.
Each measurement records the host load, wall time, peak RSS, retained
snapshot bytes and the leading cProfile costs. The main session ran it on
the committed code (`0d0c073c`), outside the build's sandbox. The JSON's
load triples, taken at each worker and projection boundary, give one-minute
load averages of 120.2–136.4 and five-minute averages of 86.6–96.5. The
build's own sandboxed run is not used: the sandbox ran the build's tests far
slower than this host (§3), and its timings distorted ratios as well.

Mortality uses `apply_mortality`, which draws person streams
(`engine/steps.py:125–131`); fertility uses `AsfrFertilityStep` with invented
rates and tagged person streams (`baselines/fertility.py:114–126`).
`advance_age` draws nothing (`engine/steps.py:142–148`). The marital step is
`no_marital_transitions`, required for nonzero emigration
(`open_population/exits.py:64–67`). The sealed loop retains its original
registry for every module and adapter draw. (This section measures OP1 as
merged in #566. Since the injection follow-up, §6, the adapters' person and
tagged draws come from `DirectRNGStreams` by default; the script now
compares three stream modes. §6 reports its host run, kept in
`op1_run_size_injection.json`; `op1_run_size.json` keeps this section's
run.)

All six runs reconciled 75 periods with zero count and weight residuals and
zero revaluations. For each roster size, the direct and registry runs give
the same projection hash, so the fast path changes no draw.

| Initial people | Mortality person-years | Emigrants | Profiled seconds, registry emigration | Profiled seconds, direct emigration | Peak RSS (MB), direct |
|---:|---:|---:|---:|---:|---:|
| 25 | 4,299 | 82 | 5.46 | 4.36 | 191.0 |
| 100 | 11,936 | 248 | 9.35 | 6.62 | 194.7 |
| 400 | 43,793 | 848 | 26.85 | 16.85 | 200.2 |

The RNG shares are shares of profiled projection time, measured by disjoint
wrappers (`op1_run_size.py:57`, `:208`). "Sequences" covers root, period and
module construction; "full setup" adds the leaf sequence and the generator.
The two overlap and must not be added.

| Initial people | Emigration stream | Sealed loop, sequences | Sealed loop, full setup | Emigration, full setup |
|---:|---|---:|---:|---:|
| 25 | Registry | 34.77% | 37.06% | 24.49% |
| 25 | Direct | 45.34% | 48.57% | 1.34% |
| 100 | Registry | 42.70% | 44.95% | 35.04% |
| 100 | Direct | 64.45% | 68.13% | 2.02% |
| 400 | Registry | 47.95% | 50.30% | 42.15% |
| 400 | Direct | 80.44% | 84.63% | 2.62% |

With emigration on the direct path, building the registry's sequences for the
sealed loop's own draws takes **45%, 64% and 80%** of profiled runtime at 25,
100 and 400 initial people, and the share grows with the roster. Here the loop
draws 1.16–1.33 person-level registry streams per person-year (a mortality
person stream for everyone, and a fertility tagged child for women of
childbearing age), plus 600 module generators per run. Person-stream setup
alone takes 32%, 53% and 72%. Adapters that do more non-random work would lower
these shares, and adapters that draw more person streams would raise them.
cProfile inflates call-heavy code, so the shares are indicative; the unprofiled
timings below are the cleaner comparison.

The unprofiled microbenchmark interleaves five repetitions of 400
tagged-child draws (`op1_run_size.py:376`; the raw samples and loads are in
the JSON's `rng_microbenchmark`).

| Stream | Median µs per draw, 7 periods | Median µs per draw, 75 periods |
|---|---:|---:|
| Registry | 49.1 | 201.0 |
| Direct | 6.1 | 6.2 |

The registry's cost per draw grows about fourfold from 7 to 75 periods,
because `_period_sequence` spawns n_periods + 1 children on every call
(`engine/rng.py:61–67`). The direct path's cost does not depend on the
horizon. At 75 periods and about 1.2 registry draws per person-year, the
sealed loop's registry setup alone comes to roughly 240 seconds per million
person-years unprofiled, against about 7 seconds on the direct path.

Average profiled cost per mortality person-year is 0.38–1.01 ms with direct
emigration and 0.61–1.27 ms with registry emigration. It falls as the roster
grows, because fixed per-year costs spread out. The JSON marks a two-point
marginal fit as unusable under varying host load. These are engineering
extrapolations that include fixed and profiling overhead, not bounds.

The 150 annual-frame references share 76 three-column snapshots. Retained
snapshot bytes are **117,656**, **300,732** and **1,050,396** at 25, 100 and
400 people, against full-copy totals of **4,058,725**, **11,067,075** and
**40,445,014**. Peak RSS across the six workers ranges from 191.0 to
202.5 MB. The snapshot totals measure retained frame bytes; they do not
predict an equal fall in RSS.

```sh
.venv/bin/python docs/design/open_population_evidence/op1_run_size.py --sizes 25 100 400 --output docs/design/open_population_evidence/op1_run_size.json
```

Only `person_id`, `year` and `weight` are retained in `AnnualTransition`:
`engine/accounting.py:690–703` reads these three columns, and
`engine/accounting_history.py:152–159` calls that reader and reconstructs
those same columns. OP1 stores one snapshot per boundary and shares it
between adjacent transitions (`open_population/harness.py:221–247`, `:273`).
The ledger indexes declarations by year
(`open_population/events.py:68–79`, `:102–103`), and `close_period` reads
that year's tuple (`open_population/harness.py:242`), avoiding a scan of all
prior events.

The full Microcosm-sized measurement remains an **open OP1 item before
OP10a**, as design §8 requires. The open-population lane runs it locally,
under `heavy`, in a quiet window, on invented data; otherwise it waits for
OP10a. The small-run figures above are planning estimates, not a
demonstrated scaling law.

The fast-path invariant is: **at every valid stream address, the direct stream
equals `ProjectionRNGRegistry`**. `open_population/streams.py:122–138`
constructs the same entropy and spawn keys as `engine/rng.py:61–100` and
`:102–156`; its tagged period-zero cases preserve the separate root and
spawned-child convention. Tests compare entropy and spawn key (values and
element types), pool size, eight state words and four draws across the
specified exhaustive grid and 24 generated examples. The exact emigration test
independently uses the sealed registry, rather than the fast class.

A second invariant covers refusals: **for arguments of built-in and NumPy
types, wherever the registry returns or raises, the direct class does the
same, with the same stream or the same exception type and message**. The
direct class therefore repeats the registry's steps in its order, without
building the children:

1. the module (`engine/rng.py:73`), then the period interval (`:62–65`);
2. the root seed (`:66`). The draw seed is recomputed on every call, as the
   registry's is, so NumPy's overflow handling under `np.errstate` applies each
   time. Only an exact `int` seed's root is kept, and it is rebuilt when the
   seed changes (`open_population/streams.py:93–113`). Any other seed's root is
   rebuilt on every call, as the registry's is, so a draw changed in place to
   an equal value of another type gets the registry's outcome. A refused seed
   is never kept, so a non-integer draw, or a negative `int` seed from a draw
   changed after construction, fails at this step on every call, ahead of a
   malformed horizon or period. Each returned sequence gets its own copy of the
   root's entropy list, as the registry's fresh root gives it;
3. `spawn(n_periods + 1)` (`:67`). `_spawned_length` refuses a negative
   count with spawn's `ValueError`, then takes `len(range(count))`, which
   refuses a non-integer or a count past `ssize_t` with spawn's own message;
4. the list lookup (`:67`). `_spawned_position` indexes an empty list, so a
   non-index type or an index past `ssize_t` gets CPython's own message. It
   then wraps a negative position and checks it against the spawned length,
   as the list lookup does. The spawn key holds the Python `int` position,
   as the registry's does.

A tagged child at period zero repeats the tagged root, its
`spawn(child_index + 1)` and its lookup (`engine/rng.py:142–144`).

The one exception is a spawn count the registry cannot complete. `spawn`
returns a list of `count` children, so its time and memory grow with the
count. On this host `spawn(10**6)` took 2.45 s and reached a peak RSS of
412 MiB, against 0.26 s and 72 MiB for `spawn(10**5)`. At that rate a count
near 2^32 would need hours and terabytes, so the registry never finishes,
while the direct class returns at once. The engine's counts are
`n_periods + 1`, where `n_periods = end_year - start_year`
(`engine/loop.py:216`): 76 in the measured runs to 2100. The loop numbers
periods from 1 (`engine/loop.py:268–270`), so it never asks for a
period-zero tagged child.

User-defined argument types are outside the claim. NumPy's `spawn` adds the
count to an integer and converts the sum through `__int__`, and the direct
class calls a period's or child's `__index__` twice. So a count type without
`__int__` or `__radd__`, or a stateful `__index__`, can be served by one class
and refused by the other, or served a different stream by each. The engine
passes none of them: periods and ordinals come from `enumerate`
(`engine/loop.py:263–270`), and production draws must be exact `int`s
(`open_population/harness.py:86–87`).

`test_combined_and_malformed_refusals_match_registry` tries every
combination, for all six methods, of:
- 18 periods: −1, past the horizon, 0.0, 1.5, 7.0, `np.int64`, `True`,
  `None`, `np.float64`, `np.float32`, `np.bool_`, two `Decimal`s, a 0-d
  array and a one-element array, besides valid ones;
- three modules, one of them unknown;
- nine tail values, including −1, 1.5, `np.bool_`, a 0-d array and NumPy
  integers that wrap on `+ 1`;
- ten horizons: 7.0, 7.5, `np.float64`, counts past `ssize_t`, and NumPy
  integers whose count wraps negative or to zero.

`test_non_integer_draw_refusals_match_registry` adds four non-integer draws
and an `np.int64` one against malformed horizons and periods, and
`test_generated_malformed_addresses_match_registry` adds 80 Hypothesis
examples over all of these. Nine tests pin the root's state:
- `test_returned_sequences_do_not_share_the_cached_root` and
  `test_returned_generators_do_not_share_the_cached_root`: every method,
  including the tagged child emigration draws from and the period-zero
  tagged cases, hands out its own entropy list;
- `test_root_follows_the_draw_seed_as_the_registry_does`: 0-d draws of
  NumPy and object type mutated in place, including to a seed whose hash
  equals the cached one's, and an overflowing `np.uint64` draw under
  `np.errstate(over="raise")`;
- `test_cached_root_follows_exact_int_seeds_compared_exactly` and
  `test_cached_root_follows_generated_exact_int_walks`: exact `int` draws
  past `int64`, past float precision and past float range, seeds that match
  an earlier one in their low 64 or 1,100 bits, and a draw whose seed is the
  cached seed's negative, through every method. The second walks generated
  draws by fresh values, one-bit flips, one-bit steps and negations;
- `test_root_ignores_an_equal_seed_of_another_type` and
  `test_root_ignores_an_equal_seed_set_on_the_frozen_field`: a draw changed
  in place to an equal float, `Fraction`, `Decimal`, complex, NumPy
  integer, `np.True_` or `np.ma.masked`, and a field replaced through
  `object.__setattr__` with an equal float, `Decimal`, NumPy integer,
  `int` or `True`;
- `test_refused_seed_is_refused_on_every_call` and
  `test_refused_int_seed_is_refused_on_every_call`: a non-integer draw,
  whose seed never reaches the cache, and a negative `int` seed, the one
  refused seed that does.

`test_negative_position_wraps_as_the_list_lookup_does` wraps positions
inside and below the spawned range. Every comparison checks the element
types of the entropy and the spawn key as well as their values.

Reviews r3, r4 and r5 probed further. Their probes, rerun on the current
code, give:
- no difference in 2,352 addresses (negative floats, ±inf, NaN,
  `np.uint64`, 2^64, strings, `Fraction`, complex and more);
- no difference in 17,544 comparisons over integers of every NumPy width at
  their edges, `np.bool_`, a period equal to the horizon and draws up to
  2^200;
- no difference in 2,640 comparisons over other built-in, NumPy and pandas
  types;
- no difference in 1,440 comparisons of draws changed between calls on one
  instance, including equal values of other types, NaN, and `np.errstate`
  toggled between calls;
- no difference for a 0-d draw whose dtype is reassigned, or one changed to
  `pd.NA` or `np.ma.masked`, and none in 968 comparisons of negative
  indices of every NumPy width;
- agreement with the registry on aliasing, a mutated draw and the
  `np.errstate` overflow. Returned entropy lists are distinct, and after
  320 calls with every returned list edited the cached root is unchanged;
- 29,880 valid-address identities, 12,320 three-way identities with
  `dee1e1b7` (including `bit_generator.state`) and 4,556 period-zero
  tagged-child identities.

The 78 differences left are all user-defined types of the kinds named
above. Equality, hashing, `repr`, `dataclasses.replace` and pickling at
protocols 0 to 5 behave as before; a used instance's pickle carries its
cached root and unpickles to the same streams.

On this host the direct path costs 8.3 µs per draw at period 5 and horizon
75, against 8.0 µs at `3d69b1fc`, 8.3 µs at `6361b4c0` and 265 µs on the
registry (process CPU time, seven interleaved repetitions of 2,000 draws;
one run at a one-minute load of 176, not in `op1_run_size.json`). At a load
of 10 to 20 the review r4 fix measured 6.6, 6.2 and 212 µs. The ratios
agree: the direct path costs 1.04 to 1.07 times `3d69b1fc`'s, and the
registry about 32 times the direct path.

## 3. Tests, collection, style and scope

All tests and mutation checks ran in one process at a time, with modest
Hypothesis budgets and no xdist. The build ran its checks inside its
sandbox, so the main session reran them on the committed code. The timings
in this section are pytest's own reported wall times, not measurements in
`op1_run_size.json`. The build's sandboxed run of the required command
reported 231 passed in 660.26 s, with the 2100 test dropped. On this host,
runs by the author and reviews r8 to r10 took 8 to 20 s, varying with host
load.

The build dropped its production run to 2100 because its sandboxed pytest
run reported 62 s for it. On this host, `pytest --durations` reports
0.59 s, so
`test_registered_scenario_projects_to_its_horizon_on_inventions` keeps it
(`0d0c073c`): a three-person invented roster with emigration on projects to
TR2026's `LAST_YEAR`, and a 2030 prefix equals the run's leading slices.

The required command gives **341 passed and 1 strict xfail, with 2 existing
fixture warnings**: OP1's 334, and the 7 OP0.1 record tests that master
keeps in `tests/open_population/test_op0_1_records.py`, which the tier-slot
merge `fa862935` brought in. Its time varies with host load: runs by the
author and reviews r8 to r10 took 8 to 20 s by pytest's report, r10's
20.06 s at a one-minute load of 98. At
`0d0c073c` OP1's part gave 232 passed in about 8 s; review r2's refusal tests
added 37, review r3's fix 30, review r4's fix 3, review r5's fix 20, review
r6's fix 10, review r7's fix 1 and review r9's fix 1. It covers the
self-contained horizon test, the reversed-roster example, the gate metadata
refusals and every reducer identity, reachability and initializer check.

```sh
.venv/bin/python -m pytest -q tests/open_population tests/estimates/test_birth_evidence_artifact.py tests/test_entrant_schedule.py tests/test_entrant_domains.py tests/test_entrant_id_allocation.py
.venv/bin/python -m pytest --collect-only -q tests/open_population --ignore=tests/open_population/test_op0_1_records.py | tail -1
```

OP1's collection gives **231 tests**, all classified as `unit` (seven
modules, including the original six); without the `--ignore`, the folder
gives 238. That is 171 more than the 60 reviewed at r1,
102 more than the 129 reviewed at r2, 65 more than the 166 reviewed at r3,
35 more than the 196 reviewed at r4, 32 more than the 199 reviewed at r5,
12 more than the 219 reviewed at r6, 2 more than the 229 reviewed at r7 and
1 more than the 230 reviewed at r8 and r9.

Black and Ruff pass over every touched Python file, and `git diff --check`
is clean.

```sh
.venv/bin/black --check -l 79 src/populace_dynamics/open_population tests/open_population scripts/first_estimates_birth_evidence.py tests/estimates/test_birth_evidence_artifact.py docs/design/open_population_evidence/op1_run_size.py
.venv/bin/ruff check src/populace_dynamics/open_population tests/open_population scripts/first_estimates_birth_evidence.py tests/estimates/test_birth_evidence_artifact.py docs/design/open_population_evidence/op1_run_size.py
git diff --check
git diff --stat d8302233
git diff --quiet d8302233 -- src/populace_dynamics/engine src/populace_dynamics/baselines src/populace_dynamics/cola_track_a src/populace_dynamics/track_b gates.yaml runs
git diff d8302233 -- tests/tier_counts.json tests/README-tiers.md
```

Against master `d8302233`, merged at `fa862935`, the sealed paths are
unchanged: `git diff --quiet` exits 0. It prints nothing whether or not a
file differs, so its exit status is the check. The shared tier files
change only by the recount below.
Before review r9's fix these commands named `7e635bba`, the base before the
first master merge, against which they show master's own changes; the r9
fix named master `4e20c6e4`, and the tier-slot recount names `d8302233`. The
three new files, `open_population/streams.py`,
`tests/open_population/__init__.py` and
`tests/open_population/test_streams.py`, lie within the allowed scope.
The test modules, including the new stream module, classify as `unit` under
the repository's `_classify_test_module`.

The tier-slot commit recounts the shared tier inventories without
collecting the whole repository. Against `d8302233`, the only test modules
that differ are OP1's seven new modules with their `__init__.py`, and
`tests/estimates/test_birth_evidence_artifact.py`, whose only change adds
OP1's nine module paths to a tuple. Collected tier by tier, OP1's modules
give 231 `unit` tests and none in any other tier. The changed module gives
13 `artifact` tests at master's version and at the merge, and master's
`tests/open_population/test_op0_1_records.py` collects 7 with and without
OP1's `__init__.py`. So `tests/tier_counts.json` and `tests/README-tiers.md`
move `unit` from 18,549 to 18,780 and the total from 25,119 to 25,350. CI's
tier-policy test, which collects the whole suite, checks them.

No sealed engine, baseline, Track A, Track B, gate contract or committed
run changed, and the shared tier files change only by that recount. The
only other changes outside OP1 sources, tests and
`docs/design/open_population_evidence/op1_*` add OP1's nine modules,
`streams.py` among them, to `POST_REVIEW_SOURCE_EXCLUSIONS` and its exact
pin.

Closed-run equality means equality with the sealed loop run on the
canonical initialized slice, with the same scheduled frames and draw.
OP1 canonicalizes after initialization (`open_population/harness.py:190–193`),
matching the sealed loop's entrant-year sort (`engine/loop.py:284–286`).
The underlying two-mother ASFR/materializer gap remains a strict xfail:
`baselines/fertility.py:114–128` keeps mother row order and
`engine/steps.py:473–497` assigns child IDs and parents in that order.

The runtime gate closure test admits third-party helpers and refuses project
alignment modules. `pandas.core.computation.align` is a third-party helper
loaded at run time; it is outside the `populace_dynamics` namespace.

## 4. Review r1 and fixes

Paths below are relative to `src/populace_dynamics/` for source and
`tests/open_population/` for test names. The build's sandbox could not
commit, so the main session committed its tree (§1).

| Finding | Severity | Fix and test that pins it | Commit |
|---|---|---|---|
| 1 | Major | `open_population/harness.py:60–95` freezes the TR2026→2100 lookup, derives the read-only request end year and gives accurate field-type errors. Tests `test_registered_production_horizon_matches_baseline`, `test_production_horizon_is_bound_to_scenario`, `test_conflicting_production_end_years_cannot_be_constructed`, unknown-scenario/type tests and result-kind tests pin the boundary. | `a8c627a8`, `0d0c073c` |
| 2 | Major | `test_exact_emigration_stream` compares the ledger against the sealed registry; `test_emigration_marginal_and_non_degenerate` checks 4,000 invented people at q=.5/p=.25; `test_emigration_uniform_distinct_from_other_person_streams` checks mortality and ASFR independence. | `a8c627a8` |
| 3 | Major | `open_population/gates.py:28`, `:44–89` uses explicit keyword-only arguments and a frozen two-key metadata allow-list. `GateTargetRefused` rejects unlisted metadata before adapters run. `test_gate_refuses_unlisted_metadata_before_any_adapter` and `test_gate_allowed_metadata_reaches_advance_age` pin both sides. Request target keywords and runner unknown keywords are rejected by their explicit signatures. | `a8c627a8` |
| 4 | Minor | `test_independent_horizons_change_open_but_not_closed_shared_slices` runs the sealed loop on invented frames without git, exec or file reads; it cites the design evidence script as provenance. | `a8c627a8` |
| 5 | Minor | Stable canonical sorting follows initialization (`open_population/harness.py:190–193`). Closed-run comparisons use that canonical slice; `test_non_sorting_person_mortality_is_order_invariant` pins non-sorting mortality. The sealed-function xfail stays. | `a8c627a8` |
| 6 | Minor | `open_population/exits.py:77–83` makes `_ExitAdapter` harness-only; `_project` constructs it after compatibility validation. `test_package_exposes_no_public_exit_adapter` pins the public surface. | `a8c627a8` |
| 7 | Minor | Three-column snapshots, shared adjacent boundaries and year-indexed events reduce retained state and ledger scans. `test_annual_transitions_retain_only_accounting_columns` and `test_year_index_preserves_declarations_and_returns_a_snapshot` pin them. §2 records nonzero-emigration profiles, draw timings and the open full-size item. | `a8c627a8` |
| 8 | Minor | `test_running_gate_loads_no_project_alignment_module` executes a complete one-person gate in a fresh process and checks the loaded project namespace. | `a8c627a8` |
| 9 | Minor | Scheduled entrants join closed-run differential tests; six fixed slots have offsetting weight-swap tests, including marital mutation in place. Two explicit stock-flow examples pin q=.25/p=.35 with entrants; the property budget rises from 8 to 12. | `a8c627a8` |
| 10 | Minor | Source imports shared entry-kind constants, removes the duplicate allocator check and adds the requested docstrings. The schedule seam's exact-object validation test stays. A test package marker prevents top-level collisions. §1 cites revision 14 and below states the entry-year convention. | `a8c627a8` |
| 11 | Coordinator addition | `open_population/streams.py` directly constructs all required registry addresses, preserves period-zero tagged streams and matches refusals. `test_streams.py` covers the exhaustive grid, generated addresses and invalid addresses. Only emigration uses the fast class (`open_population/exits.py:145–161`). Both reducer exclusions include the new module. | `7d321aef`, `a8c627a8` |

The stream rechecks ran the actual three new tests against copied exit modules.
The live source stayed byte-identical, and test bindings were restored.

| Mutation | Recheck result |
|---|---|
| M03: mortality person stream reused | Killed: exact stream, marginal and independence tests fail (3/3) |
| M04: one shared emigration uniform | Killed: exact stream and marginal tests fail (2/3) |
| M05: fertility tagged stream reused | Killed: exact stream and independence tests fail (2/3) |
| M12: per-slot fixed-stock fence removed | Killed: all six offsetting weight-swap tests fail with DID NOT RAISE AccountingIdentityError (6/6); live source stayed byte-identical |

M20's redundant harness allocator check was deliberately removed; the seam's
check remains pinned by `test_validator_receives_the_exact_returned_metadata`
(the test that killed M21 in review r1). No new M21 mutation run is claimed.

### Review r2

Review r2 (delta review at `3d69b1fc`) approved with three minor findings.

| Finding | Fix and test that pins it |
|---|---|
| 1: the report's load range and unsupported timing figures | §2 now gives the JSON's load ranges. §3 labels each timing as a pytest wall time, outside the JSON, and gives the host figures from a rerun. |
| 2: refusal precedence lacked a test; mutant N10 survived | `test_combined_and_malformed_refusals_match_registry` and `test_generated_malformed_addresses_match_registry` compare type and message at combined invalid addresses (§2). N10 now fails them. |
| 3: a non-integer horizon was accepted where the registry refuses it | `1647a4ba` added integer checks for the registry's spawn and list lookup, in its order, and built the period-zero tagged root before its spawn count. Review r3's fix replaced those checks with exact mirrors (below). Float and `np.float64` horizons, float periods and float children are in the refusal grid. |

| Mutation of the r2 fix | Result |
|---|---|
| Pre-fix `streams.py` (`3d69b1fc`) | Killed by the refusal grid |
| N10: module and period checks reversed | Killed |
| Spawn-count check removed | Killed |
| List-index check removed | Killed |
| Spawn-count and list-index checks swapped | Killed |
| Period-zero child spawn-count check removed | Killed |

### Review r3

Review r3 (Opus 5.5 delta check at `daa1f58d`, which merged master `4e20c6e4`) approved. Its 16 mutants of the r2 fix were killed except one equivalent on every input the engine passes. It had one minor finding.

| Finding | Fix and test that pins it |
|---|---|
| 1: the refusal invariant was stated too broadly. 288 of 2,352 exotic addresses differed: NumPy float, bool and `Decimal` periods got a differently spelled message; a 0-d integer array period was served by the registry and refused here; a non-integer draw failed at a later step; a period-zero `np.True_` child failed differently; and spawn counts of 2^64 or more were refused only by the registry | `_spawned_length`, `_spawned_position` and the cached root (§2) repeat the registry's steps exactly. The report states the invariant wherever the registry returns or raises, and names the one exception, counts it cannot complete. The refusal grid adds every input class above, NumPy integers that wrap, counts past `ssize_t` and malformed draws. The probe's 2,352 addresses now agree. |

| Mutation of the r3 fix | Result |
|---|---|
| `streams.py` at `1647a4ba` | Killed |
| Root built after the spawn and lookup | Killed |
| Negative-count check removed | Killed |
| Spawn length by `operator.index` instead of `len(range(...))` | Killed |
| Length bound check removed | Killed by the horizon `np.uint64(2**64 - 1)`, whose count wraps to zero |
| `ssize_t` re-raise removed | Killed |
| Spawn key holds the raw period | Killed |
| Period-zero child key holds the raw child | Killed |
| Period-zero child lookup skipped | Killed |
| Lookup by `operator.index`, no list probe | Killed |
| Period-zero spawn before its tagged root | Killed |
| Review r3's A12: spawn count `n_periods` instead of `n_periods + 1` | Killed (it survived r3) |
| Root rebuilt on every call instead of cached | Survives as intended: it changes cost only |

### Review r4

Review r4 (Opus 5.5 delta check at `dee1e1b7`) approved, with three minor findings and a nit. It also confirmed that the merge tree still equals `git merge-tree 1647a4ba 4e20c6e4`, and that the counts changed only by 30 new unit tests: 24 in the refusal grid and 6 in the draw test.

| Finding | Fix and test that pins it |
|---|---|
| 1: the invariant still failed for user-defined types (150 of 806 such comparisons), and the cached root missed a mutated 0-d draw and a later `np.errstate(over="raise")` | Negative positions wrap as the list lookup does. The draw seed is recomputed per call, and the root is rebuilt when it changes. The invariant is scoped to built-in and NumPy types, and the paragraph above names the user-defined cases left. Pinned by `test_negative_position_wraps_as_the_list_lookup_does` and `test_root_follows_the_draw_seed_as_the_registry_does`. |
| 2: every returned sequence shared the cached root's entropy list | Each call passes a fresh copy. Pinned by `test_returned_sequences_do_not_share_the_cached_root`. |
| 3: no test pinned spawn-key element types (r4's mutant B17 survived) | Both identity helpers compare element types. B17 now fails 13 tests. |
| Nit: two counts in this report | The `1647a4ba` mutant row no longer cites a count. The draw test is described as four non-integer draws and an `np.int64` one. |

| Mutation of the r4 fix (stream and exit tests) | Result |
|---|---|
| `streams.py` at `dee1e1b7` | Killed (3 tests) |
| Negative wrap removed | Killed |
| Entropy list shared, not copied | Killed |
| r4's B17: `isinstance` fast path | Killed (13) |
| Root never rebuilt | Killed |
| Seed not recomputed per call | Killed |
| Root after the spawn and lookup | Killed (7) |
| Spawn key holds the raw period | Killed (14) |
| Negative-count check removed | Killed (15) |
| Length bound removed | Killed (6) |
| `ssize_t` re-raise removed | Killed (10) |
| r3's A12: spawn count `n_periods` | Killed (54) |
| Period-zero child lookup skipped | Killed (10) |
| Root rebuilt on every call, no cache | Survives as intended: it changes cost only |

### Review r5

Review r5 (Opus 5.5 delta check at `6361b4c0`) approved, with three minor findings and a nit. It also confirmed the coordinator's four checks:
- the sealed and shared paths are unchanged from `4e20c6e4`;
- 12,320 three-way identities hold across the registry, `dee1e1b7` and `6361b4c0`;
- the merge tree still equals `git merge-tree 1647a4ba 4e20c6e4`;
- the counts changed only by the three new tests.

| Finding | Fix and test that pins it |
|---|---|
| 1: the cache compared seeds by value. A draw changed in place to an equal value of another type (`3.0`, `Decimal(3)`, `np.int64(3)`, `np.ma.masked`, or a 0-d array whose dtype is reassigned) was served from the cached `int` root, where the registry refuses it or types its entropy differently: 240 of 1,440 comparisons | Only an exact `int` seed's root is kept, and any other seed's root is built on every call. Both identity helpers compare entropy element types. Pinned by `test_root_ignores_an_equal_seed_of_another_type`, which `6361b4c0`'s code fails in all 10 of its cases. |
| 2: the entropy-copy test covered `seed_sequence` only, so r5's mutants C12 and C13 survived | `test_returned_generators_do_not_share_the_cached_root` pins every method, including the period-zero tagged cases. |
| 3: "a refused seed is never kept" and wraps below `-length` were unpinned (C2, C18 and C19 survived), and the wrap test's tagged-child case never reached the wrap | `test_refused_seed_is_refused_on_every_call` pins a non-integer draw and kills C2 without the `int` check. The wrap test now tries −1, −8, −9 and −20, and its tagged-child case is labelled as the child check's refusal. This row first said C2 itself was now equivalent. Review r6 showed that was wrong: a negative `int` seed is refused and still reaches the cache (see review r6). |
| Nit: two wordings | The user-defined paragraph adds "or served a different stream by each", and the r4 paragraph splits its 30 tests into 24 and 6. |

| Mutation of the r5 fix (stream and exit tests, 153) | Result |
|---|---|
| `streams.py` at `6361b4c0`; at `dee1e1b7` | Killed (10; 18) |
| `int` check dropped; `int` check returns the cached root | Killed (10; 9) |
| `int` check dropped and the refused seed cached | Killed (13, 3 of them by the refused-seed test) |
| Root never rebuilt; cache keyed on the draw object; seed not recomputed; old root returned | Killed (1; 1; 10; 1) |
| Entropy shared; shared for tailed streams; shared in the tagged child only; entropy as a tuple | Killed (6; 4; 1; 22) |
| Wrap dropped; bound check before the wrap; wrap without the lower bound; wrap at `<= 0`; wrap by `length - 1`; no wrap on the probe path | Killed (1; 1; 1; 44; 1; 1) |
| r4's B17; key holds the raw period; root after the lookup; period-zero tagged child shares the cached root | Killed (12 or 13; 13 or 14, as Hypothesis draws; 6 or 7; 1) |
| Negative-count check removed; length bound removed; `ssize_t` re-raise removed; r3's A12; period-zero lookup skipped | Killed (15 or 16; 7 or 8; 10; 54 or 55; 10 or 11) |
| No cache, or seeds compared with `is not` | Survive as intended: they change cost only |
| `not cached[0] == seed`; entropy rebuilt from the seed; default pool size (always 4); wrap by modulo | Survive: equivalent |
| A refused seed cached | Survived. This row first called it equivalent, which was wrong: a negative `int` seed reaches the cache (review r6). It is now killed |
| `isinstance(seed, int)` for the exact check | Survives: equivalent, since `5200 + True` is an `int` and no built-in or NumPy seed is an `int` subclass |
| A typed cache key without the `int` check | Survives: r5's alternative fix |

### Review r6

Review r6 (Opus 5.5 delta check at `3fda5862`) approved, with two minor findings and a nit, and found the code correct. It confirmed the coordinator's four checks and 22,176 four-way identities across the registry, `dee1e1b7`, `6361b4c0` and `3fda5862`. It found no difference in 472,392 comparisons of draws whose type changes in every order, against 35,910 at `6361b4c0`.

| Finding | Fix and test that pins it |
|---|---|
| 1: this report called mutant C2, a refused seed kept in the cache, equivalent "since a refused seed is never an `int`". That was wrong. A draw changed after construction can make the seed a negative `int`, which NumPy refuses and which reaches the cache. C2 then raises `AttributeError` on later calls where the registry raises `ValueError`, and no test caught it | `test_refused_int_seed_is_refused_on_every_call` changes a draw to −5201 or −2^70, as a 0-d array's element or through `object.__setattr__`, and compares two rounds of calls to every method. It kills C2 and r6's M9. The r5 rows above are corrected. |
| 2: the equal-seed fix was pinned only for a 0-d array changed in place, not for a field replaced through `object.__setattr__`. r6's mutant M13 (`type(seed) is not type(self.draw_index)`) passed every test | `test_root_ignores_an_equal_seed_set_on_the_frozen_field` (6 cases). `6361b4c0`'s code fails 5 of them; the sixth, `True` after 1, gives an equal exact `int` seed. It kills M13. |
| Nit: four prose lines not re-wrapped, and two kill counts that depend on Hypothesis given as single numbers | Those paragraphs and three older over-long ones are re-wrapped, and the r5 table gives "15 or 16" and "12 or 13". |

r6 also showed that a cache keyed by the seed's hash (its M16) passed every test, because seeds 2^61 − 1 apart share a hash. `test_root_follows_the_draw_seed_as_the_registry_does` now moves a draw by 2^61 − 1, which kills it. `streams.py` is unchanged from `3fda5862`, so every stream, probe and cost figure above still holds.

| Mutation (r6's harness; stream and exit tests, 163) | Result |
|---|---|
| `streams.py` at `6361b4c0`; at `dee1e1b7` | Killed (15; 27) |
| r6's four non-equivalent survivors: a refused seed cached (C2); only a negative `int` cached as refused (M9); the check against the draw's type (M13); a cache keyed by hash (M16) | Killed (4; 4; 5; 1) |
| `int` check dropped; check returns the cached root; check dropped and the refused seed cached | Killed (15; 13; 22) |
| NumPy integers also cached; non-`int` seeds also stored; `int(seed)` in the bypass; check only before the first cache; only floats bypass; check after the cache hit; only `bool` bypasses; entropy coerced to `int`; an `int` seed's root typed `np.int64` | Killed (6; 2; 24; 13; 11; 12; 15; 11 or 12; 48) |
| Root never rebuilt; keyed on the draw object; seed not recomputed; old root returned | Killed (5; 3; 18; 1) |
| Entropy shared; shared for tailed streams; shared in the tagged child only; entropy as a tuple | Killed (6; 4; 1; 22) |
| Wrap dropped; bound check before the wrap; wrap without the lower bound; wrap at `<= 0`; wrap by `length - 1`; no wrap on the probe path | Killed (1; 1; 1; 44; 1; 1) |
| r4's B17; key holds the raw period; root after the lookup; period-zero tagged child shares the cached root | Killed (12 or 13; 13 or 14; 6 or 7; 1) |
| Negative-count check removed; length bound removed; `ssize_t` re-raise removed; r3's A12; period-zero lookup skipped | Killed (15 or 16; 7 or 8; 10; 54 or 55; 10 or 11) |
| No cache; seeds compared with `is not`; a non-`int` seed clears the cache | Survive as intended: they change cost only |
| `not ==`; key compared by subtraction; default pool size; wrap by modulo; a negative `int` also bypasses; `isinstance` for the exact check; a typed key without the `int` check | Survive: equivalent, as r6 found with its probes |
| Entropy rebuilt from the seed | Survives: equivalent for streams and refusals, as r6 found; it emits a second overflow warning under `np.errstate(over="warn")` |

### Review r7

Review r7 (Opus 5.5 delta check at `3cd74630`) approved, with one minor finding and two nits, and found the code correct. It confirmed the coordinator's four checks and 22,176 four-way identities across the registry, `dee1e1b7`, `6361b4c0` and `3cd74630`. It reproduced every count in the r6 table except two that depend on Hypothesis, and tried 32 new mutants: 15 were killed, 13 survived as equivalents, and 4 survived without being equivalent.

| Finding | Fix and test that pins it |
|---|---|
| 1: no test used a valid exact-`int` draw past `int64`, or two exact-`int` seeds equal as floats, though those are the seeds the cache keeps. The production harness accepts any non-negative exact `int` draw, 2^63 included. The code was correct on all of these inputs, but four contrived mutants passed every test: the cached root built from `int(np.int64(seed))` for non-negative seeds (S8), and the cached seed compared as a float (R4), by absolute value (R2) or as a string (R5) | `test_cached_root_follows_exact_int_seeds_compared_exactly`, r7's verified candidate, changes an object draw to 0, 2^53, 2^53 + 1, 2^64, 2^64 + 1, 0 and −10400 and compares every method with the registry. It kills S8, R4 and R2. R5 differs from the registry only for a seed past CPython's 4,300-digit limit on converting an `int` to a string, which is a process-wide setting, so it stays unpinned. |
| Nit: two kill counts that depend on Hypothesis given as single numbers | The r6 table gives "11 or 12" for entropy coerced to `int`, and both tables give "6 or 7" for the root after the lookup. |
| Nit: the r6 nit row said four older over-long lines were re-wrapped | It now says three. The fourth, a one-line bullet in the review r5 section, follows that section's one line per paragraph. |

| Mutation (r7's harnesses; stream and exit tests, 164) | Result |
|---|---|
| `streams.py` at `6361b4c0`; at `dee1e1b7` | Killed (15; 28). The new test passes at `6361b4c0` and fails at `dee1e1b7` |
| r7's three non-equivalent survivors that the test targets: root from `int64` words for non-negative seeds (S8); key as a float (R4); key by absolute value (R2) | Killed (1; 1; 1) |
| Key as a string (R5) | Survives: it differs from the registry only past the 4,300-digit limit |
| r7's 15 killed mutants | Still killed. Seven gain the new test as a kill: `<` for `!=` (R1, 6), the key reduced mod 2^32 (R7, 3) or cast to `np.int64` (R8, 3), `setdefault` for the store (S4, 2), only small negative seeds cached as refused (S6, 3), the root from `int64` words for every seed (S7, 3), and the entropy as an array (E3, 57). The other eight keep r7's counts |
| r7's 13 equivalent survivors: the key by xor; the root stored only once, stored on the class, or popped on read; the exact check made on the draw's type, by `isinstance` without `bool`, only below 2^63, or by the type's name; the entropy sliced, deep-copied or rebuilt from the seed; the period-zero tagged entropy copied; the period-zero tagged call also building the root | Survive: equivalent for streams and refusals, as r7 found with its probes |
| r6's 50 mutants (r6's harness): 39 killed and 11 equivalent survivors | The same 39 are killed and the same 11 survive. Eight gain the new test as a kill: C2 and M9 (5 each), the root never rebuilt (C3, 6), the cache keyed on the draw object (C4, 4), the seed not recomputed (C5, 19), the old root returned (C6, 2), the check dropped with the refused seed cached (N3, 23) and an `int` seed's root typed `np.int64` (M12, 49). The Hypothesis-dependent counts stay within the ranges above |
| The new test run alone | Fails at `dee1e1b7` and under 18 of the 82 mutants, and passes at `6361b4c0` |

### Review r8

Review r8 (Opus 5.5 delta check at `42be3231`) approved, with one minor finding, and found the code correct. It confirmed the coordinator's four checks and 22,176 four-way identities across the registry, `dee1e1b7`, `6361b4c0` and `42be3231`. It closed r7's finding and both nits, and reproduced every count and kill count in the review r7 section and the two Hypothesis ranges. It tried 18 new mutants: 11 were killed, 2 survived as equivalents, and 5 survived without being equivalent.

| Finding | Fix and test that pins it |
|---|---|
| 1: the new test never moved between two seeds that agree in their low 64 bits, and never went past 2^64 + 5201. The code was correct on all of these inputs, but five contrived mutants passed every test: the cached seed compared by its sign and low 64 bits (K6) or modulo 2^72 (K1), stored as a float (S9) or, when large, reduced modulo 2^64 (S14), and the root built from the seed modulo 2^128 for non-negative seeds (S13) | r8's verified fix adds a draw of 2^1100 before the second 0. Seeds 2^1100 + 5200 and 5200 agree in their low 1,100 bits, and 2^1100 is past float range. It kills all five and loses no kill. It pins a key or root that goes wrong on any single seed up to 2^1100 + 5200. A key that compares two large seeds loosely, or drops a large seed's sign, could still pass; review r9 found such keys (see below). |

| Mutation (r6's, r7's and r8's harnesses; stream and exit tests, 164) | Result |
|---|---|
| r8's five non-equivalent survivors: K6; K1; S9; S14; S13 | Killed (1 each) |
| r8's 11 killed mutants: the key without its low bit (K2), by bit length (K3), not compared past 2^63 (K4), by `math.isclose` (K5), only by bit length past 2^64 (K7) or by its low 32 bits and bits from 64 up (K8); a memo keyed by hash (S11); the root from the seed modulo 2^64 for non-negative seeds (S12); the previous seed stored with the new root (S15); the cached root reused when the seed moves by 1 past 2^53 (S16); large seeds reusing a large cached root (X9) | Killed (1; 2; 1; 1; 1; 1; 1; 1; 2; 1; 1) |
| r8's equivalent survivors: an unbounded memo per seed (S10); seeds past 2^64 bypass the cache (X8) | Survive: they change memory or cost only, as r8 found with its probes |
| r7's 32 mutants and r6's 50 | Every verdict above holds. The key masked to 64 bits (R3) gains the new test as a kill (3). R5, r7's 13 equivalents and r6's 11 still survive, the `6361b4c0` and `dee1e1b7` files still fail 15 and 28 tests, and the Hypothesis-dependent counts stay within their ranges |

### Review r9

Review r9 (Opus 5.5 delta check at `5f276453`; its review names its model) approved, with one minor finding and four nits, and found the code correct. It confirmed the coordinator's four checks and 22,176 four-way identities across the registry, `dee1e1b7`, `6361b4c0` and `5f276453`, closed r8's finding, and reproduced every author mutant output. It tried 12 new mutants: 4 were killed, 6 survived without being equivalent, and 2 differed from the registry only past 2^1101, beyond the committed draws.

| Finding | Fix and test that pins it |
|---|---|
| 1: lossy cache keys that go wrong for seeds below 2^1100 still passed every test. Six contrived mutants survived: the cached seed compared modulo 3 (K9) or modulo 2^89 − 1 (K10), by its low 64 bits when both seeds pass 2^64 (K11), by bit length and low 64 bits (K12), by bit length when a seed passes 2^1024 (K13), and without its sign when the seed passes 2^64 (G1). No finite list of draws can rule out every lossy key | Both of r9's verified options. The draws 2^64 and 2^64 + 1 swap places, so the walk moves from seed 2^64 + 5200 to 2^1100 + 5200: they agree in their low 64 bits and differ by a multiple of 3. And `test_cached_root_follows_generated_exact_int_walks`, r9's candidate unchanged, is a Hypothesis property test of the invariant itself: any walk of an exact `int` draw, by fresh values, one-bit flips, one-bit steps and negations, gets the registry's streams. Together they kill five of the six, K9 and K11 by both tests and K12, K13 and G1 by the property test alone, with no kill lost across 114 mutants. K10 survives (below). |
| Nit: the r8 finding said "agree in their low bits", which the step from 0 to 2^53 already did | It says low 64 bits. |
| Nit: S12 and S13 were described without "for non-negative seeds"; as worded, they fail five tests | Both rows say it. |
| Nit: "raises that size from 2^64 to 2^1100" claimed more than the draw pins | The r8 row says what the draw pins and what it leaves. |
| Nit: the timing range was the author's unrecorded observation, and one of r9's runs fell outside it | The required-command paragraph gives the range over the author's and reviews' runs and says it varies with host load. §3's opening paragraph, which said "under 10 s", gives the same range. |

Rerunning §3's commands for this fix, the author found that its scope commands still named `7e635bba`, the base before the master merge `daa1f58d`. Against it the sealed and shared paths show master's own changes to `track_b/holdout_registry.py` and the two tier files. The fix named the merge in §1 and pointed §3's commands at master `4e20c6e4`, which reviews r3 to r9 used for the coordinator's sealed-path check; against it they were empty. The tier-slot merge below moves them to master `d8302233`.

| Mutation (r6's, r7's, r8's and r9's harnesses; stream and exit tests, 165) | Result |
|---|---|
| r9's K9 and K11 | Killed (2 each): the reordered draws and the property test |
| r9's K12, K13 and G1 | Killed (1 each), by the property test alone |
| r9's K10, the key modulo 2^89 − 1 | Survives. A one-bit flip or step moves a seed by a power of two, never by a multiple of an odd modulus, and a fresh value almost never matches the cached seed modulo 2^89 − 1. Only the exact comparison in `streams.py` rules this key out |
| r9's K14, the key modulo 2^1101 | Survives the full run. A walk catches it only by flipping or stepping a bit from 1,101 up; the property test alone killed it in 7 of 10 seeded runs |
| r9's S18, the root from the seed modulo 2^1101 for non-negative seeds | Killed (1), by the property test alone, whose draws reach 2^1200 |
| r9's four killed mutants: the key modulo 2^1100 (K16) or by popcount and bit length (K18); the root from the seed modulo 2^1100 for non-negative seeds (S17); a seed past 2^1024 keeping the previous root (S22) | Still killed (1; 2; 2; 2). K18, S17 and S22 gain the property test. In this run K16 fails only the old test; the property test alone killed it in 7 of 10 seeded runs |
| S12 and S13 for every seed (r9's S12u and S13u) | Killed (6 each): the five r9 found and the property test |
| r8's 18 mutants | Every verdict above holds. Ten killed mutants gain the property test in every seeded run: K1, K3 to K7, S9, S12, S13 and X9. K2, K8, S14, S15 and S16 gain it on some draws: in this run K2, K8, S14 and S15 did, and in review r10's 40 seeded runs they did 29, 22, 14, 25 and 20 times. The memo keyed by hash (S11) keeps its one kill, and S10 and X8 survive |
| r7's 32 mutants and the two revisions | Every verdict above holds. Twelve killed mutants gain the property test: R1, R2, R3, R4, R7, R8, S4, S5, S6, S7, S8 and E3. R5 and r7's 13 equivalents survive. `6361b4c0` still fails 15 tests and passes the property test; `dee1e1b7` fails 29, the property test among them |
| r6's 50 mutants | The same 39 are killed and the same 11 survive. Eight gain the property test: C2, C3, C4, C5, C6, M9, M12 and N3. Eight counts have varied with Hypothesis's draws, and the r6 table gives each as a range. Four are in the row of five: the negative-count check removed (A1), the length bound removed (A2), r3's A12 (A4) and the period-zero lookup skipped (A5). In this run A5 failed `test_generated_malformed_addresses_match_registry` for the first time, 11 against 10, so the r5 and r6 tables give "10 or 11". Review r10's run gave A2 8 and A4 55, so they also give "7 or 8" and "54 or 55" |
| The property test alone, with a fresh Hypothesis database, seeds 1 to 10 | Passes at the head in 10 of 10 runs, in 0.5 to 0.8 s. Kills K9, K11, K12, K13, K18, G1, S17, S18 and S22 in 10 of 10, K14 and K16 in 7 of 10, and K10 in none |

### Tier-slot merge

`fa862935` merges master `d8302233` into the branch on top of review r9's fix `78c6c2d1`, without conflicts. Its tree equals `git merge-tree --write-tree 78c6c2d1 d8302233`. Git auto-merged `scripts/first_estimates_birth_evidence.py` and `tests/estimates/test_birth_evidence_artifact.py`; against master, each adds only OP1's nine module paths, to `POST_REVIEW_SOURCE_EXCLUSIONS` and to its pin. The merge brings in master's 7 OP0.1 record tests under `tests/open_population/`, so the OP1 command gives 341 passed and the seven-path regression command 556 passed, 2 skipped and 1 strict xfail.

The next commit recounts the tier inventories (§3). It also points §3's scope commands at `d8302233`, and makes the sealed-path check `git diff --quiet`, the form the coordinator's check uses, so it prints nothing even if a sealed file changed. `streams.py` and every other OP1 source are unchanged from `78c6c2d1`.

### Review r10

Review r10 (Opus 5.5 delta check of `78c6c2d1` and the tier-slot head `88b5df28`; its review names its model) approved at `88b5df28`, with one minor finding and four nits, all in this report. It found the merge clean, with OP1's diff against master limited to OP1's 20 files, the two exclusion pins and the recount, and reproduced every count its brief asked for. It closed r9's finding as r9 asked: K9 and K11 fall to both new tests, K12, K13 and G1 fall to the property test in 40 of 40 seeded runs, and K10 survives. It tried 11 new mutants of `streams.py`. Five were killed and six survived, none equivalent. The six fall in r9's classes: two odd-factor moduli (7·2^64 and 2^64 + 1, like K10); two size keys (modulo 2^1150, which the property test killed in 9 of r10's 20 seeded runs, and bit length past 2^1201, which it killed in none of them); and two modulo 2^1203 that the strategy almost never reaches. One differs from the registry only for seeds of 2^1203 or more, which the strategy never draws. The other differs only for two seeds a multiple of 2^1203 apart; within the strategy's range that means exactly 2^1203, which takes one exact fresh value. The exact comparison `cached[0] != seed` (`streams.py:108`) rules out every lossy key. Its weakened strategies show that the negations, and the one-bit flips and steps past bit 64, carry the property test. Its variants of the deterministic test's draws (`test_cached_root_follows_exact_int_seeds_compared_exactly`) show that the swap matters: r9's order loses K9 and K11.

| Finding | Fix |
|---|---|
| 1 (minor): the r9 table's r8-harness row gave one run's property-test gains as fixed. Which r8 mutants the property test kills depends on Hypothesis's draws: r10's run gained 12 where the author's gained 14 | The row names the ten mutants that gain it in each of r10's 40 seeded runs, and the five that gain it on some draws, with their counts and the author's run. |
| Nit: two cells of the r5 and r6 tables, the length bound removed (A2) and r3's A12 (A4), were single values; r10's run gave 8 and 55 | Both tables give "7 or 8" and "54 or 55". The r9 table's r6 row says eight counts have varied and names the four in that row. |
| Nit: "`git diff --quiet` exits 0 and prints nothing, even if a sealed file differed" could be read as exiting 0 when a file differs | §3 says the command prints nothing either way, so its exit status is the check. |
| Nit: §3 said the tier-slot merge names `d8302233`, and its list of "the only test files that differ" left out the two tier files | The recount commit names it, and §3 says test modules. |
| Nit: §3's opening paragraph gave 8 to 15 s as a property of the host; r10's run took 20.06 s at a one-minute load of 98 | Both §3 paragraphs give 8 to 20 s over the author's and reviews r8 to r10's runs, varying with host load. |

r10 also noted that OP1's exit and harness tests import `baselines/asfr.py` through the `baselines` package. §5 now says so.

## 5. Remaining work and restricted-files statement

Scheduled entrants can emigrate in their entry year by default: the seam
appends them before the exit adapter (`engine/loop.py:271–297`). OP0.1 and
OP3's timing bridge own that convention (design §5.4, OP4). A supplied hazard
can return 0 for rows where `entry_year == context.year` to disable entry-year
emigration; production schedules still need OP3's timing bridge.

OP4 must supply exit-aware relational updates before a non-null hazard can
be composed with another marital adapter (`open_population/exits.py:64–72`).
Full-size resource validation remains due before OP10a. Host variability
prevented a reliable marginal-runtime estimate; §2 retains raw fits and a
labelled engineering extrapolation. No other implementation work is deferred.

Read `RESTRICTED-FILES.md` in full before source work. Opened nothing it
restricts, no other session's transcript or scratchpad and no other Subfleet
job folder. The expressly authorized coordinator RNG-check folder and OP1
review/scratch folder were the only external evidence folders used. No
session or agent displayed or searched the three named NCHS source files
or opened an OP0.1 review folder. One of the three, `baselines/asfr.py`, is
imported through the `baselines` package by OP1's exit and harness tests
(`test_exits.py:11`, `test_harness.py:20–21`), as by other test modules on
master, so runs of those tests load it without displaying it (review r10).
All tests, probes, mutation checks and measurements use invented inputs;
no microdata or external statistical table was read and no real-data
statistic was computed. Every delegated agent reports the same boundary.

## 6. Injection follow-up: direct streams for the adapters' draws

The coordinator approved this follow-up as option 2 on 24 October 2026 and
dispatched it, at revision 3 of its brief, on 26 October. Base: master
`0f69bbb2`; branch `openpop-op1-rng-inject-20261026`. `4431486d` adds the
injection and `tests/open_population/test_stream_injection.py`; `be6843f7`
extends `tests/open_population/test_streams.py`; later commits extend
`op1_run_size.py` and add this section. On 26 October the coordinator ruled
on the build's four open questions. The branch then merged master
`9cced8ff`, a docs-only ledger update, and applied the rulings: the
observer's refusal stays, with a clearer OP1 refusal under the default; the
2100 identity grid is the full product; and the scan skips the depletion-cut
modules by path. Review inject-r1 asked for revisions at `8634858c`, and
review inject-r2 for more at `33e383b4`. Review inject-r3 approved
`5a4fc14c` with one minor finding and two nits, since fixed. Their
subsections, below, give the findings and the fixes. In the coordinator's
tier-count slot the branch then merged master `172f690f` and recounted the
tier inventories (condition 5). Review inject-r4 approved `305b171b` with
two minor findings and two nits, which this section answers by stating what
the scan leaves out. In the next slot the branch merged master `a747bafa`
and recounted again.

**Host checks after scanfix-r3.** On 14 December the main session reran the
host groups at `57e36517`, the commit that holds review scanfix-r3's fixes.
The `57e36517` group at the end of this section gives the results, and each
place below that the rerun covers points to it. Every other host timing, RSS
figure and real-tree result in §6 describes its named earlier revision.

### Mechanism

`ProjectionEngine.project()` takes no registry. The loop builds one,
`streams = ProjectionRNGRegistry(draw_index, n_periods)`
(`engine/loop.py:216–217`), puts it on each period's `PeriodContext`
(`:287–294`) and passes each slot a module generator positionally
(`:297–350`). So the substitution lives in OP1's wrapper,
`_AdapterStreams` (`open_population/harness.py:180–264`):

- At the first period it keeps the loop's registry and builds one
  `DirectRNGStreams(registry.draw_index, registry.n_periods)` (`:215–221`).
  Every later period must carry the same registry object, or the run is
  refused with `ID_OR_STREAM_COLLISION` (`:222–225`). A context without a
  registry is refused the same way (`:211–214`).
- Every slot of a period receives one
  `dataclasses.replace(context, rng_registry=<direct>)`, built once per
  period (`:228–234`), just as the loop gives its eight slots one context.
  Metadata, the person ordinals and every other field are the loop's own
  objects.
- All eight slots are bound (`:393–406`): the mortality wrapper, and through
  it `_ExitAdapter` and the mortality adapter; aging; the marital core; the
  birth-entry adapter, and through it fertility; disability; earnings;
  claiming; and `close_period`, and through it household composition.
- The positional generator each slot receives is the loop's, unchanged. So
  are the loop's 600 module generators per 75-year run.
- `rng_streams="registry"` passes the loop's context through unchanged,
  which is OP1's behavior before this follow-up.
- Under `"direct"`, each slot's wrapper re-raises one error as an OP1
  refusal: a plain `ValueError` whose only argument is the sealed
  observer's refusal text, `"existing RNG registry required"`
  (`mortality_observer.py:382`). It becomes `IdOrStreamCollision` naming
  `rng_streams="registry"`, chained from the original (see the observer
  below). Every other error passes through as the object raised.
- Emigration draws from `DirectRNGStreams` in both modes. `_ExitAdapter`
  builds its own from the context's draw and horizon
  (`open_population/exits.py:149–152`, unchanged), and
  `test_exact_emigration_stream` still checks it against the sealed registry
  itself.

`_project`, `run_production` and `run_gate` take
`rng_streams: Literal["registry", "direct"] = "direct"`
(`open_population/harness.py:286`, `:439`; `open_population/gates.py:60`).
Any other value is refused before the initializer or any adapter runs
(`harness.py:191–194`, `:294`). `OpenPopulationResult` records
`rng_streams` and `rng_stream_class`, the qualified name of the class that
served the slots (`:129–130`, `:200–206`, `:429–430`). No module was added,
so `POST_REVIEW_SOURCE_EXCLUSIONS` and its pin are unchanged.

### Invariants

1. **OP1's projection is identical whichever stream class serves the
   adapters' person and tagged draws**: every slice, every declared flow and
   the accounting history.
2. At every valid stream address the direct stream equals the registry's
   (seed identity, `bit_generator.state` and draws), and at every bad
   address both refuse with the same exception type and message (§2 states
   the user-defined-type limit).
3. Within a run there is one direct instance and one context per period;
   the generator each slot receives equals the loop's module generator for
   its period and module.
4. The two classes share the registry's public surface. Every sealed reader
   of a context's streams that the census finds and that runs on invented
   inputs gives exactly the same output from either class, and the one
   sealed type check refuses the direct class rather than diverging. The
   static scan, a heuristic with stated limits, finds no other check that
   tells the classes apart in the code it reads.

### The coordinator's conditions and their evidence

**1. No sealed code changes.** Against master `a747bafa`, the master it
last merged, the branch changes only `open_population/harness.py` and
`gates.py`, OP1's two stream test modules, three files in this folder (this
report, `op1_run_size.py` and `op1_run_size_injection.json`) and the two
tier files the recount sets, `tests/tier_counts.json` and
`tests/README-tiers.md` (§3's commands, with `a747bafa` as the base). No
engine or baselines attribute is patched, and
`DirectRNGStreams` is not a registry subclass:
- `test_a_direct_run_patches_no_sealed_module_attribute` compares every
  attribute of `engine/rng.py`, `engine/loop.py`, `ProjectionRNGRegistry`
  and `PeriodContext`, by identity, before and after a direct run;
- `test_direct_streams_are_not_a_registry_subclass`;
- `test_each_period_gives_every_slot_one_context_and_the_loop_generators`,
  in both modes, checks the state of the generator each of the eight slots
  receives against the loop's module generator, and that one context, one
  stream instance, one metadata mapping and one ordinal map serve the run.
  It also records the loop's own context where the harness receives it and
  compares every other `PeriodContext` field of each slot's context with
  it: equal values, the requested draw index, and the loop's own metadata
  and ordinal objects. Only `rng_registry` differs, and only in direct mode.
  A replacement context with a changed draw index, or with copied metadata
  or ordinals, fails it.

`op1_run_size.py` patches registry methods, as it did at OP1's merge, but
only inside its measurement worker, to time them. The harness patches
nothing.

**2. Interface parity, and no type check on the registry.**
`test_direct_streams_share_the_registry_public_surface` derives the
registry's surface by introspection: its dataclass fields (name, annotation,
default, `init`, `kw_only`); every public member by kind and full signature
(`draw_seed` as a read-only property; `seed_sequence`, `generator`,
`child_generator`, `tagged_generator`, `tagged_child_generator` and
`person_generator` as methods); the constructor signature; and the dataclass
parameters. The direct class must match each. The expected names are also
pinned, so a member added to the registry fails the test until the direct
class matches it.

**What this condition claims.** The guarantee is behavioural, and three
sets of runs carry it:
- at every stream address, through the public interface, the direct stream
  equals the registry's (condition 3);
- each sealed reader of a context's streams that runs on invented inputs
  gives exactly the same output from either class (condition 4, by reader);
- OP1's projection is identical under either class (condition 4).

The scan below is a heuristic. It searches the sealed code it reads for
anything that could tell the classes apart other than by behaviour: a type
check, a class or module name read as text, introspection. It finds one
check, which refuses the direct class loudly. A clean scan is not a proof;
its limits fall into five classes, listed at the end of its description.
Code the scan cannot see matters only where it changes what a projection
computes, and the runs listed above check that on the paths they take.

`test_sealed_code_holds_only_the_known_registry_type_check` runs an AST scan
of `src/populace_dynamics/` outside `open_population/`: 302 modules at
`a747bafa`, once the five excluded modules below are dropped.

At `57e36517` the walk still reads 302 modules, the exclusion pins pass,
the scan gives exactly the pinned hit, and the scans at `30b0df81` and
`57e36517` agree on the real tree (the `57e36517` group below).

- **What it reads.** The project's data-access record keeps two modules out
  of automated reads: `estimates/adjusted_poverty.py` and
  `uniform_cut_track_u/rows.py`. The scan also skips the depletion-cut
  modules, every path matching `src/populace_dynamics/bridge/depletion_cut*.py`,
  so that what it reads does not depend on who runs it. At `a747bafa` the
  pattern matches three: `bridge/depletion_cut.py`,
  `bridge/depletion_cut_population.py` and
  `bridge/depletion_cut_population_child.py`. The walk decides from each
  path alone and drops all five before anything opens, reads, parses,
  hashes or stats them.
  - `test_closed_module_exclusions_are_pinned_exactly` pins the two closed
    paths, the pattern and the three paths it matches, and checks five
    neighbouring paths the rule must not drop.
  - `test_the_tree_excludes_exactly_the_pinned_modules` lists the tree by
    directory listing alone and checks that the excluded set is exactly
    those five, so a new match fails it and comes back for a decision.
  - `test_scan_walk_skips_excluded_modules_without_opening_them` records
    every read on an invented tree with decoys at all five paths and at one
    more name the pattern matches.

  Every other module is read, `baselines/asfr.py` included.
- **Closing the gap at run time.** In a fresh interpreter,
  `test_projection_runs_import_no_excluded_module` runs a 2100 production
  projection and two 2027 gate runs, one in each mode, with person-stream,
  tagged-stream and emigration draws. It then checks that neither closed
  module and no module whose name contains `depletion_cut` is in
  `sys.modules`. Code a projection never imports can't check its
  registry's type.
- **Both classes.** The scan tracks `DirectRNGStreams` as well as the
  registry, since a check against either tells them apart. OP1's package
  is not scanned, so sealed code that names the direct class or its module
  counts like code that names the registry.
- **Two layers.** Specific checks name the kind of each type check they
  find, and each read of a place the catch-all trusts. Under them, a
  catch-all reports every other use of either class; of an instance built
  from one; of a module object through which one can be reached; and of
  either class's or module's name as text, in any case, once literal
  expressions are folded. It trusts only these places:
  - imports;
  - string statements, docstrings among them;
  - literal `__all__` listings at module level;
  - annotations whose decorators, base class and metaclass the scan trusts;
  - the callee of a construction, such as
    `ProjectionRNGRegistry(draw_index, n_periods)`;
  - plain attribute reads on a module;
  - the plain uses of an instance: binding it to a name or a parameter
    default, returning it, passing it to a call that does not compare,
    look up, show or introspect it, reading a public attribute, testing
    its truth and comparing it with `None` by identity.

  A decorator is trusted only by the path it resolves to, such as
  `functools.lru_cache` or `dataclasses.dataclass`; a local function
  named `property` is not. Trust leaves class-name mentions in annotations
  to the hint checks; it does not mean the decorator leaves annotations
  unread. In Python 3.14, `dataclasses.dataclass` evaluates field
  annotations, and the specific checks read expression literals their code
  calls hold. There are two exceptions. A property's
  `setter`, `getter` or `deleter` is trusted only where its receiver is a
  property defined above it in the same class body: a function whose
  outermost decorator is `property` or another such accessor, not bound
  again since. The scan reads the class body's statements in order and
  runs none of them, so a property under `if False` still counts, and a
  walrus in a later function's default does not end it. Review inject-r4
  found no check these two gaps hide outside limit classes 2 and 4. And
  any `register`, as an attribute or as a name bound from one, is taken
  for a dispatcher's by its spelling alone: the hint it dispatches on has
  its own check, and its other hints are trusted.
  The scan trusts a class only with trusted decorators, no keywords and
  no base but `object`. When the catch-all reads a function or class hint
  and the 64-part cap leaves parts unread, it reports `class-reference`
  at the hint and keeps the hits from the parts it read. This intended
  over-approximation can flag a hint that names no tracked class.
  The scan reports a specific check at the outermost node that makes it
  and skips the nodes below it. When the specific checks miss a spelling,
  a catch-all hit still fails the pin if the spelling uses a tracked class,
  instance, module or name outside the trusted places.
- **What the specific checks catch.**
  - `isinstance` and `issubclass`, also through aliases such as
    `check = isinstance` or `from builtins import issubclass as check`.
  - `type(x)` or `x.__class__` compared with either class, by any
    comparison operator, alone or in a chain; and any other comparison
    against a class or class info.
  - Comparisons with either class's name as text: `__name__` or
    `__qualname__` against a string, a string held in a name or a
    container, or `ProjectionRNGRegistry.__name__`. Comparisons with
    either module's name count the same way.
  - `match` class and value patterns.
  - `__instancecheck__` and `__subclasscheck__`.
  - `singledispatch` registration by argument or by hint. The hint is the
    one `register` dispatches on, the first in Python's order (positional
    parameters, `*args`, keyword-only parameters, `**kwargs`, then the
    return). The hint checks parse quoted hints and `typing.ForwardRef("…")`
    while their part list holds fewer than 64 expressions. If parts remain
    unwalked at that cap, the scan treats the hint as naming a tracked
    class, so the dispatch check cannot lose a mention. This deliberately
    over-approximates a hint whose remaining parts name no tracked class.
    `register` is followed through aliases such as `reg = f.register`.
  - Private names found on only one class, whether read as an attribute,
    probed with `hasattr` or `getattr`, or held as a string.
  - Reads of the trusted places, below.
- **Reads of the trusted places.** Python can read each trusted place at
  run time, so each read is a specific check of its own:
  - `export-read`: any read of `__all__` other than a listing's own
    `append` or `extend`, as a name, an attribute, a string, or
    `from m import __all__`.
  - `docstring-read`: in a module whose docstrings name either class,
    either module or a probe name, a read of `__doc__`, `__code__`,
    `co_consts`, `__dict__` or `__globals__`, or a call to `getdoc`,
    `getmembers`, `globals`, `locals`, `vars` or `dir`.
  - `annotation-read`: in a module whose trusted annotations name either
    class, a read of `__annotations__`, `__annotate__`,
    `__dataclass_fields__`, `__signature__` or `__dict__`, or a call such
    as `typing.get_type_hints`, `inspect.get_annotations`,
    `inspect.signature` or `dataclasses.fields`. A hint whose parts remain
    unwalked at the 64-part cap counts as naming a tracked class here too.
  - `namespace-read`: `globals()`, `locals()`, `vars()` or `dir()` with
    no argument, in a module that binds either class, class info, a name
    string or an instance.
  - `source-read`: `inspect.getsource` and its kin, and any call into
    `linecache`, `dis`, `marshal` or `tokenize`.
  - `dynamic-code`: `eval`, `exec` or `typing.ForwardRef` on text the
    folder cannot read, in a module that binds anything tracked. The scan
    follows literal code in `eval`, `exec`, `compile` and `ForwardRef` down
    to five levels. Inside hints it applies typing's star rewrite to hint
    strings and to bare and qualified `ForwardRef` arguments. It reads a
    starred literal passed to `eval`, `exec` or `compile` once as a raw
    suite. Both the code walk and the hint checks keep that policy when
    they visit the argument, and still visit its constituent expressions.
    When that suite consists of a single starred expression, the hint
    checks look for class names on its existing tree. A string in that
    suite alone does not become a typing expression. A starred suite
    nested inside another reports a class in its own code, and not also as
    a read of the hint.
    A call whose literal code would be a sixth level is
    reported as `dynamic-code` whatever the module binds. A code call in
    an annotation follows the same rules when its literal does not parse
    as an expression, as in `v: exec("def f(x): ...")`, and the levels
    count the same way. In an annotation, a string that parses as an
    expression is one more level of code, because `typing.get_type_hints`
    evaluates a string hint, and a string in a subscript such as
    `List["X"]`, as the expression it spells. The scan never parses such
    a string as a suite. The hint checks read its expression, and a code
    call's expression literal also goes to the specific checks, without
    the catch-all. Thus `ForwardRef("ProjectionRNGRegistry")` and
    `eval('ProjectionRNGRegistry')` stay trusted, while an `isinstance`
    check inside such a literal reports even when a trusted decorator
    evaluates the hint. Successful spellings within one hint share their
    parsed trees. An expression root and its bindings use only values its
    successful hint walk already folded, through a read-only memo, so the
    extra checks spend neither folding budget. A root first met beyond the
    depth bound keeps the hint's `dynamic-code` mark. A later code call
    reuses a spelling already walked within that bound, even if the call
    sits deeper. A failed walk drops
    only its own partial roots. The scan also looks inside the expression
    for code calls and further strings. It reads every such string in the hint,
    wherever it sits, because the folder
    cannot always tell which one a hint picks at run time, as in
    `"exec(S)" if flag else "int"`. So a string Python keeps as data there,
    such as a `Literal` value, `Annotated` metadata or a list item, gives
    the hit its code would give. The scan also reads the pieces the folder
    builds a string from. The folder takes `str` to mean the builtin, and a
    module can bind that name to `eval`, so `(str("exec(S)"), "int")[1]`
    can run a piece the folder's value leaves out. Reading every piece
    gives a false hit where `str` keeps its meaning, as on a slice of a
    literal, and the scan accepts that hit. For typing's strings a leading
    `*` gives the `(*x,)[0]` form. The star test ignores leading whitespace,
    but the wrapper keeps the original text, including a trailing comment
    and newline. The expression parser strips non-star text.
    The walk follows each distinct expression text once per hint.
    `typing` guards a text only along one recursive path and evaluates it
    again in a sibling position, so this guard rests on another argument:
    the walk's first visit found what the text holds, or marked the hint.
    The walk does not follow a string at a sixth level unless it has
    followed that text before. A hit at a sixth level therefore depends on
    the order: the walk reads a tuple's last item first, so a copy of the
    text there hides the sixth level, having already read what it holds.
    The scan never asks whether Python evaluates the annotation, so a local
    variable's hint, which Python never runs, gives the same hit. Where a
    sixth level, or a code call on text the folder cannot read, sits in a
    literal inside an annotation, the scan walks no node that holds it, so
    the annotation itself reports `dynamic-code`, whatever the module binds.
  - `member-introspection`: a dunder read on, or an introspection call
    such as `inspect.getmodule` or `getattr` on, a member of a module
    through which a class can be reached.
- **How it follows the classes.** Directly; through an import alias; as a
  module attribute (`rng.ProjectionRNGRegistry`, the dotted path, or an
  aliased module); and through relative imports, local assignment chains,
  class and instance attributes, default arguments, loop variables, named
  expressions, `type(ProjectionRNGRegistry(...))` and `getattr` on the
  module. It also follows a class inside class info: tuples, lists, sets,
  unions written with `|` or `typing.Union`, tuples joined with `+`,
  mappings, subscripts of any of these, and anything rebuilt or read from
  them, such as `tuple(KINDS)` or `KINDS.get(key)`. It follows instances
  the same way, from a construction to a name, and through `type(...)`
  and `.__class__` back to the class. Modules are followed through
  `importlib.import_module` and `__import__` with literal names and
  through `sys.modules` read with a literal key. Re-exports of classes
  and instances are followed across modules to a fixed point; re-exported
  modules come from import statements alone, fixed before that loop, so
  no path changes between passes. Bindings only accumulate, so the fixed
  point ends even on a binding cycle such as `a = b.c; b = a`. The scan
  over-approximates on purpose: a binding anywhere in a module counts
  everywhere in it, and an attribute counts wherever a name spelled like
  it is bound.
- **Text as the parser sees it.** Every module is parsed, with no text
  filter first. The build's filter parsed a module only if its text held a
  tracked name, and an escaped literal such as `"\x50rojectionRNGRegistry"`
  passed it, though the parser decodes it to the class's name. The scan
  reads strings after the parser has joined adjacent literals and decoded
  escapes, reads bytes as Latin-1, and matches names whatever their case.
  It sees identifiers after the parser's NFKC normalization, so a
  fullwidth first letter still names the class.
- **The folder.** Before it reads text, the scan folds literal
  expressions: `+`, `*` and `%`; f-strings with their conversions and
  format specs; indexing and slicing; `str.format`, `join`, `replace` and
  the other pure `str` and `bytes` methods it lists, such as `lower`,
  `strip`, `split`, `encode` and `decode`; and `str`, `bytes`, `repr`,
  `ascii`, `format`, `chr`, `tuple`, `list`, `sorted` and `reversed`. It
  does not follow names. Each value it computes holds no text over 64 KiB,
  no integer larger than 4096 in magnitude and no tuple over 256 items,
  and it formats no template over 4096 characters or with a four-digit
  width or precision. It runs `str.format` one field at a time, so a
  template that reads one argument in many fields stops at the limit.
  These limits apply to what the folder builds, not to what the source
  holds. A source literal is kept as written, at any length, since the
  parser already holds it, and one operation on a long literal can build
  text as long as that literal before the folder refuses the result.
  Across a module, the values the folder keeps weigh at most 1 MiB in
  characters and items, the weight of 16 texts at the limit; past that the
  scan stops with an error naming the module, so it never skips one. The
  walk through a module's hints spends from a second budget of the same
  size, because most of what it reads Python never runs. All of a module's
  hints share that budget, those inside what a hint runs included, since a
  fresh budget for each nested hint would multiply the work at every level.
  A hint the walk cannot finish reports `dynamic-code` in place of all the
  walk found. Once the budget runs out, each subsequent hint that holds an
  expression reports too. The scan visits hints breadth first within each
  tree. It first follows suites from ordinary code calls outside hints,
  so those suites can exhaust the budget before the enclosing tree's first
  hint. The module's other checks still report. The scan accepts these
  conservative hits even on hints that run no code.
  Every suite the walk finds joins the module's code, even if Python keeps
  it as data. The values the checks fold from that suite count against the
  module's budget. Past that budget the scan stops with the same error it
  gives for the suite in a statement.
  - `test_folder_refuses_results_past_its_limits` checks
    19 expressions past those limits: the folder gives
    no value, and holds under 1 MiB while refusing.
  - `test_folder_limits_hold_at_their_edges` checks nine pairs: each
    limit's edge, which folds to Python's value, and one step past it,
    which gives none.
  - `test_folder_keeps_a_source_literal_of_any_length` folds a
    70,000-character literal to itself, and the scan finds the check in
    code passed to `exec` in such a literal.
  - `test_folder_budget_bounds_what_one_expression_keeps` folds review
    inject-r3's tuple of 512 texts of 60 KiB, which kept about 33.8 MB
    before the item limit refused it. It now stops at the budget, with a
    peak under 2 MiB. In
    `test_scan_stops_at_the_folder_budget_naming_only_the_path`, a module
    of twelve built 64 KiB texts scans clean, one of twenty stops with the
    error, and one of twenty 64 KiB literals scans clean.
  - `test_scan_reports_a_hint_past_the_walk_budget` puts a short hint, whose
    100 texts each spell a 4,000-character text, in all four annotation
    places beside an ordinary check. Pruned and unpruned, the hint reports
    `dynamic-code` and the check reports `isinstance`.
    `test_scan_reports_a_hint_past_the_walk_budget_whatever_the_module_binds`
    gives the same hint in a module that binds nothing tracked, and in a
    statement's suite.
    `test_scan_keeps_a_hint_within_the_walk_budget_off_the_module_budget`
    gives a longer hint, of 70 texts, that fits both budgets. Its explicit
    annotation read now reports because the hint checks reach their part cap.
    `test_scan_shares_the_walk_budget_across_a_module` gives two hints that
    each fit and together spend it: the second reports, and so does a
    working check in a third.
    `test_scan_bounds_hints_inside_what_a_hint_runs` gives hints that each
    run a suite of 2, 4, 8 or 20 more such hints, and expects `dynamic-code`
    in under 4,000 parses.
    `test_a_hint_past_the_walk_budget_marks_only_itself` checks that the
    failed walk leaves one mark, on the hint, and none on the tree it
    dropped.
    `test_a_failure_inside_what_a_hint_runs_goes_to_the_outermost_hint` gives
    a hint that runs a suite whose own hint holds a text too deep for the
    parser, before a working check: the outermost hint alone reports, and the
    check reports through that hit.
    `test_scan_stops_at_the_budget_on_a_suite_a_hint_runs` gives one
    suite past the budget in a statement and in a hint, and expects the error
    both ways.
    `test_scan_charges_a_suite_kept_as_hint_data_to_the_module_budget`
    expects that error for a suite held as a `Literal` value too.
    `test_scan_gives_each_module_its_own_walk_budget` gives two modules whose
    hints each fit the budget, though their combined work would spend it.
    `test_a_failed_hint_keeps_code_found_before_it` keeps a check found in
    module code or an earlier hint when a later walk fails.
    `test_scan_spends_the_hint_budget_breadth_first_within_each_tree`
    checks that a class field and a return hint can each precede an
    earlier parameter hint, and that a suite inside `exec` can spend the
    budget before a module hint on line 1.
  - `test_folder_runs_each_listed_method_and_builtin` calls each of the
    26 methods and 10 builtins the folder runs (`format` both ways) and
    compares the result with Python's.
    `test_every_listed_method_and_builtin_has_a_call` fails if one is
    listed without a call.
  - `test_folder_agrees_with_python_on_literal_expressions` checks 300
    Hypothesis expressions against Python itself, by value and type. The
    grammar includes the methods that take another expression, such as
    `partition` and `removeprefix`, and those that take a width. Where
    Python fails or passes a limit, the folder must give no value. The one
    exception it allows is the four-digit width rule; with that rule off,
    the folder must agree.
- **Deep expressions.** The walks that follow class info, instances and
  module paths keep their own stacks, as the folder and the catch-all do.
  `module_path` unwinds attributes and literal `sys.modules[...]` reads in
  one loop.
  `test_scan_reads_long_chains_without_exhausting_recursion` gives nine
  working checks inside or beside long chains. Seven run 3000 links: a sum
  of literals, a union, slices, conditionals, attributes, calls and
  negations. Two run 1500 `sys.modules` reads of two nodes each, so they
  reach the same depth. One sits beside its check, and the other ends in
  the module its check takes the class from. At `5a4fc14c`, the sum, the
  union, the slices and the attributes raised `RecursionError` at 1000
  links, and at `6413d842` a `sys.modules` chain did too.
  `test_module_path_agrees_with_a_recursive_walk_on_short_chains` compares
  `module_path` with a recursive reference on all 26,180 chains of up to
  three links, invented re-exports included.
  `test_module_path_agrees_with_a_recursive_walk` does the same on 200
  Hypothesis chains of four to eight links, and
  `test_scan_reads_sys_modules_through_a_re_exported_sys` reaches a module
  through a re-exported `sys`, by name and by attribute. The walk through
  an annotation's strings recurses once per level, so it never goes past a
  sixth level. Without that bound, a 1002-level chain of string hints, each
  spelling the next, ended in a `RecursionError` that the folder absorbed,
  and the scan gave no hit. A hint that spells itself takes one reading, so
  it stays within the walk's budget. On this host Python's parser raises
  `MemoryError` on a deep text, such as 10,000 unary operators, and
  `RecursionError` on a very long chain, such as 100,000 additions. A text
  that only the walk reads reports `dynamic-code`, as past the budget, in
  `test_scan_reports_a_hint_text_too_deep_for_the_parser`. A code call and
  the hint checks parse what they read, as they did at the base, so there
  the error stops the scan, in
  `test_scan_stops_at_a_text_too_deep_for_the_parser`. Python cannot compile
  those texts either.
- **Cost.** Right after parsing, each literal container of constants is
  replaced by `None` unless a string in it holds either class's or
  module's name in any case, a probe name, or a name a read of a trusted
  place spells, or the folder could read it, or it sits in an annotation.
  No check can report or bind anything from such a container. The
  generated data modules of
  18.5, 11.1 and 1.6 MB are almost all such containers: pruning leaves
  178, 78 and 7 of their 706,994, 251,826 and 85,417 syntax-tree nodes, and
  934,121 of the 2,007,909 in all 302 modules at `a747bafa`. At `9cced8ff`
  they were 934,099 of 2,007,887; master's Track B changes are the only
  source changes between the two.
  `test_pruning_leaves_every_invented_scan_unchanged` and
  `test_pruning_leaves_scans_unchanged_for_any_literal` (200 Hypothesis
  literals, each placed in sixteen positions, folded ones among them)
  check that pruning changes no result. On the host, at a one-minute load near
  100, the real-tree test took 15.0 s and the census test
  4.8 s. A process that parses the tree peaks near
  1.2 GB, mostly while parsing the largest data module.

  At `57e36517` pruning keeps the same 178, 78 and 7 nodes of the three
  data modules, and 934,121 of 2,007,909 in all 302 modules. On 14
  December, at a five-minute load near 128, the real-tree test took
  99.28 s and the census 13.62 s, and a process that parses the tree
  peaked near 1.5 GB. By process CPU time, a real-tree scan took 23.31 to
  23.95 s at `57e36517` and 22.67 to 24.00 s at `30b0df81`, over three
  alternating runs each, so this follow-up adds no measurable scan cost.

- **Its own tests.**
  - `test_scan_catches_every_spelling_of_a_registry_type_check` covers
    125 invented spellings. Each gives exactly the hits its
    markers ask for: one of its kind on its check line, plus one on each
    line that binds a class or holds its name. All twelve of review
    inject-r1's misses and all nineteen of review inject-r2's are among
    them, and so are four that a mutant sweep found unpinned: class info
    read by `KINDS.get(...)` and rebuilt by `tuple(KINDS)`, and an
    instance bound through a conditional and through `and`.
  - `test_every_spelling_tells_the_two_classes_apart` runs
    123 of them and checks that each answers differently for the
    two classes. The other two cannot run: a relative import, and an alias
    chain written in reverse order.
  - `test_every_kind_has_a_spelling` checks that each of the 24 kinds, 19
    specific and 5 catch-all, has at least one spelling.
  - `test_scan_follows_re_exports_across_modules` is unchanged: aliases one
    and two modules away, a star import, a module alias, and a same-named
    local class that is not caught.
  - `test_scan_ignores_unrelated_checks_and_ordinary_registry_use` has
    20 negatives. They include `__all__` listings, docstrings,
    annotations, a keyword-only hint on a dispatch registration, a module
    function that shares a probe's name, another use of the registry's
    module, pruned literal tables, trusted decorators and a class whose
    only base is `object`, the plain uses of an instance, and expressions
    the folder refuses.
  - `test_reads_count_only_where_something_is_tracked` gives two modules
    that track nothing; their reads of namespaces, docstrings, annotations
    and signatures give no hit.
  - `test_scan_trusts_an_accessor_only_of_a_property_above_it` gives
    seven cases. A property's own `setter`, `deleter` and `getter`
    give no hit; an accessor of a receiver bound nowhere, of a plain
    method, of a property bound again, of a property under another
    decorator, outside a class, or of a local `property` leaves the
    function's hint to the catch-all.
  - `test_scan_parses_five_levels_of_literal_code_and_flags_deeper` nests
    a working `isinstance` check in one to seven literal `exec` calls. It
    is reported as `isinstance` down to five levels and as `dynamic-code`
    at six and seven.
  - `test_scan_reads_statement_suites_an_annotation_runs` hides a working
    check in class, argument, return and coroutine return annotations, in
    one, five, six and seven literal `exec` calls, and reads the annotation
    to run it. Pruned and unpruned, the scan reports `isinstance` down to
    five levels and `dynamic-code` at six and seven.
    `test_scan_counts_levels_through_every_mix_of_code_calls` does the same,
    pruned and unpruned, for all 127 mixes of `exec` and `eval` in up to six
    outer calls, at each of the four places.
  - `test_scan_reads_code_an_annotation_hides` gives thirteen more working
    checks: a folded literal, compiled code, an expression literal around
    the suite, a padded one, three string hints, a keyword-only and a
    starred argument,
    a coroutine, an annotation inside literal code, and a trusted
    function's hint at the first and sixth levels.
    `test_pruning_keeps_each_hint_whole` puts a working check's literal
    under a lambda's default in each of the four annotation places.
  - `test_scan_reads_each_string_in_a_hint_as_code` gives 34 cases, each
    read the way it runs, pruned and unpruned:
    - Working checks in a string in `List`, in `dict` and in a
      `Callable`'s arguments, in a string that a conditional, an `and` or a
      tuple index picks at run time, in a string that starts with `*`, in
      one with `*` only in a comment, and in a keyword argument.
    - A working check whose text differs from a `Literal` value only in
      case, so the guard must keep the two apart.
    - Six working checks in a piece of a folded string: `str` or `repr`
      bound to `eval`, `str` or another name bound to `exec`, and `str`
      bound in literal code or through `globals()`.
    - The level boundary. Four strings around an `exec` give `isinstance`
      and five give `dynamic-code`, as do a string hint around four and
      five `exec` calls. Five strings around a name give nothing, and six
      give `dynamic-code`.
    - The order at a sixth level. Six strings around a name give
      `dynamic-code` before a copy of the name's text and nothing after
      one, a copy with spaces around it included.
    - String-hint chains that each spell the next level, 6, 50 and 1002
      levels deep, all reported as `dynamic-code`.
    - Five strings Python keeps as data, pinned as intended false hits: a
      `Literal` value, `Annotated` metadata, a list item and the pieces of
      a folded and of a spelled literal.
    - One intended miss: a hint that names a variable bound to code
      text (limit class 1).

    `test_scan_reads_a_piece_when_builtins_itself_is_rebound` binds
    `builtins.str` to `eval`, which no list of a module's own bindings would
    see, and expects the piece's check.
    `test_scan_follows_a_hint_text_once` gives a hint that spells itself,
    with and without 600 characters of padding, and expects only the
    module's own check. `test_scan_reads_a_text_again_in_another_hint`
    expects a hit on each of two hints that hold one text, and
    `test_scan_reports_a_sixth_level_of_hint_text_whatever_the_module_binds`
    reports six strings around a name in a module that binds nothing.
  - `test_scan_trusts_code_in_a_hint_that_reaches_no_class` gives eight
    hints in a module that binds nothing tracked, and
    `test_scan_leaves_expression_literals_in_hints_to_the_hint_checks`
    keeps `ForwardRef` and `eval` hints that name the registry trusted.
  - `test_scan_reads_review_r3_hint_code` pins Sources A and B, starred
    `exec` suites that a dataclass decorator runs, and Source F, an
    expression literal whose check that decorator runs. Its cases also pin
    the `exec` expression controls, Source E's trailing comment and newline,
    N1's leading space and N2's tracked name in a star hint. Every source
    runs a working check, and both prune modes report it.
    `test_scan_keeps_a_mention_past_the_hint_parts_cap` pins Source D and
    its plain-text control: 63 padding texts no longer hide a nested name.
    `test_scan_overapproximates_a_hint_past_the_parts_cap` pins the intended
    false hits when the unwalked parts name no tracked class, through both
    an annotation read and dispatch registration.
    `test_scan_keeps_non_typing_star_literals_as_suites` pins their catch-all
    checks, and `test_scan_bounds_expression_literals_in_hints` pins the
    fifth and sixth levels in code, quoted hints and enclosing literal code.
    `test_scan_trusts_code_call_expression_names_in_hints` keeps bare class
    names trusted, including a starred `ForwardRef` expression.
    `test_a_failed_hint_drops_its_expression_roots` drops a failed hint's
    partial work; `test_a_failed_hint_keeps_an_earlier_expression_root`
    retains the earlier hint's check. The 50- and 1002-level countdowns and
    self-spelling hints now also report annotation reads at the part cap.
    `test_expression_roots_reuse_values_the_hint_walk_already_keeps` pins a
    six-item expression that would otherwise cross the module budget when
    the name check returns early, in code, a quoted hint and a binding.
    The adjacent expression-root tests pin separate hint locations,
    checker-default binding, first-spelling depth and read-only value reuse.
    `test_expression_calls_keep_a_spelling_walked_within_the_depth_bound`
    keeps a later `eval('int')` trusted after the walk has read `int`, and
    requires `dynamic-code` when that spelling was not read earlier.
    `test_a_cached_spelling_still_parses_each_code_calls_raw_literal` keeps
    an `exec` suite's catch-all check when a `ForwardRef` shares its star
    text, in both tuple orders.
  - `test_scan_parses_each_literal_once_in_a_star_suite` counts one parse
    each of the raw suite and its nested literal, with a small assignment
    and with one or eight large assignments. All three scans finish cleanly.
    `test_scan_keeps_raw_star_arguments_out_of_hint_parts` checks `exec`,
    `eval` and `compile`. A class alias contributes both a suite reference
    and an annotation read. A string holding just the alias gives neither.
    `test_scan_keeps_statement_suites_out_of_annotation_facts` checks that
    other statements keep their references without adding annotation reads.
    `test_scan_keeps_typing_stars_in_pieces_of_a_code_argument` checks that
    both walks still visit the pieces. A bare class in a qualified
    `typing.ForwardRef` stays trusted in
    `test_scan_rewrites_a_qualified_forward_ref_star`.
  - `test_scan_keeps_a_decorated_function_hint_at_the_parts_cap` and
    `test_scan_keeps_a_subclass_field_at_the_parts_cap` pin the reference
    at the hint, including a function whose whole hint is a string.
    `test_scan_counts_the_hint_itself_toward_the_parts_cap` gives 62 and 63
    plain strings. Only 63 trigger the conservative annotation read or
    class reference. `test_scan_preserves_other_references_in_a_truncated_hint`
    keeps a separate name hit on its own line.
  - `test_scan_reads_a_suite_in_a_hint_as_it_reads_one_in_a_statement`
    wraps each spelling and negative in a hint and in an `exec` statement.
    The hint gives every check the statement gives, with two exceptions.
    The catch-all reads the statement's string, so its name hits do not
    carry over. And a hint that names a tracked class turns a namespace
    read, or `vars` of a module, into an `annotation-read` on the same
    line. The test checks each lost hit's replacement on its line.
- **Its messages.** A hit carries only a module path, line number and node
  kind. `test_scan_messages_never_show_source_text` plants a distinctive
  literal in an invented snippet and checks that it is absent from the
  hits, their `repr` and the assertion message, and from the refusal raised
  for unparsable source, whose original exception is suppressed.
  `test_every_hit_names_only_a_path_a_line_and_a_kind` checks that every
  spelling's hits print as exactly `path:line: kind`. The budget error's
  text is checked exactly: the module's path and a fixed phrase.
- **Limits.** The scan is a heuristic. It reads source as written,
  before it runs. Five classes of checks can escape it.
  1. **Values made at run time.** Text built from anything but literals
     (a parameter, a call's result, input, `chr` of a computed code
     point), a module or class reached through a computed `getattr` name
     or `sys.modules` key, and part of a name, such as
     `type(x).__name__.startswith("Projection")` or a regular expression.
     So are objects that reach a check through parameters, return values,
     attributes of objects built elsewhere, run-time containers, closures
     or frames: `type(a) is type(b)`, `isinstance(x, type(y))` with `y`
     passed in, and the dataclass-generated `==` between a registry and a
     direct instance built elsewhere. So is a hint whose value is text the
     folder cannot read, such as a name bound to a string, a call's result
     or a literal expression past the folder's limits, which
     `typing.get_type_hints` evaluates as a forward reference. So is a
     callee the scan knows only by its name. After `run = exec`, `run(code)`
     is no code call to the scan, and after `str = lambda _: code`,
     `exec(str('pass'))` reads as `exec('pass')`. Each runs a working check
     and gives no hit, in a statement or in a hint, and
     `test_scan_reads_a_callee_by_its_name` pins all four misses.
  2. **Introspection of run-time values.** The annotations, docstring,
     source or members of an object that arrives at run time, such as a
     function passed in. Among the readers of run-time annotations in
     `src/`, outside the excluded modules and `baselines/asfr.py`,
     `typing.get_type_hints` appears only in `track_b/_provenance.py`,
     whose schemas read the hints of the Track B classes and calls it
     decorates. The one registry hint in Track B, on
     `track_b/replay.py`'s private `_rng_signature`, carries no decorator.
  3. **Files read as data**, a module's own source among them, as with
     `open(__file__)` or `importlib.resources`.
  4. **Code it does not read**: the excluded modules, OP1's own package,
     scripts, tests and third-party code.
  5. **Literal code the scan reads differently from Python.** The scan
     gathers annotation facts from the outer module, so it can miss a
     read elsewhere of a hint defined inside a literal suite. Outside a
     hint it parses a hand-built `ForwardRef` as statements and can miss
     text that starts with whitespace. In a code-call expression inside a
     hint, the class-info check can miss a class passed through a starred
     literal argument. For executable bytes the scan uses Latin-1, while
     Python's source decoder recognises a UTF-8 signature and decodes
     non-ASCII identifiers.
     `test_scan_misses_literal_code_that_python_reads_differently`
     pins all four cases. Each check distinguishes the classes at run time
     and gives no hit in either prune mode.

  So a clean scan is evidence, not proof. Behaviour is checked
  separately, at run time: on the paths the reader runs and §4's identity
  take, no sealed code gives different output for the two classes.
  Over-approximation can also give false hits. Any hit, false or not,
  fails the pin and comes back for a decision.

**The scan finds one check in sealed code.**
`src/populace_dynamics/mortality_observer.py:381` is a `type-compare`: the
opt-in mortality observer refuses any context whose registry is not exactly
a `ProjectionRNGRegistry` (present since `e4e512e1`, before `3d69b1fc`,
where the coordinator's search for `isinstance` found none). It raises
`ValueError` before drawing, so it fails loudly rather than diverging.
- `test_pinned_sealed_check_refuses_direct_streams_loudly` shows it accepts
  the registry, giving `apply_mortality`'s survivors, and refuses the direct
  class.
- `test_pinned_sealed_check_refuses_a_direct_op1_run_loudly` composes it
  into OP1. The registry mode completes, with the observer called in both
  years. Under the direct default, `run_gate` and `run_production` both
  refuse in the first projected year, before the observer draws, with
  `IdOrStreamCollision`: "a composed step requires the projection's own
  ProjectionRNGRegistry (observe_mortality does, mortality_observer.py:381);
  pass rng_streams="registry"". The sealed `ValueError` is its cause.
- `test_only_the_sealed_refusal_under_direct_streams_is_re_raised` checks
  that only that error is re-raised. Four errors pass through unchanged
  under the default: another `ValueError`, the refusal text with a second
  argument, a `ValueError` subclass with the same text and a `TypeError`.
  So does the refusal itself under the registry.

The coordinator's ruling of 26 October keeps this disposition. An OP1 run
that composes `observe_mortality` must pass `rng_streams="registry"`, and
the harness does not switch modes for it. The docstrings of `run_production`
and `run_gate` say so. No entry point on this branch composes the observer.
Searching `src/`, the excluded modules aside, no module imports or calls
`observe_mortality` outside its own module; OP1's harness and gates name it
only in docstrings and in the refusal. The harness can't tell at setup that a
slot wraps the observer, since a slot is any callable. It therefore
re-raises the sealed refusal at the observer's first call, which comes
before any draw.

Condition 2, as the coordinator amended it, requires the scan's set of
registry type checks in scanned sealed code to equal an exact pinned set.
Today that set is one entry: `mortality_observer.py`, line 381,
`type-compare`. The scan test compares the sorted hits with the sorted pin,
so a new hit, a moved line or a removed hit fails it, and any such change to
sealed code comes back for a decision.

**3. Stream identity.**
- `test_every_method_matches_registry_at_every_period` covers every period
  from 0 to the horizon, all eight modules and all six methods, at
  horizons 0, 1, 7 and 75 and draws 0, 1 and 9.
- Both generator comparisons in `test_streams.py` now also check
  `bit_generator.state`. `_assert_generators_equal`, which the exhaustive
  grid and its Hypothesis test use, checks it before and after four draws.
  `_generator_identity`, which the refusal-grid comparisons use, records it
  before two draws.
- `test_bad_addresses_on_injection_horizons_match_registry` crosses periods
  just outside each horizon, an unknown module and negative children and
  tags with valid values, on the same horizons and draws, and compares
  exception type and message.
- `test_generated_addresses_on_injection_horizons_match_registry` adds 60
  Hypothesis examples, valid or not.

**4. End-to-end identity.**
`test_projection_hash_is_identical_for_both_stream_classes` runs each
configuration in both modes and compares:
- the SHA-256 over every slice, computed as `op1_run_size.py` does;
- every slice, frame by frame;
- the declared flows and the accounting history.

The grid is sizes 1, 3 and 6 by draws 0, 3 and 17, in full, at both 2027
(gate runs) and 2100 (production runs at the registered horizon): 18
configurations. The build had zipped the 2100 runs to three; the
coordinator's ruling asked for the full product. The nine 2100 pairs took
0.76 to 0.97 s each on the host.

At `57e36517` all 18 configurations passed again on 14 December. With the
host at a one-minute load near 108, the nine 2100 pairs took 5.09 to 8.19 s
each.

Each run draws:
- a mortality person stream for everyone;
- an ASFR tagged child for women of childbearing age;
- an emigration tagged child for each survivor;
- scheduled entrants in two distinct years for the 2027 runs (2026 and
  2027) and in three for the 2100 runs (2026, 2063 and 2100);
- through an invented probe in the earnings slot, every method the context
  exposes, from `context.rng_registry` and `context.person_generator`, kept
  as a column.

The test also checks that the adapters received `DirectRNGStreams` in
direct mode and `ProjectionRNGRegistry` in registry mode.
`test_projection_identity_holds_on_generated_runs` adds 10 Hypothesis
examples: rosters of 0 to 8, death, birth and emigration rates of 0 to 1,
and horizons of one to four years.

`op1_run_size.py` compares three modes:
- `registry`: everything on the registry;
- `direct_emigration`: OP1's behavior before this follow-up;
- `direct`: the default.

Each record names the stream classes the adapters and the exit adapter were
observed to receive, the SHA-256 of `open_population/streams.py`, `harness.py`
and `exits.py`, and the process CPU time. The script stops if a mode runs
another class, or if the three modes' projection hashes differ for any
size. In the build's sandbox, one 10-person worker per mode completed, with
identical projection hashes across the three.

The main session then ran the script on the host at `441b9f77`, from
07:50 to 07:52 UTC on 26 October, with one-minute loads of 76 to 92 at the
projection starts:

```sh
.venv/bin/python docs/design/open_population_evidence/op1_run_size.py --sizes 25 100 400 --output docs/design/open_population_evidence/op1_run_size_injection.json
```

`op1_run_size_injection.json` holds that run, and `op1_run_size.json`
keeps §2's two-mode run of `0d0c073c`. All nine workers reconciled 75
periods with zero count and weight residuals and zero revaluations. Each
record's source hashes match the files at `441b9f77`. For each size the
three modes give the same projection hash, and it is §2's hash for that
size.

| Initial people | Mortality person-years | Projection seconds, `registry` | `direct_emigration` | `direct` | Peak RSS (MB), `direct` |
|---:|---:|---:|---:|---:|---:|
| 25 | 4,299 | 4.87 | 3.40 | 1.40 | 194.4 |
| 100 | 11,936 | 8.03 | 5.00 | 1.77 | 194.9 |
| 400 | 43,793 | 26.50 | 17.60 | 3.13 | 203.0 |

- Process CPU time over each projection is 94 to 99% of its wall time.
- At 400 people the direct default takes 12% of the `registry` mode's time
  and 18% of the time OP1 took before this follow-up (`direct_emigration`).
- Peak RSS over the nine workers ranges from 192.3 to 203.0 MB. At each size
  the direct mode is within 1.4 MB of the `registry` mode.
- The microbenchmark's median cost per address (one tagged-child generator
  and one draw) is 6.7 µs at horizon 7 and 7.4 µs at horizon 75 on the
  direct class, against 52.3 and 216.7 µs on the registry.

These are single runs on a loaded host, so the ratios are indicative, not
bounds. The full-size measurement is still due before OP10a.

At `57e36517` on 14 December the same command, with its output kept
outside the repository, gave the same hashes and reconciliation. Loads
there ran from 41 to 323, so only its process CPU times compare: at 400
people the direct default took 12% of the `registry` mode's time and 20%
of `direct_emigration`'s (the `57e36517` group below).

**4, by reader.** `test_every_stream_reader_is_run_or_named` takes a census
of sealed code: each function, class or module that uses `rng_registry`,
`person_generator` or `composition_rngs_from_registry` as an attribute, a
name, a keyword or a string. At `a747bafa` it finds 23 places and pins each
with the run that checks it or the reason none does:
- ten run with both classes, below;
- six build their own `ProjectionRNGRegistry` and read only that one:
  `ProjectionEngine.project`, `resume_p2_projection`,
  `simulate_candidate9_internal_reference`,
  `run_candidate9_recertification`, `project_earnings_on_realized_support`
  and Track B's `replay_earnings_on_realized_support`;
- three closures in `assemble_period_modules` need certified fitted inputs.
  Their stream reads are `generator`, `child_generator`, `n_periods` and
  `composition_rngs_from_registry`; `test_streams.py` checks those methods
  at every address, and the helper runs below;
- `observe_mortality` holds the pinned check and refuses the direct class;
- three are not reads: the field's declaration on `PeriodContext`, the
  helper's name in `engine/__init__.py`'s `__all__`, and
  `graph/runtime.py`'s `_GraphPeriodContext`, which binds itself as its
  registry.

A new place, a moved one or a removed one fails the census. Like the scan,
the census is a heuristic: a function handed the registry under another
name is found only through the call that hands it over.

At `57e36517` the census still finds exactly its 23 pinned places, and each
reader's run passes (the `57e36517` group below).

`test_each_stream_reader_gives_the_same_output_from_either_class` runs the
ten readers, and `composition_rngs_from_registry` at period 0 and at the
context's period, with each class from the same draw index, period and
generator seed. Twelve Hypothesis examples per reader vary the invented
roster (0 to 12 people, with women of childbearing age, people past fifty,
DI entitlement and conversions), the draw index, the period (1 to 3) and
the seed. Outputs are compared exactly: frames by exact value and dtype,
arrays element by element with their dtype, and the fertility capture's
JSON as text.
- The earnings step runs three invented models: a plain generator, one
  with frame updates and one with an earnings domain.
- The SES mortality step takes an invented model in place of a fitted one;
  the step's own stream code is what runs.
- The fertility capture runs through `capture_fertility`, every period from
  the first, as a projection runs it.
- `di_aware_claiming` runs with entitled and converted rows.

`test_each_stream_reader_draws_from_the_streams` checks that draw indices 0
and 1 give different output for every reader, so no run passes the streams
by.

**5. Seal bookkeeping.** No module was added, so the exclusion tuple and its
pin are unchanged. `tests/track_u2/test_u2_isolation.py` was not run, and CI
gives its result. `tests/tier_counts.json` and `tests/README-tiers.md`
change only by the recount in the coordinator's tier-count slot, below.

**Tier.** Every new test is in `tests/open_population/test_streams.py` or
`test_stream_injection.py`, and `_classify_test_module` classifies both
modules as `unit`. The stream differential, the reader runs and the hash
identity therefore run on every CI push.

In the slot, `619282e7` merges master `172f690f` (a Track B holdout
registry change and master's own recount) into the fixes for review
inject-r3, `56fa57ca`, without conflicts; its tree is the one
`git merge-tree --write-tree 56fa57ca 172f690f` writes. Master's
`tests/open_population` and `tests/conftest.py` are the same at `9cced8ff`
and `172f690f`. `ec888be7` then sets the counts. Against master,
`tests/open_population` collects 457 more node ids (432 in
`test_stream_injection.py`, 25 in `test_streams.py`) and loses none, and
all 695 collect as `unit`. The branch changes no other test module and no
`conftest.py`, so no other directory's collection changes. `unit`
therefore moves from 18,789 to 19,246 and the total from 25,359 to 25,816;
the other four tiers keep master's counts. CI's
`tests/test_tier_policy.py::test__given_collected_suite__then_tiers_match_policy_manifest`,
which failed at `5a4fc14c` because the counts lagged, compares the whole
collected suite with these files at each push.

In the next slot, `174ff3f8` merges master `a747bafa` (Track B's `b0_2`
files, a further holdout-registry change and master's own recount). Only the
two tier files conflict, and the merge takes master's copies of them.
Against `305b171b` it changes exactly master's 31 files, none of them under
`tests/open_population` or in this folder. `ed2c0e90` then recounts. Master
leaves `tests/open_population` and `tests/conftest.py` as they stood at
`172f690f`, so the branch adds the same 457 node ids, all `unit`, and still
changes no other test module. `unit` moves from 19,047 to 19,504 and the
total from 25,617 to 26,074; the other four tiers keep master's counts.

### Review inject-r1

Review inject-r1, a hard-tier Subfleet review on a Codex lane, read the
branch at `8634858c` and returned REVISE, with one major and three minor
findings. It confirmed the harness, the re-raise, the coordinator's
sealed-path and file checks, the evidence audit and the six mutants below.

1. **Major: static type checks escaped the scan.** Twelve invented checks,
   each true for the registry and false for the direct class, gave no hit:
   class info bound to a name (a tuple and a union), aliases of
   `isinstance` and `issubclass`, the class's name in a tuple,
   `ProjectionRNGRegistry.__name__`, an escaped name literal (which also
   passed the text filter), a class attribute, a subscript of a literal, a
   named expression, dictionary dispatch and a quoted dispatch hint.
   **Fix:** the two-layer scan under condition 2, with the text filter
   removed. All twelve are among the invented spellings, and the scan still
   finds exactly the one pinned check in sealed code.
2. **Minor: the binding test did not show that only `rng_registry`
   changes.** A replacement context with `draw_index + 1` survived it.
   **Fix:** the test now compares every other field with the loop's own
   context (condition 1). That mutant fails it, and so do copies of the
   metadata or the ordinals.
3. **Minor: the RSS gap at 25 people is 1,359,872 bytes,** so "within
   1.3 MB" understated it. **Fix:** "within 1.4 MB".
4. **Minor: evidence wording.** **Fix:** condition 1 names base `9cced8ff`
   and the three files in this folder. The stream-identity text describes
   the two generator helpers separately, the entrant years are given per
   horizon, and this section's source line references match the current
   files.

### Review inject-r2

Review inject-r2, a hard-tier Subfleet review on a Codex lane, read the
branch at `33e383b4` and returned REVISE, with one major finding, one minor
finding and a nit. It found r1's twelve misses caught and r1's other three
findings fixed. In its sandbox, the required command plus the two Track B
holdout-registry modules gave 756 passed, 2 skipped and 1 strict xfail,
with the real-tree scan giving exactly the pinned hit, and it reproduced
and killed each of the author's thirteen mutants.

1. **Major: static type checks still escaped the scan.** Of 38 more
   invented checks, each true for one class and false for the other,
   thirteen gave no hit outside the stated limits:
   - six that reuse `__all__`: appended or extended and then searched,
     held as a mapping, counted, holding the check itself, and unpacked
     into `operator.eq`;
   - two that read a docstring back, through `__doc__` and through
     `__code__.co_consts`;
   - three `singledispatch` registrations: through a `register` alias, a
     hint in nested quotes and `typing.ForwardRef`;
   - the module's name compared through `operator.eq` and the module's
     `__name__`;
   - `isinstance` against the direct class.

   Six more misses it set down to the stated limits: an annotation
   evaluated as a check, and five names built from literals by `format`,
   `%` and `join`.

   **Fix:** the scan tracks both classes and checks each read of a place
   the catch-all trusts, and the catch-all also reports instances, module
   objects and folded literal text (condition 2). All nineteen misses are
   among the invented spellings, and all 38 of the review's checks now give
   hits. The scan still finds exactly the one pinned check in sealed code.
2. **Minor: no regression held a full name as bytes,** so a mutant that
   stopped decoding bytes survived. **Fix:** spellings hold a class's
   name, the registry module's name and a probe name as bytes, one of them
   inside a nested tuple, and the pruning property samples those bytes.
3. **Nit:** the slot-binding range is `:393–406`. **Fix:** cited.

### Review inject-r3

Review inject-r3, a hard-tier Subfleet review on a Codex lane, read the
branch at `5a4fc14c` and returned APPROVE. It found no blocking or major
finding under the behavioural claim, and r2's three findings fixed: all 38
of r2's checks give hits, and the real-tree scan gives exactly the pinned
hit. Its one minor finding and two nits concern how the scan's limits were
stated:

1. **Minor: the folder's 64 KiB limit was stated without its scope.** It
   bounds each value the folder computes. A source literal of any length
   is kept as written, and nothing bounded what many values add up to: a
   tuple of 512 texts of 60 KiB each kept about 33.8 MB before the item
   limit refused it. **Fix:** the folder's description states the scope.
   A module's folded values now share a 1 MiB budget, past which the scan
   stops with an error naming the module. Edge, literal and budget tests
   pin each limit (condition 2, the folder).
2. **Nit: two kinds of decorator were trusted by spelling.** Any
   `setter`, `getter` or `deleter` was trusted whatever its receiver, and
   any `register` still is. **Fix:** an accessor is trusted only on a
   property defined above it in the same class body, with seven tests,
   and the `register` rule is stated.
3. **Nit: nested literal code was parsed five levels deep, unstated.** At
   six levels a working check gave no hit. **Fix:** a call whose code
   would be a sixth level is reported as `dynamic-code`, and a test pins
   the boundary from one to seven levels.

It also noted that no test failed when `partition` was dropped from the
folder's list, and that a literal `+` chain of 500 terms raised
`RecursionError` in the scan, as at `33e383b4`. **Fix:** a test calls each
of the folder's 26 methods and 10 builtins, the Hypothesis grammar takes
the methods with an argument or a width, and the walks that recursed keep
their own stacks.

### Review inject-r4

Review inject-r4, a hard-tier Subfleet review on a Codex lane, read the
branch at `305b171b` and returned APPROVE. It found no blocking or major
finding under the behavioural claim, and r3's findings fixed. It confirmed
the merge of `172f690f` and the recount, and it reran the seven-path
command: 1,022 passed, 2 skipped and 1 strict xfail. Its two minor findings
and two nits all concern how this section described the scan, so this
section changes and the code does not: `tests/open_population` and
`open_population/` stay byte-identical to what it approved.

1. **Minor: literal statement suites in annotations escape both expansion
   paths.** `_embedded` skips annotation nodes, and the hint checks parse
   expressions only. So `v: exec('def f(x): ...')` runs a working check
   when something reads the annotation, and the scan gives no hit. The
   scan at `5a4fc14c` misses it too, and limit class 4 covers it, but the
   literal-code claims did not say so. **Fix:** the `dynamic-code` bullet
   and limit class 4 now state it.
2. **Minor: `module_path` still recurses through `sys.modules` subscripts.**
   Beside a working check, a chain of them passes at 500 links and raises
   `RecursionError` at 1000. The arm predates the r3 fixes, and the error
   fails loudly, but "keep their own stacks" claimed too much. **Fix:**
   "Deep expressions" now states the exception.
3. **Nit: accessor trust reads syntax.** A walrus in a later function's
   default rebinds the name without ending the property, and a property
   under `if False` still counts. **Fix:** the decorator paragraph now
   states both. The accessor test's seven bodies also include one outside a
   class, so this section now says seven cases.
4. **Nit: the surviving mutant's explanation claimed too much.** Python can
   import a package named `None.R`, so an invented exporter there tells the
   mutant apart. **Fix:** the mutant paragraph now limits the claim to this
   repository's modules.

### Follow-up to review inject-r4

Review inject-r4's two minor findings first reached this report as wording,
and the section above records that wording as #591 landed it. This follow-up
branches from master `6413d842` and fixes both in the code, so the
`dynamic-code` bullet, limit class 4 and "Deep expressions" no longer state
either exception. The review's two nits stay stated limits.

1. **Literal statement suites in annotations.** `_embedded` now passes each
   hint to `_hint_code`. A code call whose literal parses as an expression
   stays with the hint checks. Any other literal takes `_expanded`, the path
   a code call outside an annotation takes, with the same memo, depth and
   `unexpanded` set. `_hint_code` also follows an expression literal one
   level deeper, to find a suite inside it. `hits()` already walked
   annotation calls, so a trusted function's sixth-level call reports
   `dynamic-code` with no change to `walked_hints`. The scan walks no
   spelled copy, so the real hint stands for it in `unexpanded`, and `_kind`
   now tests that set first, because a string hint is a constant.

   The fix needed two adjacent changes. `_prune` now keeps each hint whole:
   with the old pruning, a pruned scan missed a suite that an unpruned scan
   reported, in a literal under a call the folder does not fold through. A
   code call on unreadable text spelled in a hint's literal, as in
   `def g(v: 'exec(S)')`, now reports `dynamic-code` at the hint. Without
   that, limit class 4 would need a new exception.
2. **`module_path` recursion.** One loop now unwinds attributes and
   `sys.modules[...]` subscripts from the outermost link inward, and a
   second replays the links from the base. A chain that raised
   `RecursionError` at 1000 links at `6413d842` now passes at 3000.

Seven invariants hold for the fixes:
- A pruned scan and an unpruned scan give the same hits on every source.
- `module_path` agrees with a recursive reference on every chain the
  recursion survives.
- In the depth tests, a working check on its first reading in a hint
  reports its own kind down to five levels and `dynamic-code` past them,
  for every mix of `exec` and `eval`. A spelling already followed keeps
  that reading, as below.
- On the parity test's corpus a hint gives every check an `exec` statement
  gives, with the two exceptions the test states.
- When a hint string spells an expression, the hint checks read it as
  one. The scan looks inside it for code calls and further strings.
  A code call's expression literal also receives the specific checks
  without the catch-all. In a hint, typing's strings and `ForwardRef`
  take the star rewrite. Both walks leave a starred `eval`, `exec` or
  `compile` argument to the suite parser, which reads it once. They still
  read its pieces. The hint checks reuse a single starred expression's
  tree for class names.
- Expression roots and their bindings reuse only values retained by a
  successful hint walk. These extra passes fold no new value and spend
  neither budget. Each hint keeps its own successful spelling cache and
  location, and a failed walk drops only its own roots.
- On the real tree the scan gives exactly the pinned hit.

Reviews scanfix-r1 through scanfix-r4 add four more invariants.
- The code walk follows each distinct expression text once per hint down
  to five levels. All of a module's hints share one budget. At each level
  the walk parses each occurrence at most three times, counting attempts
  as an expression at the call and its argument and as a suite at the call.
  Only the suite attempt applies to a raw starred argument. Text comes
  from the level above or from values the budget lets the folder build, so
  the walk ends on every source within a fixed multiple of the module's
  text and the budget. If the walk exceeds its budget or reaches a text
  too deep for the parser, the outermost hint reports `dynamic-code` and
  the scan continues.
- A string at a sixth level reports `dynamic-code`, whatever the module
  binds, unless the walk has already followed that text in this hint. In
  that case its first visit found what the text holds, or marked the hint.
- The walk reads every string in a hint, the pieces of a folded string
  included, so no binding of a name the folder runs hides a literal from it.
- When the 64-part cap leaves parts unread, annotation reads and dispatch
  registration count the hint as naming a tracked class. For hints on
  untrusted functions and classes the catch-all adds `class-reference`
  at the hint while keeping other hits. All three checks deliberately
  accept false hits where the hint names no tracked class.

### Review scanfix-r1

Review scanfix-r1 read the follow-up at `f8d64f8b` and returned REVISE. A
Codex attempt stopped before its final checks, and a Claude Opus 5.5 attempt
finished the review. It found `module_path` correct: 374,348 exhaustive
chains of up to three links and 40,000 random longer ones matched the scan
at `6413d842`. It also found that the annotation fix reported every working
`exec` and `eval` check it built, 513 of them across 15 places. Its six
findings, and what changed:

1. **Major: `_hint_code` followed spelled text with no bound.** A
   self-spelling `str.format` hint of 2,011 characters, which the base read
   correctly, ran the folder past its budget. A 1002-level chain of
   string hints ended in a `RecursionError` that `_apply` absorbed, so the
   scan gave no hit. **Fix:** the walk now puts a string at a sixth level
   in `unexpanded` instead of following it, and each hint has a guard that
   follows each text once. Both sources are now tests, with the chain at 6,
   50 and 1002 levels.
2. **Minor: data strings in a hint read as code.** A `Literal` value,
   `Annotated` metadata, a list item, a `str` call's argument and a piece
   of an `exec` literal each gave `isinstance`, though Python keeps them as
   data. The review proposed following only strings in the places
   `typing` evaluates. **Fix, in part:** the scan now skips the pieces of a
   folded or spelled literal, which removes the hit from the piece of an
   `exec` literal. The `str` call folds to a string hint, which
   `get_type_hints` would run, so its hit stays. The scan keeps reading
   every other string, because the folder cannot always tell which string
   a hint picks at run time. A conditional, an `and` and a tuple
   index with a run-time index each pick a string that `get_type_hints`
   runs, and a walk over typing's places alone would miss all three
   silently. The `dynamic-code` bullet now states the over-approximation,
   invariant 5 says what the scan does with such a literal, and three
   cases pin it as intended. Review scanfix-r2 found a working check that
   the skip lost, so `7a830f39` is the last revision that skips pieces.
3. **Minor: no test had a coroutine's return hint**, and two mutants that
   drop it survived. **Fix:** `_FORCED_HINTS` gains an async return place,
   which the level, mix and pruning tests all use, and the sweep carries
   both mutants.
4. **Minor: limit class 1 omitted hint values the folder cannot read.**
   `typing.get_type_hints` runs `X = 'exec(S)'; def g(v: X)`, and neither
   scan reports it. **Fix:** limit class 1 now states it, and a case pins
   the miss.
5. **Nit: the parity test's `or` was looser than its claim.** **Fix:** it
   now checks that each lost hit is a namespace read or `vars` of a module
   with an `annotation-read` on its line, and that the hint adds only
   `annotation-read`. §6 names both substitutions.
6. **Nit: the mix test ran only the pruned scan.** **Fix:** it runs both.

### Review scanfix-r2

Review scanfix-r2, a delta review on a Codex lane, read the follow-up at
`7a830f39` and returned REVISE. It marked scanfix-r1's findings 3 to 6
fixed, and it did not read `module_path` again. It ran 176 working mixes of
strings and `eval` at levels four to seven, and each kept the boundary at
five levels in both modes. Its four findings, the two mutants it added that
survived, and what changed:

1. **Major: skipping a folded subtree lost a working check.** The folder
   takes `str` to mean the builtin. After `str = eval`, the hint
   `(str("exec(...)"), "int")[1]` folds to `"int"`, Python runs the piece,
   and the skip left that piece unread. `f8d64f8b` reported the check, and
   `7a830f39` and the base gave no hit. The review proposed that the folder
   refuse any name the module rebinds. **Fix, by another route:** the walk
   reads every string in a hint again, pieces included, and the folder stays
   as it was. A list of bindings would miss `builtins.str = eval`, and it
   would need its own rules for `globals()['str'] = eval`,
   `exec('str = eval')` and a star import. It would also change what the
   folder gives every other check in such a module. Reading every string catches
   each of these with less code, and it costs a false hit on a piece, which
   fails loudly. The two piece cases that `50e7e61c` moved to no hit go back
   to `isinstance`, now pinned as false hits, and six working cases and
   `test_scan_reads_a_piece_when_builtins_itself_is_rebound` pin the
   checks. This reverses the part of scanfix-r1's finding 2 that skipped
   pieces. The false hits that finding reported stand, as stated.
2. **Major: a wide hint stopped the scan.** A 6,429-character source of 100
   distinct texts, each spelling a 4,000-character text, ran the walk past
   the module's budget. The base scanned it clean, and `f8d64f8b` and
   `7a830f39` stopped with the error. A second source, of 70 texts under
   three layers of `replace`, did the same. **Fix, in part as proposed:** the
   walk now spends from a budget of its own, and a hint past it reports
   `dynamic-code` while the module's checks go on. The folder bullet states
   the over-approximation, and both sources are now tests, the first beside
   an ordinary check and alone. The review proposed one budget per hint. A
   first version of the fix did that, and a probe showed its cost: a hint
   inside what a hint runs got a fresh budget, so a suite of six such hints,
   628 characters of source, took 46,659 parses, and the count grows with
   the fifth power of the hints. So all of a module's hints share one
   budget, a failure inside what a hint runs goes to the outermost hint, and
   a test pins the parse count. Two neighbours of this fix needed a decision.
   The `except` also takes the parser's `MemoryError` and `RecursionError`,
   because at `7a830f39` the walk raised them on a second-level text past
   the hint checks' 64 parts, where the base gave no hit. And a suite a hint
   runs still counts against the module's budget, as the same suite in a
   statement does, because the checks read that code and skipping it would
   hide it. On that source this branch stops with the error where the base
   gave no hit, and a test pins it.
3. **Minor: the sixth-level invariant omitted the guard.** `(six strings
   around "int", "int")` gives no hit, because the walk reads the tuple's
   last item first, and the reverse order gives `dynamic-code`. No working
   check goes missing, since the first visit read the text. **Fix:** the
   invariant and the bullet now state the exception, and three cases pin
   the order.
4. **Nit: `typing`'s guard works along one recursive path.** `typing` ran a
   sibling copy of one text twice, so the analogy claimed too much. **Fix:**
   the bullet and the docstring now give the scan's own argument.
5. **Two mutants survived:** guard keys that fold case, and a walk that
   skips keyword-argument children. **Fix:** a case for each, and both join
   the sweep below.

The main session found two more while answering these:
- A string that starts with `*` ran its check and gave no hit at the base
  and at every revision since. `typing` compiles `*x` as `(*x,)[0]`, and the
  parser refuses the bare form in expression mode. `_spelled` now reads it
  the way `typing` does, so the hint checks read it too.
- A callee the scan knows only by name gave no hit at the base and at every
  revision since. Limit class 1 now states it, with four pinned misses.

### Review scanfix-r3

Review scanfix-r3, by Claude Opus 5.5 at `30b0df81`, returned REVISE. It
confirmed scanfix-r2's fixes and found two regressions: typing's star rewrite
misread an `exec` suite, and the hint checks silently stopped at their
64-part cap. It also found a pre-existing miss in expression literals that
`dataclasses.dataclass` evaluates. The fixes restrict the star rewrite to
typing's strings and `ForwardRef`, retain the original star text before
wrapping it, treat an unfinished part walk as naming a tracked class, and
give code-call expression literals to the specific checks without the
catch-all. An initial implementation charged an invented expression twice
and crossed the module budget after the hint name check returned early.
The final implementation shares parsed roots with the walk and reuses its
retained values without folding again; that source is now a regression
test. Sources A, B, D, E and F and the four surviving mutants' sources
now have regressions in both prune modes. The invariant states at most three
parses per text at each level, the budget description names breadth-first
order, and suites kept as data count against the module's budget too. A
GPT-6.1 Sol fix build wrote these fixes; the main session committed its two files
unchanged as `57e36517` and reran the host groups and the mutant sweeps
there. The `57e36517` group below gives the results.

### Review scanfix-r4

Review scanfix-r4 at `e822b858` returned REVISE. The scan now reads a
raw starred suite once and keeps a conservative class reference when
the parts cap cuts off a hint the catch-all reads. New tests pin the
order in which hints spend the budget, the exact cap and the qualified
`ForwardRef` spelling. The base at `6413d842` already missed hints defined
inside suites, leading whitespace in standalone `ForwardRef` calls,
starred class info and executable bytes with a UTF-8 signature. Limit
class 5 records those differences from Python. The scan supplements the
behavioural runs that establish condition 2 on the paths they exercise.

### Commands and results

Each dated host group below gives the figures of its named revision. The
last, at `57e36517`, is the current one: it reran the named-module suites
and collection, the real-tree scan and census, the pruning and budget
figures, the revision differential and the mutant sweeps on the commit
that holds review scanfix-r3's fixes.

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/open_population tests/estimates/test_birth_evidence_artifact.py tests/test_entrant_schedule.py tests/test_entrant_domains.py tests/test_entrant_id_allocation.py
.venv/bin/python -m pytest --collect-only -q -p no:cacheprovider -m unit tests/open_population
.venv/bin/black --check -l 79 src/populace_dynamics/open_population tests/open_population docs/design/open_population_evidence/op1_run_size.py
.venv/bin/ruff check src/populace_dynamics/open_population tests/open_population docs/design/open_population_evidence/op1_run_size.py
git diff --check a747bafa
git diff --stat a747bafa
git diff --quiet a747bafa -- src/populace_dynamics/engine src/populace_dynamics/baselines src/populace_dynamics/cola_track_a src/populace_dynamics/track_b gates.yaml runs scripts tests/estimates
git diff --numstat a747bafa -- tests/tier_counts.json tests/README-tiers.md
```

Rounds before the first tier-count slot used master `9cced8ff` as the base
and also held `tests/tier_counts.json` and `tests/README-tiers.md` quiet; the
results below name the base each round used.

The build ran the required command in its sandbox in five chunks of named
modules, one process each, because the sandbox could not finish it within
one tool call. Together they gave **442 passed and 1 strict xfail, with the
2 existing warnings**: 339 in `tests/open_population`, which are OP1's 238
and the 101 tests this follow-up adds (76 in the new module and 25 in
`test_streams.py`), and 104 in the other four modules. After the new
module's last change (`d49d0813`: the binding-cycle fix and the chained
comparison), all 76 of its tests ran again and passed. `--collect-only -m
unit` collected all 339, none deselected. Black, Ruff and `git diff --check`
were clean, `git diff --stat` listed only the build's six files, and the
sealed-path `git diff --quiet` exited 0.

The sandbox's wall times are not usable, so the build timed the new tests
by process CPU time. In the sandbox, the existing 2100 production test took
1.67 CPU seconds, against the 0.59 s §3 reports for this host. The slowest
new tests took 12.7 (the hash grid), 6.8 (the every-period differential) and
2.3 (the scan) sandbox CPU seconds. The main session's host rerun gives the
times that count.

On the host, at `441b9f77`, the main session first ran the required
command with the real-tree scan test deselected, pending the ruling on
which modules the scan reads: 337 passed and 1 strict xfail in
`tests/open_population`, and 104 passed in the other four modules.

After the rulings were applied, it ran the required command again, in two
named-module processes at one-minute loads under 8:
- `tests/open_population`: **346 passed and 1 strict xfail** in 18.15 s,
  the real-tree scan test included. These are OP1's 238 and the 109 tests
  this follow-up adds: 84 in `test_stream_injection.py` and 25 in
  `test_streams.py`.
- The other four modules: 104 passed in 0.86 s.
- Peak RSS was 340 MB.
- `--collect-only -m unit tests/open_population` collects all 347, none
  deselected.
- Black, Ruff and `git diff --check` are clean. `git diff --stat 9cced8ff`
  lists this branch's seven files: the build's six and
  `op1_run_size_injection.json`. The sealed-path `git diff --quiet` exits 0.

The slowest tests took 1.16 s (the fresh-interpreter import check), 0.99 s
(the real-tree scan) and 0.76 to 0.97 s for each 2100 hash pair.

Six mutants of the new code each fail the tests aimed at them:
- re-raising under both modes;
- accepting `ValueError` subclasses;
- matching the refusal text as a substring;
- never re-raising;
- re-raising without the chain;
- ignoring the depletion-cut pattern. This mutant ran only against the
  pin and decoy tests, never against the real tree.

After the fixes for review inject-r1, the main session ran the same
commands on the host from 10:53 to 10:58 UTC on 26 October, at one-minute
loads of 18 to 25, each process under the load-check plugin:

- `tests/open_population`: **437 passed and 1 strict xfail** in 34.13 s.
  These are OP1's 238 and the 200 tests this follow-up adds: 175 in
  `test_stream_injection.py` and 25 in `test_streams.py`.
- The other four modules: 104 passed in 1.00 s.
- The required command plus the two Track B holdout-registry modules: 756
  passed, 2 skipped and 1 strict xfail.
- Peak RSS was 1.33 GB, against 340 MB before; the real-tree scan's parse
  of the largest data module accounts for most of the rise.
- The slowest tests took 6.54 s (the real-tree scan), 2.04 s (the
  fresh-interpreter import check) and 1.45 to 1.55 s for each 2100 hash
  pair.
- No file under a bar was opened, the pattern line named only
  `baselines/asfr.py` (read by the scan, never displayed), and neither
  barred function was called.
- `--collect-only -m unit tests/open_population` collects all 438. Black,
  Ruff and `git diff --check` are clean. `git diff --stat 9cced8ff` still
  lists the seven files, and the sealed-path `git diff --quiet` exits 0.

Thirteen more mutants each fail the tests aimed at them. Three change the
replacement context's draw index, metadata or ordinals. Ten disable a part
of the scan: the catch-all, checking-function aliases, container names,
pruning's check for tracked strings, `+` folding, parsing of quoted hints,
module-name comparisons, the benign `__all__` listing, private-attribute
reads and loop bindings. None ran against the real tree.

After the fixes for review inject-r2 and the coordinator's steer, the main
session ran the same commands on the host from 17:12 to 17:19 UTC on 26
October. Each test process ran under the load-check audit hook and started
only at a one-minute load under 100:

- `tests/open_population`: **614 passed and 1 strict xfail** in 68.59 s.
  These are OP1's 238 and the 377 tests this follow-up adds: 352 in
  `test_stream_injection.py` and 25 in `test_streams.py`.
- The other four modules: 104 passed in 5.34 s.
- The required command plus the two Track B holdout-registry modules:
  933 passed, 2 skipped and 1 strict xfail. The two Track B modules alone
  gave 215 passed and 2 skipped.
- Peak RSS was 1.33 GB, most of it while the real-tree scan and the
  census parse the largest data module.
- The slowest tests took 15.0 s (the real-tree scan), 4.8 s (the census),
  4.6 s (the fresh-interpreter import check) and up to 2.5 s for a 2100
  hash pair.
- No file under a bar was opened, the pattern line named only
  `baselines/asfr.py` (read by the scan and the census, never displayed),
  and neither barred function was called.
- `--collect-only -m unit tests/open_population` collects all 615. Black,
  Ruff and `git diff --check` are clean. `git diff --stat 9cced8ff` still
  lists the seven files, and the sealed-path `git diff --quiet` exits 0.
- All 38 of review inject-r2's checks, run through the current scan, give
  hits. On the real tree the scan still gives exactly the pinned hit.

Thirty-two mutants of the scan and its folder each fail the tests aimed at
them. Each disables one part: export reads of `__all__`, as a name and as an
attribute; `register` aliases; hint-string parsing; tracking the direct
class; instance uses; module-object uses; the docstring and annotation
holds; pruning's keep-list and fold contexts; the folder's tuple weight,
template field, formatter bound, field size, field spec, f-string size,
integer, item, repetition, replacement and join limits; namespace and
source reads; dynamic code; class and decorator trust; an instance's
`__class__`; embedded literal code; member introspection; folded method
calls; and case-folded names. None ran against the real tree.

Three stream mutants of the direct class each fail the reader runs. Shifting
the person ordinal by one changes the output of the nine readers that use
person streams; shifting a tagged child's tag changes `_person_uniforms`,
`draw_asfr_births` and the composition streams; shifting a tagged
generator's tag changes the composition streams. Unmutated, no reader's
output differs.

After the fixes for review inject-r3, the merge of master `172f690f` and
the recount, the main session ran the same commands on the host at
`ec888be7` from 21:18 to 21:38 UTC on 26 October. The next commit changes
only this report. Each process ran under the load-check audit hook and
started only at a one-minute load under 100:

- `tests/open_population`: **694 passed and 1 strict xfail** in 67.08 s.
  These are OP1's 238 and the 457 tests this follow-up adds: 432 in
  `test_stream_injection.py` and 25 in `test_streams.py`.
- The other four modules: 104 passed in 3.41 s.
- The two Track B holdout-registry modules: 224 passed and 2 skipped;
  master's Track B change adds nine. The required command plus those two
  modules, in one process: **1,022 passed, 2 skipped and 1 strict xfail**.
- Peak RSS was 1.33 GB.
- The slowest tests took 20.2 s (the real-tree scan), 3.8 s (the census),
  2.5 s (the fresh-interpreter import check) and up to 2.1 s for a 2100
  hash pair.
- No file under a bar was opened, the pattern line named only
  `baselines/asfr.py` (read by the scan and the census, never displayed),
  and a call-count hook on the one-process run counted no call to either
  barred function.
- `--collect-only -m unit tests/open_population` collects all 695. Black,
  Ruff and `git diff --check 172f690f` are clean. `git diff --stat
  172f690f` lists the nine files of condition 1, and the sealed-path
  `git diff --quiet` exits 0. `tests/tier_counts.json` differs from master
  only in its `unit` line, and `tests/README-tiers.md` only in its `unit`
  and total rows.
- All 38 of review inject-r2's checks give hits. On the real tree the scan
  gives exactly the pinned hit, and every module's folded values weigh
  under 16,384, a sixty-fourth of the budget; the heaviest outside
  `baselines/asfr.py` weighs 10,433.
- The scan at `5a4fc14c` and at `ec888be7` give the same hits on 155 of 163
  invented sources: the 125 spellings, the 20 negatives, the seven accessor
  cases, nested depths one to seven and four pruning places. The eight
  that differ are the intended ones: the six accessor cases the new rule
  distrusts, now hits, and depths six and seven, now `dynamic-code`. On
  the real tree both give the same single hit.
- Seven working checks beside chains of 200, 1000 and 3000 links give
  their hits with no `RecursionError`.

Twenty-five mutants of the fixes for review inject-r3 ran at `ec888be7`
against the deterministic scan tests. Twenty-four each fail the tests aimed
at them: accessors trusted by spelling, an unchecked receiver, a rebound
property kept, any decorator taken for `property`, and `_bound_names`
skipping stores; embed depths of four and six, and an unreported sixth
level; a budget that never raises, and source literals counted against it;
a bounded source literal, and text, item, integer and template limits that
refuse a value at the limit; `partition` dropped; the recursive part walk
and module path restored; and the call receiver, call arguments, slice,
conditional and `and` parts the four new spellings pin. The survivor drops
`module_path`'s check for a missing base. It can only make a path that
starts `None.`, and no module in this repository has one, so it changes no
result here. The three stream mutants
above, rerun at `ec888be7`, still each change some reader's output, and
unmutated no reader's output differs. None of these ran against the real
tree.

After review inject-r4, the merge of master `a747bafa` and the recount, the
main session ran the same commands on the host at `ed2c0e90` from 11:51 to
12:07 UTC on 31 October. The next commit changes only this report.
`ed2c0e90` holds the same `tests/open_population` and `open_population/` as
`305b171b`, so the mutant, chain and probe results above stand. The tests
and the real-tree scan ran again because the tree they read changed. Each
process ran under the load-check audit hook and started only at a
one-minute load under 100:

- `tests/open_population`: **694 passed and 1 strict xfail** in 47.57 s.
- The other four modules: 104 passed in 2.40 s.
- The two Track B holdout-registry modules: 230 passed and 2 skipped;
  master's changes add six. The required command plus those two modules,
  in one process: **1,028 passed, 2 skipped and 1 strict xfail**.
- Peak RSS was 1.33 GB.
- The slowest tests took 15.08 s (the real-tree scan), 3.65 s (the census)
  and 2.11 s (the fresh-interpreter import check).
- No file under a bar was opened, the pattern line named only
  `baselines/asfr.py` (read by the scan and the census, never displayed),
  and a call-count hook on the one-process run counted no call to either
  barred function.
- `--collect-only -m unit tests/open_population` collects all 695. Black,
  Ruff and `git diff --check a747bafa` are clean. `git diff --stat
  a747bafa` lists the nine files of condition 1, and the sealed-path
  `git diff --quiet` exits 0. `tests/tier_counts.json` differs from master
  only in its `unit` line, and `tests/README-tiers.md` only in its `unit`
  and total rows.
- On the real tree the scan gives exactly the pinned hit, the census pin
  holds, and every module's folded values still weigh under 16,384; the
  heaviest outside `baselines/asfr.py` still weighs 10,433.
- All four of review inject-r4's counterexamples reproduce on invented
  sources, at `ed2c0e90` and at `5a4fc14c`, as §6 now states them. A
  `sys.modules` chain gives its check at 200 and 500 links and raises
  `RecursionError` at 1000 and 2000.

For the follow-up to review inject-r4, the main session ran the same
commands on the host at `35ba6e5c` from 19:11 to 19:53 UTC on 1 November,
against base `6413d842`. The next commit changes only this report. Each
process ran under the load-check audit hook and started only at a
one-minute load under 100:

- `tests/open_population`: **739 passed and 1 strict xfail** in 71.97 s.
  The 45 tests this follow-up adds all sit in `test_stream_injection.py`.
- The other four modules: 104 passed in 4.22 s.
- The two Track B holdout-registry modules: 230 passed and 2 skipped. The
  required command plus those two modules, in one process: **1,073 passed,
  2 skipped and 1 strict xfail**.
- Peak RSS was 1.35 GB.
- The slowest tests took 19.12 s (the real-tree scan), 4.58 s (the census)
  and 4.31 s (a long chain).
- Nothing opened a file under a bar, the pattern line named only
  `baselines/asfr.py` (read by the scan and the census, never displayed),
  and a call-count hook on the one-process run counted no call to either
  barred function.
- `--collect-only -m unit tests/open_population` collects all 740. Black,
  Ruff and `git diff --check 6413d842` are clean. `git diff --stat
  6413d842` lists this report and `test_stream_injection.py`, and the
  sealed-path `git diff --quiet` exits 0.
- On the real tree the scan gives exactly the pinned hit, the census pin
  holds, and every module's folded values still weigh under 16,384; the
  heaviest outside `baselines/asfr.py` weighs 10,435. Pruning still keeps
  the 934,121 of 2,007,909 nodes the Cost bullet gives, so keeping hints
  whole costs the real tree nothing.
- Through `repository_sources()`, the scans at `6413d842` and `35ba6e5c`
  give the same single hit on all 302 modules.
- Pruned and unpruned, the two scans give the same hits on all 176 invented
  sources at the base: the 125 spellings, the 20 negatives, the seven
  accessor cases, nested depths one to seven, ten pruning places and seven
  long chains. Of the 43 sources this follow-up adds, 16 give the same hits.
  The 27 that differ are the intended ones: two `sys.modules` chains that
  raised `RecursionError` and now give their checks, the twelve forced
  annotations and the thirteen hint cases. The new scan's pruned and
  unpruned hits agree on all 219.
- Review inject-r4's two minor findings no longer reproduce on invented
  sources. The class and argument annotations that gave no hit at
  `6413d842` report `isinstance` at `35ba6e5c`, and `sys.modules` chains
  of 1000 and 2000 links that raised `RecursionError` report their check.
  Its two nits reproduce unchanged, as stated limits.

Thirty-nine mutants of the two fixes ran against the deterministic scan
tests, after an unmutated control. Twenty-eight touch the annotation fix:
a dropped hint pass, each annotation place and each pruning place dropped,
spelled parts unfollowed or uncounted, limits one higher and one lower,
wrong anchors, wrong line numbers, the unreadable call missed, and
expression literals expanded as code. Eleven touch `module_path`: no
`sys.modules` link, any attribute or module taken for it, a carried empty
path, links replayed in walk order, unresolved names and attributes, a lost
import base, the recursion restored, and a dropped link. The first sweep, of
36, left four survivors, and `9d81e218` adds the tests that kill them. The
second, of all 39 at `9d81e218`, left one: a code call with no argument in a
hint. `35ba6e5c` adds that spelling, and under that mutant it fails, so all
39 now fail a test. None of these ran against the real tree.

After review scanfix-r1, the main session ran the same commands on the host
at `50e7e61c` from 14:50 to 15:02 UTC on 2 November, against base
`6413d842`. The next commit changes only this report. Each process ran
under the load-check audit hook and started only at a one-minute load under
100:

- `tests/open_population`: **769 passed and 1 strict xfail** in 60.37 s.
  The 75 tests this follow-up adds all sit in `test_stream_injection.py`.
- The other four modules: 104 passed in 3.41 s.
- The two Track B holdout-registry modules: 230 passed and 2 skipped. The
  required command plus those two modules, in one process: **1,103 passed,
  2 skipped and 1 strict xfail**.
- Peak RSS was 1.35 GB.
- The slowest tests took 16.03 s (the real-tree scan), 4.15 s (the census)
  and 3.69 s (a long chain).
- Nothing opened a file under a bar, the pattern line named only
  `baselines/asfr.py`, and a call-count hook on the one-process run counted
  no call to either barred function.
- `--collect-only -m unit tests/open_population` collects all 770. Black,
  Ruff and `git diff --check 6413d842` are clean, `git diff --stat
  6413d842` lists this report and `test_stream_injection.py`, and the
  sealed-path `git diff --quiet` exits 0.
- On the real tree the scan gives exactly the pinned hit, the census pin
  holds, the heaviest memo outside `baselines/asfr.py` weighs 10,435, and
  pruning keeps 934,121 of 2,007,909 nodes. Through `repository_sources()`
  the scans at `6413d842`, `f8d64f8b` and `50e7e61c` give the same single
  hit on all 302 modules.
- Against `f8d64f8b`, pruned and unpruned, the scans give the same hits on
  all 178 sources of the base corpus. Of the 579 sources this follow-up
  adds, the 127 mixes at four places among them, six differ in both modes,
  each as intended:
  - Six strings around a name now give `dynamic-code`, as a sixth level.
  - The 1002-level countdown now gives `dynamic-code` instead of nothing.
  - The pieces of a folded and of a spelled literal now give nothing.
  - Two quines padded to 600 and 1000 characters now give the module's own
    hit instead of `ScanError`.
- The new scan's pruned and unpruned hits agree on all 757 sources.

Forty-nine mutants ran against the deterministic scan tests at
`50e7e61c`, after an unmutated control. They repeat the sweep above,
whose `_hint_code` mutants now target the new walk, and add ten for review
scanfix-r1's fixes:
- no guard, a guard per level, and a guard shared across hints;
- no bound on hint text, and the bound one level early or late;
- folded pieces read, and spelled pieces read;
- r1's two async mutants, one dropping a coroutine's return hint and one
  pruning it.

All 49 fail a test, and the module came back byte for byte. None ran
against the real tree.

After review scanfix-r2, the main session ran the same commands on the host
at `181f40ca` from 12:36 to 13:19 UTC on 6 November, against base
`6413d842`. The next commit changes only this report. Each process ran
under the load-check audit hook. The first steps started only at a
one-minute load under 100, and the rest under 130, the mark the coordinator
set that day:

- `tests/open_population`: **812 passed and 1 strict xfail** in 169.14 s.
  The 118 tests this follow-up adds all sit in `test_stream_injection.py`.
- The other four modules: 104 passed in 5.55 s.
- The two Track B holdout-registry modules: 230 passed and 2 skipped. The
  required command plus those two modules, in one process: **1,146 passed,
  2 skipped and 1 strict xfail**.
- Peak RSS was 1.33 GB.
- The slowest tests took 46.67 s (the real-tree scan), 13.56 s (a long
  chain) and 12.09 s (the census).
- Nothing opened a file under a bar, the pattern line named only
  `baselines/asfr.py`, and a call-count hook on the one-process run counted
  no call to either barred function.
- `--collect-only -m unit tests/open_population` collects all 813. Black,
  Ruff and `git diff --check 6413d842` are clean, `git diff --stat
  6413d842` lists this report and `test_stream_injection.py`, and the
  sealed-path `git diff --quiet` exits 0.
- On the real tree the scan gives exactly the pinned hit, the census pin
  holds, every module's folded values weigh under 16,384, the heaviest memo
  outside `baselines/asfr.py` weighs 10,433, the heaviest walk outside it
  weighs 1,241, and pruning keeps 934,121 of 2,007,909 nodes. Through
  `repository_sources()` the scans at `6413d842`, `f8d64f8b`, `7a830f39`
  and `181f40ca` give the same single hit on all 302 modules.
- Against `7a830f39`, pruned and unpruned, the scans give the same hits on
  all 178 sources of the base corpus. Of the 617 sources this follow-up
  adds, 23 differ in both modes, each as intended:
  - A string that starts with `*` now gives `isinstance`.
  - Six pieces that a rebound name runs (`str` or `repr` bound to `eval`,
    `str` or another name bound to `exec`, `str` bound in literal code and
    through `globals`) now give `isinstance`.
  - The pieces of a folded and of a spelled literal go back to `isinstance`.
  - Six wide sources (four annotation places, nothing bound, in a
    statement) and three branching ones now report `dynamic-code` instead
    of `ScanError`, and the four annotation places also keep their
    `isinstance`.
  - `builtins` rebound now gives `isinstance`.
  - Four sources too deep for the parser now give `dynamic-code` instead of
    `MemoryError` or `RecursionError`.
- The new scan's pruned and unpruned hits agree on all 795 sources.

Sixty-six mutants ran against the deterministic scan tests, after an
unmutated control (546 passed, 2 deselected), under a memory cap with
Hypothesis's explain phase off. They repeat the sweep above, with its two
piece mutants reversed, and add seventeen for review scanfix-r2's fixes:
- a walk that spends the module's budget, a fresh budget for each hint, a
  nested hint keeping its own failure, and a walk's walk on another budget;
- a budget that stops the scan, and each parser error that stops it;
- a failure keeping the walk's marks, a failure marking nothing, and marks
  dropped on success;
- guard keys that fold case or keep the raw text, and skipped keyword
  children;
- no star form, and a star at any place;
- a parser error caught in the statement path or in `_spelled`.

Sixty-five fail a test. The survivor, a nested hint keeping its own failure,
showed that no test pinned where a failure inside what a hint runs goes.
`test_a_failure_inside_what_a_hint_runs_goes_to_the_outermost_hint` now
kills it at the committed module (control 548 passed, 2 deselected). The
module came back byte for byte each time. None ran against the real tree.

After review scanfix-r3, the main session committed the fix build's two
files unchanged as `57e36517` and ran the same commands on the host there,
from 13:17 to 18:02 UTC on 14 December, against base `6413d842`. The next
commit changes only this report. The test runs, the real-tree scripts and
the run-size script ran under the load-check audit hook, and the one-process
run under a call-count hook. Each step started only at a one-minute load
under 110, the mark the coordinator set that day. The host stayed busy, with
five-minute loads of 82 to 137 at the step starts, so these wall times run
well above the earlier groups':

- `tests/open_population`: **861 passed and 1 strict xfail** in 334.90 s.
  The 167 tests this follow-up adds all sit in `test_stream_injection.py`.
- The other four modules: 104 passed in 9.70 s.
- The two Track B holdout-registry modules: 230 passed and 2 skipped. The
  required command plus those two modules, in one process under the
  call-count hook: **1,195 passed, 2 skipped and 1 strict xfail**.
- Peak RSS was 1.44 GB in the `tests/open_population` run and 1.49 GB in
  the one-process run.
- The slowest tests took 99.28 s (the real-tree scan), 25.81 s (a long
  chain) and 13.62 s (the census). By process CPU time, three alternating
  real-tree scans took 23.31 to 23.95 s each at `57e36517` and 22.67 to
  24.00 s at `30b0df81`, so the long wall times are the host's load.
- Nothing opened a file under a bar, the pattern line named only
  `baselines/asfr.py`, and a call-count hook on the one-process run counted
  no call to a barred function.
- `--collect-only -m unit tests/open_population` collects all 862.
  Black, Ruff and `git diff --check 6413d842` are clean, `git diff --stat
  6413d842` lists this report and `test_stream_injection.py`, and the
  sealed-path `git diff --quiet` exits 0.
- On the real tree the scan gives exactly the pinned hit, the census pin
  holds, every module's folded values weigh under 16,384, the heaviest memo
  outside `baselines/asfr.py` weighs 10,433, the heaviest walk outside it
  weighs 1,241, and pruning keeps 934,121 of 2,007,909 nodes. Through
  `repository_sources()` the scans at `30b0df81` and `57e36517` give the
  same single hit on all 302 modules.
- The 18 identity configurations pass. With the host at a one-minute load
  near 108, the nine 2100 pairs took 5.09 to 8.19 s each.
- Against `30b0df81`, pruned and unpruned, the scans give the same hits on
  all 176 sources of the base corpus. This branch adds 619 cases, which hold
  602 distinct texts. Nine differ in both modes, each as the tests at
  `57e36517` require: the new scan keeps the old hits and adds an
  `annotation-read` hit at the hint checks' 64-part cap. They are the 50-
  and 1002-level countdowns, the three quines, and the past-budget hint at
  a class, an argument, a return and an async return. Six more cases give
  no hits to compare, because both scans raise the same error in both
  modes: `MemoryError` on three and `RecursionError` on three.
- The new scan's pruned and unpruned results agree on all 795 cases.
- Review scanfix-r4 found the first version of this comparison mislabelled,
  and these counts come from a rerun at `e822b858`, whose scan is the one at
  `57e36517`. The first version took its base corpus from the revision it
  compared against. It counted two chains this branch adds among the base's
  sources, and took the ten pruning sources in the form this branch gives
  them. The groups at `50e7e61c` and `181f40ca` share that error: their 178
  is 176, and their 579 and 617 are 581 and 619. The scans agree on both
  chains in all three comparisons, so no listed difference changes. Runs of
  those two heads against `6413d842` itself matched on all 176 base sources.
- `op1_run_size.py --sizes 25 100 400`, with its output kept outside the
  repository: all nine workers reconcile 75 periods with zero residuals and
  revaluations, each record's source hashes match the files at
  `57e36517`, and for each size the three modes give §2's projection hash.
  Peak RSS ranged from 181.0 to 192.8 MiB. One-minute loads ran from 41 to
  323 across the projection starts, so wall times there are not usable; by
  process CPU time, at 400 people the direct default took 12% of the
  `registry` mode's time and 20% of `direct_emigration`'s. The
  microbenchmark ran at a load near 325, and its record states that its
  medians fix no relation between cost and horizon.

Sixty-eight mutants ran against the deterministic scan tests at `57e36517`,
after an unmutated control (597 passed, 2 deselected), under a memory cap
with Hypothesis's explain phase off. Twenty-four are the fix build's mutants
of its own fixes, and 44 are those of the sweep above's 66 whose text
survives at `57e36517`. Sixty-seven fail a test. The survivor drops the
relocation of a code call's expression root onto its hint's line
(`test_stream_injection.py:1350`). Two probes tested it: an assertion,
where the walk keeps a hint's expression roots, that every located node
sits on the hint's line, alone and with the mutant. Both passed every test
(597 passed, 2 deselected). A root is kept only once its nodes are walked,
and the walk reaches them only through the string child's own visit (line
1322), which relocates the same cached tree before walking it. The main
session reads the survivor as equivalent on that argument, which the probes
confirm for every case the suite exercises, and adds no test for it. The
module came back byte for byte each time. No mutant ran against the real
tree.

After review scanfix-r4, the main session committed the fix build's test
module and its own edits to §6 as `e909b2ac`, and ran the checks on the
host there from 04:03 to 05:33 UTC on 15 December, against base `6413d842`.
The next commit adds one test, for a gap the mutants below found, and this
section. Every step ran under the load-check audit hook except the
one-process run, which had the call-count hook, and the mutants. Each step
before the mutants started at a one-minute load under 110:

- `tests/open_population`: **897 passed and 1 strict xfail** in 380.47 s,
  with a peak RSS of 1,325,252,608 bytes for that pytest process. The 36
  tests added since `57e36517` all sit in `test_stream_injection.py`. The
  slowest took 105.94 s (the real-tree scan), 25.19 s (a long chain) and
  23.03 s (the census).
- The required command plus the two Track B holdout-registry modules, in
  one process: 1,225 passed, 2 skipped, 1 strict xfail and **6 failed**,
  with a peak RSS of 1,552,121,856 bytes. This checkout leaves out `runs/`,
  and all six failures are missing files there. Four tests in
  `test_birth_evidence_artifact.py` read
  `runs/first_estimates_birth_evidence_draw0.json`, and two in
  `test_track_b_holdout_registry_committed.py` read
  `runs/gate_m6_candidate1_v1.json`. All six passed at `57e36517`, in a
  checkout that had `runs/`. Neither module has changed since, and neither
  has the projection code. The hook counted no call to a barred function.
- Nothing opened a file under a bar, and the pattern line named only
  `baselines/asfr.py`.
- `--collect-only -m unit tests/open_population` collects all 898. Black,
  Ruff and `git diff --check 6413d842` are clean, `git diff --stat
  6413d842` lists this report and `test_stream_injection.py`, and the
  sealed-path `git diff --quiet` exits 0.
- On the real tree the scan gives exactly the pinned hit on all 302
  modules, as at `e822b858`, and the census pin holds. Pruning keeps
  934,121 of 2,007,909 nodes. By process CPU time, three alternating scans
  took 24.80 to 27.12 s each at `e909b2ac` and 24.25 to 28.04 s at
  `e822b858`.
- Against `e822b858`, pruned and unpruned, the scans give the same hits on
  all 176 sources of the base corpus and on the 619 cases this branch adds.
  Six of those cases give no hits to compare, because both scans raise the
  same error: `MemoryError` on three and `RecursionError` on three. Against
  `6413d842` the 176 base sources again agree. Of the 619 added cases, 587
  differ in each mode, since this branch exists to change them.
- That corpus holds none of the sources where the two scans differ, so a
  second comparison generated 14,293 hints and evaluated each in Python to
  see whether it looks the class up. The base gives no hit that `e909b2ac`
  drops. Of the hints `e822b858` reported, 1,356 now give no hit, and Python
  looks the class up in none of them. Another 232 that Python does look up
  each lose one hit and keep another. Forty that `f8d64f8b` and `7a830f39`
  reported give none: each is a bare class in a starred `ForwardRef` on a
  hint nobody reads, which §6 trusts, and `30b0df81` and `e822b858` already
  gave them none.
- The projection code and `op1_run_size.py` are byte-identical to those at
  `57e36517`, so the run-size figures above still hold.

Ninety-three mutants ran at `e909b2ac` after an unmutated control (633
passed, 2 deselected), under the same cap with the explain phase off.
Twenty-five are the fix build's, and 68 are the older ones whose text
survives. Ninety fail a test. The three survivors:

- One keeps a starred text as a raw hint expression when `typing`'s rewrite
  of it fails. The scan then reports an annotation read where `typing`
  raises `SyntaxError`, so this was a real gap in the tests, not in the
  scan. `test_scan_names_no_class_for_a_star_that_typing_refuses` closes it,
  and the mutant now fails.
- One changes a default argument that every caller passes, so it changes
  nothing.
- One drops the relocation of a code call's expression root
  (`test_stream_injection.py:1403`), the survivor of the 14 December run.
  Over 8,000 scans of generated nested hints it gave the same hits as the
  scan every time, while removing both relocations changed 374. It is
  equivalent for the reason given above.

With the new test in place, `tests/open_population` gives **900 passed and 1
strict xfail** in 182.03 s, with a peak RSS of 1,400,979,456 bytes, and
`--collect-only -m unit` collects 901. No mutant ran against the real tree,
and the module came back byte for byte each time.

### Restricted-files statement

The build read `RESTRICTED-FILES.md` at its pinned hash and the
coordinator's three pending entries in full before any source work. It
opened no file they list, no other session's transcript or scratchpad and
no other Subfleet job folder. It displayed no line of any file under a
display bar. Its code reads the scanned modules without displaying them,
`baselines/asfr.py` included, as the ruling on the scan allows. No code it
wrote or ran imports the two closed modules, loads either by path, or reads
the committed MINT8 guide. Twice, a shell search or byte count over `src/`
in the build's own session did not apply its exclusions, because of how the
shell expanded them. Neither printed a line from any excluded file, and the
build's report to the main session lists both. Since then, every scripted
search by the main session takes an explicit file list from `git ls-files`,
minus the excluded files, never a shell glob with exclusions. The main
session ran the real-tree scan test only after the depletion-cut exclusion
was in. With an audit hook on file opens, that run opened no excluded file,
and no projection run imported a closed or depletion-cut module. Every
test, probe and measurement uses invented inputs. No microdata or external
statistical table was read, and no real-data statistic was computed.

The fixes for review inject-r1 followed the same rules. The main session's
measurement scripts read the scanned modules only through the test
module's own walk, and printed module paths, line numbers, node kinds and
counts. Its searches over `src/` took their file lists from the helper.

The fixes for review inject-r2 and the reader runs followed the same rules.
The census reads the scanned modules only through the test module's own
walk and reports paths and qualified names. The reader runs use invented
rosters, rates, schedules and models, and import `cola_track_a.adapters`
only to run `di_aware_claiming`; no test calls a barred function. The main
session's searches over `src/` and `tests/` took their file lists from the
helper, and its measurement scripts printed paths, line numbers, node
kinds, qualified names and counts.

The fixes for review inject-r3, the wording for review inject-r4 and both
tier-count merges followed the same rules. Git reads that spanned master's
changes used `--name-only`, `--stat` or `--quiet`, and displayed none of
master's changed files beyond the two tier files. The real-tree scripts
read the scanned modules only through the test module's own walk, under
the audit hook, and printed paths, line numbers, node kinds and counts.

The follow-up to review inject-r4 followed the same rules. The main session
read `RESTRICTED-FILES.md` at its pinned hash and the coordinator's five
pending entries before source work, and hashed them again before the review
brief. Its searches took their file lists from the helper, and its git
reads that spanned master's changes used `--name-only`, `--stat` or
`--quiet`. Every probe, differential source and mutant used invented
inputs. The fixes for review scanfix-r1 followed the same rules, after the
main session read the coordinator's sixth pending entry, which closes paths
that this branch's tree does not yet hold.

The fixes for review scanfix-r2 followed the same rules, after the main
session read the coordinator's seventh pending entry, which closes further
paths and opens none. They hold one departure, which review scanfix-r2's
report named. The real-tree figures helper printed one count about
`baselines/asfr.py` alone, its scan hits. The rule on that file bars any
figure about it alone. The line reached the main session's displays at
`35ba6e5c` and `50e7e61c`, and review scanfix-r2 read it in the helper's
output. It printed no source line, rate or table content, and this report
does not repeat it. The helper no longer prints that line, and the main
session removed it from its own saved outputs.

The main session read the coordinator's eighth, ninth and tenth pending
entries on 6 November. They close further paths, and none of those paths
sits in this branch's tree.

The fixes for review scanfix-r3 followed the same rules. The fix build read
`RESTRICTED-FILES.md` at its pinned hash and all twelve pending entries
before source work, and hashed them again before it finished. Its report
lists one departure: a named-file grep of this report displayed a line about
`baselines/asfr.py`'s folded weight. It repeated no value, opened no source
of that file and computed nothing from it, and every later display of this
report dropped each line that names the file, with the lines beside it. The
main session checked those lines with every digit masked: none states a
figure about that file alone. It read the coordinator's eleventh and twelfth
pending entries before committing; they bind another lane, and this work
reads none of the paths they name. It read the thirteenth to fifteenth, filed
on 14 December, before committing too; none names a file in the repository.
The 14 December host group ran under the
same audit hooks, and its real-tree scripts printed paths, line numbers,
node kinds, counts and times only.
