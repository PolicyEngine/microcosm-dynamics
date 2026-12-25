# One population run with births, deaths, arrivals and departures

## 1. What it's for

The harness in `open_population/` can run births, deaths, arrivals and departures together, but it can't meet both migration totals. The arrivals to schedule depend on how many of them leave in their first year, which depends on everybody at risk. After this pull request one function settles both flows each year and returns an account that closes.

## 2. What to build

One new file, `src/populace_dynamics/open_population/joint_run.py`. Modules without a folder are beside it.

**The rule** (`docs/design/open_population.md` §§3.1, 5.4, 7), for one year, in persons:

- A donor has a share `d` of the donors' weight, a chance `m` of dying and an annual risk `r` of leaving.
- The annual chance of leaving is `q=min(1,s*r)`. This year's arrivals face `e=1-(1-q)**h`, with `h` the `entry_year_exit_share`.
- `s`, one for each category of the law, is the smallest scale at which the survivors' expected leavers reach the outflow control D.
- `S` sums `d*(1-m)*(1-e)` over the donors. W, the arrivals to schedule, sums `C/S**(1-x)` over the inflow components C. `arrival_exposure` `x` is 1 if C counts people on arrival, 0 if at year-end.

More arrivals lower `s` and raise `S`, so at most one W fits.

**Public names**

- `ArrivalPlan` (frozen): `donors`, as `build_entrant_schedule` (`engine/entrant_schedule.py`) requires; `controls`, resident inflow in thousands (`ComponentControls`, `conventions.py`); `bridge` (`TimingBridge`, `inflow_controls.py`); `death_chance(donors, year)`, the chances at `entry_age` that the run's mortality step applies; `carried_columns`, donor columns such as `parity` to copy onto arrivals; `control_provenance`; `donor_provenance`.
- `run_joint(initial_slice, make_modules, request, *, arrivals, exit_law, metadata=None, reserved_real_ids=(), rng_streams="direct")` returns `JointRun(population, years, passes, schedule)`. `arrivals` is an `ArrivalPlan`, `exit_law` an `AlignedExitLaw` (`exit_law.py`); `None` switches either flow off. `make_modules()` gives each pass fresh `PeriodModules` (`engine/loop.py`). `request`, a `GateRunRequest`, and the last three arguments go to `run_gate` (`gates.py`), whose result is `population`. `schedule` is the last `EntrantSchedule`; later runs can take its `frames` as `scheduled_entries`.

**The passes**

1. Build the schedule with `inflow_schedule_builder(…, production=False)`, first with exit chances of 0. Add the carried columns, integers as `Int64`.
2. Call `run_gate` with the whole horizon; a shorter one renumbers newborns. The hazard is a small class whose methods `exit_unit_leads` and `validate_empty_risk_set` call the law's. In a year with arrivals it first settles W (`q` is 0 without survivors). If the scheduled W is over 1e-9 (relative) off, it keeps the settled `q` and ends the pass with a private exception. Otherwise it returns the law's answer.
3. Repeat with the `q` kept so far until a pass reaches the horizon. No draw may read a weight, so earlier years repeat exactly, and the years with arrivals, plus one, are passes enough.

**Settling W.** In the survivors' table, give this year's arrivals the weights `W*d`, matched by `donor_person_id`. Append its dead arrivals, from the schedule's frame, at weight 0: the law then returns their chance without counting them. `exit_law(table, context)` gives `e`; turn it back into `q` through `log1p` and `expm1` (0 if `h` or the donor's weight is 0). `bridge.schedule_thousands`, times 1,000, gives the W that these chances need.

A trial W is too low if its chances need more, the law refuses with `EXIT_CONTROL_BEYOND_RISK_SET`, or `S` is 0. Start with the W needed if nobody leaves; if that isn't too low, it's the answer. Otherwise double it, at most 64 times, then bisect to 1e-12 (relative). Refuse if doubling fails, or if the upper end's chances need a W over 1e-9 away.

**`years`**, a data frame: `year`; `opening`, `births`, `arrivals`, `deaths`, `departures` and `closing`, each with `_people` and `_weight`, from `population.accounting.periods`; in persons `inflow_control`, `outflow_control`, `arriving_weight_needed`, `expected_departures` (`expected_exits`, summed), `arrival_deaths_expected` and `arrival_deaths_drawn`. If a flow is off, its columns among these six are missing, never 0.

## 3. What it refuses

New subclasses of `OpenPopulationError` (`errors.py`):

- `JOINT_CONTROLS_UNREACHABLE`: no W fits, because D needs more leavers than C's arrivals can supply.
- `JOINT_TIMING_MISMATCH`: bridge and law hold different timing conventions.
- `JOINT_EXIT_UNIT_UNSUPPORTED`: the law moves people in units while `h` is above 0.
- `ENTRANT_COLUMN_REFUSED`: a carried column that the donors lack or the schedule writes, `household_id`, or a name ending in `_person_id`.
- `JOINT_RUN_NOT_SETTLED`: the passes are used up.

A year missing from a control raises `ControlSourceUnavailable` before the first draw. Other refusals pass through.

## 4. Tests first: `tests/open_population/test_joint_run.py`

**By hand,** in expected weight: one year, two donors of equal weight, annual risk 0.5, h 1, C counted at year-end unless noted.

| Others alive | C | D | Right | Fault to catch |
|---|---|---|---|---|
| 875 | 100 | 200 | q 0.2, W 125 | raw control: 100 |
| 875 | 100; one donor surely dies | 200 | W 250 | deaths left out of S: 127.08 |
| 825 | 50 on arrival, 100 at year-end | 200 | W 175 | x ignored: 186.95 |
| 1,000 | 100; h 0.5 | 385 | q 0.36, e 0.2, W 125 | e used as q: 111.91 |
| 10 | 100 | 115 | W 209.7672, root of `W**2-205*W-1000` | the refusal at W 100 ends the run |
| 10 | 100; one donor's risk is 0 | 115 | `JOINT_CONTROLS_UNREACHABLE`: the law needs W ≥ 210, whose chances need at most 200 | 210 returned |

- The first case, then a year with C 0 and D 990, in a draw where nobody leaves in year 1: q ends at 0.99. Fault: the first pass enters year 2, where the law refuses with 975 at risk.
- Others 775 and 100, C 100, D 200; mortality removes the second person while arrivals weigh under 126. W settles at 128.43, then 125: `JOINT_RUN_NOT_SETTLED`.
- A mortality step that refuses a year twice catches modules shared between passes.

**Properties,** on worlds drawn with a fixed seed (up to 15 people, 3 donors, 2 years):

- Closing is opening plus births and arrivals less deaths and departures, counted from `population.projection.slices` and `population.events`, not `accounting`: exact in people, within 1e-12 (relative) in weight.
- Both totals, with risks above 0, h of 0.25, 0.5 or 1 and D within reach. Rebuild the people at risk from the slice before, `schedule.frames` and the deaths in `events`, with dead arrivals at weight 0. Weights times the law's chances sum to D; the scheduled weights of all arrivals, the dead included, times `(1-m)*(1-e)` sum to C; both within 1e-9. A schedule built with chances of 0 fails.
- Switch off births, arrivals or departures in turn: opening people and arrivals at risk in a year of both runs die or survive alike.

Use `no_marital_transitions` (`exits.py`) and `LiveRosterFertility` (`live_fertility.py`) with `append_newborn_packet` (`newborn.py`).

**Independent.** With one risk for everybody, h 1 and C counted at year-end, let I be the other survivors' weight, a the surviving share of the arrivals' weight, b one less the donors' mean chance of dying. The positive root of `a*b*W**2+(b*(I-D)-a*C)*W-C*I`, linear if a is 0, is each year's scheduled weight to 1e-9.

## 5. What it must not touch

No existing file has to change: those under `src/populace_dynamics` are sealed unless listed in `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`). Don't edit that script or `tests/tier_counts.json`: the owner adds both lines before merging, and until then two GitHub checks fail for that reason alone. Leave `src/populace_dynamics/from_2024/` alone: it has neither births nor migration.

## 6. What stays open

- **For the owner:** x, h and donors stay invented until their conventions are frozen. The law counts every leaver towards D, even arrivals whom C counts only at year-end; whether the published outflow does so is undecided.
- **Not claimed:** drawn totals differ from the controls by luck. Arrivals come without household or family links.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

- `run_joint` refuses an `entry_year_exit_share` above 0 beside a component whose `arrival_exposure` is below 1: `NET_MIGRATION_OPEN`. Net migration would exceed inflow less outflow by C × e / (1 − e), in each of the first four hand cases by 25. The hand cases pass `net_migration_open="accepted_for_a_test"`. Calls of `inflow_schedule_builder` pass `entry_age_as_of="december_31_before_arrival"`. The passes before the last are no finished runs and end before the comparison of the applied chances with the named ones. `run_joint` takes `production` without a default and hands on the whole `schedule`, because the record of the totals and `provenance["families"]` hang on it. `ArrivalPlan.link` is `None` or a function from an `EntrantSchedule` to one, so that `link_families` can add households, spouses and parents. One case joins live births with a death: the survivor is widowed once.
- `reserved_real_ids` has no default: pass every id of the source file, or `()` if nobody was left out. A function or class that hands it on has no default either.

**Added on 25 December:** an empty tuple of carried columns stops today with a bare `IndexError` in `joint_run.py`. It means that nothing is carried: let it through, or refuse it by name if the run can't do without. Say which in the docstring, with a test.
