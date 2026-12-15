# ED1 freeze record

This record freezes ED1 under design §5.1 before the first real-data fit or outcome. It is not a #42 registration and claims no blind status. The verification class is **fit conformance**: success admits only the fitted schedule and makes no projection claim (design line 366; S0.1 §4.3). ED1 has no unused holdout (S0.1 §4.4).

**The pre-data precision screen stops real fitting.** Section 8.4 limits the next build to invented data. Section 15 leaves one principle question open.

**Fix round 1, 2026-12-14.** Codex (GPT-6) revised this record after independent review r1.

**Lane revision, 2026-12-15.** Claude Code (Opus 5.5) replaced the fit's solver and its certificate in §6.2, because the earlier rule refused every invented fit the lane tried (§16.8).

**Fix round 2, 2026-12-15.** Claude Code (Opus 5.5) answered independent review r2, which found two properties in §9 that a sound solver must fail (§16.9).

## 1. Status and authority

**[frozen here]** Max approved the lane's design with its methodology on 2026-10-23 (d1922). `docs/design/mortality_groups_financing.md` at this workspace's head governs this record: ED1's row (334), verification class (366), source ruling (526–527), engine composition (646–648), invariants (704–706), conditions (§8) and education kill criterion (924–926). Q10 permits public CPS microdata; Q5 keeps lifetime earnings primary in mortality, with education and race and Hispanic origin as further dimensions. This record amends neither ruling. PSID use follows the project's data-access record.

**[frozen]** Retain fit conformance with no projection admission (S0.1 §4.3) and no unused ED1 prediction holdout (S0.1 §4.4). This record never converts either into a held-out test.

**[frozen]** S0.1 §4.1 pins Microcosm `dce4aa99bef166a700713557c66f67d318f0271f` (2026-10-24 14:13:24 UTC). This record retains every S0.1 frozen decision with its source pointer. **[frozen here]** The SM interface follows the supplied section-8 copy at draft #595 head `65dc59fc79c2865cff0df0b31101abd260cc21d8`; §5 checks the supplied `38698437` revision and governs all later comparisons.

**[frozen here]** This documentation-only job reads no microdata, computes no outcome and writes no empirical attainment share, count or parent-link rate. Numbers below denote codes, ages, years, tolerances, invented planning arithmetic, documentation sample sizes or results of solver experiments on invented tables (§§16.8–16.9). Review and a validation-only values scan precede merge (restriction entry h). Unsettled source metadata blocks the dependent fit; it never promotes a sensitivity to primary. Each substantive new decision carries **[frozen here]**. Open dependencies do not authorize a builder to choose replacements.

## 2. Item table

The recount command was `sed -n '872,1034p' docs/design/s0_1_source_audit.md | /usr/bin/grep -nE '\[(proposed|open)[^]]*\]'`. It returned 14 bracketed occurrences: **5 proposed and 9 open**. The table below preserves their audit order and qualified markers, adds the unbracketed §4.2 race proposal, then adds the two ED2 dependencies. Its 17 rows track audit occurrences, not the number of subdecisions within a row.

| Id | Audit item and original marker | Audit line(s) | Resolution and location | State |
|---|---|---|---|---|
| I01 | Other raw archives and per-year dictionaries `[open]` | 927–928 | All four archive hashes match. The dictionaries describe the layouts. ED1 chooses separate ASCII weights despite the CSV description. Verify person members independently and pin household and weight members and compatibility (§§3.1, 13.1). | left open, with what settles it: the prescribed byte/header preflight and reviewed member/replicate pins |
| I02 | Precise 2023, 2024, 2026 layouts `[open]` | 935–936 | Per-year code/universe/page contract; no relevant category-code change (§3.2). | frozen here |
| I03 | Race coarsening/Hispanic priority, unbracketed proposal | 943 | Confirm Hispanic priority and single-race White/Black. Other non-Hispanic combinations and unclassified remain separate. Check SM definitions and use at every revision (§5). | frozen here |
| I04 | Highest observed parent attainment `[proposed]` | 957–960 | Confirm highest observed parent. Tighten with pointer checks, partial-observation reasons and a sixth absence category. Fix projected context at entry except in P-dynamic (§§5.3, 7, 12). | frozen here |
| I05 | Ages, dimensions, five categories and source population `[proposed]` | 968–974 | Rescope to four ASEC years and their household population retaining eligible Armed Forces members, ages 16–35. Confirm five states, diagnostic-only enrollment and explicit missingness. Require admitted entry and age-16 starts (§§3–5, 12). ED2 mapping waits on I16. | frozen here |
| I06 | Cross-section transition identification/construction `[open]` | 977–978 | C1 additive synthetic cohorts with quantile coupling. Tighten support with positive classified denominators, rank checks, exact ordering and a certified solve. Freeze C2–C4 and P-dynamic as sensitivities (§§5–6, 9, 12–13). | frozen here |
| I07 | Share limit `[proposed tolerance]` | 983–987 | Keep 0.005 and the narrower bound. Tighten with mandatory missingness components and outer containment. Exact equality follows in the complete interior symmetric case (§8.1). | frozen here |
| I08 | Pooling hierarchy `[open]` | 988 | Tighten sparse-cell handling with global parent→race→sex collapse by eligible counts including parent context, minimum 100 and refusal before any age/cohort deletion (§§7, 9). | frozen here |
| I09 | ASEC 2023 `[open: exact collection and raw-release dates]` | 994 | Interview reference/window known; exact day range and first raw availability absent (§3.4). | left open, with what settles it: Census's original dated release notice and fieldwork calendar for 2023; blocks real fit/date admission |
| I10 | ASEC 2024 dates `[open]` | 995 | Same distinction for 2024 (§3.4). | left open, with what settles it: corresponding 2024 release notice/calendar; blocks real fit/date admission |
| I11 | ASEC 2025 dates `[open]` | 996 | No ZIP timestamp substitutes for release (§3.4). | left open, with what settles it: corresponding 2025 release notice/calendar; blocks real fit/date admission |
| I12 | ASEC 2026 dates `[open]` | 997 | Same distinction for 2026 (§3.4). | left open, with what settles it: corresponding 2026 release notice/calendar; blocks real fit/date admission |
| I13 | Training cutoff/prediction boundary `[open]` | 1002–1004 | Fix cutoff at 2026-11-06 23:59:59 UTC and later survey boundary 2027; historical first-availability audit remains incomplete (§3.4). | left open, with what settles it: I09–I12 and ED2's checked frame/origin availability audit; no earlier-origin assertion |
| I14 | Bounds, design, Monte Carlo and conjunction `[proposed uncertainty]` | 1014–1023 | Tighten to 960 components, explicit design and nesting checks, one pooled diagnostic and the per-share simulation veto. Rescope execution to invented data. Fixed-width planning supplies no registered power. Publish safe aborts. A change needs a prospective ruling and reviewed, recorded amendment (§§8–11, 15). | for Max |
| I15 | Minimum and parent-link reporting `[proposed suppression]` | 1025–1027 | Tighten the 100-person rule with exact-group distinct-person certificates and whole-group and complementary review for all products and regroupings, including parent diagnostics (§§11, 13). | frozen here |
| I16 | ED2 universe `[open universe crosswalk]` | 1141–1150 (§5.4) | ED1 fixes its household/Armed Forces side; no ACS match by assertion (§4). | left open, with what settles it: ED2's definitions-only variable/code/residence mapping and matched target registration; blocks ED2 scoring and real ED1 preparation under this record |
| I17 | ED2 `[proposed partition]` | 1096–1105 (§5.2) | Confirm 2026 as last training survey and 2027 as earliest later CPS. Tighten with post-cutoff timing, informativeness and separate exposure checks (§§3.4, 14). | frozen here |

The 17 items still total **9 frozen here, 7 left open and 1 for Max**. No row changes state in r1, the lane revision or r2. The same audit lines also hold seven inherited `[frozen…]` markers, at 876, 924, 932, 948, 976, 998 and 1007. They record decisions already made, so the table doesn't count them, and this record keeps each one. Rows I01/I02 deliberately retain the audit's overlapping dictionary occurrences. I03 sits in its actual §4.2 order; I16 and I17 follow the requested ED2 dependency order. Section 13.1 expands I01 into exact pending file checks; the coverage justification in §8.2 remains a separate dependency of I14, regardless of Max's principle ruling.

## 3. Sources and the training pool

### 3.1 Raw archives and candidate bytes

**[frozen here]** Select **survey years 2023, 2024, 2025 and 2026**, corresponding to income years 2022–2025. Use Census's raw CSV archives, not the processed H5 mirror. This includes the earlier selectable Microcosm pin and does not add an unpinned survey year. The choice preserves design line 334's dependency; it does not inherit Microcosm's rolling three-year default (`ed_microcosm_asec_sources.py:88–148`).

The lane's `I/archive-hashes.tsv` reports streaming hashes, not files supplied to this job. Its four selected hashes equal S0.1 §4.1 and `ed_microcosm_education_assistance_source.py:100–193`. This job opened no archive. Here and in §16, `I` and `S` expand to the absolute directories in the brief.

| Survey year | Archive (under `https://www2.census.gov/programs-surveys/cps/datasets/`) | S0.1 pin and lane streaming SHA-256 (equal) | Person member | Declared member SHA-256; verification still open |
|---|---|---|---|---|
| 2023 | `2023/march/asecpub23csv.zip` | `d2e000250782adfbdd7f29c82b66d866591a30f0d330496698ec19f9c784ce11` | `pppub23.csv` | `19b56537e50e7663f954361ef2bb5ce9cef8d9d45f156fe1a69a99b654198ffe` |
| 2024 | `2024/march/asecpub24csv.zip` | `cdb39cdac34bef99dd0940ab28e306f692404c2eea44d85dfd634214872a0a09` | `pppub24.csv` | `21a2b9e0e4b08534563578a45acad77868af4ae9a7d46f23776b707d4a559aa7` |
| 2025 | `2025/march/asecpub25csv.zip` | `318845a2b5e0034eb2973898de1738f4df0025727de38499e7669cb9c0deef0b` | `pppub25.csv` | `06921fe83fc66c907e6c7b86b82255dc70458ee7d76258fc48297cb34f0c06b5` |
| 2026 | `2026/march/asecpub26csv.zip` | `fe819d0d2fc4470c282e76c247b8aa8b6054811619730307e9f2fe6186707d93` | `pppub26.csv` | `f78920699bf671cc211cb720ff8c6274392524a22138aedaf9e3954f91ba4334` |

**[frozen here]** The fit runner must verify each archive, person member and household member before extracting any table. A different archive hash records both vintages and stops; it does not silently repin. Household-member names/hashes and replicate-archive hashes remain open (§13). The four person-member pins above remain declarations, even though S0.1 records a preserved verification for 2025. This job independently verified no member.

**[frozen scope]** S0.1 §4.1 records its earlier 2025 archive/member verification and its continuation's documentation-only scope. This job retains that historical statement without treating it as its own independent check.

The candidate-file evidence has these limits:

| Candidate | What the permitted sources establish about ED1 columns |
|---|---|
| Raw `pppub23.csv` through `pppub26.csv` | The corresponding dictionaries declare every person variable in §3.2. They do not verify actual member headers; that remains a loader preflight. Household variables require the same archive's household member. Census describes each CSV download as including replicate weights. ED1 selects separate ASCII archives (§13.1). |
| `census_cps_2022.h5`, `census_cps_2023.h5` | `ed_microcosm_us-asec-census-person-columns.md:17–26,67–83,109` requires `PERIDNUM`, `PH_SEQ`, `P_SEQ`, `A_LINENO`, `A_AGE` for restoration and reports that these files lack `A_ENRLW` before restoration. The pool code names `A_SEX`, `PEPAR1`, `PEPAR2` in relationship reconstruction (`asec_pool.py:444–463`). These references do not prove release-wide coverage. |
| `census_cps_2024.h5`, `census_cps_2025.h5` | The same note (lines 17–26, 67–83 and 109) says they carry the reviewed enrollment column `A_ENRLW`; the same key checks apply. It supplies no complete header proving `A_HGA`, `PEPAR1TYP`, `PEPAR2TYP`, `PEHSPNON`, `PRDTHSP`, `PRDTRACE`, `A_HSCOL`, `MARSUPWT`, `PPPOS` or the household/replicate columns needed here for each file. |
| A later Microcosm frame | `sources.yaml:2310–2350` declares `parent_1_id`, `parent_2_id` from co-resident pointers and school-status outputs. It does not establish exported attainment. `FRAME_ATTRIBUTE_MISSING` continues. |

**[frozen here]** Treat every unproved candidate column as unproved, not absent. The raw route avoids depending on restoration, household-derived person weights (`asec_pool.py:281–282,430–440`) or an unverified frame schema. Those lines map household `HSUP_WGT` to person rows; lines 416–427 check constancy within household. ED1 instead reads individual `MARSUPWT`. It uses the public sources Microcosm pins without running any Microcosm code. No processed-file download enters the primary build.

### 3.2 Per-year dictionary contract

**[frozen for ASEC 2025]** S0.1 §4.2 supplies the 2025 definitions. **[frozen here]** Independent reads of the four supplied per-year dictionaries confirm the following code contract. `All` means the dictionary prints “All Persons”; `HH` means “All Households”. This describes item universes, not ED1's narrower population (§4). Blank, noninteger and undocumented codes never acquire a valid category through coercion.

| Variable | Code list or exact representation; item universe | 2023 printed page | 2024 printed page | 2025 printed page | 2026 PDF page (no printed page label) |
|---|---|---|---|---|---|
| `A_HGA` | 0 children; 31 less than first grade; 32 grades 1–4; 33 grades 5–6; 34 grades 7–8; 35 grade 9; 36 grade 10; 37 grade 11; 38 grade 12 without diploma; 39 diploma/equivalent; 40 college without degree; 41 vocational associate; 42 academic associate; 43 bachelor; 44 master; 45 professional; 46 doctorate; All | 6C-3 | 6C-3 | 6C-3 | 28 (codes continue in the other column) |
| `A_AGE` | 0–79 single ages; 80 denotes 80–84; 85 denotes 85+; All | 6C-2 | 6C-2 | 6C-2 | 28 |
| `A_SEX` | 1 male, 2 female; All | 6C-3 | 6C-3 | 6C-3 | 26–27 |
| `PRDTRACE` | 1–26; full list immediately below; All | 6C-7 | 6C-7 | 6C-7 | 30 (list continues in the other column) |
| `PEHSPNON` | 1 yes Hispanic/Spanish/Latino, 2 no; All | 6C-6 | 6C-6 | 6C-6 | 27 |
| `PRDTHSP` | 0 NIU; 1 Mexican, 2 Puerto Rican, 3 Cuban, 4 Dominican, 5 Salvadoran, 6 Central American excluding Salvadoran, 7 South American, 8 other Hispanic; `PEHSPNON=1` | 6C-7 | 6C-7 | 6C-7 | 27 |
| `PEPAR1`, `PEPAR2` | −1 no parent present; 1–16 roster line; All | 6C-1 | 6C-1 | 6C-1 | 25 |
| `PEPAR1TYP`, `PEPAR2TYP` | −1 absent, 1 biological, 2 step, 3 adopted; All | 6C-6 | 6C-6 | 6C-6 | 31 |
| `PH_SEQ` | Household sequence, fixed-width five digits; earlier dictionaries list 00001–99999; 2026 prints range 00000:99999 without a separate value list; All | 6C-1 | 6C-1 | 6C-1 | 25 |
| `A_LINENO` | 01–16 roster line; All | 6C-1 | 6C-1 | 6C-1 | 25 |
| `PERIDNUM` | Exact 22-digit unique person identifier, string; All | 6C-1 | 6C-1 | 6C-1 | 25 |
| `MARSUPWT` | ASEC final person weight, two implied decimals; nonnegative full-sample weight; All | 6C-2 | 6C-2 | 6C-2 | 26 |
| `A_ENRLW` | 0 NIU/children/Armed Forces, 1 yes, 2 no; age 16–54 | 6C-2 | 6C-2 | 6C-2 | 27–28 |
| `A_HSCOL` | 0 NIU/children/Armed Forces, 1 high school, 2 college/university; `A_ENRLW=1` | 6C-3 | 6C-3 | 6C-3 | 26 |
| `PPPOS` | 41–56 person position; All; replicate match key with household sequence | 6C-1 | 6C-1 | 6C-1 | 25 |
| `PF_SEQ`, `PHF_SEQ` | Family pointer 00–16; own-family pointer 01–16; All; related subfamilies may point to primary family | 6C-1 | 6C-1 | 6C-1 | 25 |
| `A_FAMNUM` | 00 not a family member, 01 primary family, 02–19 subfamily; All; auxiliary nesting diagnostic only | 6C-1 | 6C-1 | 6C-1 | 25 (range; only 00 receives an explicit value label) |
| `H_SEQ` | Five-digit household sequence, 00001–99999; HH; join to `PH_SEQ` within year | 6A-1 | 6A-1 | 6A-1 | 2 |
| `H_IDNUM` | Exact 20-character household ID, first 20 characters of `PERIDNUM`; HH | 6A-1 | 6A-1 | 6A-1 | 2 |
| `H_HHTYPE` | 1 interview, 2 type A noninterview, 3 type B/C noninterview; HH | 6A-2 | 6A-2 | 6A-2 | 3 |
| `HHSTATUS` | 0 NIU (group quarters), 1 primary family, 2 nonfamily alone, 3 nonfamily with nonrelatives; printed universe `H_TYPE=1–8` | 6A-3 | 6A-3 | 6A-3 | 3 |
| `H_MIS` | 1–8 month in sample; HH; panel sensitivity only | 6A-2 | 6A-2 | 6A-2 | 3 |

`PRDTRACE`'s identical lists in the four dictionaries are: 01 White only; 02 Black only; 03 American Indian/Alaskan Native only (AI); 04 Asian only; 05 Hawaiian/Pacific Islander only (HP); 06 White–Black; 07 White–AI; 08 White–Asian; 09 White–HP; 10 Black–AI; 11 Black–Asian; 12 Black–HP; 13 AI–Asian; 14 AI–HP; 15 Asian–HP; 16 White–Black–AI; 17 White–Black–Asian; 18 White–Black–HP; 19 White–AI–Asian; 20 White–AI–HP; 21 White–Asian–HP; 22 Black–AI–Asian; 23 White–Black–AI–Asian; 24 White–AI–Asian–HP; 25 other three-race combinations; 26 other four/five-race combinations.

**[frozen here]** No selected year's code list changes the five attainment categories or the race crosswalk. The 2026 dictionary rearranges entries, removes printed `6A/6C` footers and abbreviates several value lists; its ranges retain the same needed domains except the explicitly noted `PH_SEQ` presentation. Read PDF pages as one-based counts of the conversion's form feeds, including its title page. Treat a 2026 zero household sequence as invalid for joins, never as a common household. Census's `2025_march_User-Note.pdf`, p. 1, warns that 2025 household column positions in the dictionary do not match the file, while permitting review of values/descriptions. This record uses those definitions only. The ASCII-position layouts do not authorize parsing CSV by position. The fit runner checks CSV headers and types before use. No claim here covers variables outside this table.

The captured `cps-asec.YYYY.html` pages describe the CSV download as including replicate weights (2023 lines 2786–2787, 2024 line 2787, 2025 line 2796 and 2026 line 2787). This record leaves the packaged member layout unverified. ED1 selects the separately listed ASCII ZIPs (respectively lines 2986, 2988, 3016 and 2988) to pin a distinct weight input and check its decoding and full-weight match independently.

The replicate instructions for all four selected years have identical text-conversion SHA-256 (§16). Their File Creation section names `PWWGT0`–`PWWGT160` (four implied decimals), `H_SEQ` (five digits), and `PPPOS` (two digits); the merge section matches replicate `H_SEQ` to person `PH_SEQ`, qualified by survey year. `PWWGT0` must equal the correctly scaled `MARSUPWT` after the join. Those weights carry no attainment codes.

### 3.3 Calendar coverage

**[frozen here]** Define the age-cohort proxy `c=t−a`, where `t` is survey year and `a` is interview age. Its observed age set is `{2023−c,2024−c,2025−c,2026−c} ∩ {16,…,35}`. The table contains calendar arithmetic only; it neither counts persons nor asserts support in any cell.

| Cohort proxy | Single ages the pool can observe |
|---|---|
| 1988 | 35 |
| 1989 | 34, 35 |
| 1990 | 33, 34, 35 |
| 1991 | 32, 33, 34, 35 |
| 1992 | 31, 32, 33, 34 |
| 1993 | 30, 31, 32, 33 |
| 1994 | 29, 30, 31, 32 |
| 1995 | 28, 29, 30, 31 |
| 1996 | 27, 28, 29, 30 |
| 1997 | 26, 27, 28, 29 |
| 1998 | 25, 26, 27, 28 |
| 1999 | 24, 25, 26, 27 |
| 2000 | 23, 24, 25, 26 |
| 2001 | 22, 23, 24, 25 |
| 2002 | 21, 22, 23, 24 |
| 2003 | 20, 21, 22, 23 |
| 2004 | 19, 20, 21, 22 |
| 2005 | 18, 19, 20, 21 |
| 2006 | 17, 18, 19, 20 |
| 2007 | 16, 17, 18, 19 |
| 2008 | 16, 17, 18 |
| 2009 | 16, 17 |
| 2010 | 16 |

There are 23 cohort proxies and 80 observed age/cohort pairs (4 years × 20 ages). No cohort spans the whole age range. Section 6 therefore borrows a common age profile across cohorts under an explicit restriction; four adjacent cross-sections cannot identify unrestricted age-by-cohort paths. Years 2005–2022 remain unselected, even though the documentation manifest lists them and the archive-hash inventory covers 2019–2022. They supply no fit input or training target.

### 3.4 Dates and the ED2 partition

**[frozen here]** Demographics refer to interview; income refers to the previous calendar year and does not define attainment time. The four `cpsmarYY` overviews describe the ASEC's February–April supplement expansion and label the survey March. A `H_MONTH=March` label cannot establish that every supplement interview happened in March. Exact fieldwork day ranges and first public raw-release dates remain open. The dataset pages link the raw archives and instructions; their last-revised metadata supplies neither fact. No ZIP timestamp serves as release evidence.

| Survey | Attainment reference and interview window supported here | Income reference | First raw availability | Settling source and dependency |
|---|---|---|---|---|
| 2023 | Interview in 2023; February–April collection description, `cpsmar23.pdf`, overview pp. 2-1–2-2 | 2022 | Open | Census's dated original microdata release notice and fieldwork calendar for survey 2023 |
| 2024 | Interview in 2024; same collection description, `cpsmar24.pdf`, pp. 2-1–2-2 | 2023 | Open | Corresponding survey-2024 notice/calendar |
| 2025 | Interview in 2025; same collection description, `cpsmar25.pdf`, pp. 2-1–2-2 | 2024 | Open | Corresponding survey-2025 notice/calendar |
| 2026 | Interview in 2026; same collection description, `cpsmar26.pdf`, pp. 2-1–2-2 | 2025 | Open | Corresponding survey-2026 notice/calendar |

Known dataset-page URLs are `https://www.census.gov/data/datasets/time-series/demo/cps/cps-asec.YYYY.html`, for each selected year. This job fetched nothing. `I/census-docs-missing.tsv` has a header only: no failed fetch appears there. That does not prove the collection contains the missing release notices. The lane retrieved the documents and archive-hash evidence on 2026-11-06; that gives a latest-known access date, not first availability.

**[frozen here]** Freeze the information cutoff at **2026-11-06 23:59:59 UTC** and forbid later training releases or covariates. The exact historical availability audit remains open and blocks any claim that these bytes supported an earlier origin. It also blocks real fitting until a documentation-only amendment supplies the four missing date pairs. Use no later target to resolve a training choice.

**[frozen here]** Recompute S0.1 §5.2's partition: the latest training survey is 2026, so CPS 2027 is the earliest later survey. A prospective ED2 origin must occur after this cutoff and use a checked frame whose attributes meet that origin's availability rule. An ACS reference year before that origin supplies no prospective prediction, regardless of publication date. No ACS target value enters this record. If ED2 uses annual origin label F=2026, the all-member informativeness rule in S0.1 §5.4 yields target years at least 2031 for ages 25–29 and 2036 for ages 30–34; if its actual origin moves, ED2 recomputes `T≥F+5` and `T≥F+10`. Neither future release earns unused status here. ED2 must register exact dates, calibration overlap, exposure and the source-ranking resolution that S0.1 §5.3 leaves open.

## 4. Population and universe

**[frozen here]** Each training table includes interview ages 16–35 inclusive, `H_HHTYPE=1`, `HHSTATUS∈{1,2,3}`, a unique within-year household join and a finite positive `MARSUPWT`. Keep a separate exclusion ledger before attainment tabulation. Zero-weight persons contribute neither weight nor the precision denominator; retain their exclusion reason. Invalid/negative full-sample weights and unresolved household joins stop extraction rather than silently discarding rows. Parent resolution may read other ages within the same household; those persons do not enter the child's training denominator solely because of that read.

The printed CPS universe is the civilian noninstitutional population in housing units plus Armed Forces members off post or with families on post when at least one civilian adult shares the household (`cpsmar25.pdf`, universe description p. 1-1; overviews pp. 2-1–2-2; matching text in the other selected years). ED1 narrows this to household records: `HHSTATUS=0` excludes all group quarters, institutional and noninstitutional, including any sample records the file structure can represent. Institutional residents already fall outside the stated survey universe. Keep eligible Armed Forces household members; do not substitute labor-force universes or treat enrollment's Armed Forces zero as missing attainment. This restriction fixes a household estimand, not the full published CPS-table universe.

**[frozen]** Survey year minus interview age gives an age-defined cohort proxy (S0.1 §4.2). **[frozen here]** Do not shift it to January 1. For a given interview date in year t, actual birth year can equal c or c−1: someone whose birthday has not yet occurred belongs to c−1. Thus displacement reaches one calendar year; no date of birth or inferred birthday enters the primary. The cohort parameter carries that proxy meaning throughout fitting and projection. An invented-date fixture tests both birthday cases.

**[frozen here]** ED2 must match this household restriction, age convention and the eligible Armed Forces residence rule before scoring any primary cell. ACS household membership alone does not prove that match (S0.1 §5.4). The exact ACS-to-CPS residence/Armed Forces mapping stays open; a definitions-only ED2 audit must name the target variables and codes and show the match. If it cannot, no unmatched primary ED2 cell runs. A published full-universe table remains a separately registered sensitivity; it cannot replace the primary. No ACS value enters this choice.

## 5. Categories and crosswalks

### 5.1 Attainment and SM

**[frozen here]** Confirm S0.1 §4.3's proposed five ordered states, indexed 0–4. Each year's `A_HGA` codes map as follows:

| ED state | `A_HGA` | SM `sm_education` |
|---|---|---|
| `less_than_high_school` (0) | 31–38 | `less_than_high_school` |
| `high_school` (1) | 39 | `high_school` |
| `some_college_associate` (2) | 40–42 | `some_college` |
| `bachelor` (3) | 43 | `college` |
| `graduate_professional` (4) | 44–46 | `college` |
| `unclassified` (diagnostic, outside the five ordered states) | 0, blank/null, malformed, or any undocumented code | `unclassified` |

**[frozen here]** Distinguish unclassified reasons `children_code_in_training_age`, `missing`, `malformed`, `undocumented_code`, and downstream `starting_attainment_missing`. Never order `unclassified` or turn it into state 0 or SM's reference. Preserve Census's valid edited attainment values; this primary makes no attempt to recover pre-edit answers. Report classified weight, unclassified weight and reason totals under §11, without placing any real-data values in this freeze record. The five shares conditional on classified attainment sum to one; the separate full-universe diagnostic partition includes unclassified. Section 8 also uses worst-case missing-value bounds, so dropping missing values cannot make a pass.

**[frozen here]** Enrollment (`A_ENRLW`, `A_HSCOL`) enters diagnostic partitions only, never the state definition, fit parameterization, denominator exclusion or transition eligibility. Enrolled degree holders keep their completed attainment. A blank enrollment item changes no attainment classification. This avoids imposing a completion rule on an enrollment measure. The fit runner may compute the prescribed diagnostics only after the dependency stops clear, and applies the same suppression rule.

**[frozen here]** The SM fold follows the supplied #595 schema at head `65dc59fc79c2865cff0df0b31101abd260cc21d8`, §8.1–8.3. ED preserves five states while SM combines the top two. SM2's reference population holds under-25 education at `high_school` with `reference_below_25`; that is a reference-population convention, not permission to overwrite a projected person's ED attainment. Any mortality use of classified under-25 education needs SM's own registration under that schema. GR receives ED's five states and its own explicit crosswalk; this record changes no GR source definition. SM2 §8.3 (lines 100–106 of both copies) requires projections to refuse until the frame supplies all three dimensions and a registration names the unclassified rule. Under-25 classification on education or earnings needs its own registration for SM use. ED1 cannot import the reference-population convention or SM3's rule into a projection.

**[frozen here]** Before outcomes the fit job records the merged SM2 commit, file blob and §8 SHA-256. Compare each new §8 against the last reviewed copy and this contract. Review the ordered names, columns, categories, references, unclassified strings and reason fields. Compare definitions and assignments for every copied code, including missing and ambiguous inputs, education cut points and fold, Hispanic priority and single versus mixed race. Check applicable rules by use, including refusal, registration, reference-population exceptions and projected under-25 treatment. Equal strings alone cannot certify compatibility. Exercise the mappings and use decisions on exhaustive code fixtures and boundary cases. A changed definition, assignment or use, missing comparison or unresolved difference stops work before outcomes for review and amendment.

For wording alone, log both hashes and the editorial diff. No ED1 amendment follows. For changes to external source metadata or instructions, also record the changed evidence, affected source and why the ED1 inputs, definitions and permissions still agree. Require reviewer confirmation before proceeding. These rules apply again at every revision.

The supplied copy at `386984371eb501692af153948ea9c35d56591b3c` is compatible with `65dc59fc` (§16). Only lines 35–47 differ. SM2 reports checking 2020 experimental ACS codes and specifies experimental weights, retaining its AGEP and SSP checks. Those changes concern SM2's ACS inputs. ED1 uses CPS, and the category tables, crosswalk assignments and §8.3 rules agree. The copy at `b90286f78d9dbfdc783d005c9102120a272692d8` is compatible too. It changes SM2's citation and its instructions for a missing 2020 input, again only for SM2's external sources. Review r2 confirmed these three comparisons (§16.9).

The copy at `31c505c01bcb8308e4cd7598282989bba94cf7ac` (§8 SHA-256 `8e3412309ba48775b7dda7530cac78d660615a39ce7a5e116c03756843b1703b`) is compatible with `b90286f7` as well. Three passages differ. Two restate what SM1 reads and how it preserves each cell's expected deaths. The third widens SM2's rule for a mismatched 2020 ACS file from five fields to every field in its §6.2 list. No name, column, category, reference, unclassified string, crosswalk row or use rule moved. The lane session made this comparison after review r2, so no reviewer has confirmed it yet. All four check the copies only and leave the merged comparison mandatory.

### 5.2 Race and Hispanic origin

**[frozen here]** Resolve S0.1 §4.2's unbracketed proposal with Hispanic priority: `PEHSPNON=1` maps to `hispanic` whatever the race code holds, valid, missing or invalid; `PEHSPNON=2` and `PRDTRACE=1` maps to `white_non_hispanic`; `PEHSPNON=2` and `PRDTRACE=2` maps to `black_non_hispanic`; `PEHSPNON=2` and `PRDTRACE=3–26` maps to `other_non_hispanic`. Missing/invalid Hispanic status yields `unclassified`; with non-Hispanic status, missing/invalid race does likewise. A Hispanic record with missing or invalid race keeps Hispanic classification and carries a race-item diagnostic that says which. `PRDTHSP` supplies one consistency flag only. The flag reads consistent when `PEHSPNON=1` comes with a detailed code 1–8 or `PEHSPNON=2` with 0, and inconsistent otherwise. `PRDTHSP` supplies nothing else: it never overrides `PEHSPNON`, fills a missing status, or creates a detailed-Hispanic fit interaction. Store `sm_race_hispanic_origin_unclassified_reason` separately.

The selected years have no difference in those code lists. The categories agree with SM2's strings and single-race White/Black rule. The inputs differ: this crosswalk reads CPS `PEHSPNON`/`PRDTRACE`, not ACS `HISP`/`RAC1P` or NHIS `HISPAN_I`/`RACERPI2`; CPS supplies no counterpart to NHIS's ambiguous-origin sensitivity X-R1. In particular do not interpret CPS `PRDTHSP=0` as NHIS origin ambiguity. Mixed White/Black codes enter `other_non_hispanic`, not either single-race group.

### 5.3 Parents and time

**[frozen]** The pointers have universe all persons and impose no maximum child age (S0.1 §4.2, each dictionary's person-match page). **[frozen here]** Resolve `(survey_year,PH_SEQ,PEPARj)` against the unique `(survey_year,PH_SEQ,A_LINENO)`, never across years. Count biological, step and adopted types 1–3 equally. Reject these as structural errors before fitting: a self pointer, a duplicate roster key, a present pointer with an absent or invalid type, an absent pointer with a present type, and a pointer or type outside §3.2's documented codes. Keep absence (pointer −1 and type −1), unresolved positive pointer, and resolved-but-unclassified parent attainment as distinct diagnostic reasons.

If either resolved eligible parent has classified attainment, use the higher of the observed classified states. A second absent/unresolved/unclassified pointer does not erase the observed parent's category; mark partial observation. If neither supplies classified attainment, use the sixth parent category `no_observed_parent_attainment` at every age. Keep the reason breakdown alongside it, including `both_absent`, `unresolved`, `parent_attainment_unclassified` and mixed reasons. Never label that category “low parental education”. Deduplicate pointers to the same parent before taking the maximum.

**[frozen here]** The training covariate means highest *currently observed co-resident* parent attainment, not parental background over a lifetime. Its composition can change with age when parents leave, die or enter the household. The primary treats each context stratum as a synthetic population and assumes its age profile transfers conditional on that context; it does not identify a causal parent effect or model household selection. A projected person stores the category observed at initialization and holds it fixed, even when a parent later leaves. Someone with no observed parent takes the sixth category, without parental imputation. Every entry path requires an admitted starting state and the checks in §12; ED1 does not infer absent-parent attainment. Sensitivity P-dynamic alone refreshes the parent category before each annual transition from the origin roster and contemporaneous parent states, using §5.3 and §7's fixed map. Require an admitted household module to supply those pointers. If unavailable, mark this sensitivity unavailable. Never treat a missing roster as parent absence.

## 6. Transition construction

### 6.1 Candidates and identification

**[frozen here]** The following candidates answer different questions. None turns repeated cross-sections into observed individual schooling histories.

| Candidate | What it identifies and needs | Restrictions and failure modes | Role |
|---|---|---|---|
| C1: additive synthetic cohorts, ordered marginal fit plus quantile coupling | Fits the prescribed age/cohort marginal tables conditional on context; derives a unique *assumed* coupling from those marginals. Needs the four raw years, person weights, context and parent-resolution inputs. | No unrestricted period effect; common age profile across cohorts within a pooled context; monotone attainment; rank-preserving coupling. Migration, deaths, aging into/out of the household universe and changing co-residence can change marginals without schooling transitions. The fit cannot separate those changes. | Primary, specified below |
| C2: CPS rotation-panel transitions | Identifies one-year recorded-state changes among persons who match in consecutive March files and satisfy the sensitivity's eligibility checks. Needs `PERIDNUM`, `H_IDNUM`, `H_MIS`, age, sex and both years' states and origin context. | Housing-unit rotation, attrition and movers select the linked sample; deaths, emigration and entry/exit from the universe have no observed follow-up transition. It does not identify transitions for attriters or the whole population without additional assumptions. Changes in reported attainment can run downward. Three adjacent year-pairs cannot distinguish cohort from period effects. | Sensitivity C2; no substitution for primary |
| C3: period-pooled age profile with no cohort effects | Fits cross-sectional age margins after pooling the four years; needs C1's inputs. Converts adjacent-age fitted marginals by the same coupling. | Assumes every cohort follows the same age profile and period composition changes carry no schooling signal. Migration, death and universe turnover still confound aging. Pooling hides period/cohort variation and parental selection. | Sensitivity C3 (`d=0` in C1) |
| C4: cohort-specific isotonic marginal curves | Fits each cohort's observed ages separately, with jointly ordered, classified-weighted cumulative curves, linear interpolation across missing internal ages and constant endpoints outside them. Needs C1's inputs. | The pool observes at most four ages per cohort; most of each life course comes from the endpoint restriction. Cohort-specific rates outside observed ages stay unidentified. Same migration/death/universe and parent-composition failures as C1. | Sensitivity C4; exposes the cost of C1's borrowing |
| P-dynamic, annual parent refresh | Uses C1's schedule and the admitted household module's origin rosters (§5.3). | Changes in co-residence and parental attainment can change the lookup context. | Sensitivity only |

Census explicitly supports March linking (`cpsmar25.pdf`, pp. 3-1–3-2; corresponding chapters in the other selected years): select first-year `H_MIS=1–4` and next-year `H_MIS=5–8`, pair month-in-sample values separated by four, use `H_IDNUM` for 2019 onward, and use `PERIDNUM` alone as the person identifier from 2005 onward. It warns that rotation and resident/noninterview changes reduce matches from the design's potential overlap. `PH_SEQ/H_SEQ` and roster lines serve within-year joins; never equate them across years. The dictionary's description “unique person identifier” alone would not establish longitudinal validity. TP77, chapter 1-1, describes the four-month/eight-month/four-month rotation.

**[frozen here]** For C2 form separate pairs (2023,2024), (2024,2025) and (2025,2026). Take §4 origins aged 16–34 with valid sex and `H_MIS` 1–4. Log other rotations and age 35 as out of scope. An origin at 35 would leave training, so exclude it from both transition rows and synthetic stays. Keep the origin cohort and context and apply §7's fixed map without further merging. Use the first year's `MARSUPWT` throughout, with no attrition adjustment.

After §8.2 structural checks, assign each eligible origin exactly one disposition, taking the first applicable case. Separate unclassified origin, no exact next-year `PERIDNUM`, wrong rotation (require origin plus four, hence 5–8), sex mismatch, age other than origin plus one, failure of the destination §4 universe (require an interviewed household and positive weight), unclassified destination, then classified match by destination state. A match can't have a different `H_IDNUM`, because §8.2 already requires each `PERIDNUM` to start with its household's `H_IDNUM`. Structural errors, including that mismatch, duplicate identity keys, invalid weights and missing required sex, still stop before matching. Keep weights and support for all dispositions against the entire origin group, split by origin state including unclassified. Never infer why a person failed to return.

For each pair, origin age, cohort, g and classified state i, divide each weighted matched flow i→j by the sum over all five **classified destination states** among matches from that row. Unclassified and unmatched cases contribute only to dispositions. Flag a zero denominator as unsupported, with no matrix row or fill. Keep downward flows in the recorded matrix. For a separate monotone measurement sensitivity transfer each `j<i` flow to i on the same denominator and retain the differences. Apply §11 to both versions. Neither supplies primary transitions.

**[frozen here]** For C4 work separately by (c,g) on §3.3's observed ages. Require §6.2's positive classified W at every such age. Form empirical cumulative targets C_ak by summing the first k+1 classified ratios. Jointly minimize `Σ_a W_a Σ_(k=0)^3 (F_ak−C_ak)² / Σ_a W_a` over free grid values with `0≤F_a0≤F_a1≤F_a2≤F_a3≤1` and each column nonincreasing across successive observed ages. Use §6.2's solve, repair and certificate on those ages, with no d parameters or additive constraint. This loss sums over four cumulative values, not five shares, so its E and y hold four rows for each age: `sqrt(W_a)` times the unit row of F_ak, against `sqrt(W_a) C_ak`. The certificate still bounds the five category shares. Interpolate each cumulative linearly in age between neighboring observed knots. Extend the nearest endpoint constantly through ages 16–35, including a flat curve for a single knot. Clamp outlying cohort proxies to the nearest endpoint cohort. Recheck exact order, difference and couple as in C1. Never interpolate across a refused cell. Apply the same under-16 and age-35 rules.

C1 is primary because it uses the full cross-sectional target information, makes borrowing across the short cohort windows explicit, and avoids claiming panel attrition exchangeability. Its transition probabilities remain unidentified from the survey alone: the coupling, absence of period effects, projected treatment of parent context and survival/migration selection are assumptions. ED1 conformance cannot validate them. C2–C4 and P-dynamic run only as labeled sensitivities, on the same frozen source pool, after the primary dependencies clear; they cannot repair a failed primary or earn ED2 admission.

### 6.2 Fully specified primary

**[frozen here]** Use states 0–4 in §5.1. Every primary transition matrix has support only on `j≥i`, with state 4 absorbing. Unknown attainment lies outside this ordered support and triggers the refusal in §12. Fit observed ages 16–35 inclusive. The annual transition from age 34 into 35 may raise attainment; every transition with origin age at least 35 is identity. An entrant at 16 needs an admitted starting state. For invented-data synthetic cohort reproduction, initialize its distribution at the fitted age-16 marginal. That initialization is not permission to impute starting education on a real frame.

Let `g` denote the context group after §7's collapse by counts of constructed contexts. Before collapse it is the full interaction of sex (two valid codes), race/Hispanic origin (four classified strings plus unclassified) and parent attainment (five states plus no observed attainment). In each g fit the four cumulative probabilities

`F_k(a,c,g) = b_(k,a,g) + d_(k,c,g)`, for `k=0,…,3`, `a=16,…,35`, `c=1988,…,2010`.

Set `d_(k,1988,g)=0`. Use every remaining cohort indicator and every age indicator, separately for each threshold and context. Thus all age×context and cohort×context interactions enter, but no age×cohort interaction and no period term enters. Sex, race and parent interactions enter through g; a collapsed dimension has equal coefficients for all of its original labels. For every combination in the complete age/cohort/context grid impose `0≤F_0≤F_1≤F_2≤F_3≤1` and `F_k(a+1,c,g)≤F_k(a,c,g)`. Obtain the five marginal probabilities as successive differences of `(0,F_0,F_1,F_2,F_3,1)`.

This is a restricted additive probability model, not an ordered-logit fit and not an unrestricted birth-cohort schedule. Each uncollapsed context has 4×(20+22)=168 free coefficients. For a cohort unobserved at a particular age, evaluate the additive model at that age and cohort; no interpolation choice remains. For c outside 1988–2010, clamp only the cohort effect to the nearest endpoint, retaining the common age profile. Do not extrapolate a cohort slope or use an ED2 target to choose one. New contexts use §7's total collapse map; unsupported sex codes refuse rather than borrow silently. Projected ages younger than 16 retain their admitted initializer's state and take no ED1 schooling draw; ED1 supplies no under-16 transition process.

**[frozen here]** Use individual `MARSUPWT`, divided by four for pooled person-year estimands. Decode the documented implied decimals explicitly. This scale factor cancels within a ratio and scales every target year equally; do not equalize year sample sizes or substitute household weights. A repeated person contributes once per observed survey interview, not once over the pool. Let `W_v` denote classified-attainment weight in objective cell v after context pooling. Before forming a ratio or checking rank, require finite, strictly positive W_v for **every** calendar-supported (age, cohort, g) cell. A zero classified denominator triggers `WEAK_POWER_OR_VACUITY` because the conditional target lacks support even if the eligible interviews pass §7, the reporting margin has support and the remaining graph has full rank. Do not drop, zero-weight or repool that cell. For positive W_v let `p_vk` denote its classified-attainment ratio. Minimize

`Q = Σ_v [W_v / Σ_u W_u] Σ_(k=0)^4 (q_vk − p_vk)^2`

subject to the stated linear constraints. The objective uses all observed age/cohort/context training cells, not just the reporting margins. Leave unclassified attainment out of the conditional point target, retain its full-universe weight and reasons, and apply §8's missing-value veto. Include unclassified race as a context level; include the no-observed-parent category. Missing sex stops, because neither registered sex margin represents it.

Freeze build versions `education_ed1_v1`, Python 3.12.7, NumPy 2.1.3 and SciPy 1.14.1 for the later fit environment. This record selects these implementation pins without claiming that this job installed them. If the fit environment cannot install them, stop before data and amend the pin through review. The objective and the constraints separate by g, so solve and certify each g alone, with W normalized to sum to one over that g's cells. This leaves the minimizer unchanged. Use canonical coefficient order `(k,a)` then `(k,c)`, one BLAS thread and float64.

**[frozen here]** **Solve.** Full column rank makes Q strictly convex, so each g has exactly one minimizer. Find it by Lawson and Hanson's reduction of inequality-constrained least squares to nonnegative least squares. Write the unscaled inequalities as `Ax≤r` after eliminating the anchor, where x holds the g's n free coefficients. Order its rows by (age, cohort), each with the lower bound, the three threshold rows and the upper bound, then the age rows by (k, age). The cohort effect cancels in an age row, so list each of those once. For every cell v in (survey year, age) order and then every category k, put `sqrt(W_v)` times the category's coefficient row into E and `sqrt(W_v)` times `p_vk` minus the category's constant term into y, so that `Q=||Ex−y||²`. Take the reduced QR factorization `E=UT`. Set `B=−AT⁻¹` and `c=−r−BUᵀy`. Run `scipy.optimize.nnls` once, with at most 200,000 iterations, on the matrix M that stacks `Bᵀ` over `cᵀ` and the right-hand side `f=(0,…,0,1)`. With its solution w set `s=Mw−f` and `x=T⁻¹(Uᵀy−(s_1,…,s_n)/s_(n+1))`. Refuse a failed run, a nonfinite value or `s_(n+1)=0`.

**[frozen here]** **Repair.** Rounding can leave x outside a binding constraint by a few units of 1e−16, and the transition formula needs exact order. Let x° be the strictly interior point `b_(k,a)=(k+1)/5−(a−16)/200`, d zero. For θ in the order 0, 2^−46, 2^−45, …, 2^−36, compute `x+θ(x°−x)` in float64 and keep the first vector that satisfies every row of `Ax≤r` **exactly**. For that test, and for every later grid sum, comparison, difference and interval, interpret the stored binary64 coefficients as exact rationals. Test the entire grid, including unobserved combinations. Refuse the fit if no θ qualifies. The step keeps the additive model, moves every cumulative probability by less than 2^−35 and uses no input except x. The kept vector alone supplies the schedule for coupling, projection, every conformance check and reporting.

**[frozen here]** **Certificate.** Certify the kept vector x, which holds every row exactly, not the solver's output. Include every row with slack at most 1e−10 in the active set, solely for multiplier estimation. Run `scipy.optimize.nnls` with at most 200,000 iterations on the active rows' transpose against `−∇Q` for nonnegative multipliers λ, setting all others to zero (all zero for an empty set). For the normalized Q set `e=∇Q+Aᵀλ` and `κ=Σ_i λ_i(r−Ax)_i`, taking each slack from the exact check and rounding it once to binary64. Let `H=2EᵀE` and `‖v‖_*=√(vᵀH⁻¹v)`, which the factor T gives without forming `H⁻¹`. Set `ρ=(‖e‖_*+√(‖e‖_*²+4κ))/2`.

For the minimizer x*, convexity gives `(x−x*)ᵀH(x−x*)≤eᵀ(x−x*)+κ`, so a category share with coefficient row ℓ differs from the minimizer's by at most `ρ‖ℓ‖_*`. Require that bound to stay at or below **0.0001**, one fiftieth of the 0.005 tolerance, for every category share on the full grid, including unobserved combinations. The bound covers solver and repair error, not rounding in its own arithmetic. A fixed limit on e would not serve, because poorly conditioned support can turn a small residual into a large share error. The fit needs no second start. Report the largest bound. Refuse any nonfinite value, multiplier failure or share bound above the limit. Never change the solver, the θ sequence or the limit, or add a penalty, after an outcome.

**[frozen here]** **Arithmetic.** Equivalent formulas round differently, which can change θ, the last digits of the kept vector and the bound. So fix the steps. Divide W by its `numpy.sum` in cell order, then take square roots. Form y as `sqrt(W_v) × (p_vk − constant)`, with constants (0,0,0,0,1). Use `numpy.linalg.qr(E, mode='reduced')` and keep the signs it returns. Get B, x and every `‖v‖_*` from triangular solves with T (`scipy.linalg.solve_triangular`), never from an inverse matrix, with `‖v‖_*=‖T⁻ᵀv‖₂/√2`. Leave `atol` at its default in both `nnls` calls. Compute ∇Q as `2Eᵀ(Ex−y)`. Evaluate ρ in binary64, multiply it by the largest `‖ℓ‖_*` and compare that product with 0.0001.

Two programs that follow these steps can still differ in the last digits. Before any real read, commit one implementation as the registered solver, with its file hash and lock file, and take the schedule from its kept vector alone. Any second implementation must agree with it, share by share, within the sum of the two certified bounds.

**[frozen here]** Identification checks precede solving. After the cellwise W_v check, on the observed support, construct the exact 0/1 design matrices after anchoring; column-normalize each to Euclidean norm one. Require full column rank with singular-value ratio exceeding 1e−10 and a connected age/cohort bipartite support graph for every retained context. Check all ages and cohorts have positive classified weight and that each reported critical denominator exists. A rank failure leaves the affected parameters and gate unsupported: no ridge, favorable start, pseudo-inverse choice, outcome-based deletion or later pooling resolves it. Count-only pooling has already ended. The active-constraint tangent-space rank receives an additional diagnostic, not a replacement for unconstrained support rank. The certificate checks the numerical solution, not identification. Even full matrix rank identifies only this restricted marginal model, never its assumed individual coupling or a causal age/cohort/parent effect.

**[frozen here]** Derive the transition from the certified grid's exact marginals without another fit. Partition [0,1) into cumulative-probability half-open intervals `I_i(a)` (left endpoint included) of lengths `q_i(a)`. Set joint mass `J_ij = length(I_i(a) ∩ I_j(a+1))`, and `T_ij=J_ij/q_i(a)` when the row mass is positive. A zero-mass origin row takes identity and carries `zero_origin_support`. Monotone cumulative constraints imply no downward intersection. This quantile coupling preserves rank between two adjacent synthetic margins; its formula, not the cross-sections, supplies the joint distribution. Tests check both row sums and `q(a)T=q(a+1)`. Annual projected draws condition on the person's actual current state and use that row; they do not redraw the marginal independently each year. Hold the projected parent category fixed under §5.3, so the primary path retains a single g for that person's life.

## 7. Cells and pooling

**[frozen here]** The initial fit cell is `(survey_year, interview_age, cohort_proxy, sex, race_hispanic_origin, parent_category)`; `year=age+cohort` makes one coordinate redundant. Counts mean unweighted eligible interviews, not weighted totals or unique persons across years. The extractor first constructs the registered covariates, including observed parental attainment. The pooling step then sees only unweighted counts by context, before it receives any target-person attainment sum or residual. The map therefore reads parental attainment indirectly through counts by context. Include zeros over the complete calendar support and every context label.

1. Start with every context label separate and ages/cohorts separate. Use minimum **100** eligible interviews for support; this is a pooling minimum, not a precision claim.
2. If any calendar/context cell falls short, replace all six parent levels globally by a single parent-all level. Apply this step to the whole pool, never only to a favorable subgroup.
3. If any cell still falls short, replace all five race levels globally by race-all.
4. If any cell still falls short, replace both sexes globally by sex-all for fitting. Retain the original sex variable for mandatory conformance margins.
5. If any age/cohort cell still falls short, return `WEAK_POWER_OR_VACUITY` and no real-data fit. Do not merge ages or cohorts in the primary, delete a cell or choose another source year after outcomes.

The order is parent, race, sex, then refusal. Each step acts globally, so no competing merge or tie remains; labels sort in §5's stated order and the all-level follows them. Count zero as below the minimum. With constructed contexts fixed, the algorithm uses no target attainment, category share, coefficient, residual or parent-link rate. A person's code can nevertheless change another person's parent category and thus the counts and map. The counts cannot guarantee classified support. If §6's denominator or rank check fails, refuse without changing the map. Store a total map from every full context to its final group, the step number and the digest of counts by constructed context and the decision. Use the same map on all resamples and sensitivities; no bootstrap replicate reselects pools. Expand the fitted coefficients back by copying the pooled group's schedule to each mapped full context, carrying the pooled-level label. Equality after collapse expresses a restriction, not empirical evidence of equal effects.

**[frozen here]** The mandatory reporting margin remains `(age,cohort,sex,category)` even when fitting collapses sex. Race and parent enter the fit and suppression diagnostics, but no race/parent attainment-share table forms a primary publication. Publishing an additional fitted training-share margin requires a prospective amendment expanding the critical family and its precision calculation before extraction. Pooling never permits a hidden extra report outside the registered conjunction.

## 8. Conformance procedure

### 8.1 Targets, bounds and family

**[frozen here]** `ED1-Fit-Conformance-v1` evaluates the fixed fitted schedule against its prescribed training margins, never against an unused prediction target. For a mandatory `(a,c,s)` margin v, let `D_v` denote total eligible positive weight, `U_v` unclassified-attainment weight, and `Y_vk` classified weight in state k. The conditional training target is `p_vk=Y_vk/(D_v−U_v)`. Require finite positive D_v and D_v−U_v independently of §6's objective-cell check. Insufficient support triggers `WEAK_POWER_OR_VACUITY`. The model margin `q_vk` averages the C1 fitted category probabilities over exactly the same classified interviews and their original context weights. It does not substitute equal context weights or redraw each interview's starting education.

**[frozen here]** For each cohort c and full context x, look up g(x) once. Start at the certified age-16 vector and multiply by that group's successive annual T matrices through target age a, including intervening ages outside the observed window. Call the result m(a,c,x). For each v use classified interview weight `w_vx` from that **target** age, cohort and original sex, even after sex collapse. Compute `q_vk = Σ_x w_vx m_k(a,c,x)/(D_v−U_v)`. Require the full weight decomposition to reconcile. A path holds x fixed, but the mixture must change with v. Never carry the starting mixture forward.

Also retain the full-universe partition `A_vk=Y_vk/D_v` and `u_v=U_v/D_v`. Its five classified components plus u sum to one. Enrollment diagnostics, reasons, unclassified race and the no-observed-parent category trace to these same denominators; none silently disappears. Parent missingness affects context, not attainment eligibility. Persons with unclassified attainment remain in D, the missingness diagnostic and uncertainty veto even though they supply no conditional p.

**[frozen here]** The critical family is

`C = {(a,c,s,z): a∈{16,…,35}, c∈{1988,…,2010}, a+c∈{2023,…,2026}, s∈{1,2}, z∈{0,1,2,3,4,U}}`.

Its size is **m = 4 survey years × 20 ages × 2 sexes × (5 attainment categories + 1 unclassified diagnostic) = 960**. This contains S0.1's 800 age/cohort/sex/category cells and tightens the proposal by adding 160 missing-attainment components. Race and Hispanic origin and parent category enter the fit, not this primary reporting family. The full interaction family would have 960×5×6=28,800 components before context collapse; no result claims conformance on that family. Pooling by constructed context never deletes a member of C, even when it collapses fit contexts. Unsupported or suppressed critical cells prevent a full pass.

For each v construct simultaneous bounds `[L_vk,R_vk]` for the five A components and `[L_u,R_u]` for u. Use Bonferroni total error 0.05 across C, including both tails. Clip probability bounds to [0,1]. Propagate them conservatively to conditional p:

`P_low = L_vk/(1−L_u)`, `P_high = min(1,R_vk/(1−R_u))`,

with `R_u≥1` giving [0,1]. The unknown full-universe attainment share lies within

`B_vk=[L_vk, min(1,R_vk+R_u)]`.

This outer interval allows every missing attainment value to belong to category k in turn. Correlated missingness or a rare category cannot obtain a pass by exclusion. Do not divide a margin of error by the classified fraction without propagating u. The full partition's bounds cover all derived conditional and missing-value bounds jointly by the union bound.

**[frozen here]** Retain S0.1's **0.005 absolute-share tolerance**, never 0.02. For each classified target define `h_vk=max(p_vk−P_low,P_high−p_vk)` and `tau_vk=min(0.005,h_vk)`. A narrower simultaneous target bound therefore tightens the deterministic requirement to `|q_vk−p_vk|≤tau_vk`. It does not widen 0.005 when the bound is broad. Require the entire missing-value/sampling interval B_vk, enlarged by any certified simulation-error bound e, to lie within `[q_vk−tau_vk,q_vk+tau_vk]`. The pass reads the unrounded q, target, outer bounds and effective tolerance, never a rounded displayed gap. When h is zero, deterministic equality alone supplies no sampling certificate; the variance checks below still apply.

With no missing values, zero simulation error and an interior symmetric target interval `[p−h,p+h]`, containment requires `|q−p| + h ≤ min(0.005,h)`. A pass requires **q exactly equal to p** and `h≤0.005`. A smaller positive h still leaves no room for a nonzero gap. This necessary condition sets aside §8.2's separate refusal for boundary components or zero variance, including the zero missingness component. Changing this test requires a prospective, reviewed amendment (§15).

### 8.2 Survey design and simulation error

**[frozen here]** Census publishes public replicate-weight instructions and links for every selected year 2023–2026 (the four dataset pages and the identical instruction texts in §16). Their file-creation and merge sections supply 160 replicate weights, full weight and within-year match keys. Their variance example gives `V=(4/160)Σ_r(theta_r−theta_0)^2`, Fay adjustment 0.5, and warns that replicate weights can be negative and serve variance estimation, not independent point estimates. Their construction section distinguishes successive-difference replication in self-representing strata from modified half-sample replication in nonself-representing strata, and repeats the weighting adjustments including family equalization. Do not replace that design by an independent-person or independent-household bootstrap.

A later authorized runner joins replicate keys `(survey_year,H_SEQ,PPPOS)` to `(survey_year,PH_SEQ,PPPOS)`, verifies one-to-one coverage and `PWWGT0=MARSUPWT` after decoding, and computes all six ratio components from each replicate. It retains whole household/family records and parent-linked rows in every replicate. Apply the following structural checks to the full roster before applying training filters (§3.2, person-match pages 6C-1 and 2026 PDF p. 25).

- Require exactly one household match on H=(year,PH_SEQ) to (year,H_SEQ). Check that the first 20 characters of each `PERIDNUM` match that household's `H_IDNUM`. Require unique (year,PERIDNUM), (H,A_LINENO) and (H,PPPOS) keys and valid §3.2 domains for the structural fields PH_SEQ, H_SEQ, H_IDNUM, PERIDNUM, A_LINENO, PPPOS, PHF_SEQ, PF_SEQ and A_FAMNUM.
- For `A_FAMNUM=00` use (H,nonfamily,A_LINENO) as a singleton diagnostic key and require exactly one member. For all others use (H,family,PHF_SEQ). Require each such own-family key to map to one PF_SEQ within H. Allow different own families to share a primary pointer. Treat PF_SEQ=00 as a code, never as a shared cluster. Do not require the two pointers to agree or equate Basic CPS family numbers to them.
- Reconcile member keys to the original roster and household join, requiring exactly one assignment per person, disjoint groups exhausting each H and no edge to a different H. These checks test roster consistency only, without claiming that a family file confirms pointer destinations. Keep the whole household together even for singleton diagnostics. Any bad key, failed join, conflicting assignment or nesting failure stops extraction under `SOURCE_UNAVAILABLE`. Never fall back to independent people.

Across years, use `H_IDNUM` and matched `PERIDNUM` edges for overlap diagnostics and §6's C2 checks. The permitted instructions do not establish that replicate index r has a synchronized pooled-year design across all four releases. Never align equal index numbers by assumption or resample each year independently. Each mandatory margin here belongs to a single survey year (`t=a+c`), so its Census design replicate variance suffices marginally; Bonferroni needs no independence between years or cells.

**[frozen here]** The sole pooled survey diagnostic is the four-year ratio of eligible weight with `no_observed_parent_attainment` to all eligible weight, over all training ages and contexts including unclassified attainment. Count interviews with §6's common weight scaling. On original keys sum the §13 partition by year t to numerator N_t and denominator D_t, retaining both full and replicate pairs. For `D=Σ_t D_t` and `θ=Σ_t N_t/D`, compute

`z_tr = [(N_tr−N_t)−θ(D_tr−D_t)]/D`, `V_t=(4/160)Σ_r z_tr²`, `V_pool=(Σ_t sqrt(V_t))²`.

Apply the same scale to full and replicate totals. Cauchy–Schwarz bounds the linearized variance for arbitrary overlap covariance. Missing inputs or failed variance checks make the diagnostic inconclusive. Never pool other survey estimates across years here. Keep parent absence reasons, unresolved and partial links, unclassified attainment and race reasons, enrollment, code and exclusion diagnostics by year only. Keep overlap, C2 dispositions, raw and monotone rows and downward discrepancies by year-pair only, as descriptive diagnostics without pooled estimates or design-based uncertainty claims. C1, C3 and C4 can pool inputs to construct schedules. No pooled diagnostic, fitted-parameter variance or joint resampling claim supplies admission. Joint resampling requires documented synchronized factors or an audited design-specific procedure.

**[frozen here]** A variance estimate from 160 design replicates does not resolve the Bonferroni tail probability `0.05/(2×960)=0.0000260416667`: even a hypothetical 160-draw empirical tail has resolution about `1/161=0.00621118`, and these replicates are design contrasts, not independent bootstrap draws. Use them for variance, never as tail quantiles. The prespecified planning interval uses normal quantile `z=Phi^−1(1−0.05/(2m))` times the design replicate standard error. It is an *asymptotic design-based candidate*, not an established finite-sample simultaneous coverage guarantee for sparse CPS cells. A zero replicate variance, boundary/zero category, nonpositive replicate denominator, nonfinite ratio, unsupported design approximation or lack of a design-specific coverage justification returns inconclusive. A simple binomial interval, extra independent household draws or more projection seeds cannot certify the CPS tail. Section 8.4 stops empirical execution before this becomes an outcome-driven choice. A documentation-only coverage resolution must precede any future real fit, even if Max resolves the estimand question in §15.

**[frozen here]** The primary analytic q has zero simulation error and uses zero simulation replicates. For the separate path cross-check take **R=32,000,000 independent whole-projection replicates**, indices 0 through R−1. In each replicate simulate one path per (c,x), using a stable zero-based ordinal in lexicographic (c,x) order over the full grid (ascending cohort, then §7 label order), period zero for the age-16 draw and period a−16 on arrival at each later age a (§12). Replace m by its state indicators in the same target mixture, then average those weighted shares across replicates. Copy the unclassified diagnostic from the source partition and check it exactly, with no schooling draw for U. Each replicate share lies in [0,1]. Conditional on the schedule and fixed inputs, Hoeffding with budget 0.01 and Bonferroni over 960 components gives

`e=sqrt(log(2×960/0.01)/(2R))=0.000435984 < 0.0005`.

The minimum R for the nominal 0.0005 ceiling is 24,330,502. Use the unrounded e. Require **e < tau_vk/10** separately for every draw-based share. Failure of this precision check makes the comparison inconclusive, even if e clears the nominal ceiling. With adequate precision, require the absolute difference between the replicate mean and analytic q to be at most e for every classified component. An excess or a mismatched U fails the cross-check. Return inconclusive if any required component, diagnostic, bound or replicate is missing or if a positive-weight path cannot run. Check the full family and record every failure. Do not replace a missing component, renormalize survivors, change R or select seeds. This check never replaces analytic conformance or supplies survey precision. Admission always needs the registered R. Tests use §13's small grid instead, because this one can take 883 billion draws (R replicates, 23 cohorts, 60 contexts and 20 ages).

For any sensitivity using draws, apply the same R, comparison with its own analytic counterpart, separate simultaneous budget per sensitivity over at most 960 shares, and strict one-tenth rule using each share's own effective tolerance. A share without a corresponding tolerance or analytic comparator cannot support a draw-based report. Use direct calculations for panel diagnostics. No sensitivity clears a primary veto.

### 8.3 Pass, fail and inconclusive

**[frozen here]** A pass requires all source, date, universe, schema, support/rank, optimizer and disclosure checks; every deterministic inequality; every outer-interval containment; the §8.2 path check and componentwise Monte Carlo veto for reported draws; every §9 property and required differential/regression check; and a design-specific precision justification. Require all 960 components and all 800 classified-share containments. Fit-only race/parent contexts earn no additional conformance claim.

A deterministic gap exceeding its effective tolerance, a required invariant/regression failure or an outer interval wholly outside the allowed interval fails. A missing/unsupported component, a bound too wide to decide, a partial overlap, inadequate support or an unavailable coverage justification is inconclusive and admits nothing. Retain failed and inconclusive cells privately. Each attempt carries one public status, chosen in this order. It is **failed** if any check establishes a violation: a deterministic gap above its effective tolerance, an outer interval wholly outside the allowed one, a broken invariant or regression, or an excess or mismatched U in the path check. Otherwise it is **inconclusive** if any check is missing, unsupported or undecided, or if §6.2 refuses the solve, repair or certificate. Otherwise it passes. An established violation therefore outranks a partial overlap or a missing component in the same attempt. Keep every reason in the private record. The lane must publish a disclosure-safe abort manifest for every failed or inconclusive attempt (§11, design lines 541 and 915). No alternative, additional seed, source substitution, post-outcome merge or tolerance relief changes that status. The fitting pool is not an ED1 holdout; “training reproduction” remains the only scientific label.

### 8.4 Precision before data and immediate rescoping

**[frozen here]** The following arithmetic uses a worst-case planning share of **one half**, not an attainment estimate. Assume independent effective observations and approximate normal bounds for planning only. Let n_eff be a cell's effective size, tau=0.005 and z the Bonferroni quantile. A target half-width no larger than tau requires

`n_eff ≥ (z² × 0.25)/(0.005²)`.

For planning only, consider a **fixed-width alternative** with tolerance 0.005 even when h falls below 0.005. For a fixed correct model margin, no missingness and zero true discrepancy, a union-bound normal calculation for 0.90 conjunction power under that alternative gives

`n_eff ≥ 0.25 × [z + Phi^−1(1−0.10/(2m))]² / 0.005²`.

That calculation does **not** apply to the registered conjunction. With no missingness and interior symmetric bounds, even the analytic comparison needs `|q−p| + h ≤ min(0.005,h)`, hence exact agreement. The table supplies no power estimate for ED1. The separate width screen below suffices to stop execution. Any change requires a prospective, reviewed amendment (§15).

| Planning family | z | n_eff for half-width 0.005 | n_eff for half-width 0.0045 | n_eff for 0.90 power under fixed-width alternative only (normal approximation) |
|---|---:|---:|---:|---:|
| Primary 960 (includes missingness) | 4.046076 | 163,708 | 202,108 | 628,334 |
| S0.1's 800 classified components alone | 4.003168 | 160,254 | 197,844 | 614,543 |
| Hypothetical all-age/all-cohort, sex-only, five-category family 10 | 2.807034 | 78,795 | 97,278 | 289,753 |
| Hypothetical single aggregate, five-category family 5 | 2.575829 | 66,349 | 81,913 | 240,314 |

**[frozen here]** Use **invented planning design effects 1, 2 and 4**; this job measures no CPS education design effect. For the primary half-width threshold their respective raw-interview requirements per margin are 163,708; 327,416; 654,832. For the fixed-width alternative's planning threshold only they are 628,334; 1,256,668; 2,513,336. Do not import the script's ED2 power output as evidence for ED1.

Census's four technical-documentation abstracts, each p. 1-1, print all-age person-file sizes of **146,133 (2023), 144,265 (2024), 142,125 (2025), 134,729 (2026)**. These are documentation sample-size statements, not counts computed from files and not attainment denominators. Their sum is **567,252** interviews of all ages. Even assigning all of them to the 160 required age/cohort/sex margins gives an average ceiling of **3,545.325**, whereas simultaneous worst-case half-width planning needs **26,193,280 effective interviews** across those margins even at invented design effect 1. The fixed-width alternative's 0.90-power planning total alone would reach **100,533,440**. The actual age-16–35 subset cannot exceed the documented all-age total. The overviews also describe about 95,000 ASEC sampled households per year; four such nominal samples do not supply independent repeated interviews or certify any ED1 cell. No attainment figure enters this comparison.

**[frozen here]** The full family fails this prespecified worst-case feasibility screen before any real data. **Rescope the next authorized build to invented-data construction and conformance tests only; do not execute a real ED1 fit or claim empirical admission from this freeze.** This tightens execution scope and retains all original consequences. The primary empirical specification and its 960-component conjunction remain fixed as a blocked specification, not a runnable gate.

Merely removing cohort, sex or age margins changes what ED2 could inherit. Even the hypothetical five-component aggregate would certify no age/cohort transition profile, and documentation provides no eligible-subset or design-effect certificate even for the fixed-width planning alternative. Therefore this record does not adopt aggregate-only conformance as a fallback. Section 15 asks Max for the principle governing finite-training-table conformance versus population-share uncertainty; it recommends a prospective amendment rather than a vacuous aggregate gate. Until that amendment, date completion and a design-specific coverage resolution, no real-data extraction or fitting starts. Missing files/dates never change primary status. This record makes the incompatibility reviewable before spending any outcome.

## 9. Invariants

**[frozen]** The first four rows retain design §6 (lines 704–706) and S0.1 §4.3. **[frozen here]** The remaining rows add properties for invented fixtures only. Later builders use property-based tests and execute/minimize any counterexample before labeling it a defect. No property test opens a survey record. Apply §9 only to invented inputs. Unless testing refusal, require valid keys and domains, finite representable arithmetic, all required positive denominators and the specified support. Use exact rational reference calculations for partitions and couplings. Solver tolerances never authorize a negative mass.

| Property | Input domain and assertion |
|---|---|
| Attainment never falls | For a §6.2 primary row at ages 16–34, state 0–4 and u in [0,1), §12 returns at least the origin state. Test every breakpoint in [0,1) and zero-mass origins. Refuse unknown states. |
| Shares sum to one | For nonnegative full weights, states 0–4 or unclassified, and positive D and D−U, check both conditional five-way and full six-way sums within 1e−12. With D positive but no classified weight check only the full sum and require refusal of the conditional calculation. Refuse ratios with zero D. |
| Absorbing after 35 | For any valid state and origin age at least 35 use identity with no draw. The transition into 35 remains eligible. |
| Fixed seeds reproduce draws | Repeat a valid call with the same registry seed, horizon, period, module, tag, stable ordinal, schedule, person inputs including age and cohort, context and draw index in the pinned environment. Require bitwise identity. |
| Transition marginals | For pairs of valid unit-mass probability vectors with nonincreasing cumulative thresholds across ages, check nonnegative unit rows, zero lower triangle, the zero-row rule and `q(a)T=q(a+1)` within 1e−10. Reject the invented successive first cutoffs `0.2`, `0.20000000005` with next cutoff `0.6` at both ages and identical ordered higher cutoffs. Their positive downward intersection defeats a tolerance-only check. |
| Crosswalk partition | Test the product of documented status and race codes plus missing and malformed inputs under §5.2 priority, including a Hispanic classification with missing race and one with an invalid race code. Test each §5.1 attainment code or failure reason separately. Require exactly one assignment per dimension and the stated fold, including unclassified. |
| Parent resolution | Permute invented rosters, preserving keys and links. Test absent, partial, repeated and unresolved pointers. A line present only in another household cannot resolve. Require the same highest eligible category and diagnostics or the same structural refusal for self links, duplicate keys, codes outside §3.2 and either mismatch of pointer and type. |
| Weight and row invariance | Hold eligibility, labels, years and inputs other than row order and weights fixed. Use canonical key order and positive common powers of two that keep all weights and sums exactly representable with no overflow, underflow or change in normalized inputs. Require identical target ratios and pool map. For the same pinned solver inputs require the same disposition and certified marginals within 1e−8 on success. |
| Pool determinism | For complete nonnegative integer count tensors apply the global parent→race→sex order, preserving ages, cohorts and zero cells. Return a total map if every final cell meets the inclusive minimum, otherwise refuse. Holding **everyone's** constructed sex, race/Hispanic and parent categories and eligible-interview counts per cell fixed, changing own attainment leaves the map or refusal unchanged. In a separate invented roster put every full cell exactly at the §7 minimum. Give a 16-year-old a sole resolved parent aged 35. Change only that parent's `A_HGA` from 39 to 43 and reconstruct contexts. The child's former cell falls one short and triggers global parent collapse. |
| Rank refusal and recovery | Reject disconnected or duplicate-column designs and any zero classified objective denominator before solving. For recovery generate exact targets from known feasible anchored C1 coefficients on full-rank, well-conditioned support with positive classified weights. Include the flat case `b_(k,a)=(k+1)/5`, d zero, where every age constraint binds. Check recovered coefficients and full-grid predictions against the generator within 1e−8 in maximum absolute error on these reference fixtures. Treat a miss as a fixture failure. Rank alone guarantees no numerical tolerance or recovery of arbitrary ordered tables. |
| Solve, repair and certificate | **Reference fixtures**, whose exact minimizer is known: the recovery row's additive cases, and the invented reverse step with equal weights. The reverse step puts every cell below a chosen age in state 4 and every cell from that age on in state 0. Its minimizer holds all four cumulative values of a cohort at the weighted share of that cohort's cells from the step on, at every age. On these require a kept θ, exact order on the full grid, a bound within the limit and a true share error, in exact arithmetic, of at most the bound plus 1e−12. **Any other invented ratios** on full-rank support with positive weights, including sparse counts, unequal weights, one-hot ratios and the reverse step with one cell's weight a millionth of the rest: require either a certified vector in exact order or §6.2's refusal, never an uncertified vector. Where the exact minimizer is known, the bound must cover the true error whether or not the limit accepts it. **Two vectors for one problem**, including repaired copies of deliberately inexact solver outputs: every share must agree within the sum of their bounds plus 1e−12. One vector's bound need not cover its distance from another computed vector. Scale every weight by a common power of two and require the same kept vector. Repair SciPy SLSQP's outputs from the flat and sloped feasible points on the same normalized problem: no repaired output may reach an objective lower by more than 1e−12. Require refusal when no θ qualifies, using a solver output moved outside the constraints. |
| Missing-value bounds | For one valid six-way partition with simultaneous intervals containing its components, hold data, q and all bounds fixed. Vary only allocation of the missing mass over states and check inclusion in each B. Separately hold classified outer endpoints, q, simulation error and effective tolerance fixed and increase only R_u within [0,1]. B can only expand, so failed containment cannot improve. Claim no monotonicity after re-estimation. |
| Survey keys and overlap | On complete invented household rosters test repeated sequences across years, multiple nonfamily singletons, related families sharing a primary pointer and conflicting own-family assignments. Apply §8.2 before filters. Check the envelope on finite positive-semidefinite annual covariance matrices with matching diagonal variances, including perfect dependence. |
| Engine isolation | Compare the same invented aging call with and without the wrapper on identical inputs and random streams. At slot exit only §12 education fields may differ. Check IDs, rows, weights, existing generator states and call order. Require refusal when another component in any module uses tag `0xED01` at period zero, and when another AGING component uses it later. For whole-run equality of non-ED outputs use modules independent of education and identical roster events. |
| Boundary and entrants | Test invented birthdays at 15→16, 16→17, 34→35 and 35→36. Exercise all three §12 entry paths with valid and missing states. Instrumented consumers must see a valid state on their first read or never run. Include join-year mortality, a same-slot birth consumer, an absent age-16 initializer and exact cumulative ties with empty intervals. |
| Disclosure closure | Use invented contributor sets, intersecting margins and prior releases. Two same-sized annual groups with identical versus disjoint members must have different union support. Test both sides of the distinct-person floor, an uncertified regrouping and recovery by complement across formats, including aborts. Require suppression or refusal whenever §11 bars release. |

## 10. Named conditions

**[frozen here]** These consequences follow design §8 and S0.1 §4.4. No failed or inconclusive gate becomes report-only to continue its dependants. Fall back only as specified here, before an outcome; a change weakening any consequence needs an explicit recorded amendment.

| Condition | ED1 trigger | What stops and prespecified disposition |
|---|---|---|
| `SOURCE_UNAVAILABLE` | The runner cannot obtain and check a selected archive/member, required column, verified weight file, first-release/collection-date evidence or required universe/schema definition. A hash mismatch is an unresolved source, not permission to use the new bytes. | Stop real fitting/conformance and every dependent empirical admission. Documentation and invented fixtures continue. No other year/mirror becomes primary; any narrower fallback needs its own reviewed scope before outcomes. Optional unselected years do not trigger it. |
| `EXPOSURE_UNRESOLVED` | An intended ED2 holdout lacks a complete value-exposure and non-use audit, or a later role claims blindness without resolving its ledger. | Stop that gate and its dependent prediction claims. ED1's openly exposed fit conformance has no holdout to lose; it never supplies a blind claim to ED2. No post hoc label restores a blocked held-out admission. |
| `GATE_FAIL_OR_REGRESSION_FAIL` | Any registered conformance inequality or required invariant/regression fails, or §6.2 refuses the solve, repair or certificate. A numerical refusal leaves no schedule to judge, so its public status is inconclusive (§8.3). | Stop the corresponding ED1 admission and its dependants; publish the disclosure-safe abort manifest (§11). No seed selection, altered tolerance, alternative-as-primary or dropping failed cells. An inconclusive bound also admits nothing under the general rule. |
| `SMALL_CELL_DISCLOSURE` | A release lacks an exact-group distinct-person certificate or complementary review, or could reveal a protected cell (§11), including parent-link missingness. | Block that artifact and suppress recoverable complements. A protected critical cell keeps its obligation and precludes full public admission. ED1 extends the design's disclosure stop to CPS under S0.1. |
| `WEAK_POWER_OR_VACUITY` | The named operating characteristic falls short of 0.90, the pre-data precision screen fails, an objective cell or mandatory margin lacks positive classified weight, the count/support/rank rule refuses, or a coarsened check cannot inform the claimed transition profile. | Stop gate admission pending prospective rescoping, and stop dependent empirical claims. Triggered here by §8.4's planning screen: no real-data extraction/fit follows this record. Only the invented-data build continues. Max's amendment must precede a changed empirical procedure; it never relabels a failed result. |
| `FRAME_ATTRIBUTE_MISSING` | The downstream frame lacks checked starting attainment or another required SM/ED/GR attribute; a source-code mapping alone does not clear it. | Keep SM, ED, GR and F2b on the Microcosm start stopped, as the design table says. Labeled closed-cohort and invented work may continue. ED2 waits for a checked frame; imputed starting education needs its own registration under the education kill criterion. |

**[frozen here]** A missing date blocks the historical-availability assertion and real fit preparation; it never licenses a late reference period as a prospective target. A missing synchronized replicate procedure blocks a joint-resampling claim; it does not license independent-person resampling. The conservative marginal Bonferroni/Cauchy construction in §8 makes no joint-resampling claim. Unsupported coverage still returns inconclusive. These dispositions leave the design's source order intact: ED2's OACT question stays open, PWBM stays with S0.2, and no Urban process/result reaches this job.

## 11. Suppression

**[frozen here]** Confirm S0.1's proposed minimum of **100 unweighted persons per published cell**, with stricter applicable rules prevailing. For pooled person-year targets, report the interview denominator as such and also require at least 100 distinct persons for public release; repeated rotating interviews do not satisfy a person minimum twice. This tightens the proposal. The distinct-person check uses `PERIDNUM` inside the authorized runner only; it supplies no identifier to an agent. No person count appears in this freeze except the explicitly labeled documentation sample sizes in §8.

**[frozen here]** Before anything leaves the authorized runner, enumerate every exact release group across the proposed artifacts. Key it by attempt, input and rule versions, product and statistic, years or year-pairs, filters, grouping levels, state or reason, contribution rule and denominator. Within the runner form the union of contributing target `PERIDNUM` values over the exact group, counting each once. Use classified contributors for a pooled schedule or coefficient, the relevant interviewees for each diagnostic and matched or disposition-specific origin people for panel outputs. Certify numerator cells and denominator groups separately. Never add annual distinct counts or combine annual flags. Uncertain identity or support, or fewer than the required distinct people, blocks release.

Bind each private certificate to the exact group and release-set digest. Review complementary suppression against the whole proposed set and prior releases before export. Any regrouping requires its own runner certificate and renewed complementary review while identities remain available to the runner, or it cannot publish. Fitting tables alone never authorize a release.

Apply the rule to every microdata-derived format: tables, schedules/coefficients tied to a subgroup, JSON, logs, errors, notebooks, figures, abort records, PR descriptions and runner output. Parent-link absence, unresolved links, partial observation, unknown attainment and enrollment diagnostics follow the same rule. A pooled schedule may support a coarse group but may not publish a fine-cell empirical share with inadequate support. Apply complementary suppression across overlapping tables, year margins, totals and percentages; suppress totals or extra cells when subtraction, ratios or a released fitting identity would recover a protected cell. A protected critical cell remains required and unsupported, never a removed success criterion.

A committed public artifact may contain definitions, code/metadata hashes, version pins, suppression/status flags that do not reveal a protected count, invented fixtures, and reviewed aggregates/schedules only after the disclosure checker certifies their entire release set. Keep restricted training tables outside git, not in a scratchpad or prompt. This record itself contains no microdata-derived attainment result and needs no suppression exception.

**[frozen here]** For every failure or inconclusive attempt, including a preflight refusal or interrupted run, the runner retains private detail on its exclusive path. The lane publishes a separate atomic abort manifest with a non-identifying attempt ID, public specification and code versions, failure or inconclusive status, and no admission. Include the condition and stage only if disclosure review clears them. Withhold protected groups, counts, values, identifying keys, raw exceptions, private digests and any recoverable detail. If disclosure blocks the detailed artifact, publish the safe status manifest anyway. Never overwrite an attempt.

## 12. Engine interface

**[frozen here]** Implement `education_ed1_v1.engine.wrap_aging_with_education(existing_aging,schedule)` in the new package. Compose inside the existing **aging slot**, with component stream **`ProjectionModule.AGING`** and integer tag **`0xED01`**. Draw with `context.rng_registry.tagged_child_generator(context.period_index, ProjectionModule.AGING, 0xED01, context.person_ordinals[person_id])`. `rng.py:129–156` supplies that API and the distinct period-zero behavior; `di_entitlement.py:435–462,520–527` shows the same tagged person-child pattern under DISABILITY with DI's own tag (`0xD1E1`, line 116). At period zero the registry builds a tagged stream from the draw seed, the tag and the ordinal alone (`rng.py:141–145`), so two modules that shared a tag would share draws. Before enabling composition, the implementation review must check every tag that any module uses at period zero, and every AGING tag at later periods. This job checked those named files, not every repository tag. Refuse a missing registry or stable ordinal; do not consume the injected aging generator for ED draws.

`loop.py:117–129,297–350` provides the slots and runs mortality, aging, marital core, fertility, disability, earnings, claiming and household composition in that order. `assembly.py:252–273,437–447` delegates opening materialization to earnings when available, calls `apply_mortality` and binds aging to `advance_age`. These lines establish neither initialization of education nor a mortality read of education. If a composed mortality step uses education, it sees the incoming state, including a scheduled entrant's in the joining year. Later slots see the aging wrapper's update. Leave `engine/loop.py`, `engine/rng.py` and the authoritative marital object unchanged.

**[frozen here]** The composition helper requires each supplier below to provide a valid state 0–4 from a checked frame or separately admitted initializer, its provenance, fixed context and cohort. Validate these and the schedule version before any dependent read or draw, including within a producer. Refuse a composition that cannot enforce that order. Wrap each consuming slot, including any education-dependent mortality step, with the same input check. A missing or malformed start triggers `FRAME_ATTRIBUTE_MISSING` before use, even for someone who would die before aging.

- **Opening slice.** Check the frame provider's supplied values before any dependent initialization. In `PeriodModules.initialize` compose the provider's admitted initializer (identity for a valid supplied start) and validation before the existing hook, if any. Recheck the result. The loop calls this hook only for the opening copy (`loop.py:203–214`).
- **Scheduled entrants.** Before calling the loop, have the entry provider initialize every frame for joining year y at its incoming year y−1. The helper validates the entire mapping, rejects duplicate normalized years and passes only checked copies. The loop reads the mapping and assigns ordinals before iteration, then appends entrants before mortality (`loop.py:220–250,263–301`). Waiting for the aging wrapper would miss that first possible read.
- **Births and other new people.** Require the creating adapter to supply and validate the admitted start at creation, before any internal use. Wrap its return to check each new ID before the next slot or slice. No schooling draw occurs on creation. The loop assigns new ordinals after the slots without calling the opening hook (`loop.py:352–360`). Require the ordinal before any later ED draw.

**[frozen here]** Call existing aging once and check a one-year increment for continuing people. Use origin age `new_age−1`. Keep the admitted state below 16. At 15→16 the wrapper calls the age-16 initializer that the frame provider supplies through composition. Require admission before calling it and validate the result before any use at 16. Refuse a decrease and take no transition draw. Real runs refuse this initialization until a separate registration admits it. For origins 16–34 take the first scalar `random()` from the specified child generator once per transition. For u in [0,1), choose the least j with cumulative row probability strictly greater than u. Use exact interval endpoints from §6, final endpoint 1. A tie advances past all empty intervals. Use the same inverse rule for invented age-16 marginal draws. Origins at least 35 retain their state without a draw.

**[frozen here]** Read `person_id`, `year`, `age`, valid sex, fixed cohort proxy, ED state, fixed parent category, race/Hispanic category, starting-state provenance, schedule version and stable ordinal for draws. Weights enter reporting only, not a person's draw. Preserve every other person field, row, identifier and weight. Write `ed_parent_category` only at initialization in the primary. Maintain `ed_attainment`, `ed_schedule_version`, `ed_pool_level`, `ed_unclassified_reason`, and the derived SM education view with its separate reason. The wrapper never estimates earnings, race, parent residence or mortality risks. SM keeps lifetime earnings primary; ED supplies only its education fold and unchanged race classification. SM's under-25 reference/use rule in §5 still governs whether mortality may consume that view.

ED2 receives five-state draws or analytic distributions, cohort convention, universe/cutoff and exposure metadata, pool map and the admission status. SM receives the four-category fold and reason, with no mortality admission from ED1 alone. GR receives the five states and an explicit fold request to its own registry, never a replacement of its definitions. The component does not initialize a real person's missing attainment. A missing/malformed starting state sets the downstream missing-attribute status and refuses the education-dependent run before the first dependent read or draw. A person who turns 16 needs an admitted initializer; a fit-age-16 marginal supplies only invented reproduction until a separate registration authorizes any initialization. ED2 never runs on imputed starting education without its own registration (design 924–926).

## 13. Build plan

**[frozen here]** The next job starts only after review, values scan and merge of this record. It verifies this record's blob at the actual merge commit and cites the merge commit, verified git blob hash and file SHA-256. The immediate scope covers invented data under §8.4. Real-data processing additionally waits for Max's ruling and a prospective, reviewed and recorded amendment, exact fieldwork and first raw-release dates, design-specific coverage, independent person-member verification, household and replicate pins and ED2's universe crosswalk. No loader, fit, test or repository script ran in this job.

Build in this order, in a new `src/populace_dynamics/education_ed1_v1/` package:

1. `specification.py` and `sources.py`: typed immutable categories, all pins, dates, population/cutoff, SM schema fingerprint and semantic comparison log, versions, tag, count rules and refusal conditions. Freeze an exclusive output-path manifest; refuse overwriting any previous attempt.
2. `crosswalks.py`, `parents.py`, `pooling.py` validate types and keys, classify codes, resolve parents and compute the map from counts by constructed context. Exercise them on invented rosters before any source access.
3. `tables.py` and a separately invoked `extract.py`: define/validate the aggregate contract below. The raw-reader entry point stays disabled for real data until all stops clear. Code never returns a row or person identifier to an agent.
4. `fit.py`, `transitions.py`: rank checks, the solve, exact repair and certificate, analytic quantile coupling and fixed extrapolation; implement the named C2–C4 sensitivities separately. Record parameters and solver certificates only through disclosure checks.
5. `conformance.py`, `disclosure.py` and `provenance.py` compute the conjunction and envelopes, check suppression and produce atomic success or abort manifests. Require the lane to publish each §11 public abort manifest.
6. `engine.py` composes the entry, producer and consumer checks and the aging wrapper with invented modules. Implement P-dynamic separately on invented rosters. Real integration waits for the downstream admissions.

**[frozen here]** Extracted tables use Arrow/Parquet schema `ed1_training_tables_v1`, outside the repository. A JSON manifest carries a SHA-256 for every table. Retain no person ID, household ID or parent ID in tables supplied to fitting or to an agent. Private fitting and disclosure checks run within the authorized environment. Only §11 can authorize export. The later stages require every field below even if the primary never publishes it:

| Table | Fields and later consumer |
|---|---|
| `count_support` | Survey year, age, cohort proxy, original sex/race/parent labels, eligible interview count, distinct-person support certification, full context key, collapse step, final g and count-map digest. `pooling` reads only eligible counts by constructed context, including parent attainment; distinct-person certification governs release, not pool selection. |
| `training_partition` | Original and pooled keys, full weight D, classified weight D−U, U, five Y components, their unweighted support counts, private support flags (no regrouping authority), weight-squared sums, and per-year pieces. `fit` uses classified ratios and weights; `conformance` recomposes mandatory sex margins from original keys. Do not lose original sex when g collapses it. |
| `replicate_partition` | Same keys and six weight sums plus denominator for each replicate index 1–160; full-weight comparison certificate and scaling convention. `conformance` computes six component ratios and variances. Retain year-specific full and replicate N and D for §8.2's pooled parent diagnostic, using original parent labels even after collapse. Store raw aggregate replicate sums even when a ratio refuses; never convert a negative replicate sum into a point target. |
| `diagnostics` | Annual only. Unclassified attainment and race reasons, parent observation/partial-link reasons, enrollment status crosswalk labels, the §5.2 race-item reason and `PRDTHSP` consistency flag, invalid-code and exclusion categories; each carries original keys, denominator definition, weighted/unweighted support and disclosure flags. No per-record error text. |
| `structure_certificates` | §8.2 roster key, prefix, join, singleton, own-family pointer consistency and household partition checks, source-member/header fingerprints, valid domains, rotation/key-compatibility status and the qualified-key convention. Raw identity checks occur inside the runner and emit only safe certificates or suppressed aggregates. |
| `panel_sensitivity` | Year-pair, origin age/cohort, original context and g, rotation group, origin state, ordered disposition and destination state where present, first-year weighted sums, all-origin and classified-match denominators, downward flows and diagonal adjustments, unweighted support and disclosure flags. Raw linking and attrition diagnostics stay within the runner; C2 needs these aggregates, not a later access to individual links. |
| `release_certificates` | Private register of §11 group keys, rule and attempt, distinct-person floor verdict for each exact contributor set, release-set digest, prior-release and complementary-review disposition. Only disclosure-safe status may leave the runner. |

Every table's metadata carries: archive/member and dictionary hashes; source URL/retrieval/first-release/reference/interview dates; exact CSV header; variable domains and weight decimal interpretation; population/filter/cohort/crosswalk versions; parent rule; selected years; count-only pool map hash; SM schema head/hash; record merge/blob/file hashes; extractor/environment lock hashes; seed policy; cluster and rotation procedure; critical family; suppression version, release certificate references; and exclusive attempt/output ID. Missing required provenance refuses before fitting. This contract carries all inputs the later fit, variance, sensitivity and disclosure steps read; engine person fields remain a separate frame contract, not a reconstruction from aggregate tables.

Microdata stays in a Max-selected external data directory, outside this or any repository, job folder, scratchpad and agent context. An environment variable supplies its path. A local runner verifies bytes and headers, catches parsing/join exceptions without row content, computes only the frozen aggregate tables, and applies disclosure before any export, including print output. No `head`, sample, dataframe display, record-level fixture or traceback with a record reaches a model. Even aggregate training tables stay outside prompts until their suppression certificate permits the complete release set. Authorized local fitters may process the private aggregate tables inside the runner; no blind role receives them.

**[frozen here]** Invented fixtures cover every valid code, enrollment/attainment mismatch, parent type and partial pointer, duplicate/self/cross-year key, missing state, zero weights/denominators, negative replicate weights, disconnected rank, count ties/collapse limits, C2 rotation and disposition boundaries, a `PERIDNUM` that doesn't start with its household's `H_IDNUM`, C4 unequal weights and single knots, birthdays, entrants and age boundaries. Hypothesis properties implement §9. Differential tests compare: grouped aggregation with a separate scalar reference; known C1-generated reference fixtures with recovered coefficients and predictions; quantile coupling with explicit interval intersections; analytic propagation with §8.2's draw check under changing context mixes, on the small grid below; Fay variance arithmetic with the instruction formula on invented replicate sums; and wrapped versus unwrapped engine outputs and streams with education disabled or with identity schedules on the isolated §9 fixtures. Tests validate mathematical behavior, not source outcomes. Add no real row or fitted schedule to fixtures. The small grid holds cohorts 1988 and 2010, two contexts, one sex and ages 16–19, so 48 components with the unclassified one, an invented schedule and 4,096 replicates on fixed seeds. Compute e from §8.2's formula with those two counts, which gives 0.0335. Run a scalar reference that calls the registry once for each draw. Then require four results: the check passes with an invented effective tolerance of 0.5, the precision rule makes it inconclusive at 0.005, a removed component makes it inconclusive, and a schedule moved by more than 2e fails it. Any batched version must reproduce the scalar draws bit for bit on this grid. Check the registered m, R and e by arithmetic alone. Any PR editing `tests/tier_counts.json` waits for the project coordinator's tier-count slot.

### 13.1 Downloads and unresolved pins

**[frozen here]** Once a future brief authorizes real processing, download exactly the four raw archives in §3.1 at those full URL/hash pairs, the four selected dictionaries, four `cpsmarYY` documents and four replicate instructions at the URL/hash pairs in §16. Reuse captured public documents only after hashing them; a conversion hash is not the PDF's hash. Download no processed H5, ACS/PSID/other microdata, attainment table or Urban/OACT/PWBM file for ED1.

These required items remain open and block dependent real work:

- Household-member exact names and hashes inside each pinned raw archive. The same archive pin protects the bytes, but a local preflight must inventory member metadata and stream-hash the household member without returning records. Register the exact names/hashes before extraction. They settle household joins, `HHSTATUS`, interview type and C2 rotation inputs.
- The four selected standalone ASCII replicate archives at `https://www2.census.gov/programs-surveys/cps/datasets/YYYY/march/CPS_ASEC_ASCII_REPWGT_YYYY.ZIP` (YYYY=2023,2024,2025,2026). The captured dataset pages confirm those exact current-path filenames; the lane still needs their bytes and hashes. Obtain streaming hashes, exact members and decoding-layout metadata in a documentation/pinning-only step, with no survey rows in context. Register them before any weight-based outcome. Without them no variance certificate runs. The 2025 page also links a separate `vintage/` archive; do not mix that alternative with the current raw archive. Confirm full-weight equality and release compatibility before extraction; a mismatch stops rather than selecting the other weights.
- All four declared person-member hashes need the future runner's independent byte verification (§3.1). A declaration or this job's matching archive inventory cannot replace it.
- Census's per-year original raw-release notices and exact collection-day metadata (§3.4), and a design-specific coverage justification for the tiny simultaneous tails (§8.2). The source pages above are known locators; this record knows no exact notice URL. Supply and hash the missing documents before real fitting.
- ED2's definitions-only household/Armed Forces residence mapping (§4). No missing document changes the primary source or makes a full-universe sensitivity primary.
- Max's §15 ruling and a prospective, reviewed and recorded amendment before any change to the test or release of the empirical stop. A ruling alone does not authorize extraction.

## 14. Exposure ledger for ED2

**[frozen exposure]** S0.1 §4.4 records no Census attainment values in the approved design, parent-pointer aggregates in its preserved attempt, and attainment-table labels/notes without numeric estimate cells in its continuation. Its separate search incident and earlier roles' exposure stay with that record; this job makes no new blindness claim for them.

**[frozen here]** The original job and fix r1, including their clones and scratch, count as exposed. Nothing from either feeds a blind role. This ledger covers both rounds. Section 16.7 distinguishes the fix round's own reads. Its review and prior PR text contain methods and invented cases, with no empirical attainment result. No release earns unused status from this ledger alone.

| Input read here | Attainment-related content/exposure | What the fit job will see | ED2 consequence |
|---|---|---|---|
| Approved lane design and S0.1 §4–5 text | Definitions, category names, dates, proposed tolerances, exposure description and target labels/notes; no numeric attainment estimate cells | These frozen choices, not a new search over target tables | These definitions do not establish blindness or an unused release. S0.1's own prior exposure stays attached. |
| Four selected Census dictionaries | Attainment, enrollment, demographic and pointer code lists/universes/pages | Raw training attainment and context values inside a local runner; safe training tables only after disclosure | Every training-year table and any deterministic function of its outcomes counts as used; none becomes ED2 holdout by renaming it. |
| Four technical documents, selected text only | Universe, sampling design, linking instructions and publicly printed all-age file/sample sizes | Source documentation and the frozen extraction contract | This job encountered no published attainment figure in the selected passages and needed no estimate-cell exception. |
| Microcosm source pins, pool, mappings and person-column note | Column/restoration/parent-pointer mechanisms and provenance; permitted notes also printed non-attainment file sizes, coverage/relationship diagnostics and education-assistance aggregates | Raw CPS training inputs, not processed-mirror outcomes | This job read the permitted notes as text and does not carry their diagnostic values into this record. They do not establish education export or an ED2 frame's unused status. |
| SM2 §8 copies at `65dc59fc…` and `38698437…` | Category crosswalks, reference/unclassified rules, use restrictions and 2020 ACS metadata; no attainment estimate | Revised merged schema comparison before outcomes | ED2 receives no claim of unseen mortality sources from this job. |
| Archive-hash inventory, documentation manifest/missing inventory, dataset pages, replicate instructions, the 2025 dictionary user note and TP77 passages | Source identities, sample/variance mechanics and household-position warning, no attainment target cells | Pins and design checks; training outcomes only through the authorized future runner | A later Census release can serve as unused only after ED2's own complete exposure/non-use/calibration audit. |

**[frozen here]** The fit job's author, local operator and exposed fit reviewer may read training aggregates only after disclosure permits the intended artifact; the operator may process private aggregates locally without supplying them to an agent. Log each recipient, exact table/source/version, read date and whether values or only labels reached that role. Treat coefficients and fitted schedules as training-derived exposure as well. Preserve S0.1's account that its earlier attempt saw parent-pointer aggregates; this job computed none.

No later CPS or ACS attainment release reached this job. That fact leaves *candidate* later reference periods for ED2, not a certified holdout. ED2 must combine this ledger with the fit job's, frame/calibration provenance and every intended target reader's ledger, then freeze the actual target before anyone sees its values. Its partition must satisfy §3.4, the origin-age informativeness rule and §4's exact-universe requirement. A target-value encounter later goes into the ledger by document and page without reproducing the value. This job encountered **no published attainment figure**; the figure-exposure subledger has no entry. It opened no banned attainment source, estimate table or ACS value.

## 15. For Max

**One principle call for Max.** Must a gate that admits only reproduction of finite training tables carry population-target uncertainty inside the same 0.005 equivalence interval, or may it certify the paired in-sample reproduction discrepancy under a separately specified uncertainty procedure?

The first approach requires the fit to cover uncertainty about the population. Even with complete data, a symmetric interval away from the endpoints uses up the entire allowance or exceeds it, so only an exact match can pass. The second approach asks how closely the schedule reproduces the tables it used and leaves population prediction to a separate test.

**I recommend a prospective, reviewed amendment** distinguishing finite-training-table conformance from population prediction, with a new named procedure and an independent precision review. Keep the 0.005 deterministic reproduction ceiling and all ED2 held-out requirements. Do not adopt a single aggregate share check as evidence for age/cohort transitions. Such an amendment spans fit-based gates and changes the interpretation of design §5.2, so ED1 does not make it unilaterally. This record specifies no new paired-residual procedure and claims no power for one.

Real-data extraction, fitting, empirical ED1 admission and every dependant that needs that admission must wait. The 960-component empirical conjunction and its stop remain in force until a recorded amendment changes them. The next job may build and review the invented-data package after merge. The lane must still complete source dates, member and replicate pins, design-specific coverage and ED2's universe crosswalk whatever Max decides.

This pool adds no survey year outside Microcosm's pins and requests no source-ruling amendment.

## 16. Files read

**[frozen here]** The original freeze job worked at `4f99edfb48ab7ee186c9f82713037224b260992b` on `mgf-ed1-freeze-20261106`. It reported a clean initial tree, changes only to this design record and its permitted scratch log, and no git write, commit or push, following `ed1-freeze-brief-20261106.md:143`. Its brief limited the general commands in `CLAUDE.md` to the authorized documentation work. Sections 16.1–16.6 document that original job. Section 16.7 records fix round 1 and §16.8 the lane revision. No tier recount or `POST_REVIEW_SOURCE_EXCLUSIONS` entry accompanies this documentation-only record.

### 16.1 Repository sources

| File | SHA-256 |
|---|---|
| `CLAUDE.md` | `594161147040726b7b36d75814e0336b5fcf601db4b5a23e1a95972005aa78e3` |
| `docs/design/mortality_groups_financing.md` | `5ee8d4f5df12c1777503984def7717fbfe8285cb0cf038a15eb9e3fe40051cfe` |
| `docs/design/s0_1_source_audit.md` | `486d63c91f95e49b97a1012fb41fe5a6937c94194400bf0e5778bd3835f668fc` |
| `src/populace_dynamics/engine/loop.py` | `936c11438f466f33d85e6033ae1d63f358a964f61942821ccbb5ec4aa10e639d` |
| `src/populace_dynamics/engine/rng.py` | `5695c8e1d82bbde4ff3c81011524c453d9626be0aa500c560b462c73d1d3c747` |
| `src/populace_dynamics/engine/assembly.py` | `2c5b603d39bc86b0a716a57859d438c21cfb007a04c051ce5865b8b60d05a9c2` |
| `src/populace_dynamics/engine/di_entitlement.py` | `07c5ba9c3f63148774e0942e42c1fec3939c41974f0bf411471a6acf2e052407` |

The generated record and `.ed1-scratch/reads.md` are work products, not additional input sources. The final report supplies the record's final hash and line count, avoiding a self-referential hash here. This job did not inspect ignore configuration or write `.git/info/exclude`. Final porcelain status omits the scratch directory, but that alone does not identify the ignore rule; the lane should confirm the required existing exclusion before its own commit. The log records every external path below by absolute name, including original documents read as bytes only for hashing.

### 16.2 Restricted lists

These paths expand under `EV=/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909`. The job read each list with `sed -n` in parts of at most 60 lines, each part in the tool output, and opened no saved output. It enumerated the coordinator directory only through `restricted-files-pending-*.md`. All brief pins match except the amended entry h; the new entry i also applies. Neither closes an ED1 input.

| Path relative to EV | SHA-256 read here | Comparison |
|---|---|---|
| `RESTRICTED-FILES.md` | `b09a2a56533b6880dd832135a60d315e171fa6850079940d8c1aee795f1a6351` | Matches |
| `coordinator/restricted-files-pending-20261024.md` | `4b4936f05955541d4ad8b09ecf35ff01d73df104b01ae06c3446122e815ab931` | Matches |
| `coordinator/restricted-files-pending-20261025.md` | `9f78e02177b3591c58f7177179fdcb018d4daedf64b909e6dd6824e03e5972ac` | Matches |
| `coordinator/restricted-files-pending-20261025b.md` | `0fb8ba87bd8098062b3a133a2e501c0394ac34716e8ee93f1fb749baabf35a69` | Matches |
| `coordinator/restricted-files-pending-20261025c.md` | `8268e05c8f2e885aa114eb08391db13dc13ea78be503a582b015fda88738774b` | Matches |
| `coordinator/restricted-files-pending-20261029.md` | `c405c38194a3a3535b275d84e458964b9f71ce50fd058339ac57c8c54e025609` | Matches |
| `coordinator/restricted-files-pending-20261101.md` | `84ab3e1f4c5824a3fd97f8a742a293737deabc680d674724e7e6f2cf4dfc00f5` | Matches |
| `coordinator/restricted-files-pending-20261106.md` | `cacdb34097d9c2ae8386dc025b40020611d45b018d1f4b20a71b313f62f2167f` | Matches |
| `coordinator/restricted-files-pending-20261106b.md` | `6d333ed13c563d1d0ccd80c26fbc349e31fdafd5822e7172c7b1c5174b8e3d89` | Matches |
| `coordinator/restricted-files-pending-20261106c.md` | `db19d9549386df451887e4fde06a29e83e16f23f4f1052176b5c88a5961ce8d8` | Changed from brief's `4d3f0a3a04d137b1259dbed189e8f5bf438f010b296b753723a7c2f85cd6bdb8`; read and apply corrected roles/retention entry |
| `coordinator/restricted-files-pending-20261106d.md` | `5203b47108b974960b16a58274dbfaebc5712c5a7405b1927dca3a645645f01e` | New; read and apply closure of Track B trees and disclosed departures |

### 16.3 S0.1 source copies and supplied inventories

`S=/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/s0_1-sources` and `I=/Users/maxghenis/microcosm-launch-evidence/dynasim-parity-20260909/mortality-groups-financing-20261021/builds/ed1-inputs`. The six S hashes match S0.1 §4.1. Reads used only exact names, as text; no source code ran.

| Path | SHA-256 |
|---|---|
| `S/ed_microcosm_us-asec-source-pins.md` | `835ec029d4ac1a8592d0424398894df2ef43b9c7568e4e10ea2df6ee84154a1f` |
| `S/ed_microcosm_education_assistance_source.py` | `7b5df9556b89fc623f80c2db9af91e33bdc1806d2fbbe0a183a596f4fec2a150` |
| `S/ed_microcosm_asec_sources.py` | `ac6d36efd3d635a88395c112eeb9dd0337c6abefe482f33492cd544abea4c52c` |
| `S/ed_microcosm_asec_pool.py` | `57ee476b1dac6250db4d352fd5a942acb533d31debe721e455e60ff677b4ff3c` |
| `S/ed_microcosm_sources.yaml` | `bad35a1e635c406633ab74fc23b53d22f8a6ff3f5c101f1d30317ca6395241be` |
| `S/ed_microcosm_us-asec-census-person-columns.md` | `e05ea77edeb5d068935adfdb7e74992721a5ea661931638bf56ccff94dc9b0ab` |
| `I/sm2-schema-65dc59fc.md` | `0c0036e7d1727b6d46e2cc38adf9caf1072cb036e66dcc5cee3196b0a285ac1a` |
| `I/archive-hashes.tsv` | `be1b50e58cf1fb22dc1d6aa981ea65947b3fb5d83db614c6d947e79b6f04d571` |
| `I/census-docs-missing.tsv` | `538ee6a41e2610adb288a15a426108add903e9fd399e5f6b38fe087e92708699` |
| `I/census-docs/MANIFEST.tsv` | `3fdff91f1fd6fec40f66eaf3e9447f8cdf67fd921047e2cdfd2dc9549f6542df` |

### 16.4 Census documents

Every file below lives in `I/census-docs/`. The lane fetched originals on **2026-11-06**, not this job. This job checked original-byte hashes against `MANIFEST.tsv`; all match. It read the named text conversions and checked their own hashes; hashing an original supplied no rendered page to context. For each table row, the conversion has the original filename plus `.txt`. Hash-identical replicate instruction conversions establish identical text, without a new per-year content assumption. The DOCX conversions do not preserve stable printed pagination; use the named Part I/II headings in §8. The per-year dictionary locators appear in §3.2.

| Original filename | Original URL | Original SHA-256 | `.txt` SHA-256 |
|---|---|---|---|
| `2023_march_asec2023_ddl_pub_full.pdf` | https://www2.census.gov/programs-surveys/cps/datasets/2023/march/asec2023_ddl_pub_full.pdf | `66bd6e3fe516233ab63b75c60573451222b3b3d3235d61cfed96f64608de2117` | `e71b181d8165f80af6c555cad1df40d2292b45a86e831bd293abfcf49e3bb124` |
| `2024_march_asec2024_ddl_pub_full.pdf` | https://www2.census.gov/programs-surveys/cps/datasets/2024/march/asec2024_ddl_pub_full.pdf | `761c67ea53f5c3264329b3e9ddbdd802826ba4a859122b8a8a2f29ab85b3a840` | `387fb27a121f47c5a0806ee69749c95836c7eabd61883e1631030fed665d3de8` |
| `2025_march_asec2025_ddl_pub_full.pdf` | https://www2.census.gov/programs-surveys/cps/datasets/2025/march/asec2025_ddl_pub_full.pdf | `5cb80973326ef8b625fbaae70d80b0c641ce5d2b3911abd2fb4427abd5908a6f` | `422b362cd86cc5d062a8a57230e303b61f8b902a897edbaaab7114e8b9f98e2a` |
| `2026_march_asec2026_ddl_pub_full.pdf` | https://www2.census.gov/programs-surveys/cps/datasets/2026/march/asec2026_ddl_pub_full.pdf | `074b68df209b748dafabc887485180eb0b91d3d7e25a3514626f0b15060e73eb` | `37223b5e205b263b3071d6899b1e9c4a052ddffcc0188cab099965ce0a04554c` |
| `cpsmar23.pdf` | https://www2.census.gov/programs-surveys/cps/techdocs/cpsmar23.pdf | `54750c1c5257947f08a0941abac76803dd72e7db5a15b9883d64ffdd2278b42d` | `3abf2d8b22d31ec37abefaaf256c6a513af21b0796c7a6420bb4c318be10c34b` |
| `cpsmar24.pdf` | https://www2.census.gov/programs-surveys/cps/techdocs/cpsmar24.pdf | `85ef535e227177193f8f83dfb03d8d667974d3ebaf9544147ec72a86db564c00` | `02bc4e364f0b384baef28fe65b9bc50df1a1c12d397fcda1c5082d75d9c59c50` |
| `cpsmar25.pdf` | https://www2.census.gov/programs-surveys/cps/techdocs/cpsmar25.pdf | `7e6b689b3ad589148172f7ddf2921164f27b667ec38efd0ce962b842769181e1` | `2a1ac2a54a344cfa757f391cb166e48af3951b7a9752531448f2abc5c8244044` |
| `cpsmar26.pdf` | https://www2.census.gov/programs-surveys/cps/techdocs/cpsmar26.pdf | `8f6d4c10ae5e720449ae23fdf739bb7812aff8102218d7c013be8ce737125107` | `7213e6bf49daebb25c6913e6953f4234684091f72ea19d0a71848346ccb9ede1` |
| `CPS-Tech-Paper-77.pdf` | https://www2.census.gov/programs-surveys/cps/methodology/CPS-Tech-Paper-77.pdf | `f2904e43b3be8845da530ddff254de54059982c69e8b27ccf7b239ba2fb4b8d6` | `a531a1bf4ffc01984cc34b06dbec4a0df388b10826ca5efd2ce1a404d957a270` |
| `2025_march_User-Note.pdf` | https://www2.census.gov/programs-surveys/cps/datasets/2025/march/User-Note.pdf | `ebe274d7178b2fe643efeabffcbe181f5979244771ac3f58884fa72484bba285` | `e6d755940811b3f137d6baba77f02e40ec8ec44deb0c971876262459eabfab40` |
| `2023_march_2023_ASEC_Replicate_Weight_Usage_Instructions.docx` | https://www2.census.gov/programs-surveys/cps/datasets/2023/march/2023_ASEC_Replicate_Weight_Usage_Instructions.docx | `981043658928c925507e376625d313a7d6d7b473298c0468a20a3448a4236f63` | `95f775768a0f3dc31fb883fde7d51ea327321d63a3017e619422e7231e4ad840` |
| `2024_march_2024_ASEC_Replicate_Weight_Usage_Instructions.docx` | https://www2.census.gov/programs-surveys/cps/datasets/2024/march/2024_ASEC_Replicate_Weight_Usage_Instructions.docx | `a842240dc56e1bf73d9fb0aac1d2578427af2d3e8338e410f79c1e4a730f36a8` | `95f775768a0f3dc31fb883fde7d51ea327321d63a3017e619422e7231e4ad840` |
| `2025_march_2025_ASEC_Replicate_Weight_Usage_Instructions.docx` | https://www2.census.gov/programs-surveys/cps/datasets/2025/march/2025_ASEC_Replicate_Weight_Usage_Instructions.docx | `98b5a770ce9ebf71d48d240b7cdec7f60e522cde72a904682b98fc1f18e8f43d` | `95f775768a0f3dc31fb883fde7d51ea327321d63a3017e619422e7231e4ad840` |
| `2026_march_2026_ASEC_Replicate_Weight_Usage_Instructions.docx` | https://www2.census.gov/programs-surveys/cps/datasets/2026/march/2026_ASEC_Replicate_Weight_Usage_Instructions.docx | `98b5a770ce9ebf71d48d240b7cdec7f60e522cde72a904682b98fc1f18e8f43d` | `95f775768a0f3dc31fb883fde7d51ea327321d63a3017e619422e7231e4ad840` |

| Dataset-page filename (HTML content read) | URL | SHA-256 |
|---|---|---|
| `cps-asec.2023.html` | https://www.census.gov/data/datasets/time-series/demo/cps/cps-asec.2023.html | `fddb331f6de0bfb8e7591a253814899ce297a669756bdc651326f74a0e5c2e1d` |
| `cps-asec.2024.html` | https://www.census.gov/data/datasets/time-series/demo/cps/cps-asec.2024.html | `6b07719c75a7a2d439353097b713e9a72ab11d82baebfaf91d6521cd6ad4de06` |
| `cps-asec.2025.html` | https://www.census.gov/data/datasets/time-series/demo/cps/cps-asec.2025.html | `936a645d3d132972180c33f11f9739dd9f47f81e6ff175bd3024e8b9bdf8a05c` |
| `cps-asec.2026.html` | https://www.census.gov/data/datasets/time-series/demo/cps/cps-asec.2026.html | `ca15a625c8392b90229342f858e9debf03892ab1cb4f64acd0380f95f23e718f` |

### 16.5 Archive-hash inventory read, without archives

The four selected archive hashes and URLs in §3.1 match S0.1 exactly. The inventory also exposed the following unselected archive identities. No archive reached this job, no member opened, and none of these unselected years enters the pool.

| Survey | URL | Lane streaming SHA-256, not independently re-fetched here |
|---|---|---|
| 2019 | https://www2.census.gov/programs-surveys/cps/datasets/2019/march/asecpub19csv.zip | `88d8688ac5e5a1d4d4bd9daf72946d8fd34edda9360b3bbfde602d6ca55fb604` |
| 2020 | https://www2.census.gov/programs-surveys/cps/datasets/2020/march/asecpub20csv.zip | `f79430c5664745a2ae1c0f7fef615d93fa6b1933d0fe1dabb932ec52c73be591` |
| 2021 | https://www2.census.gov/programs-surveys/cps/datasets/2021/march/asecpub21csv.zip | `7196ff49c52f833f65c537d66a0c8cc1540a8e31711a09c3730c218b4486c1f4` |
| 2022 | https://www2.census.gov/programs-surveys/cps/datasets/2022/march/asecpub22csv.zip | `7338011adefca16dae30a4469ddaf0c01cef579b607b26b4bceec749376e4ac9` |

### 16.6 Checks and limits

**[frozen here]** The evidence supports S0.1's selected-year code descriptions, all-person parent-pointer universe and existence of a March-linking procedure. It does not establish first raw availability, actual per-cell parent coverage, an exported attainment frame, an exact ACS universe match, synchronized pooled-year replicate factors, a finite-sample tail certificate or attainable ED1 conformance power. These remain dependencies or explicit modeling assumptions above. This is not a finding that Census supports none of them elsewhere; this job stayed within its named sources. The 2025 Census user note (p. 1) limits household-position claims; S0.1's ED1 code/universe claims need no correction, but neither S0.1 nor this record licenses those positions for parsing.

The record tightens S0.1 with simultaneous missing-attainment components, a worst-case missing-value veto, global pooling by counts of constructed contexts, rank and solver checks, a distinct-person publication floor alongside pooled interviews and a pre-data stop after the precision screen. It fixes enrollment, parent context, extrapolation, source bytes and universe without loosening tolerance or consequences. Only invented-data work may proceed. No aggregate fallback or weaker stop takes effect.

Verification consists of source/hash/locator checks, marker/row/range recounts, typed-number arithmetic and the two required passive-voice searches. The job ran no repository code, tests or source script; arithmetic used `/usr/bin/python3 -I -c` on typed planning numbers only. It used no web access, fetched nothing, ran no subagent or background command, opened no saved output, computed no real-data outcome, and opened nothing the brief bars. The final report states any unresolved verification limit, including the unverified source of the scratch ignore rule.

### 16.7 Fix round 1

**[frozen here]** On 2026-12-14 Codex (GPT-6) revised the record from the supplied PR #604 head `ec6b9ac3a7c59987b1ecf6cb56b88dfc2cc549dc`, file SHA-256 `f884af8f8cf9847c16fe9e9d9eb91ddd55e52315bbd7977a580c21c69b3abb81`. This round read all seven repository sources in §16.1 at the same hashes, including selected passages of the design, audit and engine. It checked r1 against these sources, the two §8 copies and the named metadata and documentation below. The scope remains exposed (§14). It used invented inputs for scratch checks and ran no repository code or real fit.

The job read each list directly in parts of at most 60 lines, with no saved tool output. All fourteen brief hashes match. New entries n and o (20261214b and 20261214c) cover this ED1 job and SM2 fix r3 respectively. Neither closes a required input for this role.

| Path relative to EV | SHA-256 |
|---|---|
| `RESTRICTED-FILES.md` | `b09a2a56533b6880dd832135a60d315e171fa6850079940d8c1aee795f1a6351` |
| `coordinator/restricted-files-pending-20261024.md` | `4b4936f05955541d4ad8b09ecf35ff01d73df104b01ae06c3446122e815ab931` |
| `coordinator/restricted-files-pending-20261025.md` | `9f78e02177b3591c58f7177179fdcb018d4daedf64b909e6dd6824e03e5972ac` |
| `coordinator/restricted-files-pending-20261025b.md` | `0fb8ba87bd8098062b3a133a2e501c0394ac34716e8ee93f1fb749baabf35a69` |
| `coordinator/restricted-files-pending-20261025c.md` | `8268e05c8f2e885aa114eb08391db13dc13ea78be503a582b015fda88738774b` |
| `coordinator/restricted-files-pending-20261029.md` | `c405c38194a3a3535b275d84e458964b9f71ce50fd058339ac57c8c54e025609` |
| `coordinator/restricted-files-pending-20261101.md` | `84ab3e1f4c5824a3fd97f8a742a293737deabc680d674724e7e6f2cf4dfc00f5` |
| `coordinator/restricted-files-pending-20261106.md` | `cacdb34097d9c2ae8386dc025b40020611d45b018d1f4b20a71b313f62f2167f` |
| `coordinator/restricted-files-pending-20261106b.md` | `6d333ed13c563d1d0ccd80c26fbc349e31fdafd5822e7172c7b1c5174b8e3d89` |
| `coordinator/restricted-files-pending-20261106c.md` | `db19d9549386df451887e4fde06a29e83e16f23f4f1052176b5c88a5961ce8d8` |
| `coordinator/restricted-files-pending-20261106d.md` | `5203b47108b974960b16a58274dbfaebc5712c5a7405b1927dca3a645645f01e` |
| `coordinator/restricted-files-pending-20261111.md` | `02bd6d0a60ab02cf280d3fb17dacf9bb1e1e39e39d47cd1399fccaf3eb8eb02f` |
| `coordinator/restricted-files-pending-20261111b.md` | `abf48396da0102c8c4b512e6a8cfb1d7b038e147089278b8206d4b3b8ea1a18c` |
| `coordinator/restricted-files-pending-20261214.md` | `ec3a15e95e157d0a39c697677d00893cd2a922575e6db0cd59a1155f4fa65cb0` |
| `coordinator/restricted-files-pending-20261214b.md` | `39e2f4ad67feafac9327bc152b50fbd3507375166779372976a2c364cd57a90f` |
| `coordinator/restricted-files-pending-20261214c.md` | `b6c757c40fb6b08cb4c2b1c5e10982ccef4d9b82d651ea5f5f1b33d545d17f67` |

The job verified all eleven inputs against the supplied manifest in X (`.fix-inputs/`). It read the r1 report, selected freeze-brief passages, the prior PR body and the new schema copy, and used both helpers. It checked only the hashes of the other historical files.

| Path relative to X | SHA-256 |
|---|---|
| `SHA256SUMS.txt` | `f00f31ba733c1c5ef069401b0995ce0854f15857737d852992be09c70ccb1585` |
| `ed1-freeze-brief-20261106.md` | `a3b743d812e08d910d9a1ae1c6584bdecedb6affd3c11313d0ca1526f5a101e4` |
| `ed1-freeze-commit-msg.txt` | `09d8d0dc6e3c93fe6ebf26f282e030fcc96c6efb4347e58470c5232994cfd3a0` |
| `ed1-freeze-reads.md` | `1687070124412da3c22475dcaab64f071e8edade89498c564aa75d7a1ca9b7cc` |
| `ed1-freeze-report.md` | `5936952011c25b96233eaaf677f118519c5ec0d64d1f9e7776e781680dbe5f18` |
| `ed1-review-r1-reads.md` | `b4845f6a58bfc1eb174f7db353e631030a9a59eb116fb5a0f62a52d318bb7406` |
| `ed1-review-r1-results.md` | `058bd238e01b929a62906da6f0a8d719491d27053dd56fc9f304bac1b3d94550` |
| `ed1-review-r1.md` | `974bea6cf94340283312b0f727795c526ea8f32dc143702e987f7f8b88a79250` |
| `helpers/ed1_fix_blob_count.sh` | `711f99b525f8ad65e89d308aa8c2343dceb50e3b8fdd0a47b7b5c4263822c9bf` |
| `helpers/job-env.sh` | `b14829c5f8223e153cf5a71ab437666b2035cd8110bb9fd4881cd45839b9fd3a` |
| `pr-604-body-before.md` | `fddd593a204709e88718cbe2a54f03946d3c39e5618c31b2f2b4663eab091ae6` |
| `sm2-schema-38698437.md` | `a69262b405f8026732cd09a282a99e8530832e582475d727bdc9b94aa74fbc59` |

The following entries cover the external schema and document reads, including the Census text conversions themselves and two checksum inventories read for hashes or filenames. No archive or person member entered this round.

| Input under I or S | SHA-256 |
|---|---|
| `I/census-docs/MANIFEST.tsv` | `3fdff91f1fd6fec40f66eaf3e9447f8cdf67fd921047e2cdfd2dc9549f6542df` |
| `I/census-docs.sha256` | `42b99f01332dcfee4a0c612389f09ff794574ec3db72f054afd25a0849fe8463` |
| `I/census-docs/2023_march_asec2023_ddl_pub_full.pdf.txt` | `e71b181d8165f80af6c555cad1df40d2292b45a86e831bd293abfcf49e3bb124` |
| `I/census-docs/2024_march_asec2024_ddl_pub_full.pdf.txt` | `387fb27a121f47c5a0806ee69749c95836c7eabd61883e1631030fed665d3de8` |
| `I/census-docs/2025_march_asec2025_ddl_pub_full.pdf.txt` | `422b362cd86cc5d062a8a57230e303b61f8b902a897edbaaab7114e8b9f98e2a` |
| `I/census-docs/2026_march_asec2026_ddl_pub_full.pdf.txt` | `37223b5e205b263b3071d6899b1e9c4a052ddffcc0188cab099965ce0a04554c` |
| `I/census-docs/cpsmar25.pdf.txt` | `2a1ac2a54a344cfa757f391cb166e48af3951b7a9752531448f2abc5c8244044` |
| `I/sm2-schema-65dc59fc.md` | `0c0036e7d1727b6d46e2cc38adf9caf1072cb036e66dcc5cee3196b0a285ac1a` |
| `I/census-docs/cps-asec.2023.html` | `fddb331f6de0bfb8e7591a253814899ce297a669756bdc651326f74a0e5c2e1d` |
| `I/census-docs/cps-asec.2024.html` | `6b07719c75a7a2d439353097b713e9a72ab11d82baebfaf91d6521cd6ad4de06` |
| `I/census-docs/cps-asec.2025.html` | `936a645d3d132972180c33f11f9739dd9f47f81e6ff175bd3024e8b9bdf8a05c` |
| `I/census-docs/cps-asec.2026.html` | `ca15a625c8392b90229342f858e9debf03892ab1cb4f64acd0380f95f23e718f` |
| `S/files.sha256` | `a5e5b6171009c62afe4549bcab8c6900cd52af865b041cd160fae1a060d20ed0` |
| `S/ed_microcosm_us-asec-census-person-columns.md` | `e05ea77edeb5d068935adfdb7e74992721a5ea661931638bf56ccff94dc9b0ab` |

### 16.8 Lane revision

**[frozen here]** On 2026-12-15 (UTC) Claude Code (Opus 5.5), in the lane's own session, revised §6.2's solve and certificate and the places that repeat them: the header, row I06, the note under the item table, §6.1's C4 rule, two §9 rows, §13's build step 4 and §16's opening. A second commit replaced the certificate's fixed residual limits with a bound on share error. It opened no microdata and ran no repository code. It counts as exposed under §14.

The earlier rule ran SciPy's SLSQP from two starts and required stationarity and agreement between the starts within 1e−8. Fix round 1 then added exact order with no repair. The lane tested that rule at this record's pins (Python 3.12, NumPy 2.1.3, SciPy 1.14.1) on invented tables over §3.3's 80 observed cells, for one context. SLSQP reported success every time, and the rule refused all 15 invented fits: 8 with sampling noise, 4 with exact additive targets and 3 with noise and the objective scaled down as many contexts would scale it. In every fit the two starts disagreed by more than 1e−8, and at least one start missed the stationarity bound. So the rule would have refused even noiseless invented data.

The lane's first certificate accepted a vector whose stationarity and complementarity residuals stayed within 1e−8. Over 36 invented fits, a residual that small could still allow a share error of 0.0019, because the weakest direction of the objective has an eigenvalue near 4e−6. The share-error bound replaces it and limits the quantity that matters.

A fresh implementation, written from §6.2's present wording, certified all 80 invented C1 fits the lane gave it: 20 each of noisy tables with as few as 8 interviews in a cell, unequal weights, one-hot ratios and extreme weights. The largest share bound was 4.3e−5 and the largest θ 2^−39. Scaling the weights by a power of two left every kept vector unchanged. On 12 of those fits the lane also repaired SLSQP's outputs from both starts. None reached a lower objective. In all 24 the two bounds together covered the largest share difference between the repaired output and the solve's own result, which ran up to 0.057. In 14 that sum exceeded the limit. These compare two computed results and don't measure error against a known optimum, as the first version of this paragraph said they did. The implementation recovered 11 exact additive cases within 3e−14, refused a solver output moved outside the constraints, and certified 300 invented C4 curves with a largest bound of 3.8e−6. An earlier version of the same solve matched a separate active-set solver's full grid within 1e−13 on 9 noisy tables. Every C1 table covered one context with all 80 cells observed. These checks use invented values only and support no claim about real tables.

### 16.9 Fix round 2

**[frozen here]** On 2026-12-15 (UTC) Claude Code (Opus 5.5), in the lane's own session, answered independent review r2's ten findings. It edited the header, §§1–2, 5.1–5.3, 6.1–6.2, 8.2–8.3, 9–10 and 12–13, and one paragraph of §16.8. It opened no microdata. The only repository code it ran was the draw registry, on invented values. It counts as exposed under §14.

**Finding 1 holds.** Section 9 required every full-rank invented fit to succeed, and a sound solver must sometimes refuse. The lane tested the review's case: the reverse step with one cell's weight cut to between 1 and 99 millionths of every other cell's. Two cells stand alone in their cohorts, 35 in 2023 and 16 in 2026. With the small weight on either, the solve certified 178 of 266 tables, put the bound above the limit in 65 and found no θ in 23. At a thousandth and at a tenth it certified all 76, and with equal weights all 19. It certified all 390 tables that put the millionth weight on a cell in a cohort of two or more cells. In every table with a kept vector the bound covered the true share error, which never passed 1.6e−9. So those 65 refusals come from the certificate's caution, not from a wrong fit. In the other 23 the repair itself refused and left no vector to check. Section 9 now accepts a certified vector or §6.2's refusal there, and requires success only where the reference fixtures call for it.

**Finding 2 holds.** The bound limits a vector's distance to the exact minimizer, not to another computed vector. The lane built a second vector closer to the optimum on 266 reverse-step tables. In 265 the solver's output lay outside that vector's own bound, and in all 266 the two bounds together covered the gap.

**Finding 3 holds.** Two roundings of the same formula gave a different θ on 21 of 40 tables and never gave identical kept vectors. They agreed on acceptance every time, and their shares differed by at most 7.3e−13, inside the summed bounds. Section 6.2 now fixes the arithmetic and names one implementation as the schedule's source.

**C4's loss.** The first check behind §16.8's 300 invented C4 curves minimized a loss over the five shares, not the four cumulative values §6.1 names. With §6.1's loss the solve certified 300 new curves, with a largest bound of 5.8e−7. Section 6.1 now states the rows of that problem.

**Findings 4–10** needed new or clearer rules, which the sections above state. Only finding 7 needed a computation, the small grid below.

**Other checks.** The lane repaired 24 more SLSQP outputs: none reached a lower objective, 7 had a bound above the limit, and all 24 lay within the summed bounds of the solve's result. On 30 more from reverse-step tables the bound covered the true error each time. §13's small grid of 48 components and 4,096 replicates gives e = 0.0335 and a largest gap of 0.0090. So the check passes at a tolerance of 0.5, and the precision rule makes it inconclusive at 0.005. The lane didn't run §13's other two cases, the removed component and the moved schedule. These checks use invented values only and support no claim about real tables.

**Section 15.** This round leaves §§8.1, 8.4 and 15 as they stood. A separate amendment, with its own review, will carry the change §15 recommends. Until the project coordinator records that amendment, the real-data stop holds.
