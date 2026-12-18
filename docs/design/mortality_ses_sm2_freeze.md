# SM2 freeze: sources, mappings, joint route, paths and conformance

*Design record, 1 November 2026, branch `mgf-sm2-freeze-20261101`, written
from `origin/master` `1808285925a069143047ae7e7bb2412012db0ad7` by the
mortality, groups and financing lane's SM2 freeze job (Subfleet build,
Claude Code, Opus 5.5).*

*Revised 3 November 2026 by the same lane's fix round 1 (Subfleet build,
Claude Code, Opus 5.5), which answers independent review r1 and changed
only this file; §13.6 records what that round read and fetched.*

*Revised 7 November 2026 by fix round 2 (Subfleet build, Codex, GPT-6).
This round answers review r2; §13.7 records its reads and checks.*

*Revised 14 December 2026 by fix round 3 (Subfleet build, Codex, GPT-6).
This round answers review r3 and adopts its three rulings (§13.8).*

*Revised 15 December 2026 by fix round 4 (Subfleet build, Codex, GPT-6).
This round answers review r4 and leaves the Appendix III pin open (§13.9).*

## 1. Status and authority

**This record freezes SM2 under section 5.1 of the lane design**
(`docs/design/mortality_groups_financing.md`), which requires the record
to freeze source hashes, module versions, seeds, populations, estimands,
tolerances and alternatives before anyone computes a real-data outcome. **It is not a
registration on #42, and it claims no blind status.** The freeze and
revision jobs inspected the copies, excerpts and listings identified
in §13. Those jobs and this record count as exposed. Nothing here
feeds a blind role. The fit must finish §11's deferred pins first.

- **Verification class.** External-target conformance (design §3.2).
  Only admission would earn "calibrated, not validated" for reproducing
  the targets the fit used. That would show reproduction,
  never predictive accuracy. SM2 claims **no prospective prediction
  origin and no unused holdout** (S0.1 section 2.4). The held-out test of
  the gradient is SM3.
- **Authority.** Max approved the lane design, with its methodology, on
  23 October 2026 (decision d1922). S0.1's audit
  (`docs/design/s0_1_source_audit.md`, #588, merged 1 November 2026) is
  this record's input; its section 2 is SM2's record. Its header says a
  review and the gate's registration "confirm or amend" each
  **[proposed]** item before anyone computes an outcome, and "may tighten or
  rescope it but never loosen it". This record tightens or rescopes in
  the places section 2's table names. Fix round 1 weakened the frozen
  disagreement consequence; fix round 2 restores it throughout (§10).
  The operative rules here loosen no frozen requirement.
- **Rulings that bind this record, unamended.**
  - **Q4:** within each single age × sex × year cell, SM1's normalizer
    scales relative risks to the baseline's expected deaths
    (`src/populace_dynamics/mortality_ses/normalizer.py:328–382`).
  - **Q5:** lifetime earnings is the primary dimension; education and race
    and Hispanic origin are further dimensions of the same model.
  - **Q6:** the gradient holds at its last observed level as the primary
    path; a widening path is a registered alternative.
  - **Q11:** SM owns death alignment.
- **What it computes.** Nothing. This record states no fitted
  coefficient, no contrast between categories, no life expectancy and no
  comparison between sources' gradients, and it prints no source table
  value. It names tables, pages, age bands, years and categories. §11.7 also names invented test inputs.
  Every number in it is a year, an age, a page or line, a count of table
  cells, targets, files, PDF objects or drawing operators, a file's byte
  size or hash, a code from a codebook, a tolerance the design or S0.1
  sets, an invented fixture value, a rule, constant or seed this record sets, or a constant it
  derives from those (the Bonferroni critical values and the widening
  they imply).
- **Data.** Neither the freeze job nor any fix round opened a PSID, HRS,
  SIPP, NHIS or ACS microdata file, and none computed anything on real
  data. PSID use follows the project's data-access record. This record
  uses and compares no DYNASIM, Urban Institute or PWBM material, which
  reaches these gates only through a validation lane (S0.1 scope). CBO
  publication 49659 stays closed; its methods count as open until a
  validation lane supplies a bounded definitions-only extract.
- **Current eligibility, before any fit.** OACT random variation and LMF
  perturbation remain open. Both propagate through JR-C to every derived
  earnings and race e65 member (§9.3); lifetime earnings, race and
  Hispanic origin, and SM2 cannot pass until the components each member
  needs close. Education keeps a separate reconstruction-conformance
  status subject to the other requirements; option (b) leaves its 85+
  targets inconclusive too (§4.5). Option (b) stops the entire JR-C solve
  at preflight, including earnings. Deliver supported source estimates
  and extraction checks. Flag missing joint products as unavailable,
  retaining members and point failures (§6.3). No reduced primary or
  calibrated label. Ruling 1 permits only computed diagnostic intervals with §9.3's labels.
  Section 9.7 counts component eligibility with other issues resolved;
  it reports no real-data verdicts. A post-outcome closure requires a new
  registered version preserving the first attempt (§9.3, §10).
- **Coverage (r3 ruling 3).** This version registers neither a simultaneous
  coverage justification nor a deterministic enclosure. Every member
  that passes its point check stays inconclusive, even after a successful
  reconstruction. Approximate intervals serve only as diagnostics. Only a
  reviewed, recorded amendment before any outcome can supply the missing
  justification or enclosure (§9.3, §9.5). No dimension or SM2 can pass.
- **Markers.** **[frozen here]** marks a decision this record makes.
  **[frozen, S0.1 §x]** keeps a decision S0.1 already froze, with its
  pointer. **[open]** marks an item this record leaves unsettled and names
  what settles it.

## 2. Item table

S0.1's section 2 runs from line 324 to line 707 of the audit at
`18082859`. This command recounts its bracketed markers that contain
"proposed" or "open":

```
sed -n '324,707p' docs/design/s0_1_source_audit.md \
  | grep -oE '\[[^]]*(proposed|open)[^]]*\]' | wc -l
```

It returns **20**. The rows S2-01 to S2-20 below take them in the audit's
order. A word search over the same lines
(`awk 'NR>=324 && NR<=707 && /(^|[^a-z])(open|proposed|pending|unsettled)([^a-z]|$)/'`)
finds five more lines that call something open or proposed without a
bracketed marker; rows S2-21 to S2-25 cover them, so the table has
**25 rows**. Where a row says "tightened" or "rescoped", the change is
narrower than S0.1's proposal or adds a requirement; no row loosens one.

| Row | Audit line | S0.1 item | Resolution | Where | State |
|---|---|---|---|---|---|
| S2-01 | 424 | **[proposed]** mapping assumption: OACT rate ratios used directly as annual-q multipliers, reported with the dynamic-AIME versus frozen-rank distinction and the beneficiary population difference | Confirm annual-q multiplication as M-E2. Tighten reporting of monthly exposure, the activation exception, rank and age bases, upper-age cohort truncation, transferred bands and beneficiary differences (M-E3–M-E5). Deployment treatment after conversion depends on configuration | §3.1, §4.1, §6.6, §10 | frozen here |
| S2-02 | 440 | **[open]** availability of earlier NCHS education editions | Rescope the primary to national 2018–2022. Require every fitted year and retain missing members. For E-S1 use only reporting states plus DC with the 2003 certificate. Match I–8 to main-report VIII for 2010–2014 and I–6 to I–12 or I–20 thereafter. Withdraw only the affected optional year on absence or bad layout. Tighten U3 with positive same-year normalized PUMS shares and published denominator centering. The 1 November listing ends at 2022 | §3.2, §9.3, §10, §11.6 | frozen here |
| S2-03 | 474 | **[open]** harmonization of earlier NHIS years | Rescope to 2009–2018 sample adults. Require anchor layouts (2009, 2016 and 2018) and NHIS/LMF files. Omit an incompatible intervening survey year with a label. Pool by retained year count and actual support. Tighten linkage, nesting, survey design and draw checks. Use lossless adult joins, final annual U4 weights and separate contrast domains with event-free ages omitted. Changed pinned bytes stop the run first | §3.4, §4.5, §9.3, §10, §11.6 | left open in round 4 because year-specific key construction lacks the required Appendix III pin. Verify the instructions and layouts and check the joins before use |
| S2-04 | 481 | **[open]** a three-dimension joint gradient conditional on lifetime earnings | Freeze the JR-C proxy route, not identification of the dependence. Tighten with preflight at all fifteen knots. Option (b) prevents a complete solve, including earnings. A supported disagreement removes all competing fitted roles. Require compatibility by pair. An unresolved comparison blocks each touched dimension | §4.5, §6, §10 | frozen here |
| S2-05 | 511 | **[open mapping]** Cristia's odds ratios | Tighten conversion through M-C1–M-C3 reference probabilities and ratios of weighted means. Use pooled slopes for unavailable contrast z statistics and the separate hazard split only as a source diagnostic. Require Cristia Tables 1–6 for their respective diagnostics | §4.4, §5, §6.4, §11 | frozen here |
| S2-06 | 520 | **[proposed]** CBO 41681 as context only | Confirmed. It supplies the reason the widening alternative leaves race and Hispanic origin flat (pp. 1–2), with p. 1's qualifier that the black–white gap held for men and narrowed for women, and no coefficient or target | §3.1, §7.4 | frozen here |
| S2-07 | 538 | **[proposed schema]** dimensions, columns, categories, references and unclassified treatment | Confirmed against `mortality_ses/specification.py`; tightened to one unclassified string per dimension, a fixed category order, and a crosswalk per source. `R_ref`'s persons under 25 hold the reference categories by rule, labeled `reference_below_25` (§6.2, §8.1). The ACS crosswalk maps every `SCHL`, `HISP` and `RAC1P` code in the 2010–2019 and 2021–2024 dictionaries; fix round 2 also confirms 2020's experimental code lists (§8.2). Tighten checks on the mapped fields against each year's pins with the canonical 2020 entry under (iii) independently of income borrowing. NHIS `HISPAN_I` 00–11 map to `hispanic`, following S0.1's frozen reading, with 10 and 11 unclassified in X-R1 | §6.2, §8, §10 | frozen here (2020 code-list item closed in fix round 2) |
| S2-08 | 564 | **[proposed loader]** OACT contrasts `log(r_q) − log(r_q3)`, band expansion, a source-year matrix that says what happens before a band first appears | Confirmed; tightened with the band-backcast rule, the figure-year rule and two independent table transcriptions. Investigate A2 non-overlap without presuming its cause | §3.1, §4.1, §5, §9.1 | frozen here |
| S2-09 | 570 | **[open]** earnings ages below 62 and 90–120 | Frozen: the 62–64 coefficient holds down to age 25 and the age-25 value below; the 85–89 coefficient holds up to 120; five registered sensitivities with explicit T-E2 guards and T-E4 boundaries. `R_ref` holds everyone under 25 at the reference categories, so the values below 25 reach no one in the fit (§6.2) | §5, §6.2 | frozen here |
| S2-10 | 579 | **[open]** terminal 100+ rule and any unsupported other-group coefficient | Frozen: race contrasts at 100–120 hold the age-99 contrast, and the fit reads no contrast from the 100+ interval; the e65 targets read that interval's `Tx` and `lx` for NCHS's closing only (§9.2); `other_non_hispanic` uses NHIS–LMF where identified. Fix round 2 narrows that input: its unidentified 85+ targets cannot pass (§4.5). NCHS's AIAN and Asian tables remain beside the fit as a partial group with explicit T-R2 weighting and closing, only as a diagnostic using annual inputs for 2019–2024 and the 2019 backcast. Neither T-R2 nor T-D1 supplies joint inputs | §4.3, §5, §9.2 | frozen here |
| S2-11 | 587 | **[open]** extraction and digitization of the 2022 gradient, its uncertainty, complete coverage | Frozen: vector extraction of Study 129 Figures 7–12, validated against Tables 7–12 at every table year, with a digitization half-width the validation sets; complete tables required at every knot but unavailable under §6.3. Tighten required table checks under (ix) | §7.1–7.3, §10 | frozen here |
| S2-12 | 591 | **[open]** widening `CoefficientPath`: slope, origin, ages, caps; knot years and synchronization | Frozen: origin 2024, slopes from a frozen estimator on OACT's pre-pandemic annual figures, caps of 30 years and a 1.5 multiplier, race held flat; annual knots 2010–2024 with one synchronization rule. Withhold P-WIDEN for zero mean spread or missing primary. Limit expected-death accounting to feasible cells at fixed inputs. Disclose P-PRE’s 2020 backcast exception | §7.3–7.5 | frozen here |
| S2-13 | 602 | **[proposed]** `unclassified_rule="reference"` for SM3's overall denominator | Confirmed for SM3; `refuse` for conformance runs and for any projection until the frame carries the attributes. On `R_ref`, `refuse` applies after the under-25 rule and the ACS crosswalk, which map every code the dictionaries read list (§6.2, §8.2) | §8.3 | frozen here |
| S2-14 | 606 | **[open: identification]** marginal contrasts do not determine mutually adjusted coefficients; freeze a joint route and its reference distribution | Freeze JR-C and the ACS proxy distribution, separate ordered logits by file year, sex and age group with signed replicate totals and explicit donors, and M-H1. Tighten support, rank and preflight checks. Weight by population and recipient age masses as applicable. JR-D and the proxy multipliers test dependence assumptions without establishing bounds. Option (b) stops the full solve. A justified disagreement leaves competitors only as sensitivities. JR-A supplies a heuristic start. JR-B, JR-D and JR-E require their own support. JR-C-IND and JR-C-W test copy and proxy assumptions | §4–§6, §10 | frozen here |
| S2-15 | 629 | **[open]** exact release dates of any earlier NHIS cohort used | Left open. The linked-mortality `.dat` files carry the listing date 26 April 2022; each NHIS year's release date settles from that year's survey description, which the fit job records. Nothing in SM2 depends on it, because SM2 claims no prospective origin | §3.4 | left open; settled by the fit job's per-year release ledger |
| S2-16 | 641 | **[frozen tolerance; proposed operationalization]** e65 target from source ratios on one baseline, with a fixed reference population, marginalization and tail rule | Retain 0.1 year. Tighten with age-65 inputs, pre-score domain checks, positive-survival comparisons with stable numerical tests and an explicit other-group aggregation approximation. Fix round 2 tightens the operationalization: it converts the other-group source hazard before baseline rescaling, names the open-interval central-rate assumption, and adds the tail extraction fields. Corrected in fix round 1 to keep NCHS's age and closing conventions, which S0.1 requires (audit lines 647–648) and the first draft dropped: the race and Hispanic-origin targets close NCHS's "100 and older" interval as NCHS does, and the model side keeps the repository's closing, so a mismatch in the tail reaches the test. The earnings targets keep the fixed tail rule S0.1 asks of OACT (audit lines 643–646) | §9.2, §11.7 | frozen here (operationalization); tolerance frozen, S0.1 §2.5 |
| S2-17 | 649 | **[open]** whether the different source populations and baselines can satisfy the targets together | Option (b) leaves at most 243 of 247 targets per sex and knot. Require population, category, age and calendar compatibility across 98 comparison slots. Report supported estimates and extraction checks. Mark uncomputed joint results unavailable. No reduced primary or calibrated label | §4.5, §6.3, §9, §10 | left open pending a reviewed identification amendment and then a supported full fit under §9 |
| S2-18 | 659 | **[open until the loader plan is frozen]** the critical family's integer size and which joint-survey targets it holds | Frozen and tightened: **6,884** targets, itemized and machine-counted in §9.7; retain missing members and check each kind and the union of barred IDs independently. Test exact generator output | §9.4, §9.7 | frozen here |
| S2-19 | 677 | **[proposed named procedure]** `SM2_SOURCE_RECONSTRUCTION_AND_CLUSTER_BOOTSTRAP` | Tighten the procedure with draw, precision and coverage checks. Keep the first qualifying prefix per series. Specify who drafts, accepts and records amendments. Freeze the diagnostics and verdict rule. Move admission evidence from frozen to open because the approximation establishes neither simultaneous coverage nor deterministic enclosure. Every in-tolerance point stays inconclusive. Preserve failures and the first attempt | §1, §9, §10 | left open for simultaneous justification or enclosure by reviewed, recorded pre-outcome amendment |
| S2-20 | 688 | **[proposed suppression]** at least 100 unweighted persons per published microdata subgroup | Tighten with 20 deaths per published death cell, distinct contributors before expansion, joint complementary review of releases and all agent-visible outputs including errors and aborts for NHIS/LMF and ACS | §10, §11.4–11.5 | frozen here |
| S2-21 | 353 | Unmarked: CBO 49659's "safely bounded definitions remain open" | Left open as the brief requires; SM2 uses no part of 49659 | §3.1 | left open; settled by a validation lane's definitions-only extract |
| S2-22 | 523 | Unmarked: "CBO 49659's mixed-source methods remain open pending a safely bounded definitions-only extract" | Same item as S2-21 | §3.1 | left open; as S2-21 |
| S2-23 | 588 | Unmarked: "A 2020 table-only path is a proposed registered sensitivity" | Confirm P-TABLE only as a sensitivity with its own support checks. Publish supported products only. Failed digitization stops SM2 and goes to Max | §7.3, §10, §12 | frozen here |
| S2-24 | 669 | Unmarked: a source that does not publish the uncertainty a target needs leaves that item "open or inconclusive" | Both open components reach all 150 earnings and 120 race e65 members. Omit and label both in numeric diagnostics. The direction of error remains unknown. Withhold the OACT Poisson sensitivity. ACS variance also requires all 80 valid replicates for each affected product. Exempt only identical-target reconstruction residuals within successful refits at every imposing knot. No coverage exemption. Preserve point failures. Ruling 1 permits only computed diagnostics with verdicts, components, exemptions and coverage limits. No coefficient interval. Later closure requires a new version retaining the first attempt | §1, §9.3–§9.7, §10 | left open for published uncertainty, sufficient deaths or exposure, or reviewed residual-specific invariance via recorded amendment. Restricted-use LMF needs a prior exclusion amendment |
| S2-25 | 698 | Unmarked: "`SOURCE_UNAVAILABLE` / open identification applies to the complete modern three-dimension joint source and missing source-age mappings" | Tighten with hash precedence, required versus optional checks, whole-year versus income-only ACS handling, and (viii) preflight, date, survey, signed-total, denominator, NHIS convergence, rank, probability and invalid-draw stops. Add (ix) for missing execution pins, baseline or required Study 129 tables. Keep every required member and all numerical gate failures | §4.5, §6, §8, §9, §10 | frozen here |

**Counts.** This record freezes 18 of 25 items and leaves seven open
(S2-03, S2-15, S2-17, S2-19, S2-21, S2-22 and S2-24). Only S2-03
changes state in round 4. The linkage procedure requires Appendix III,
whose pin remains open. Round 3 reopened S2-19 because its diagnostic
procedure cannot supply admission evidence.
Section 12 separately refers a digitization failure to Max.
The frozen option (b) procedure explicitly leaves the eight NHIS 85+
members unidentified; the row-state count does not count them as closed.
The procedure in S2-19 leaves coverage open. Every in-tolerance
point stays inconclusive under §9.5, independently of S2-24.
S2-24's open components prevent lifetime earnings, race and Hispanic
origin, and SM2 from passing until their required dependencies close.
Education has a separate reconstruction status subject to other limits,
including §4.5's unidentified 85+ members. The fit reports every dimension's
status (§9.5). S2-02 and S2-03 retain fit-job checks for the NCHS education
and intervening NHIS layouts. Round 2 closed the 2020 code-list
question in S2-07. Round 3 restores its schema failure rule.

## 3. Source-year matrix

Section 13 distinguishes inspected copies from listings and hashes
alone. Section 11.6 identifies deferred files. "Fit" denotes an intended
calibration target conditional on support, "beside" a separate
comparison and "context" a reason only. A "reference" supplies the
population or baseline.
S0.1's design line requires at least one source not used in fitting,
reported beside the fit; this record names one or more for each dimension
(§3.6). **[frozen here]** for every role and year rule in this section.

### 3.1 Lifetime earnings

| Source | Table or figure, PDF page | Categories | Sex | Age bands | Years published | Role |
|---|---|---|---|---|---|---|
| OACT Actuarial Study No. 129 (December 2024, Figure 6 corrected June 2025) | Tables 7–12, relative mortality ratios (RMRs), pp. 27–32 (PDF page equals printed page) | Lowest, 2nd, 3rd, 4th and Highest AIME quintile, Total, and a share row ("Percentages represent the share of workers in that sex and age group") | Male, female | 62–64, 65–69, 70–74, 75–79, 80–84, 85–89 | 1995, 2000, 2005, 2010, 2015, 2020 | Fit at 2010, 2015 and 2020 |
| Study 129 | Figures 7–12, RMRs by band, pp. 33–38, one figure per band with a men's and a women's panel and five series | Five quintiles | Male, female | One band per figure | Each calendar year 1995–2022 | Fit at 2011–2014, 2016–2019, 2021–2022 (from each band’s first table year) |
| Study 129 | Tables 1–6, death rates, pp. 15–20 | As Tables 7–12 | Male, female | As Tables 7–12 | As Tables 7–12 | Cross-check only (§9.1): ratios of printed rates must agree with printed RMRs within both rounding intervals |
| Study 129 | Figures 1–6, death rates, pp. 21–26 | Five quintiles | Male, female | One band per figure | 1995–2022 | Not used |
| OACT Actuarial Study No. 124 (April 2018) | Tables 4–8, RMRs by AIME quintile, pp. 11–15; Tables 9–13, hypothetical-worker intervals, pp. 21–25 | Five quintiles and Total; five intervals | Male, female | 62–64 to 80–84 and a Total column | 1995, 2000, 2005, 2010, 2015 | Beside (different cohort coverage on the June 2017 MBR, birth cohorts 1930 and later, p. 6) |
| Cristia (2007), CBO Working Paper 2007-11 | Tables 1–2, inputs to JR-D weights, PDF pp. 36–37, Tables 3–4, age-standardized mortality ratios, PDF pp. 38–39; Tables 5–6, logistic regressions, PDF pp. 40–41 | Lifetime-earnings quintiles (own and household); race and ethnicity; education; marital status | Men (Tables 3, 5), women (Tables 4, 6) | 35–75, 35–49, 50–64, 65–75 | Person-years 1983–2003 | Beside, and sensitivities JR-D (§6) and T-E2 (§5) |
| CBO publication 41681 (17 April 2008) | pp. 1–3, Figures 1–2 | Synthesis | — | — | — | Context (§7.4 reason) |
| CBO publication 49659 (7 November 2014) | — | — | — | — | — | Closed and unread. Methods remain unresolved until a validation lane supplies a bounded definitions-only extract |
| OACT presentation, Tiffany Bosley, 14 January 2025 | Slides 1, 3, 23 | — | — | — | — | Identity of the January 2025 update only (S0.1 §2.1) |

**Bands and years in Study 129.** Keep the published schedule.
For band `[a1,a2]` the first table year is `1993 + (a2 − 62)`.
That gives 62–64 from 1995, 65–69 from 2000, 70–74 from 2005,
75–79 from 2010, 80–84 from 2015 and 85–89 from 2020. Earlier
table cells show a dash. Study 124 Tables 4–8 share that schedule
through 2015. It establishes availability only.

**Cohort truncation.** Both studies assign exposure by month at age
last birthday. Study 124 admits births from 1930 (pp. 5–6). Study 129
excludes workers reaching 62 before 1993 (pp. 3, 5–6). At the upper
age in each band's first year, Study 129 lacks the months before the
1930 cohort's next birthday. For example, an otherwise eligible active
worker born in July 1930 can contribute January–June at age 64 in
1995 only to Study 124, likewise at 69, 74, 79 and 84 in the next
four table years. Label each first Study 129 band-year cohort-truncated.
Transferring it to the whole band and using its backcasts are
assumptions. Retain all 63 fitted band-years and 50 vintage slots.

**Printing.** Tables 7–12 print RMRs to two decimals and the share row to
one decimal; Tables 1–6 print rates to four decimals (counted from the
text layer without reading values: 252 two-decimal and 252 four-decimal
quintile-or-total cells, which equals 21 band-years × 2 sexes × 6 rows).

**Figures as vector content.** Page 34's content stream holds 1,281
line-to and 846 move-to operators and no raster plot image; pages 34–38
list no image object at all, and page 33 lists only 14 small 16 × 16
stencils and one 192 × 2493 ccitt image (`pdfimages -list`). A digitizer can
therefore recover the annual series from path coordinates (§7.2).

**Appendix lettering.** The body text places Tables 7–12 in Appendix E
and Figures 7–12 in Appendix F (pp. 7–9), but the printed headings read
"D. Age Group Death Rate Figures" (p. 21) and "E. Age Group Relative
Mortality Ratios by AIME Quintile Levels" above Figure 7 (p. 33), and
Tables 7–12 carry no letter (p. 27). This record cites tables and figures
by number and page only.

**Before a band first appears.** For a knot year earlier than a band's
first table year, the band's targets take their values from that
first year (`BAND_BACKCAST_HOLD_FIRST`): 80–84 for 2010–2014 from 2015,
and 85–89 for 2010–2019 from 2020. These copies are assumptions, not
published values; they enter no critical-family count as new targets
(§9.4), and §5 registers the alternative, T-B1. The fit records, and never fits, a
figure point plotted in a year before its band's first table
year.

### 3.2 Education

| Data year | Report | Education table, PDF page | Population and SE table, PDF page | Coverage | Role |
|---|---|---|---|---|---|
| 2010 | NVSR 61(4) | Internet I–8 | Table VIII, main report p. 112 | 31 reporting states plus DC, 2003 certificate | E-S1 only |
| 2011 | NVSR 63(3) | Internet I–8 | Table VIII, main report p. 114 | 33 reporting states plus DC, 2003 certificate | E-S1 only |
| 2012 | NVSR 63(9) | Internet I–8 | Table VIII, main report p. 112 | 38 reporting states plus DC, 2003 certificate | E-S1 only |
| 2013 | NVSR 64(2) | Internet I–8 | Table VIII, main report p. 114 | 39 reporting states plus DC, 2003 certificate | E-S1 only |
| 2014 | NVSR 65(4) | Internet I–8 | Table VIII, main report p. 116 | 43 reporting states plus DC, 2003 certificate | E-S1 only |
| 2015 | NVSR 66(6) | Internet I–6 | Internet I–12 | 46 reporting states plus DC, 2003 certificate | E-S1 only |
| 2016 | NVSR 67(5) | Internet I–6 | Internet I–20 | 49 reporting states plus DC, 2003 certificate | E-S1 only |
| 2017 | NVSR 68(9) | Internet I–6 | Internet I–20 | 49 reporting states plus DC, 2003 certificate | E-S1 only |
| 2018 | NVSR 69(13) | Internet Table I–7, p. 15 | Internet Table I–19, p. 72 | United States | Fit |
| 2019 | NVSR 70(8) | Internet Table I–7, p. 15 | Internet Table I–19, p. 71 | United States | Fit |
| 2020 | NVSR 72(10) | Internet Table I–7, p. 20 | Internet Table I–19, p. 88 | United States | Fit |
| 2021 | NVSR 73(8) | Table 14, p. 87 | Table VIII, p. 133 | United States | Fit |
| 2022 | NVSR 74(4) | Table 14, p. 86 | Table VIII, p. 133 | United States | Fit |

- **Layout, 2018–2022.** Number of deaths, death rate and age-adjusted
  death rate for ages 25–34, 35–44, 45–54, 55–64 and 25–64, by sex (both,
  male, female) and three education levels: less than high school diploma
  or GED; high school diploma or GED; some college or collegiate degree;
  plus "not stated" in the counts. Rates are per 100,000 population; the
  population tables print each estimate with its standard error. This job
  read the 2018, 2020 and 2022 layouts with values masked and the 2019 and
  2021 titles only. The fit job checks each year's bands, sexes,
  categories and columns against §10's input table.
- **Limits stated by the source.** No data below 25 (schooling may be
  incomplete) and none at 65 and over ("reporting quality is poorer at
  older ages"), with completeness the technical notes state (NVSR 74(4)
  p. 127). The
  denominators come from 1-year ACS PUMS adjusted to July 1 resident
  control totals (p. 132), and the rates' standard errors combine Poisson
  variation in deaths with the ACS standard error (Formulas 9 and 10,
  p. 132). The 2020 denominators use the 2020 1-year ACS PUMS (NVSR 72(10)
  internet tables, p. 2).
  Keep each published category population as the point denominator.
  §9.3 transfers only relative same-year PUMS share changes.
- **No later edition.** The NVSR listing fetched on 1 November 2026 holds
  no *Deaths: Final Data for 2023*; its latest final-deaths report is NVSR
  74(4) for 2022. The last observed education year is therefore 2022.
- **E-S1 only, 2010–2017.** Select the reporting states plus DC using
  the 2003 U.S. Standard Certificate of Death on both sides. Exclude
  1989 and other incompatible groups. Match years, geography, sexes,
  bands and attainment categories. For replicate shares use that same
  geography. These populations differ from national coverage. The main
  reports list the internet tables (2010–2014 PDF pp. 17, 17, 16, 16,
  19 respectively, 2015 p. 19, 2016–2017 pp. 19–20). Listings do not
  verify table contents. §10 governs an absent or incompatible pair.
- **Ages 65 and over and the `some_college`/`college` split.** NCHS
  supplies neither (§4.2). NHIS–LMF supplies the split and supported
  older-age estimates only (§4.5).

### 3.3 Race and Hispanic origin

| Data years | Reports | Groups with life tables (each total, male, female) | Table numbers verified in this job |
|---|---|---|---|
| 2010–2017 | NVSR 63(7), 64(11), 65(8), 66(3), 66(4), 67(7), 68(4), 68(7) | Total; white; black; Hispanic; non-Hispanic white; non-Hispanic black (bridged race) | 2010 and 2017: Hispanic Tables 10–12, NH white 13–15, NH black 16–18 |
| 2018 | NVSR 69(12) | Total; Hispanic; NH white; NH black (single race) | Hispanic 4–6, NH white 7–9, NH black 10–12 |
| 2019–2024 | NVSR 70(19), 71(1), 72(12), 74(2), 74(6), 75(5) | Total; Hispanic; NH AIAN; NH Asian; NH black; NH white (single race) | 2019, 2022, 2023, 2024: Hispanic 4–6, NH AIAN 7–9, NH Asian 10–12, NH black 13–15, NH white 16–18 |

- **Layout.** Complete period life tables with single ages 0–99 and an
  open "100 and older" interval; columns `qx`, `lx`, `dx`, `Lx`, `Tx`,
  `ex`; `qx` printed to six decimals and `ex` to one (NVSR 75(5),
  pp. 2, 16–49). In NVSR 74(2) and 75(5) the male and female tables start
  on pp. 16 and 18 (total), 22 and 24 (Hispanic), 28 and 30 (AIAN), 34
  and 36 (Asian), 40 and 42 (black) and 46 and 48 (white).
- **Methods the source states.** Hispanic, NH white and NH black tables
  begin with 2006 data; AIAN and Asian NH tables begin with 2019 data
  (NVSR 75(5) p. 53). Single-race categories under the 1997 standards
  begin with 2018, replacing bridged race (pp. 1–2, 54). Rates carry a
  misclassification adjustment; Medicare data supplement ages 66–99 for
  the total, NH black and NH white tables only, and NCHS models old-age
  mortality for the Hispanic, AIAN and Asian NH tables (pp. 2, 54–55); the
  2008-onward method smooths death rates above about 85, at ages that
  depend on the group (p. 53). A Kannisto logistic model smooths the
  Medicare-blended rates at 85–99 and predicts them at 100–120 (p. 57); a
  Brass relational logit, with the white non-Hispanic age pattern as its
  standard, predicts the older ages of the Hispanic, AIAN and Asian NH
  tables (pp. 59–62). Every table then closes its "100 and older" row with
  `∞q100 = 1.0`, `∞d100 = l100` and `∞L100 = T100`, the sum of the
  extrapolated `Lx` for 100–120 (pp. 61–62).
- **Fit.** Hispanic, NH white and NH black for every knot year 2010–2024
  (bridged race through 2017, single race from 2018, both labeled). The
  2006–2009 tables lie before the first knot, and the fit does not use
  them.
- **The `other_non_hispanic` group.** No NCHS table covers it. AIAN and
  Asian NH tables leave out Native Hawaiian and Pacific Islander,
  multiracial and other people, and exist only from 2019, so a weighted
  average of them is not the full group (S0.1 §2.3). The fit takes this
  group's contrast from NHIS–LMF (§3.4); the record reports the
  AIAN-and-Asian composite for 2019–2024 beside it, labeled "partial
  group".

### 3.4 Public NHIS–LMF

- **Release.** The 2019 public-use linkage: NHIS 1986–2018 interviews,
  mortality follow-up through 31 December 2019 (description p. 1). The
  NCHS FTP listing fetched on 1 November 2026 holds
  `NHIS_<year>_MORT_2019_PUBLIC.dat` for 1986–2018, all dated
  26 April 2022, and no later public linkage. The Linked Mortality Files
  page (revised 7 July 2026) announces follow-up through 31 December 2022
  for NHIS 1986–2021, but only as restricted-use files; they stay
  excluded.
- **Window [frozen here]: sample adults interviewed 2009–2018.** Reasons:
  a single sample-adult universe with eligibility-adjusted weights
  `SA_WGT_NEW` (codebook p. 4); identical `EDUC1`, `HISPAN_I` and
  `RACERPI2` code lists in the 2009, 2016 and 2018 layouts; deaths
  potentially spanning 2009–2019 (actual support under §4.5).
  From 2015 through 2018 linkage eligibility covered sample adults
  and sample children. Among adults only sample adults qualified.
  Public mortality outcomes cover adults only (LMF description pp. 1–2).
- **Variables.** `EDUC1` (person file; 2009 layout p. 265, 2016 p. 296,
  2018 p. 294). Sample-adult layouts give `HISPAN_I`, `RACERPI2`
  and `AGE_P` (2009 pp. 7, 8, 10 and 2016/2018 pp. 8, 9, 11),
  `SEX` (2009 p. 6 and 2016/2018 p. 7), `SRVY_YR` (p. 1),
  `INTV_QRT` (p. 2), interim `WTIA_SA` (p. 4), final annual
  `WTFA_SA` (p. 5) in all three years and design
  variables `STRAT_P`/`PSU_P` (2009, p. 6) and `PSTRAT`/`PPSU` (2016 and
  2018, p. 6); `MORTSTAT`, `ELIGSTAT` (codebook p. 1), `DODQTR`, `DODYEAR`
  (p. 3), `SA_WGT_NEW` (p. 4); merge by `PUBLICID` (description p. 4).
  The description p. 4 and dictionary p. 1 refer to methodology
  Appendix III. Its pin for year-specific construction stays **[open]**
  until the fit records and verifies it before any linkage (§11.6).
- **What the public files do not hold.** Ages above 84 at interview
  (`AGE_P` is 85 for every older person), month and year of birth, and the
  flags that show whether NCHS imputed race or ethnicity (2018 survey
  description pp. 25–26); any lifetime-earnings history; deaths after
  2019. Some records carry synthetic follow-up time or cause (description
  p. 1).
- **Roles.** Fit: education contrasts at attained ages 65–74, 75–84 and
  85+, the `college`/`some_college` split at 25–64, and
  `other_non_hispanic` contrasts. Beside: education contrasts at 25–64
  and `hispanic` and `black_non_hispanic` contrasts, next to NCHS's.
- **Release dates of the 2009–2018 NHIS files** stay **[open]** (row
  S2-15); the fit job records each from that year's survey description,
  or "not stated" where a description gives none.

### 3.5 Reference population and baseline

- **Reference population (reference, not a target) [frozen here].** The
  Census Bureau's ACS 1-year PUMS person files for each knot year
  2010–2024, with their person weights and replicate weights. NCHS built
  its 2020 education denominators from the 2020 1-year PUMS (NVSR 72(10)
  internet tables, p. 2), and the fit uses that file too. The Census
  Bureau "did not release its standard 2020 ACS 1-year" PUMS because of
  the pandemic and released the file "with experimental weights and
  replicate weights" (its 2020 PUMS documentation page, §13.6); the fit
  labels the 2020 knot's reference population accordingly and records any
  further note. §6 defines the population built from these files. The
  first freeze job opened no ACS file or documentation. Fix round 1 read
  the ACS data dictionaries for 2010–2019 and 2021–2024, the subject
  definitions for 2010–2024 and the 2024 top-coded-values document
  (§13.6). Round 2 checked selected 2020 dictionary entries and
  variable-change text (§13.7). No round opened ACS microdata or
  verified the data URLs (§11.6).
- **Baseline [frozen, S0.1 §1.1].** OACT's TR 2026 single-age, sex and
  year `q` through the pinned accessor `data/tr2026.death_probability`,
  historical through 2023 and Alternative II from 2024, ages 0–120 with
  age 120 repeating age 119 (S0.1 §1.1 citing
  `baselines/tr2026_intermediate.py:154`). `BaselineYearAwareMortality`
  applies the year-`t` period `q` at the start-of-year age
  `t − 1 − birth_year` (`baselines/base.py:19–28`).

### 3.6 Roles by dimension

| Dimension | Fitted sources | Reported beside, not fitted | Context |
|---|---|---|---|
| Lifetime earnings | Study 129 Tables 7–12 and Figures 7–12 | Study 124 Tables 4–8; Cristia Tables 3–6 | CBO 41681 |
| Education | NCHS 2018–2022 (25–64); NHIS–LMF (65+, split) | NHIS–LMF at 25–64; Cristia Tables 3–6; NCHS 2010–2017 reporting-state tables | CBO 41681 |
| Race and Hispanic origin | NCHS life tables 2010–2024 (Hispanic, NH white, NH black); NHIS–LMF (`other_non_hispanic`) | NHIS–LMF `hispanic` and `black_non_hispanic`; NCHS AIAN-and-Asian composite 2019–2024; Cristia Tables 3–6 | CBO 41681 |

These fitted roles apply only while `GRADIENT_SOURCES_INCONSISTENT` has
not fired. On its trigger OACT remains primary and every competing
NCHS/NHIS source becomes a registered sensitivity, with no fitted role.
JR-C then lacks required education/race targets and stops under
`SOURCE_UNAVAILABLE`, open identification (§10); no OACT-only substitute
can satisfy Q5's three dimensions. The family keeps every member.

Treat all beside sources as exposed regardless of access status.
None supplies an unused holdout (§10, `EXPOSURE_UNRESOLVED`).

## 4. Mappings to SM1's `log_relative_risk`

SM1's coefficient is a **conditional** log relative risk against the
dimension's reference category, for one sex, single age 0–120 and path
year, added across the three dimensions and then normalized within each
age × sex × year cell (`mortality_ses/specification.py:199–254`,
`normalizer.py:328–382`). Every source publishes something else: a
**marginal** ratio between groups, or between a group and its whole
population, for a band or a single age. This section maps each published
quantity to a **marginal target** on a stated scale. Section 6 turns the
marginal targets into conditional coefficients. Each mapping below is
**[frozen here]**; each assumption carries its label into every report of
the fit.

**Common scale.** A target is `T = ln(H_g / H_ref)`, where `H_g` is
category `g`'s average annual probability of death over the target's ages,
weighted by the category's population at each single age, and `H_ref` is
the same for the reference category. Probabilities are annual `q` at the
start-of-year age that SM1 and the baseline use (`baselines/base.py:19–28`;
`mortality_ses/model.py:171–184`). This crude form matches the OACT and
NCHS education targets, which divide one category's crude rate within a
band by another's (Study 129 p. 5; NVSR 74(4) Table 14).

**NHIS targets: an age-standardized hazard ratio [frozen here].** NHIS's
estimator holds attained age fixed within each band through single-year
age terms (§4.5), so its hazard ratio is age-adjusted. A crude model-side
ratio would load any difference between two categories' age mixes onto
the category's coefficient. For an NHIS target the implied value is
therefore

`T_NHIS = ln( Σ_a W(a) μ̄_g(a) / Σ_a W(a) μ̄_ref(a) )`,

summed over the band's single ages, where `μ̄_g(a)` averages
`μ = −ln(1 − q)`, computed row by row from SM1's normalized `q`, over
category `g`'s rows at age `a` (within the target's subpopulation, rows
weighted by `w`), and `W(a)` is `R_ref(t)`'s total population of that sex
at age `a`: one fixed set of weights for both categories. Above the ACS
age top code, `W(a)` comes from §6.2's spread of top-coded records, so the
85+ band runs on single ages 85–120. The target side needs no weights:
under assumption M-H1 (§4.5) NHIS's ratio holds at every age of its band,
so any fixed standard returns it where the estimator identifies it. The
85+ targets remain unidentified under §4.5; that algebra does not supply
an age-allocation assumption. The sources read here give no reason to
prefer another standard; NHIS's own person-time would make the implied
value depend on survey records, while `R_ref(t)` is the population the
coefficients act on.

### 4.1 OACT relative mortality ratios (lifetime earnings)

- **M-E1, the target.** For sex `s`, band `B`, year `t` and quintile
  `k ∈ {q1, q2, q4, q5}`: `L_E(k) = ln RMR_k − ln RMR_q3`, from the printed
  RMRs of Tables 7–12 or the digitized RMRs of Figures 7–12. Labels map
  Lowest → `q1`, 2nd → `q2`, 3rd → `q3`, 4th → `q4`, Highest → `q5`.
  Each RMR divides a quintile's rate by the rate of all retired workers in
  that sex and band (Study 129 p. 5), so the "Total" denominator cancels
  in `L_E` and the contrast equals the log ratio of the two quintiles'
  rates. Its printing interval uses the transformed endpoints of both
  RMRs (§9.1).
- **M-E2, a rate ratio as a ratio of annual probabilities (assumption).**
  Study 129 divides deaths by exposure years. It credits a full year
  at death age except when activation occurs at that age. Then
  exposure begins at activation and continues to the end of that
  age period, excluding earlier months (p. 5, Appendix B pp. 13–14).
  That convention does not establish an initial-exposure probability
  for every rate. M-E2 assumes that a rate ratio multiplies annual `q`.
- **M-E3, dynamic rank versus frozen rank (assumption).** OACT sorts the
  retired workers with exposure in each year by AIME within sex and
  single year of age and cuts quintiles there (pp. 3–4), so the study ranks
  survivors anew at every age; the study notes that people in high quintiles
  at younger ages move into lower quintiles at older ages (p. 3). SM3's
  attribute is a frozen partial-career rank (S0.1 §1.2). The fitted
  coefficients are contrasts between dynamic-rank groups; applying them to
  frozen-rank attributes is assumption M-E3. No source here identifies the
  difference between the two contrasts.
- **M-E4, beneficiaries versus the whole population (assumption).** OACT's
  population includes retired-worker beneficiaries with a PIA, without
  WEP/totalization or older-formula records and without anyone previously
  entitled to disability benefits (pp. 3, 11); the 62–64 group consists of
  workers who claimed before their NRA and are likely less healthy than
  others that age (p. 6). Applying their contrasts to everyone, including
  people who never claimed, is assumption M-E4. In the fit, OACT targets
  apply to the reference population's Social Security recipients aged
  62–89 (§6.2), the nearest public stand-in. All reference rows stay
  free. In deployment with DI configuration, SM1 fixes entitled rows
  at baseline. Conversion alone fixes a row only under the default
  `post_conversion_mortality="di_origin"`, not `"population"`
  (`mortality_ses/model.py:124–160,188–222`,
  `engine/di_entitlement_rates.py:196–206`).
- **M-E5, age basis (assumption).** Study 129 ranks by calendar year
  minus birth year but allocates monthly exposure by age at last
  birthday (p. 5). SM1 uses start-of-year age (§3.5). Keep band
  `[a1,a2]` unchanged for the primary despite these differences and §3.1’s truncation.
  T-E4 (§5) shifts each band down one year.
- **M-E6, band to single ages.** One coefficient per quintile × sex ×
  band × knot, constant across the band's single ages; the reference
  population supplies the within-band composition (§6).

### 4.2 NCHS death rates by education

- **M-D1, the target.** For sex `s`, band `B ∈ {25–34, 35–44, 45–54,
  55–64}` and year `t`: `L_D(less_than_high_school) = ln q_LTHS − ln q_HS`
  and `L_D(some_college_or_more) = ln q_SC+ − ln q_HS`, where each `q`
  comes from the printed rate `m` (per 100,000, divided by 100,000) as
  `q = m / (1 + m/2)`. That conversion assumes deaths spread evenly over
  the year of age, the convention `data/life_table.py` uses for its
  closing rate (lines 21–28). The 25–64 and age-adjusted columns are not
  targets, because they repeat the band information.
- **M-D2, the pooled category.** "Some college or collegiate degree"
  pools SM's `some_college` and `college`. The model's pooled `q` over
  both categories, weighted by the reference population, matches its
  target, so NCHS identifies one combination of the two coefficients.
- **M-D3, the split.** NHIS–LMF supplies
  `ln(h_college / h_some_college)` at attained ages 25–64 by sex, pooled
  over retained follow-up within 2009–2019 and held constant over time (§4.5).
- **M-D4, ages 65 and over.** NHIS–LMF supplies marginal hazard ratios of
  `less_than_high_school`, `some_college` and `college` against
  `high_school` at attained ages 65–74, 75–84 and 85+, by sex, pooled and
  held constant over time where identified. The six required 85+ members
  remain unidentified/inconclusive under option (b), §4.5. An NHIS hazard
  `μ` maps to an annual probability
  as `q = 1 − exp(−μ)` (constant force within the year).
- **M-D5, degrees versus years (assumption).** NCHS and NHIS classify by
  highest diploma or degree; SM3's PSID attribute counts years (<12, 12,
  13–15, 16–17; S0.1 §1.2). A GED holder or a person with twelve years
  and no diploma can fall in different SM categories under the two
  definitions (S0.1 §2.3). This record maps degree-based sources by
  degree (§8.2) and reports the difference with every result.
- **Not stated.** NCHS computes category rates from stated education and
  counts "not stated" deaths only in the totals (Table 14 footnote 3), so
  the fit adjusts nothing for them and reports their share as a
  data-quality figure.

### 4.3 NCHS life tables by race and Hispanic origin

- **M-R1, the target.** For sex `s`, single age `a` from 0 to 99, and
  year `t`: `L_R(g, a) = ln q_g(a) − ln q_NHW(a)` for `g ∈ {Hispanic,
  NH black}`, from the six-decimal `qx` of the tables in §3.3.
- **M-R2, age basis.** NCHS's `qx` is the probability of dying between
  exact ages `x` and `x + 1` (NVSR 75(5) p. 2), the baseline's convention;
  the mapping is the identity.
- **M-R3, ages 100–120.** The "100 and older" interval holds no single-age
  `q`, so it supplies no contrast target (§5). The e65 targets alone read
  it, for NCHS's closing of the open interval: `e100 = T100 / l100` from
  the printed `Tx` and `lx` of that row (§9.2).
- **M-R4, `other_non_hispanic`.** NHIS–LMF supplies the marginal hazard
  ratio against `white_non_hispanic` at attained ages 25–44, 45–64,
  65–74, 75–84 and 85+, by sex, pooled and held constant over time where
  identified (fit). The two 85+ members remain unidentified/inconclusive
  under §4.5; no coarse top-code estimate supplies a fitted substitute.
  Beside it, for 2019–2024, the record reports `ln` of the ACS-weighted
  average of the AIAN and Asian NH `q` over the NH white `q`, labeled
  "partial group: no NHPI, multiracial or other people".
- **M-R5, bridged and single race (assumption).** 2010–2017 contrasts are
  bridged-race; 2018 onward are single-race; Hispanic origin does not
  change (NVSR 75(5) pp. 1–2, 54). SM's categories follow the single-race
  definitions (§8.2), and every path labels the 2017–2018 break. **A
  possible 2023–2024 change (label).** In NVSR 75(5), the 2024 tables,
  the notes under Tables 4 (p. 21), 5 (p. 23), 7 (p. 27), 8 (p. 29) and
  9 (p. 31), that is Hispanic total and male and AIAN total, male and
  female, state that NCHS applied updated classification ratios; the note
  does not appear under Table 6 (Hispanic female, p. 25), and NVSR 74(2)
  and 74(6) carry no such note. The 2024 Hispanic tables may therefore
  rest on a revised misclassification adjustment. P-PRIMARY holds the
  2024 level after the last knot (Q6, §7.1), so every path labels a
  possible 2023–2024 break for `hispanic`, and the AIAN-and-Asian
  composite beside the fit carries the same label for 2024. The fit
  reports the 2023–2024 change in the Hispanic contrasts beside the path
  and adjusts nothing for it.
- **M-R6, ratios to the total population.** For the e65 target only
  (§9.2), each group's `q` divides by the NCHS total-population `q` at the
  same age and year, and each group's open-interval `e100` divides by the
  total's.
- **Properties the source states and every report repeats:** the
  misclassification adjustment, the Medicare supplement at 66–99 for
  three groups only, modeled old-age mortality for the other groups, and
  smoothing above about 85 (§3.3).

### 4.4 Cristia's odds ratios (sensitivity and beside only)

**Log odds ratios never enter as log relative risks.** This section cites
Cristia's prose by printed page; the PDF page runs two higher (S0.1), and
the tables carry PDF pages (§3.1). Cristia's models predict death in the
next year with the bottom quintile as reference (printed p. 18). Tables 5–6 hold, for each sex and age range, a column with age
and birth year only (columns 1, 3, 5) and a column that adds race,
marital status and education (columns 2, 4, 6); the third specification
in Figure 2 (race and marital status) appears only as a plotted line.

- **M-C1, the reference population [frozen here].** For sex `s` and
  Cristia age range `b`, the reference population is the single ages in
  `b`, weighted by the stationary population `Lx` of TR 2026's
  historical period `q` for 1993 (the midpoint of Cristia's 1983–2003
  observation years; if the pinned historical file starts later, its
  earliest year, reported), with equal quintile shares. The ranges are 35–49,
  50–64 and 65–75. Tables 5–6 print the first range as "30-49", but the
  sample keeps ages 35–75 only (printed p. 8); this record reads it as 35–49 and
  reports the misprint.
- **M-C2, marginal earnings contrasts (columns 1, 3, 5).** At each age
  `a` in `b`, solve the intercept `α(a)` so that
  `0.2 × Σ_k expit(α(a) + ln OR_k) = q_base(s, a, 1993)`, with
  `OR_q1 = 1`. Then `p_k(a) = expit(α(a) + ln OR_k)`, and the band contrast
  against `q3` is `ln` of the `Lx`-weighted mean of `p_k` over that of
  `p_q3`. Quintiles map Bottom → `q1` through Top → `q5`.
- **M-C3, conditional contrasts (columns 2, 4, 6).** At a named reference
  profile (white, married, high school graduate, `q3`), solve `α(a)` so
  that the profile's probability equals `q_base(s, a, 1993)`; compute each
  category's probability at the profile with only that category changed;
  then compute each band contrast as
  `ln(Σ_a Lx(a) p_g(a) / Σ_a Lx(a) p_ref(a))`, the log ratio of
  M-C1-weighted mean predicted probabilities. Use `q3`, `high_school`
  and `white_non_hispanic` even though Cristia uses bottom earnings and
  less than high school. Use M-C1's same baseline year throughout,
  including its earliest-year contingency. For the §10 split diagnostic
  only, extend the 35–49 **odds ratios** down to 25–34 and recompute
  each intercept at its own age. Convert each conditional probability
  to `μ = −log1p(−p)`. Supply one sex-specific
  `log split = ln(Σ Lx μ_college / Σ Lx μ_some_college)` pooled over 25–64
  with the same stationary weights, as a sensitivity only. Never
  average band log ratios or feed a probability split to M-D3.
- **M-C4, category mapping (assumption).** Cristia's "White", "Black" and
  "Other Race" map to `white_non_hispanic`, `black_non_hispanic` and
  `other_non_hispanic`, and "Hispanic" to `hispanic`; Tables 3–4 list the
  four as one "Race and Ethnicity" block, and this job did not confirm
  that they are mutually exclusive.
- **M-C5, marginal group ratios (Tables 3–4).** Directly age-standardized
  one-year mortality ratios against all same-sex persons in the band
  (printed p. 14). Contrasts against a reference category are differences of
  their logs; they are rate ratios already and need no conversion.
- **M-C6, uncertainty.** Tables 5–6 print robust z statistics in
  parentheses, not standard errors (table notes), so
  `SE(ln OR) = |ln OR| / |z|`; a contrast whose printed z or odds ratio
  leaves this undefined carries no standard error. Tables 5–6 (PDF
  pp. 40–41) omit bottom quintile `q1`. The other earnings z statistics
  test against that bottom reference. They cannot test the M-C2
  predicted contrasts to `q3`. Do not impute covariance or reuse those
  statistics for a different comparison. Tables 3–4 print no uncertainty.
  Columns 2, 4 and 6 include marital status, which SM1 does not model.

### 4.5 The NHIS–LMF estimator

**[frozen here]** for the fit job; this job opened no NHIS record.

- **Persons and calendar support.** Start with 2009–2018 interviews.
  Check harmonization against §3.4 under §10's input table.
  Record all retained years and label each permitted omission
  "NHIS year dropped: layout".
  Before eligibility or domain filters, enumerate every sample adult
  in each retained interview year. Require exactly one person-file
  match on §9.3’s survey key. Construct character `PUBLICID` by the
  pinned Appendix III instructions for that year. Check valid format
  and uniqueness in each survey file and the LMF separately. Require
  exactly one matching LMF record per expected sample adult and
  verify preservation of the full expected key set. Account separately
  for extra LMF records outside the sample-adult universe (including
  earlier years). Missing instructions, malformed or duplicate keys,
  or any missing required match stop the NHIS estimator under (ii).
  Report only screened aggregates (§11.5).
  For sample adults with `ELIGSTAT = 1`, divide `SA_WGT_NEW` by the
  number of distinct retained interview years (ten only for the
  complete pool). Use that divisor for all estimates and replicates,
  including U4, which uses `WTFA_SA` only on the same eligible adults.
  Pool all retained risk time within 2009–2019 for M-D3, M-D4, M-R4
  and JR-E. Split time at calendar boundaries too. For §10(b,c) use
  only the slot's NCHS calendar year. Check actual support before
  excluding event-free ages. Require positive at-risk time for both
  categories in every band of that slot. Count distinct overlapping
  years against the shorter support set. Never shrink the 98 slots.
- **Time at risk: M-H2, within-quarter timing (assumption).** Public NHIS
  supplies interview year/quarter, and the LMF supplies death year/quarter,
  not NHIS person-month follow-up (LMF dictionary p. 3). Treat every quarter
  as one quarter-year and map an interview to its quarter's midpoint.
  For a death in a later quarter, use that death quarter's midpoint. For
  a death in the interview quarter, put death halfway from the interview
  midpoint to the quarter's end: exposure is one sixteenth of a year.
  This assumes a uniform event time over the remainder of that quarter,
  conditional on survival to the midpoint. It gives every event positive
  exposure. Censor assumed survivors at the end of 2019. Sensitivity
  H-TIME replaces only same-quarter exposure by one twenty-fourth and
  one eighth of a year, the one-third and full remaining-quarter choices.
  Never drop these deaths or choose timing after seeing estimates.
  Require structural death-date blanks on survivors. Missing required
  interview or decedent dates, out-of-range dates, death before the interview quarter, death
  after 2019, a death date on an assumed survivor, or nonpositive event
  exposure stop the estimator under `SOURCE_UNAVAILABLE` (viii); report
  aggregate error counts only. No date repair or exclusion follows an
  outcome. Dates on linkage-ineligible persons do not enter this check.
- **Attained age.** For interview ages below 85, reconstruct birthdays
  uniformly within the year consistent with `AGE_P` at interview, split
  person-time at single-age boundaries and allocate each event's unit
  count across its possible attained ages under that same birthday rule.
  Identify each available single age, including ages above 84 reached
  during follow-up. The regression below omits event-free ages. This is a
  birthday-reconstruction assumption, not observed birthdays.
- **Open-band limit: option (b) [frozen here].** The 2018 Sample Adult
  layout p. 11 reports single ages through 84 and pools interview ages
  85 and over; the public file cannot identify their category-specific
  true-age mixes. This record freezes no age-allocation assumption for
  them. Their records do not supply an identified 85+ ratio; the six
  NHIS education 85+ members and two NHIS other-group 85+ members remain
  in §9.4's family and cannot pass. Excluding top-coded interviews would
  change the population and cannot identify the full-band target either.
  Report restricted-population estimates only as sensitivities.
  **Review r3, ruling 2.** No rounded-age, pooled-age, restricted-population or earlier-year substitute may acquire primary status.
  The family counts three education contrasts and one other-group
  contrast per sex in this band, once across knots (3 × 2 + 1 × 2 = 8).
  Under `SOURCE_UNAVAILABLE` (viii), retain all eight as inconclusive.
  Education, race and SM2 cannot pass. JR-C also lacks a complete
  earnings solution (§6.3). A future allocation requires an amendment
  and a new registered version before use.
  This choice follows the documented lack of age information; it avoids
  claiming that proportional hazards identifies an unknown age mix.
- **One fit per contrast, sex and supported band.** Restrict the
  regression domain to the named category and reference only. Keep
  the full pooled survey design, including PSUs contributing nothing
  (§9.3). Repeat the calendar, pooling, domain, age, support and
  numerical rules in every draw and sensitivity.
  - M-D3 uses `college` against `some_college` at 25–64. M-D4
    fits each §4.2 category separately against `high_school`.
  - M-R4 and §10(b) fit each named group against `white_non_hispanic`.
    For §10(c) pool `some_college` and `college` first, then fit each
    §10(c) category separately against `high_school`.
- **Poisson model.** Use unpenalized survey-weighted maximum likelihood
  for deaths with log person-years as offset, one indicator for the
  numerator category and single-year attained-age intercepts without a
  global intercept. The indicator coefficient gives the log hazard
  ratio under M-H1. Exclude zero weights from likelihood and support.
  Before rank and recession checks omit rows and intercept for each
  age with zero weighted deaths across the fit. Its own intercept
  absorbs its exposure as it tends to minus infinity, leaving no
  information on the contrast. Report which ages the point fit omits
  subject to §11.5. If no rows remain or either category drops out,
  invoke (viii). Test for a recession direction before fitting.
  For positive-weight rows a vector with
  `Xv = 0` at positive events and `Xv ≤ 0` at zero events, strictly
  negative at least once, precludes a finite optimum (the Poisson
  log likelihood increases along that ray). Treat it under (viii).
  Start each age intercept at `log(weighted deaths / weighted exposure)`
  for that age across the fit's categories. Start every other
  coefficient at zero. Use §6.2's analytic Newton steps,
  halving and convergence limits, dividing the largest absolute gradient
  component by the sum of weights over that regression's retained rows.
  Nonconvergence after these checks stops the fit under (viii).
  Condition (iv) applies only to the ordered logit.
- **M-H1, proportional hazards within a band (assumption).** Each category
  has one hazard ratio per band, constant at every single age. §4 compares
  that ratio with the model's age-standardized hazard ratio. This does
  not remove confounding from an unobserved age mix. In 85+ the desired
  estimand still spans 85–120, but the public estimator cannot identify
  it under this record; no coarse-age or elapsed-time indicator repairs
  that limit. §11.7 tests the estimator and implied value together on the
  review's unequal-age-mix example, including this inconclusive outcome.
- **Missing values.** `EDUC1` 97–99, and any race code that §8.2 leaves
  unclassified (none in the primary; `HISPAN_I` 10 and 11 under
  sensitivity X-R1), drop out of that dimension's estimate only, and the
  fit reports their counts.
- **Variance.** §9.3.

## 5. Age support and tails

SM1 needs a coefficient for every category, sex and single age 0–120 in
every path year (`specification.py:171–197`). No source covers all of
them. **A source gap never becomes an empirical zero effect.**
Use only the extrapolations below **[frozen here]**. An unidentified
input stays unidentified (§4.5). Report sensitivities only with their
own support, never as replacements for the primary.
T-B1 changes targets before fitting. T-E1 through T-E4 and T-R1
copy or transform coefficients only after a supported fit. T-D1,
T-R2 and the M-C3 split are source diagnostics only. Separately or
together they supply no equation, start or coefficient for a joint
system and cannot replace NHIS.

| Dimension | Ages the fit's sources support | Primary rule below | Primary rule above | Registered sensitivities |
|---|---|---|---|---|
| Lifetime earnings | 62–89 (bands 62–64 to 85–89, with backcasts before 2015 and 2020, §3.1) | `TAIL_E_HOLD_62_64_DOWN`: ages 25–61 take the 62–64 coefficient; ages 0–24 take the age-25 value | `TAIL_E_HOLD_85_89_UP`: ages 90–120 take the 85–89 coefficient | T-E1: ages 25–61 take the 65–69 coefficient instead, which avoids the early-claimer selection the source describes for 62–64 (Study 129 p. 6). T-E2: Cristia age shape (below). T-E3: a linear taper of each log contrast from its 85–89 value at age 89 to zero at age 110, and zero above, labeled "assumed convergence, not a finding" (the source reports narrower spreads at older ages, pp. 3, 8, but no rate). T-E4: every OACT band shifted one year younger (M-E5). T-B1: in place of `BAND_BACKCAST_HOLD_FIRST`, a band takes, at each knot before its first table year, the targets of the next younger band on the published schedule at that knot: 75–79's for 80–84 and for 85–89 at 2010–2014, and 80–84's for 85–89 at 2015–2019, labeled "band backcast from a younger band" |
| Education | 25–64 (NCHS bands); 65–74 and 75–84 (NHIS–LMF); 85+ unidentified under §4.5 | `TAIL_D_HOLD_25_DOWN`: ages 0–24 take the 25–34 coefficient | The 85+ band runs to 120 | T-D1: show the two M-D1 source log contrasts at 55–64 held through 65–120, retaining the pooled category |
| Race and Hispanic origin: `hispanic`, `black_non_hispanic` | Single ages 0–99 | None needed | `TAIL_R_HOLD_99_UP`: ages 100–120 take the age-99 coefficient; the fit reads no contrast from the "100 and older" interval | T-R1: linearly taper each age-99 log coefficient to zero at 110 and keep zero through 120, labeled as T-E3 |
| `other_non_hispanic` | 25–44, 45–64, 65–74, 75–84 (NHIS–LMF); 85+ unidentified under §4.5 | `TAIL_O_HOLD_25_DOWN`: ages 0–24 take the 25–44 coefficient | 85+ runs to 120 | T-R2: for 2019–2024, report the AIAN-and-Asian composite (M-R4) alongside NHIS, labeled "partial group" |

- **T-E2, Cristia's age shape.** For each sex and non-reference quintile
  `k`, let `c_b(k)` be Cristia's marginal log contrast against `q3` in age
  range `b` (M-C2). Ages 50–61 take the 62–64 coefficient times
  `c_50–64(k) / c_65–75(k)`, and ages 25–49 times
  `c_35–49(k) / c_65–75(k)`. For range `b`, the unweighted least-squares
  slope through the origin of `c_b(k)` on `c_65–75(k)` over the sex's
  four non-reference quintiles, `Σ_k c_b(k) c_65–75(k) / Σ_k c_65–75(k)²`,
  replaces the individual ratio if the denominator vanishes, the
  relevant 65–75 contrast has `|z| < 2` or its z is unavailable.
  Thus use the pooled slope for all four quintiles here, including
  `q1` (M-C6). Clip this sensitivity's scale factor to `[0.5,3]`.
  A zero pooled denominator makes T-E2 unavailable. Ages 25–34 copy
  the 35–49 scale, and ages below 25 take the age-25 coefficient.
- **T-E4.** At age `a` take the primary earnings coefficient at
  `min(89,max(62,a+1))`. Thus ages through 63 take 62–64, then
  64–68, 69–73, 74–78 and 79–83 take the next four bands and ages
  84–120 take 85–89. Keep the primary recipient definition for the fit.
- **T-R2.** For each sex, year and age 0–99 combine NH AIAN and NH
  Asian probabilities with their respective ACS single-race population
  weights (`HISP=01`, `RAC1P` 3–5 and 6, §6.2 top-code spread).
  Divide the weighted mean by NH white `q` and take logs. After
  2019 use each year's own tables and weights through 2024, with
  no later value. For the diagnostic e65 target alone use the
  composite probability over total at 65–99 and invert the
  same groups' ACS 100+ population-weighted mean central rate for
  `e100_g` in M-R6. Copy 2019 source ratios and tail ratio back to
  2010–2018. Require both groups and valid positive weights or report
  unavailable. Keep the partial-group label.
- **Ages under 25.** NCHS leaves out ages below 25 because people that
  young may not have finished their education (NVSR 74(4) p. 127); SM3's
  earnings proxy counts income from age 22 (S0.1 §1.2); and SM3's
  population starts at 50.
  The held values below 25 exist because SM1's table must be complete; a
  frame that classifies a person under 25 on either dimension must
  register that use first (§8.3). `R_ref` classifies no one under 25 on
  either dimension: it holds them at the reference categories (§6.2), so
  these held values reach no one in the fit, and SM2 models no earnings or
  education gradient below 25.
- **The baseline's top.** Ages 100–120 multiply a baseline `q` that is
  already large. SM1 caps probabilities at one and recomputes the factor
  over uncapped rows. For fixed inputs it preserves each feasible cell's
  weighted expected deaths within accounting tolerance
  (`normalizer.py:338–375`). Section 9.1 checks the cell logs.

## 6. Joint route

### 6.1 The identification problem

The sources publish marginal contrasts: OACT's earnings ratios do not
hold education or race fixed; NCHS's education rates do not hold earnings
or race fixed; NCHS's life tables do not hold earnings or education
fixed. SM1 adds conditional log relative risks. Without caps, a
single-age probability ratio includes both the category effect and a
ratio of conditional means of the other risk multipliers. Independence
within each cell removes that composition term. It does not invert
pooling, match age mixes across groups or turn a hazard ratio into a
probability ratio. Even with one varying dimension JR-A need not solve
the system (S0.1 §2.3, §11.7).
Turning marginal targets into conditional coefficients needs a
**reference joint distribution** of the three attributes by sex and single
age, and an assumption that the effects add on the log scale.

### 6.2 The reference population `R_ref(t)` [frozen here]

For each knot year `t` (2010–2024), `R_ref(t)` uses the weighted ACS
1-year PUMS population from the file selected under the donor rules
below. Keep every person record, including group-quarters records
where present. Record their coverage and use these attributes.

- **Sex and single age.** `AGEP` gives single ages 0–99, top-coded by
  state: every record at or above its state's threshold carries the state
  mean of those ages (2024 top-coded-values document, "Explanation of
  Topcoding"; each year's thresholds and means sit in that year's
  top-and-bottom-coded-values CSV, which the fit job records). A record at
  or above its state's threshold stands for every age from the threshold
  to 120: the fit spreads its weight over those single ages in proportion
  to the stationary person-years `Lx` of the TR 2026 `q` for that sex and
  year, and each spread row keeps the record's other attributes. Below the
  threshold, `AGEP` is the single age.
- **Education and race and Hispanic origin.** From the ACS education,
  Hispanic-origin and race items through the crosswalk in §8.2; education
  at ages 25 and over only.
- **Persons under 25 [frozen here].** `R_ref` assigns no lifetime-earnings
  or education category below age 25, the record's own limit (§5, §8.3).
  Every person under 25 holds `q3` and `high_school`, the reference
  categories, whose log relative risk is zero, and the diagnostic column
  records `reference_below_25` on both dimensions (§8.1): a label, not a
  classification. Race and Hispanic origin classify at every age.
- **A lifetime-earnings quintile proxy `Q̃`.** At ages 62–89, among
  persons with positive Social Security income, `Q̃` is the weighted
  quintile of that income within sex and single age; the construction splits
  weight that straddles a quintile boundary so each quintile holds exactly
  one fifth.
  This is the public stand-in for OACT's AIME quintile (M-E3, M-E4): both
  rank people within sex and single age. OACT ranks by AIME, which orders
  people as their PIA does within a birth year (Study 129 p. 2, note 2);
  the ACS ranks by the Social Security income each person reports, which
  departs from the person's own PIA in the ways the last bullet of this
  list sets out.
- **The dependence model.** Solve one weighted ordered logit separately
  per distinct usable estimation file year, sex `s` and age group
  `G ∈ {62–69, 70–79, 80–84}` on that group's positive Social Security
  income recipients in that file,
  `P(Q̃ ≤ k | d, r, a) = expit(c_k(a) − λ_D,G[d] − λ_R,G[r])`,
  with `λ_D[high_school] = λ_R[white_non_hispanic] = 0` and cut points
  by single age. Index each parameter by its file year and sex. Each
  solve has its own support, rank, steps, halving and convergence checks.
  Normalize its maximum absolute gradient by the sum of that solve's
  likelihood weights only. §6.3 takes `λ` as an input at each knot.
  - **Donors [frozen here].** Normally use the knot year's own file.
    Ages 25–61 copy the 62–69 slopes and ages 85–120 copy the 80–84
    slopes (M-J1). Below 25 use the reference rule. For one missing
    reference year under (iii), use the nearest usable file for the whole
    ACS reference population, including its replicate weights.
    If only the income definition fails or its separate documentation
    is missing in an otherwise usable file, borrow only `λ` from the
    nearest usable passing file, keeping the local population, ranks
    and recomputed cut points. Break both ties toward the earlier year
    and label every donor. If no income year passes, invoke (vi).
    Reuse each donor solve across all uses, including the matching
    replicate solve when varying its file.
    Neither exception supplies another year's education shares (§9.3).
  - **Weights and ties [frozen here].** The fit weights each record by
    `PWGTP` and ranks by `SSP` as the file holds it: each 1-year file
    carries a single `ADJINC` factor (data dictionaries for 2010–2019 and
    2021–2024), so a year's ranking needs no adjustment. Records with
    equal `SSP` at the same sex and single age form one block. The
    construction splits the block's cumulative-weight interval at each
    quintile boundary it spans, and every record in the block takes the
    same fractional membership of each quintile, in proportion to the
    overlap. Sum weight times fraction by single age, education, combined
    race and Hispanic origin, and quintile within sex and file year. Use
    each cell total times its log probability in the likelihood.
    Record order inside a tie cannot affect either calculation.
    Dictionaries mark `SSP` as rounded. The 2024 top-coded-values
    document also lists state-mean top coding for this item.
  - **Optimizer [frozen here].** Newton–Raphson on the weighted
    log-likelihood with analytic gradient and Hessian; each age's cut
    points enter as `c_1(a)` and the logs of the gaps
    `c_k+1(a) − c_k(a)`, so they stay ordered. The start is `λ = 0`
    with cut points `logit(0.2)`, `logit(0.4)`, `logit(0.6)` and
    `logit(0.8)` at every age. Each step halves until the log-likelihood
    does not fall, at most 30 times, and the fit takes at most 100 steps.
    It has converged when every parameter moves by less than
    `1 × 10⁻⁸` and the largest absolute gradient component, divided by the total
    weight, falls below `1 × 10⁻¹⁰`. Anything else is
    `SOURCE_UNAVAILABLE` (iv) (§10).
  - **Replicates [frozen here].** Census permits signed weights after
    the group-quarters adjustment (2020 *Accuracy of the PUMS*, p. 12,
    `2020AccuracyPUMS.pdf.txt` lines 499–508). Substitute each replicate
    weight for `PWGTP` throughout, including ranks, likelihood, cut
    points and population shares. Sum signed contributions exactly as
    supplied. Never clip, drop, reweight or replace a record or replicate.
    Before splitting, require a positive whole ranking total within
    sex and single age. A block or cell of all zero weights contributes
    nothing. A negative block total, a zero block total with any nonzero
    weight, a nonpositive ranking total or a negative likelihood cell
    total makes that replicate's ranks, logit and all dependent products
    unresolved under (viii). A negative record inside a positive block
    retains its signed fractional contributions. A net zero likelihood
    cell contributes zero. Refit on valid totals from the same start.
    Only failure to converge on valid inputs invokes (iv).
- **The joint weights.** At sex `s`, age `a` and year `t`,
  `w(k, d, r) = P(d, r | s, a, t) × P(k | d, r)`: the first factor is the
  ACS weighted share among all persons. For the second, use the applicable group slopes
  under the donor rules above and recompute `c_k(s, a, t)` so
  that, at ages 62–89, every quintile holds exactly one fifth of the
  subpopulation with positive Social Security income (OACT cuts its
  quintiles at fifths of the records at each age, though their exposure
  shares can differ slightly, pp. 3–5), and at ages 25–61 and 90–120 one
  fifth of the whole population; below 25 every person holds `q3`. Each
  recomputed cut point solves its share equation by bisection until the
  share lies within `1 × 10⁻¹²` of its target. Persons without Social Security income at 62–89 take
  `P(k | d, r)` from the same model. The fit
  evaluates OACT targets on the subpopulation with positive Social
  Security income (its own `P(d, r | s, a, t)`, the same `P(k | d, r)`);
  every other target on the whole population.
- **Limits of the income proxy.** A benefit amount can differ from
  the worker's AIME. Study 129 identifies several reasons. The amount
  depends on when the worker claims: the NRA is the age of first
  entitlement "without an age-based reduction" (p. 6), and "workers who
  can wait to retire may do so to receive a higher monthly Social Security
  benefit" (p. 9). A person can qualify as a retired worker on their
  own record and as a spouse on another record, and where the spouse
  benefit is the higher, "The total benefit is the same amount as the
  full spouse benefit" (p. 8, note 1), so the total follows the other
  record, not the beneficiary's own AIME. Women
  "often became dually entitled", so that their AIME "may not have closely
  aligned with their family income level" (p. 8). The ACS item also
  counts more than a retired-worker benefit: in every year 2010–2024 its
  definition includes survivor benefits, permanent disability insurance
  payments made by the Social Security Administration, and railroad
  retirement (next bullet), none of which OACT's AIME ranking sees (M-E4).
  **Assumption.** Dual entitlement may make the proxy weakest for
  women. When the spouse benefit exceeds the worker benefit the total
  follows the spouse's record (Study 129 p. 8, note 1). This motivates
  JR-C-W (§6.5). The study supplies no measured ranking of ACS proxy
  errors by sex.
- **The income item's acceptance rule [frozen here].** Round 1 read
  the item in the subject definitions for every year 2010–2024
  ("Income in the Past 12 Months", item 4; 2010 p. 79, 2024 p. 95) and in
  the data dictionaries for 2010–2019 and 2021–2024 (§13.6). The
  dictionaries define `SSP` as "Social Security income past 12 months"
  for persons 15 and over. The subject definitions hold two wordings, one
  for 2010–2016 ("Social Security income includes Social Security
  pensions and survivor benefits, permanent disability insurance payments
  made by the Social Security Administration prior to deductions for
  medical insurance, and railroad retirement insurance checks from the
  U.S. government. Medicare reimbursements are not included.") and one for
  2017–2024, headed "Social Security or Railroad Retirement income", which
  reads "Social Security and U.S. railroad retirement pensions and
  survivor benefits" in place of "Social Security pensions and survivor
  benefits" and is otherwise the same. Both describe the same benefit
  types, which this record takes as the proxy's stated content, not as a
  failure. The short description above is a gloss. Use the pinned
  `PUMS_Data_Dictionary_2020.txt` entry (lines 2333–2337, §13.7) as
  canonical for 2020 `SSP`, including the `ADJINC` instruction, age
  universe, blank, zero and positive codes and rounding/top coding.
  - Only the ACS dictionaries and subject definitions in §§13.6–13.7
    qualify for §10(v)'s text exception. Compare each year's mapped
    fields to its own pinned entries, ignoring only whitespace. Check
    names, types and widths where stated, descriptions, universes,
    code ranges and meanings including missing codes. Ignore unrelated
    entries. Annual dollar limits and adjustment factors follow that
    year's pin, never another year's literal values.
  - Across years require the same mapping of state (`ST`), sex (`SEX`),
    single age and top coding (`AGEP`), attainment (`SCHL`), origin
    (`HISP`), race (`RAC1P`), `SSP` and its dollar adjustment (`ADJINC`),
    person weight `PWGTP` and each signed replicate `PWGTP1` through
    `PWGTP80`. Check §8.2 categories, positive-income ranking universe
    and weight roles, using the experimental weights in 2020. Check
    only the income item above in the separate subject definitions.
    Apply §10(v) and §8.2 before testing that separate definition.
    A 2020 mapped dictionary or schema mismatch invokes (iii) first.
    Apply the donor rules above only after that check.

### 6.3 Joint marginal calibration [frozen here]

Before this route runs, apply §10's comparison screen and any triggered consequence. If it
removes competing sources, JR-C stops; no remaining source supplies its
required education/race targets. Otherwise, for each knot `t` and sex `s`,
the unknowns are:

| Block | Unknowns | Targets |
|---|---|---|
| Lifetime earnings | 4 non-reference quintiles × 6 bands = 24 | 24 OACT contrasts (M-E1), including backcast copies (§3.1) |
| Education, 25–64 | `less_than_high_school` and `some_college` per NCHS band (8), plus one split `δ_s`, with `college = some_college + δ_s` in every band | 4 bands × 2 NCHS contrasts (M-D1, M-D2) plus the NHIS split (M-D3) = 9 |
| Education, 65+ | 3 non-reference categories × 3 bands = 9 | 9 NHIS contrasts (M-D4) |
| `hispanic`, `black_non_hispanic` | 2 × 100 single ages = 200 | 200 NCHS contrasts (M-R1) |
| `other_non_hispanic` | 5 bands | 5 NHIS contrasts (M-R4) |

**Preflight before any joint solve.** Inventory all fifteen knots
(2010–2024) and both sexes together, again for each requested refit.
Require all 247 equations for 247 unknowns at each knot and sex.
Option (b) leaves three education and one other-group equation
unidentified at each, so at most 243 remain. Stop the complete solve
at all fifteen knots under `SOURCE_UNAVAILABLE` (viii). Missing age
support is open identification, not a Newton convergence failure.
Never fit a reduced primary or grant a calibrated label.

The fit still delivers supported source estimates, extraction and
digitization checks, and dimension statuses. Mark every uncomputed
joint reconstruction, e65 residual and bound **unavailable**, including
earnings products. Keep each affected member inconclusive in the full
family, preserving any observed point failure or other gate failure.
Apply this rule throughout §§6–12 to every path, replicate and draw.
Publish a sensitivity only to the extent its own inputs and checks
permit it. No sensitivity fills a missing primary product.

**Conditional on complete support.** Only then solve the full system.
Coefficients at ages outside these blocks follow §5. Below 25, `R_ref` holds everyone at
`q3` and `high_school` (§6.2), so its rows there vary by race and
Hispanic origin only, and the race coefficients at ages 0–24 carry no
earnings or education composition. At ages 25–61 they and the education
coefficients come out net of an earnings composition that rests on the
copied dependence (M-J1, §6.6). For each sex and knot expand
`R_ref(t)` by age `a` and cell `j = (k,d,r)`. For population `u` let
`N_u(a)` be its total ACS weight after age spreading and `w_u(j|a)`
its conditional joint share from §6.2. Use mass
`M_u(a,j) = N_u(a) × w_u(j|a)`. For the recipient population form
both factors on positive Social Security income recipients, retaining
the same conditional quintile probabilities given education and race.
Require finite nonnegative cell masses and positive population totals
before use under (viii), also in replicates.

Normalize candidate probabilities against baseline `q` once per age
with whole-population masses (`normalizer.py:328–382`). Denote the
result by `q_F(a,j)`. For a crude target in band `B`, compute

`H_g = Σ_{a∈B,j∈g} M_u(a,j) q_F(a,j) / Σ_{a∈B,j∈g} M_u(a,j)`.

Use the same formula for its reference. OACT uses recipient masses,
NCHS whole-population masses. Never renormalize SM1 on recipients.
For NHIS average row hazards within category and age using whole
masses, then apply §4’s common `W(a) = N_all(a)` to both sides.

- **JR-A start and sensitivity.** At each sex and knot start every
  reference at zero. Assign each free coordinate its corresponding
  marginal log target directly, including log hazard ratios as heuristic
  log probability multipliers. In each 25–64 band assign the pooled
  contrast `L` to `some_college`, take the single sex-specific NHIS log
  split `δ_s` as the split coordinate and set `college = L + δ_s`.
  Apply only §5's primary coefficient copies. This deterministic start makes no pooled inversion
  or exact reproduction claim. Missing targets leave it incomplete.
- **Solver.** Start Newton's method on the full system from JR-A.
  Require every implied target within `1 × 10⁻¹⁰` in log units. Each step
  starts from the full Newton step and halves it, up to 30 times, until
  the sum of squared log residuals falls; a start that would need a 31st
  halving, or that has not converged after 100 steps, fails to converge.
  A second start from all-zero coefficients must reach the same solution
  within `1 × 10⁻⁹`. Agreement checks numerical reproducibility at two
  prescribed starts; it proves neither identification nor global uniqueness.
- **Support and rank before conformance residual inspection.** At each
  knot, sex and replicate, after §6.2’s totals checks require positive reference weight in
  every target category and its reference, at every single age and
  subpopulation entering that target. Form the weighted model design
  matrix `X`: one row per positive-weight expanded cell, columns for
  precisely the 247 free coefficients above, with the split and tail
  equalities substituted and reference columns removed. Multiply each row
  by `sqrt(M_all(a,j))`. Normalize each nonzero column to unit norm.
  Require full column rank by SVD: every singular value must exceed
  `1 × 10⁻¹⁰` times the largest. A zero column fails support.
  Also check the analytic Jacobian `J = ∂(implied target vector)/∂β`
  of §6.3's 247 log contrasts, including normalization and all weight
  averages. Normalize its nonzero columns the same way and require the
  same SVD rank at both starts, every accepted Newton iterate and each
  final solution, before inspecting residuals for conformance. At a
  clipping boundary require the check for both one-sided Jacobians;
  inability to evaluate either leaves identification unresolved.
  Run the same column-normalized SVD test on each retained NHIS Poisson
  fit and each ordered logit, with these designs.
  - *NHIS Poisson.* One row per single age and category with positive
    at-risk time, after §4.5 omits event-free ages. In JR-E a row is a
    single age, education and race. Its mass is the survey-weighted
    person-years in that cell. The columns are the age intercepts and
    every other term in that fit: its category indicators, or JR-E's
    six education and race main effects. JR-E's 65+ diagnostic adds the
    nine products to its own columns. If only the diagnostic's design
    fails, only the diagnostic is lost (§9.3). Category support is
    §4.5's band rule alone. An age with at-risk time in only one cell
    stays in, and its own intercept absorbs it. An age that lacks some
    other cell stays in too, and its remaining cells inform the fit.
  - *Ordered logit.* One row per single age, education, race and cut
    `k` with a positive total weight. Its mass is that weight, summed
    over quintiles. The columns are the age's four cut points `c_k(a)`
    and the free `λ`. Build the design in the cut points, never in the
    optimizer's log gaps.
  Missing support, deficient rank or an unavailable derivative stops
  that knot/replicate under existing `SOURCE_UNAVAILABLE` (viii), open
  identification, and blocks its dimension and SM2. Never inspect a
  favorable residual and then repair rank by dropping a column, imposing
  a penalty or changing a target. These checks tighten S2-14's proposal;
  full local rank does not prove global uniqueness.
- **Failure.** If either start fails to converge, or the two disagree,
  the knot's calibration fails. That is a gate failure, not a tuning
  opportunity (§10, `GATE_FAIL_OR_REGRESSION_FAIL`), and whether it
  happens is an outcome this record does not predict (row S2-17).

### 6.4 Candidate routes

| Route | What it identifies | Reference distribution it needs | Where it comes from without PSID | What the public NHIS–LMF can and cannot supply | How it can go wrong |
|---|---|---|---|---|---|
| **JR-A: plain addition of marginals** | Heuristic vector of §6.3, including the pooled convention | None; it assumes the three attributes are independent within every cell | Not needed | Not needed. It could check the education × race association, which this route ignores | May double count shared effects. Size and direction remain unknown |
| **JR-B: education × race joint, earnings independent** | Education and race coefficients adjusted for each other; solve §6.3 with `λ = 0` for all three blocks, retaining normalization and caps | `P(d, r \| s, a)` | ACS PUMS (§6.2), with `λ = 0` | Can supply the education × race association in its own population as a check; cannot supply anything about earnings | May double count earnings overlap with education and race |
| **JR-C: full joint calibration with a public earnings proxy (primary)** | Conditional coefficients that reproduce every marginal target on one named population, given the proxy's dependence and log-additivity | `P(k, d, r \| s, a)` | ACS PUMS with the Social Security income quintile and separate ordered logits (§6.2) | Supplies the education targets at 65+, the split and `other_non_hispanic`; cannot supply the earnings dependence | The proxy’s dependence may differ from the AIME quintile's (§6.6); effects interact rather than add; the dependence in the deployment population (PSID cohorts) may differ from the ACS's |
| **JR-D: Cristia shrinkage sensitivity** | Historical slopes of adjusted on marginal contrasts at 35–75 scale JR-A | Cristia’s historical sample for the slopes | Cristia Tables 1–6 and JR-A inputs including OACT earnings | Only through JR-A | Historical slopes may not transfer. Adjustments include marital status. No reproduction constraint or JR-D e65 check |
| **JR-E: NHIS direct joint model** | Education and race hazard ratios adjusted for each other in NHIS's retained §4.5 population; earnings as JR-B | The NHIS sample itself | NHIS–LMF | Supplies supported education × race terms at attained ages 25–84; cannot supply earnings, single ages above 84 at interview, or deaths after 2019 | Does not reproduce NCHS's targets (different population, years and reporting); survey precision; the earnings overlap as JR-B |
| **JR-F: PSID reference population (not used, §12)** | As JR-C, with the deployment population's own joint distribution | The PSID cohort's lifetime-earnings × education × race distribution | — | — | PSID use follows the project's data-access record. This record does not use it; §12 states the rule for the primary |

**JR-D's definition [frozen here].** For dimension `X`, sex `s` and
Cristia age range `b`, `κ_X(s, b)` is the weighted least-squares slope,
through the origin, of Cristia's conditional log contrasts (M-C3) on its
marginal log contrasts (M-C2 for earnings, M-C5 for education and race),
across the dimension's non-reference categories. For race and ethnicity
use Table 1’s “Weighted” column (PDF p. 36), which pools sexes and
ages. Use two proxy weights, the mean of Table 2’s 1984 and 1996
Mortality Sample shares for education (PDF p. 37) and equal fifths
for earnings. Neither gives established pooled shares within sex
and age range. Cristia reweights after ranking (printed pp. 11–12).
Use the same weights for every sex and age range. Clip the slope
to `[0,1]`. A zero slope denominator leaves JR-D unavailable. Multiply
JR-A by `κ` at each age, extending 35–49 to 0–34 and 65–75 through 120.

**JR-E [frozen here].** Keep its joint design on all jointly
classifiable rows. Apply §4.5's pooled calendar, timing, weights,
offset, event-free age exclusion across the joint fit, Poisson checks,
starts, numerical rules and (viii) stop to both models in every draw.
An omitted age supplies no fitted intercept for conversion. Fit by sex
in 25–34, 35–44, 45–54, 55–64, 65–74, 75–84 and, only with support,
85–120. Use single-age intercepts and additive education and race main
effects on log hazard, omitting high school and NH white. At each age
compare each category to that joint reference, holding the other
attribute at reference. Convert the two model hazards to annual
probabilities by M-D4, then take their log probability ratio for SM1.
Use JR-B earnings coefficients and copy age 25 down for both other
dimensions. Fit a separate diagnostic at each supported 65+ band adding
all products of the two sets of nonreference indicators. Report the
interaction coefficients on the log hazard scale only. Neither these
interactions nor a partial fit fills missing ages. Without JR-B earnings
or 85+ support the complete JR-E table stays unavailable.

### 6.5 Choice

**Primary: JR-C, subject to §10's disagreement and identification stops.**
A disagreement promotes competing sources to sensitivities and leaves no
admissible complete joint route. Sensitivities: JR-A (labeled "plain addition of
marginals"), JR-B (JR-C with `λ = 0`), JR-C with `λ` scaled by 0.5 and by
1.5, JR-C-IND and JR-C-W (below), JR-D and JR-E. Reasons:

1. **Q5 asks for one model.** "Education and race and Hispanic origin are
   further dimensions of the same model" calls for coefficients that hold
   the other dimensions fixed. JR-A and JR-B set some of that adjustment
   to zero (§6.4). JR-D scales JR-A with historical slopes.
2. **One reference population.** S0.1 requires a fixed population and
   marginalization for e65 (§2.5). JR-C attempts all marginal targets
   together only after preflight. S2-17 stays open until a supported
   full fit can assess joint feasibility.
3. **Its inputs are public and current.** The ACS covers every knot year
   and is the same survey NCHS uses for its education denominators
   (NVSR 74(4) p. 132).
4. **Dependence remains unknown.** JR-A and JR-B assume independence
   of earnings from education and race. JR-C estimates a proxy
   association. The two `λ` multipliers and JR-D are sensitivities.
   None bounds the true association. JR-D estimates no dependence
   parameter on `R_ref`.
5. **Earnings inputs.** JR-C imposes OACT earnings contrasts.
   JR-D takes JR-A’s earnings entries from Study 129 RMRs (M-E1,
   including holds and backcasts) and scales them by `κ`. That
   provenance imposes no requirement to reproduce the contrasts.

**JR-C-IND, independence wherever the fit copies the dependence [frozen here].**
Wherever M-J1 copies the dependence (§6.6), JR-C-IND sets
`P(k | d, r) = 1/5` for every education and race category, and keeps the
estimated dependence for recipients aged 62–84 only. Its label is
"dependence outside recipients aged 62–84 set to independence". It shows
how much the coefficients at ages 25–61 and 85 and over, and the targets
evaluated on the whole population, rest on the copy.

**JR-C-W, women's dependence from men's [frozen here].** Under §6.2's
proxy concern, women's ordered logit takes men's
`λ_D,G` and `λ_R,G` of the same applicable donor year and age group, and women's cut
points follow §6.2's recomputation; men's tables equal JR-C's. Its label
is "women's dependence borrowed from men". The calibration runs
separately for each sex (§6.3), so JR-B's women's tables already show
`λ = 0` for women alone, and JR-C-W adds the other alternative: the
dependence men show.

### 6.6 What stays unidentified

- **The dependence between OACT's AIME quintile and education or race.**
  The Social Security income quintile stands in for it. Benefits that do
  not follow the person's own AIME move the proxy away from OACT's
  quintile: claiming-age reductions (Study 129 pp. 6, 9), the full spouse
  benefit that a dually entitled beneficiary receives in total (p. 8,
  note 1), and the survivor, disability and railroad retirement benefits
  that the ACS item counts and OACT's AIME ranking never sees (§6.2,
  M-E4). Section 6.2 treats greater error for women as an assumption
  motivated by dual entitlement (Study 129 p. 8). Neither the direction
  nor the ranking of the errors follows from that evidence. JR-C-W
  measures sensitivity where the inputs permit it.
- **M-J1, the copied dependence (assumption).** The ordered logit sees
  only recipients aged 62–84 (§6.2). The fit applies that dependence to
  persons it never observed: non-recipients at 62–89, everyone at 25–61,
  recipients at 85–89 (through `G = 80–84`) and everyone at 90–120. No
  public source shows how lifetime earnings depend on education and race
  in those groups. The copy shapes other coefficients: at ages 25–61 the
  education and race coefficients come out net of an earnings composition
  nobody observes (§6.3), and the targets evaluated on the whole
  population carry it. JR-C-IND (§6.5) replaces the copy with
  independence. Below 25 the fit copies nothing: `R_ref` holds everyone at the
  reference categories, so SM2 models no earnings or education gradient
  there, and the race coefficients at 0–24 carry no earnings or
  education composition.
- **Interactions.** The model assumes the three effects add on the log
  scale. No public source has all three jointly with modern deaths. The
  fit job reports only supported NHIS education × race interaction
  terms under JR-E (§6.4). They do not gate.
- **The dynamic-versus-frozen rank difference** (M-E3), and the
  degree-versus-years education difference (M-D5).
- **The earnings gradient below 62 and above 89, and every tail in §5.**
- **The time paths of the NHIS-based coefficients.** NHIS's pooled
  contrasts over retained follow-up (§4.5) hold constant across the knots.
- **DI origin.** Every `R_ref` row stays free. Deployment treatment
  after conversion depends on `di_origin` (§4.1, M-E4). S0.1 §2.3
  notes directional agreement with OACT's exclusion under that default,
  without equating the definitions.

## 7. Paths over time

### 7.1 Primary path P-PRIMARY (Q6) [frozen here]

- **Knots.** Every calendar year 2010–2024, the same fifteen years for all
  three dimensions. At each knot `t`, each dimension's targets are its
  latest observed values at or before `t`; before a dimension's first
  observation it takes that first observation (hold-first backcast); the
  three then require joint calibration on `R_ref(t)` (§6.3). Only a
  supported, successful solve yields a complete table per knot (§7.5).
  This version therefore specifies the path without supplying it.
- **After the last knot.** SM1's `HoldLastCoefficientPath` holds the 2024
  table for every later year and refuses years before 2010
  (`specification.py:76–106`). That holding is Q6's primary path: the
  gradient stays at its last observed level.
- **Last observed year per dimension.** Lifetime earnings 2022 (Study 129
  Figures 7–12; the last table year is 2020); education 2022 (NVSR 74(4));
  race and Hispanic origin 2024 (NVSR 75(5)); the NHIS-based targets pool
  retained follow-up within 2009–2019 and stay the same at every knot.

| Knot | Lifetime earnings targets | Education targets, 25–64 | Race and Hispanic origin targets |
|---|---|---|---|
| 2010 | Table 10 (2010); 80–84 from 2015 and 85–89 from 2020 by backcast | 2018 national, by backcast (`EDU_BACKCAST_HOLD_FIRST`) | NVSR 63(7), bridged race |
| 2011–2014 | Figures 7–12; 80–84 and 85–89 by backcast | 2018 by backcast | NVSR 64(11), 65(8), 66(3), 66(4), bridged |
| 2015 | Table 11 (2015); 85–89 by backcast | 2018 by backcast | NVSR 67(7), bridged |
| 2016–2017 | Figures 7–12; 85–89 by backcast | 2018 by backcast | NVSR 68(4), 68(7), bridged |
| 2018 | Figures 7–12; 85–89 by backcast | NVSR 69(13) I–7 | NVSR 69(12), single race |
| 2019 | Figures 7–12; 85–89 by backcast | NVSR 70(8) I–7 | NVSR 70(19) |
| 2020 | Table 12 (2020) | NVSR 72(10) I–7 | NVSR 71(1) |
| 2021 | Figures 7–12 | NVSR 73(8) Table 14 | NVSR 72(12) |
| 2022 | Figures 7–12 | NVSR 74(4) Table 14 | NVSR 74(2) |
| 2023 | Held at 2022 | Held at 2022 | NVSR 74(6) |
| 2024 | Held at 2022 | Held at 2022 | NVSR 75(5) |

Every knot also lists the NHIS-based targets (education at 65+, the
split, `other_non_hispanic`), including the eight unidentified 85+ members
that prevent a complete admitted primary fit under §4.5. Conditional on a solve, "held" means the fit imposes the same
published targets again on that year's reference population, so the
conditional coefficients can still move with the population's
composition.

### 7.2 Extracting and digitizing the earnings gradient [frozen here]

- **Tables.** Two independent text-layer readers (Poppler's
  `pdftotext -layout` and a second PDF library) each transcribe Tables
  1–12 of Study 129 and all available Study 124 Tables 4–8. The two transcriptions
  must agree on every printed string, or the job stops and reports the
  cells.
- **Figures 7–12 (pp. 33–38).** The series are vector paths (§3.1). The
  digitizer decompresses each page's content stream, reads the axis tick
  labels and their positions from the text layer, fits a linear map from
  page coordinates to RMR on the y-axis and to year on the x-axis (at least
  three ticks per axis per panel; a tick fit whose worst residual exceeds
  0.1 percent of the axis range rejects the panel), assigns each polyline
  to a legend entry by stroke color and dash pattern, and reads the vertex
  nearest each integer year (within a quarter year). Each point keeps its
  page, panel, series and page coordinates.
- **Validation.** At every table year in which a table prints the band, the
  digitized RMR must lie within 0.010 of the printed two-decimal value
  (the printed value's 0.005 rounding plus a plotting tolerance of
  0.005). There are 210 such points: 21 band-years × 2 sexes × 5
  quintiles. Every one must pass; if any fails, the figure years are
  unavailable (§10, `SOURCE_UNAVAILABLE`), and nobody can build P-PRIMARY.
- **Digitization half-width.** `δ_dig` is the largest
  `|digitized − printed|` over the 210 validation points, plus 0.005.
  Each digitized value then stands for the interval `±δ_dig` around it,
  which §9 treats like a printing interval.
- **Which values the fit uses.** Printed table values at 2010, 2015 and
  2020; digitized values at 2011–2014, 2016–2019 and 2021–2022; only for
  bands on the published schedule (§3.1).
- **Coverage.** With the backcasts, every knot has all six earnings
  bands, both sexes and all four non-reference quintiles; §5 completes
  ages 0–61 and 90–120.

### 7.3 Registered sensitivities over time [frozen here]

- **P-TABLE (table only).** Earnings targets from Tables 7–12 alone:
  2010 for knots 2010–2014, 2015 for 2015–2019, and 2020 for 2020–2024;
  the other dimensions as in P-PRIMARY. Its last earnings level is 2020,
  so it cannot become the primary path without amending Q6 (S0.1 §2.3).
  Publish the full P-TABLE sensitivity only with complete support and a
  successful solve. Otherwise publish supported source products and
  mark the full path unavailable, including under option (b).
- **P-PRE (pre-pandemic).** From the 2020 knot onward, every dimension's
  targets hold at their 2019 values. Label the exception explicitly:
  the 2019 earnings target at 85–89 copies 2020 by backcast, so P-PRE
  retains that pandemic-year observation. Study 129 reports that the
  pandemic changed some groups' spreads in 2020 and 2021 and that the
  changes "seem to be temporary" (p. 9), while Q6's last observed year
  for earnings, 2022, falls in that period.
- **E-S1 (reporting-state education).** Education targets at knots
  2010–2017 from that year's reporting-state tables (§3.2) instead of the
  2018 backcast, labeled "not national".

### 7.4 The widening alternative P-WIDEN (Q6) [frozen here]

A custom `CoefficientPath` (`specification.py:62–73`) that equals
P-PRIMARY at every knot through 2024 and, for `t > 2024`, multiplies every
non-reference **lifetime-earnings** and **education** coefficient, at every
age and for both sexes, by

`m(t) = min(1 + g × min(t − 2024, 30), 1.5)`, with `g ≥ 0`.

| Element | Value | Source or reason |
|---|---|---|
| Origin | 2024 | P-PRIMARY's last knot, so the alternative departs only where no data exist |
| Earnings slope `g_E(s, B)` | For each sex and OACT band with at least ten annual points in 2005–2019: the least-squares slope, over those years, of `S(t) / S̄`, where `S(t) = L_E(q1)(t) − L_E(q5)(t)` from the annual figures and `S̄` is its mean over the same years. Any required zero mean spread makes P-WIDEN unavailable before division or borrowing. Bands with fewer points (80–84, five points; 85–89, none) take the mean of the 70–74 and 75–79 slopes for the same sex, each computed as above before the zero floor; the floor below then applies to the mean. Ages outside 62–89 take the nearest band's slope | Study 129 calls the gradient's trends "generally, slowly growing" (p. 10); 2005–2019 are the fifteen pre-pandemic years with at least three bands present, and the estimator leaves out the pandemic years because of p. 9 |
| Negative slopes | Set to zero: no widening for that sex and band, which then equals P-PRIMARY | The alternative is a widening path; a fitted narrowing is not evidence for it |
| Education slope `g_D(s)` | `g_E(s, 62–64)` | No national education series longer than five years exists (§3.2); 62–64 is the earnings band nearest NCHS's ages |
| Race and Hispanic origin | `m(t) = 1`, held flat | CBO 41681 says the gaps between whites and blacks "have narrowed somewhat" (p. 2), with a qualifier on p. 1: the black–white gap held for men and narrowed for women; no source here supports a widening race path |
| Ages | Every age 0–120 (the tails follow §5's rules applied to the multiplied coefficients) | One rule for the whole table |
| Caps | The multiplier stops growing after 30 years (2054) and never exceeds 1.5 | The source series spans 1995–2022, about 30 years; the alternative carries no trend further than the data it comes from |

The path's `years` are P-PRIMARY's knots plus 2025–2054; every later year
returns the 2054 table. SM1 revalidates each returned table. For fixed
population, weights and baseline, normalization (Q4) lets widening
redistribute weighted expected deaths within each feasible cell while
preserving its total within accounting tolerance (`model.py:198–222`,
`normalizer.py:338–375`). This says nothing about realized deaths or
later populations. The fit job computes the slopes under this frozen
estimator. This record computes none.

### 7.5 Synchronization

Source unavailability never changes the frozen last-observed years
(earnings 2022, education 2022, race 2024). Section 10 governs missing
files before this rule runs: an earlier-year sensitivity cannot become
Q6's primary, and no unavailable member leaves the family.
One rule covers every path: all three dimensions share the same knot
years; at each knot each dimension takes its latest observed targets at
or before the knot (hold-first before its first observation). Only a
supported, successful joint calibration yields one complete table holding every dimension ×
category × sex × single age 0–120, which `RelativeRiskSpec` validates
(`specification.py:171–197`). No dimension carries its own knot years
into SM1. **Q11:** SM owns death alignment, so these coefficients assume
the TR 2026 baseline `q` and nothing downstream aligns deaths a second
time (design §7.2).

## 8. Schema

### 8.1 Dimensions [frozen here]

This record confirms S0.1's proposed table against
`mortality_ses/specification.py` (`RiskDimension`, lines 34–59;
`RelativeRiskSpec`, lines 145–197) and tightens it in one respect: each
dimension has one unclassified string, and
the reason a person lacks a category goes in a separate diagnostic column
`sm_<dimension>_unclassified_reason`, never into the dimension column. SM1
also treats a missing value as unclassified (`specification.py:224–227`).
The same column carries `reference_below_25` for a person under 25 in
`R_ref`, who holds `q3` and `high_school` by rule rather than by
classification (§6.2). `RelativeRiskSpec.relative_risks` reads only the
configured dimension columns and `sex` from the frame. It takes year and
ages as arguments, so the diagnostic label changes no risk
(`specification.py:199–254`). The model also uses age and weights and
checks birth and DI fields where applicable (`model.py:124–190`).

| `name` | `column` | `categories`, in this order | `reference` | `unclassified_values` |
|---|---|---|---|---|
| `lifetime_earnings` | `sm_lifetime_earnings_quintile` | `q1`, `q2`, `q3`, `q4`, `q5` (lowest to highest) | `q3` | `("unclassified",)` |
| `education` | `sm_education` | `less_than_high_school`, `high_school`, `some_college`, `college` | `high_school` | `("unclassified",)` |
| `race_hispanic_origin` | `sm_race_hispanic_origin` | `hispanic`, `white_non_hispanic`, `black_non_hispanic`, `other_non_hispanic` | `white_non_hispanic` | `("unclassified",)` |

### 8.2 Crosswalks [frozen here]

**Education.**

| SM category | Meaning | NCHS death certificate | NHIS `EDUC1` | ACS | SM3's PSID years (S0.1 §1.2) |
|---|---|---|---|---|---|
| `less_than_high_school` | No high school diploma or GED | "Less than high school diploma or GED" | 00–12 | `SCHL` 01–15 (no schooling through "12th grade - no diploma") | Fewer than 12 |
| `high_school` | Diploma or GED, no college | "High school diploma or GED" | 13–14 | `SCHL` 16–17 ("Regular high school diploma", "GED or alternative credential") | 12 |
| `some_college` | Some college without a degree, or an associate degree | Within "Some college or collegiate degree" | 15–17 | `SCHL` 18–20 (some college, no degree; associate's degree) | 13–15 |
| `college` | Bachelor's degree or higher | Within "Some college or collegiate degree" | 18–21 | `SCHL` 21–24 (bachelor's, master's, professional, doctorate) | 16–17 (the reader's upper code) |
| `unclassified` | — | "Not stated" | 96–99 | None at 25 and over: `SCHL` covers every person aged 3 and over ("bb" marks under 3), and §6.2 holds everyone under 25 at `high_school` | Missing |

The ACS codes come from the data dictionaries for 2010–2024 (§13.6,
§13.7). Fix round 2 compared the 2020 experimental dictionary's `SCHL`,
`HISP` and `RAC1P` codes and labels with this crosswalk: they match.
`SCHL` retains its 24 codes and under-3 blank code; `HISP` retains 01–24
and `RAC1P` 1–9. See the Census PUMS dictionaries `PUMSDataDict10.pdf`
and `PUMSDataDict11.pdf`, entry `RAC1P` code 9 (“Two or more major race
groups”), and `PUMS_Data_Dictionary_2024.txt` (“Two or More Races”).
The mapping stays the same. **The 2020 code-list item closes.**
The 2020 variable-changes document pp. 2–4 names none of these three
variables among changed codes; it explicitly keeps the weight names
while using experimental person and replicate weights. The fit must use
those 2020 experimental weights. This code/label check computes no ACS
quantity and does not certify data URLs or survey precision. The fit
job checks `AGEP` and `SSP` against §6.2 too. Any 2020 mapped dictionary
or schema mismatch under §6.2’s field list counts
as a missing ACS year under `SOURCE_UNAVAILABLE` (iii), including
when the file cannot supply the required experimental weights. Apply
this rule before §6.2's separate income-definition rule for borrowing
`λ`. For every year the loader tests that each code lands in exactly one
category. NHIS codes come from the 2009, 2016 and 2018 person layouts (pp. 265, 296,
294).

**Race and Hispanic origin.**

| SM category | NCHS life tables | NHIS (`HISPAN_I`, `RACERPI2`) | ACS | Cristia |
|---|---|---|---|---|
| `hispanic` | Hispanic (any race) | `HISPAN_I` 00–11 | `HISP` 02–24 | Hispanic |
| `white_non_hispanic` | NH white (single race from 2018; bridged 2010–2017) | `HISPAN_I` 12 and `RACERPI2` 01 | `HISP` 01 and `RAC1P` 1 ("White alone") | White |
| `black_non_hispanic` | NH black | `HISPAN_I` 12 and `RACERPI2` 02 | `HISP` 01 and `RAC1P` 2 ("Black or African American alone") | Black |
| `other_non_hispanic` | No complete table; AIAN NH and Asian NH (2019–2024) form a partial group | `HISPAN_I` 12 and `RACERPI2` 03–06 (AIAN only, Asian only, not releasable, multiple race) | `HISP` 01 and `RAC1P` 3–9 (American Indian, Alaska Native and other AIAN codes, Asian, NHPI, some other race alone, two or more races) | Other Race |
| `unclassified` | — | None in the primary; `HISPAN_I` 10 and 11 under sensitivity X-R1 | None: `HISP` and `RAC1P` code every person | — |

`HISPAN_I` 00–11 map to `hispanic` and 12 to the non-Hispanic groups, as
S0.1 froze it ("00–11 Hispanic, 12 non-Hispanic", audit lines 468–469,
inside the **[frozen findings]** block that opens at line 453).
The 2018 layout's note puts respondents who "refused to answer Hispanic
origin" in 10 and those who "didn't know it" in 11, and adds "When
Hispanic origin was not ascertained, this variable was also assigned
"11"" (2018 Sample Adult layout, p. 8). Codes 10 and 11 therefore get the
same treatment in every run: `hispanic` in the primary, and `unclassified`
in sensitivity X-R1, which drops both from the race estimates (§4.5). The
same note places under 12 respondents who "answered 2,7,8, or 9 in
ORIGIN_I", a variable this record does not read. The public files carry
no flag showing whether NCHS imputed race or ethnicity (2018 survey
description pp. 25–26), so the fit cannot set imputed values apart.

**Lifetime earnings.** OACT's Lowest through Highest, Cristia's Bottom
through Top, the ACS proxy `Q̃` and SM3's PSID quintiles all map to `q1`
through `q5`. SM3's quintile is `unclassified` when a person has fewer than
ten observed head or spouse years (S0.1 §1.2).

**How these differ from `estimates/group_breakdown.py`.** That module's
MINT education dimension (lines 1227–1274) has five bands by years of
education: `graduate` (more than 16), `bachelor` (16), `associate`
(14–15), `high_school` (12–13) and `less_than_high_school` (less than 12).
Its race dimension (lines 1103–1130) uses `hispanic_any_race`,
`white_non_hispanic`, `black_non_hispanic` and `other_non_hispanic`. SM's
four education categories are a new crosswalk: SM's `high_school` is 12
years where MINT's is 12–13, and SM's `some_college` (13–15) and `college`
(16–17) cut where MINT's bands do not. SM's `hispanic` is the same concept
as MINT's `hispanic_any_race` under a different string. SM's columns carry
the `sm_` prefix, SM never reuses MINT's dimension objects, and the fit
job's tests assert that the two schemes stay separate, so the out-of-scope
group definitions do not change.

### 8.3 `unclassified_rule` by use [frozen here]

| Use | Rule | Reason |
|---|---|---|
| SM2's fit and conformance on `R_ref` | `refuse`, applied after §6.2's under-25 rule and §8.2's crosswalk | Those rules leave no reference-population person unclassified: everyone aged 25 and over carries a `SCHL` code 01–24, everyone carries `HISP` and `RAC1P` codes, everyone under 25 holds the reference on earnings and education, and everyone else at 25 and over takes `Q̃`'s quintile weights (§6.2). A person who still appears unclassified is a construction error, which stops the run and goes into the fit's report |
| SM2's NHIS estimates | Not through SM1 | §4.5 drops unclassified persons from that dimension's estimate and reports the count |
| SM3 | `reference` (confirms S0.1 §2.3) | SM3's estimand keeps unclassified persons in the overall ratio and in no group cell (S0.1 §1.1); under `reference` they take zero log risk on that dimension, SM1 preserves each feasible cell's weighted expected deaths within tolerance for fixed population, weights and baseline, and the cell log counts them (`specification.py:219–247`; `normalizer.py:17–35,338–375`) |
| Any projection (Track B, the open population) | `refuse` until the frame carries all three attributes and a registration names the rule | `FRAME_ATTRIBUTE_MISSING` (§10) |

A person under 25 classified on lifetime earnings or education needs a
registration of its own before any use (§5). `R_ref` classifies no one
under 25 on either dimension: it holds them at the reference categories by
rule, labeled `reference_below_25` (§6.2, §8.1), and that rule is not such
a classification.

## 9. Conformance procedure: `SM2_SOURCE_RECONSTRUCTION_AND_CLUSTER_BOOTSTRAP`

**[frozen here]** throughout, unless a step names S0.1. The procedure runs
on P-PRIMARY under JR-C where the identification/source checks allow it.
Run those checks before conformance residual inspection; retain every
unavailable member and publish supported steps and all statuses (§4.5,
§6.3, §9.5, §10). Run and report the applicable steps for each
supported sensitivity. Sensitivity outcomes do not gate. The input
and transcription checks in §10 still apply. Follow this order.

1. Pin every available input under §10, including source files at the hashes in §13 and the fit job's
   manifest, module versions, the seed (§9.3), and the reference
   population files.
2. Extract supported source estimates and run the available source
   checks (A2–A4). Evaluate §10's comparisons and §6.3's preflight.
3. Only with complete support, solve and validate all fifteen
   P-PRIMARY tables with `RelativeRiskSpec` and run A1, A5 and A6.
4. Only with the requisite fits and inputs, compute joint reconstructions,
   e65 residuals and diagnostic bounds (§9.2–§9.4).
5. Run supported invariants (§9.6). Mark each unperformed check or
   product unavailable and keep its affected members inconclusive
   unless they fail. No unavailable check counts as success.
6. Apply the pass conjunction (§9.5).

### 9.1 Deterministic reconstruction checks (tier A)

These run at the point estimate and carry no Monte Carlo error. Any
failure stops the procedure (§10, `GATE_FAIL_OR_REGRESSION_FAIL`).

- **A1, exact printing intervals.** For a target built from two printed
  values `r_k` and `r_ref` with half-width `h`, the interval for
  `L = ln r_k − ln r_ref` uses the transformed endpoints of both:
  `[ln(r_k − h) − ln(r_ref + h), ln(r_k + h) − ln(r_ref − h)]`. The
  procedure never uses the approximation `h / r` as a log tolerance (S0.1
  §2.5). The half-widths are 0.005 for an RMR; 0.0000005 for a six-decimal `qx`;
  0.5 for a printed `lx` or `Tx` (used only in §9.2's open interval);
  0.05 per 100,000 for an NCHS education rate, carried through
  `q = m / (1 + m/2)`; `δ_dig` (§7.2) for a digitized RMR; and zero for an
  NHIS estimate this project computes. The model-implied contrast must lie
  inside the interval widened by **ε = 1 × 10⁻⁶** in log units on each
  side. ε is the only extra residual tolerance this record sets: it covers
  the solver's `1 × 10⁻¹⁰` convergence and floating-point accumulation,
  and it cannot relax e65's limit. Where `r − h ≤ 0` leaves an endpoint
  undefined, that side of the interval has no bound and the check applies
  to the other side only.
- **A2, the source agrees with itself.** For every quintile, band, sex and
  table year, the interval for `ln(rate_k / rate_q3)` from Tables 1–6
  (four-decimal rates) must overlap the interval for `L_E(k)` from Tables
  7–12. Non-overlap fails A2. Report an unresolved inconsistency and
  investigate both transcriptions and the source before assigning a cause.
- **A3, digitization.** All 210 validation points pass (§7.2).
- **A4, two transcriptions agree** on every printed string of each present table for extraction (§7.2, §11.2), including optional ones.
- **A5, SM1's cell log on `R_ref`.** At every knot, no cell is
  infeasible. Check each feasible cell's weighted expected deaths at
  fixed inputs against the accounting tolerance and report capped-row
  counts (`normalizer.py:17–35,338–375`).
- **A6, coverage.** Every knot's table holds every dimension × category ×
  sex × age 0–120 once, with zero reference coefficients
  (`specification.py:171–197`).

### 9.2 Life expectancy at 65 [frozen here; limit frozen, S0.1 §2.5]

- **Reference population and marginalization.** Construct group inputs
  only for the required earnings and race e65 series, starting at 65.
  Use zeros at 0–64 as an inert prefix for array indexing alone. The
  backward recursion at 65 never reads it (`life_table.py:168–177`).
  Keep younger ages for the separate calibration equations. For group
  `g`, sex `s`, knot `t` and required single age `a`, `h_g(a)` is the
  average of SM1's normalized probabilities over `g`'s rows of `R_ref(t)`
  (the other two dimensions' categories weighted by §6.3’s `M_u`), within the
  target's subpopulation: Social Security recipients at 62–89 for OACT
  targets and the whole population otherwise, and the whole population at
  every age above the subpopulation's range. `h_all(a)` is the same
  average over every row of that subpopulation. The fitted group
  probability is `q_F,g(a) = q_base(s, a, t) × h_g(a) / h_all(a)`.
- **Before solving or scoring each applicable quantity**, require finite
  positive denominators (including weight sums, `h_all`, source totals
  and tail divisors), positive finite log arguments, finite probabilities
  in `[0,1]`, a strictly positive terminal probability, finite positive
  tail expectations and finite hazards wherever a hazard enters (§4).
  Check every required row, group, target and draw. In particular `q=1`
  cannot supply a finite log hazard. Reject invalid inputs or derived
  values under `SOURCE_UNAVAILABLE` (viii) before calling the life table
  (`life_table.py:92–107`). Never clip `q_F`. The explicit source-target
  caps below stand. Point and numerical gate failures retain priority.
- **Earnings targets.** `q_T,g(a) = min(1, q_base(s, a, t) × ρ_g(a))` at
  every age 65–120, with `ρ_g` the RMR of `g`'s band at the knot (after
  backcasts and holds; above 89 the 85–89 RMR), and
  `e65_T,g = life_expectancy(q_T,g[0..120], 65)` under the closing rule
  below. OACT publishes RMRs, not life tables, so it has no closing of its
  own, and S0.1 asks for a fixed tail rule (audit lines 643–646).
- **Race and Hispanic-origin targets keep NCHS's conventions.** S0.1
  requires "the source's age/closing conventions" for NCHS life-table
  targets (audit lines 647–648). At single ages 65–99,
  `q_T,g(a) = min(1, q_base(s, a, t) × ρ_g(a))`, with
  `ρ_g(a) = q_g(a) / q_total(a)` from the knot's NCHS tables for
  `hispanic`, `white_non_hispanic` and `black_non_hispanic` (M-R6), and
  `q_source,other(a) = 1 − (1 − q_NHW(a))^HR_b(a)` followed by
  `ρ_other(a) = q_source,other(a) / q_total(a)` for `other_non_hispanic`.
  Only then rescale by `q_base` and cap, as above. `HR_b(a)` is the NHIS
  hazard ratio of `a`'s band. M-D4's constant-force conversion acts on the
  source NH white probability before its ratio to the source total;
  applying HR to either a probability or the already rescaled baseline
  would define a different target. The 85+ input remains unidentified
  under §4.5. Even with support this is an **aggregation approximation**.
  Section 4 averages row hazards. Converting a ratio of those averages
  on the NH white mean probability need not reproduce the mean of the
  other group's row probabilities (§11.7). Survivors run
  `l(65) = 1` and `l(a + 1) = l(a)(1 − q_T,g(a))`, and person-years
  `L(a) = (l(a) + l(a + 1)) / 2`, NCHS's equation 17 (NVSR 75(5) p. 61).
  The open interval closes as NCHS closes it. NCHS sets `∞q100 = 1.0`,
  `∞d100 = l100` and `∞L100 = T100`, "the sum of the extrapolated Lx
  values for ages 100–120" (pp. 61–62), so the interval's life expectancy
  is `e100 = T100 / l100`. The target applies the group's ratio to the
  baseline as M-R6 does at single ages:
  `e100_T,g = e100_base × e100_g / e100_total`, where `e100_g` and
  `e100_total` divide the printed `Tx` by the printed `lx` in the "100 and
  older" rows of the group's and the total's tables, and
  `e100_base = life_expectancy(q_base(s, ·, t)[0..120], 100)`. For
  `other_non_hispanic`, `e100_T = e100_base × (e100_NHW / e100_total) /
  HR_85+`. **M-R7, open-interval central-rate scaling (assumption):**
  apply the 85+ NHIS hazard ratio to the NH white open-interval central
  rate before dividing by the source total's central rate and rescaling
  the baseline's central rate. This separate assumption equates that HR
  to a central-rate multiplier; constant force at single ages alone does
  not imply it. An open interval's central death rate is `l100 / T100 =
  1 / e100`, so this applies the source's ratio of open-interval death
  rates. Then `e65_T,g = (Σ_{a=65..99} L(a) + l(100) × e100_T,g) / l(65)`,
  which equals `life_table.py`'s backward recursion from 99 down to 65
  seeded with `e100_T,g`.
- **The model side, and the closing rule.** `e65_F,g =
  life_expectancy(q_F,g[0..120], 65)` for every group: the backward
  recursion with the constant-terminal-`q` closing at the last age
  (`life_table.py:17–37, 181–203`), applied to the fitted probabilities,
  whose race coefficients at 100–120 hold the age-99 value (§5). The
  module calls that closing "a builder default awaiting ratification"
  (lines 30–31); this record fixes it for the model side, the earnings
  targets and `e100_base` only. Target and model therefore close the top
  differently for race and Hispanic origin, so a mismatch in the tail
  reaches the residual instead of cancelling. No ruling this record cites
  prescribes the earlier construction, in which both sides shared the
  repository's tail: the design's §5.3 sets the 0.1-year limit, and the
  design mentions the closing only to call it "a builder-default
  constant-terminal-q closing rule that awaits ratification" (line 143;
  line 1146 repeats that §2.1 discloses it). So no sensitivity keeps that
  construction.
- **The limit.** `|e65_F,g − e65_T,g| ≤ 0.1` year, **the design's
  limit, which stays at 0.1 year** (design §5.3), for every earnings
  quintile and every race and Hispanic-origin group, both sexes, at every
  knot. Education has no e65 target: NCHS stops at 64 and S0.1 applies the
  limit to earnings groups and NCHS life-table targets; education's
  targets are contrasts under §9.1 and §9.3.

### 9.3 Uncertainty

S0.1 §2.5 requires simultaneous 95 percent Bonferroni bounds over
the family. Preserve NHIS strata, PSUs and family clusters, use ACS
replicate weights for its denominators and preserve shared-source
covariance. Never bootstrap people independently or assign zero
uncertainty to a rate because deaths come from complete registration.
Report the four components separately and combine the available ones
for diagnostics. The procedure alone cannot establish simultaneous
coverage.

| Component | Source | How the engine draws or computes it |
|---|---|---|
| U1, rounding and digitization | Every printed value; every digitized RMR | Uniform within the printing interval of §9.1, independently for each printed cell; uniform within `±δ_dig` for each digitized value |
| U2, random mortality variation | NCHS education | Poisson on the printed death counts: the `1/D` term of Formula 9 (NVSR 74(4) p. 132) and nothing else. Formula 9's ACS term `(SE(P)/P)²` enters through U3's replicate refits, so the ACS variance counts once |
| | NCHS life tables | Poisson with expected deaths `q_x × P_x`, where `P_x` is the group's population at age `x` in `R_ref(t)`. The life-table reports print no death counts, so this is a registered approximation, used at the Medicare-supplemented ages too. For the open interval (§9.2), Poisson on its central rate `1 / e100` with expected deaths `P_100+ / e100`, `P_100+` being the group's population at 100 and over in `R_ref(t)` |
| | OACT | **[open]** Study 129 prints rates and RMRs but no deaths or exposures (Tables 1–12), so the source cannot supply this component (row S2-24). It closes only through one of the three recorded routes below. Its direct and joint dependencies bar both earnings and race e65 members from passing while it stays open |
| U3, survey sampling | ACS (reference population and NCHS education denominators) | Refit each replicate under §6.2 and each year's documented variance formula. Scale each published category population by the replicate/full PUMS share ratio below. Use all 80 deviations from the published point for that denominator. Report replicate SE relative to published SE where available, including E-S1 |
| | NHIS–LMF | Rao–Wu rescaled bootstrap: PSUs resampled with replacement within strata, separately for each design period: the 2009 layout's `STRAT_P`/`PSU_P` and the 2016 and 2018 layouts' `PSTRAT`/`PPSU`, with the periods' strata kept distinct, as the 2018 survey description directs for pooled years: years within one design period pool as one, and different periods count as statistically independent, with distinct strata (pp. 92–93); the fit job reads which names each intervening year uses. Use family key `(SRVY_YR, HHX, FMX)` and person key `(SRVY_YR, HHX, FMX, FPX)`; survey description p. 71 defines the identifiers for within-year merges. Require §4.5’s lossless linkage before eligibility filtering. Before resampling, check that each family nests in exactly one `(design_period, stratum, PSU)`, and keep all of each person's follow-up together. Never merge PSUs or strata. Failed nesting or fewer than two PSUs in any full-sample stratum stops the NHIS variance calculation under `SOURCE_UNAVAILABLE` (viii), and blocks education, race and SM2. For `n_h ≥ 2` PSUs, draw `n_h − 1` with replacement; a PSU drawn `m_hi` times takes multiplier `n_h m_hi / (n_h − 1)`. Repeat §4.5 for each contrast in every draw. Use the full pooled sample's design units before subpopulation restriction, preserving zero-contribution PSUs. A singleton cannot yield an admitted zero variance. Survey description pp. 92–94 supports pooling 2009–2015 and 2016–2018 within their respective design periods and separating the periods, not merging units |
| U4, linkage and perturbation sensitivity | NHIS–LMF | For linkage report one discrete nongating alternative to `SA_WGT_NEW`. Use final annual `WTFA_SA`, never interim `WTIA_SA`, with the same `ELIGSTAT = 1` restriction and retained-year divisor (§4.5). Verify each year’s layout. The LMF description pp. 3–4 describes post-stratified survey weights and eligibility adjustment, and the dictionary p. 4 names the adjusted sample-adult weight. Neither names the original field. Only the final weight includes post-stratification (2018 Survey Description p. 68), so SM2 identifies it by definition. Perturbation: **[open]**, because public data cannot assess it. NCHS substituted synthetic data "for follow-up time or underlying cause of death for select records" and did not perturb vital status (LMF description p. 1), and the public data dictionary flags none of the altered records, so no public alternative can isolate the effect. The three closure routes below govern it; use of restricted-use linked files would first need an amendment to their exclusion (§3.4). Every NHIS target, every comparison using NHIS and every joint-fit product carries "public-file perturbation not assessed". Public data cannot size this component, so it enters no numeric bound; the dependency rule below carries it into verdicts. X-R1, which recodes `HISPAN_I` 10 and 11, is a crosswalk sensitivity (§8.2), not part of U4 |

**Component and residual dependencies [frozen here, coordinator's r2
ruling].** Treat LMF perturbation and OACT random variation component by
component and residual by residual. Separate reporting exempts neither
component when a required bound needs it. S0.1's rule (audit lines
661–669) keeps those members inconclusive until their components close;
a point residual outside tolerance still fails. Do not instead mark an
uncertain input target inconclusive merely because it is an input.

- **Every derived earnings e65 and every derived race/Hispanic-origin
  e65 member needs both components, absent a reviewed invariance proof.**
  The 150 earnings members and 120 race members (§9.4) use
  `q_F,g = q_base h_g / h_all`, and `h_g` averages the jointly normalized
  risks. The joint system is `F(β, w) = T_E,T_D,T_R` (§6.3), so locally
  `dβ = J⁻¹ dT` when the rank checks pass. The shared normalization and
  non-product `w(k,d,r)` give cross-dimension derivatives: a change in
  OACT's earnings targets can change race `h_g` with the race targets
  fixed. NHIS perturbation changes exposure, attained-age allocation and
  its fitted hazard targets (§4.5; LMF description p. 1); their change
  can change earnings single-age `h_g` while its band target stays fixed.
  A band-average constraint does not fix its single-age probabilities,
  and the e65 recursion uses those probabilities separately (§9.2).
  Race e65 has a direct NHIS dependency for the other group too. Thus
  neither freezing the other target nor reporting a component separately
  removes the joint dependency. The one-age and two-age invented
  fixtures in §11.7 exhibit the two directions; they prove no invariance.
- **Reconstruction exemption only for successful refits.**
  Within each successful refit at every imposing knot, compare the implied contrast with the identical perturbed target.
  For NHIS, OACT and NCHS, the common target then cancels from that
  reconstruction residual up to solver tolerance. This component
  exemption supplies no coverage and never applies to e65. It requires
  the same estimand and perturbation on both sides, full support and
  rank, and successful fits at all imposing knots. An unperformed refit
  earns no exemption. Missing identification or support means
  unavailable products and retained inconclusive members under
  `SOURCE_UNAVAILABLE`. Keep numerical and point failures under
  `GATE_FAIL_OR_REGRESSION_FAIL`.
- **Exactly three closure routes, by component and residual.** Before
  any outcome, a recorded amendment may (1) use uncertainty the source
  publishes, (2) use deaths or exposure the project obtains sufficient
  to construct the needed uncertainty, or (3) cite a reviewed invariance
  proof that removes the component's dependency from that residual over
  the full registered domain, including normalization, capping and
  tails. For OACT, (1) needs uncertainty/covariance for the fitted
  sex × band × quintile × year targets and derived bounds; (2) needs
  their death or exposure counts and the corresponding rate/exposure
  information; (3) must cover indirect race effects as well as any
  claimed earnings invariance. For LMF, (1) needs NCHS information sizing
  follow-up-time perturbation with shared-target dependence; (2) needs
  unperturbed deaths/exposures or a documented aggregate counterpart
  that identifies that component. Public totals alone do not separate
  synthetic follow-up. Restricted-use linked files remain excluded;
  that route would first need the exclusion amended. Route (3) must
  cover event exposure, attained age and both directions of joint
  propagation for each residual it exempts. A §11.1 amendment names the
  person who chose the route, when they chose it and its evidence.
- **Run and publish while components stay open.** The fit does not wait
  for closure. Publish supported residuals and diagnostic bounds,
  omissions and all statuses under §6.3 and §11.5. Mark uncomputed
  products unavailable. Using a later closure
  for a verdict requires a new registered
  version in the lane's attempt ledger under
  `GATE_FAIL_OR_REGRESSION_FAIL`. Preserve the first attempt's published
  verdicts and ledger entries; nothing replaces them. The new version
  discloses which first-attempt residuals and bounds its authors had seen,
  and records who chose the closure route and when.
- **Consequence and hand-on.** Lifetime earnings, race and Hispanic
  origin, and SM2 as a whole cannot pass until every member's needed
  components close. Education keeps its separate reconstruction-conformance
  status, subject to every other rule, including the 85+ age limit.
  **Review r3, ruling 1 settles the hand-on.** This record registers
  no coefficient estimand for interval inference. Keep both §10 stop
  scopes unchanged. Label omissions "OACT random variation not included"
  and "public-file perturbation not assessed".

  > Transfer only computed diagnostic intervals, with their verdicts, covered and omitted components including OACT variation and LMF perturbation, residual-specific exemptions and coverage limits. No residual bound defines a coefficient interval. An inconclusive SM2 grants no calibrated status, permission for dependent SM3 registration or SM4 use. All failed-gate stops stand.
- **OACT variation and comparisons.** Withhold the OACT Poisson
  sensitivity. The record lacks source exposures and a mapping from
  age counts to band RMRs. Nobody knows how omitting this variation
  moves a bound. Only a reviewed amendment can register that diagnostic.
  It closes no component and changes no verdict. Study 129 versus
  Study 124 needs OACT variation for both vintages. Pairs (b) and (c)
  need LMF perturbation because a change in follow-up can move NHIS
  alone. No pair compares a reconstruction with its own target. Apply
  §10's component and coverage checks to all three pairs.

**Draw construction [frozen here].** These diagnostic choices preserve
shared inputs but supply no coverage justification.

- **Ordering.** Use NumPy `Generator(PCG64(child))`, pinning the version
  before outcomes. No stream has supplied a draw. Spawn seven children
  once from §9.3's seed in this zero-based order. U1 uses 0 Study 129,
  1 Study 124, 2 NCHS education and 3 NCHS life tables. U2 uses 4 NCHS
  education and 5 NCHS life tables. U3 uses 6 NHIS.
  Within each stream use draw index first, then ascending source year,
  table before figure, identifier, sex, age, category and quantity
  (numeric indices ascending, strings in UTF-8 byte order). Use unique
  source keys before backcasts or holds. Order surveys by period,
  stratum, PSU and §9.3 family/person keys, ACS by file year and
  original row number. Sample sorted PSU indices with uniform integer
  draws. For each Poisson variate consume one independent uniform
  even at zero mean. Take the least integer with CDF strictly greater
  than that uniform. Reserve keys even on a failed draw. Order life-table
  blocks by year, sex and age, then draw the shared counts in category
  order, the group remainders in that order and the total remainder last.
  Reuse innovations in isolated runs and shared comparisons.
  Append only for unfinished series. Never reseed by outcome.
- **U1.** Add `(2U − 1)h` once per printed primitive or digitized point,
  `U` uniform on `[0,1)`, `h` from §9.1 or §7.2 (use half the last
  printed unit for other rounded inputs). Keep counts exact at U1.
  Use perturbed RMRs directly. Transform rates and `qx` only after
  perturbation. For each open interval form `m = lx / Tx` from the
  paired perturbed entries. Derived quantities get no second jitter.
  Outside a component run use point inputs for inactive components.
- **Education.** With printed deaths `D`, denominator `P`, U1 rate
  `r` per 100,000 and independent Poisson count `D*` of mean `D`,
  use `m* = (r / 100000)(D*/D)(P/P*)`, then M-D1. Use unity for
  each inactive factor. For U3 set `P* = P × (s_rep / s_full)`.
  For each file year, sex and band normalize each category's signed
  weight sum by the sum over all three §3.2 attainment categories in
  the same geography, separately for full and replicate weights.
  Match the year, geography (including E-S1), population, controls,
  band, sex and category on both sides. Keep the published adjustment
  in `P` fixed. Do not renormalize across the resulting `P*` values.
  Require positive finite totals for normalization, shares on both
  sides and denominators. Otherwise invoke (viii) for that product.
  A missing ACS year under (iii) leaves that year's denominator
  variance unresolved under (viii), even with a reference donor.
  No other year's shares substitute.
  Sum disjoint counts for totals, including a separate draw for
  unstated deaths where applicable. Never draw an overlapping total
  afresh. Use the printed denominator only once.
- **Life tables.** For each sex, year and single age or open interval,
  take U1 probability or central rate `v` and fixed point exposure `P`
  from U2's table above. For Poisson mean `P v`, divide the drawn
  count by `P` to recover `qx` or `m` (then `e100 = 1/m`). Couple
  NH white, NH black and Hispanic subgroups with the total. Include
  NH AIAN and NH Asian where both tables and exposures support T-R2.
  For subgroup means `λ_i` and total mean `Λ`, set
  `f = min(1, Λ / Σλ_i)` (take `f = 0` if `Σλ_i = 0`). Draw independent Poisson
  counts with means `f λ_i`, plus independent remainders with means
  `(1 − f)λ_i` per group and `max(0, Λ − Σλ_i)` for the total. Each group
  uses its shared count plus its remainder. The total uses all shared
  counts plus its remainder. This approximation shares as much count
  mass as the margins permit even when the proxy exposures disagree.
- **ACS pairing.** Vary one distinct ACS file year at a time with all
  other years at point weights. Use the same replicate index throughout
  that file’s separate sex and age-group solves, including every borrowed input and every use across knots.
  Recompute the whole statistic including any across-knot maximum.
  Sum the year-specific design variances under an explicit independence
  approximation across distinct file years. Never pair unrelated years
  by replicate number. Apply §10 to missing design information.
  Keep linear totals independent of any failed nonlinear use. The
  design variance requires all 80 replicates (2020 accuracy document
  p. 12). One unresolved replicate withholds the ACS variance of its
  dependent products. Report only the number that §6.2’s signed-total
  rule stopped. Nobody has checked how often this leaves proxy-quintile
  products without an ACS variance.
- **Invalid draws.** If an input fails §9.2, a count yields zero where
  positivity matters or a probability over one, or a required fit has
  no finite estimate, record the affected draw and product as unresolved
  under `SOURCE_UNAVAILABLE` (viii). Keep every index and member. Never
  drop, replace, impute, clip or condition on successful draws. An
  invalid draw within a series's required prefix ends that series
  without a bound or retry. Keep its members inconclusive unless they
  fail. Preserve (iv), point failures, numerical
  failures of the joint solver and all other gate stops. Apply this to
  replicates too. A diagnostic-only failure affects that diagnostic alone.

**The engine.**

- **Monte Carlo draws** cover U1, U2 and NHIS's part of U3: initially `B = 2,000`
  draws. Run supported source steps. Only after preflight, refit every
  knot and sex (§6.3) and compute supported residuals. The seed is
  `numpy.random.SeedSequence(2026110101)`, with the order above.
- **ACS replicates** cover the ACS part of U3: one supported refit per replicate,
  with the Monte Carlo inputs at their point values.
- **Component runs, reported only.** One joint Monte Carlo cannot show
  what each component contributes, so the fit also runs U1, U2 and NHIS's
  part of U3 one at a time: the same prefix of `B` draws of that component alone, from the
  same child stream the joint run uses, with every other input at its
  point value and a full refit per draw only with support. The ACS replicate refits already
  isolate the ACS part of U3, and U4's alternative is a discrete fit. For
  each computable residual the fit reports each component's standard deviation
  beside the joint one. The component runs set no bound and change no
  verdict: the bound uses the joint draws and the ACS replicates, because
  capping and the tails make the response nonlinear, and the components'
  variances then need not add up to the joint variance.
- **Combination.** For family member `k`,
  `SD_k = sqrt(Var_MC,k + Var_ACS,k)`, treating ACS sampling as independent
  of the other components. NCHS's education denominators are ACS too, and
  they sit inside `Var_ACS` with the reference population.
- **Shared-source covariance.** Each draw perturbs each printed source
  value once, and every target, refit and e65 in that draw uses that same
  value: the `q3` RMR enters four contrasts; an NH white `qx` enters two
  race contrasts and every race e65 target; an ACS replicate enters the
  reference population and NCHS's denominators together.
- **Separate endpoints and approximation guard.** For each member set
  `z = Φ⁻¹(1 − 0.025 / 6,884) ≈ 4.486`. For the `n` Monte Carlo
  residuals (including each jackknife subset), let `m_j` denote the
  mean of their jth powers about their sample mean, with divisor `n`.
  Use `Var_MC = n m_2 / (n − 1)`, unadjusted moment skewness
  `γ = m_3 / m_2^(3/2)` and `S = sqrt(Var_MC + Var_ACS)`.
  For each `u ∈ {−z, +z}`, set `c(u, γ) = u + (u² − 1)γ/6`.
  The lower endpoint is `r̂ + S c(−z, γ)`; the upper endpoint is
  `r̂ + S c(+z, γ)`. Always compute both; never use one corrected
  quantile as a symmetric half-width. For exactly constant Monte Carlo
  residuals take `γ = 0`; keep any ACS variance in `S`. Monte Carlo skewness alone
  does not estimate combined skewness when ACS contributes variance.
  Freeze the validity guard to finite inputs, `|γ| z < 3`, and explicit
  `c(−z, γ) < 0 < c(+z, γ)` and lower ≤ upper. The skewness guard
  makes the first-order quantile map strictly increasing throughout
  `[−z, z]`, since its derivative is `1 + γu/3`. The guard checks ordering on
  that range only. Outside the guard report
  invalid endpoints and an inconclusive result unless the point fails.
  Never clip or reorder endpoints. First-order Cornish–Fisher intervals
  use the nominal allocation for the included components only. Report
  the guard, omissions and lack of simultaneous coverage with each.
  Neither precision nor a successful reconstruction proves coverage.
- **Monte Carlo error of each endpoint.** Use a delete-one-draw
  jackknife, recomputing `S`, `γ` and `c` with ACS variance fixed, for
  lower and upper separately. For endpoint `E`, with leave-one-out
  endpoints `E_(b)` and their mean `Ē`,
  `SE_MC(E) = sqrt((B − 1)/B × Σ_b (E_(b) − Ē)²)`.
  This includes uncertainty in skewness and SD; `r̂` is the deterministic
  point-fit residual and stays fixed. Every leave-one-out sample must
  pass the same validity guard. Require **each** endpoint's SE below
  `τ_k / 10`: less than 0.01 year for e65 and `ε / 10` for a contrast.
  For each series (member or §10 slot) keep and report the first
  common-stream prefix that passes all guards and both precision
  checks. Its isolated runs use exactly that prefix. A retry for
  another series never reopens a finished result or subjects it to
  later invalid draws. If either `SE_MC(E) ≥ τ_k / 10` or a
  leave-one-out guard fails, double only that series's `B` by appending
  the next common indices, up to 32,000. Exhaustion leaves that series
  inconclusive. A full-sample validity failure ends it immediately
  as inconclusive. Tier A
  carries no simulation error. Point residuals outside tolerance fail
  even when the procedure cannot establish endpoint validity or precision.

### 9.4 The critical family: 6,884 targets [frozen here]

| Block | Count | Tolerance `τ` |
|---|---:|---|
| OACT contrasts (M-E1): 63 observed band-years in 2010–2022 (four bands × 13 years, 80–84 × 8, 85–89 × 3) × 2 sexes × 4 quintiles | 504 | ε |
| e65 by earnings quintile: 5 × 2 sexes × 15 knots | 150 | 0.1 year |
| NCHS education contrasts (M-D1, M-D2): 5 years × 2 sexes × 4 bands × 2 contrasts | 80 | ε |
| NHIS education contrasts at 65+ (M-D4): 3 × 3 bands × 2 sexes | 18 | ε |
| NHIS `college`/`some_college` split (M-D3): 2 sexes | 2 | ε |
| NCHS race contrasts (M-R1): 2 groups × 100 ages × 2 sexes × 15 years | 6,000 | ε |
| e65 by race and Hispanic-origin group: 4 × 2 sexes × 15 knots | 120 | 0.1 year |
| NHIS `other_non_hispanic` contrasts (M-R4): 5 bands × 2 sexes | 10 | ε |
| **Total** | **6,884** | |

**Machine-readable member groups.** These are the same eight groups,
including every unavailable or unidentified member. Contrast kinds below
mean the same-target successful-refit condition of §9.3. Counts here
count quantities, never source table values.

```json
{"sm2_member_groups": [
    {
      "source": "OACT",
      "dimension": "lifetime_earnings",
      "kind": "oact_contrast",
      "knots_or_ages": "63 observed band-years, 2010–2022; six bands 62–89; two sexes, four contrasts",
      "count": 504
    },
    {
      "source": "OACT",
      "dimension": "lifetime_earnings",
      "kind": "earnings_e65",
      "knots_or_ages": "2010–2024; age 65; five quintiles, two sexes",
      "count": 150
    },
    {
      "source": "NCHS",
      "dimension": "education",
      "kind": "nchs_education_contrast",
      "knots_or_ages": "2018–2022; four bands 25–64; two sexes, two contrasts",
      "count": 80
    },
    {
      "source": "NHIS",
      "dimension": "education",
      "kind": "nhis_education_contrast",
      "knots_or_ages": "pooled; 65–74, 75–84, 85+; three contrasts, two sexes; six 85+ members unidentified",
      "count": 18
    },
    {
      "source": "NHIS",
      "dimension": "education",
      "kind": "nhis_split_contrast",
      "knots_or_ages": "pooled; 25–64; two sexes",
      "count": 2
    },
    {
      "source": "NCHS",
      "dimension": "race_hispanic_origin",
      "kind": "nchs_race_contrast",
      "knots_or_ages": "2010–2024; ages 0–99; two groups, two sexes",
      "count": 6000
    },
    {
      "source": "NCHS+NHIS",
      "dimension": "race_hispanic_origin",
      "kind": "race_e65",
      "knots_or_ages": "2010–2024; age 65; four groups, two sexes",
      "count": 120
    },
    {
      "source": "NHIS",
      "dimension": "race_hispanic_origin",
      "kind": "nhis_other_contrast",
      "knots_or_ages": "pooled; 25–44, 45–64, 65–74, 75–84, 85+; two sexes; two 85+ members unidentified",
      "count": 10
    }
  ]
}
```

- **Component eligibility.** Each of the 150 earnings e65 and 120 race
  e65 members needs both OACT random variation and LMF perturbation
  through §9.3's joint dependency rule, until a recorded closure or
  reviewed residual-specific invariance amendment removes that need.
  A successful same-target refit may remove a component dependency
  only. Coverage still gates every member, and point failures stand. Publish
  supported residuals and component-labeled bounds while components stay
  open. A closure after outcomes requires the new registered ledger
  version of §9.3, preserving first verdicts. Section 9.7 computes counts
  with other issues resolved, without changing this family.
- **Joint-survey targets.** The 30 NHIS targets are in the family; they
  are the only targets whose estimates this project computes from survey
  records. NCHS's education rates also rest on a survey, through their
  ACS denominators (§3.2), and U3 carries that sampling error (§9.3).
- **One member per published or estimated quantity.** A target imposed at
  several knots (a backcast copy, a held target or an NHIS target) is one
  member, tested by its largest absolute residual across the knots that
  impose it. The e65 targets differ by knot, because the baseline does, so
  each knot's is a member.
- **What the contrast members test.** For a contrast, the residual is the
  model-implied contrast minus the draw's target after that draw's refit.
  Under §6.3's support/rank checks and the same-target successful-refit
  condition (§9.3), a contrast member shows whether every refit
  reproduces its targets: a
  reconstruction check. The
  e65 members compare two different constructions (the model on the
  reference population against the source's ratios on the baseline), so
  they also test composition, capping and tails. For earnings that test
  is narrow: with `Q̃`'s exact fifths among recipients at 62–89 (§6.2),
  each earnings e65 member checks chiefly whether its band's five printed
  RMRs average to one, plus capping, the spread of composition across the
  band's single ages, and the tail above 89. The race and
  Hispanic-origin e65 members also test the model's tail against NCHS's:
  their targets close the "100 and older" interval as NCHS does, while the
  model keeps the repository's closing (§9.2).
- **What the contrast members cost.** Even when §9.3 exempts their
  reconstruction residuals from component dependencies, all 6,614 need
  coverage. Their inclusion raises the Bonferroni constant for the 270 e65
  members from `Φ⁻¹(1 − 0.025 / 270) ≈ 3.738` to about 4.486, which makes
  the normal approximation about 20 percent wider at fixed SD. The family follows S0.1's
  definition (audit lines 657–659), and this record leaves it unchanged.
- **Not in the family.** The sensitivities of §5, §6.5, §7.3 and §8.2, and the
  sources reported beside the fit.

### 9.5 Pass conjunction

**Review r3, ruling 3 [frozen here].**

> A point outside tolerance fails. Otherwise a member without a reviewed pre-outcome simultaneous coverage justification or deterministic enclosure valid over the registered domain is inconclusive. Approximate intervals are diagnostic only. A comparison without coverage or a required component cannot establish agreement or trigger disagreement. Preserve the first attempt under the new-version rule.

This round registers neither justification nor enclosure. Every member
that passes its point check therefore stays **inconclusive**. Approximate
intervals serve only as diagnostics. Admission evidence must enter by a
reviewed, recorded amendment under §11.1 before any outcome, covering all relevant
components, dependencies and the full domain, including repeated knots.
After outcomes §9.3's new-version and disclosure rules apply.

SM2 can earn "calibrated, not validated" only by meeting all four requirements.

1. Every tier A check passes (§9.1).
2. Each of the 6,884 members has a point and a justified simultaneous
   bound or valid enclosure wholly inside `±τ_k`, meets §9.3's applicable
   validity, numerical precision and component rules and has full support.
3. Every invariant of §9.6 holds.
4. No condition in §10 blocks.

Report unavailable products separately from verdicts. Any observed
point failure dominates missing checks, bounds or coverage, including
at other imposing knots. A dimension with a failure fails. Otherwise,
any unresolved member or required comparison leaves it inconclusive.
A gate failure takes precedence over inconclusiveness for SM2.

A member whose point residual lies inside `±τ_k` but whose bound crosses
it is **inconclusive**; a member whose point residual lies outside fails.
Absent failure, an inconclusive member makes its dimension inconclusive (e65 by quintile
and OACT contrasts: lifetime earnings; education contrasts: education;
race contrasts, race e65 and `other_non_hispanic`: race and Hispanic
origin). **A bound too wide to judge never passes.** The record publishes
each dimension's status; SM2 passes as a whole only when all three pass,
because SM1 needs all three. Every derived earnings and race e65 member
needs OACT random variation and LMF perturbation through the joint fit,
unless a reviewed invariance amendment removes that dependency (§9.3).
While either needed component stays open, such a member is inconclusive
or fails whatever its numeric bound, so lifetime earnings, race and
Hispanic origin, and SM2 cannot pass. Education retains its own
reconstruction-conformance status subject to all other findings; §4.5's
six education and two race 85+ members cannot pass under option (b).
Every failed, unavailable or unidentified member stays in the 6,884-member
conjunction. Endpoint invalidity or inadequate endpoint precision cannot
turn an inconclusive member into a pass. Each unresolved comparison
leaves every dimension it touches inconclusive unless it fails, and
never counts as agreement. A supported disagreement removes competing
sources from fitted roles as §10 requires. That removal never
shrinks the family or earns admission.

### 9.6 Invariants (design §6)

- **Life tables.** Every fitted group life table (`q_F,g` for each knot,
  sex and group) satisfies `data/life_table.py`'s invariants:
  `period_life_table` and `life_expectancy` agree mathematically at
  positive survival with `f0 = 0.5`, the uniform-deaths convention
  (`life_table.py:139–147,168–177`). The forward table returns `NaN`
  where `lx = 0`. Compare conditional expectations and radix invariance
  only at positive survival in both tables. For binary64 comparisons
  require absolute error at most `10⁻¹² × max(1, |backward value|)`
  in years. Positive subnormal survival can lose the terminal half
  year. If any forward term becomes subnormal, underflows or
  overflows, check the same forward sums in extended precision
  with rescaling from the comparison age to unit survival.
  Never count an unperformed check as success. Survivorship and
  remaining person-years `Tx` stay nonnegative and nonincreasing with age.
  Interval person-years `Lx` stay nonnegative. At positive survivorship
  changing the radix leaves life expectancy unchanged and raising any
  `q` cannot raise it at an earlier age (`life_table.py:39–51`).
- **Registered ordering.** For each sex and knot: if the earnings e65
  targets rise strictly from `q1` to `q5`, the fitted e65 must rise the
  same way. Otherwise report "source unordered" without failing this
  check. NHIS's education hazards at 65+ follow the
  same rule (`less_than_high_school` ≥ `high_school` ≥ `some_college` ≥
  `college` in the targets implies the same in the fit). Race and
  Hispanic origin carry no registered ordering.
- **Permutation invariance.** Refitting with every input table's rows
  and the reference population's rows permuted gives coefficients equal
  within `1 × 10⁻¹²` in log units.
- **SM1.** Each table passes `RelativeRiskSpec`; SM1's cell conservation
  holds on `R_ref` at every knot; SM1's own test modules pass unchanged.

### 9.7 Eligibility while components stay open

These count **eligibility to pass**, considering each component with all
other issues resolved, including age identification, source availability,
endpoint validity, coverage and the same-target successful-refit condition. Actual
point failures remain failures. No real-data verdict enters these counts.
They follow §9.3's needed-bound rule, not an input-target override.
Option (b)'s eight unidentified 85+ contrasts remain in the member list;
they cannot pass the actual conjunction (§9.5), but these component-only
counts resolve that separate issue by definition.

<!-- sm2-eligibility-table:start -->
| Open component(s) | Dimension | Cannot pass | Still eligible |
|---|---|---:|---:|
| OACT random variation | lifetime_earnings | 150 | 504 |
| OACT random variation | education | 0 | 100 |
| OACT random variation | race_hispanic_origin | 120 | 6010 |
| OACT random variation | **Total** | **270** | **6614** |
| LMF perturbation | lifetime_earnings | 150 | 504 |
| LMF perturbation | education | 0 | 100 |
| LMF perturbation | race_hispanic_origin | 120 | 6010 |
| LMF perturbation | **Total** | **270** | **6614** |
| OACT random variation + LMF perturbation | lifetime_earnings | 150 | 504 |
| OACT random variation + LMF perturbation | education | 0 | 100 |
| OACT random variation + LMF perturbation | race_hispanic_origin | 120 | 6010 |
| OACT random variation + LMF perturbation | **Total** | **270** | **6614** |
<!-- sm2-eligibility-table:end -->

The generator reads §9.4's member groups from the path argument and
stores no family or dimension count in code. Its dependency function uses
source, dimension and kind. The test states its case table separately
from §9.3's prose: reconstruction contrasts need neither component under
the cancellation condition; both e65 kinds need both components. It
checks exact table reproduction both in memory and byte for byte on
subprocess stdout, the family total, every subset's
partition by dimension, monotonicity when components close, per-kind
counts and dependencies, and Hypothesis lists against independent
enumeration. Two synthetic kinds need opposite single components, so
the union differs from the intersection even though the actual family
cannot distinguish them. The generator and real dependencies stay intact.
The suite has 16 cases. Hypothesis uses no database or deadline and omits `Phase.explain`.

**CI does not run these blocks.** Any amendment to the member list must
extract and rerun them. From the repository root the exact extraction
command is:

```bash
.venv/bin/python -I -B - <<'PYEXTRACT'
from pathlib import Path
import re
record = Path('docs/design/mortality_ses_sm2_freeze.md').read_text()
out = Path('.sm2-fix2-scratch/eligibility')
out.mkdir(parents=True, exist_ok=True)
pattern = r'^```python\n(# sm2-eligibility: (generator|test)\n.*?)^```$'
blocks = {kind: code for code, kind in re.findall(pattern, record, re.M | re.S)}
assert set(blocks) == {'generator', 'test'}
for kind, name in [('generator', 'eligibility.py'), ('test', 'test_eligibility.py')]:
    (out / name).write_text(blocks[kind])
PYEXTRACT
```

Then, from `.sm2-fix2-scratch/eligibility/`, run:

```bash
../../.venv/bin/python -I -B -m pytest -q -p no:cacheprovider --noconftest -c /dev/null --rootdir=. --basetemp=../pt test_eligibility.py
```

```python
# sm2-eligibility: generator
import json
import re
import sys
from pathlib import Path

COMPONENTS = ("OACT random variation", "LMF perturbation")
DIMENSIONS = ("lifetime_earnings", "education", "race_hispanic_origin")


def dependencies(source, dimension, kind):
    """Same-target successful-refit reconstruction contrasts only."""
    contrasts = {
        ("OACT", "lifetime_earnings", "oact_contrast"),
        ("NCHS", "education", "nchs_education_contrast"),
        ("NHIS", "education", "nhis_education_contrast"),
        ("NHIS", "education", "nhis_split_contrast"),
        ("NCHS", "race_hispanic_origin", "nchs_race_contrast"),
        ("NHIS", "race_hispanic_origin", "nhis_other_contrast"),
    }
    if (source, dimension, kind) in contrasts:
        return frozenset()
    if (source, dimension, kind) in {
        ("OACT", "lifetime_earnings", "earnings_e65"),
        ("NCHS+NHIS", "race_hispanic_origin", "race_e65"),
    }:
        return frozenset(COMPONENTS)
    raise ValueError("Unregistered member kind/source/dimension")


def read_groups(path):
    record = Path(path).read_text()
    match = re.search(r"```json\n(\{\"sm2_member_groups\".*?\})\n```", record, re.S)
    groups = json.loads(match.group(1))["sm2_member_groups"]
    for group in groups:
        if not isinstance(group["count"], int) or group["count"] < 0:
            raise ValueError("Invalid member count")
        dependencies(group["source"], group["dimension"], group["kind"])
    return groups


def grouped_counts(groups, opened):
    counts = {dimension: [0, 0] for dimension in DIMENSIONS}
    for group in groups:
        needs = dependencies(group["source"], group["dimension"], group["kind"])
        barred = bool(needs & set(opened))
        counts[group["dimension"]][0 if barred else 1] += group["count"]
    return counts


def markdown(groups):
    lines = ["| Open component(s) | Dimension | Cannot pass | Still eligible |",
             "|---|---|---:|---:|"]
    scenarios = [(component,) for component in COMPONENTS] + [COMPONENTS]
    for opened in scenarios:
        label = " + ".join(opened)
        counts = grouped_counts(groups, opened)
        for dimension, (barred, eligible) in counts.items():
            lines.append(f"| {label} | {dimension} | {barred} | {eligible} |")
        barred = sum(pair[0] for pair in counts.values())
        eligible = sum(pair[1] for pair in counts.values())
        lines.append(f"| {label} | **Total** | **{barred}** | **{eligible}** |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(markdown(read_groups(sys.argv[1])), end="")
```

```python
# sm2-eligibility: test
import importlib.util
import itertools
import re
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import Phase, given, settings, strategies as st

HERE = Path(__file__).resolve().parent
RECORD = HERE.parent.parent / "docs/design/mortality_ses_sm2_freeze.md"
spec = importlib.util.spec_from_file_location("sm2_eligibility", HERE / "eligibility.py")
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)
OACT, LMF = "OACT random variation", "LMF perturbation"
# Independent case table from §9.3's prose, one row per member kind.
CASES = [
    ("OACT", "lifetime_earnings", "oact_contrast", ()),
    ("OACT", "lifetime_earnings", "earnings_e65", (OACT, LMF)),
    ("NCHS", "education", "nchs_education_contrast", ()),
    ("NHIS", "education", "nhis_education_contrast", ()),
    ("NHIS", "education", "nhis_split_contrast", ()),
    ("NCHS", "race_hispanic_origin", "nchs_race_contrast", ()),
    ("NCHS+NHIS", "race_hispanic_origin", "race_e65", (OACT, LMF)),
    ("NHIS", "race_hispanic_origin", "nhis_other_contrast", ()),
]
SINGLES = [
    ("invented", "education", "only_oact", (OACT,)),
    ("invented", "education", "only_lmf", (LMF,)),
]
EXPECTED = {case[:3]: set(case[3]) for case in CASES + SINGLES}


def inject_singles(monkeypatch):
    original = generator.dependencies

    def needs(source, dimension, kind):
        if kind == "only_oact":
            return {OACT}
        if kind == "only_lmf":
            return {LMF}
        return original(source, dimension, kind)

    monkeypatch.setattr(generator, "dependencies", needs)


def test_counts_by_kind():
    groups = generator.read_groups(RECORD)
    counts = (63*2*4, 5*2*15, 5*2*4*2, 3*3*2, 2, 2*100*2*15, 4*2*15, 5*2)
    actual = [(g["source"], g["dimension"], g["kind"], g["count"]) for g in groups]
    expected = [(*case[:3], n) for case, n in zip(CASES, counts, strict=True)]
    assert sorted(actual) == sorted(expected)


def test_opposite_single_component_union(monkeypatch):
    inject_singles(monkeypatch)
    groups = [dict(source=s, dimension=d, kind=k, count=n)
              for (s, d, k, _), n in zip(SINGLES, (2, 3), strict=True)]
    left = {("only_oact", i) for i in range(2)}
    right = {("only_lmf", i) for i in range(3)}
    union = left | right
    assert left.isdisjoint(right) and left and right
    for opened, ids in [({OACT}, left), ({LMF}, right), ({OACT, LMF}, union)]:
        counts = generator.grouped_counts(groups, opened)
        assert counts["education"] == [len(ids), len(union - ids)]
        for group in groups:
            n = sum(kind == group["kind"] for kind, _ in ids)
            assert generator.grouped_counts([group], opened)["education"][0] == n



SUBSETS = [set(subset) for size in range(3)
           for subset in itertools.combinations((OACT, LMF), size)]


def enumerate_members(groups, opened):
    counts = {dimension: [0, 0] for dimension in generator.DIMENSIONS}
    for group in groups:
        needs = EXPECTED[group["source"], group["dimension"], group["kind"]]
        for _ in range(group["count"]):
            counts[group["dimension"]][0 if needs.intersection(opened) else 1] += 1
    return counts


def barred_ids(groups, opened):
    return {(index, member) for index, group in enumerate(groups)
            if EXPECTED[group["source"], group["dimension"], group["kind"]] & opened
            for member in range(group["count"])}


def test_cli_stdout_exact():
    expected = RECORD.read_bytes().split(
        b"<!-- sm2-eligibility-table:start -->\n", 1
    )[1].split(b"<!-- sm2-eligibility-table:end -->", 1)[0]
    result = subprocess.run(
        [sys.executable, "-I", "-B", HERE / "eligibility.py", RECORD],
        stdout=subprocess.PIPE,
        check=True,
    )
    assert result.stdout == expected


def test_record_table_and_total():
    record = RECORD.read_text()
    groups = generator.read_groups(RECORD)
    printed = record.split("<!-- sm2-eligibility-table:start -->\n", 1)[1].split(
        "<!-- sm2-eligibility-table:end -->", 1)[0]
    assert printed == generator.markdown(groups)
    total = re.search(r"### 9\.4 The critical family: ([\d,]+) targets", record).group(1)
    assert sum(group["count"] for group in groups) == int(total.replace(",", ""))


@pytest.mark.parametrize("source,dimension,kind,expected", CASES)
def test_dependency_cases(source, dimension, kind, expected):
    assert generator.dependencies(source, dimension, kind) == set(expected)


def test_every_subset_partition():
    groups = generator.read_groups(RECORD)
    totals = {dimension: sum(group["count"] for group in groups
                             if group["dimension"] == dimension)
              for dimension in generator.DIMENSIONS}
    for opened in SUBSETS:
        counts = generator.grouped_counts(groups, opened)
        assert counts == enumerate_members(groups, opened)
        for dimension, (barred, eligible) in counts.items():
            assert barred + eligible == totals[dimension]


def test_closing_monotonic_and_union():
    groups = generator.read_groups(RECORD)
    for opened in SUBSETS:
        for closed in SUBSETS:
            if closed <= opened:
                assert barred_ids(groups, closed) <= barred_ids(groups, opened)
                a = generator.grouped_counts(groups, closed)
                b = generator.grouped_counts(groups, opened)
                for dimension in generator.DIMENSIONS:
                    assert a[dimension][0] <= b[dimension][0]
    assert barred_ids(groups, {OACT, LMF}) == (
        barred_ids(groups, {OACT}) | barred_ids(groups, {LMF}))
    # Count the union member by member on the registered kinds.
    union = barred_ids(groups, {OACT}) | barred_ids(groups, {LMF})
    counts = generator.grouped_counts(groups, {OACT, LMF})
    for dimension in generator.DIMENSIONS:
        assert counts[dimension][0] == sum(
            groups[index]["dimension"] == dimension for index, _ in union)


def test_contrasts_never_barred():
    groups = [group for group in generator.read_groups(RECORD)
              if group["kind"].endswith("_contrast")]
    for opened in SUBSETS:
        assert not barred_ids(groups, opened)
        assert all(barred == 0 for barred, _ in generator.grouped_counts(groups, opened).values())


@st.composite
def invented_groups(draw):
    cases = draw(st.lists(st.sampled_from(CASES + SINGLES), min_size=0, max_size=20))
    return [dict(source=source, dimension=dimension, kind=kind,
                 count=draw(st.integers(min_value=0, max_value=40)),
                 knots_or_ages="invented") for source, dimension, kind, _ in cases]


@settings(database=None, deadline=None,
          phases=(Phase.explicit, Phase.generate, Phase.shrink))
@given(invented_groups())
def test_grouped_equals_enumeration(groups):
    with pytest.MonkeyPatch.context() as patch:
        inject_singles(patch)
        for opened in SUBSETS:
            assert generator.grouped_counts(groups, opened) == enumerate_members(groups, opened)
```

## 10. Named conditions

These conditions keep both stop scopes intact under ruling 1. Transfer
only the diagnostics §9.3 permits. Nobody tunes to force agreement
(S0.1 §2.5, frozen).

**Source precedence.** First compare every present pinned input to
its expected bytes. An unexpected change invokes `SOURCE_UNAVAILABLE`
(v) and stops the entire run, even for an optional input. Only the
specific ACS documents in §6.2 follow its text/schema checks instead.
A failed document equivalence check invokes (v), except for 2020
mapped dictionary mismatches under (iii) and §6.2’s separate
income-definition rule. Missing mapped data fields invoke (iii).
Record both hashes and the result of those checks. Never repin to
avoid a stop. Then classify absence and layout failures by role.

**Input requirements by stage and product [frozen here].** The fit
records availability against this table before any outcome. Roman
numerals identify `SOURCE_UNAVAILABLE` cases. For optional absence
or layout failure withdraw only the affected year or diagnostic and
record why. Keep any dependent comparison slot unresolved. For every
present input subject to transcription, including Study 124, a failed
two-reader check triggers A4 and `GATE_FAIL_OR_REGRESSION_FAIL`.
Never relabel a failed check as absence. Apply all applicable stops
independently, then the disagreement screen and §6.3 preflight.
Keep missing members, observed failures and the §12 referral.

| Stage and product | Inputs | Status | If absent or unusable |
|---|---|---|---|
| Registry and execution | §11.6 code, reader, environment, seed and module pins | Required | (ix) stop execution before outcomes |
| Reference, mappings, comparisons and e65 | §3.5 baseline accessor and probabilities for each required sex, year and age, subject to M-C1’s year convention | Required | (ix) stop dependent products, block affected dimensions and SM2 |
| Earnings extraction, A2–A4 and paths | Study 129 Tables 1–6 for A2 and Tables 7–12 for RMRs and validation | Required | (ix) stop dependent extraction and checks, earnings admission and SM2. Missing Tables 7–12 also stop dependent digitization checks, primary and table-only products |
| P-PRIMARY and A3 | Study 129 Figures 7–12 | Required | (i) stop SM2 and refer failed digitization to Max (§12). Preserve A3 failure on failed validation |
| Pair (a) | Study 124 Tables 4–8 | Optional input | Withhold affected products. Retain slots |
| Beside and sensitivity products | Cristia Tables 1–6 as applicable, E-S1 pairs (§3.2), T-R2 AIAN and Asian tables and weights | Optional inputs | Withhold affected products only |
| Education and race extraction | §3.2 national rate and population/SE pairs 2018–2022 and §3.3 total, Hispanic, NH white and NH black life tables 2010–2024 including closing fields | Required | (vii) block the dimension and SM2, no shift of the last observed year |
| NHIS estimation and U3 | All 2009–2018 person, sample-adult and public LMF files, linkage description, dictionary, methodology Appendix III, survey design and pooling documentation for retained years, anchor layouts for 2009, 2016 and 2018 | Required | (ii) stop NHIS estimation, block education, race and SM2. An empty retained pool also invokes (ii) |
| NHIS harmonization | Intervening survey layouts | Optional by year | Omit and label only that interview cohort. Require design documentation for every retained year |
| Linkage documentation | Public LMF example read program | Optional | Appendix III still governs linkage |
| U4 linkage diagnostic | Verified final annual sample-adult weight in every retained year | Optional for SM2 admission | Withhold U4 linkage alternative if unavailable |
| ACS reference | 2010–2024 person files, dictionaries, mapped fields, full and replicate weight columns and top-code CSVs | Required | (iii) apply §6.2’s single-year replacement. Two or more missing years block SM2. No donor for U3 education denominators |
| ACS income definition | Separate subject definitions | Required for own slopes | §6.2’s slope borrowing only. If no donor passes, invoke (vi) |
| ACS U3 | Replicate design and variance documentation for each contributing file year, same-year education PUMS inputs | Required | (viii) stop affected variance, keep supported points, block dependent admission |

**Disagreement screen [frozen here].** Keep all 98 slots, separate
from §9.4. Compare only like definitions and sex, overlapping ages,
calendar overlap of at least half the shorter window, and populations
differing at most in institutional coverage. Check actual support (§4.5).
Retain unsupported or noncomparable slots as unresolved. Exclude
OACT versus Cristia (age, years, earnings measure) and the incomplete
composite versus the full other group.

Use the same single-age TR 2026 baseline `q0` for the comparison year
and sex on both sides. Assign it to each pair’s reference population.
Extend each band ratio unchanged to its single ages.

- **(a) Earnings, 50 slots.** Study 129 versus 124, five table years
  1995–2015 (§3.1), two sexes and five quintiles. Use all retired
  workers of that sex and band as reference on both sides. Apply each
  published RMR as `min(1, q0 × RMR)` from 62 through the oldest band
  both print that year (upper boundary 65, 70, 75, 80 or 85).
  The references cover each study’s own eligible workers. The
  upper-age exposure differs in every year (§3.1). All 50 slots
  remain unresolved unless the populations and exposures match.
- **(b) Race and Hispanic origin, 40 slots.** For each NCHS year
  2010–2019, sex and group (`hispanic`, `black_non_hispanic`) use
  NH white as reference at 25–84. Apply `min(1, q0 × q_g / q_NHW)`
  at each age from NCHS. Fit §4.5 in that calendar year by contrast
  in §4.3's M-R4 bands through 84. Apply `1 − (1 − q0)^HR` for NHIS.
- **(c) Education, eight slots.** For 2018 and 2019, both sexes and
  `less_than_high_school` and `some_college_or_more`, use `high_school`
  as reference at 25–64. Pool the two college categories before fitting
  §4.5 by contrast for that year in each M-D1 band. Use the same NHIS hazard conversion
  as (b). For NCHS convert each rate by M-D1 first, then apply
  `min(1, q0 × q_g / q_high_school)`.

**Compatibility by pair.** Apply each row to every listed slot.
A common baseline cannot establish a match. Keep any slot without
a demonstrated match on all four criteria unresolved even after
components and coverage close. No unresolved slot counts as agreement.

| Pair | Population | Categories including reference | Age standardization | Calendar support |
|---|---|---|---|---|
| (a) | Different upper-age exposure (§3.1) | Dynamic AIME fifths against each study’s own total | Crude monthly band exposure, different upper-age mix | Same five printed years, cohort mismatch in each |
| (b) | NHIS weighted civilian noninstitutionalized population excludes active duty (2018 Survey Description p. 9). A match to the life-table population beyond the allowed institutional difference remains unestablished | Bridged race through 2017 versus survey single race, including NH white. From 2018 single-race labels alone do not establish equivalent classification (§4.3, §8.2) | Single-age probabilities versus band hazards conditional on reconstructed age (§4, M-H1). No demonstrated common standard | Each year 2010–2019 separately, subject to §4.5’s actual at-risk intersection |
| (c) | Same NHIS restriction versus resident controls (NVSR 69(13) and 70(8), Internet I–7, p. 15, also NVSR 74(4) pp. 86, 132–133) | Certificate versus interview attainment. Pooling by §8.2 aligns labels only | Crude category age mixes versus age-adjusted hazards (§4) | Each of 2018 and 2019 separately, subject to §4.5’s actual at-risk intersection |

For each side set temporary remaining years to zero at the exclusive
upper boundary (85 for b, 65 for c). Recurse backward with
`e_a = 1 − q_a/2 + (1 − q_a)e_(a+1)` to the first age. Subtract
Study 124 from Study 129 for (a), and NHIS from NCHS for (b) and (c). Apply §9.2's domain checks and §9.3's
shared draws, separate endpoints and error checks to that difference
with `τ = 0.1` year and `z = Φ⁻¹(1 − 0.025 / 98)`. Keep joint vintage
dependence in (a). No independent-vintage assumption closes it.

Ruling 3 makes all comparisons diagnostic only here. Require compatibility, all
needed components (including OACT variation for a and LMF perturbation
for b and c) and reviewed simultaneous 95 percent coverage or valid
enclosure under §9.5 before judging any slot. Only a bound wholly
outside `[−0.1, 0.1]` triggers disagreement. Only a bound wholly inside
can support agreement. Otherwise, including any missing requirement,
record unresolved, never agreement, and keep each touched dimension
inconclusive unless a failure takes precedence. A diagnostic point
alone cannot trigger source removal. Preserve every trigger even if
another slot remains unresolved.

| Condition | Trigger for SM2 | What it stops | Fallback |
|---|---|---|---|
| `GRADIENT_SOURCES_INCONSISTENT` | Any of the 98 slots meets the disagreement rule above | Apply S0.1's frozen consequence (audit 694–696; design 905): OACT stays primary and all competing sources become registered sensitivities. Remove NCHS and NHIS from every fitted role, including NHIS education 65+, the split and the other group. The required education/race targets then lack a fitted source: JR-C, those dimensions and SM2 stop under `SOURCE_UNAVAILABLE`, open identification. Keep every family member and publish the trigger and the stopped statuses. | Competing-source products run only as labeled registered sensitivities; none supplies a fallback fitted role |
| `SOURCE_UNAVAILABLE` | (i) The digitization fails validation, or the digitizer cannot read a figure; (ii) failed §4.5 linkage, missing required NHIS/LMF inputs or empty pool (input table); (iii) a missing ACS year, including a missing top-code CSV or any 2020 mapped dictionary/schema mismatch (§8.2); (iv) the ordered logit does not converge for some file year, sex and age group at point or replicate weights (§6.2); (v) any source file's hash differs from §13 or the fit job's manifest (only the ACS dictionaries and subject definitions in §§13.6–13.7 follow §6.2’s text and schema rules instead); (vi) no ACS year's income-item documents pass §6.2's acceptance rule; (vii) a required NCHS report/table file (§3.2–§3.3) is missing or fails its layout; (viii) unidentified NHIS open-band ages (preflight stops the entire solve at all fifteen knots, §6.3), invalid signed totals (§6.2), missing or invalid same-year denominator inputs (§9.3), invalid dates, inadmissible draws or nonfinite estimates or NHIS nonconvergence (§4.5, §9.3), invalid §9.2 domains, failed support/rank/derivatives, failed family nesting or a full-sample singleton (§4.5, §6.3, §9.3); missing U3 inputs or loss of a required fitted source after disagreement. (ix) missing execution pins, baseline or required Study 129 tables (input table) | (i) P-PRIMARY and SM2, with referral to Max. (ii) NHIS estimation and admission of education, race and SM2; (iii) replace one missing reference year under §6.2, with no replacement for U3 education under (viii). Two or more block SM2's admission; (iv) JR-C, and with it SM2's admission; (v) the run; (vi) JR-C, and with it SM2's admission (a year that fails alone only borrows `λ`, labeled, §6.2); (vii) any missing required NCHS year blocks its dimension and SM2: every missing contrast stays in the family, inconclusive, and every dependent e65 stays inconclusive unless a point fails. In particular a missing frozen last-observed source cannot shift Q6 to an earlier year. This tighter rule removes fix round 1's interior-year admission fallback as well. (viii) the affected estimator/knot/replicate and dimension, JR-C when it cannot form a complete table, and SM2; no dropping members or rank-deficient columns. (ix) stop at the scope in the input table | (i) publish P-TABLE as a labeled sensitivity only with support (§7.3), never substitute it; the Q6 question goes to Max (§12). (ii) T-D1, the M-C3 split and T-R2 only as supported source diagnostics (§5), never as joint inputs. (iv) and (vi) JR-B, labeled, not admitted. (vii) an earlier-year product only as a labeled sensitivity pending an amendment; Q6's primary stays frozen. (viii) §4.5/§10's supported estimates and diagnostic sensitivities only, with no admitted complete primary; none retains a competing source in a fitted role after disagreement. (ix) None |
| `EXPOSURE_UNRESOLVED` | Any report calls a comparison with a source reported beside the fit out of sample or a holdout, or describes a later role as blind to these sources | That claim | None: every SM2 source is an exposed target (§1) |
| `FRAME_ATTRIBUTE_MISSING` | A frame that would use SM2's coefficients lacks a dimension's column; the Microcosm frame lacks education (design §7.2) | Use of the coefficients on that frame; closed-cohort work continues, labeled | None. The reference population's missing lifetime earnings is a declared proxy (§6.2), not this condition |
| `SMALL_CELL_DISCLOSURE` | An agent-visible aggregate violates §11.4 or joint complementary review fails, or a published aggregate from NHIS, LMF or ACS microdata rests on fewer than 100 distinct unweighted people before expansion, or a published death-based cell on fewer than 20 distinct deaths (§11.5) | Emission of that output until the writer suppresses the cell and all revealing complements across outputs and releases | Suppression |
| `CELL_CONSERVATION_BROKEN` | SM1's cell log on `R_ref` at any knot shows an infeasible cell, or a feasible cell that fails the weighted expected-death accounting tolerance at fixed inputs | SM2's admission | None |
| `GATE_FAIL_OR_REGRESSION_FAIL` | A tier A check fails; a family member's point residual lies outside `±τ`; a knot's calibration fails to converge or its prescribed starts disagree (§6.3); an invariant fails; an SM1 test regresses | SM2's admission and everything resting on it: SM3's registration on these coefficients and SM4's use of them. The fit publishes the result with no seed selection and no tolerance relief; a new attempt needs a new registered version and enters the lane's attempt ledger (design §8) | None |
| `WEAK_POWER_OR_VACUITY` | A family member is inconclusive (§9.5). This includes in-tolerance points without justified coverage or enclosure, derived earnings or race e65 members with open dependencies and unidentified 85+ members (§4.5, §9.3). The condition also applies when a comparison remains unresolved for a dimension or a report presents successful reconstruction as evidence that the gradients are right | The affected dimension's admission, and with it SM2's admission as a whole (§9.5); the claim | None. SM2 makes no 0.90-power claim (S0.1 §2.5). The fit still publishes supported residuals and diagnostic bounds, unavailable flags and every dimension status, except what §11.5 withholds |

## 11. Build plan

### 11.1 When the fit job starts

**The fit job starts only after this record merges.** Its brief and its
first commit cite the controlling merge commit and this file's blob hash
at that commit
(`git rev-parse <merge>:docs/design/mortality_ses_sm2_freeze.md`),
and it refuses to run if the file at its base differs. The controlling
merge is the latest one on `master`, before the fit's first commit, that
changed this file: this record's own, or that of an amendment accepted
and recorded as below. It cites earlier merges as history. Every change
to a frozen item after merge requires an amendment and fresh review.
The mortality, groups and financing lane drafts each amendment.
An independent reviewer accepts it and the project coordinator records
it before any outcome in the applicable version.
Any proposed change to Q4, Q5, Q6 or Q11 goes to Max. After outcomes
§9.3 requires a new version and preservation of the first attempt.

### 11.2 What it builds, in order

All new modules sit under `src/populace_dynamics/mortality_ses/`. SM1's
modules stay unchanged: the `CoefficientPath` protocol,
`HoldLastCoefficientPath`, `RelativeRiskSpec` and `normalize_probabilities`
cover every interface SM2 needs (design §5.1: a new module and a new
registered version per milestone).

1. **`sources.py`.** The source registry: for each input, its publisher,
   title, release date, URL, retrieval date, byte size, SHA-256, and the
   tables, pages, §10 roles and applicable years.
   Record expected and observed hashes, absence, changed bytes,
   schema outcome and disposition separately. Check §10(v) first.
   Pin all available inputs and module versions before any outcome.
2. **`extract_oact.py`.** Two independent transcriptions of Study 129
   Tables 1–12 and available Study 124 Tables 4–8, and their reconciliation; the
   Figures 7–12 vector digitizer with its 210-point validation (§7.2).
3. **`extract_nchs.py`.** Two independent transcriptions of the education
   tables (2018–2022, and 2010–2017 for E-S1) and the life tables
   (2010–2024).
   **`extract_cristia.py`** independently transcribes and reconciles
   Tables 1–6 (PDF pp. 36–41) by the two §7.2 readers. Capture the
   Table 1 weighted and Table 2 mortality-sample shares (§6.4),
   Tables 3–4 ratios, and Tables 5–6 odds ratios and z statistics by
   specification and reference. Mark omitted reference statistics
   unavailable. Record units, denominators, profile and age mapping.
   Never infer a missing z. Apply §10, including A4.
4. **`nhis_lmf.py`.** Readers for the NHIS 2009–2018 sample-adult and
   person files and the LMF files, the §4.5 join checks, harmonization of §3.4 and §8.2, the
   estimator of §4.5 and the Rao–Wu bootstrap of §9.3. Its estimates
   pass to the fit in memory inside the registered run (item 10).
   The fit uses unsuppressed inputs internally. Apply §§11.4–11.5
   before any output leaves that boundary, including diagnostics.
5. **`reference_population.py`.** The ACS reader, the crosswalks, `Q̃`, the
   separate ordered logits and `R_ref(t)` with its replicates (§6.2). The
   calibration reads `R_ref(t)`'s full cell weights in memory, inside the
   same run. Screen every agent-visible output and release (§11.5).
6. **`targets.py`.** The mappings of §4: extracted values to targets, with
   printing intervals and assumption labels.
7. **`joint_fit.py`.** The calibration of §6.3, and the JR-A, JR-B, JR-D,
   JR-E and scaled-`λ` routes.
8. **`paths.py`.** P-PRIMARY, P-TABLE, P-PRE, E-S1 and
   `WideningCoefficientPath` (§7).
9. **`conformance.py`.** §9 in full, and the comparisons of §10.
10. **`scripts/run_sm2_fit.py`**, one registered entry point that writes
    one new artifact (an exclusive output path, with an abort record if it
    stops), and **`docs/design/mortality_ses_sm2_fit.md`**, the fit's
    design note with its invariants.

### 11.3 The extracted-table format

One CSV per source table or figure, and a JSON sidecar holding the
source's registry entry. Columns:

| Column | Content |
|---|---|
| `source_id`, `source_sha256` | Registry key and the file's hash |
| `table_or_figure`, `pdf_page`, `printed_page` | Locator |
| `row_label`, `column_label`, `category_source` | Verbatim strings from the source |
| `category_sm`, `sex`, `age_lower`, `age_upper`, `year` | Mapped keys (§8.2) |
| `quantity` | One of `rmr`, `death_rate`, `qx`, `rate_per_100000`, `deaths`, `population`, `standard_error`, `odds_ratio`, `z_statistic`, `mortality_ratio`, `category_share`, `lx`, `Tx` |
| `printed_string`, `value`, `decimals`, `half_width` | The string as printed, its parsed value, its printed decimals and its printing (or digitization) half-width |
| `age_interval`, `interval_width`, `age_label_printed` | `single_age`, `closed_band` or `open`; a positive width for a finite interval and null for open. An open interval has `age_upper = null`, `age_lower = 100` and the source's printed age-label string. Never encode it as an annual probability at age 100 |
| `quantity_units`, `radix`, `provenance_id` | Units of `lx` and `Tx`, the table's radix identifier, and a link to the sidecar's source hash, page and transcription provenance. Pair `lx` and `Tx` only within the same table, sex, year, open interval and radix |
| `method`, `reader_version` | `text_layer_a`, `text_layer_b` or `vector_digitized`, and the tool version |
| `transcription_check`, `validation_residual` | Whether the two transcriptions agree; for digitized values, the residual at validation points |
| `panel`, `series`, `path_id`, `x_pdf`, `y_pdf`, `axis_anchors`, `transform`, `coordinate_units` | For figures retain the vector locator, page coordinates, calibration points and map to year and RMR. Use null printed fields for unprinted points. Link validation rows to the table key |
| `specification`, `reference`, `denominator`, `missing_reason` | Preserve pooled scope and share units, reference omissions and unavailable statistics separately from numeric zeros |
| `assumption_labels` | The §4–§7 labels that apply (for example `M-E2;BAND_BACKCAST_HOLD_FIRST`) |

### 11.4 How microdata stays out of the repository and out of a job's context

- NHIS, LMF and ACS microdata live outside every repository, worktree,
  scratch folder and Subfleet job folder, under one data directory that Max
  names. Code finds it through the environment variable
  `SM2_MICRODATA_ROOT`, and no prompt to a lane that may open workspace
  files names that path.
- No agent displays a record: no `head`, `tail`, `cat`, `less`, sample,
  `print(df)` or row indexing of a microdata file, and no per-person value
  in a log, test output, fixture, commit, PR body, issue comment or prompt.
- At every reader and output boundary catch exceptions before logging.
  Emit only a fixed safe error code and counts that pass joint review.
  Discard the source exception and raise a clean error outside the
  handler with chaining disabled. Suppress causes, contexts, traceback
  locals and raw parser messages in logs, abort records and test output.
- Require at least two distinct contributors per agent-visible
  aggregate and §11.5’s joint complementary review before emission.
  Use only fixed safe codes outside screened outputs.
- Tests use synthetic fixtures built from the layouts, never survey
  records.
- Runs on real microdata go through the registered entry point on a
  machine that holds the data directory, and print aggregates only.

### 11.5 Suppression rule

Every published aggregate derived from NHIS, LMF or ACS microdata rests on
at least **100 unweighted persons** (the SSA MINT8 Table User Guide's
"Sample Size Restrictions" minimum that S0.1 cites), and every published
death-based cell on at least **20 deaths** (NCHS's own threshold for
showing a rate, NVSR 74(4) p. 132). Count distinct people and death
events on original identifiers before expansion. Count each positive
contributor once per cell, even across fractional ages, quintiles,
follow-up segments or replicates. Union original IDs for pooled cells.
Before any emission check complements jointly across every output an
agent can see, including diagnostics, logs, errors, aborts and test
output, and across releases, prior versions, margins and sensitivities.
Protect both the agent floor and the stricter publication floors where
each applies. Suppress the whole subgroup and any complements that
permit subtraction or reconstruction. Refuse unsafe output (§10).

**An NHIS target below a floor.** A target whose estimate rests on fewer
than 100 unweighted persons or 20 deaths stays in the fit and in the
critical family. Compute its residual and diagnostic bound only in
memory and only where supported. Withhold the estimate, error, bound,
residual and revealing complements. Publish only a safe verdict or
unavailable status, subject to the same joint disclosure review.

### 11.6 Public files to download

Before any outcome, verify deferred URLs, releases, files and layouts.
Freeze exact bytes and SHA-256 for the registry, reference inputs and
baseline, plus code revisions, package and reader versions, seeds and
the complete module manifest (§9). Use §10’s input table and precedence rules.
Deferred work includes 2011–2016 and 2020–2021 life tables, internet
tables for E-S1, remaining layout checks, NHIS intervening documents,
all survey and public linkage data, ACS top-code and replicate design
files and the fit environment. Section 13 gives historical evidence,
not verification of current availability.

| Files | URL | Evidence to date |
|---|---|---|
| Study 129, Study 124 | https://www.ssa.gov/oact/NOTES/pdf_studies/study129.pdf, https://www.ssa.gov/OACT/NOTES/pdf_studies/study124.pdf | Bytes in S0.1's source folder at the hashes in §13 |
| Cristia, CBO Working Paper 2007-11 | https://www.cbo.gov/sites/default/files/110th-congress-2007-2008/workingpaper/2007-11_0.pdf | S manifest, capture 20160724165600. Verify PDF against §13.3 before extracting Tables 1–6 |
| US Life Tables 2010–2024 | Under https://www.cdc.gov/nchs/data/nvsr/: `nvsr63/nvsr63_07.pdf` (2010), `nvsr64/nvsr64_11.pdf` (2011), `nvsr65/nvsr65_08.pdf` (2012), `nvsr66/nvsr66_03.pdf` (2013), `nvsr66/nvsr66_04.pdf` (2014), `nvsr67/nvsr67_07-508.pdf` (2015), `nvsr68/nvsr68_04-508.pdf` (2016), `nvsr68/nvsr68_07-508.pdf` (2017), `nvsr69/nvsr69-12-508.pdf` (2018), `nvsr70/nvsr70-19.pdf` (2019), `nvsr71/nvsr71-01.pdf` (2020), `nvsr72/nvsr72-12.pdf` (2021), `nvsr74/nvsr74-02.pdf` (2022), `nvsr74/nvsr74-06.pdf` (2023), `nvsr75/nvsr75-05.pdf` (2024) | Paths from the NVSR listing; 2010, 2017, 2018, 2019, 2022, 2023 and 2024 downloaded and their table lists read |
| *Deaths: Final Data*, 2018–2022 | Under the same root: `nvsr69/nvsr69-13-508.pdf` and `nvsr69/nvsr69-13-tables-508.pdf` (2018); `nvsr70/nvsr70-08-508.pdf` and `nvsr70/nvsr70-08-tables-508.pdf` (2019); `nvsr72/nvsr72-10.pdf` and `nvsr72/nvsr72-10-tables.pdf` (2020); `nvsr73/nvsr73-08.pdf` (2021); `nvsr74/nvsr74-04.pdf` (2022) | All downloaded |
| *Deaths: Final Data*, 2010–2017 (E-S1) | `nvsr61/nvsr61_04.pdf`, `nvsr63/nvsr63_03.pdf`, `nvsr63/nvsr63_09.pdf`, `nvsr64/nvsr64_02.pdf`, `nvsr65/nvsr65_04.pdf`, `nvsr66/nvsr66_06.pdf`, `nvsr67/nvsr67_05.pdf`, `nvsr68/nvsr68_09-508.pdf`, and the internet-table files each report's list of internet tables names | Main reports include 2010–2014 Table VIII. Locate I–8 for those years, I–6 and I–12 for 2015 and I–6 and I–20 for 2016–2017. Earlier rounds did not locate the internet files (§3.2) |
| Public LMF, NHIS 2009–2018 | https://ftp.cdc.gov/pub/Health_Statistics/NCHS/datalinkage/linked_mortality/NHIS_2009_MORT_2019_PUBLIC.dat through `NHIS_2018_MORT_2019_PUBLIC.dat`, and `R_ReadInProgramAllSurveys.R` in the same folder | Names, sizes and dates from the folder listing; no file downloaded |
| NCHS, *Linkage of National Center for Health Statistics Survey Data to the National Death Index—2019 Linked Mortality File (LMF): Methodology and Analytic Considerations*, Appendix III | https://www.cdc.gov/nchs/data/datalinkage/2019NDI-Linkage-Methods-and-Analytic-Considerations-508.pdf | Dictionary p. 1 supplies this URL. Required pin open. Verify release, bytes and each year's character `PUBLICID` construction and merge instructions before use (§4.5) |
| NHIS 2009–2018 data files | https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Datasets/NHIS/ followed by the year | Not listed in this job; the fit job lists each year's folder and records the sample-adult and person file names, sizes and hashes |
| NHIS 2009–2018 documentation | https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Dataset_Documentation/NHIS/ followed by the year, files `samadult_layout.pdf`, `personsx_layout.pdf`, `srvydesc.pdf` | 2009, 2016 and 2018 downloaded |
| ACS 1-year PUMS person files, 2010–2024 | The Census Bureau's PUMS directory, https://www2.census.gov/programs-surveys/acs/data/pums/ followed by `<year>/1-Year/`; for 2020, the file with experimental weights under https://www2.census.gov/programs-surveys/acs/experimental/2020/data/pums/1-Year/, which the Census Bureau's 2020 experimental-PUMS page links | **Not checked**: no round fetched or listed a data directory. The fit job confirms each URL and records sizes and hashes before use |
| ACS PUMS documentation, 2010–2024 | Data dictionaries under https://www2.census.gov/programs-surveys/acs/tech_docs/pums/data_dict/ (`PUMSDataDict10.pdf` to `PUMSDataDict12.pdf`, `PUMSDataDict13.txt` to `PUMSDataDict16.txt`, then `PUMS_Data_Dictionary_<year>.txt`); subject definitions under https://www2.census.gov/programs-surveys/acs/tech_docs/subject_definitions/ (`<year>_ACSSubjectDefinitions.pdf`); top-coded values under https://www2.census.gov/programs-surveys/acs/tech_docs/pums/top_coded_values/. The 2020 1-year dictionary sits only under https://www2.census.gov/programs-surveys/acs/experimental/2020/documentation/pums/ (`PUMS_Data_Dictionary_2020.txt`) | Fix round 1 fetched every dictionary but 2020's, every subject-definitions file 2010–2024 and the 2024 top-coded values (§13.6). 2020's dictionary lay outside that round's cleared path; fix round 2 reads the lane's fetched copy and closes its code-list item (§8.2, §13.7) |
| ACS 2020 experimental documentation: `PUMS_Data_Dictionary_2020.txt` | https://www2.census.gov/programs-surveys/acs/experimental/2020/documentation/pums/PUMS_Data_Dictionary_2020.txt | Lane-fetched copy; fix round 2 checked SHA-256 `eab88ac77bc2df8273409a85b841c9ea18879982f575eb15cedf6ee3c965e6e3`; §13.7 |
| ACS 2020 experimental documentation: `ACS2020_PUMS_Variable_Changes_and_Explanations.pdf` | https://www2.census.gov/programs-surveys/acs/experimental/2020/documentation/pums/ACS2020_PUMS_Variable_Changes_and_Explanations.pdf | Lane-fetched copy; fix round 2 checked SHA-256 `698c4cb6dc09bb0191c12352b710939585e86d8993683cbcac49e1118f3acd24`; §13.7 |
| ACS 2020 experimental documentation: `ACS2020_PUMS_Variable_Changes_and_Explanations.pdf.txt` | https://www2.census.gov/programs-surveys/acs/experimental/2020/documentation/pums/ACS2020_PUMS_Variable_Changes_and_Explanations.pdf | Lane-fetched copy; fix round 2 checked SHA-256 `a4d94973c3d4416b6e1dd9a871541b953377a99f3ef006b689a94213de24b9a4`; §13.7 |
| TR 2026 death probabilities | Already in the repository behind `data/tr2026.death_probability` (S0.1 §1.1) | — |

### 11.7 Invariants for property-based tests (Hypothesis, invented data)

- Printing intervals contain the printed point, widen as the half-width
  grows, and swapping the two values negates the interval.
- For finite `0 ≤ m < 2` and `μ ≥ 0` require mathematical monotonicity
  of `q_m = m / (1 + m/2)` and `q_μ = −expm1(−μ)`. Use exact rational
  arithmetic for the first oracle and a high-precision exponential
  for the second. Compare each binary64 output to the once-rounded
  oracle within two units in the last place of that oracle. Require
  `[0,1]` and allow rounding to one. Test the adjacent inputs
  `0.7500000000000029` and `0.750000000000003` without requiring
  binary64 order. Reject nonfinite hazards wherever §9.2 requires
  finite ones. Only for inputs in `[0,1]`
  require absolute round-trip error at most `1 × 10⁻¹²` using
  `q_m / (1 − q_m/2)` and `−log1p(−q_μ)`. Test saturation separately
  (including invented `μ = 36`). Near one, rounding can erase the
  information needed by the inverse.
- Every completed table holds each category, sex and age 0–120 exactly
  once, with zero reference coefficients, and §5's rules reproduce the held
  values exactly.
- **Calibration round trip.** Use invented coefficients and populations
  with an independently known unique, well-conditioned solution and full
  support. Require recovery within `1 × 10⁻⁹` only on those fixtures.
  Local rank and two-start agreement cannot guarantee global recovery.
  Assert JR-C equals JR-A only there with one varying dimension,
  independence, uncapped probability ratios, matching age compositions,
  constant effects within bands and no pooled inversion. Test the
  `L`, `L + δ_s` start directly. For distinct invented probabilities
  `.1` and `.2`, check that the probability ratio differs from the
  hazard ratio even without confounding. The null-direction fixture
  with perfectly coincident education/race membership and
  coefficient shifts `(b, −b)` must fail the design/Jacobian rank check,
  even when both starts coincide and all categories have support.
  Permuting rows, or scaling every weight by one
  constant, changes no coefficient.
- Each calibrated table passes `RelativeRiskSpec` and SM1's cell
  conservation on the invented population.
- On valid totals, `Q̃` puts one fifth of ranking weight in each
  quintile within sex and single age, including ties. Permutations
  preserve memberships. Test ordered-logit recovery to `1 × 10⁻⁶`
  from §6.2’s start only on supported full-rank, well-conditioned
  fixtures with independently unique parameters. Generate cell
  weights from known probabilities with marginal fifths by age,
  crossing education and race with positive mass. Require rank
  rejection for coincident education and race indicators even
  with exact fifths.
- **Signed replicate weights.** With distinct ordered incomes and
  weights `(3, −1, 3)`, reject the negative block under (viii)
  despite a positive total. Also reject a cancelling tie `(1, −1)`.
  With `(3, −1)` tied in the same education and race cell, split its net
  weight of two and retain both signed contributions. Give an isolated
  zero block no contribution and require the same ranks as if that block
  were absent. With positive weights and tied incomes spanning a boundary,
  require the record-level and cell-total log likelihoods to agree
  at the same parameters. Reject a negative likelihood cell even
  when its income block passes. One unresolved replicate among 80
  must withhold the affected variance without replacement.
- With equal within-age category shares, age masses 1 and 9 and
  probabilities `.1` and `.3`, require a crude average of `.28`.
  Vary recipient masses independently of whole-population masses.
- **ACS equivalence.** Accept canonical 2020 entries unchanged and
  with spacing changes. Ignore unrelated fields. Mutate each mapped
  field separately and require (iii). A missing separate income
  definition alone triggers slope borrowing with a passing donor.
- With any positive published category shares and identical positive
  full and replicate PUMS shares, every education denominator stays at
  its published point and its ACS variance equals zero, even when the
  published and PUMS shares differ.
- **Rescaling (r3 M2).** At age 70 use equal total recipient and
  nonrecipient weights, equal recipient fifths with invented probabilities
  `(.9,.025,.025,.025,.025)`, and nonrecipient mean `.6`. The cell
  conserves `.4`, yet rescaling the first fifth by `.4/.2` gives `1.8`.
  Require rejection before scoring. Test zero denominators, a zero
  terminal probability, nonfinite hazards, an empty young group and
  certain death with zero subsequent survivorship too.
- On uncapped fixtures with identical source and fitted populations,
  require earnings e65 equality only when equal fifths and matching
  age-specific source multipliers give the fitted probabilities at
  every age through the tail. For direct race probability sources with
  matching total and baseline and matching single-age probabilities at
  65–99, test the following tail identity. Include the other group only
  if the fixture independently establishes that converting the aggregate
  hazard ratio reproduces its mean probability at every such age.
  `e65_F,g − e65_T,g = l(100) / l(65) × (e100_F,g − e100_T,g)`, with
  `e100_F,g = life_expectancy(q_F,g[0..120], 100)`, because NCHS's
  equation 17 and `life_table.py`'s `Lx = lx − 0.5 dx` give the same
  person-years at 65–99 (`life_table.py:142–144`, NVSR 75(5) p. 61).
  Equal tail expectations suffice for equality, as does zero survival
  to 100. Apply §9.6's positive-survivorship rule.
- **Noncommuting aggregation (r3 M3).** In five independent equally
  likely earnings strata, use invented NH white probabilities
  `(.1,.1,.2,.3,.3)` and double each for the other group. With no cap
  and baseline equal to the source total, apply the ratio of mean row
  hazards to the white mean probability under §9.2. Assert a discrepancy
  from the mean doubled probability before 100. Test this approximation
  separately from the tail identity.
- **NCHS-closing identity (M7):** with every invented NCHS ratio equal
  to one (including unit other-group HRs, `ρ_g(a) = 1` at 65–99 and `e100_g = e100_total`), §9.2's race
  target equals `life_expectancy(q_base(s, ·, t)[0..120], 65)` within
  `1 × 10⁻¹²`.
- **NHIS implied value under proportional hazards (M-H1):** when every
  category's hazard at each age of a band equals a fixed multiple of the
  reference category's, the age-standardized implied value of §4 equals
  the log of that multiple for any positive weights `W` and any age mixes
  of the two categories. A companion example with invented values shows
  the crude ratio failing the same check when the age mixes differ.
- **Coverage (r3 M5).** Reproduce the symmetric rare-tail fixture from
  review r3 with zero point residual and zero ACS variance. Use 1,998 copies of
  each of `±.014` and two of each of `±.11` in 4,000 draws. Both endpoint errors can pass while
  actual tails exceed their allocation. Require an inconclusive verdict,
  retry at equality and preserve point failures.
- **Endpoint checks (r2 M1):** use separate Cornish–Fisher endpoints for
  invented skewness −1.2, −1.5 and +1.2; reject all three under §9.3's
  validity guard, never accept a negative half-width, and test valid
  small positive/negative skewness, ordering, each endpoint's jackknife
  error and doubling/exhaustion outcome.
- **Retry isolation.** With zero point and ACS variance, use 1,000
  draws of each sign of `.01` for an e65 member. Another series needs
  4,000. In the next balanced block change one negative to `.11`.
  Verify the first prefix qualifies and the combined upper error
  exceeds the cutoff. Keep the first result and its isolated runs at
  2,000 even if index 2,001 instead fails. For a series requiring
  that index enforce (viii) without replacement.
- Start with an estimable two-category NHIS contrast. Adding a third
  category with exposure but no deaths must leave the contrast intact.
  Separately add a new age with exposure but no deaths in either
  category. Require the same contrast, omission of that age before
  recession checks and retention of all design units in both cases.
- **Age-mix counterexample (r2 M2):** equal category hazards at two true
  ages with unequal category age mixes must give zero category log ratio
  from the single-age Poisson fit and from §4's implied value, within
  numerical error. When the public age pools those ages, option (b) in
  §4.5 leaves the affected required members unidentified/inconclusive;
  no coarse-stratum estimate can pass them.
- **Other-group target (r2 M3/M10):** carry an invented extraction with
  printed `qx`, open `lx` and `Tx`, rounding widths and provenance
  through constant-force conversion with a non-unit HR, source-total
  division, baseline rescaling, cap, M-R7 and the whole e65 target.
  Compare the direct sum with a separately seeded backward recursion;
  never multiply source `qx` directly by HR. Reject incompatible radix
  or open-interval provenance and missing `lx`/`Tx`.
- **Joint dependencies (r2 M4).** Use two earnings levels and two
  race groups, all recipients, free rows and no caps. At one age use
  equal cell weights, baseline `(.1 + .19)/2`, race hazard ratio two
  and earnings probability ratios one then two. Require a change in
  race marginal probabilities. With a unit race ratio and independence
  do not require a change. For two equally populous ages use baselines
  `.1` and `.2` and cell shares `(.4,.1,.1,.4)` then `(.1,.4,.4,.1)`
  in earnings-major, race-minor order. Fix the earnings band probability
  ratio at two and change the common-standard race hazard ratio from
  one to `1.5`. Require the higher earnings group’s single-age
  probabilities to move. Both non-null examples affect inputs to
  e65 residuals. Absent an invariance proof each derived member needs
  both components under §9.3. Same-target successful-refit contrasts
  still cancel for NHIS and OACT alike.
- **Same-quarter deaths (r2 M5):** every invented valid interview/death
  quarter, including equal quarters, has positive event exposure and a
  finite Poisson log offset under M-H2 and H-TIME. Invalid chronology
  stops rather than drops records or repairs dates.
- **Nesting/singletons (r2 M9):** repeated household/family numbers in
  different survey years never collide; a true within-year family
  spanning PSUs fails nesting. A full-sample singleton must stop variance
  estimation and cannot yield a passing zero variance.
  Give two PSUs positive exposure with all events in one. Draw only
  the other. Require unresolved status for empty support after
  omitting event-free ages, no redraw and retention of point failures.
  Also keep both categories at one age with events only in the
  reference. Require the recession check to reject that full-rank fit.
  Check invalid count conversions, common subgroup and total draws,
  same-year replicate reuse and stream-prefix identity on doubling.
- The digitizer recovers known values from synthetic vector figures
  within the plotting tolerance and rejects a figure with inconsistent
  ticks.
- Test NHIS recovery on identifiable synthetic person-time with
  positive support, full rank and exact proportional event rates.
  The bootstrap never moves a PSU across strata.
- Expand the same invented people and events into many rows and
  verify neither floor changes. Require suppression across separate
  releases and across a two-person diagnostic and a three-person
  abort count that together reveal a singleton. Embed a sentinel in an invented
  parser exception, its chain and locals. No output may reveal it.
- With support and nonzero means, `WideningCoefficientPath` equals P-PRIMARY through 2024, its multiplier
  lies in `[1, 1.5]` and stops changing after 2054, and race coefficients
  never move.

### 11.8 Differential tests

- The two table transcriptions (A4), and Tables 1–6 against Tables 7–12
  (A2).
- Newton's solution against a generic root finder on the same equations,
  on invented inputs.
- The fit's normalization against SM1's `normalize_probabilities` called
  directly on the expanded rows.
- `period_life_table` against `life_expectancy` for every fitted table,
  with `f0 = 0.5` under §9.6’s positive-survival and error rules.
  Keep binary64 agreement fixtures away from underflow and overflow.
  Separately test radix one with twenty survival factors `2⁻⁵³`,
  then `2⁻¹⁴` and terminal `q = 1`. Require the rescaled comparison
  to retain the terminal half-year.
- §9.2's direct sum for a race and Hispanic-origin target,
  `(Σ_{a=65..99} L(a) + l(100) × e100_T,g) / l(65)`, against
  `life_expectancy` on ages 0–100 with the probability at 100 set to
  `1 / (e100_T,g + 1/2)`. The constant-terminal-`q` closing gives
  `e_w = (1 − q_w / 2) / q_w = 1 / q_w − 1/2` at the last age
  (`life_table.py:25`, 170), so the recursion starts from `e100_T,g`; the
  test draws `e100_T,g ≥ 1/2`, which keeps that probability in `(0, 1]`.
- Compare §4.5 with a crude person-year rate ratio only on a single
  age or matching weighted age mixes with proportional hazards.
  For exposures `(90,10)`, `(10,90)` and deaths `(9,2)`, `(1,18)`
  by group across two ages, require a unit adjusted ratio despite a
  different crude ratio.
- The replicate-variance code against a hand formula on synthetic
  replicates.

## 12. Rules for two boundary cases

Choices inside SM2 are this record's, and it states them. Two cases
reach past those choices, and the lane's coordinator ruled on both for
this record.

1. **A failed figure digitization stops SM2; the table-only path doesn't
   stand in for Q6's primary.** If the digitization fails its validation,
   SM2 stops and reports. Send the question and failure evidence to Max
   because using the 2020 tables as the last observed level amends Q6.
   Publish P-TABLE only as a labeled sensitivity where §7.3 permits it.
   Other stops stand independently.
2. **SM2's primary never takes its reference covariates from the
   population of the held-out gate that tests it.** This applies the
   existing held-out separation and sets no new principle. SM2 stays on
   public data, so SM3 tests a model fitted without its own population; a
   reference population built from SM3's population (JR-F) could run only
   inside SM3's authorized step, as a registered sensitivity. PSID use
   follows the project's data-access record. If a later
   calibrate-then-test pair wants a different answer, that call spans
   gates and goes to Max then. Only JR-F depends on this rule; nothing in
   the primary path does.

This record amends none of Q4, Q5, Q6 or Q11.

## 13. Files read

### 13.1 Restricted lists

The job's stream records the parts below. It requested a maximum of 60
lines but read one 61-line part: entry c, lines 61–121. This corrects the
earlier blanket claim of at most 60. Its report says each part showed in
full and it opened no harness-saved copy; the command-only trace cannot
independently establish display completeness (§13.7).

| File | SHA-256 | Parts |
|---|---|---|
| `EV/RESTRICTED-FILES.md` | `b09a2a56533b6880dd832135a60d315e171fa6850079940d8c1aee795f1a6351` | 13 (lines 1–742) |
| `EV/coordinator/restricted-files-pending-20261024.md` | `4b4936f05955541d4ad8b09ecf35ff01d73df104b01ae06c3446122e815ab931` | 2 (1–105) |
| `EV/coordinator/restricted-files-pending-20261025.md` | `9f78e02177b3591c58f7177179fdcb018d4daedf64b909e6dd6824e03e5972ac` | 1 (1–23) |
| `EV/coordinator/restricted-files-pending-20261025b.md` | `0fb8ba87bd8098062b3a133a2e501c0394ac34716e8ee93f1fb749baabf35a69` | 1 (1–38) |
| `EV/coordinator/restricted-files-pending-20261025c.md` | `8268e05c8f2e885aa114eb08391db13dc13ea78be503a582b015fda88738774b` | 2 (1–60; 61–121, the latter 61 lines) |
| `EV/coordinator/restricted-files-pending-20261029.md` | `c405c38194a3a3535b275d84e458964b9f71ce50fd058339ac57c8c54e025609` | 1 (1–26) |

`EV` is `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909`.
No other pending file existed, and all six hashes matched the brief.

### 13.2 Repository files, at `18082859`

| File | SHA-256 | What the job read |
|---|---|---|
| `docs/design/mortality_groups_financing.md` | `5ee8d4f5df12c1777503984def7717fbfe8285cb0cf038a15eb9e3fe40051cfe` | Lines 1–152, 304–411 and 467–1022, and its headings |
| `docs/design/s0_1_source_audit.md` | `486d63c91f95e49b97a1012fb41fe5a6937c94194400bf0e5778bd3835f668fc` | Lines 1–200, 324–707, and its headings |
| `docs/design/s0_1_power_results.json` | `58569c9667c1c1af0e5d5a2fcc0d0e4cd1ed8002fb44d5fe01370f60f1ac74f3` | Top-level keys only |
| `docs/design/mortality_ses_sm1.md` | `0000b20134b17df1b522795e742a5557ff8c909b89bfdc955e5ec544315c4990` | Lines 1–100, 273–332 |
| `scripts/s0_1_power.py` | `c891a1f8391edb593f0d86f6ac9c333e053854347179da5dbafc301b0000679e` | Two lines found by a search for SM2 terms |
| `src/populace_dynamics/mortality_ses/__init__.py` | `5dfb1958b60144f71a7bb54d8a11848bd37670fb2d82fca873650dcf6bc53dd1` | In full |
| `src/populace_dynamics/mortality_ses/model.py` | `32dfd76dcd8ef6fe237123c043657289178ca150f4ceede76a92afc3ed9e4cdd` | In full |
| `src/populace_dynamics/mortality_ses/normalizer.py` | `44e5331a83b63d9a7e5c180af04a3fc4c173da08b90ae8c7d8a88958fe869015` | Lines 1–140 and `normalize_probabilities`'s docstring |
| `src/populace_dynamics/mortality_ses/specification.py` | `6a698b2a134d106becc2b34b2c5ea9b050b804d202c870333265ddb15503f84f` | In full |
| `src/populace_dynamics/mortality_ses/step.py` | `08be41603343908df4d6a8d6122aedc4fcdc02fc29865f5c9da9786df24b900d` | In full |
| `tests/mortality_ses/test_model_step.py` | `259ff37cf36b3fdfebd181fbf448beddd19461f0e5c54825870e4643f2b641b2` | Line count and hash only |
| `tests/mortality_ses/test_normalizer.py` | `84a4a48710856c5a600c9b50da73be104af8d52f0abb84de14f70e53f2074f25` | Line count and hash only |
| `tests/mortality_ses/test_properties.py` | `99e881749a3e65ace684038ebdc23d6f8d8fbfb19e76e5b64f467d88d96ad8ee` | Line count and hash only |
| `tests/mortality_ses/test_specification.py` | `2e736ee32e3dc79ba171b2e41b9d185ef5fac943717853ab04e66b6e1357738a` | Line count and hash only |
| `src/populace_dynamics/data/life_table.py` | `ab9f23bd155734b219c36f2cade0d1eb926e364ef39b0b91179b9e5ccd5dff92` | In full |
| `src/populace_dynamics/baselines/base.py` | `52e80c94c0206adcba0b0ff6e78ff1af5d9e12f49d33c76d14051caf29de6fd6` | Lines 1–60, 140–315 |
| `src/populace_dynamics/engine/di_entitlement_rates.py` | `6000ba7b7039e2359920d62fd7f4c4948d729917a39ef7ad8c28d9f3da3c9ba3` | Lines 1–80, 105–120, 180–215, and a search for its mortality fields |
| `src/populace_dynamics/estimates/group_breakdown.py` | `8b1821c264be68a00e8f867fb09790ecf52dd6658a129343f4f93171ec939f72` | Lines 1103–1130 and 1227–1274, by one `sed` command. Departure: the hash command also read the whole file's bytes; the job displayed and searched nothing else in it. The hash equals the one S0.1 records at `2195258c` |

Also departing from the brief's list: the same hash command read the
repository's `CLAUDE.md`
(`594161147040726b7b36d75814e0336b5fcf601db4b5a23e1a95972005aa78e3`),
whose text the harness had
already placed in this job's context; and the job read
`.git/info/exclude` to confirm that git ignores `.sm2-scratch/`.

### 13.3 S0.1's source folder

`S` is `EV/mortality-groups-financing-20261021/s0_1-sources`.
The following inventory distinguishes source reads from hashes in the
manifest. A listed digest alone does not mean the job inspected that file.

| File | SHA-256 | How read |
|---|---|---|
| `MANIFEST.md` | `37b1dbf9c8fe520787dbc69a4accf917b33372b832ab518e94b3dc07515e6892` | In full |
| `files.sha256` | `a5e5b6171009c62afe4549bcab8c6900cd52af865b041cd160fae1a060d20ed0` | Lines for the files below |
| `oact_study129.pdf` | `937ec3b6c3109426ba8d87e0956e320bdc29ab6ffa07625ae1b379635d04e414` | Page 27's top lines; image list and content-stream operator counts for pp. 33–38 |
| `oact_study129.txt` | `c94bebb0f918396f04c990c7f1d495d982f9d7a8503e0db637bd30ee3ac21f90` | Text pp. 1–14 with decimals masked; table and figure layouts masked |
| `oact_study124.pdf` | `ef66df96b8a21fe59bf4fef79aa48c950d3fff866e6725f4dd5c5f339f10ac38` | Not opened (its text file was) |
| `oact_study124.txt` | `c8716f9346c6ddacd2f1ee5e35f0657cc5ca28ffe6f51446cb434ce5707aa385` | Text pp. 2–10 masked; table layouts masked |
| `oact_tbosley_20250114.pdf` | `33a192b5725ef338060044533b7f9c3389dde762ddefdcaa26677bc25d468d46` | First lines of slides 1–4 and 20–23 |
| `nchs_nvsr74-02.pdf` | `3312964360b9a33663be89248f7e75c39e99f895dd04ca86659115fe1a318421` | Not opened |
| `nchs_nvsr74-02.txt` | `ccab51d670a1290a69dc07caa8e2dd7138fad6eefca2074bc23089d5063b2707` | Table titles and pages; decimal counts of one table |
| `nchs_nvsr75-05.pdf` | `43e24a1f249f017fcc505a601eb5738f0797506e35b67c4722c91791777d8842` | Not opened |
| `nchs_nvsr75-05.txt` | `59a05b2078ca221dd3e04c6490396b9a8b91e24af1f4d8de4868730975797615` | pp. 1–4 masked; table titles; technical notes pp. 53–55 masked |
| `nchs_nvsr74-04_deaths_final_2022.pdf` | `bb7b356841b202cba6a845315679b42424945a78240414dbe67bd100d428b26b` | Not opened |
| `nchs_nvsr74-04.txt` | `ec24a46d03bb361e5038659a56c5340ba5d330151d3cc02f2a49b1674bcff1db` | Table 14 (p. 86) and Table VIII (p. 133) masked; technical notes pp. 127, 132–133 masked |
| `nchs_lmf_public-use-linked-mortality-file-description.pdf` | `2e9cae2ffd17b276d200f9388860e682f995a7210bb004bdba54f63f412e446c` | Not opened |
| `nchs_lmf_public-use-linked-mortality-file-description.txt` | `f426c84347536f8635fddfef9a72950693cd22ae9fced81cddcc155b11775331` | In full |
| `nchs_lmf_public-use-linked-mortality-files-data-dictionary.pdf` | `5a62ebb5573030ce448756fc48f0618561d713aa4b48b9b1a2669ff20db7bbd6` | Not opened |
| `nchs_lmf_public-use-linked-mortality-files-data-dictionary.txt` | `5cdb8645bc99cc224654d11cf993ee23758ac51f0c857757df1483616c9098b5` | In full |
| `nchs_lmf_public.html` | `0d599231ec9d3450066a9d9537b9a83272746b87336c73e6ea45ca2e8aeb55c3` | Text lines on files and dates |
| `nhis2018_personsx_layout.pdf` | `186bb42ff139503b2a2263f227ca558dd82fab99a77c25395af66ae0fc366322` | p. 294 |
| `nhis2018_samadult_layout.pdf` | `9ab1b5345df69c11cff74ee1921abb2d02d3b7e698061c0d08589d00012da9a0` | pp. 6–11 |
| `nhis2018_srvydesc.pdf` | `62662706d190edd80f7225a4f228169566defe5bf6f3a2a6ae29d3f17c4c1246` | pp. 25–26, 70–72 |
| `cbo_wp2007-11_cristia.pdf` | `e8f376a6330b320bf778ac50a8831b21fbb7884a9f9b72bea761d720f779524c` | Not opened |
| `cbo_wp2007-11_cristia.txt` | `199af4eab22c9313bb7cc4e1b4981de7357b93b66b3e3d07a75675e8b7247c46` | Printed pp. 6–12, 14, 18–19 masked; Tables 1, 3, 5, 6 and Figure 2 layouts masked. This list left out Table 4, on which M-C4 relies; fix round 1 read its layout with every number masked and confirmed its race block (§13.6) |
| `cbo_41681.pdf` | `e22720ad1ca203c5a801e61094c17a01d050b0c57ce929fa7dcb1d09573fb467` | Not opened |
| `cbo_41681.txt` | `f6d2891687ecb41ac06201e2c0fbd856fe126d0c4ce9376c257875a2cdc973af` | pp. 1–3, lines matching definitions and sources, masked |

"Masked" means a filter replaced decimals and comma-grouped counts before
display. Some integers still showed: page and year labels, a few
three-digit counts in Table 14's "not stated" row, and one three-digit
AIME breakpoint in Study 124's Table 2. None of them appears in this
record. The first job's report names two more leaks that this paragraph
left out: the percentage shares in Study 124's Table 3 and the
percentages in Study 129's text, and the TR 2026 example values in
`life_table.py`'s docstring. None of those appears in this record
either.

The table's 25 names are exactly the files in `S` that the first job's
brief let it open: two inventories, 15 files it read in part or in full
and eight it left unopened. The brief is
`builds/sm2-freeze-brief-20261101.md` in the lane's evidence folder,
SHA-256 `9f183311c08d529d7962eab609eac7896ba0f9a8b4b02dbe465adac387716775`.
The job's report says it opened 17 and only hashed eight, plus the two
inventories. Nothing explains the other two, so count all 25 as read in
full. The report says it opened them by exact name, and it names no
other file in `S`.

### 13.4 Documents this job fetched

Thirty-three files from `www.cdc.gov/nchs/` and
`ftp.cdc.gov/pub/Health_Statistics/NCHS/`, with URLs, retrieval date
(1 November 2026), sizes and SHA-256 in `.sm2-scratch/sources/MANIFEST.md`,
which the lane moves out of the clone after the job:

- the NVSR index page, its script and its listing CSV, and the NCHS
  life-table index page;
- *Deaths: Final Data* for 2010–2021, and the internet tables for
  2018–2020;
- *United States Life Tables* for 2010, 2017, 2018, 2019 and 2023;
- the public linked-mortality FTP folder listing;
- the NHIS 2009 and 2016 documentation folder listings, sample-adult and
  person layouts and survey descriptions.

None is microdata. The job opened no ssa.gov, census.gov or other host.

### 13.5 Files not opened

Three times a slow command ran past its time limit and the harness moved
it to the background, saving its output under
`/private/tmp/claude-501/-Users-maxghenis-PolicyEngine--mgf-sm2/…/tasks/`
(a page-mapping loop over Study 129, a fetch-and-convert loop over the
NHIS layouts, and a search with a Python check); a fourth time a commit
and push did. The job stopped the first three and opened none of the four
saved files.

### 13.6 Fix round 1 (3 November 2026)

A second job revised this record to answer independent review r1
(`EV/mortality-groups-financing-20261021/builds/sm2-review-r1.md`). It
counts as exposed, like the first, and nothing from it feeds a blind role.

**Restricted lists.** It read the six lists of §13.1 and a seventh,
`EV/coordinator/restricted-files-pending-20261101.md`
(`84ab3e1f4c5824a3fd97f8a742a293737deabc680d674724e7e6f2cf4dfc00f5`, 16
lines). The round reported parts of at most 30 lines, every part shown
in full, and no harness-saved copy opened. Its path-only `reads.md`
confirms the seven paths, but records no part boundaries or sizes; fix
round 2 cannot independently verify that size/display claim from it.
All seven hashes matched its brief, and no
newer pending file existed.

**Documents fetched.** Thirty-five files on 3 November 2026, from
`www.census.gov/` and `www2.census.gov/programs-surveys/acs/tech_docs/`
only; none is microdata. `DD` is
`https://www2.census.gov/programs-surveys/acs/tech_docs/pums/data_dict/`
and `SD` is
`https://www2.census.gov/programs-surveys/acs/tech_docs/subject_definitions/`.

| What | URL | Bytes | SHA-256 |
|---|---|---:|---|
| Data-dictionary directory listing | `DD` | 35542 | `6353cd1d26a14086aa6ed2f3edc5fcc1b09e60546de0e19910d00409b5944579` |
| 2010 data dictionary | `DD` `PUMSDataDict10.pdf` | 369558 | `4b4cc0b1adca2abff28e67cf796b6074e45cdf9c8609b88c5e4a45d84fb8fb48` |
| 2011 data dictionary | `DD` `PUMSDataDict11.pdf` | 360302 | `a0127a8b40d472a11def2efc6dc3a88b8425b707a6eb63f860002c641c054963` |
| 2012 data dictionary | `DD` `PUMSDataDict12.pdf` | 369966 | `89570a1831bc5c9ee5a72cd89ebdda978ef1f799f1d1353e418f3e1eeb409b1b` |
| 2013 data dictionary | `DD` `PUMSDataDict13.txt` | 264904 | `14f0061974fc6a1db746679766abe1c4d81afd8e4ef4b5b83579e64d136f98c2` |
| 2014 data dictionary | `DD` `PUMSDataDict14.txt` | 190795 | `9dd3f70392159c4fa15b55b437ea77796f877b3ec8973561c9762b697abb1f7c` |
| 2015 data dictionary | `DD` `PUMSDataDict15.txt` | 207251 | `0b6b75d176dcb8572972d11d303ff1f02a11d1b58ca40702508ab3b834dade53` |
| 2016 data dictionary | `DD` `PUMSDataDict16.txt` | 211482 | `b21a4dd6500b03fe61de92f5433a3b25b635b07492a9806b51db2d8a49e2b89b` |
| 2017 data dictionary | `DD` `PUMS_Data_Dictionary_2017.txt` | 294848 | `ea5bcde2a07b0c76ac145fac108e9013480b686a9d70afc4e3f4a6512ccbfd69` |
| 2018 data dictionary | `DD` `PUMS_Data_Dictionary_2018.txt` | 298670 | `843a18e15b6cb7c7326261d478947a1415c4674c62419a8d01946a5a5df4d5fd` |
| 2019 data dictionary | `DD` `PUMS_Data_Dictionary_2019.txt` | 300134 | `2ecbd86e979aa4e94945012e7537e53c37a4deff7f0435adb000b98b5a50ce77` |
| 2021 data dictionary | `DD` `PUMS_Data_Dictionary_2021.txt` | 301277 | `53fb9da5c36b68670c54ab12baa13c4767f6b3e43db326585635c5a333090b60` |
| 2022 data dictionary | `DD` `PUMS_Data_Dictionary_2022.txt` | 301115 | `4a920e7c2a83dc5bede6620e5edf9bed825a8950072271bbbadd800c400ba9e6` |
| 2023 data dictionary | `DD` `PUMS_Data_Dictionary_2023.txt` | 303015 | `0e58d8edd725d44035c32ee2697acb3963eb39c36caf4096e0ce494c64bb6dc6` |
| 2024 data dictionary | `DD` `PUMS_Data_Dictionary_2024.txt` | 306867 | `9a98282277aa7f2dafb12b0bdf38b258689d3a1a9c2abbd9b5e2c1ddde6f7b32` |
| Subject-definitions directory listing | `SD` | 20306 | `a2e01395460524851da9ce5eee71732f61667e56cbf914cc65d6ecbd17117a82` |
| 2010 subject definitions | `SD` `2010_ACSSubjectDefinitions.pdf` | 688859 | `dd016f630ab0435e2e3edfe21ec5aed5ca5a24391e1efb7a5f022d0332336012` |
| 2011 subject definitions | `SD` `2011_ACSSubjectDefinitions.pdf` | 700744 | `7eedd173f80fccf700edf83628b4c0d6ae14b1bcc8b7a41f2c5d59a28366cd5e` |
| 2012 subject definitions | `SD` `2012_ACSSubjectDefinitions.pdf` | 804765 | `61c7199b24f9ac03b46bfaef968ea152e9d4ab427d43772f05cfc48b842da62f` |
| 2013 subject definitions | `SD` `2013_ACSSubjectDefinitions.pdf` | 813312 | `bcc860028009411b4b45961a7abc50ecc4eaf2cea3e7676da8bbc8fcc3a98d9f` |
| 2014 subject definitions | `SD` `2014_ACSSubjectDefinitions.pdf` | 1216961 | `bff06e9d1477147c5171aacb452954a554f21d465bbe4e96322dd03c7ca7a048` |
| 2015 subject definitions | `SD` `2015_ACSSubjectDefinitions.pdf` | 851793 | `881329f214c54e4249165c271107d599b906a96561e9415739ad08f487ffef7d` |
| 2016 subject definitions | `SD` `2016_ACSSubjectDefinitions.pdf` | 1422620 | `028829c7dc01d5575bd9ecb4bf373f559ad1590be7599ce2de448d66a583203f` |
| 2017 subject definitions | `SD` `2017_ACSSubjectDefinitions.pdf` | 932466 | `8676e64c48a8519da8648764ad7b326603f12fa1c8a9e0fba9b6965a03e85112` |
| 2018 subject definitions | `SD` `2018_ACSSubjectDefinitions.pdf` | 1653091 | `842c8188751a22208a71360c8474c770236c313e58196356cb998bb0724f260c` |
| 2019 subject definitions | `SD` `2019_ACSSubjectDefinitions.pdf` | 1076378 | `ce42270355d9dce11fe8608454402fb80b9b0ce4a4e83ebd55a71f8a117574ed` |
| 2020 subject definitions | `SD` `2020_ACSSubjectDefinitions.pdf` | 1091755 | `70082ff6739486fa9e7524c34507f59a292d05afcb5fc9f3402a7985ecde5bc5` |
| 2021 subject definitions | `SD` `2021_ACSSubjectDefinitions.pdf` | 1088859 | `a1db9fb258ff6ff25c5ac4d9a4817eca35f31bb49e238aaad616e6d6f568398e` |
| 2022 subject definitions | `SD` `2022_ACSSubjectDefinitions.pdf` | 1136140 | `3ba434d7c72ae71c6c8fe4903493cc063a92eca488b89e2e1e490124378caeed` |
| 2023 subject definitions | `SD` `2023_ACSSubjectDefinitions.pdf` | 1102515 | `6edcfa27b10eaea093867256523cdc6f256a6c7991f4b02823d9034de2e31033` |
| 2024 subject definitions | `SD` `2024_ACSSubjectDefinitions.pdf` | 1170567 | `6e0c5b1a5d3ebf7e300e583ac6424cbd5f09de50d69e7ef03aa6d070d9c4a7a8` |
| 2016–2020 PUMS documentation page | https://www.census.gov/programs-surveys/acs/microdata/documentation.2020.html | 368498 | `0893dd7309bb7f88026e3ae23ca8011f127178a8c281c85b6a99a0a6f0bf59c8` |
| 2020 experimental-PUMS page | https://www.census.gov/programs-surveys/acs/data/experimental-data/2020-1-year-pums.html | 351006 | `3fc562a7536230843d11fc04dd01b491b73772b0fdb99726f0feb1955212e7b1` |
| 2024 PUMS documentation page | https://www.census.gov/programs-surveys/acs/microdata/documentation.2024.html | 380383 | `b84b42278085eeb4731df9442200a02f207f9f1dd14123b30ee202c54b5fea05` |
| 2024 top-coded values | https://www2.census.gov/programs-surveys/acs/tech_docs/pums/top_coded_values/2024PUMS_top_coded_values.pdf | 155706 | `d5ff127b7cfa33a8bbea84590472a0ae5806054762ac246471648f38b56196a7` |

From the dictionaries the round read the entries for `SSP`, `SCHL`,
`HISP`, `RAC1P`, `AGEP`, `ADJINC` and `SEX`; from the subject definitions,
the Social Security income definition; from the top-coded-values
document, its variable list and its explanation of top-coding; from the
pages, their links and the 2020 page's note on experimental weights. The
2020 1-year dictionary sits under
`www2.census.gov/programs-surveys/acs/experimental/`, outside the round's
cleared path, so it fetched nothing there.

**Other files opened outside the repository.** The review r1 file; from
the review's scratch folder, `m1_invented.py` and `schema_check.py`; the
first job's brief, report and OACT counts check; in S0.1's source folder,
`files.sha256` (the lines for the files below), `oact_study129.txt`
(lines on pp. 2–9, masked), `nchs_nvsr75-05.txt` (pp. 1–2, the table
notes and technical notes pp. 53–62, masked), `nchs_nvsr75-05.pdf`
(the text of pp. 57 and 59, masked),
`nchs_nvsr74-02.txt` (a search for classification ratios),
`nchs_nvsr74-04.txt` (p. 132, masked),
`nchs_lmf_public-use-linked-mortality-file-description.txt` (p. 1),
`nchs_lmf_public-use-linked-mortality-files-data-dictionary.txt` (a
search for a perturbation flag), `nhis2018_samadult_layout.pdf` (pp. 7–8
in the round's read log; this list first said pp. 6–8),
`nhis2018_personsx_layout.pdf` (p. 294, the `EDUC1` codes),
`nhis2018_srvydesc.pdf` (converted to text in the round's scratch folder;
search hits on pp. 8, 16, 70 and 82–94, and pp. 83, 92 and 93 read),
`cbo_41681.txt` (pp. 1–2, masked),
`cbo_wp2007-11_cristia.txt` (table titles, and Table 2's layout with
every digit masked) and
`cbo_wp2007-11_cristia.pdf` (Tables 1, 2 and 4, PDF pp. 36, 37 and 39,
every number masked); in the SM2 source folder, `files.sha256`,
`nchs_us_life_tables_2019_nvsr70-19.txt` and
`nchs_us_life_tables_2023_nvsr74-06.txt` (searches for classification
ratios). Each hash matched its folder's `files.sha256`.

**Repository files.** This record; `docs/design/s0_1_source_audit.md`
(lines 1–60 and 324–707); `docs/design/mortality_groups_financing.md`
(the lines this record cites, and a search for its mentions of the
closing rule, which found lines 143 and 1146); `src/populace_dynamics/data/life_table.py`
(in full); `src/populace_dynamics/mortality_ses/specification.py` (a
search for the columns it reads, lines 203–224); and `pyproject.toml`
(lines 118–130, the pytest settings, read before the test run below, a
file outside the brief's read list).

**What showed despite masking.** A few one- and two-digit counts from
Table I of NVSR 70(19) and 74(6); number words and one axis label in CBO
41681's prose on pp. 1–2; in the ACS dictionaries, the `ADJINC` factors
and the dollar bounds of the income items; and the TR 2026 example values
in `life_table.py`'s docstring, which the round read in full; and one
count in NVSR 75(5)'s prose on p. 2, which a search for the life-table
column headers displayed. None of them appears in this record.

**Code the round ran.** Edit scripts on this file, and one check in its
scratch folder that ran `life_table.py` on invented life tables to test
§9.2's formulas (the direct sum against the seeded recursion, the
identity with every ratio at one, and the tail term of §11.7). It ran
nothing on real data and computed no outcome. It also ran
`tests/mortality_ses` serially with `-p no:cacheprovider`: 116 passed.
Those tests import repository modules beyond SM1's, though not
`estimates/group_breakdown.py`, and the run displayed none of their
content.

### 13.7 Fix round 2 (7 November 2026)

Codex (GPT-6) revised only this repository file for review r2. The job
counts as exposed, opens no microdata, computes no real-data outcome,
fetches nothing, and feeds no blind role. It leaves the working tree
uncommitted because this lane's sandbox cannot write `.git`; the lane
handles the commit and PR update. Scratch and the proposed PR body stay
in `.sm2-fix2-scratch/`, outside the repository's tracked file set.

**Restricted lists.** The job first read all eleven lists with visible
`sed -n 'a,bp'` parts of at most 60 lines; it opened no saved output.
Every hash matched the brief; no newer pending file existed. It applied
all ten pending files, and none closed a permitted input.

| File | SHA-256 | This round's parts |
|---|---|---|
| `EV/RESTRICTED-FILES.md` | `b09a2a56533b6880dd832135a60d315e171fa6850079940d8c1aee795f1a6351` | 15 nonempty parts (40 or 60 lines requested), plus one empty EOF read |
| `EV/coordinator/restricted-files-pending-20261024.md` | `4b4936f05955541d4ad8b09ecf35ff01d73df104b01ae06c3446122e815ab931` | 2 parts (1–60, 61–120) |
| `EV/coordinator/restricted-files-pending-20261025.md` | `9f78e02177b3591c58f7177179fdcb018d4daedf64b909e6dd6824e03e5972ac` | 1 part (1–60) |
| `EV/coordinator/restricted-files-pending-20261025b.md` | `0fb8ba87bd8098062b3a133a2e501c0394ac34716e8ee93f1fb749baabf35a69` | 1 part (1–60) |
| `EV/coordinator/restricted-files-pending-20261025c.md` | `8268e05c8f2e885aa114eb08391db13dc13ea78be503a582b015fda88738774b` | 3 parts (1–60, 61–120, 121–180) |
| `EV/coordinator/restricted-files-pending-20261029.md` | `c405c38194a3a3535b275d84e458964b9f71ce50fd058339ac57c8c54e025609` | 1 part (1–60) |
| `EV/coordinator/restricted-files-pending-20261101.md` | `84ab3e1f4c5824a3fd97f8a742a293737deabc680d674724e7e6f2cf4dfc00f5` | 1 part (1–60) |
| `EV/coordinator/restricted-files-pending-20261106.md` | `cacdb34097d9c2ae8386dc025b40020611d45b018d1f4b20a71b313f62f2167f` | 1 part (1–60) |
| `EV/coordinator/restricted-files-pending-20261106b.md` | `6d333ed13c563d1d0ccd80c26fbc349e31fdafd5822e7172c7b1c5174b8e3d89` | 1 part (1–60) |
| `EV/coordinator/restricted-files-pending-20261106c.md` | `db19d9549386df451887e4fde06a29e83e16f23f4f1052176b5c88a5961ce8d8` | 1 part (1–60) |
| `EV/coordinator/restricted-files-pending-20261106d.md` | `5203b47108b974960b16a58274dbfaebc5712c5a7405b1927dca3a645645f01e` | 1 part (1–60) |

**Correction to the history (r2 low 13).** The lane's command-only
`I/freeze-job-list-reads.txt` confirms §13.1's part counts: 13, 2, 1, 1,
2 and 1. Its entry-c reads cover 1–60 and 61–121, so the latter part
exceeded the 60-line limit by one line. Section 13.1 now states that
explicitly and no longer claims every part met the limit. The trace
contains commands, not their displayed output. Fix round 1's
`.sm2-fix-scratch/reads.md` lists its seven restriction paths, without
part sizes or boundaries; it cannot independently establish that round's
reported at-most-30-line parts or complete displays. Section 13.6 now
distinguishes its report from what that log can verify.

**Lane-fetched ACS documentation.** `I` is
`EV/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs`.
The lane retrieved the originals on 6 November 2026, with UTC times,
URLs, sizes and hashes in its manifest; this job fetched nothing. It
compared only `SCHL`, `HISP` and `RAC1P` codes/labels against §8.2 and
read the variable-changes text. All three lists match the crosswalk;
2020's code-list item closes. The experimental-weight distinction stays
explicit. Round 2 kept the `AGEP`/`SSP` checks but dropped their
failure rule. Round 3 restores (iii) in §8.2 without changing mappings.
Section 6.2's documentation exception to §10(v) includes the experimental
dictionary here. The variable-changes PDF below received a hash
check only; the job read its lane-supplied text conversion.

| File in `I/acs-2020-docs/` | URL | SHA-256 | Reliance |
|---|---|---|---|
| `PUMS_Data_Dictionary_2020.txt` | https://www2.census.gov/programs-surveys/acs/experimental/2020/documentation/pums/PUMS_Data_Dictionary_2020.txt | `eab88ac77bc2df8273409a85b841c9ea18879982f575eb15cedf6ee3c965e6e3` | Code/label comparison |
| `ACS2020_PUMS_Variable_Changes_and_Explanations.pdf` | https://www2.census.gov/programs-surveys/acs/experimental/2020/documentation/pums/ACS2020_PUMS_Variable_Changes_and_Explanations.pdf | `698c4cb6dc09bb0191c12352b710939585e86d8993683cbcac49e1118f3acd24` | Lane-fetched original; hash check only |
| `ACS2020_PUMS_Variable_Changes_and_Explanations.pdf.txt` | https://www2.census.gov/programs-surveys/acs/experimental/2020/documentation/pums/ACS2020_PUMS_Variable_Changes_and_Explanations.pdf | `a4d94973c3d4416b6e1dd9a871541b953377a99f3ef006b689a94213de24b9a4` | Experimental weights and variable changes; local text conversion |
| `MANIFEST.tsv` | Lane manifest for https://www2.census.gov/programs-surveys/acs/experimental/2020/documentation/pums/ | `b1f0b4e6d4673f7caa75236e3e06b8850db2c47fe6962a85f3bab9e1fe93e445` | URLs, retrieval times, sizes and hashes |

**Other outside-repository opens, including hash checks and the required
mutant runner.** The scratch read log records repeats and bounded ranges;
this inventory names every distinct explicit outside file. Python's
standard library, pytest/Hypothesis and their runtime imports are runtime
dependencies, not additional source evidence.

- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/RESTRICTED-FILES.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/coordinator/restricted-files-pending-20261024.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/coordinator/restricted-files-pending-20261025.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/coordinator/restricted-files-pending-20261025b.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/coordinator/restricted-files-pending-20261025c.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/coordinator/restricted-files-pending-20261029.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/coordinator/restricted-files-pending-20261101.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/coordinator/restricted-files-pending-20261106.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/coordinator/restricted-files-pending-20261106b.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/coordinator/restricted-files-pending-20261106c.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/coordinator/restricted-files-pending-20261106d.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-review-r2.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs/acs-2020-docs/MANIFEST.tsv`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs/review-scripts/nhis2018_adult.txt`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs/review-scripts/nhis2018_survey.txt`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs/acs-2020-docs/PUMS_Data_Dictionary_2020.txt`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/s0_1-sources/nchs_lmf_public-use-linked-mortality-files-data-dictionary.txt`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/s0_1-sources/nchs_lmf_public-use-linked-mortality-file-description.txt`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs/acs-2020-docs/ACS2020_PUMS_Variable_Changes_and_Explanations.pdf.txt`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs/review-scripts/joint_uncertainty.py`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs/review-scripts/check_math.py`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs/freeze-job-list-reads.txt`
- `/Users/maxghenis/reviews/uk-hub/tools/run_capped.py`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs/pr-595-body-before.md`
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/sm2-fix-r2-inputs/acs-2020-docs/ACS2020_PUMS_Variable_Changes_and_Explanations.pdf`

- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/s0_1-sources/nchs_nvsr75-05.txt` (masked table-note phrase contexts, to preserve meaning while changing passive quotations).
- `/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/s0_1-sources/cbo_41681.txt` (masked pp. 1–2 phrase contexts, for the same style check).

**Repository reads.** This record; S0.1 audit section 2; lane design lines
880–920; `life_table.py` lines 13–51, 143–177 and 181–203; and the
path-only fix-round-1 read log. The final edit also checked S0.1's
authority header (lines 1–60). The life-table read included its printed
TR example constants; none enters this record or the PR body. The job
read neither an additional repository source file nor a survey record.
One overlarge documentation-context display truncated; the job opened
no saved copy and reread the relevant age, pooling and crosswalk parts
in smaller selections. Its visible portion included published survey
counts and ACS income bounds; none enters this record or the PR body.

**Checks run in round 2.** The then-current §9.7 blocks passed 13
pytest cases. Under `run_capped.py` (1.5 GB RSS, 300 seconds) pytest
named failures for barring contrasts, requiring all dependencies to
be open and removing race e65's joint dependency. The second mutation
differed from intersecting the barred sets. Review r3 found that the
literal intersection and a swap of NHIS education and split counts
survived that suite. Round 2 restored the
unmutated generator from the record. The component-only eligibility
table matches the review's needed-bound counts; option (b)'s eight age
limits do not alter this table, which resolves other issues by definition.
The scratch `invented_checks.py` passes eight check groups for endpoints,
the age-adjusted Poisson estimator and option (b), non-unit-HR
extraction-to-e65 construction, both directions of joint propagation,
same-quarter exposure, the identification null direction, singleton
handling and the rate-transformation domain. The unchanged review
`joint_uncertainty.py` also runs on invented inputs in scratch. These
checks support formula/design choices; they implement no loader or fit.
The job runs no `tests/mortality_ses` test and makes no tier recount:
only this Markdown record changes, with two embedded Python blocks and
no repository module or test file.

**Choices and remaining limits.** The job chose a monotone first-order
quantile domain and separate endpoint jackknives; neither establishes
nominal Bonferroni coverage. It chose option (b) for unidentified public
85+ interview ages, M-H2 and H-TIME for same-quarter events, existing
`SOURCE_UNAVAILABLE` for identification/design/date stops, normalized
SVD rank tolerance `1 × 10⁻¹⁰`, exact Rao–Wu rescaling with a singleton
stop, and no interior-year NCHS admission fallback. These freeze choices
before outcomes and tighten support, precision and availability checks.
All three component closure routes require recorded amendments; a
closure after outcomes takes a new ledger version preserving the first
attempt. Review r3, ruling 1 settles round 2's reading (§9.3). Only
computed diagnostic intervals with verdicts and limitations transfer.
Both §10 stop scopes stand. No outcome can settle a
limit in this job. Source uncertainty, unsupported ages, joint feasibility
and nominal coverage remain limits as their operative sections state.

### 13.8 Fix round 3, 14 December 2026

Round 3 worked from `386984371eb501692af153948ea9c35d56591b3c`.
It read the record, the older §8.2 wording at `65dc59fc`, the
repository instructions, the design and audit passages on authority,
conformance and stops, and the life-table, normalization and DI passages
cited in §§1, 4, 6 and 9. It checked review r3, the r2 rulings, the prior PR text
and the review's scratch against the local input bundle. It consulted
the original freeze report on §13.2's departures. No network or
microdata access, loader, fit or outcome. This job, clone and scratch
remain exposed. None may feed a role blind to these sources or any
excluded policy or comparison role.

**Restrictions.** The job read the main list and fifteen pending
notices in parts of at most 60 lines, before reading sources. All
hashes matched the brief. The SM2 role permits the review r3 family
under the 14 December notice. Paths below start at `EV` (§13.1).
All digests in this section use SHA-256.

```text
b09a2a56533b6880dd832135a60d315e171fa6850079940d8c1aee795f1a6351  RESTRICTED-FILES.md
4b4936f05955541d4ad8b09ecf35ff01d73df104b01ae06c3446122e815ab931  coordinator/restricted-files-pending-20261024.md
9f78e02177b3591c58f7177179fdcb018d4daedf64b909e6dd6824e03e5972ac  coordinator/restricted-files-pending-20261025.md
0fb8ba87bd8098062b3a133a2e501c0394ac34716e8ee93f1fb749baabf35a69  coordinator/restricted-files-pending-20261025b.md
8268e05c8f2e885aa114eb08391db13dc13ea78be503a582b015fda88738774b  coordinator/restricted-files-pending-20261025c.md
c405c38194a3a3535b275d84e458964b9f71ce50fd058339ac57c8c54e025609  coordinator/restricted-files-pending-20261029.md
84ab3e1f4c5824a3fd97f8a742a293737deabc680d674724e7e6f2cf4dfc00f5  coordinator/restricted-files-pending-20261101.md
cacdb34097d9c2ae8386dc025b40020611d45b018d1f4b20a71b313f62f2167f  coordinator/restricted-files-pending-20261106.md
6d333ed13c563d1d0ccd80c26fbc349e31fdafd5822e7172c7b1c5174b8e3d89  coordinator/restricted-files-pending-20261106b.md
db19d9549386df451887e4fde06a29e83e16f23f4f1052176b5c88a5961ce8d8  coordinator/restricted-files-pending-20261106c.md
5203b47108b974960b16a58274dbfaebc5712c5a7405b1927dca3a645645f01e  coordinator/restricted-files-pending-20261106d.md
02bd6d0a60ab02cf280d3fb17dacf9bb1e1e39e39d47cd1399fccaf3eb8eb02f  coordinator/restricted-files-pending-20261111.md
abf48396da0102c8c4b512e6a8cfb1d7b038e147089278b8206d4b3b8ea1a18c  coordinator/restricted-files-pending-20261111b.md
ec3a15e95e157d0a39c697677d00893cd2a922575e6db0cd59a1155f4fa65cb0  coordinator/restricted-files-pending-20261214.md
39e2f4ad67feafac9327bc152b50fbd3507375166779372976a2c364cd57a90f  coordinator/restricted-files-pending-20261214b.md
b6c757c40fb6b08cb4c2b1c5e10982ccef4d9b82d651ea5f5f1b33d545d17f67  coordinator/restricted-files-pending-20261214c.md
```

**Inputs.** `D` denotes `EV/mortality-groups-financing-20261021`.
The job checked all 20 entries in the local bundle, 114 entries in
`D/sm2-sources/files.sha256` and 15 in the ACS documentation list.
The lists identify the individual files and hashes. In `S` the job
consulted only the inventory, manifest and three texts below.
Content checks covered Study 129 pp. 5, 8, 13–14, Cristia Tables 5–6
(PDF pp. 40–41), the public LMF description pp. 1–2, the 2010–2017
NCHS main reports’ education table locators (§3.2) and Census
`RAC1P` entries for 2010, 2011 and 2024 (§8.2). Checking bytes
does not establish a file's contents or present availability. The
fit still needs §11.6's deferred checks and pins.

```text
a5e5b6171009c62afe4549bcab8c6900cd52af865b041cd160fae1a060d20ed0  D/s0_1-sources/files.sha256
37b1dbf9c8fe520787dbc69a4accf917b33372b832ab518e94b3dc07515e6892  D/s0_1-sources/MANIFEST.md
c94bebb0f918396f04c990c7f1d495d982f9d7a8503e0db637bd30ee3ac21f90  D/s0_1-sources/oact_study129.txt
199af4eab22c9313bb7cc4e1b4981de7357b93b66b3e3d07a75675e8b7247c46  D/s0_1-sources/cbo_wp2007-11_cristia.txt
f426c84347536f8635fddfef9a72950693cd22ae9fced81cddcc155b11775331  D/s0_1-sources/nchs_lmf_public-use-linked-mortality-file-description.txt
650c87079c959fc66df827efdbdeea541f9bb496f82943d1b35b75d7eef12f04  D/sm2-sources/files.sha256
7c96577be6b7e640e517f79c7c13736dc0b81d5dfc3a688b1f07dc687cac6bb3  D/builds/sm2-fix-r2-inputs/acs-2020-docs.sha256
082776cc7761a3fd28d67196bb2deaf3a9eee0630de65230ddd339cf03a45a56  .fix-inputs/SHA256SUMS.txt
01664d1b4bf5d561bf2c0f181c25c4a6a748ae2306b55ba5380bd169fb58ef10  .fix-scratch/review-r3-scratch/.review-scratch/coverage.py
db046a8f0cfb496c03aee8483c61c5498a14d77d89c4d281e08a1093e809b65b  record at 38698437
5ee8d4f5df12c1777503984def7717fbfe8285cb0cf038a15eb9e3fe40051cfe  docs/design/mortality_groups_financing.md
486d63c91f95e49b97a1012fb41fe5a6937c94194400bf0e5778bd3835f668fc  docs/design/s0_1_source_audit.md
594161147040726b7b36d75814e0336b5fcf601db4b5a23e1a95972005aa78e3  CLAUDE.md
ab9f23bd155734b219c36f2cade0d1eb926e364ef39b0b91179b9e5ccd5dff92  src/populace_dynamics/data/life_table.py
32dfd76dcd8ef6fe237123c043657289178ca150f4ceede76a92afc3ed9e4cdd  src/populace_dynamics/mortality_ses/model.py
6000ba7b7039e2359920d62fd7f4c4948d729917a39ef7ad8c28d9f3da3c9ba3  src/populace_dynamics/engine/di_entitlement_rates.py
44e5331a83b63d9a7e5c180af04a3fc4c173da08b90ae8c7d8a88958fe869015  src/populace_dynamics/mortality_ses/normalizer.py
```

**Local bundle, relative to `.fix-inputs/`.** This inventory includes
files that received only a checksum check.

```text
0ded62a236139d0ad2d1ccddf80ed79a923a9d9ab68a5edefe58815b7cdfb099  helpers/job-env.sh
46066124bf2f466c9214140b68f010d8ff423834bf15ddfc875e501a35f2a10b  helpers/sm2_fix_blob_count.sh
363ada1276add91bb9cdf02364c897e0ca8b84dd92ae5e5b20488611b1f9f736  pr-595-body-before.md
04587f937f4c5a829129218cfc5f7b1da6d5cffc6fc1e5fb996da8400971cf6a  review-scripts/check_math.py
5223c8ebb500139fa58c1b84f51b285ce17c798ef92d4e5f21304210c475d107  review-scripts/joint_uncertainty.py
112632b6cf7e7103be69e75e895beb85753bfe874cbb9f013a492c074ec8af7b  review-scripts/nhis2018_adult.txt
cc3261f2201d2cafdf206e1b122f1560531df8db7f8c77b49f99260ff9ada1c2  review-scripts/nhis2018_educ.txt
e7910dd4c3de1c788e5e24b10d1a16750b0db516f766ab64fb087e1cd3a48044  review-scripts/nhis2018_survey.txt
720d35e5ce22f70a0f553890c3610c177e96803cd1171e5f4f81d471f7505eee  sm2-fix-r2-commit-msg.txt
68b61a436cd6184f5620e3e10f0222068764ec5159f6027fe51678ff2b1b3750  sm2-fix-r2-prompt.md
75b51ef983231772b99d2a496c44bf9c84d7de1144bbbca3a02e38da9e0be2ba  sm2-fix-r2-report.md
9f183311c08d529d7962eab609eac7896ba0f9a8b4b02dbe465adac387716775  sm2-freeze-brief-20261101.md
79b78bad88bf205c908510c1af6646de9fad16cc204e9f9937031cc96b5742f6  sm2-freeze-report.md
1854d4de9ce6d25438dbe305cad791f2fcfca3c510f8308ee51de16e0d878dc0  sm2-review-r2.md
49b167a9967361f129e25b45d36367346ea572bbdaeb6facb53d6e97621d2d5e  sm2-review-r3-files.txt
c3b95e056048375b836e6d90b177123acbaddb81eff45b1f39926d79ff38e776  sm2-review-r3-prompt.md
6e357fb28ed9a2c584b35ebade9baa9f2f133048f4259b710ed4ca0e1576fc0f  sm2-review-r3-reads.md
2ed7d9f71cfa507524a2ba49c8a55fb7a7c2b8f38b4f085297efb413a8bb669e  sm2-review-r3-results.md
dbc763cdab4fe68a5c0ea69c996f0913f04a24c65b31d492a10fa23ca3e17a5d  sm2-review-r3-scratch.tar
42956317bc4b308d64139ea072f04d4ef4e3893bab8577056eca96283753e1f9  sm2-review-r3.md
```

**Checks.** Review r3's invented symmetric case passed the endpoint
precision guard on retry but missed the required tail allocation.
Its inversion case limits the round-trip test. A two-PSU fixture
confirmed that a draw with full rank and positive exposure can lack
a finite Poisson optimum. The §9.7 extraction and tests ran under
`run_capped.py` with 1.5 GB RSS and 600 seconds per invocation.
All 15 round 3 baseline tests passed. The literal intersection failed
`test_opposite_single_component_union` and
`test_grouped_equals_enumeration`. Exchanging the NHIS education
and split counts failed `test_counts_by_kind`. This round makes no
claim about rerunning the other mutations or the §11.7 test plan.

| §9.7 block | SHA-256 |
|---|---|
| Generator | `ebcdddd17531bd80774dbf7c04afeef9f8d43959e5435bbcec1f35f3c3584b3f` |
| Test | `b4258ac9ccf2c587e4f0001619eca7a542731d1a9bf9e809c76d0aa020535127` |

### 13.9 Fix round 4, 15 December 2026

Round 4 used the record at `b90286f78d9dbfdc783d005c9102120a272692d8`,
the repository instructions, design and audit passages on authority,
sources and stops, and code passages on frame access, normalization and
life-table arithmetic. The job remains exposed, as do its clone and
scratch. Nothing from this job may feed a blind role or an excluded
policy or comparison role. No network access, microdata, loader, fit
or real-data outcome.

**Restrictions.** The job first read the main list and sixteen pending
notices in parts of at most 60 lines. All SHA-256 hashes matched. Entries
m, o and p permit these review and fix materials for this SM2 role.
Restriction paths start at `EV` (§13.1).

```text
b09a2a56533b6880dd832135a60d315e171fa6850079940d8c1aee795f1a6351  RESTRICTED-FILES.md
4b4936f05955541d4ad8b09ecf35ff01d73df104b01ae06c3446122e815ab931  coordinator/restricted-files-pending-20261024.md
9f78e02177b3591c58f7177179fdcb018d4daedf64b909e6dd6824e03e5972ac  coordinator/restricted-files-pending-20261025.md
0fb8ba87bd8098062b3a133a2e501c0394ac34716e8ee93f1fb749baabf35a69  coordinator/restricted-files-pending-20261025b.md
8268e05c8f2e885aa114eb08391db13dc13ea78be503a582b015fda88738774b  coordinator/restricted-files-pending-20261025c.md
c405c38194a3a3535b275d84e458964b9f71ce50fd058339ac57c8c54e025609  coordinator/restricted-files-pending-20261029.md
84ab3e1f4c5824a3fd97f8a742a293737deabc680d674724e7e6f2cf4dfc00f5  coordinator/restricted-files-pending-20261101.md
cacdb34097d9c2ae8386dc025b40020611d45b018d1f4b20a71b313f62f2167f  coordinator/restricted-files-pending-20261106.md
6d333ed13c563d1d0ccd80c26fbc349e31fdafd5822e7172c7b1c5174b8e3d89  coordinator/restricted-files-pending-20261106b.md
db19d9549386df451887e4fde06a29e83e16f23f4f1052176b5c88a5961ce8d8  coordinator/restricted-files-pending-20261106c.md
5203b47108b974960b16a58274dbfaebc5712c5a7405b1927dca3a645645f01e  coordinator/restricted-files-pending-20261106d.md
02bd6d0a60ab02cf280d3fb17dacf9bb1e1e39e39d47cd1399fccaf3eb8eb02f  coordinator/restricted-files-pending-20261111.md
abf48396da0102c8c4b512e6a8cfb1d7b038e147089278b8206d4b3b8ea1a18c  coordinator/restricted-files-pending-20261111b.md
ec3a15e95e157d0a39c697677d00893cd2a922575e6db0cd59a1155f4fa65cb0  coordinator/restricted-files-pending-20261214.md
39e2f4ad67feafac9327bc152b50fbd3507375166779372976a2c364cd57a90f  coordinator/restricted-files-pending-20261214b.md
b6c757c40fb6b08cb4c2b1c5e10982ccef4d9b82d651ea5f5f1b33d545d17f67  coordinator/restricted-files-pending-20261214c.md
48254c44abba836851c803b9900b2e55d525b8f2279cafb3b79a649074670a70  coordinator/restricted-files-pending-20261215.md
```

**Local inputs.** The job verified all four entries in `.fix-inputs`
and all 24 in `.review-inputs`. It consulted the r4 report and notes,
the current PR draft, earlier rulings, report and review passages,
NHIS text and review code. The r4 prompt appears here for the checksum
check. For the earlier bundle the list names the extracts and helpers
used in addition to the manifest. The job also checksummed the other
fifteen. Its report and this list don't say that it read any of them,
but no log of its reads was checked, so count them as exposed too:
`pr-595-body-before.md`, `pr-595-body.md`,
`review-scripts/check_math.py`, `review-scripts/nhis2018_educ.txt`,
`sm2-fix-r3-commit-msg.txt`, `sm2-fix-r3-report.md`,
`sm2-fix-r3-scratch.tar`, `sm2-freeze-brief-20261101.md`,
`sm2-freeze-report.md`, `sm2-review-r3-files.txt`,
`sm2-review-r3-prompt.md`, `sm2-review-r3-reads.md`,
`sm2-review-r3-results.md`, `sm2-review-r3-scratch.tar` and
`sm2-review-r3.md`. The job ran the review's invented
uncertainty cases and consulted its mutation script.

```text
8a4e07dce7acb964746c8e6a9263259650af24b325d66cd5019f210469e610b2  docs/design/mortality_ses_sm2_freeze.md (input)
594161147040726b7b36d75814e0336b5fcf601db4b5a23e1a95972005aa78e3  CLAUDE.md
5ee8d4f5df12c1777503984def7717fbfe8285cb0cf038a15eb9e3fe40051cfe  docs/design/mortality_groups_financing.md
486d63c91f95e49b97a1012fb41fe5a6937c94194400bf0e5778bd3835f668fc  docs/design/s0_1_source_audit.md
ab9f23bd155734b219c36f2cade0d1eb926e364ef39b0b91179b9e5ccd5dff92  src/populace_dynamics/data/life_table.py
32dfd76dcd8ef6fe237123c043657289178ca150f4ceede76a92afc3ed9e4cdd  src/populace_dynamics/mortality_ses/model.py
44e5331a83b63d9a7e5c180af04a3fc4c173da08b90ae8c7d8a88958fe869015  src/populace_dynamics/mortality_ses/normalizer.py
6a698b2a134d106becc2b34b2c5ea9b050b804d202c870333265ddb15503f84f  src/populace_dynamics/mortality_ses/specification.py
cefc1a010bd8fc4820f64f5d498233ab9a2e0dc56beabed73a345d8490949acf  .review-scratch/uncertainty.py
ec4b6868a15fe6b36184ad371542cb2d66670c8f97153e84a03b993b2213a0b7  .review-scratch/mutations.py
6652b477661f27fac2d27b77c1ab0406a56590fe01b373090c4f685e66ec2f81  .fix-inputs/SHA256SUMS.txt
2e546d9a57be306de5eddea7739dd086bebaf357d0cfe3bf4374857d69be0d01  .review-inputs/SHA256SUMS.txt
8b806aa46b08325729581e0e4372e1a4851dbab8afa9e6280334d7c5cc737c43  .fix-inputs/pr-595-body-before.md
4d1db65631ea0f9011f5e1c39e47975e784f5721bd8decfd7d4cde5c7f0ba1e3  .fix-inputs/sm2-review-r4-prompt.md
968185e657a4b73e5dcbb0c0b668ca40222778294a0f529d9079a08260d49dfc  .fix-inputs/sm2-review-r4-results.md
804d42a1e0f239ecb892ddec33923ddc894431ef378ef6c2d2fef318e546bb61  .fix-inputs/sm2-review-r4.md
05a6205b0dfcf2525bdb3bcd06f3a52b455519838e826d67bf681a27b0b0bca6  .review-inputs/helpers/job-env.sh
f140e5a6d4d3eaec5b0b69fe2b8c6c294085f5541a0bb3b13f26348a9c6f18c6  .review-inputs/helpers/sm2_review_blob_count.sh
5223c8ebb500139fa58c1b84f51b285ce17c798ef92d4e5f21304210c475d107  .review-inputs/review-scripts/joint_uncertainty.py
112632b6cf7e7103be69e75e895beb85753bfe874cbb9f013a492c074ec8af7b  .review-inputs/review-scripts/nhis2018_adult.txt
e7910dd4c3de1c788e5e24b10d1a16750b0db516f766ab64fb087e1cd3a48044  .review-inputs/review-scripts/nhis2018_survey.txt
68b61a436cd6184f5620e3e10f0222068764ec5159f6027fe51678ff2b1b3750  .review-inputs/sm2-fix-r2-prompt.md
75b51ef983231772b99d2a496c44bf9c84d7de1144bbbca3a02e38da9e0be2ba  .review-inputs/sm2-fix-r2-report.md
4649faed9a1ec159b41b34e919438f713d36a34e0b00ea821e0d458db384b31b  .review-inputs/sm2-fix-r3-prompt.md
1854d4de9ce6d25438dbe305cad791f2fcfca3c510f8308ee51de16e0d878dc0  .review-inputs/sm2-review-r2.md
```

**External inputs.** Paths start at `EV/mortality-groups-financing-20261021`.
The job checked all 114 entries under `sm2-sources` and all 15 ACS
entries against their manifests. It hashed the S0.1 manifest separately
and used only the named S0.1 files. The list distinguishes the manifests
from the individual documents consulted or searched for cohort, population,
layout, weight, linkage, category and proxy definitions. Appendix III
remains outside these inputs (§11.6).

```text
a5e5b6171009c62afe4549bcab8c6900cd52af865b041cd160fae1a060d20ed0  s0_1-sources/files.sha256
c8716f9346c6ddacd2f1ee5e35f0657cc5ca28ffe6f51446cb434ce5707aa385  s0_1-sources/oact_study124.txt
c94bebb0f918396f04c990c7f1d495d982f9d7a8503e0db637bd30ee3ac21f90  s0_1-sources/oact_study129.txt
ec24a46d03bb361e5038659a56c5340ba5d330151d3cc02f2a49b1674bcff1db  s0_1-sources/nchs_nvsr74-04.txt
f426c84347536f8635fddfef9a72950693cd22ae9fced81cddcc155b11775331  s0_1-sources/nchs_lmf_public-use-linked-mortality-file-description.txt
5cdb8645bc99cc224654d11cf993ee23758ac51f0c857757df1483616c9098b5  s0_1-sources/nchs_lmf_public-use-linked-mortality-files-data-dictionary.txt
9ab1b5345df69c11cff74ee1921abb2d02d3b7e698061c0d08589d00012da9a0  s0_1-sources/nhis2018_samadult_layout.pdf
199af4eab22c9313bb7cc4e1b4981de7357b93b66b3e3d07a75675e8b7247c46  s0_1-sources/cbo_wp2007-11_cristia.txt
650c87079c959fc66df827efdbdeea541f9bb496f82943d1b35b75d7eef12f04  sm2-sources/files.sha256
7c96577be6b7e640e517f79c7c13736dc0b81d5dfc3a688b1f07dc687cac6bb3  builds/sm2-fix-r2-inputs/acs-2020-docs.sha256
4675e4bf7bebc3938e0d7cab19dbfe147332bb0e44e79b594ec86960bc4791c8  sm2-sources/nhis2009_samadult_layout.txt
ee3631c6f07fc0824a0195f7ede9a9614a22d290726a770e71b2f90ca149f02d  sm2-sources/nhis2016_samadult_layout.txt
7c24b430c0059136354ab27f73b53ceec63081621d77b8117d12a34e3cd1e5c9  sm2-sources/nchs_deaths_final_2018_internet_nvsr69-13-tables-508.txt
86e5a0a4ae59de8113f65dcfebc736a78ea90e6ab8165a25c9d86ff8153e2a9c  sm2-sources/nchs_deaths_final_2019_internet_nvsr70-08-tables-508.txt
5df040d67e5500df3a1d4cb8e21dded8ccd20087d8f72530ffac671bfd391231  sm2-sources/nchs_us_life_tables_2019_nvsr70-19.txt
e75761ecaf9ee3bcf2c4da3f3db4d1ad082b6990bbe0e6f9f51991f2a2de32cf  sm2-sources/fix-r1/acs_pums_dict_2010.pdf.txt
9a98282277aa7f2dafb12b0bdf38b258689d3a1a9c2abbd9b5e2c1ddde6f7b32  sm2-sources/fix-r1/acs_pums_dict_2024.txt
4046e910c7c701673107d716fe7200cd99ece9b5c24513a8f723a09d0dc9416b  builds/sm2-fix-r2-inputs/acs-2020-docs/2020AccuracyPUMS.pdf.txt
eab88ac77bc2df8273409a85b841c9ea18879982f575eb15cedf6ee3c965e6e3  builds/sm2-fix-r2-inputs/acs-2020-docs/PUMS_Data_Dictionary_2020.txt
```

**Checks.** Invented cases covered signed weights, denominator centering,
NHIS domains, retry prefixes, solve units, preflight sizes, cohort edges,
dictionary matching, complementary disclosure, age masses, rounding and
fixture identification. The job extracted §9.7's blocks and ran them
under `run_capped.py` with 1.5 GB RSS and 600 seconds per invocation.
All 16 baseline cases passed. The sole round 4 mutant added one stdout
newline. Only `test_cli_stdout_exact` failed, with 15 passes. The job
did not run other mutations or implement §11.7's prospective suite.

### 13.10 Lane revision, 15 and 16 December 2026

The lane session (Claude) made five small revisions after round 4.

- **15 December.** It corrected one page citation in §10. The round 4
  report therefore gives the hash of the file before that change.
- **16 December.** A narrow independent check found five choices still
  open: the two rank-test designs, NHIS support and row mass, the sign
  of the comparisons and the controlling merge. §6.3, §10 and §11.1 now
  settle them. A values scan found no carried-over value and asked for
  a complete source inventory, so §§13.3, 13.6 and 13.9 now give one.
- **16 December, after a second check.** It found that §6.3's rank test
  left out JR-E's joint rows and its diagnostic's products. It also found
  that three statements in the inventory lacked evidence. §6.3, §13.3 and
  the next paragraphs now answer it.
- **16 December, after a third check.** It found that the next
  paragraphs couldn't bound what round 1's own run read, and that
  `compare_numbers.py` could miss a number written with an exponent.
  The next paragraphs then answered the second and bounded the first,
  as far as a run in another checkout can.
- **16 December, after a fourth check.** It found that the bound
  misses one kind of read, that the log's counts are classifications
  rather than opens it saw, that the account of Hypothesis's folder
  went past what the lane had checked, and that `compare_numbers_2.py`
  gets three kinds of invented input wrong. The next paragraphs now
  state the first as a limit, describe the counts and the folder as
  far as the evidence goes, and claim the comparison only for the one
  pair of files it was run on.

The lane read this record, the two reports, the job reports and the
bundle's checksum list for this. It also collected the four test modules
in `tests/mortality_ses`, without running a test, to list the repository
files they import. At `31c505c0` there are 141, including the
suite's shared `conftest.py`. None is under `src/populace_dynamics/bridge/`.
The list is `builds/sm2-fix-r4-revision/test-imports-31c505c0.txt` in the
lane's evidence folder, SHA-256
`bc2f391e531399105789de053d8a98569ab3a4896913d70aaec80eda6d56a2c3`.

**What round 1's test run opened.** Round 1 ran the same code. From its
starting commit, `2a5617e7`, to `31c505c0`, this record is the only file
that changed. Round 1 ran the folder `tests/mortality_ses`, and the lane
names its four modules instead. At `2a5617e7` the folder holds those
four modules and nothing else, and the project collects only files named
`test_*.py`, so both forms collect the same tests.

The lane ran the four modules at `1ff0f027`, where again only this
record differs from `2a5617e7`, in a partial checkout. It logged the
paths the run's audit events named and classed each as opened or as
looked for and missing, with each folder the run listed and each
process start it saw. All 116 tests passed, and the log saw no other
process start. Outside its virtual environment, the log classed 277
paths in the repository as opened: the 141 the run imports,
`pyproject.toml` and 135 in `.hypothesis/constants`. That folder is
where Hypothesis means to keep the numbers and strings it reads from
the package's modules. It names each file by the start of a hash of a
module's source, sometimes with a suffix, so two modules with the same
source share a file, and it looks up a file only under the key of a
module the run has imported. The lane didn't check where the files'
contents came from. Git ignores the folder. The
earlier run, which this replaces, had moved Hypothesis's folder outside
the repository, so its log listed none of those files. This run left
the folder where round 1's run would have kept it, unless round 1's
settings moved it.

The log classed 1,082 paths as looked for and missing: 820 signs of a
virtual environment, which pytest looks for in each folder; 141
compiled copies of modules; 87 in Hypothesis's folder, most of them its
database of failing examples, which this checkout lacks, and one the
name of a temporary file Hypothesis uses when it writes a file into its
constants folder; 32 settings and package
files; `odr`; and an installed package's `entry_points.txt`. Git shows
that the tree at `2a5617e7` holds none of them. The run also listed 20
folders. Three of them hold names in that tree that the partial checkout
leaves out: the top level, `src/populace_dynamics/estimates` and
`tests`. Listing a folder reads its names, not its files, and the log
shows no attempt to import a module that wasn't there. But code can
pick a file from a folder listing, or check whether an optional module
exists before importing it. In round 1's full checkout such a branch
could have read a tracked file that this checkout leaves out, and the
run here would never have tried that file. The replay doesn't bound
reads on those branches.

The log can't see a file that a compiled library opens by itself. So the
lane ran the tests again with the kernel set to kill the run if it read
any repository file not on the log's list, and all 116 passed. With the
earlier log's list, which leaves out Hypothesis's files, the kernel
killed the run. In four further runs the lane took one file off the new
list, a different one each time, and the kernel killed each run.

Three things stay open, because no run in another checkout can show
them. Round 1's checkout may have held files git doesn't track, such as
entries in Hypothesis's folder. A compiled library could have tried to
open a file that this checkout leaves out. And code that chose a file
from a folder listing or an optional-module check could have read, in
round 1's checkout, a tracked file that this one leaves out. Round 1's
own record of its reads would close all three; an inventory shown to
cover those branches would close the last. In the same folder:

```text
6d8b3e7be7ee2de1e0d3738f3a2fbc12dcdbbe73ebd6d40d2dd93c3499c5493d  test-trace-2.json
1bdbb8f3095ee54b9ec11de2bd35cd32978df309205c3d44fab8c60c29f38f59  trace_opens_2.py
4c4b04a85931b7f7d555d99eec73cc4163d4c80cbef848c0f4dfe5005d40155b  tree_check.py
b9afced736fedf53bac6c344e77791cfbc1de91a695ad5c5c7c81cbe9198ae3d  tree-check-output.txt
ff134c9d5106d373f94bb7730bd4ef6c00e9a38516b0efe6333c8eb8825df3f0  limit-list-2.txt
031f2c5d9c1832d263aeb6f0159416552524a6569d7edb52e6885789b5173a71  limit_reads.py
e545987d6aad762decf884ebf43a5974cf81bdf38ae59053003a7165f9b399bb  run-limit-2.log
```

**`life_table.py`'s numbers.** `compare_numbers_2.py` in the same folder
compares every number in that file with this record, in docstrings,
comments and code alike. It reads thousands separators, underscores,
decimal points, exponents and hexadecimal, octal and binary prefixes,
and it drops a number only when the number lies wholly inside a hash.
`test_compare_numbers_2.py` tests it both ways: spellings of one value
must match and nearby values must not. It also checks that the earlier
`compare_numbers.py` misses the cases the third check found.

A fourth check found three kinds of input it gets wrong, and the lane
confirmed each on invented files. It reads two numbers joined by a
comma with no space, such as a range's start and stop, as one number
with a thousands separator. It can drop a number written against a
unit letter, because the run looks like a hash. And it rounds integers
too long for Python's default decimal precision, so such an integer
can miss its own hexadecimal spelling and match a neighbour. So the
claim below is for this pair of files only. The fourth check tokenized
both files its own way and found the same shared numbers. The lane did
the same with Python's own number tokens for code, exact values, both
readings of every comma and no hash rule in the module, and found no
shared value outside the kinds listed below.

```text
e927cd747ab1594a556433e6e2ef69ed12208d8312e0fcd0a371f2d030ba451a  compare_numbers_2.py
310db533e520d988df9ca651d6f1137d6fe9a69ef0bb3d71e1084ca3eacb6dce  test_compare_numbers_2.py
```

The file and this record share only the half-year constant, the rate
base of 100,000, the year 2026, the 256 in "SHA-256" and whole numbers
below 120. None of the file's example values is here. Anyone can rerun
it: the file is in this repository, at the SHA-256 in §13.2.

| §9.7 block | SHA-256 |
|---|---|
| Generator | `ebcdddd17531bd80774dbf7c04afeef9f8d43959e5435bbcec1f35f3c3584b3f` |
| Test | `2c8372357d5a7781057b06cb958c425534fc76fe2e38d984ab2945ef76ee4b9a` |
