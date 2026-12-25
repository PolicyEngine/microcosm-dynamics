# Who is outside the disability model, and three checks around it

Faults 9, 36 and 55, and the check that the repair of 2 needs.

## 1. What it's for

The disability step gives awards to immigrants and to people born in the run, although nobody has said that its rates describe them. When such a person's benefit converts, the claiming wrapper stops the run years later. And three calls accept inputs that don't fit together. The projection from 2024 needs this before arrivals or awards join.

## 2. What to build

Files: `engine/di_entitlement.py`, `engine/entrant_domains.py`, `tests/test_entrant_domains.py`, one line of `tests/test_m6_engine_di_entitlement.py`, and the new `tests/test_di_entitlement_domains.py`.

**One function says who is outside (9).** In `entrant_domains.py`:

`outside_process(frame, process) -> np.ndarray` for `"disability"`, `"claiming"` and `"earnings"`. A row is outside if its entry kind is `ENTRY_KIND_IMMIGRANT` or `ENTRY_KIND_BIRTH`, **or** its marker `out_of_domain_<process>` is true, or it's a synthetic row without an entry kind (somebody born in the run, on whom `entrant_mask` raises). A marker of false admits nobody: the newborn packet writes false onto every row that's already there, immigrants included (`open_population/newborn.py:610-616`). A frame without these columns has nobody outside. **For `"fertility"` and `"marital"` it raises:** those steps ask arrivals and newborns by rules of their own (`births`, `arrivals`).

`excluded_disability_ids` and `excluded_claiming_ids` read this function when they're called without `entry_kinds`. The argument stays, because `entrant-histories` uses it, and `excluded_fertility_ids` stays as it is.

**`EntrantClaimingAdapter`** holds out both kinds by default. It gives held-out people a default in every column that the claiming step wrote. Whoever converts at FRA passes through with `claimed` true and the year of the conversion, and keeps both in later years; today that stops the run.

**The disability step** (`apply_di_entitlement`):

- `exposed` loses everybody outside. Rates aren't raised for it (the owner's ruling). They are awards per resident outside the rolls (`di_entitlement_rates.py:8-17`), so total awards fall short, and the run has to say by whom.
- New argument `outside_log`, a mapping by year like `death_log`: for each `start_age` and sex, `people` and `weight` of those who would have been exposed. A second call in one year adds rows and never replaces any. **If somebody would have been exposed and no log is given, the step stops:** `OUTSIDE_LOG_MISSING`.
- An entrant who arrives with `di_entitled` true keeps recovering, converting and dying as today.

**Weights (55),** in `apply_di_aware_mortality`: if the population model has a `weight_column` (as `DifferentialMortality` does) and the step nets by cell, the two names have to be equal. Otherwise `MORTALITY_WEIGHTS_DIFFER`.

**Ages (for 2),** in the same place and only in the death mode "multiplier": the model's word `age_footing` (its own, else that of its `baseline`, else `"exact"`) has to equal `rates.provenance.get("population_reference_age", "exact")`. Otherwise `AGE_FOOTINGS_DIFFER`. The group `baselines` writes both words. Without them everything is `"exact"`, which is what the 2008 class and the loader mean, so this check can land first.

**The stock table (36),** `di_stock_flow`: `death_log` loses its default, and a caller without one passes `None` by name. New optional `emigrants`, by year. With it, an entitled person who left counts in `emigrations`, not in `deaths`. The columns `emigrations` and `emigrations_weighted` exist **only** if `emigrants` is given.

## 3. What it refuses

The three codes above, on `DIDomainError(ValueError)`; an unknown process; a marker that isn't true, false or missing; somebody who is in the death log and among the emigrants of one year.

## 4. Tests, before the code

By hand:

| Case | Today | Right |
|---|---|---|
| 1. 1,000 immigrants of 40 enter in 2026; award rate 1.5 percent | 15 awards expected | 0, and the log has age 40, 1,000 people |
| 2. 1,500 immigrants of 58 enter in 2025, own award rates, to 2033 | 110 on disability by 2032, then `ValueError` in 2033 | no award, no stop; each year's log holds those still alive |
| 3. A girl born in 2025, awards made certain, in 2044 | an award at 19 | none, logged at 18 (her age at the start of the year) |
| 4. An immigrant arrives, then a resident has a child (the packet sets the immigrant's marker to false) | an award | none |
| 5. Women of 80, as many in each group, chance 0.05: weight 500 at risk 2.5, weight 2,500 at risk 1. The model counts heads, the step counts weight | 107.1 deaths, and the log calls that the population's | `MORTALITY_WEIGHTS_DIFFER`. With weight in both: 150.0 |
| 6. One entitled worker of weight 100 emigrates in 2026 | 1 death, 100 | 0 deaths, 1 emigrant, 100 |
| 7. A model on `"last_birthday"` beside the loader's rates | 3 to 5 percent too many disabled deaths | `AGE_FOOTINGS_DIFFER` |
| 8. An immigrant arrives on disability and reaches FRA in 2030, with the claiming adapter | `ValueError` | converts, `claimed`, 2030, in 2031 too |

By hand for 5: the cell has 3,000 × 0.05 = 150 deaths. Counting heads, the chances are 0.05 × 2 × 2.5 / 3.5 = 0.0714 and 0.0286, so 500 × 0.0714 + 2,500 × 0.0286 = 107.1.

Properties:

- **A closed roster gives the same bytes as before,** draws included, with the person-keyed registry and without it.
- Adding immigrants to a roster changes no resident's award, recovery or conversion.
- People exposed now plus people outside, by age, equal the exposed people of the old step.
- `outside_process` doesn't change when rows are shuffled.

Independent check: count people of 18 and over under full retirement age with an entry kind, from the frames of a five-year run, without calling the module; it equals the log.

| Fault to plant | Test that catches it |
|---|---|
| marker alone decides | cases 1 and 4 |
| entry kind alone decides, immigrants only | case 3 |
| the log counts everybody outside, children too | the independent check |
| weights compared only if both are given | case 5 with `None` in the model |
| an emigrant in both columns | case 6 |

## 5. How finished runs keep their numbers

Everybody in the 2010 family is an opening member, and so is everybody in the disability check. Their frames have no entry kind and no marker, so nobody is outside, no log is asked for, and no draw moves. Every caller of `di_stock_flow` in `src/` and `scripts/` names its log; in `tests/test_m6_engine_di_entitlement.py`, line 1272 gets `death_log=None`.

Don't add a key to `DIEntitlementSpec.as_dict()`, a column to `MORTALITY_CELL_LOG_COLUMNS`, or a word to a provenance text: the group replays compare all of them.

Must pass untouched: `tests/test_di_entitlement_validation_oracle.py`, `tests/test_di_entitlement_inputs.py`, `tests/cola_track_a/`, `tests/fra68_track/`, `tests/acola_track/`, `tests/track_a_v2/`. The tests in `tests/mortality_ses/` that build a `RelativeRiskSpec` belong to `small-refusals`; leave that folder alone.

## 6. Who has to follow, and what stays open

- **`insured-awards`** calls this step on the whole frame, so it needs a log; **`entrant-histories`** and **`joined_run_invented/steps.py`** follow too.
- **`claiming`** uses `outside_process`, so this group merges first.
- **When does somebody come in?** The design note leaves it to a later milestone (§3.6, OP8(a)). Until then the share outside grows every year. By the 2040s the log may well hold most people of 20 to 40 in some cells, so whoever publishes disability numbers has to print it beside them.

**How to work.** The briefs' `README.md` holds, except that this page names existing files that change. Read `weight_column` in `mortality_ses/` and don't edit it.

## Added on 25 December: a way in, for later

`outside_process(frame, process)` reads one more column, `admitted_<process>`, if the frame has it: true lets the row in, although its kind of entry or a lost kind would leave it out. Without the column nothing changes, and nobody fills it yet. A later rule decides who is let in and when, and names its source.

- `admitted_<process>` true beside the marker `out_of_domain_<process>` true is a contradiction: refuse it by name.
- A missing value on a newcomer's row is refused by name. On anybody else's row it means nothing.
- The three words are for `"disability"`, `"claiming"` and `"earnings"`.
- Tests: an immigrant with `admitted_claiming` true is asked about a claim and still isn't asked about an award; the frame without the column gives today's answers, row by row; both refusals. Plant one fault: true read as if it admitted to every process.

Whoever checks this group makes the change if it isn't there yet.
