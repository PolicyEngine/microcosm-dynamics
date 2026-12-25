# Arrivals: their families, their first year, and a run that knows its sources

Faults 10, 11, 18, 19, 38, 41 and 42.

## 1. What it's for

Immigrants lose their families, are never widowed, can miss their control, and can add too much to the population. A production run takes invented sources and forgets which totals it matched. No finished run has arrivals or emigration, so the defaults may change.

## 2. What to build

Files, all in `open_population/`: `harness.py`, `schedule.py`, `inflow_controls.py`, `exit_law.py`, `exits.py`, `relational.py`, `gates.py`, and their tests.

**Widowed by a recorded death (10), in `relational.py`.** `RecordedDeathMaritalStep(ledger=None)`, with `bind(ledger)`. A married row is widowed in this year if, and only if, the ledger has a `DEATH` for the linked spouse this year and the row itself is still here. Status, `widowhood_year`, `late_spouse_person_id`, the emptied link and `widowed_in_projection` as in `widowhood_marital_step`. A spouse who isn't here without a death (scheduled for later, abroad, outside the roster) widows nobody. `ExitAwareMaritalStep.bind` also binds an inner step that has `bind`. Leave `widowhood_marital_step` alone: the closed 2010 runs use it and #707 wraps it. Don't put scheduled ids into its `roster_ids`: a man whose wife is due in 2027 would be widowed in 2025.

**The marriage slot,** in `harness.py`. Today only a step of the exact type `ExitAwareMaritalStep` is bound (344, 382), and without emigration nothing refuses the old step beside arrivals. Now `_project` binds every marital step that has `bind`; an unbound one stops, `MARITAL_STEP_UNBOUND`. A run with scheduled entries takes `no_marital_transitions`, `RecordedDeathMaritalStep`, or an `ExitAwareMaritalStep` around one of them. Any other step is refused, `MARITAL_STEP_FOR_CLOSED_ROSTER`, unless the caller passes `marital_step_handles_arrivals=True`. After the births slot `_project` compares `marital_status` and `spouse_person_id` in the marriage step's result (unless it's empty) with the table: `MARITAL_RESULT_LOST`. Otherwise fault 5 comes back with any births step that doesn't call `settle_marital_state`.

**Families (11).** `inflow_schedule_builder` refuses donors with a column that it won't carry, among `marital_status`, `spouse_person_id`, `partner_person_id`, `parent_person_id`, `second_parent_person_id`, `household_id` and `parity`: `DONOR_FAMILY_DROPPED`. #699's `link_families` puts the families back and writes `provenance["families"]`.

**The donor's age (42).** New required argument `entry_age_as_of`. The one accepted value is `"december_31_before_arrival"`, as `engine/entrant_schedule.py:14-22` wants; anything else is `ENTRY_AGE_DATE_UNSTATED`. Donors of age −1 were born in the year of arrival. Set them aside before weights are scaled: the control for the others is `control × (1 − their share of the donors' weight)`, and the record keeps `infants_left_out_thousands` by year.

**Leaving in the first year (18, 19).**

- 19: the builder refuses an `entry_year_exit_share` above 0 beside a component with `arrival_exposure` below 1 and a control above 0: `NET_MIGRATION_OPEN`. The excess is C × e / (1 − e), for C counted at year-end and e the first-year chance of leaving. With `production=False`, the named argument `net_migration_open="accepted_for_a_test"` lets it through.
- 18: `AlignedExitLaw.annual_risk(survivors, context)` gives the scaled risk for a whole year, before the share is applied. The builder's record gains `entry_year_exit_by_donor`, by year. In each year with arrivals, `exits.py` hands the run's applied chances for people with `entry_year == year` to the harness, which compares by `donor_person_id`: more than 1e-6 apart is `ENTRY_YEAR_EXITS_DIFFER`. Chances above 0 without a record are `ENTRY_YEAR_EXITS_UNSTATED`.

**What a production run knows (38, 41, 11).**

- `prepare_scheduled_entries` and `_exact_builder` keep the schedule's `provenance`, and `OpenPopulationResult` gets `sources`: that record and the exit law's sources.
- `run_production` calls `require_frozen()` on the hazard, and refuses a schedule whose record is missing or says `production: False` (`SOURCES_NOT_FROZEN`), and one without `provenance["families"]` unless the caller passes `families="none"` (`FAMILIES_UNSTATED`).
- `reserved_real_ids` has no default any more, in `run_production`, `run_gate`, `_project` and `prepare_scheduled_entries` (`schedule.py:168`): `RESERVED_IDS_UNSTATED`. Pass every id of the source file, or `()` if nobody was left out. Whatever hands it on has no default either.
- For tests, `run_production(..., invented_sources=True)` skips the first check and gives `kind="rehearsal"`.

## 3. What it refuses

The codes above, on `OpenPopulationError`. Each names the year or column, never a person.

## 4. Tests, before the code

By hand:

| Case | Today | Right |
|---|---|---|
| 1. A couple arrives in 2026, he dies in 2027 | `married` in 2027 and 2028 | widowed once, 2027 |
| 2. A resident's wife is scheduled for 2027 | – | `married` in 2025 and 2026 |
| 3. Donors 11, 12 and 13 with spouse, parent, household and parity | four columns gone, no word | `DONOR_FAMILY_DROPPED` |
| 4. Survey of 2013: ages 0 (born that year) and 5 (had her birthday), shifted to −1 and 4, among ten donors of equal weight; control 100 thousand | `INVALID_INFLOW_DONOR` for the whole pool | nine donors with 90 thousand; 10 thousand infants in the record |
| 5. C 1,000 thousand at year-end, share 1, annual risk 0.02, outflow 200 | 1,020.41 scheduled, net 820.41 | refused: right is 800, the excess 1,000 × 0.02 / 0.98 = 20.41 |
| 6. As 5, all counted on arrival | net 800 | the same, no refusal |
| 7. The caller names 0.10, share 1: 1,111.11 scheduled; the law applies 0.20 | 888.89 stay | `ENTRY_YEAR_EXITS_DIFFER`: 0.10, 0.20 |
| 8. Keys 0 to 5, the run starts from 0 to 3 | the first newborn gets 4, somebody else's key | with `range(6)`: 6. Without a word: refused |
| 9. `widowhood_marital_step` beside arrivals, no emigration | runs, 10 comes back | `MARITAL_STEP_FOR_CLOSED_ROSTER` |
| 10. Every source marked `invented`, 2099 to 2100 | `kind="production"` | `SOURCES_NOT_FROZEN`; as a rehearsal it runs and says so |

Properties:

- Couples of residents and arrivals, deaths fixed: every survivor is widowed in the year of the death, once; if both die, nobody is.
- For opening couples in a closed roster, `RecordedDeathMaritalStep` and `widowhood_marital_step` give the same frames.
- At share 0 no id, weight or draw changes.
- A births step that returns its frame unchanged, in a year in which a spouse dies: `MARITAL_RESULT_LOST`.
- For people who leave singly, `annual_risk` with share 1 equals `__call__`; for share 0.5, 1 − (1 − risk)^0.5 does. Households that leave together get their mean after the share (`exit_law.py:725`): there it gives each person's own risk, and 18 compares applied chances only.
- With everybody counted on arrival, scheduled weight plus infants equals the control.

Independent check: a five-year run's population from the event ledger equals control + births − deaths − outflow, by year.

| Fault to plant | Test that catches it |
|---|---|
| widowed by absence | case 2 |
| the emigrant's spouse widowed | property 1 with one emigrant |
| infants dropped, control unchanged | case 4 (100 instead of 90) |
| the share applied twice | case 7 at share 0.5 |
| record lost in `_exact_builder` | case 10 with a frozen schedule |

## 5. How finished runs keep their numbers

`cola_track_a/adapters.py`, `engine/entrant_schedule.py` and `engine/loop.py` don't change. Expected to change: tests in `tests/open_population/` that call these functions without the new words. `test_live_fertility.py` and `test_newborn.py` belong to `births`, which writes the word there first, so this merges after it.

## 6. Who has to follow, and what stays open

- **#702, #703, #699, #700, `birth-gate-cells`, `population-gate-cells`, `from_2024/` and `joined_run_invented/`** break without the new words, #702 first: its first four hand cases have an excess of 25. The briefs of these pieces have them already, and this merges after them.
- **19 stays refused** until a fresh reader has read the notes to Table V.A2 and the design chooses: a higher exit target, or adding back deaths only.
- **Infants of the year of arrival** need a way in after the aging step.
- `from_2024/` and `joined_run_invented/` have marriage steps of their own: they have to name them before arrivals join, and emigration stops there by name.

**How to work.** `repair-README.md` holds, except that this page names existing files that change.

## Added on 24 December, after the pages were finished

A later check found nine more differences. `repair-nine-more.md` explains each, with a case, the source, the smallest repair and the test. These belong to you, and they count like the items above:

- **F:** after a restart, `reserved_real_ids` holds every number that the first run ever gave out. One sentence in the refusal and in the note, and the case of the two children with number 3 as a test.
- **A stays out:** a run that is saved and continued becomes a piece of its own.

## How to stand on a piece that isn't on the main branch yet

Start `build/repair-arrivals` from `build/repair-births`, which stands on `build/repair-baselines`. The pull request goes against `master` as a draft, so it shows their changes too: say in its first lines which commits belong to it. If one of those branches gets new commits while you work, merge them and run your tests again.
