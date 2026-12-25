# Factors for claims, awards, widows and couples

Faults 13, 14, 15, 24 and 6 (the factor), and a lock on 27 to 31.

## 1. What it's for

The benefit code of the 2010 tests has five rules that the law doesn't have. Finished runs keep it; new runs need the right rules under names of their own: a corrected run beside the 2010 tests, and `from_2024/` as soon as careers and awards join. New files only.

## 2. What to build

**`src/populace_dynamics/benefit_rules.py`:** pure functions on months of age, amounts and an `SSAParameters`. Months of age count from the birthday (744 is 62, 840 is 70). They return exact `Fraction`s; the caller rounds.

- `retired_factor(claim_months, *, at_fra, birth_year, params)` **(6).** 1 if `at_fra` or `claim_months` equals the person's full retirement age (FRA). Otherwise the reduction of 42 U.S.C. 402(q)(1), or the credits of 402(w) to age 70 (the rule of `ss/statutory_delayed_credit.py`, which itself returns a float), never the 48-month cap.
- `disabled_after_claim_factor(claim_months, award_months, *, birth_year, params)` **(13).** Somebody who claimed early and then gets a disability award keeps the cut for the months between: 5/9 of a percent for each of the first 36, 5/12 for each further one (402(q)(2)). After the benefit converts at FRA the same months count, because months on disability drop out of the reduction period (402(q)(7), 20 CFR 404.412(a)(6)). Without an earlier claim: 1.
- `unclaimed_death_factor(death_months, *, birth_year, params)` **(15).** A widow gets what the worker "would upon application have received" (402(e)(2)(C)): 1 before FRA, and from FRA on the credits for each month "up to but not including the month of death" (20 CFR 404.313(e)(1)), at most to 840. If only the year of death is known: the birthday month, with the label `DEATH_AT_BIRTHDAY_MONTH`.
- `survivor_span(birth_year, params)` **(24).** Months from 60 to the widow's own FRA, which goes by the year in which she turns 60 (416(l), 20 CFR 404.409(b)): 72 for births from 1945 to 1956, then 74, 76, 78, 80, 82, and 84 from 1962 on. `fra68_track/reform.py:477-503` has it; import that. The largest cut stays 28.5 percent.
- `spouse_excess(worker_pia, own_pia, own_paid, own_paid_without_credits, months_early, params)` **(14).** Her benefit as a spouse falls by the old-age benefit that she really gets, credits included (402(k)(3)(A)):

  `max(0, max(0, worker_pia/2 − own_pia) × (1 − cut) − (own_paid − own_paid_without_credits))`, with the spouse's cut of 402(q)(1): 25/36 of a percent for 36 months, then 5/12.

**`src/populace_dynamics/current_benefits.py`:** `CurrentCalculator`, a subclass of `_Calculator` (`cola_track_a/benefits.py`), and `current_benefit_rows(...)` beside `reference_benefit_rows`, with the same columns and a `rules` entry in its counters. It overrides `worker_record`, `_di_record`, `deceased_record`, `_spouse_excess`, `_widow_excess`, `_history` and `_level`:

- It takes months from `claim_age_months` and `claim_at_fra` (group `claiming`). Without these columns it refuses. The award month is 12 × (award year − birth year). For somebody who claimed before the start, the month is 12 × the age at the claim, with the label `CLAIM_AT_BIRTHDAY_MONTH` and a count.
- Pay comes as `Career` objects (group `careers-and-pay`), never as `TrackACohort.careers`: `_history` raises `CAREER_WITHOUT_RULE`, and `_level` takes the `Career` and the law's computation years, not the fixed 35. Who has a `NoCareer` gets no row and is counted by its reason; a spouse's extra beside an unknown own benefit isn't paid either.
- The rows carry `source_person_id` if the start table has it. A start table with `support_clone_index` and without `source_person_id` is refused: `SOURCE_PERSON_MISSING`.
- The spouse's rule works year by year on the raised amounts and rounds down to the dime.

## 3. What it refuses

`BenefitRuleError(ValueError)` with a `code`: `CLAIM_MONTH_MISSING` (for claims that the run itself made), `AWARD_BEFORE_62` for a claim that comes first, `DEATH_BEFORE_62` (that's another PIA), `MONTHS_NOT_WHOLE`, `CAREER_WITHOUT_RULE`, `SOURCE_PERSON_MISSING`, and `OWN_PAID_BELOW_BASE` if the credits would be negative.

## 4. Tests, before the code

By hand, on a PIA of $2,000 unless noted:

| Case | Today | Right |
|---|---|---|
| 1. Claims at 62, award at 63, 64, 65; FRA 67 | 2,000 each | 1,866.67; 1,733.33; 1,600.00, also after FRA |
| 2. His 2,000 at 67; her 900 at 70 (1,116), both born 1960 | couple 3,216 | no extra: 3,116 |
| 3. His 2,400 at 66; her 1,000 at 68 (1,160), both born 1950 | 3,760 | extra 40: 3,600 |
| 4. Half of his is 1,000, her own 600; both 59 months early; hers pays 523.90 with credits, 422.50 without | 261.60 | 160.27; `gross_benefits` gives 160.20 after its dimes |
| 5. Born 1955 (FRA 794), dies unclaimed at 828 | factor 1 | 34 months: 92/75 = 1.2267. His widow gets 2,894.57 where 2,359.70 came out |
| 6. Born 1956 (FRA 796), the same age | 2,000 | 2,426.67 |
| 7. Widow born 1950, claims at 60, 63, 66 | 1,430.00; 1,674.29; 1,918.57 | 1,430.00; 1,715.00; 2,000.00 |
| 8. Widow born 1959, claims at 66; born 1962, at 66 | 1,918.57 both | 1,956.15; 1,918.57 |
| 9. Born 1960, claims at FRA | 0.9333 | 1 |
| 10. In payment at the start, claimed at 63, FRA 66; no month | 0.80 | 0.80, `CLAIM_AT_BIRTHDAY_MONTH` |

Properties:

- `disabled_after_claim_factor` lies between `retired_factor(claim_months)` and 1, and falls with every month that the award comes later.
- When both claim at FRA, a couple gets his benefit plus the larger of hers and half of his PIA.
- `survivor_span` agrees with `fra_months(birth year − 2) − 720` for births from 1912 to 1974.
- For somebody who claims in the birthday month, before FRA, without award, spouse or late death, `current_benefit_rows` and `reference_benefit_rows` give the same row.

**Independent check:** 300 drawn couples and widows through `track_b/gross_benefits.py`. Every difference is under a dime a person.

| Fault to plant | Test that catches it |
|---|---|
| all 60 months count after an award at 64 | case 1 |
| only the PIA is taken off half of his | cases 2 and 3 |
| credits stop at the death year's January, or count the month of death | case 5 (34, not 33 or 35) |
| the span from the birth year itself, not the year she turns 60 | case 8, born 1959 |
| 48-month cap | an own case: born 1940, unclaimed at 840, 54 months |

## 5. How finished runs keep their numbers

Nothing that exists changes. `tests/acola_track/test_unchanged.py` holds the hashes of `scenario_benefits.py`, both config files and `fra68_track/reform.py`, and `household.py`, `claiming.py`, `ss/benefits.py` and `ss/params.py` are sealed.

Two locks in `tests/test_old_benefit_rules.py`. They read names and attributes in the syntax trees of `src/` and `scripts/`, not only import lines:

- `reference_benefit_rows`, `_Calculator`, `spouse_excess_path`, `widow_benefit_path`, `spouse_scenario_paths` and `widow_scenario_paths`: today's users only, that is the 2010 family, `scenario_benefits.py`, `group_breakdowns/cola.py`, `scripts/acola_mechanism_l_equivalence.py` and `scripts/d1408_projection.py`. `current_benefits.py` and `baselines/labelled_run.py` (`projection-mortality-entry`) may use the first two.
- **`household.py` (14, 24 and 27 to 31):** `scripts/replication_r7_sharing.py`, `scripts/build_aux_benefit_examples.py`, and `survivor_months_early` with a span of its own. Everything else fails with "family payments go through track_b/gross_benefits.py". That module starts the spouse's extra on its own date, keeps the widow's own claim apart, and takes one record at a time.

## 6. Who has to follow, and what stays open

- `projection-mortality-entry` keeps `reference_benefit_rows`: its people start in 2008 and 2010, too early for the new claiming step.
- `from_2024/` can call these functions directly: 13 when awards join, 15 when careers join. It has 24 by itself.
- The award year stands for the month of entitlement, which is often earlier.
- Credits earned in the year of filing are paid only from the next January, except at 70 (20 CFR 404.313(c)(3)). `retired_factor` gives them at once: up to 7.3 percent of the PIA too much until then.

**How to work.** The briefs' `README.md` holds: new files only. The module of pure functions can start at once; the calculator waits for `career_coverage.py` and `claiming_by_month.py`.

## Added on 24 December, after the pages were finished

A later check found nine more differences. `repair-nine-more.md`, beside this file, explains each, with a case, the source, the smallest repair and the test. These belong to you, and they count like the items above:

- **B:** `current_benefits.py` takes a function that says yes, no or unknown for a person, a month and a test of insured status. No: no benefit, for the worker and for whoever depends on the record. Unknown: no amount, and counted. It has no default. In the functions' pull request, build its interface and the survivor's rule; the calculator uses it.
- **D:** a disability award and a death before 62 use the right number of years, 42 U.S.C. 415(b)(2)(A). `ss.statutory_aime.aime` takes `disability_year` and `death_year`. Tests: the table of nineteen and eighteen years, $3,457.80 where $2,610.40 came out.
- Both belong to the calculator, your second pull request, unless a function for them fits into the first. Write into `later.md` what the second needs.
