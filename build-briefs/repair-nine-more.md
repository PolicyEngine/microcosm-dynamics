# Nine more differences: what each one is

24 December 2026, on the code of 23 December. The whole-run cases list nine differences, A to I, that nobody had run. I followed each through the code and ran eight small scripts on invented people. Paths are under `src/populace_dynamics/` unless they start with `tests/`, `scripts/` or `docs/`. "Fault 38" and the like are the numbers of the seam audit. PIA is the full monthly benefit at full retirement age.

**All nine are there. Two are P1 (B and D), seven are P2.** Three belong to a fault of the 58: F to 38, H to 37, I to 16. **G holds for one of the two birth steps only, and its test feeds the other one.** E is a refusal that the code names itself, so no amount is wrong.

| | Level | Difference | Of the 58 | Whom it hits | Repair group | Finished runs |
|---|---|---|---|---|---|---|
| A | P2 | A restarted run gets the first years' random numbers again | new | Everybody in a run that's stopped and started again | `arrivals`, as a piece of its own | none restarts |
| B | P1 | People who aren't insured claim, and are paid | new | Workers with fewer than 40 quarters, and their spouses and survivors | `benefit-rules`; who is asked: `claiming` | 2010 family, first estimates, R7, cost ordering, Mermin, M2 |
| C | P2 | Pay before 22 is left out | new | Insured people with fewer than 35 good years after 22 | `careers-and-pay` | the same, each by its own code |
| D | P1 | 35 years count for the disabled and for early deaths | new | Workers disabled or dead before 62, above all before 55, and their families | `benefit-rules` | 2010 family |
| E | P2 | A person with benefits on two records is refused | new; beside 28 and 48 | Widows who marry again after 60, or are widowed twice; children of two insured parents | `track-b` | none |
| F | P2 | A restart gives a number out twice | **38**, across a restart | A newborn, if the last-born have died or left | `arrivals`, with 38 | none restarts |
| G | P2 | Published birth rates are used half a year too early | new; the twin of 2 | Mothers' ages in runs that use `AsfrFertilityStep` | `births` | none has births |
| H | P2 | Women who leave have no births in that year | the other half of **37** | The year's count of births, not the people left | `births`, with 37 | none has departures |
| I | P2 | $0 received reads as no beneficiary | the far end of **16** (and 8) | People of 62 to 66 whose whole benefit was withheld | `starting-stock` | none; the 2010 opening has a twin |

**"2010 family"** means the COLA test, FRA 68, A-COLA, their second version and the group runs of the first two.

## P1

### B. People who aren't insured claim, and are paid

- **Case:** born in 1963, average pay from 1985 to 1993 and none after, so 36 quarters. Claims at 67 in 2030 and gets $15,467 a year. Right: $0. If he dies at 67 before he claims, his widow of 67 gets the same $15,467. Right: $0. (`s3`, invented wages and increases)
- **Why:** `engine/claiming.py:50-85` asks everybody who hasn't claimed. `worker_record` (`cola_track_a/benefits.py:333`) asks only whether somebody has claimed, and `deceased_record` (`:378`) asks nothing.
- **Source:** 42 U.S.C. 402(a)(1), 402(e)(1) and 414(a). Everybody born in 1929 or later needs 40 quarters at 62.
- **In a projection:** nine years at average pay give 47 percent of a full career's PIA, so it isn't small change. Among 1,500 drawn careers 10 percent aren't insured, and paying them adds 2.4 percent to the sum of all PIAs (`s8`; the careers are invented, so that's no estimate for the country). Part of it falls away where the person would get a spouse's or widow's benefit anyway.
- **Known in part:** `docs/design/track-a-assembly.md:242` names it as a gap of the 2010 tests. The first estimates' report doesn't. The pieces `monthly-claiming`, `insured-career` and `insured-awards` ask who is insured before a claim or an award. **Nobody asks in the benefit code that new runs will use,** and nobody asks for survivors.
- **Smallest repair:** `current_benefits.py` takes a function that says yes, no or unknown for a person, a month and a test. No: no benefit. Unknown: no amount, and counted. It goes into `worker_record` and `deceased_record`, so a spouse's and a widow's part follow. The old code keeps its bytes.
- **Test:** cases 2.8 and 3.8. Ten years at average pay: PIA $2,835.50. Nine years: no row, where $2,717.40 came out. Add a widow of the nine-year worker who dies at 67: none. One who dies at 45 needs only 23 quarters, so his 36 are enough: she's paid.
- **Settle C first,** or the test turns insured people away.

### D. 35 years count for the disabled and for early deaths

- **Case:** born in 1990, average pay from 2012, disabled in 2035 at 45. The code's PIA is $2,610.40. Right: $3,457.80, over 19 years. A worker who dies then: the same two numbers, over 18 years. With five empty years at the start, $2,258.10 instead of $3,327.90 (disabled). All as case 3.10 has it.
- **Why:** `approximate_pia` (`cola_track_a/benefits.py:159-201`) divides by 35 years for every award and every death before 62.
- **Source:** 42 U.S.C. 415(b)(2)(A): the years after 21, less a fifth but at most five for disability, less five at death.
- **In a projection,** on average pay from 22 on:

| Age at the award or death | 30 | 35 | 40 | 45 | 50 | 55 | 60 |
|---|---|---|---|---|---|---|---|
| PIA too low by, percent | 55 | 45 | 35 | 24 | 14 | 4 | 0 |

- It lasts for life, through 62 and 67, and passes to spouses and survivors. People who were on disability at the start keep their observed amount, so it hits new awards only.
- **Known in part:** the docstring and `track-a-assembly.md:202` say it understates short careers and is "a weight, never a ratio". That's fair for the 2010 tests. It isn't for a run that reports dollars.
- **The right rule exists:** `min_benefit_track_m/rules.py:655-690` has both cases. The second version has the disability half in its mechanisms D and DS (`track_a_v2/benefits.py:35-56`), and the old rule in L and S and for all deaths.
- **Smallest repair:** `current_benefits.py` overrides `_level` and calls `ss.statutory_aime.aime(..., disability_year=)` or `(..., death_year=)`. A second reader asks for that too. Its builder needs the numbers above as a test.
- **Test:** case 3.10, all five people, through `current_benefit_rows` and not the bare formula.

## P2

### A. A restarted run gets the first years' random numbers again

- **Case:** 1,500 people, nobody dies, a first event with a chance of 0.1 a year. One run has 153, 146, 106 and 103 events. Stopped after two years and started again: 153, 146, **0 and 0** (`s1`). Whoever could have been hit by those numbers already was.
- **When people die or leave,** the places in the list move and the luck goes to others. No average is wrong then: 0.051 and 0.052 deaths for 0.05 put in, over 60 draws. But the third year repeats the first (correlation 0.96), so chance errors add up: the spread at the end is 1.5 times as wide (`s6`).
- **Why:** `engine/loop.py:216-217` counts periods from the start of each run, and `:263-266` numbers the people afresh. `engine/rng.py` says that a seed shouldn't repeat across years.
- **Not fault 1's second example:** that's a claim plan drawn twice. Not 40 either, though a restart has that effect on everybody.
- **The earnings law has it right:** `resume_p2_projection` (`engine/forward_earnings_p2_v1.py:1001-1056`) takes the periods done and the old places, and its specification has a test that plants this very fault (`docs/design/track_b_p2_spec.md:287`). Nothing does it for a whole run.
- **Smallest repair:** a new module, because the loop is sealed. A saved run holds the last frame, the periods done, everybody's place in the list and the next free number. Each step is wrapped so that it sees the old count, the old places and the old registry. I tried it (`s5`): 300 women, four years with deaths, births and events. The carried run gave the same frames as one run, to the last row. The plain restart shared 164 of 290 rows.
- **Until then:** say in `docs/design/open_population.md` that a run can't be continued. **It becomes P1 with the first run that somebody saves and goes on from.**

### C. Pay before 22 is left out

- **Case:** born in 1960, average pay from 18 to 37. Through `build_career` the PIA is $1,272.00; right: $1,441.20. From 18 to 27 only: $714.60, not $1,017.60, and 24 quarters are left of 40 (`s3`). Somebody with 44 years of pay loses nothing.
- **Why:** `estimates/career.py:1004` starts the career at 22, also when earlier pay is on record.
- **Source:** 42 U.S.C. 415(b)(2)(B)(ii) counts every year after 1950, and 414(a) counts quarters "whenever acquired".
- **In a projection:** among the drawn careers, 0.8 percent too little on average, 1.9 in the lowest fifth, and more than 5 percent for one insured person in 28. **If B's test counts quarters from these careers, 2 percent of insured people fail it.** That's why C goes first.
- **Known in part:** two design notes state the start at 22. But `docs/design/first_estimates_report.md:201` says "with no observation", and the code drops known years too.
- **Smallest repair,** in the new `career_coverage.py`: pay before 22 that's on record stays in, a year without a record is unknown, and the share that has to be covered still runs from 22 to 61. **The plan's `careers_with_origin(cohort)` can't do this alone:** the cohort's careers have lost those years. It needs the earnings panel too.
- **Test:** case 3.8, person F: 4,016.30, where 3,544.00 comes out. And the ten years above: 40 quarters.

### E. A person with benefits on two records is refused

- **Case:** C of case 4.6, with $1,430 a month as a widow and a wife's benefit on her second husband's record. The household is refused in every month from July 2038. With only the larger record handed in, everything comes out right: $1,430, and $2,058 from January 2040 (`s4`). A child of two dead parents is refused as well.
- **It's on purpose:** `track_b/gross_benefits.py:5728-5750` names the reason, the design note lists it, and three test files hold it. By 20 CFR 404.407(d) and (e) only one of the two is paid, as a rule the larger.
- **In a projection:** like 46, it stops the first household of this kind, and a total that needs that household can't be given.
- **Smallest repair:** a helper beside the module that works out each record alone, keeps the person on the record that pays more, and says which one it left out. If the family maximum binds on either record, refuse as today: dropping the person changes the others' shares, and I didn't work that out.
- **Test:** case 4.6b: C 1,430 from July 2038, B and C 2,058 from January 2040.

### F. A restart gives a number out twice

- **Case:** a child born in 2026 gets number 3. Mother and child are gone in 2027, the run is saved, and a child born in 2028 to another woman gets number 3 again. In the joined books number 3 has two mothers and two birth years (`s2`).
- **It's fault 38 across a restart:** the same line (`open_population/schedule.py:200`; in the bare loop `engine/loop.py:251-253`) and the same cure. With `reserved_real_ids=[1, 2, 3]` the child gets 4.
- **Rare:** it takes the highest numbers to be gone, and in a big population the last-born is nearly always alive. If somebody present still has a link to the number, the packet in `newborn.py` stops the run (`_check_links`).
- **Smallest repair:** 38's, which makes the caller name the reserved numbers, plus one sentence: after a restart that's every number the first run ever gave out. The saved run of A carries the next free number, and then nobody has to think of it.
- **Test:** the case above: 4, not 3.

### G. Published birth rates are used half a year too early

- **Case:** 1,000 women born evenly over 1996, a rate of 0.5 at age 30. `AsfrFertilityStep` gives 521 births in 2026 and 0 in 2027. Right: 250 expected in each, because each woman is 30 for half of each year (`s2`).
- **Why:** a published rate goes by the mother's age on the day of the birth. The step reads it at the age that she reaches in the year (`baselines/fertility.py:75-90`; the docstring calls it a convention). It's fault 2's half year again, for births.
- **`LiveRosterFertility` is right with its own table.** The fit counts a mother's age as birth year less birth year (`models/family_transitions/components/fertility.py:123`), so its key already is the age reached. **Halving there would add a fault.**
- **So check 5.4b has to change:** it says "open run", which means the live step. With the ASFR step it fails as expected. With the live step, 0.5 at 30 means something else; hand in 0.25 at 30 and at 31, and it should pass.
- **In a projection:** all births change by only 0.5 percent if birth years differ in size by 1 percent. Mothers are half a year too young. On an invented curve, births per 1,000 come out 23 percent too high at 15 to 19, 12 at 20 to 24, and 11 too low at 35 to 39 (`s7`). A comparison with published rates by age sees that; the piece `birth-gate-cells` already splits its births that way.
- **Smallest repair:** the step takes a word without a default, `rates_by="age_at_birth"` or `"age_reached"`. For the first it uses the mean of the rates at a − 1 and a.
- **Test:** the case above: 250 and 250, within 55 each. I got 261 and 236.

### H. Women who leave have no births in that year

- **Case:** 1,000 women leave in 2026, rate 0.5. The code has 0 births. Right: 250 expected, for half a year (`s2`).
- **Why:** people leave in the first step of the year (`open_population/exits.py:250`, called at `engine/loop.py:297`), and births are drawn at `:317`.
- **It's the other half of fault 37:** women who arrive have a whole year's births, 521 where 250 is right.
- **The two halves don't weigh the same.** A leaver's child leaves with her. So H makes births and departures short by the same number, and the people left on 31 December are right. An arrival's extra child stays. The plan leaves 37 alone because the two cancel when as many leave as arrive. **That's true of the count of births, not of the population:** there, repairing 37 alone is better than today.
- **Size:** 100,000 women of 15 to 49 at 55 births per 1,000 make 2,750 births.
- **Smallest repair:** the log planned for 37 gets a second line, with the women who left this year and the births they'd have had in half a year. The rule itself belongs to the design, with 37.
- **Test:** 1,000 leavers and 1,000 arrivals at 0.5: the log says 250 missing and 250 too many.

### I. $0 received reads as no beneficiary

- **Case:** Bea, 63, PIA $1,600, claimed 48 months early, and the earnings test took all of last year. `_worker_type` (`starting_stock/assembly.py:218-225`) says "none", and no limit counts her (`s4`).
- **What it costs:** by law she gets $1,200 now and $1,280 from 67 on, because 12 months are given back. If she's read as unclaimed and claims at once at 64, she gets $1,280 straight away: $80 a month too much until 67, and nothing after. If the model has her claim later, it's $1,387 at 65 and up to $1,984 at 70, for life.
- **It's the far end of 16,** whose page already says that these people leave no trace. The file has no other sign of them.
- **Smallest repair:** a count, `could_have_been_withheld`: people from 62 to full retirement age with no benefit and pay above the test's limit. No amount and no claim for them. It's an upper bound, and says so.
- **Test:** Bea is counted; somebody of 63 without pay and without a benefit isn't.

## Siblings: the same slip elsewhere

- **Of A:** the gate's assembly takes period 1 as the start of a draw and works out the first year from the count (`engine/assembly.py:257`, `:345`). After a restart it would begin again. No whole run is restarted anywhere in `src/`, and the search over `scripts/` found one caller of the loop, a smoke test.
- **Of B:** disability awards ask for no insured status either (`engine/di_entitlement.py:17` says so; 42 U.S.C. 423(c)(1)). The piece `insured-awards` has that one.
- **Of C:** the invented joined run writes 0 for everybody under 22 (the plan has words for its owner). `estimates/ledgers.py:590` and `estimates/epuf_fill.py:108` start at 22 too. R7, the cost ordering, Mermin and M2 take ages 22 to 61 by a rule of their own.
- **Of D:** births before 1929 have fewer years than 35 as well. The docstring says so, and only the oldest people of the finished runs are that old.
- **Of E:** the yearly reader looks only at people whose status is "widowed" (`cola_track_a/benefits.py:575`). A widow who marries again after 60 loses her $1,430 there without a word. No finished run that pays benefits has weddings.
- **Of H: whoever dies or leaves counts for nothing in that year.** The yearly reader pays only people alive on 31 December. In case 1.7 that's 835.2 million for 2027 instead of 848.4, 1.6 percent too little. Payroll by year-end people has 2,750 person-years in case 5.8 instead of 2,375. The first estimates leave out the year of death and pay twelve months in the year of the claim (`estimates/ledgers.py:556-561`). These cases wait for the months; **no fault number holds them yet.**
- **Of I:** the 2010 opening reads "no Social Security this year" as not claimed (`cola_track_a/opening.py:389`, `:408`). The finished runs of the 2010 family have that.

## My calls

- **B is P1** although the 2010 tests name the gap. The amounts are large, nothing counts these people, and the plan's new calculator would inherit it.
- **D is P1** for the same reason. For the 2010 tests alone it's P2: they compare two laws on the same weights.
- **C is P2, and the first to do.** Most people lose nothing. It turns serious the day B's test reads the same careers.
- **A is P2** because nothing restarts a run today.
- **G isn't P1:** the total of births holds, and no finished run uses the step.

## Which finished runs

By reading alone. I looked at no result.

- **B:** the 2010 family, for people who weren't in payment at the start, and their spouses and widows; the first estimates (`estimates/ledgers.py:528-561`). R7, cost ordering, Mermin and M2 take people with 80 percent of ages 22 to 61 on record, and I found no test of insured status in their scripts. Not the minimum-benefit run: its people are beneficiaries by observation.
- **C:** the 2010 family through `cohorts/psid2010.py:1996`, and the first estimates. R7, cost ordering, Mermin and M2 by their own window. I didn't follow the minimum-benefit run's pay before 22.
- **D:** the 2010 family, new awards and deaths before 62; in the second version, the mechanisms D and DS only for deaths. The minimum-benefit run has it right.
- **A, E, F, G, H and I:** none.

## What to do first

1. C in `careers-and-pay`, with the earnings panel as a second input.
2. B and D together in `current_benefits.py`, with cases 3.8 and 3.10 as tests.
3. Tell the builder of the whole-run tests about 5.4b.
4. F with 38, G with 5 and 7, and H's line in 37's log: a few lines each, in groups that start anyway.
5. A before anybody saves a run and goes on from it.

## What I didn't check

- How many people in the real files any of this hits. The careers in `s8` and the birth curve in `s7` are invented.
- Shares of a family at the maximum when one person has two records (E).
- That pay before 22 is in the earnings panel for people who weren't yet heads or spouses. By reading, only heads and spouses have pay there.
- Agreements with other countries, which can make somebody insured with six quarters.

**How the checks were done.** Law: six pages at law.cornell.edu, one at a time, nothing saved (42 U.S.C. 402, 403, 414, 415 and 423, 20 CFR 404.407); I read 402 and 415 more than once for different passages. The files I name are the same on the main branch as in the copy that I ran, apart from `gross_benefits.py`, which has moved; its lines here are the main branch's. **Slips:** `s6` took 27 seconds instead of ten. One loop of searches passed two minutes and the tool moved it to the background by itself; it ended alone, and I didn't open its output. Two scripts needed a second try.
