# Death rates from the survey, counted from interview to interview

Faults 23, 54 and 57. **Last in the order:** no projection from 2024 on the Trustees' or CBO's tables needs it.

## 1. What it's for

The survey's death rates count the whole interview year as time at risk, although nobody was watched before the interview. So a true chance of 0.05 a year comes out as 0.03. People who died between two known years count as survivors, and nobody over 120 dies. The registered fit, the floors and the first estimates keep their numbers. This group builds the right count beside them, so that the next fit can use it. New files only, invented people only.

## 2. What to build

**`src/populace_dynamics/survey_exposure.py` (23, 57)**

`exposure(interviews, deaths, *, years, dates_source) -> ExposureTable`.

- `interviews`: a person, the date, the age on that day, a weight, and `next_planned`, the date of the next round for that person (missing after the last one).
- `deaths`: a person and either an exact year, a range of years, or "dead, year unknown".

A **stretch** runs from one interview to the next planned one.

1. **Seen again:** the whole time is at risk, without a death.
2. **Dead, year known:** the possible dates are the days of that year inside the stretch and after the interview. The death counts at their middle, and time at risk ends there. If no day of the year lies inside the stretch, he survived it.
3. **Dead within a range of years (57):** treat each year of the range as rule 2 treats a known one. The share of the range's days after the interview that lie in years reaching into the stretch counts as a death, at the middle of the days inside it. The rest counts as having survived the stretch.
4. **Dead, year unknown,** and **not seen again without a death on record:** the stretch is left out, and the table counts people and weight for each reason. It isn't survival.

Time is in days over 365.25, split at birthdays and at New Year, so that each piece has one age and one calendar year. The table holds `deaths`, `person_years` and the counts by age, sex and year. `chances(table, bands)` gives `1 − exp(−deaths / person_years)` by band. This is what `engine/refit.py:1113-1118` does with a rate.

**`src/populace_dynamics/banded_mortality.py` (54)**

`TopBandMortality(model)` wraps an `AgeSexMortalityModel` (`engine/steps.py`, sealed) and hands it ages of at most the last band's upper end. Everybody above gets the last band's chance. It passes `bands` on. The word `age_footing` (group `baselines`) isn't there, so the disability step treats it as it treats the model today.

## 3. What it refuses

`SurveyExposureError(ValueError)` with a `code`:

- `INTERVIEW_DATES_MISSING`: a year or a wave instead of a date. **Half a year is no substitute:** it's right for interviews at midyear only (0.0502), and with interviews on 1 October it gives 0.0340.
- `DATES_SOURCE_MISSING`, `STRETCH_BACKWARDS`, `DEATH_BEFORE_INTERVIEW` (dead in an earlier year than an interview), `PERSON_TWICE`.
- `chances`: a band without time at risk.

## 4. Tests, before the code

By hand, 1,000 people with a chance of 0.05 a year unless noted:

| Case | Today | Right |
|---|---|---|
| 1. Interviews on 1 July 1990 and 1991: 950 seen again, 50 dead | 0.0253: the deaths of July to December over a whole year | 50 / (950 + 25) = 0.05128, chance 0.0500 |
| 2. Two-year gap: 902.5 seen again, 97.5 dead | 0.0376 | 97.5 / (1,805 + 97.5) = 0.05125, chance 0.0500 |
| 3. Seen on 1 July 2007, due on 1 July 2009, dead "2007 to 2009" | survivor | 1 death, at about 1 July 2008: he was due in 2009 and didn't come |
| 3b. The same, dead "2007 to 2012" | survivor | 915 of 2,011 days: 0.455 of a death |
| 4. As 3, dead "year unknown" | survivor | left out, counted |
| 5. Not seen again, no record of a death | – | left out, counted |
| 6. Seen on 1 March 2015, dead in 2015 | – | possible days 1 March to 31 December, middle 1 August |
| 7. A last band of 85 to 120 with 0.18; people of 120, 121 and 135 | 0.18, 0, 0 | 0.18 each |

Properties:

- **Drawn lives:** 6,000 people, a constant chance of 0.05, waves every year to 1997 and every second year after, all interviews on 1 January, on 1 July, on 1 October, or spread from March to November. Each gives 0.05 within four standard errors. (Today: 0.0499, 0.0303, and lower.)
- Time at risk plus time left out adds up to the time between the planned rounds.
- Splitting at birthdays or New Year changes no total.
- Shuffling the rows changes nothing.

**Independent check:** `lifelines` isn't installed, so write the likelihood for a constant hazard directly, one term for each stretch (survived, died within days a to b), maximize it over a grid, and compare with `chances` for case 1 and a drawn sample.

| Fault to plant | Test that catches it |
|---|---|
| the interview year counts whole | case 1 |
| time at risk of the dead runs to the next round | case 2 (a rate of 0.0488) |
| a range counts as survival, or by its days before the next date | cases 3 and 3b |
| people who drop out count as survivors | case 5 and the second property |
| ages above the band dropped | case 7 |

## 5. How finished runs keep their numbers

Nothing that exists changes. `scripts/build_mortality_floors.py` has its hash in `tests/estimates/test_coordinator.py:1590`, and `harness/m6_cells.py` and `engine/steps.py` are sealed. These go on with today's count: the survey death rates and by them the 80-to-85 row of the Mermin replication and the second milestone's outlays, the fit of the M6 gate, its floors v1 to v4, the first estimates, and gate 2, candidates 1 to 5.

So that no new fit takes the old count, `tests/test_old_survey_deaths.py` reads names and attributes in the syntax trees of `src/` and `scripts/` and lists who uses `build_exposure_slices` (`scripts/build_mortality_floors.py`, `registered_m6_inputs.py`, `run_gate2_candidate1.py` to `4.py`) and `mortality_slices` of `harness/m6_cells.py` (`harness/m6_inputs.py`, `scripts/build_m6_holdout_floors.py`, `_v2.py` and `_v3.py`). A new name fails with "use the exact days".

Must pass untouched: `tests/test_mortality_floors.py`, `tests/test_gate_m6_floors*.py`, `tests/test_registered_m6_inputs*.py`.

## 6. What stays open

- **Where the interview dates come from.** We found no reader for them in `src/populace_dynamics/data/`. Whoever may work with the survey's files has to say whether a staged file holds them. Until then nothing real can run through this.
- **Truth and fit have to be counted alike.** Today's held-out cells have two-year gaps only and the fit has both kinds, so the same true chance comes out about 20 percent lower in the fit. A new fit therefore needs a new, registered version of the floors, if the owner of the gate wants one.
- People who drop out may die more often than those who stay. Leaving their last stretch out doesn't settle that.
- `mortality_ses/` and the Trustees' chances aren't touched.

**How to work.** The briefs' `README.md` holds: new files only. A builder needs no survey file, and may not ask for one.
