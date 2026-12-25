# Births that keep widows widowed, and what a birth step owes its run

Faults 5, 7, 39 and 40; a count for 37. Two pull requests: everything with the refusal for 7, and then the rule for 7.

## 1. What it's for

The yearly loop carries only the birth step's frame forward. None of the three birth steps writes the year's marital result into it, so whoever loses a spouse is `married` again the next year. Girls born in the run never have children, and a run to 2100 doesn't say so.

## 2. What to build

Files: `open_population/live_fertility.py`, `open_population/newborn.py`, `baselines/fertility.py`, `docs/design/open_population.md`, their tests, and the new `open_population/marital_merge.py`.

### First pull request

**The merge (5).** `settle_marital_state(frame, context, marital) -> pd.DataFrame` in the new module:

1. An empty `marital.sim_years` leaves the frame as it is: `no_marital_transitions` returns that.
2. Otherwise take the rows of `context.year`. Their ids have to be exactly the frame's.
3. Write every column that both have, apart from `person_id` and `year`, keeping the frame's dtypes. A marital column that only the result has is refused by name.

It runs **first** in `LiveRosterFertility.__call__`, `NewbornPacketStep.__call__` and `AsfrFertilityStep.__call__`, before anybody is asked about a birth, and what follows sees only its frame. After the children are added it's too late: the ids no longer match, and the run stops in every year with a birth. It goes inside `LiveRosterFertility`, not around it, because #703 refuses births from a wrapper. Writing twice changes nothing, so `ExitAwareMaritalStep.adopting`, `adopt_marital_state` and `marital_reader` may stay.

**The refusal (7),** in `LiveRosterFertility`. When a girl is born in year y, and y + 15 (`FERTILITY_AGE_LO`) isn't after the run's last year, raise `LATER_GENERATION_UNDEFINED` with y, the year in which she turns 15, and the last year. The last year is `context.year + registry.n_periods − context.period_index`. A run from 2024 to 2039 never meets it. A marked woman of 15 to 49 already in the frame raises the same.

**The father who died (39),** in `newborn.py`. A new reason `UNLINKED_PARTNER_DIED = "partner_died_in_birth_year"`, if the mother's `widowhood_year` is the birth year and `late_spouse_person_id` is known. That id goes into a new column `deceased_parent_person_id`, which joins `_NEW_COLUMNS` in `live_fertility.py` and `_ROSTER_LINKS` in `newborn.py`; otherwise the birth step refuses it. **Don't** link him as second parent: the design note (§7) wants a linked parent to be on the roster. A child can draw on the record of a parent who has died (20 CFR 404.350(a)), so somebody has to be able to find him.

**Words (40).** In the design note's §5.4, "leaves every death draw unchanged" gets: "for people of the opening roster and for scheduled arrivals. A newborn's later draws hang on its place in the list of ids, so they move when somebody else is born, arrives or leaves. No average is wrong. Compare two runs person by person without the newborns."

**A count (37).** `LiveRosterFertility.entry_year_log` gets, by year, the women who arrived this year and were asked, and their expected births, by weight. No rule changes: see part 6.

### Second pull request, at once after the first: the rule for 7

**At the first age of the fertility table, 15, a girl born in the run joins with a parity of 0** (the owner's ruling). The packet gives her that parity already. In the year in which she turns 15, `LiveRosterFertility` clears her marker `out_of_domain_fertility`, and no other, and asks her like everybody else. (The ASFR step never read it.) `LATER_GENERATION_UNDEFINED` then covers only a table that can't take her: her birth decade isn't in the fit, and the `BirthDecadeRule` isn't `continue_from`. `zero_outside_fit` would leave her childless without a word. The design note's §3.6 gets the rule. Still open: the chances for decades outside the fit, and who checks later generations, since both gates end before anybody turns 15.

## 3. What it refuses

On the module's errors: `MARITAL_STATE_INCOMPLETE` (ids that differ, a person twice, a year missing), `MARITAL_COLUMN_UNKNOWN`, `LATER_GENERATION_UNDEFINED`.

## 4. Tests, before the code

By hand, each through the real loop:

| Case | Today | Right |
|---|---|---|
| 1. A couple; he dies in 2025; the run goes to 2028; no births | `married` in all four years, widowed again in each | widowed once, 2025; `widowhood_year` 2025 in every later frame |
| 2. As 1, and she has a child in 2025, for each of the three steps | the same | widowed, and the child is there |
| 3. As 2, for the child's row | reason `unpartnered_mother` | `partner_died_in_birth_year`, his id in `deceased_parent_person_id`, second parent missing |
| 4. He emigrates in 2025 and she has a child | `partner_outside_roster` | the same: she isn't widowed |
| 5. A woman of 24 in 2024; every woman has one daughter at 25; to 2100 | one birth | stops in 2025: 2040, 2100 |
| 6. As 5, to 2039 | one birth | one birth, no stop |
| 7. As 5, to 2040 | one birth | stops |
| 5 to 7 with the rule | – | 2025, 2050, 2075 and 2100; one birth; one birth |
| 5 with the rule and `zero_outside_fit` | one birth | stops in 2025 |
| Girl of 14 in 2024, one daughter each at 15, to 2060, with the rule | one birth | 2025, 2040, 2055 |
| 8. 1,000 women of 29 arrive in 2026, chance 0.1 | 100 births | 100 births, and the log says 1,000 women and 100 births |

Properties:

- Any number of couples, deaths fixed: each survivor has exactly one widowhood year, and it equals the year of the death.
- The merge changes no id, no weight, no order and no column that isn't marital; twice gives the same as once.
- A closed run with `adopt_marital_state` in the slot gives the same frames as `LiveRosterFertility` with chances of 0, marital columns included.
- If nobody's marriage changes, no birth draw moves.

Independent check: work out each survivor's state from the event ledger alone (deaths by year and the opening links), without the marital step, for all years.

| Fault to plant | Test that catches it |
|---|---|
| merge after the children are added | case 2 (the run stops) |
| the ASFR step left out | case 2, third step |
| the widow's link kept | case 1, `spouse_person_id` |
| the refusal, or the rule, takes 14 or 16 for 15 | cases 6 and 7, and the girl of 14 |
| the late father linked as second parent | case 3 |

## 5. How finished runs keep their numbers

No finished run has births. The closed 2010 family uses `adopt_marital_state`, which stays. The M6 assembly joins the marriages itself (`engine/assembly.py:301-318`).

Expected to change: `tests/open_population/test_live_fertility.py`, `test_newborn.py` (603-645 fix today's reasons) and `tests/baselines/test_fertility.py`. Their `run_gate` calls name `reserved_real_ids=()` now, because `arrivals` takes the default away. **This group merges after the first pull request of `baselines`,** which mends a stand-in in `test_invented_smoke.py`, and before `arrivals`.

## 6. Who has to follow, and what stays open

- **#703:** every production run goes to 2100, so until the second pull request the refusal stops each one with live births, and its tests end before 2040. **#702** and **#703** each add case 1.
- **37:** arrivals are here for half their first year, so 50 births would be right for case 8. But whoever leaves has no birth in the last year, and with as many leaving as arriving 100 is right. The design has to choose for both sides at once.
- In `from_2024/`, births come after `copy_marriage`, in one function.

**How to work.** The briefs' `README.md` holds, except that this page names existing files that change.

## Added on 24 December, after the pages were finished

A later check found nine more differences. `repair-nine-more.md`, beside this file, explains each, with a case, the source, the smallest repair and the test. These belong to you, and they count like the items above:

- **G:** `AsfrFertilityStep` takes a word without a default, `rates_by="age_at_birth"` or `"age_reached"`. For the first it uses the mean of the rates at the age before and the age reached. `LiveRosterFertility` stays as it is: its own table already goes by the age reached. Look for every caller of the step.
- **H:** the log planned for 37 gets a second line: the women who left this year, and the births that they'd have had in half a year.
