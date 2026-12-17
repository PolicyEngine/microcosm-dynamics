# Owner lifetime required minimum distributions

This rule covers ordinary owner-held IRA and employer DC balances for
distribution years from 2003 under the captured law. It excludes inherited
accounts, special pre-1987 403(b) balances, DB annuities and QLACs. The
functions return zero before the first distribution year, while continued work
postpones that year, for an exempt account and in a year Congress waived.
Otherwise they divide the prior year-end balance by the table's factor, up to
the balance on the distribution date. They take no input that would reveal a
case where Treasury's rules set the amount any other way, so the caller
excludes every such case. We found these in the regulations, and others may
exist:

- An IRA for the year its owner dies, if the surviving spouse elects that year
  to treat it as their own. Treasury counts some contributions to the IRA as
  that election. For that year, the spouse owes only the unpaid part of the
  deceased owner's RMD on that IRA (26 CFR 1.408-8(c)(2) and (3); A-5 of TD
  8987's version).
- An employee benefit that still follows a pre-1984 election under section
  242(b)(2) of the Tax Equity and Fiscal Responsibility Act. After the employee
  revokes one, the caller excludes the benefit while the plan owes a catch-up
  distribution. A receiving plan may honor the election after a merger if the
  employee didn't choose the transfer and the plan accounts for the amount
  separately (26 CFR 1.401(a)(9)-8(h); A-13 to A-16 of TD 8987's version).
- A governmental plan that follows its own reasonable, good-faith reading of
  section 401(a)(9) where that reading gives another amount (26 CFR
  1.401(a)(9)-1(a)(3); A-2(d) in the April 1, 2023 edition; and
  1.403(b)-6(e)(8) for a 403(b) contract in such a plan).
- A plan share that a court split off for a former spouse or other payee in a
  qualified domestic relations order. Treasury treats it as a separate account
  that the plan can't combine with the employee's others (26 CFR
  1.401(a)(9)-8(d)(2)(i)(A); A-6(b)(1) of TD 8987's version).
- A contract or account whose amount depends on an annuity. This covers a
  contract that already pays one, an account from which the owner bought one,
  and an account the owner elects to combine with one, even one bought with
  other money (26 CFR 1.401(a)(9)-5(a)(5), 1.403(b)-6(e)(2) and
  1.408-8(e)(1)(ii)). Until a contract pays an annuity, Treasury treats the
  owner's entire interest in it as an account (1.401(a)(9)-6(m)), and the
  caller can pass that interest as the balance.
- An employer-plan account whose vested part fell short of an RMD, this year
  or earlier. Treasury then requires only the vested part for that year and
  adds the shortfall to the next year's amount (26 CFR 1.401(a)(9)-5(g)(1);
  A-8 of TD 8987's version).
- An IRA, 403(b) contract or plan if, after the prior year-end and before the
  distribution, any of its balance moved to another IRA, 403(b) contract or
  plan in a way Treasury doesn't count as a distribution. Such moves include
  transfers in kind, transfers between 403(b) contracts under one plan, and
  plan mergers, spinoffs and consolidations. The owner must still take the
  amount figured on the balance before the transfer, including a first amount
  deferred to April 1 (26 CFR 1.401(a)(9)-7(c)(1) and (e), 1.403(b)-6(e)(2)
  and 1.408-8(d)(4); A-3, A-5 and A-8 of TD 8987's versions). The function
  returns too little if the balance left falls short of that amount.

A pre-1987 balance keeps that status after a direct transfer to another 403(b)
contract only if the receiving issuer keeps the required records. If it
doesn't, or if the owner rolls the balance over instead, the caller includes
the amount (26 CFR 1.403(b)-6(e)(6)(ii) and (iv)).

The caller supplies the adjusted prior year-end balance and the balance on
the distribution date. The adjustments include a rollover or transfer that
was still outstanding at year-end, which counts in the receiving account.
Treasury requires a separate calculation for each IRA and each 403(b)
contract (26 CFR 1.408-8(e) and 1.403(b)-6(e)(7)), so the caller passes one
at a time. Treasury combines an employee's accounts under any other plan
(1.401(a)(9)-5(b)(1); TD 8987, 1.401(a)(9)-8 A-2). The caller adds those
balances first and leaves out a designated Roth account from 2024
(1.401(a)(9)-5(b)(3)). Complete primary-source captures accompany the
extracted owner table rows in `parameters.json`; `build_parameters.py`
reproduces them.

## Applicable ages and the historical holdout

The statutory changes apply by cohort, rather than changing the beginning
age of someone already subject to RMDs:

| Birth date | Applicable age | Authority |
|---|---|---|
| Before 1949-07-01 | 70½ | Pre-SECURE IRC 401(a)(9)(C); TD 8987 |
| 1949-07-01 through 1950-12-31 | 72 | Pub. L. 116-94, division O §114, effective for people attaining 70½ after 2019 |
| 1951-01-01 through 1958-12-31 | 73 | Pub. L. 117-328, division T §107; IRC 401(a)(9)(C)(v)(I) |
| During 1959 | Open: 73 or 75, explicit named choice | TD 10001 footnote 7; proposed REG-103529-23 |
| On or after 1960-01-01 | 75 | IRC 401(a)(9)(C)(v)(II) |

The current captured 26 CFR 1.401(a)(9)-2(b)(2)(v) remains reserved.
REG-103529-23, 89 FR 58644–58645, proposes age 73 for 1959. The API
requires `Birth1959Rule.IRS_PROPOSED_73` or `STATUTORY_75` whenever it
computes an applicable age for that cohort, and selects neither by default.
For a lifetime-exempt account it computes no applicable age, so it returns no
beginning date and a zero amount without a reading. IRS Announcement 2026-7 discusses the future
applicability of parts of the proposed regulations; it does not supply a
final replacement for the reserved paragraph. Both named readings preserve
nondecreasing applicable age by birth date.

For the proposed 2017–2023 holdout, 70½ applies to the older cohort in
2017–2019. The CARES Act, Pub. L. 116-136 §2203, waives owner DC/IRA
RMDs for 2020. The age-72 regime begins with the July–December 1949
birth cohort in 2021 and the 1950 cohort in 2022. The 1951 cohort has
its first age-73 obligation in 2024, rather than 2023. Existing older
owners continue annual obligations in 2023. Uniform and joint divisors
change for everyone covered from distribution year 2022. Pub. L. 110-458
§201 also waives 2009 DC/IRA RMDs.

## Beginning date and exemptions

IRC 401(a)(9)(C)(i) sets April 1 of the following calendar year as the
required beginning date. For an ordinary employer DC plan the year is
the later of the applicable-age year and retirement from the employer
maintaining that plan. IRC 401(a)(9)(C)(ii) removes that delay for IRAs and
5-percent owners. The caller must identify current-employer employment
and the applicable-year owner status; an employer plan can itself require
the age-based beginning date (26 CFR 1.401(a)(9)-2(b)(4)). Congress exempts
governmental and church plans from the 5-percent-owner rule (IRC
401(a)(9)(C)(iv)). The functions take no input that identifies those plans, so
the caller passes `five_percent_owner=False` for them.

The RMD function returns the amount for one distribution year. An owner who
waits until the following April 1 to take the first amount still takes it for
the earlier year, and the function caps it at the balance just before that
payment. The caller computes the following year's amount separately. Congress
waived a first amount for 2019 that fell due by April 1, 2020, if the owner
hadn't taken it before January 1, 2020 (IRC 401(a)(9)(I)(ii)). The function
takes no payment date, so it returns that amount as it stood before the
waiver.

The amount is the prior year-end balance divided by the divisor, and it
never exceeds the entire account balance on the date of the distribution.
TD 8987 states that cap in 26 CFR 1.401(a)(9)-5 A-1(a), and TD 10001 in
1.401(a)(9)-5(a)(1). The function requires that balance from the caller
and assumes the owner takes the year's amount in one distribution. It divides
in exact fractions and returns the nearest float.

Roth IRAs have no owner lifetime RMD (IRC 408A(c)(4), also captured by
the early-distribution sublayer). SECURE 2.0 §325 exempts designated Roth
employer accounts from 2024. Its effective-date exception preserves
pre-2024 distribution-year obligations even when payable during 2024.

## Divisors and source defects outside covered ages

The earlier tables come from TD 8987, 67 FR 18988, April 17, 2002,
26 CFR 1.401(a)(9)-9 A-2 and A-3, mandatory from 2003. The new tables
come from TD 9930, 85 FR 72472, November 12, 2020, paragraphs (c), (d)
and (f), effective from 2022. Owner and spouse ages are the ages attained on
birthdays in the distribution year.

Through 2024, Treasury uses the longer of the uniform and joint periods for a
sole spouse beneficiary (TD 8987, 26 CFR 1.401(a)(9)-5 A-4(b)(1)). From 2025,
it uses the joint period when that spouse is more than ten years younger
(TD 10001, 1.401(a)(9)-5(c)(2)(i)). The two rules give the same divisor for
every covered couple except ten in the earlier tables, where the uniform
period exceeds the joint one. The owners in those couples are 117 to 120 and
the spouses 106 to 109.

The parameter extraction covers owners 70–120 before 2022 and 72–120
thereafter, with spouse ages 0–120. The earlier terminal 115-and-over
cell applies through the API's age-120 ceiling. Earlier years, higher
ages, and table lookups below the covered owner ages raise.

The Federal Register HTML for the earlier joint table has conflicting
transposed entries at (22,23)/(23,22) and (23,25)/(25,23); the newer
HTML has conflicting (2,5)/(5,2) entries and a short row 19 for spouse
ages 27–35. These young-owner rows cannot enter a covered owner RMD.
They are excluded from the encoded parameters, without choosing or
repairing their values. Every encoded cell agrees with its transpose
where both are printed; missing triangular cells use the printed
transpose. Full original tables remain captured for audit.

An exhaustive check also finds a covered-age conflict: TD 8987's joint
table and the captured 2020 CFR, vol. 6, table 4, print **60.3** at owner
97/spouse 20; IRS Publication 590 (2013), Appendix C, prints **63.0**.
The Federal Register correction of May 24, 2002 (67 FR 36676, C2-8963)
addresses rows 25 and 63, not row 97. The 60.3 cell makes the RMD
fraction decrease between owner ages 97 and 98 for a fixed age-20 spouse.
This is the sole adjacent-age reversal in the covered extracted tables.
The API refuses this particular cell unless the caller chooses
`HistoricalJointTableReading.CFR_LITERAL_60_3` or
`IRS_PUBLICATION_63_0`. It selects neither and does not silently repair
the regulation. The monotonicity property holds for all other cells and
for the IRS-publication reading; a separate test preserves the literal
CFR counterexample. A final source-resolution decision remains open.

## Worked-example verification

The captured IRS Publication 590-B, “Which Table Do You Use To Determine
Your Required Minimum Distribution,” gives $100,000 at age 75 in 2026:
the six-years-younger sole spouse uses 24.6 ($4,065 rounded); the
eleven-years-younger spouse uses 25.3 ($3,953 rounded). Publication 590
(2013), printed p. 36, supplies the corresponding 2014 examples with
22.9 ($4,367) and 23.6 ($4,237). Its p. 40 Justin example exercises
70½ timing and the age-70 and age-71 divisors. The cap doesn't bind in these
examples, so the function returns the unrounded quotient; whole-dollar
comparisons reproduce the publications.

The live Publication 590-B's separate Justin example repeats age 73 in
two successive years. It conflicts with its birthday-age instructions
and table; that example is not used. The internally consistent 2013
version is captured and tested instead.

The eCFR beginning-date URL returned a bot challenge and is recorded
`SOURCE_BLOCKED`; no bypass was attempted. The current Cornell rendition
of the same regulation and the Federal Register final rule supply the
reserved-paragraph and beginning-date evidence. See `capture_manifest.json`
for every URL, retrieval timestamp, size and hash.
