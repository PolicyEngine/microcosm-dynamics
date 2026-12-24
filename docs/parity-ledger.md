# DYNASIM parity ledger

Microcosm Dynamics aims to answer the Social Security questions that
the Urban Institute's DYNASIM answers, with code, data and tests that
anyone can rerun. The goal is a model that follows a representative
population year by year, applies the program's rules to each life,
and reports what a reform does to benefits, poverty and the program's
finances, by cohort and group, decades ahead. This page lists what
full parity with DYNASIM for Social Security analysis requires, one
capability at a time, and where each piece stands.

*Statuses verified against the repository at commit `937e5782` and
against its open pull requests and issues on 24 December 2026, with
[#661][pr661] and [#671][pr671], which merged that day. We didn't check
other repositories or the maintainer's decision log again, and figures
from `runs/` and the paper stand as we quoted them before.*

## Bottom line

Parity with DYNASIM is not yet demonstrated. We can say which parts
passed a test of their own, that our benefit rules agree with Social
Security's calculator except for [differences we've published][calc],
and how the model compares with DYNASIM3. We can't say that the model
reproduces older people's work, benefits and widowhood.

We test components against pre-registered tests, which we call gates.
Seven gates locked in `gates.yaml` pass, four of them only under
amendments we adopted after an earlier attempt failed. An eighth,
`gate_epuf_fill`, certifies one learned career fill but not the other.
A further test, B2, failed: its forward-earnings law projected a
zero-earnings rate about 35 percent above the PSID's for adults aged
25 to 44, so the steps that depend on it are blocked. The four blind
comparisons with DYNASIM3 use none of the components these gates
certify, and they report their gaps without grading them. None
involves DYNASIM4, Urban's current version.

What's missing falls into three groups. The two projections compared
with DYNASIM3 draw no earnings, marriages, divorces or births after
2010, check no one's insured status and apply no retirement earnings
test. Nobody immigrates or emigrates in them. And the model gives no
national cost, trust-fund balance or depletion date, and projects no
SSI, wealth or pension income.

Code now exists for insured status, the earnings test, arrivals and
departures, and payroll and trust-fund arithmetic. We have tested those
pieces on invented data and published examples only, and no published
projection uses them.

## How to read the ledger

Each row is one capability. The columns say what DYNASIM does, where
Microcosm Dynamics stands, what test would show parity, which pull
request, issue or decision tracks the work, and the next step.

The status column uses six terms, and a row can carry more than one:

- *None*: no code in the repository does this.
- *Built, ungated*: code exists, but no pre-registered gate scores it.
  Tests on invented data show that code follows its rules, not that it
  describes real people.
- *Gate passed*: the component passes a gate whose terms are locked in
  `gates.yaml`, or a Track B gate registered on [#42][i42], and the
  scored run is committed under `runs/` (B1 v2's outputs are sealed
  outside the repository).
- *Gate failed*: a registered gate scored the component and it failed,
  and the failure is published. For Track B's B2, a failure means the
  component is not admitted and nothing that depends on it may rely on
  it.
- *Used in a blind test*: at least one of the four blind comparisons
  with DYNASIM3 uses it. Exercise 1 cuts each cost-of-living
  adjustment (COLA) by one percentage point and exercise 3 raises the
  full retirement age to 68; both project a closed cohort of PSID
  members to 2030. Exercise 2 cuts every benefit by 13 percent and
  exercise 4 adds a minimum benefit; both apply the reform to incomes
  the PSID recorded. The [paper](https://microcosm.institute/dynamics/paper)
  reports all four.
- *Report-only*: the model produces and publishes it, with no pass or
  fail.

The DYNASIM column summarizes Urban's public documentation, listed
under [sources](#sources-on-dynasim). It says what those documents
describe; this page does not test DYNASIM itself. Where we have not
established a DYNASIM4 detail, the row says so.

In the tracking column, `#` numbers link to pull requests and issues
in this repository. A `d` number identifies a ruling in the
maintainer's decision log, which is not public; [rulings
cited](#rulings-cited-on-this-page) says what each decided and where
GitHub or the repository records it. Names such as B2, R2 and G are
milestones of the Track B design that ruling d515 approved; the
[critical path](#the-critical-path) explains them. Names such as OP3,
SM2 and WP1 are milestones of the three designs approved on 23 October
2026, which the rows link. Paths are relative to the repository root.

Short forms: PSID, the Panel Study of Income Dynamics; SIPP, the
Survey of Income and Program Participation; HRS, the Health and
Retirement Study; ACS, the American Community Survey; CPS, the Current
Population Survey; NLSY, the National Longitudinal Survey of Youth;
NCHS, the National Center for Health Statistics; AIME, average indexed
monthly earnings; PIA, the primary insurance amount; OASI, old-age and
survivors insurance, and DI, disability insurance, together OASDI; CFR,
the Code of Federal Regulations; POMS, SSA's staff manual; OACT, SSA's
actuaries; CBO, the Congressional Budget Office; PWBM, the Penn Wharton
Budget Model; MINT, SSA's own microsimulation model. A frame is the
file of people that a run starts from.

## The ledger

### Earnings

| Capability | What DYNASIM does | Our status | Test that would show parity | Tracking | Next step |
|-----------|----------------|------------------------|---------------|--------|-----------|
| Earnings histories | Builds each person's lifetime earnings history from survey and administrative records ([overview][ov]; [DYNASIM4 fact sheet][d4]). | *Gate passed* for the generated earnings process: gate 1 passes (`runs/gate1_rank_knn_v5.json`), scoring 1998–2022 at ages 25–59, not whole careers. *Used in a blind test* for the recorded PSID careers that exercises 1, 3 and 4 read. The paper reports that about half of the career years through 2010 hold imputed or zero values for the 7,486 cohort members who reach 62 between 1979 and 2030. The rules that fill those years fail `gate_epuf_fill`, which scored 878,481 held-out people in SSA's Earnings Public-Use File (`runs/epuf_fill_gate_test_v1.json`): the odd-year neighbor mean fails 100 of 183 cells, and the zero pre-career rule 131 of 136. *Gate passed, not used in a blind test*, for the learned pre-career fill, which fails 0 of 136. The learned odd-year fill fails 8 of 183, so the gate adopts it as an improvement without certifying it. Both learned fills are opt-in. The gate on starting histories for Microcosm's population (H1) is still a draft. | Whole careers set against SSA's Earnings Public-Use File by birth cohort and sex: years without covered earnings, low-earnings years, persistence and the 35-year AIME, including low earners and broken careers. | [#515][pr515], [#516][pr516], [#537][pr537]; H1's donor-file script [#646][pr646] and drafts [#607][pr607], [#663][pr663], [#664][pr664]; d927, d929 (parked); [result][resepuf] | Finish and register H1. d929 decides whether exercises 1, 3 and 4 rerun with the learned fills. |
| Covered earnings and agreement with SSA records | Separates employment that Social Security covers from noncovered employment ([DYNASIM3 primer][d3]). | *None* for a covered/noncovered split: the projections treat all PSID labor income as covered. *Built, ungated*, and used by no projection: cited coverage rules for 1968–2026 (`src/populace_dynamics/income_resources/coverage_rules.py`) and a crosswalk of the PSID's job questions for 1968–2023 (`src/populace_dynamics/data/psid_job_crosswalk.py`). Neither has classified a survey record. *Report-only* for the PSID's own 1998–2004 earnings against SSA's public-use file: `gate_epuf` closed unlocked and has scored no model output (`docs/amendments/gate_epuf_registration_proposal.md`). | A covered/noncovered split of PSID earnings, checked against SSA's totals of covered workers and taxable earnings, and a fresh gate on the public-use file with power beyond gate 1. | `docs/design/covered_earnings_v2.md` ([#568][pr568]; d1923); rules [#583][pr583]; crosswalk [#616][pr616]; SSA's tables [#574][pr574]; classifier, a draft: [#679][pr679]; gaps in our list of the PSID's accuracy codes: [#685][i685] | Merge the classifier, which decides from a job's facts whether Social Security covers its pay. Then sort the PSID's earnings by component and register the gate against the public-use file. |
| Forward earnings | Projects employment, hours, wages and pension coverage each year ([DYNASIM4 fact sheet][d4]). | *Gate passed* for gate m6; *Gate failed* for B2; not used in a blind test. The forward law projects annual earnings, not hours, wage rates or pension coverage. Fitted on PSID earnings through 2014 at ages 25–64, it passes gate m6 in 4 of 5 seeds (`runs/gate_m6_candidate3_v1.json`), on later years that also informed its design. In every seed, its two-year earnings growth at ages 25 to 44 runs below the PSID's. B2 carried the same law from the 2010 cohort to the earnings years 2012 and 2014 and failed on 18 October ([result][resb2]). It projects a zero-earnings rate about 35 percent above the PSID's for people aged 25 to 44: a gap of 0.30 on a log scale against a tolerance of 0.20, and beyond it in all 5 household splits. Three of its four gated bounds also exceed their tolerances. Only the 90th percentile of positive earnings at ages 25 to 44 passes every check (`runs/track_b_b2_score.json`). The law has no fitted distribution above 64, and both projection tests draw no earnings after 2010 (`src/populace_dynamics/cola_track_a/adapters.py`). | Track B's sequence: B1 v2 reproduces gate m6's histories; B2 tests the bridge from the 2010 cohort to the law's 2014 boundary on PSID earnings for 2012 and 2014. Under d1606 it gates four level cells, the 90th percentile and the zero-earnings rate by cohort, and reports twelve more, the medians among them. B3 refits ages 25–69 with gates at 62–64, 65–66 and 67–69; B3L backtests 2006 to 2022; an independent joint holdout comes before any 2030 claim. Because B2 gates levels only, growth and persistence need their own test. | Successors [#555][pr555], [#561][pr561]; audit for the next gates [#584][pr584], [#683][pr683]; B1 v2 and B2 [#505][pr505], [#545][pr545]; d515, d622, d693, d765, d781, d782, d1342, d1606, d1659, d1803; [B1 v2 registration][regb1] and [result][resb1]; [B2 registration][regb2] | B2's failure is attempt 1 on the attempt ledger (`docs/design/track_b_attempt_ledger.md`); two failed successors would pause the mechanism. Under d1659 a successor must rest on evidence independent of B2's 2012 and 2014 result. Two are built and tested on invented data only: S1, whose participation gate reads earnings relative to the national average wage, and, in reserve, P2, whose gate keeps each year's own dollars and adds whether the person had earnings two years before. Registering either comes to the maintainer. Meanwhile, write the source and power record for the gate at ages 62 to 69. It needs household counts from the corrected script, which hasn't run on the survey files. |

### Disability, mortality and claiming

| Capability | What DYNASIM does | Our status | Test that would show parity | Tracking | Next step |
|-----------|----------------|------------------------|---------------|--------|-----------|
| Work limitation | Models work-limiting disability from demographic and economic characteristics ([DYNASIM3 primer][d3]). | *Gate passed, not used in a blind test.* Gate m4 passes in 5 of 5 seeds (`runs/gate_m4_hazard_v1.json`), and gate m6 also gates incidence and recovery. Gate m4's SSA checks cover age patterns and exits near retirement, not disability insurance (DI) levels. No projection links work limitation to earnings or DI awards; the blind ones use it only to classify people at the start. | Work limitation linked to employment and to DI awards in the same simulated people, checked against PSID reports and SSA award statistics. | None for the link; Track B's B4 sets limits on DI outcomes (d515) and waits on a successor to B2 (d1659) | Decide whether projected DI awards and earnings should depend on work limitation; if so, register a joint gate. |
| Disability insurance entitlement | Models DI applications and awards and computes disability benefits ([DYNASIM3 primer][d3]). | *Used in a blind test, ungated.* Exercises 1 and 3 hold award and recovery rates at their 2008 level, convert each disabled worker at full retirement age, and never check insured status (`src/populace_dynamics/engine/di_entitlement.py`). A report-only check on a synthetic population puts 18 percent more women and 22 percent more men on DI in 2022 than SSA counted (`docs/design/di_entitlement.md`). Track A v2, a rerun with the statutory computation years (`src/populace_dynamics/track_a_v2/`), has run only on invented data and is not registered. | Awards, recoveries, deaths, conversions, beneficiary counts and benefit amounts on the projected population against SSA statistics, with disability-insured status, statutory computation years and stocks that reconcile with flows. | d479, d513; [#42][i42]; [#666][i666]; insured-status rule [#562][pr562] | Register Track A v2 on #42 and run it once, with the statutory window for delayed credits or the 48-month cap disclosed, and the gap in #666 named. Then tie awards to insured status, which needs earnings after 2010, and register a DI gate. |
| Mortality and its improvement over time | Projects deaths with trends over time, socioeconomic differences and a separate process for disabled workers ([DYNASIM3 primer][d3]), aligned to targets from SSA's actuaries ([DYNASIM4 fact sheet][d4]). | *Used in a blind test, ungated.* Exercises 1 and 3 scale SSA's 2004 period life table by two ratios from the 2008 Trustees Report (under 65, and 65 and over), for men and women alike (`src/populace_dynamics/cola_track_a/mortality.py`). Disabled workers die at DI rates. The actuaries' single-age probabilities run on invented people only (`src/populace_dynamics/baselines/track_a.py`). Gate m6 certifies nothing about mortality drift; its SSA/NCHS comparison is marked not supplied. | Projected death probabilities and life expectancy by single year of age and sex against OACT's tables over held-out years; disabled-worker deaths against SSA counts; deaths kept apart from survey attrition at the oldest ages. | [#74][i74], [#113][i113] | Compare the two-ratio method with the actuaries' realized probabilities for 2009–2023, and supply gate m6's comparison. Then register a projection on single-age probabilities. |
| Mortality differences by income, education and race | Models mortality differences by socioeconomic characteristics ([DYNASIM3 primer][d3]). | *None* for a gradient: no model in the repository estimates or applies a mortality difference by income, education or race. *Built, ungated* for the mechanism (`src/populace_dynamics/mortality_ses/`, [#570][pr570]). It scales death probabilities by relative risks for lifetime earnings, education, and race and Hispanic origin, and keeps the baseline's expected deaths in each single-age, sex and year cell. It ships no relative risks, its tests use invented ones, and no projection, runner or gate calls it. Disabled workers keep their DI rates, which vary by age and sex. A comparison of PSID death rates with NCHS rates by age and sex is *Report-only* (`runs/mortality_floors_v1.json`). | Survival gradients by lifetime earnings, education and race and ethnicity against published SSA and NCHS evidence, and the lifetime-benefit differences that follow. | `docs/design/mortality_groups_financing.md` ([#558][pr558], approved under d1922); audit of sources and power [#588][pr588]; plan for the relative risks, a draft: [#595][pr595]; [#74][i74] | Settle the draft plan, then fit the relative risks to published SSA and NCHS tables (SM2). SM3, a gate on recorded PSID deaths, needs a ruling: on the audit's assumptions, no sample size it screened within the PSID's published total reaches 90 percent power (`docs/design/s0_1_source_audit.md`, section 6.2). |
| Claiming | Claiming depends on benefit amounts, spouse characteristics and policy parameters, with separate equations by earnings relative to the earnings test's exempt amount ([DYNASIM3 primer][d3]). | *Used in a blind test, ungated.* Exercises 1 and 3 draw a whole-year claim age from SSA's retired-worker awards by sex and year, reusing the 2008 shares for later years (`src/populace_dynamics/engine/claiming.py`). No claim responds to a reform; exercise 3's two registered alternatives are stylized delays. | A monthly claiming hazard on insured people who have not yet claimed, reproducing held-out SSA award flows (B6a); separately, a response to policy identified from real policy changes, with placebo tests (B6b). | d515; [#562][pr562]; [#680][i680] | Insured status, which the baseline test needs, is built. Choose that test's data: the audit found no verified public source of insured people who haven't claimed (`docs/design/track_b_b0_2_landscape.md`). |

### Family and population

| Capability | What DYNASIM does | Our status | Test that would show parity | Tracking | Next step |
|-----------|----------------|------------------------|---------------|--------|-----------|
| Marriage, divorce and widowhood | Projects marriage, divorce, remarriage and widowhood ([DYNASIM4 fact sheet][d4]; [overview][ov]). | *Gate passed, not used in a blind test.* Gates 2, 2b and 2c pass in 4 of 5 seeds each. Gate m6 scores first-marriage, divorce and remarriage flows over 2015–2019; its engine links no spouses. The blind projections draw no marriage or divorce, and only a linked spouse's death in the cohort widows anyone (`src/populace_dynamics/cola_track_a/adapters.py`). So married members whose spouses are outside the cohort, or not linked, are never widowed (`runs/replication_urban2010_cola_v1.json`). | The gated marriage and divorce models inside the projection, with redrawn starting states and spouses outside the cohort simulated; flows, durations, spouse links and the resulting spouse and survivor benefits, scored by a registered projection gate (B4). | d515 | Register B4 once B3, B3L and the history recorder H exist. All three wait on a successor to B2 (d1659). |
| Education | Projects educational attainment from cross-tabulations by age, race, sex and parents' education, estimated on the NLSY and CPS ([DYNASIM3 primer][d3]). | *None* for transitions: the engine's eight yearly steps include none for education (`src/populace_dynamics/engine/loop.py`). Group breakdowns read completed education from the PSID as a fixed attribute (`src/populace_dynamics/data/group_attributes_psid.py`, [#513][pr513]). The plan for ED1, which models schooling from age 16 to 35, is a draft that is being changed: by its own worst-case arithmetic, its four survey years hold too few interviews for the full test ([#604][pr604]). | Projected attainment by birth cohort and sex against Census and ACS attainment tables, and its effect on later earnings and mortality where those depend on it. | `docs/design/mortality_groups_financing.md` ([#558][pr558], approved under d1922); audit [#588][pr588]; [#604][pr604] (draft) | Settle and build ED1. ED2, the gate, waits on the Microcosm start and the open population (mortality design §3.4). |
| Births | Adds people through births and aligns fertility to targets from SSA's actuaries ([DYNASIM4 fact sheet][d4]). | *Gate passed* for fertility rates (gate 2). *Report-only* for newborns entering a projection: gate m6's engine adds them and scores none. The blind projections add none. *Built, ungated* for the open population, on invented data only. Each year, one step draws births for the women on the roster and remembers how many each has had ([#613][pr613]). Another gives each newborn a sex, the mother's household and weight, and links to her and to her spouse or partner on the roster ([#602][pr602]). Women's earlier births and the share of boys still have no real values, and newborns stay out of every adult process. A yearly runner can take these steps, and those for arrivals and departures, and checks that the population adds up ([#566][pr566]). A separate, report-only step draws births from the 2026 Trustees' or CBO's schedule (`src/populace_dynamics/baselines/fertility.py`); no registered test uses it. | Projected births against vital statistics; newborns' links to both parents, households and starting states; their entry into later earnings, disability and benefit processes. | `docs/design/open_population.md` ([#557][pr557], approved under d1925); [#412][i412] | Take earlier births and the share of boys from public data, freeze the draft record for `gate_birth` ([#567][pr567]), then build that gate. Its run needs a national start (OP5) and flows of arrivals and departures (open-population design §3). |
| Immigration and emigration | Adds immigrants and models emigration ([DYNASIM4 fact sheet][d4]). | *Built, ungated*, on invented data only; no committed run has added an immigrant. For arrivals, `src/populace_dynamics/open_population/` holds a reader for the Trustees' immigration table and a rule that sizes each year's cohort to it ([#628][pr628]), a reader for the ACS ([#627][pr627], [#633][pr633]) and household links from it ([#630][pr630]). The repository holds neither the table nor an ACS file, and nothing yet turns ACS records into immigrants. For departures, a law sizes each year's emigration to an outside total, person by person or by whole unit ([#626][pr626]), and a spouse left behind stays married instead of being widowed ([#629][pr629]). Entrants get no earnings, disability, claiming or entitlement processes (`src/populace_dynamics/engine/entrant_domains.py`). | Arrivals and departures sized to OACT's assumptions; entrants' covered-work histories and insured status; their benefit receipt against SSA statistics. | `docs/design/open_population.md` ([#557][pr557], approved under d1925); [#412][i412] | Build the step that turns ACS records into immigrants (the rest of OP3) and pin the Trustees' table. Then freeze the draft record for `gate_imm`, which scores the ACS's 2014 arrivals. Entrants' histories (OP8) wait for the economic phase (open-population design §3). |
| Starting population | Starts from a representative sample built mainly from the Survey of Income and Program Participation, with histories drawn from survey and administrative records ([DYNASIM4 fact sheet][d4]; [overview][ov]). | *Used in a blind test* for closed PSID cohorts: all four comparisons start from PSID members with the PSID's own weights. *Built, ungated* for parts of a start from Microcosm's 2024 population, on invented data only: a reader of one pinned release, which refuses the real file until a registered run is named ([#611][pr611], [#643][pr643]), and a step that infers the PIA behind a worker's benefit ([#639][pr639]). Nothing joins them to the engine yet; `docs/plans/microcosm-start.md` has the plan. Four defects of that population are open: [microcosm#1212][mc1212], [#1213][mc1213], [#1214][mc1214] and [#1215][mc1215]. | Starting earnings histories (H1), the starting population against SSA counts, gate 3's first-year cells, then an end-to-end projection and reform comparison started from Microcosm. | d947 (parked); [microcosm#1178][mc1178]; starting earnings histories (H1) as in the earnings row | Join both parts to the engine's opening roster, finish H1, and post the Microcosm-start registration (d947). |
| Alignment and a representative population | Aligns fertility, mortality, disability, immigration and labor force participation to targets from SSA's actuaries ([DYNASIM4 fact sheet][d4]). | *Built, ungated* for the first part of alignment, on invented data only: `src/populace_dynamics/open_population/alignment.py` chooses whole units so that births and emigration match outside totals, keeps each person's weight and reports what changed ([#632][pr632]). No run uses it, and it holds no real target. *Gate passed, not used in a blind test*, for transport: gate w1 places the PSID-fitted processes on Microcosm's CPS-based frame and matches 43 cross-sectional cells and one ordering check (`runs/gate_w1_candidate4_v1.json`). It certifies no transition, and its SSA benefit cells are report-only. | An alignment step to the actuaries' demographic and labor targets that keeps households consistent, with its displacement from the unaligned path published; gated SSA benefit and payment totals. | `docs/design/open_population.md` ([#557][pr557], approved under d1925); [#151][i151]; [#531][i531] and d1406 (open), because w1's marital and household targets come from a frame skewed toward couples ([microcosm#1212][mc1212]) | Build OP5's national start from the ACS of 2013, then OP6's aligned run and OP7's `gate_pop`, which scores the unaligned run against the 2020 Census. OP6 aligns births and emigration and leaves deaths to the mortality step (open-population design §6.4). OP12's gated benefit totals wait for the economic phase (§3). |

### Benefit rules and payments

| Capability | What DYNASIM does | Our status | Test that would show parity | Tracking | Next step |
|-----------|----------------|------------------------|---------------|--------|-----------|
| Insured status | Its benefit calculator checks whether each worker is insured ([DYNASIM3 primer][d3]). | *Built, ungated.* [#562][pr562] decides fully, currently and disability insured status for one person in one month, and refuses by name when a missing fact would change the answer (`src/populace_dynamics/track_b/insured_status.py`). Its tests check invented cases and published examples. [#661][pr661] corrected five of the six wrong answers we knew of ([#612][i612]). The sixth is open ([#684][i684]), and the rule has no quarter-of-coverage amounts after 2027. No projection calls it: the projections pay a retired-worker benefit to anyone whose career through 2010 yields one, and DI awards never check it. | The statute's insured-status rules checked against SSA's worked examples, then the share of projected claimants, survivors and DI awardees who would fail them. | [#562][pr562], [#661][pr661]; draft [#603][pr603]; [#684][i684]; d1802 | Correct the last wrong answer. Then give the rule a projection's careers, on invented people first. B6a's claiming risk set needs it. |
| A worker's own benefit and claiming adjustments | Computes benefits under historical and projected program rules from each person's lifetime record ([overview][ov]; [Five Democratic Approaches][fd]). | *Used in a blind test, ungated.* The Python oracle (`src/populace_dynamics/ss/`) computes AIME, PIA and early and delayed claiming adjustments; no gate scores it. We ran 10,800 invented families through our benefit rules and SSA's Detailed Calculator and [published][calc] the rules behind the differences and the cases we can't explain. In 306 families we trace a difference to a benefit our code never works out: the special minimum, the reindexed widow(er)'s benefit or the transitional guarantee ([#675][i675]). The projection tests count a fixed 35 computation years, though a statutory count exists (`src/populace_dynamics/ss/statutory_aime.py`), and keep a disabled worker's award amount after full retirement age ([#666][i666]). The oracle caps delayed credits at 48 months, 2 to 12 months short of the law for people born 1917–1942; [#532][pr532] added the statutory window beside it. A diagnostic recomputed five registered results with that window. None of the values it publishes changes, but it withholds some groups, among them almost all aged 70 and over in exercises 1 and 3. It bounded the sixth (`docs/errata/2026-10-11-delayed-credit-window.md`). | Statutory worked examples for every birth cohort, delayed credits included, and a differential test against Track B's gross-benefit layer and Axiom. | [#494][i494] (closed by #532), [#532][pr532], [#538][pr538]; [#666][i666], [#674][i674], [#675][i675]; d1408 | Work out the reindexed widow(er)'s benefit, then the special minimum, and repeat the comparison. Any new registration that reaches people born 1917–1942 uses the statutory window or discloses the cap. |
| Spouse and survivor benefits, and dual entitlement | Computes spouse, survivor and divorced-spouse benefits from work and marriage histories ([DYNASIM3 primer][d3]). | *Used in a blind test, ungated*, for spouse and aged widow(er) benefits only. Exercises 1, 3 and 4 use the oracle's spouse and survivor formulas, which tests check against SSA's worked examples. No comparison computes divorced-spouse, child, or mother's or father's benefits, and in the projections a person receiving DI on their own record gets no spouse's benefit. The Track A v2 rerun adds that case and has run only on invented data. The projections also leave out spouse-only claims by people born before 2 January 1954 ([#680][i680]). | SSA's worked examples, then counts and average amounts by beneficiary type against SSA's published tables, on a projection that links former spouses. | d479, d513; [#42][i42]; [#671][pr671]; [#680][i680] | Register and run Track A v2, as in the DI row. Then hand a projection's former spouses and children to G, in the next row. |
| Family maximum and gross family benefits | The 2004 primer says DYNASIM3 left out children's benefits and the family maximum ([DYNASIM3 primer][d3]); we have not established how DYNASIM4 treats them. | *Built, ungated.* Track B's gross-benefit layer, G (`src/populace_dynamics/track_b/gross_benefits.py`), computes what one worker's family gets in one month: the family maximum and its redistribution, age reductions, dual-entitlement offsets, deductions and the whole-dollar payment. It covers spouses, divorced spouses, children, caring parents, aged and disabled widow(er)s and dependent parents, and its tests check SSA's worked examples. [#565][pr565] decided its open statutory readings, some of them as refusals. A widow(er)'s benefit now needs a worker declared fully insured at death ([#644][pr644]). G applies the 1972 family-payment saving clause under SSA's operational reading (d1338). It refuses by name what it can't settle, among them anyone entitled as an auxiliary or survivor on more than one record. Known faults are open. After a refused month that may hide a protected family total, G can pay a later month that it should refuse ([#682][i682], [#688][i688]). It pays a caring parent or spouse without checking the child's age, disability or care ([#669][i669]). [#681][i681] lists five older gaps. [#671][pr671] added a role for a disabled surviving divorced spouse. No projection uses it. | A registered conformance run reporting, over a defined population of families, the share computed and the share refused by reason; then monthly family payments against SSA's family-benefit statistics. | d515, d1338, d1418, d1802; [#492][pr492], [#530][pr530], [#563][pr563], [#565][pr565], [#644][pr644], [#645][pr645], [#671][pr671]; draft [#687][pr687]; [#669][i669], [#681][i681], [#682][i682], [#688][i688] | Correct these faults, and build the monthly assembly (I), which would carry G into projections. A draft script pays eleven invented families month by month, outside the model ([#667][pr667]). |
| Retirement earnings test | Applies the earnings test when computing the benefits people actually receive ([DYNASIM3 primer][d3]). | *Built, ungated.* Track B's R1 pins SSA's exempt amounts for 2000–2026 and the 1/2 and 1/3 withholding rates, and projects later amounts by the statutory formula (`src/populace_dynamics/track_b/ret_params.py`). R2 computes one record's calendar-year test: excess earnings, charging, provisional suspension against final deduction, the partial monthly benefit and grace years (`track_b/ret_ledger.py`, `track_b/ret_grace.py`). It passes an auxiliary beneficiary's own deduction to G, which readjusts the family's rates. It checks each person's benefit type and entitlement month by month ([#659][pr659], [#668][pr668]). R3 adjusts the reduction factor at full retirement age and recomputes for later earnings (`track_b/arf.py`, `track_b/recompute.py`). Their tests check SSA, POMS and CFR worked examples. R2 refuses by name years before 2000 and excess earnings on two records, among other cases. Like G, it pays a caring parent or spouse without checking the child's age, disability or care ([#669][i669]). No projection applies the test. | R2 reproduces SSA's worked examples of suspension, deductions and the grace year, exact after rounding; R3 adjusts the reduction at full retirement age and recomputes for later earnings; then B5 runs the test inside a projection with forward earnings at ages 62 to 69. | d515, d1418, d1802; [#528][pr528], [#529][pr529], [#563][pr563], [#564][pr564], [#565][pr565], [#659][pr659], [#668][pr668]; [#660][i660], [#669][i669] | B5, the test inside a projection, needs I and H. H waits on a successor to B2. |
| Benefit rules run in Axiom | Uses rule-based calculators for Social Security and SSI ([overview][ov]; [DYNASIM4 fact sheet][d4]). | *Built, ungated.* Axiom reproduces the Python oracle's AIME, computed with statutory computation years, for all 7,486 people tested, as the paper reports; Track A's fixed 35-year convention gives a different AIME for some of them, all born before 1929 (`scripts/track_c_aime_agreement.py`). The encodings remain unaccepted candidates (`src/populace_dynamics/axiom_benefit_bridge.py`), and no artifact in `runs/` pins the cohort result yet. A committed artifact has Axiom matching the oracle's PIA to the cent for 240 synthetic workers in the 2020 and 2026 eligibility cohorts (`runs/pia_cross_engine_v1.json`). For SSI, Axiom and our projection of the federal amounts agree on 251 invented cases and differ in one known case, a year with rising prices and no wage growth ([#658][pr658]). The blind tests that compute benefits use the Python oracle. PolicyEngine-US computes a worker's own AIME and PIA but has no spouse or survivor formulas and takes those benefits as inputs (`src/populace_dynamics/ss/params.py`). | Cohort-wide differential checks of Axiom against the oracle and G for PIA, own, auxiliary and DI benefits, the family maximum, the earnings test and the monthly payment, on accepted encodings, each pinned by a committed artifact. | [#100][i100]; [#658][pr658] | Commit the AIME agreement as a `runs/` artifact with a reproduction test. |

### Income, poverty and groups

| Capability | What DYNASIM does | Our status | Test that would show parity | Tracking | Next step |
|-----------|----------------|------------------------|---------------|--------|-----------|
| Supplemental Security Income (SSI) | Applies SSI's income and resource rules and models eligibility, participation and benefits ([DYNASIM3 primer][d3]). | *Used in a blind test*, static. Exercise 2 offsets the cut for people who already report SSI and enrolls no one new (`src/populace_dynamics/estimates/adjusted_poverty.py`). Registration 19 computed SSI's asset test on Microcosm's frame through PolicyEngine-US, static and report-only (`runs/pe_us_depletion_cut_population_v1.json`). It disclosed a frame defect that Microcosm has since fixed in its build code ([microcosm#1186][mc1186]), and no rerun is committed. *Built, ungated*, on invented households only: SSI0 computes a year's potential federal SSI through pinned releases of policyengine.py and PolicyEngine-US ([#573][pr573], `src/populace_dynamics/income_resources/ssi/`). It refuses by name, and counts, what it can't compute, such as a household with a member under 65 or a retirement account with a balance. SSI1 projects SSI's benefit rates and limits under the statute and freezes the state supplements ([#615][pr615]). Nothing models who takes SSI up, and nothing projects payments. | Eligibility, resource, deeming and state-supplement worked examples; participation against SSA caseloads by age and type; then projected caseloads, payments and the poverty effect of a Social Security cut. | `docs/design/income_and_resources.md` ([#559][pr559], Tier 1 approved under d1923); [#511][pr511]; d905, d1414 (open); [microcosm#1178][mc1178], [microcosm#1215][mc1215]; [#573][pr573], [#615][pr615]; aggregate tables, without SSA's SSI tables ([#574][pr574]); SSI receipt in the SIPP ([#581][pr581]) and the PSID ([#631][pr631]); drafts of worked examples ([#673][pr673]) and of the rerun's specification ([#594][pr594]) | Build SSI2, the gate on POMS and CFR worked examples, and let SSI0 value retirement accounts. Then SSI3 to SSI5R model who takes SSI up (income design §4). Rerun Registration 19 once a rebuilt, certified frame exists, and settle d1414. |
| Wealth, pensions and other income | Projects pension coverage and benefits, retirement-account balances and withdrawals, asset income and wealth ([DYNASIM4 fact sheet][d4]; [overview][ov]). | *Used in a blind test* for reported wealth only: exercise 2 turns PSID-reported wealth into an annuity income (`src/populace_dynamics/estimates/adjusted_poverty.py`). *None* for projection: the model projects no wealth, pensions or asset income. The first inputs are built and not yet used. Readers for the PSID cover its income items for 1999, 2001, 2003 and 2015–2023, its wealth items for 2015–2023 ([#575][pr575]), and its pension, withdrawal, SSI and asset-income items from 1975 to 2023 ([#631][pr631]). A reader for the SIPP covers assets, retirement accounts and pensions in the releases of 2018 to 2025 ([#581][pr581]). `src/populace_dynamics/income_resources/` holds the rules for required withdrawals, early-withdrawal tax, contribution limits and federal pensions' cost-of-living increases ([#572][pr572]). | Projected pension coverage and benefits, account balances and drawdowns, asset income and wealth by cohort and lifetime-earnings group, first against later PSID waves the model did not see, then against DYNASIM's published tables. | `docs/design/income_and_resources.md` ([#559][pr559], Tier 1 approved under d1923); [#572][pr572], [#575][pr575], [#581][pr581], [#631][pr631]; part 1 of the aggregate tables ([#574][pr574]); a draft HRS addendum that awaits a ruling ([#579][pr579]); [#45][i45] reserves balance-sheet state for capital gains | Build WP1's starting states and a simple baseline to beat (WP3), then WP4's transitions, which WP-G scores on later PSID waves it did not see. The PSID readers still lack the wealth supplements for 1984 to 2003 (income design §4). |
| Poverty and income distribution | Reports poverty, adequacy and distributional effects of reforms from projected family income ([Five Democratic Approaches][fd]). | *Used in a blind test*, static. Exercise 2 computes adjusted poverty at 67 on incomes the PSID recorded: a 13 percent cut raises it 0.46 percentage points in the model and 2 points in DYNASIM3, a registered comparison with no pass or fail rule. Nothing projects family income. The follow-on test for the 1946–55 cohort (U2) is static too. Its specification is ratified ([#556][pr556]). Its structural check on real PSID records, which computes counts and component summaries but no poverty, finished with no mapping or reconciliation failure ([#577][pr577]; `docs/design/boomers2004_1946_55_comparison.md` §20). Registration 20 on [#42][i42] covers its one run. The repository holds no result for it. | The comparator's income definition, unit, thresholds and ages, with uncertainty; for full parity, poverty and adequacy on projected family income by cohort and group. | [#524][pr524], [#540][pr540], [#546][pr546], [#552][pr552], [#556][pr556], [#577][pr577]; d637, d745, d1090, d1242, d1597, d1649, d1724 | Publish U2's outcome on [#42][i42], whatever it is. Projected poverty needs projected wealth, pensions, SSI and earnings first (income design §4). |
| Results by group | Urban's published DYNASIM output reports income for people 62 and older by age, sex, race and ethnicity, education and lifetime earnings ([Urban's DYNASIM output][out]); SSA's MINT adds rows by beneficiary type. | *Used in a blind test*, in part. Exercise 2 computes 15 of its source report's 36 rows and names the 21 it omits: race and ethnicity, education, labor-force experience, and own and shared lifetime earnings (`src/populace_dynamics/estimates/uniform_cut_tabulation.py`). Exercises 1 and 3 report by age and exercise 4 by sex. *Built, ungated*, with no result from survey data yet: a register of the 47 group rows in five published tables ([#649][pr649]), a program that reports the four finished tests by them ([#657][pr657]), and MINT's own group categories ([#513][pr513]). Rows on projected household income or poverty are not computed. | For each comparison, every cell DYNASIM or MINT publishes for that table, with the same definitions and denominators. | `docs/design/mortality_groups_financing.md` ([#558][pr558], approved under d1922); [#513][pr513], [#649][pr649], [#657][pr657]; [#367][i367] | Post the four registrations on [#42][i42], which will say that the groups were chosen after the tests, and run each once (GR3). Rows on projected payments and incomes wait for both (GR2b; mortality design §3.1). |
| Behavioral responses to reform | Published DYNASIM4 analyses include assumed responses of wages, compensation and investment income to tax changes ([Five Democratic Approaches][fd]). | *None* for estimated responses. Exercise 3's registered claiming alternatives delay projected claims by the rise in the retirement age, capped at age 70; one of them moves only claims at 65 or later (`src/populace_dynamics/fra68_track/config.py`). Both are stylized assumptions with no quasi-experimental basis. | Claiming responses estimated from real policy changes and backtested against observed shifts after past increases in the retirement age; earnings and investment-income responses with their own registered estimates. | d515, which defers any claiming-response build until data identify one; `docs/design/track_b_b0_2_plan.md` | Write the audit's source record for a claiming response (B6b): the policy change, the data and the placebo tests. |

### Financing and the long horizon

| Capability | What DYNASIM does | Our status | Test that would show parity | Tracking | Next step |
|-----------|----------------|------------------------|---------------|--------|-----------|
| National costs and financing | Reports trust-fund measures and the revenue and cost effects of reform plans ([Five Democratic Approaches][fd]). | *Report-only* for the first-estimates ledgers. They sum benefits and payroll taxes over the projected PSID sample and estimate no national dollars (`src/populace_dynamics/estimates/publication.py`, `runs/first_estimates_v1.json`). *Built, ungated* for three pieces that no projection uses. Registration 18's code compares the 2030 cost of a one-point COLA cut from December 2027 with the effects OACT and PWBM publish ([#585][pr585]); no run of it is committed. The tax piece splits the income tax on invented tax units' benefits between OASDI and hospital insurance, on policyengine-us 2.61.0 ([#586][pr586]). The payroll piece turns earnings that the caller has classified into taxable payroll and contributions ([#617][pr617]). | Per-provision changes in national OASDI cost and income by year against OACT and PWBM, with CBO second and DYNASIM one of several (d660), on a representative population with covered payroll. | `docs/design/mortality_groups_financing.md` ([#558][pr558], approved under d1922); [Registration 18][reg18]; [#585][pr585], [#586][pr586], [#617][pr617]; d658, d660; [#113][i113] (M7) | Registration 18's one run follows the maintainer's second comment on it. Repeat the tax piece's tests on the current policyengine-us. Using the payroll piece on the starting frame (F2b) needs a certified frame and a classification of covered jobs ([#679][pr679], a draft). |
| Trust funds and the 75-year balance | Reports long-run financing effects and trust-fund depletion dates ([Five Democratic Approaches][fd]; [Can Social Security Be Solvent?][solv]). | *None* for national measures; *Built, ungated* for the arithmetic. From reserves, income, cost and interest rates that the caller supplies, one module rolls the OASI and DI accounts forward and gives each fund's first shortfall year (`src/populace_dynamics/trust_fund_accounts.py`). A second computes income and cost rates, trust-fund ratios and the summarized difference between income and cost (`src/populace_dynamics/trust_fund_summary.py`). Both have run on invented amounts only. A report-only analogue on a closed PSID frame (`runs/m2_pseudo_projection_v1.json`) sets its starting reserve so that its baseline runs out in the year Urban's 2015 analysis reports; it is not a trust-fund projection. | Annual OASI, DI and OASDI income, cost and reserves, the 75-year actuarial balance and the depletion year, at baseline and per provision, against OACT and PWBM first. | `docs/design/mortality_groups_financing.md` ([#558][pr558], approved under d1922); [#618][pr618], [#625][pr625]; [#113][i113] (M7); d660 | Feed the accounts from our own payroll, tax and payment pieces, on invented people. F5, the gate on the 75-year projection (M7), waits on Track B through B7, the Microcosm start and an admitted horizon. |
| Projections beyond 2030 | Projects 75 years ahead ([DYNASIM4 fact sheet][d4]; [overview][ov]); Urban's published output tables run to 2065 ([Urban's DYNASIM output][out]). | *Built, ungated.* The engine accepts any end year (`src/populace_dynamics/engine/loop.py`), but no population projection runs past 2030, and gate 3's cells are drafted in a registration not yet posted (`docs/plans/microcosm-start-registration-draft.md`). The report-only M2 analogue computes benefits on a closed frame through 2057 and keeps its ledger to 2075 (`runs/m2_pseudo_projection_v1.json`). Gate m6 scores 2015–2019 (its earnings cells, 2016 and 2018), reports 2020–2022 as a diagnostic, and says it does not certify extrapolation to 2100. Assumption paths to 2100 exist for the 2026 Trustees and CBO baselines, and the code refuses to run them on real data. | Near-term gates first (gate 3); then matched 2050, 2065 and 2070 comparisons and 75-year sensitivity surfaces on named assumption paths, each registered before it runs. | `docs/design/open_population.md` ([#557][pr557], approved under d1925); [#113][i113]; d947 | Gate 3's posting waits on d947, and its lock on the engine adapter and its bite check. The sensitivity surfaces (OP10a) and the matched population comparisons (OP11a) follow OP6's aligned run and OP7's `gate_pop` (open-population design §3). |

### Outside this ledger's scope

| Capability | What DYNASIM does | Our status | Test that would show parity | Tracking | Next step |
|-----------|----------------|------------------------|---------------|--------|-----------|
| Long-term services and supports, and detailed health | Projects health, limitations in daily activities, medical and long-term care spending, and who pays ([DYNASIM4 fact sheet][d4]; [Urban's 2020 LTSS analysis][ltss]). | *None*, and outside this ledger's scope. The roadmap places long-term care in a later, adjacent track (`docs/roadmap.md`). | None needed for Social Security parity. A Social Security analysis that depends on health would need its own extension. | None | None for this ledger. |

## The critical path

Two things hold up the rest today. No forward-earnings law is
admitted: B2 failed, and its two possible successors have run on
invented data only (d1659, d1803). And little is joined up. No
published projection uses the payment rules of step 3, the payroll and
trust-fund arithmetic, the first parts of an open population or the
reader of Microcosm's population. Much of the joining can be built on
invented data now. Results on real people wait for the steps below.

The Track B milestones and their dependencies come from revision 3 of
the Track B design (28 September 2026), which ruling d515 approved.
The design itself is kept outside this repository;
`docs/design/track_b_b0_1_audit.md`,
`docs/design/track_b_b1_v2_amendment.md` and
`docs/design/track_b_g_gross_benefits.md` cite it.

1. **Settle the inputs every later test relies on.** B0.2, the source,
   exposure and power audit, must freeze a record for each later
   empirical Track B gate before that gate registers. Its plan and
   protocol have merged ([#584][pr584];
   `docs/design/track_b_b0_2_plan.md`,
   `docs/design/track_b_b0_2_protocol.md`), and so has a list of which
   files could have read each gate's data ([#648][pr648]). No gate has
   its record yet. The first household counts came off the main branch
   ([#683][pr683]), because the script had a fault that could drop a
   household unseen. The corrected script ([#656][pr656]) hasn't run
   on the survey files. The registry of held-out data ([#560][pr560])
   doesn't yet list every gate's holdouts ([#635][pr635]).
2. **Bridge forward earnings to the projections.** B1 v2 reproduces
   gate m6's earnings histories by reconstruction, a weaker label than
   bit-for-bit, which d622 lets unlock B2. It passed on 11 October
   ([result][resb1]). B2 tested the bridge from the 2010 cohort to the
   law's 2014 boundary, on earnings for 2012 and 2014 that had already
   shaped the model, and failed on 18 October ([result][resb2]). A
   successor must rest on evidence independent of that result (d1659).
   S1 comes first ([#555][pr555]), with P2 in reserve ([#561][pr561];
   d1803), and registering either comes to the maintainer. H, the
   history recorder, follows a law that passes. It keeps labor,
   covered and earnings-test earnings apart for 2010 to 2030.
3. **Join the payment rules.** The parts are built: family benefits
   (G), the earnings test (R1 and R2), the adjustment at full
   retirement age and recomputation (R3), and insured status. Their
   rows name known faults. I, the monthly calendar that assembles
   payments from G, R2, R3 and H, isn't built. It can start on
   invented families; its use in a projection waits for H. Any claim
   that depends on the timing of events also needs I's observational
   timing gate.
4. **Extend earnings to older workers and run the family process in
   the projection.** B0.2 and H come before B3, which refits earnings
   for ages 25 to 69 with gates at 62–64, 65–66 and 67–69. A passing
   B2 and B3 come before B3L, a 2006-to-2022 backtest that counts as
   regression evidence on data already seen: required for a 2030
   claim, but not enough on its own. B3, B3L and H come before B4,
   which composes the gated marriage and divorce models with widowhood
   from a spouse's death, redraws starting states, keeps mortality
   apart from survey attrition, and sets numerical limits on marital,
   DI and mortality outcomes. Only B0.2 in this step is independent of
   B2's result.
5. **Apply the earnings test and baseline claiming, then validate
   jointly.** B5 runs the earnings test with fixed claiming and reruns
   exercise 3's earnings-test hypothesis as a labeled post hoc test;
   it needs R2, R3, B3, B4, H and I. B6a, a monthly claiming hazard on
   insured people who have not yet claimed, needs B5, I and the
   insured-status rule, and a source of such people. B6b, a claiming
   response to policy, proceeds only if data identify one (d515). J,
   joint validation on an independent holdout, needs B4, B5 and B6a.
   The first comparison on a projected population (B7) follows J.
6. **Open the population and start from Microcosm.** Parts of both
   have merged, on invented data; their rows link them. For the start,
   there's a reader of Microcosm's 2024 population, which refuses the
   real file until a registered run is named, and the amounts behind
   benefits already in payment. Next come the join to the engine's
   opening roster, starting earnings histories (H1), a rebuilt,
   certified population without the four open defects, and the
   registration on which d947 is parked, with gate 3's first cells. For
   the open population, there are births, newborns, arrivals,
   departures and the first part of alignment. Next come immigrants'
   records, a national start from 2013, one run that joins the parts,
   and gates on births, immigrants and the whole population. Entrants'
   earnings histories wait for steps 2 to 4. Moving the engine into
   Microcosm as an operator comes after.
7. **Add the outputs DYNASIM publishes.** Projected SSI, wealth,
   pensions and other income; mortality differences by income,
   education and race; complete group definitions; and projections
   past 2030. Rules for SSI and retirement plans, the mechanism for
   mortality differences and some group definitions have merged;
   nothing projects from them. Each output needs registered
   comparisons against DYNASIM's and MINT's income, poverty,
   replacement-rate and lifetime-benefit tables.
8. **Estimate national financing, then the 75-year balance.**
   Registration 18's 2030 cost test comes first; its code has merged
   ([#585][pr585]), and its run waits on the maintainer's second
   comment. National cost estimates need a representative population,
   covered payroll and complete payments. The actuarial balance also
   needs the open population and an admitted long horizon. Then come
   annual OASI and DI accounts and 75-year summaries on named
   assumption paths, compared with OACT and PWBM first (d660;
   [#113][i113], M7).
9. **Claim parity only when every row above has its evidence.**

### Where this path differs from the draft 24-month plan

The draft 24-month plan shown at the NASI meeting on 1 October 2026,
which `docs/plans/microcosm-start.md` summarizes, puts forward
earnings in the projections in months 2 to 5 and the earnings test and
family maximum, as one item, in months 2 to 4. It leaves moving the
engine into Microcosm outside its 24 months. The plan predates the
11 October rulings. Applying the earnings test in a projection needs
H and I as well as the built R2 and R3 (step 3 above), which the plan
does not list as separate items.

## Known gaps without a tracking issue

Three designs approved on 23 October 2026 plan builds and gates for
mortality differences, education, births, immigration and emigration,
alignment, projected SSI, wealth and pensions, results by group, and
the long horizon. Their rows above name the milestones.

As of 24 December 2026, no open issue, pull request or approved design
in this repository plans a build or a gate for these:

- **Moving the engine into Microcosm as an operator.** A mortality and
  aging prototype runs on synthetic data (`docs/population-graph.md`);
  [#412][i412] lists interface changes but is not a build plan, and
  the open-population design leaves it out (§3.6).
- **Later lives of people who enter or leave.** The open-population
  design leaves unpriced entrants' later disability and benefit
  receipt, benefits paid abroad, and births to girls born in the
  projection (§3.6).
- **People entitled on more than one worker's record.** G refuses
  anyone entitled as an auxiliary or survivor on two records, and R2
  refuses excess earnings charged to two.
- **Responses of work, pay and investment income to a reform.** Only a
  claiming response has a planned gate (B6b).

## Rulings cited on this page

| Ruling | Date | What it decided | Public record |
|---------|----------|-----------------------------------------|--------------------|
| d479 | 27 September 2026 | Allows post hoc reruns, labeled as such; Track A v2 reruns exercises 1 and 3 with the statutory DI computation, and treats DI and spouse dual entitlement as a separate mechanism | `docs/design/urban2010_track_a_v2.md` |
| d513 | 28 September 2026 | Ratifies the Track A v2 specification | `docs/design/urban2010_track_a_v2.md` |
| d515 | 28 September 2026 | Approves revision 3 of the Track B design (forward earnings, the earnings test, claiming) with its recommended defaults; the design is kept outside the repository | `docs/design/track_b_b0_1_audit.md` |
| d622 | 30 September 2026 | Lets a B1 v2 reconstructed-reproduction pass unlock B2, with the weaker label carried | [#505][pr505] |
| d637 | 30 September 2026 | Ratifies amendments 1a–1c (confirmed by d745), 2–5 and 6 to U2's source registries, and held its blockers B1 and B2 until the PSID answered; [#540][pr540] applied them | `docs/design/boomers2004_1946_55_comparison.md` §16b |
| d658 | 30 September 2026 | Registers trust-fund test A-COLA as Registration 18, report-only | [Registration 18][reg18] |
| d660 | 30 September 2026 | Makes OACT and PWBM the primary comparators for the roadmap's trust-fund tests, CBO second and DYNASIM one of several | [#113][i113] |
| d693 | 30 September 2026 | Accepts the B0.1 audit's eight defaults for B2's registration | [#505][pr505] |
| d745 | 12 October 2026 | Confirms that ruling d637 ratified U2's amendments 1a–1c as written, which govern the 12 code-88 blockers | `docs/design/boomers2004_1946_55_comparison.md` §16b; [#540][pr540] |
| d765, d781, d782 | 11 October 2026 | Set B2's design: household half-sample refits, six gated level cells and ten report-only, and design-cluster standard errors | [#505][pr505] |
| d905 | 10 October 2026 | Releases Registration 19's results to #42 with the frame defect disclosed | [#511][pr511] |
| d927 | 10 October 2026 | Ratifies `gate_epuf_fill`'s tolerance and lets it lock as registered | [#515][pr515] |
| d929 | Parked, not ruled | Whether exercises 1, 3 and 4 rerun with learned career fills now that `gate_epuf_fill` has scored | [#516][pr516], [#537][pr537] |
| d947 | Parked, not ruled | Whether to post the registration for starting projections from Microcosm | `docs/plans/microcosm-start-registration-draft.md` |
| d1090 | 10 October 2026 | Settles two of the 1946–55 test's (U2) blockers | [#524][pr524] |
| d1242 | 16 October 2026 | U2 discloses, for blocker B2, the number of code-90 and code-92 persons in 2019–2023 family units that would otherwise supply a U2 observation; the count decides nothing | [#524][pr524], [#546][pr546] |
| d1338 | 12 October 2026 | G adopts SSA's operational reading of the family-payment saving clause in Social Security Act §203(a)(5), codified at 42 U.S.C. 403(a)(5) (POMS RS 00630.400), with the literal reading behind a switch | G part 2, [#563][pr563] |
| d1342 | 11 October 2026 | B2 proceeds with its six cells: the floor build drops cells until power reaches 0.90, keeping at least four, and B2 stops before any candidate result if it cannot. It stopped at its floor build on 15 October | [#505][pr505]; [floor stop][stopb2] |
| d1406 | Open | How to amend gate w1's family-A marital and household targets | [#531][i531] |
| d1408 | 12 October 2026 | Authorizes a labeled diagnostic of #494's effect on registered results, with no rerun or replacement of any registered artifact | [#538][pr538]; [erratum note][errdc] |
| d1414 | Open | Whether to post a Registration 19 addendum for [microcosm#1214][mc1214] | [microcosm#1214][mc1214] |
| d1418 | 12 October 2026 | Kept Track B's defaults for nine readings where POMS, the CFR and the Act disagree, until a population target needed them. [#564][pr564] and [#565][pr565] have since decided all but one | [#528][pr528], [#529][pr529], [#530][pr530], [#564][pr564], [#565][pr565] |
| d1597 | 16 October 2026 | Allows the optional structure-only U1 load that checks the staged PSID inputs against U1's pinned input digest before U2's step 4 | `docs/design/boomers2004_1946_55_comparison.md` §13 |
| d1606 | 16 October 2026 | B2 gates four cells, the 90th percentile and the zero-earnings rate by cohort, at its registered tolerance; the medians become report-only and an open item for B0.2 | [#545][pr545]; [B2 registration][regb2] |
| d1649 | 16 October 2026 | Authorizes U2's step-4 structural pass on real PSID records, once, after #546 and the d1597 check, computing structural and reconciliation counts and the named F17 component summaries, without computing poverty | `docs/design/boomers2004_1946_55_comparison.md` §20 |
| d1659 | 18 October 2026 | After B2's failure, design a successor earnings law first, on evidence independent of B2's result, and bring the design to the maintainer before any registration | [B2 result][resb2]; `docs/design/track_b_attempt_ledger.md` |
| d1724 | 19 October 2026 | After U2's first step-4 pass stopped in the birth law without writing output, count out people whose only birth-year evidence implies a year outside the law's support, disclose the counts, and run step 4 once more | `docs/design/boomers2004_1946_55_comparison.md` §16d; [#552][pr552] |
| d1802 | 21 October 2026 | Starts the work that does not wait on B2: B0.2, insured status, G part 2, and priced designs before any build for mortality, groups and financing, for income and resources, and for the open population | [#584][pr584], [#562][pr562], [#563][pr563]; the designs [#557][pr557], [#558][pr558] and [#559][pr559] |
| d1803 | 21 October 2026 | Develops S1 as B2's successor, with P2 in reserve, on invented data only and with no PSID read; P2's choices are fixed without sight of B2's outcome, before any S1 real-data result; registering attempt 2 comes to the maintainer separately | [#555][pr555], [#561][pr561] |
| d1922 | 23 October 2026 | Approves the mortality, groups and financing design with its methodology, and starts first attempts of the milestones it marks buildable now | `docs/design/mortality_groups_financing.md` |
| d1923 | 23 October 2026 | Approves the income-and-resources design's Tier 1 and retires the covered-earnings correction campaign in favor of CE v2 | `docs/design/income_and_resources.md` |
| d1925 | 23 October 2026 | Approves the open-population design and starts its demographic phase | `docs/design/open_population.md` |

## Sources on DYNASIM

- Favreault, Melissa, and Karen E. Smith. 2004. [*A Primer on the
  Dynamic Simulation of Income Model (DYNASIM3)*][d3]. Urban Institute.
- Favreault, Melissa M., Karen E. Smith, and Richard W. Johnson. 2015.
  [*The Dynamic Simulation of Income Model (DYNASIM): An
  Overview*][ov]. Urban Institute.
- Cosic, Damir, Richard W. Johnson, and Karen E. Smith. 2024.
  [*Urban's Dynamic Simulation of Income Model 4*][d4]. Urban Institute
  fact sheet.
- Smith, Karen E. 2015. [*Can Social Security Be Solvent?*][solv]
  Urban Institute.
- Smith, Karen E., Richard W. Johnson, and Melissa M. Favreault. 2020.
  [*Five Democratic Approaches to Social Security Reform: Estimated
  Impact of Plans from the 2020 Presidential Campaign*][fd]. Urban
  Institute.
- Urban Institute. 2018. [*dynasim-shiny1: R Shiny Visualizations of
  Projections of Social Security under Different Reforms*][out].
  GitHub repository of DYNASIM output.
- Favreault, Melissa M. 2020. [*Incorporating Long-Term
  Services and Supports in Health Care Proposals: Cost and
  Distributional Considerations*][ltss]. Urban Institute.

## Keeping this page current

Update a row when a gate locks, passes or fails, when a registration
posts or runs, or when a ruling changes the plan. Check each status
against `gates.yaml`, `runs/` and the code before changing it, and
cite repository paths, pull requests, issues and public URLs only.

[d3]: https://www.urban.org/sites/default/files/publication/71226/410961-A-Primer-on-the-Dynamic-Simulation-of-Income-Model-DYNASIM-.PDF
[ov]: https://www.urban.org/research/publication/dynamic-simulation-income-model-dynasim-overview
[d4]: https://www.urban.org/research/publication/urbans-dynamic-simulation-income-model-4
[solv]: https://www.urban.org/research/publication/can-social-security-be-solvent
[fd]: https://www.urban.org/research/publication/five-democratic-approaches-social-security-reform-estimated-impact-plans-2020-presidential-campaign
[out]: https://github.com/UrbanInstitute/dynasim-shiny1
[ltss]: https://www.urban.org/research/publication/incorporating-long-term-services-and-supports-health-care-proposals
[reg18]: https://github.com/PolicyEngine/microcosm-dynamics/issues/42#issuecomment-5919983573
[regb1]: https://github.com/PolicyEngine/microcosm-dynamics/issues/42#issuecomment-6110674288
[resb1]: https://github.com/PolicyEngine/microcosm-dynamics/issues/42#issuecomment-6113379406
[regb2]: https://github.com/PolicyEngine/microcosm-dynamics/issues/42#issuecomment-6252388925
[resb2]: https://github.com/PolicyEngine/microcosm-dynamics/issues/42#issuecomment-6252752628
[stopb2]: https://github.com/PolicyEngine/microcosm-dynamics/issues/42#issuecomment-6200099988
[resepuf]: https://github.com/PolicyEngine/microcosm-dynamics/issues/42#issuecomment-6158562176
[errdc]: https://github.com/PolicyEngine/microcosm-dynamics/issues/42#issuecomment-6206950071
[calc]: https://github.com/PolicyEngine/microcosm-dynamics-measurements/blob/main/anypia/RESULTS.md
[mc1178]: https://github.com/PolicyEngine/microcosm/issues/1178
[mc1186]: https://github.com/PolicyEngine/microcosm/pull/1186
[mc1212]: https://github.com/PolicyEngine/microcosm/issues/1212
[mc1213]: https://github.com/PolicyEngine/microcosm/issues/1213
[mc1214]: https://github.com/PolicyEngine/microcosm/issues/1214
[mc1215]: https://github.com/PolicyEngine/microcosm/issues/1215
[i42]: https://github.com/PolicyEngine/microcosm-dynamics/issues/42
[i45]: https://github.com/PolicyEngine/microcosm-dynamics/issues/45
[i74]: https://github.com/PolicyEngine/microcosm-dynamics/issues/74
[i100]: https://github.com/PolicyEngine/microcosm-dynamics/issues/100
[i113]: https://github.com/PolicyEngine/microcosm-dynamics/issues/113
[i151]: https://github.com/PolicyEngine/microcosm-dynamics/issues/151
[i367]: https://github.com/PolicyEngine/microcosm-dynamics/issues/367
[i412]: https://github.com/PolicyEngine/microcosm-dynamics/issues/412
[i494]: https://github.com/PolicyEngine/microcosm-dynamics/issues/494
[i531]: https://github.com/PolicyEngine/microcosm-dynamics/issues/531
[i612]: https://github.com/PolicyEngine/microcosm-dynamics/issues/612
[i660]: https://github.com/PolicyEngine/microcosm-dynamics/issues/660
[i666]: https://github.com/PolicyEngine/microcosm-dynamics/issues/666
[i669]: https://github.com/PolicyEngine/microcosm-dynamics/issues/669
[i674]: https://github.com/PolicyEngine/microcosm-dynamics/issues/674
[i675]: https://github.com/PolicyEngine/microcosm-dynamics/issues/675
[i680]: https://github.com/PolicyEngine/microcosm-dynamics/issues/680
[i681]: https://github.com/PolicyEngine/microcosm-dynamics/issues/681
[i682]: https://github.com/PolicyEngine/microcosm-dynamics/issues/682
[i684]: https://github.com/PolicyEngine/microcosm-dynamics/issues/684
[i685]: https://github.com/PolicyEngine/microcosm-dynamics/issues/685
[i688]: https://github.com/PolicyEngine/microcosm-dynamics/issues/688
[pr492]: https://github.com/PolicyEngine/microcosm-dynamics/pull/492
[pr505]: https://github.com/PolicyEngine/microcosm-dynamics/pull/505
[pr511]: https://github.com/PolicyEngine/microcosm-dynamics/pull/511
[pr513]: https://github.com/PolicyEngine/microcosm-dynamics/pull/513
[pr515]: https://github.com/PolicyEngine/microcosm-dynamics/pull/515
[pr516]: https://github.com/PolicyEngine/microcosm-dynamics/pull/516
[pr524]: https://github.com/PolicyEngine/microcosm-dynamics/pull/524
[pr528]: https://github.com/PolicyEngine/microcosm-dynamics/pull/528
[pr529]: https://github.com/PolicyEngine/microcosm-dynamics/pull/529
[pr530]: https://github.com/PolicyEngine/microcosm-dynamics/pull/530
[pr532]: https://github.com/PolicyEngine/microcosm-dynamics/pull/532
[pr537]: https://github.com/PolicyEngine/microcosm-dynamics/pull/537
[pr538]: https://github.com/PolicyEngine/microcosm-dynamics/pull/538
[pr540]: https://github.com/PolicyEngine/microcosm-dynamics/pull/540
[pr545]: https://github.com/PolicyEngine/microcosm-dynamics/pull/545
[pr546]: https://github.com/PolicyEngine/microcosm-dynamics/pull/546
[pr552]: https://github.com/PolicyEngine/microcosm-dynamics/pull/552
[pr555]: https://github.com/PolicyEngine/microcosm-dynamics/pull/555
[pr556]: https://github.com/PolicyEngine/microcosm-dynamics/pull/556
[pr557]: https://github.com/PolicyEngine/microcosm-dynamics/pull/557
[pr558]: https://github.com/PolicyEngine/microcosm-dynamics/pull/558
[pr559]: https://github.com/PolicyEngine/microcosm-dynamics/pull/559
[pr560]: https://github.com/PolicyEngine/microcosm-dynamics/pull/560
[pr561]: https://github.com/PolicyEngine/microcosm-dynamics/pull/561
[pr562]: https://github.com/PolicyEngine/microcosm-dynamics/pull/562
[pr563]: https://github.com/PolicyEngine/microcosm-dynamics/pull/563
[pr564]: https://github.com/PolicyEngine/microcosm-dynamics/pull/564
[pr565]: https://github.com/PolicyEngine/microcosm-dynamics/pull/565
[pr566]: https://github.com/PolicyEngine/microcosm-dynamics/pull/566
[pr567]: https://github.com/PolicyEngine/microcosm-dynamics/pull/567
[pr568]: https://github.com/PolicyEngine/microcosm-dynamics/pull/568
[pr570]: https://github.com/PolicyEngine/microcosm-dynamics/pull/570
[pr572]: https://github.com/PolicyEngine/microcosm-dynamics/pull/572
[pr573]: https://github.com/PolicyEngine/microcosm-dynamics/pull/573
[pr574]: https://github.com/PolicyEngine/microcosm-dynamics/pull/574
[pr575]: https://github.com/PolicyEngine/microcosm-dynamics/pull/575
[pr577]: https://github.com/PolicyEngine/microcosm-dynamics/pull/577
[pr579]: https://github.com/PolicyEngine/microcosm-dynamics/pull/579
[pr581]: https://github.com/PolicyEngine/microcosm-dynamics/pull/581
[pr583]: https://github.com/PolicyEngine/microcosm-dynamics/pull/583
[pr584]: https://github.com/PolicyEngine/microcosm-dynamics/pull/584
[pr585]: https://github.com/PolicyEngine/microcosm-dynamics/pull/585
[pr586]: https://github.com/PolicyEngine/microcosm-dynamics/pull/586
[pr588]: https://github.com/PolicyEngine/microcosm-dynamics/pull/588
[pr594]: https://github.com/PolicyEngine/microcosm-dynamics/pull/594
[pr595]: https://github.com/PolicyEngine/microcosm-dynamics/pull/595
[pr602]: https://github.com/PolicyEngine/microcosm-dynamics/pull/602
[pr603]: https://github.com/PolicyEngine/microcosm-dynamics/pull/603
[pr604]: https://github.com/PolicyEngine/microcosm-dynamics/pull/604
[pr607]: https://github.com/PolicyEngine/microcosm-dynamics/pull/607
[pr611]: https://github.com/PolicyEngine/microcosm-dynamics/pull/611
[pr613]: https://github.com/PolicyEngine/microcosm-dynamics/pull/613
[pr615]: https://github.com/PolicyEngine/microcosm-dynamics/pull/615
[pr616]: https://github.com/PolicyEngine/microcosm-dynamics/pull/616
[pr617]: https://github.com/PolicyEngine/microcosm-dynamics/pull/617
[pr618]: https://github.com/PolicyEngine/microcosm-dynamics/pull/618
[pr625]: https://github.com/PolicyEngine/microcosm-dynamics/pull/625
[pr626]: https://github.com/PolicyEngine/microcosm-dynamics/pull/626
[pr627]: https://github.com/PolicyEngine/microcosm-dynamics/pull/627
[pr628]: https://github.com/PolicyEngine/microcosm-dynamics/pull/628
[pr629]: https://github.com/PolicyEngine/microcosm-dynamics/pull/629
[pr630]: https://github.com/PolicyEngine/microcosm-dynamics/pull/630
[pr631]: https://github.com/PolicyEngine/microcosm-dynamics/pull/631
[pr632]: https://github.com/PolicyEngine/microcosm-dynamics/pull/632
[pr633]: https://github.com/PolicyEngine/microcosm-dynamics/pull/633
[pr635]: https://github.com/PolicyEngine/microcosm-dynamics/pull/635
[pr639]: https://github.com/PolicyEngine/microcosm-dynamics/pull/639
[pr643]: https://github.com/PolicyEngine/microcosm-dynamics/pull/643
[pr644]: https://github.com/PolicyEngine/microcosm-dynamics/pull/644
[pr645]: https://github.com/PolicyEngine/microcosm-dynamics/pull/645
[pr646]: https://github.com/PolicyEngine/microcosm-dynamics/pull/646
[pr648]: https://github.com/PolicyEngine/microcosm-dynamics/pull/648
[pr649]: https://github.com/PolicyEngine/microcosm-dynamics/pull/649
[pr656]: https://github.com/PolicyEngine/microcosm-dynamics/pull/656
[pr657]: https://github.com/PolicyEngine/microcosm-dynamics/pull/657
[pr658]: https://github.com/PolicyEngine/microcosm-dynamics/pull/658
[pr659]: https://github.com/PolicyEngine/microcosm-dynamics/pull/659
[pr661]: https://github.com/PolicyEngine/microcosm-dynamics/pull/661
[pr663]: https://github.com/PolicyEngine/microcosm-dynamics/pull/663
[pr664]: https://github.com/PolicyEngine/microcosm-dynamics/pull/664
[pr667]: https://github.com/PolicyEngine/microcosm-dynamics/pull/667
[pr668]: https://github.com/PolicyEngine/microcosm-dynamics/pull/668
[pr671]: https://github.com/PolicyEngine/microcosm-dynamics/pull/671
[pr673]: https://github.com/PolicyEngine/microcosm-dynamics/pull/673
[pr679]: https://github.com/PolicyEngine/microcosm-dynamics/pull/679
[pr683]: https://github.com/PolicyEngine/microcosm-dynamics/pull/683
[pr687]: https://github.com/PolicyEngine/microcosm-dynamics/pull/687
