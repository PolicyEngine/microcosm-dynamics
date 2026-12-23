# ARF and recomputation (Track B milestone R3) captures

Verification class: statutory conformance. These sources admit ARF credits
and recomputation mechanics for supported cases only. They contain published
rules and invented or SSA worked cases, with no population, behavioral or
forecast claim.

`manifest.json` preserves the orchestrator's URL, UTC retrieval time, byte
count and SHA-256 for each capture. POMS entries also preserve the transmittal
and page date. The two `_new_*_20261011.json` staging logs were folded into
this manifest without modifying any captured source bytes. The excerpt
entries receive their own byte counts and SHA-256 in addition to the supplied
full response provenance in `served_bodies`.

`http_body` covers complete POMS pages, eCFR section XML from 2026-10-07,
the Federal Register notice and two archived SSA pages. `http_text_excerpt`
covers verbatim excerpts from LII (42 U.S.C. 402(q) and 415(f)), GPO
(Pub. L. 106-554 sec. 308) and the Railroad Retirement Board (RCM 6.8.65).
For each excerpt, the manifest also records the complete response's hash.
`browser_text` is the supplied SSA Publication 05-10069 (2026) excerpt from
`pdftotext -layout`, with the complete PDF's hash. R3 made no network requests.

Claude Code fetched RS 00601.122 and RS 00601.123 from their live pages on
2026-12-16, and their manifest entries record those retrievals. On the same
day it added five sources on the December 1999 COLA correction: the Federal
Register notice of SSA's plan, two 2001 SSA pages from the Internet Archive's
raw copies, and verbatim excerpts of Pub. L. 106-554 sec. 308 (GPO) and of the
Railroad Retirement Board's account of SSA's payments (RCM 6.8.65).

| Source | Rule or supported/refused case |
| --- | --- |
| RS 00615.003, .004, .010, .015 | FRA, age attainment, cohort boundaries and kinds of reduction |
| RS 00615.480, .482, .490 | Crediting months, full and partial final work deductions, single-entitlement ARF |
| RS 00615.491, .500 | Reentitled spouses and spouse dual entitlement |
| RS 00615.580, .582, .585 | Widow adjustments at age 62 and FRA, RIB-LIM variants |
| RS 00615.590, .595, .598 | Disability-widow variants and deceased worker adjustment |
| RS 00601.122 | December 1999 COLA paid at 2.4% before July 2001, corrected to 2.5% from then |
| RS 00601.123 | The special one-time payment for 12/99 to 6/01: a fixed 2000 amount by benefit type and 11/99 PIA, and, if the July COLA increases the monthly benefit credited by at least $1, seven times the June-to-July 2001 difference after dropping cents |
| Pub. L. 106-554 sec. 308 | (a) The Director of OMB directs the head of each agency that administers an applicable program to make payments that, insofar as the Director finds practicable and feasible, are targeted to the amount of the shortfall experienced by individual beneficiaries and compensate for it. (d) disregards the payment in determining income under title VIII of the Social Security Act or any applicable federal benefit program that is means-tested. |
| 66 FR 28589 | SSA's approved plan: title II benefits paid in August 2001 and later at a 2.5% December 1999 COLA; December 2000 stays 3.5% |
| SSA CPI-error questions and answers (2001) | The general distribution: $1 to $4 for each month of 2000, and the 2001 difference for seven months; SSI disregard |
| SSA release, 2001-07-12 | Lump sums scheduled for delivery on July 16, 2001 |
| RRB RCM 6.8.65 | SSA's own method: a PIA-range approximation of $12 to $48 for 2000, and the July 2001 net increase for 2001 |
| RS 00605.005, .401, .405, .407 | Eligibility basis, recomputation/recalculation distinction, administrative finality and family-effect limit |
| RS 00605.501, .560, .570, .580 | $1 test after COLAs, AERO, processing and recalculation refusals |
| 20 CFR 404.280-.288 | Preserved formula, earnings cutoff, next January/death effective dates, exceptional methods |
| 20 CFR 404.409-.412 | FRA, exact reduction arithmetic and adjusted reduction periods |
| 42 U.S.C. 402(q), 415(f) | Excluded months, rounded reductions, original formula and computation years, minimum increase |
| SSA Publication 05-10069 | $910/$975/$1,300 ARF example; annual recomputation timing |

`tests/test_track_b_r3_sources.py` recomputes every capture's SHA-256 and
checks substantive rule quotations and every source-derived worked figure
verbatim. Refused configurations also have explicit source quotations.
Sources reused from G and R1 remain in their existing folders and manifests:
G's exact reduction and rounding rules (RS 00615.101, .201, .301), PIA bend
points (RS 00605.900), 415(i) COLAs, and R1's published NAWI and COLA history.
No capture is duplicated.
